// Makes the Quondex Weather Channel videos.
//
// Runs the WeatherStar 4000 recreation (netbymatt/ws4kp) for one place, films one full pass of its
// screens in a headless browser, adds two screens of our own (rain chance, UV index), then puts the
// frames through a worn-videotape look and sets them to music. Writes into OUT:
//   channel.mp4   the whole loop, for the weather channel
//   dropin.mp4    exactly 30 seconds, aired between shows on other channels
//   weather.json  when it was made and how long the loop is
// Needs Node 22+, Chromium or Chrome, and ffmpeg. No packages.
import { spawn, execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

const env = process.env;
const HERE = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1'));
const WS4KP = env.WX_WS4KP ?? path.join(HERE, 'ws4kp');
const OUT = env.WX_OUT ?? path.join(HERE, 'out');
const WORK = env.WX_WORK ?? path.join(HERE, 'work');
const MUSIC = env.WX_MUSIC ?? path.join(HERE, 'music');
const HOST = env.WX_HOST ?? path.join(HERE, 'host');   // the host's introduction, as pictures (ten a second)
const CHROME = env.WX_CHROME ?? 'chromium';
const LAT = env.WX_LAT ?? '40.7128';          // New York City
const LON = env.WX_LON ?? '-74.0060';
const ZIP = env.WX_ZIP ?? '10001';            // for the UV forecast
const PLACE = env.WX_PLACE ?? 'New York, NY';
const PORT = 18080, DEBUG_PORT = 19222;
const WIDTH = 960, HEIGHT = 720, FPS = 10;
const DROPIN_SECONDS = 30;
const SCREENS = ['current-weather', 'local-forecast', 'hourly-graph', 'extended-forecast', 'radar', 'almanac'];
const EVERY = ['hazards', 'active-warnings', 'current-weather', 'latest-observations', 'hourly', 'hourly-graph', 'travel',
  'regional-forecast', 'local-forecast', 'extended-forecast', 'almanac', 'spc-outlook', 'radar', 'future-radar', 'climate'];
const AGENT = 'QuondexWeather/1.0 (home weather display)';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (...parts) => console.log(new Date().toISOString().slice(0, 19).replace('T', ' '), ...parts);

async function json(url) {
  const response = await fetch(url, { headers: { 'User-Agent': AGENT, Accept: 'application/geo+json, application/json' }, signal: AbortSignal.timeout(30000) });
  if (!response.ok) throw new Error(`${response.status} from ${new URL(url).host}`);
  return response.json();
}

async function waitFor(what, test, seconds) {
  const until = Date.now() + seconds * 1000;
  while (Date.now() < until) {
    try { const value = await test(); if (value) return value; } catch { /* not yet */ }
    await sleep(300);
  }
  throw new Error(`gave up waiting for ${what}`);
}

// ---- the browser, driven over its debugging connection -------------------------------------
class Browser {
  async open(profile) {
    this.child = spawn(CHROME, ['--headless=new', '--no-sandbox', '--disable-gpu', '--hide-scrollbars', '--mute-audio',
      `--remote-debugging-port=${DEBUG_PORT}`, `--user-data-dir=${profile}`, `--window-size=${WIDTH},${HEIGHT}`,
      '--force-device-scale-factor=1', '--disable-dev-shm-usage', 'about:blank'], { stdio: 'ignore' });
    const page = await waitFor('the browser', async () => {
      const pages = await (await fetch(`http://127.0.0.1:${DEBUG_PORT}/json/list`)).json();
      return pages.find((p) => p.type === 'page');
    }, 30);
    this.socket = new WebSocket(page.webSocketDebuggerUrl);
    this.waiting = new Map();
    this.next = 0;
    this.socket.addEventListener('message', (event) => {
      const message = JSON.parse(event.data);
      const waiter = this.waiting.get(message.id);
      if (!waiter) return;
      this.waiting.delete(message.id);
      if (message.error) waiter.reject(new Error(message.error.message)); else waiter.resolve(message.result);
    });
    await new Promise((resolve, reject) => { this.socket.addEventListener('open', resolve); this.socket.addEventListener('error', reject); });
    await this.send('Page.enable');
    await this.send('Emulation.setDeviceMetricsOverride', { width: WIDTH, height: HEIGHT, deviceScaleFactor: 1, mobile: false });
  }

  send(method, params = {}) {
    const id = ++this.next;
    return new Promise((resolve, reject) => {
      this.waiting.set(id, { resolve, reject });
      this.socket.send(JSON.stringify({ id, method, params }));
    });
  }

  async value(expression) {
    const result = await this.send('Runtime.evaluate', { expression, returnByValue: true });
    return result.result?.value;
  }

  async picture(file, clip) {
    const shot = await this.send('Page.captureScreenshot', { format: 'jpeg', quality: 92, ...(clip ? { clip } : {}) });
    fs.writeFileSync(file, Buffer.from(shot.data, 'base64'));
  }

  close() { try { this.socket?.close(); } catch { /* gone */ } this.child?.kill(); }
}

// ---- our own two screens --------------------------------------------------------------------
const hourName = (date) => date.toLocaleTimeString('en-US', { hour: 'numeric', timeZone: 'America/New_York' });

/** Joins hours into spans like "3 PM - 9 PM"; `hours` are Date objects one hour apart where the rule holds. */
function spans(hours) {
  const out = [];
  for (const hour of hours) {
    const last = out.at(-1);
    if (last && hour - last.end === 3600000) last.end = hour; else out.push({ start: hour, end: hour });
  }
  return out.map((s) => `${hourName(s.start)} - ${hourName(new Date(s.end.getTime() + 3600000))}`);
}

async function rainScreen(date) {
  const point = await json(`https://api.weather.gov/points/${LAT},${LON}`);
  const hourly = await json(point.properties.forecastHourly);
  const now = Date.now();
  const hours = hourly.properties.periods.filter((p) => new Date(p.endTime) > now).slice(0, 12)
    .map((p) => ({ at: new Date(p.startTime), chance: p.probabilityOfPrecipitation?.value ?? 0 }));
  const wet = spans(hours.filter((h) => h.chance >= 40).map((h) => h.at));
  const advice = wet.length ? ['Bring an umbrella', wet.slice(0, 2).join(' and ')] : ['No umbrella needed', 'for the next 12 hours'];
  return { title: ['Rain Chance', 'Next 12 Hours'], date,
    rows: hours.map((h) => ({ hour: hourName(h.at), value: `${h.chance}%`, share: h.chance / 100, color: h.chance >= 40 ? '#3fb4ff' : '#7f8fd0' })),
    advice };
}

async function uvScreen(date) {
  const rows = await json(`https://data.epa.gov/efservice/getEnvirofactsUVHOURLY/ZIP/${ZIP}/JSON`);
  const hours = rows.map((r) => {
    const m = /(\d+) (AM|PM)$/.exec(r.DATE_TIME);
    const hour = (Number(m[1]) % 12) + (m[2] === 'PM' ? 12 : 0);
    return { hour, label: `${m[1].replace(/^0/, '')} ${m[2]}`, uv: Number(r.UV_VALUE) };
  }).filter((h) => h.hour >= 9 && h.hour <= 16);
  if (!hours.length) throw new Error('no UV hours');
  const peak = hours.reduce((a, b) => (b.uv > a.uv ? b : a));
  const word = (uv) => (uv >= 11 ? 'Extreme' : uv >= 8 ? 'Very High' : uv >= 6 ? 'High' : uv >= 3 ? 'Moderate' : 'Low');
  const color = (uv) => (uv >= 8 ? '#e53935' : uv >= 6 ? '#fb8c00' : uv >= 3 ? '#fdd835' : '#43a047');
  const strong = hours.filter((h) => h.uv >= 3);
  const advice = strong.length
    ? ['Wear sunscreen', `${strong[0].label} - ${hours.find((h) => h.hour === strong.at(-1).hour + 1)?.label ?? '5 PM'}`]
    : [`Peak ${peak.uv} ${word(peak.uv)}`, 'No sunscreen needed today'];
  return { title: ['UV Index', 'Sun Safety'], date,
    rows: hours.map((h) => ({ hour: h.label, value: String(h.uv), share: Math.max(0.04, Math.min(1, h.uv / 11)), color: color(h.uv) })),
    advice };
}

// ---- filming --------------------------------------------------------------------------------
async function film(browser, frames) {
  const query = new URLSearchParams({ kiosk: 'true', units: 'us', wide: 'false', speed: '1.00', latLonQuery: PLACE,
    latLon: JSON.stringify({ lat: Number(LAT), lon: Number(LON) }) });
  for (const name of EVERY) query.set(name, SCREENS.includes(name) ? 'true' : 'false');
  await browser.send('Page.navigate', { url: `http://127.0.0.1:${PORT}/?${query}` });
  const showing = "document.querySelector('.weather-display.show')?.id ?? ''";
  await waitFor('the first screen', async () => {
    const id = await browser.value(showing);
    return id && id !== 'progress-html';
  }, 120);
  // A recording cannot show the right time, so the clock is hidden; the date stays.
  await browser.value("document.head.insertAdjacentHTML('beforeend', '<style>.date-time.time{visibility:hidden}</style>')");
  const box = await browser.value("(() => { const r = document.querySelector('#container').getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width, height: r.height }; })()");
  const clip = { ...box, scale: WIDTH / box.width };
  const shots = [];
  const began = Date.now();
  const first = await browser.value(showing);
  let left = false;
  for (let n = 0; ; n += 1) {
    const due = began + n * (1000 / FPS);
    if (Date.now() < due) await sleep(due - Date.now());
    const id = await browser.value(showing);
    if (id !== first) left = true;
    const seconds = (Date.now() - began) / 1000;
    if ((left && id === first) || seconds > 300) break;
    const file = path.join(frames, `main-${String(n).padStart(5, '0')}.jpg`);
    await browser.picture(file, clip);
    shots.push({ file, at: seconds, screen: id.replace(/-html$/, '') });
  }
  for (let i = 0; i < shots.length; i += 1) shots[i].length = (shots[i + 1]?.at ?? shots[i].at + 1 / FPS) - shots[i].at;
  return shots;
}

async function own(browser, frames, name, data) {
  await browser.send('Page.navigate', { url: `http://127.0.0.1:${PORT}/qtv/screen.html?screen=${name}#${encodeURIComponent(JSON.stringify(data))}` });
  await waitFor(`the ${name} screen`, () => browser.value("document.title === 'ready'"), 20);
  await sleep(400);
  const file = path.join(frames, `${name}.jpg`);
  await browser.picture(file);
  return { file, length: 9, screen: name };
}

// ---- the tape look and the sound ------------------------------------------------------------
// Soft picture, colour bleeding sideways, grain, faint scan lines, a noisy strip at the bottom and one
// tracking line that drifts through now and then. The picture itself holds still (the brief: "too much shaking").
const TAPE = [
  `[0:v]fps=30,scale=704:480:flags=bilinear,format=yuv444p,`,
  `boxblur=luma_radius=1:luma_power=1:chroma_radius=5:chroma_power=1,`,
  `chromashift=cbh=4:crh=-3:cbv=1,eq=saturation=1.25:contrast=1.06:brightness=0.02:gamma=0.97,`,
  `noise=c0s=11:c0f=t+u:c1s=16:c1f=t:c2s=16:c2f=t,crop=696:474:4:3,scale=${WIDTH}:${HEIGHT}:flags=bilinear,split=3[a][b][c];`,
  `[b]crop=${WIDTH}:12:0:${HEIGHT - 12},noise=alls=60:allf=t,hue=s=0.2,eq=brightness=0.05[band];`,
  `[c]crop=${WIDTH}:7:0:${Math.round(HEIGHT / 2)},noise=alls=45:allf=t,eq=brightness=0.10[line];`,
  `[a][band]overlay=x=-14:y=${HEIGHT - 12}[d];`,
  `[d][line]overlay=x=0:y='if(between(mod(t,23),20,21),(mod(t,23)-20)*${HEIGHT + 40}-20,-40)',`,
  `drawgrid=w=${WIDTH}:h=3:t=1:c=black@0.16,vignette=PI/6,format=yuv420p[v]`].join('');

function encode(shots, song, songStart, target, seconds, wholeSong = false) {
  const list = `${target}.txt`;
  const lines = shots.map((s) => `file '${s.file.replaceAll('\\', '/')}'\nduration ${s.length.toFixed(3)}`);
  lines.push(`file '${shots.at(-1).file.replaceAll('\\', '/')}'`);
  fs.writeFileSync(list, `${lines.join('\n')}\n`);
  const total = seconds ?? shots.reduce((sum, s) => sum + s.length, 0);
  // The channel plays the song from its first note to its last, so the loop restarts where the song does.
  const fade = wholeSong ? 'lowpass=f=9000' : `afade=t=in:d=1.5,afade=t=out:st=${(total - 2).toFixed(2)}:d=2,lowpass=f=9000`;
  execFileSync('ffmpeg', ['-y', '-hide_banner', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', list,
    '-stream_loop', '-1', '-ss', String(songStart), '-i', song,
    '-filter_complex', `${TAPE};[1:a]${fade}[s]`, '-map', '[v]', '-map', '[s]', '-t', total.toFixed(2),
    '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '25', '-g', '60', '-c:a', 'aac', '-b:a', '160k', '-ar', '48000',
    '-movflags', '+faststart', target], { stdio: ['ignore', 'inherit', 'inherit'] });
  fs.rmSync(list);
  return total;
}

/** The first `seconds` a screen is on, for the short drop-in. */
function slice(shots, screen, seconds) {
  const rows = shots.filter((s) => s.screen === screen);
  const out = [];
  let used = 0;
  for (const row of rows) {
    if (used >= seconds) break;
    const length = Math.min(row.length, seconds - used);
    out.push({ ...row, length });
    used += length;
  }
  if (out.length && used < seconds) out.at(-1).length += seconds - used;
  return out;
}

async function main() {
  fs.rmSync(WORK, { recursive: true, force: true });
  const frames = path.join(WORK, 'frames');
  fs.mkdirSync(frames, { recursive: true });
  fs.mkdirSync(OUT, { recursive: true });
  // Our logo and screens ride along inside the recreation's own web folder.
  fs.mkdirSync(path.join(WS4KP, 'server', 'qtv'), { recursive: true });
  fs.copyFileSync(path.join(HERE, 'screen.html'), path.join(WS4KP, 'server', 'qtv', 'screen.html'));
  fs.copyFileSync(path.join(HERE, 'logo-corner.svg'), path.join(WS4KP, 'server', 'images', 'logos', 'logo-corner.svg'));

  const server = spawn(process.execPath, ['index.mjs'], { cwd: WS4KP, env: { ...env, STATIC: '1', WS4KP_PORT: String(PORT) }, stdio: 'ignore' });
  const browser = new Browser();
  try {
    await waitFor('the weather pages', async () => (await fetch(`http://127.0.0.1:${PORT}/`)).ok, 30);
    await browser.open(path.join(WORK, 'profile'));
    const shots = await film(browser, frames);
    const seen = [...new Set(shots.map((s) => s.screen))];
    log(`filmed ${shots.length} frames over ${Math.round(shots.at(-1).at)} seconds:`, seen.join(', '));
    if (!seen.includes('current-weather') || !seen.includes('extended-forecast')) throw new Error('the main screens did not come up');

    const date = new Date().toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric', timeZone: 'America/New_York' }).replace(',', '').toUpperCase();
    const extra = {};
    for (const [name, make] of [['rain', rainScreen], ['uv', uvScreen]]) {
      try { extra[name] = await own(browser, frames, name, await make(date)); } catch (error) { log(`no ${name} screen this time:`, error.message); }
    }

    const songs = fs.readdirSync(MUSIC).filter((f) => /\.(mp3|m4a|ogg|flac|wav)$/i.test(f)).sort();
    if (!songs.length) throw new Error(`no music in ${MUSIC}`);
    const turn = Math.floor(Date.now() / 3600000);
    const song = path.join(MUSIC, songs[turn % songs.length]);

    // The channel: the whole pass, with our screens after the hourly graph.
    const cut = shots.findLastIndex((s) => s.screen === 'hourly-graph') + 1;
    // The host comes on first each time round; the song plays on over him.
    const host = fs.existsSync(HOST) ? fs.readdirSync(HOST).filter((f) => f.endsWith('.jpg')).sort()
      .map((f) => ({ file: path.join(HOST, f), length: 1 / FPS, screen: 'host' })) : [];
    const loop = [...host, ...shots.slice(0, cut), ...Object.values(extra), ...shots.slice(cut)];
    // The screens go round as many whole times as fit the song, stretched a little so both end together.
    const songLength = Number(execFileSync('ffprobe', ['-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', song]).toString().trim());
    const once = loop.reduce((sum, s) => sum + s.length, 0);
    const passes = Math.max(1, Math.round(songLength / once));
    const stretch = songLength / (passes * once);
    const whole = [];
    for (let pass = 0; pass < passes; pass += 1) for (const one of loop) whole.push({ ...one, length: one.length * stretch });
    const length = encode(whole, song, 0, path.join(WORK, 'channel.mp4'), songLength, true);
    // The drop-in: now, the days ahead, then umbrella and sunscreen.
    const parts = [...slice(shots, 'current-weather', extra.rain || extra.uv ? 9 : 14), ...slice(shots, 'extended-forecast', extra.rain || extra.uv ? 9 : 16)];
    for (const one of Object.values(extra)) parts.push({ ...one, length: (DROPIN_SECONDS - 18) / Object.keys(extra).length });
    encode(parts, song, 20, path.join(WORK, 'dropin.mp4'), DROPIN_SECONDS);

    for (const name of ['channel.mp4', 'dropin.mp4']) {
      fs.copyFileSync(path.join(WORK, name), path.join(OUT, `${name}.new`));
      fs.renameSync(path.join(OUT, `${name}.new`), path.join(OUT, name));
    }
    fs.writeFileSync(path.join(OUT, 'weather.json.new'), JSON.stringify({ generated: Math.floor(Date.now() / 1000), loop: Number(length.toFixed(2)),
      dropin: DROPIN_SECONDS, screens: loop.map((s) => s.screen).filter((s, i, all) => s !== all[i - 1]), music: path.basename(song) }));
    fs.renameSync(path.join(OUT, 'weather.json.new'), path.join(OUT, 'weather.json'));
    log(`made a ${Math.round(length)} second loop and a ${DROPIN_SECONDS} second drop-in`);
  } finally {
    browser.close();
    server.kill();
    fs.rmSync(frames, { recursive: true, force: true });
  }
}

// Once, or every hour when WX_EVERY_MINUTES is set (a failed run keeps the last good videos).
const every = Number(env.WX_EVERY_MINUTES ?? 0);
do {
  try { await main(); } catch (error) { log('failed:', error.message); if (!every) process.exit(1); }
  // Next run a minute past the next mark of the clock, so the hours on screen start at the current one.
  if (every) await sleep(every * 60000 - (Date.now() % (every * 60000)) + 60000);
} while (every);
