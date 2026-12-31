"""QUONDEX TV schedule maker. Runs on the home server so every Apple TV shows the same thing.

Every few minutes it reads the live lineup and checks whether anything changed; once an hour
(or at once when a channel, the bumpers or the forecast change) it tops every channel up to two
days ahead in one file the app downloads. Nothing is written when nothing changed, so the app's
"has it changed?" check usually costs nothing. Python standard library only. This is the only
schedule maker: the app no longer makes one of its own.
"""
import hashlib
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request

LINEUP = os.environ.get('QTV_LINEUP', '/cable/lineup.json')
STATE = os.environ.get('QTV_STATE', '/state/state.json')
CATALOG = os.environ.get('QTV_CATALOG', '/state/catalog.json')
OUTPUT = os.environ.get('QTV_OUTPUT', '/public/schedule.json')
JELLYFIN = os.environ.get('QTV_JELLYFIN', 'http://tv-server.local:8096')
KEY_FILE = os.environ.get('QTV_KEY_FILE', '/config/jellyfin.apikey')
COMMERCIALS = os.environ.get('QTV_COMMERCIALS', '/commercials/commercials.json')
WEATHER = os.environ.get('QTV_WEATHER', '/commercials/weather/weather.json')
BUMPERS = os.environ.get('QTV_BUMPERS', '/commercials/bumpers/bumpers.json')
AHEAD_HOURS = 48
TOP_UP = 3600   # how often the schedule is extended when nothing else changed
# Raise this when the scheduling rules change: everything after what is on the air is then redone.
RULES = 13
ADS_PER_BREAK = 2
AD_YEARS = (1996, 2005)  # the commercials that air unless the lineup's adYears says otherwise
KEEP_HOURS = 6
# By choice, nothing airs in episode order; every show is shuffled, whatever a lineup's
# "order" says. The in-order code stays for the day it is wanted back.
IN_ORDER = False
FRESH_SHARE = 0.8   # share of a show that must air before one of its episodes may return
HISTORY = 1500      # picks remembered per show
WEATHER_EVERY = 55 * 60   # a channel airs the short forecast about once an hour
WEATHER_FRESH = 3 * 3600   # a forecast older than this is not aired between shows
MASK = (1 << 64) - 1
DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']


def log(*parts):
    print(time.strftime('%Y-%m-%d %H:%M:%S'), *parts, flush=True)


# ---- repeatable randomness (same numbers as the Swift code) -------------------------------
def stable_hash(text):
    value = 0xcbf29ce484222325
    for byte in text.encode('utf-8'):
        value = ((value ^ byte) * 0x100000001b3) & MASK
    return value


class SeededRandom:
    def __init__(self, seed):
        self.state = seed & MASK

    def next(self):
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
        return z ^ (z >> 31)


# ---- Jellyfin ------------------------------------------------------------------------------
def jellyfin(path, params, key):
    url = JELLYFIN.rstrip('/') + path + '?' + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={'Authorization': f'MediaBrowser Token="{key}"', 'Accept': 'application/json'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=60) as response:
        return json.load(response)


def fetch_catalog():
    with open(KEY_FILE, encoding='utf-8') as f:
        key = f.read().strip()
    folders = jellyfin('/Library/MediaFolders', {}, key).get('Items', [])

    def items(kind, item_type, extra):
        rows = []
        for folder in folders:
            if folder.get('CollectionType') != kind:
                continue
            start = 0
            while True:
                page = jellyfin('/Items', dict({'ParentId': folder['Id'], 'IncludeItemTypes': item_type, 'Recursive': 'true',
                                                'EnableImages': 'false', 'EnableUserData': 'false', 'Fields': 'Chapters',
                                                'StartIndex': start, 'Limit': 1000}, **extra), key)
                rows += page.get('Items', [])
                start += len(page.get('Items', []))
                if not page.get('Items') or start >= (page.get('TotalRecordCount') or 0):
                    break
        return rows
    series, movies = {}, {}
    origin = {'Fields': 'OriginalTitle,ProductionLocations,Genres'}
    spoken = {item.get('Name'): original_language(item) for item in items('tvshows', 'Series', origin)}
    for item in items('tvshows', 'Episode', {'IsMissing': 'false'}):
        ticks, season = item.get('RunTimeTicks') or 0, item.get('ParentIndexNumber')
        if not item.get('SeriesName') or ticks <= 600_000_000 or item.get('LocationType') == 'Virtual' or not season or season < 1:
            continue
        series.setdefault(item['SeriesName'], []).append({
            'id': item['Id'], 'series': item['SeriesName'], 'season': season, 'number': item.get('IndexNumber') or 0,
            'title': item.get('Name') or '', 'duration': ticks / 10_000_000,
            'language': spoken.get(item['SeriesName'], 'eng'),
            'marks': break_marks(ticks / 10_000_000, [(c.get('StartPositionTicks') or 0) / 10_000_000 for c in item.get('Chapters') or []])})
    for rows in series.values():
        rows.sort(key=lambda e: (e['season'], e['number'], e['id']))
    found = []
    for item in items('movies', 'Movie', origin):
        ticks = item.get('RunTimeTicks') or 0
        if not item.get('Name') or ticks <= 6_000_000_000 or item.get('LocationType') == 'Virtual':
            continue
        found.append({'id': item['Id'], 'series': item['Name'], 'season': 0, 'number': 0, 'title': item['Name'],
                      'duration': ticks / 10_000_000, 'year': item.get('ProductionYear') or 0,
                      'language': original_language(item)})
    for movie in sorted(found, key=lambda m: (m['year'], m['id'])):
        movies.setdefault(movie['title'], movie)
        if movie['year'] > 0:
            movies[f'{movie["title"]} ({movie["year"]})'] = movie
    if not series:
        raise RuntimeError('Jellyfin returned no episodes')
    return {'series': series, 'movies': movies}


COUNTRY_LANGUAGE = {'Japan': 'jpn', 'South Korea': 'kor', 'Hong Kong': 'zho', 'Hong Kong SAR China': 'zho', 'China': 'zho',
                    'Taiwan': 'zho', 'France': 'fra', 'Germany': 'deu', 'Italy': 'ita', 'Spain': 'spa', 'Mexico': 'spa',
                    'Russia': 'rus', 'Soviet Union': 'rus'}
ENGLISH_SPEAKING = {'United States of America', 'United States', 'United Kingdom', 'Canada', 'Australia', 'New Zealand', 'Ireland'}


def original_language(item):
    """The language a show or movie was made in, as a three-letter code. Jellyfin does not say,
    so this reads the original title's script, then where it was made. English when unsure.
    A show entry in the lineup can overrule it with "language"."""
    title = item.get('OriginalTitle') or ''
    countries = item.get('ProductionLocations') or []
    if any('\u3040' <= c <= '\u30ff' for c in title):
        return 'jpn'
    if any('\uac00' <= c <= '\ud7af' for c in title):
        return 'kor'
    if any('\u0400' <= c <= '\u04ff' for c in title):
        return 'rus'
    if any('\u4e00' <= c <= '\u9fff' for c in title):
        return 'jpn' if 'Japan' in countries else 'zho'
    if any(c in ENGLISH_SPEAKING for c in countries[1:] if c != 'United Kingdom') or (countries and countries[0] in ENGLISH_SPEAKING and countries[0] != 'United Kingdom'):
        return 'eng'
    if 'Japan' in countries and 'Animation' in (item.get('Genres') or []):
        return 'jpn'
    if any(c in ENGLISH_SPEAKING for c in countries):
        return 'eng'
    return COUNTRY_LANGUAGE.get(countries[0], 'eng') if countries else 'eng'


def break_marks(duration, chapters):
    """Where commercial breaks go inside an episode: chapter marks nearest to evenly spaced
    points (two breaks in a half-hour show, four in an hour), never near the start or end.
    An episode without usable chapter marks gets none, and its commercials go at the end."""
    inner = sorted(c for c in chapters if 180 <= c <= duration - 120)
    wanted = 2 if duration < 2100 else 4 if duration < 4500 else 6
    picks = []
    for k in range(1, wanted + 1):
        ideal = duration * k / (wanted + 1)
        free = [c for c in inner if all(abs(c - p) >= 240 for p in picks)]
        if free:
            best = min(free, key=lambda c: abs(c - ideal))
            if abs(best - ideal) <= duration / (wanted + 1) / 2:
                picks.append(best)
    return sorted(round(p, 1) for p in picks)


def load_commercials(lineup):
    """The commercials that may air: the published list with the lineup's changes applied, kept to the wanted years."""
    edits = lineup.get('commercialEdits') or {}
    rows = []
    for ad in read(COMMERCIALS, {}).get('commercials') or []:
        edit = edits.get(ad.get('id')) or {}
        if edit.get('disabled') or not ad.get('file') or not 5 <= (ad.get('duration') or 0) <= 75:
            continue
        rows.append({'id': ad['id'], 'file': ad['file'], 'duration': round(ad['duration'], 1),
                     'decade': edit.get('decade') or ad.get('decade'), 'year': ad.get('year')})
    years = lineup.get('adYears') or []
    first, last = years if len(years) == 2 else AD_YEARS
    wanted = [r for r in rows if r['year'] and first <= r['year'] <= last]
    return wanted or rows


def load_bumpers():
    """The host's short station bumpers, by channel id: {"springfield": [{"file": ..., "duration": ...}]}."""
    rows = read(BUMPERS, {})
    return {k: [b for b in v if b.get('file') and b.get('duration')] for k, v in rows.items() if isinstance(v, list)}


def load_weather(now):
    """What the weather maker last made (see weather/render.mjs), or None when it has made nothing."""
    made = read(WEATHER, {})
    if not made.get('generated'):
        return None
    return {'fresh': now - made['generated'] < WEATHER_FRESH, 'loop': made.get('loop') or 0,
            'dropin': {'file': 'weather/dropin.mp4', 'duration': float(made.get('dropin') or 30)}}


def weather_programs(channel, weather, now):
    """A weather channel is one video that loops all day, shown in the guide as an entry an hour."""
    if not weather:
        return []
    first = int(now - KEEP_HOURS * 3600) // 3600 * 3600
    programs = []
    for t in range(first, int(now + AHEAD_HOURS * 3600), 3600):
        episode = {'id': f'weather-{t}', 'series': channel['name'], 'season': 0, 'number': 0, 'title': 'Local Forecast',
                   'duration': 3600, 'file': 'weather/channel.mp4', 'loop': weather['loop']}
        programs.append({'start': t, 'episodeEnd': t + 3600, 'slotEnd': t + 3600, 'block': 'Local Forecast', 'episode': episode})
    return programs


def ambient_programs(channel, now):
    """An ambient channel (sleep sounds) plays its long videos one after another, round and round,
    with no commercials and no forecast. The round is fixed to the calendar so it never jumps."""
    files = [f for f in channel.get('files') or [] if f.get('duration', 0) > 0]
    cycle = sum(f['duration'] for f in files)
    if not files or cycle <= 0:
        return []
    t = int((now - KEEP_HOURS * 3600) // cycle * cycle)
    programs = []
    while t < now + AHEAD_HOURS * 3600:
        for one in files:
            end = t + int(one['duration'])
            if end >= now - KEEP_HOURS * 3600:
                episode = {'id': f'{channel["id"]}-{t}', 'series': channel['name'], 'season': 0, 'number': 0, 'title': one['title'],
                           'duration': one['duration'], 'file': one['file'], 'loop': one['duration']}
                if channel.get('dim'):
                    episode['dim'] = channel['dim']
                programs.append({'start': t, 'episodeEnd': end, 'slotEnd': end, 'block': 'Ambience', 'episode': episode})
            t = end
    return programs


def break_length(one):
    """A second of quiet before each commercial and after the last."""
    return sum(ad['duration'] + 1 for ad in one['ads']) + 1 if one['ads'] else 0


def plan_breaks(episode, channel, ads, rng):
    """Two commercials back to back at each mark inside the episode, and two after it."""
    # Every channel draws on all the years that air, half from each decade among them, so the
    # larger early-2000s pile does not crowd out the late 1990s. (adDecades is no longer used.)
    groups = {}
    for ad in ads:
        groups.setdefault(ad['decade'], []).append(ad)
    order = sorted(groups)
    used, breaks = set(), []
    for at in list(episode.get('marks') or []) + [episode['duration']]:
        chosen = []
        for _ in range(ADS_PER_BREAK):
            open_groups = [[a for a in groups[d] if a['id'] not in used] for d in order]
            open_groups = [g for g in open_groups if g]
            if not open_groups:
                break
            free = open_groups[rng.next() % len(open_groups)]
            pick = free[rng.next() % len(free)]
            used.add(pick['id'])
            chosen.append({'file': pick['file'], 'duration': pick['duration']})
        breaks.append({'at': round(at, 1), 'ads': chosen})
    return breaks


def pool(catalog, show):
    """The episodes (or movies) one entry of a block can air."""
    if 'movies' in show and show['movies'] is not None:
        seen, rows = set(), []
        for title in show['movies']:
            movie = catalog['movies'].get(title)
            if movie and movie['id'] not in seen:
                seen.add(movie['id'])
                rows.append(movie)
        return rows
    rows = catalog['series'].get(show.get('series'), [])
    seasons = show.get('seasons')
    return [e for e in rows if e['season'] in seasons] if seasons else rows


# ---- scheduling ----------------------------------------------------------------------------
def minutes(text):
    try:
        hour, minute = (int(p) for p in text.split(':'))
    except (ValueError, AttributeError):
        return None
    return hour * 60 + minute if 0 <= hour < 24 and 0 <= minute < 60 else None


def block_at(channel, t):
    local = time.localtime(t)
    minute = local.tm_hour * 60 + local.tm_min
    today, yesterday = DAYS[local.tm_wday], DAYS[(local.tm_wday + 6) % 7]
    for block in channel['blocks']:
        start, end = minutes(block.get('start')), minutes(block.get('end'))
        if start is None or end is None:
            continue
        days = [d.lower() for d in block['days']] if block.get('days') else None
        if start < end:
            if start <= minute < end and (days is None or today in days):
                return block
        else:
            if minute >= start and (days is None or today in days):
                return block
            if minute < end and (days is None or yesterday in days):
                return block
    seen, everything = set(), []
    for block in channel['blocks']:
        for show in block['shows']:
            if show['series'] not in seen:
                seen.add(show['series'])
                everything.append(show)
    return {'name': channel['name'], 'shows': everything}


def round_up(t, step_minutes):
    step = step_minutes * 60
    return -(-(t + 60) // step) * step


def next_start(end, grid, max_filler):
    on_grid = round_up(end, max(1, grid))
    return on_grid if on_grid - end <= max_filler * 60 else round_up(end, 5)


def pick_show(shows, last, rng):
    candidates = [s for s in shows if s['series'] != last] if len(shows) > 1 and last else list(shows)
    total = sum(max(1, s.get('weight') or 1) for s in candidates)
    roll = rng.next() % total
    for show in candidates:
        roll -= max(1, show.get('weight') or 1)
        if roll < 0:
            return show
    return candidates[0]


def pick_episode(show, episodes, state, rng):
    name = show['series']
    if IN_ORDER and show.get('order') == 'sequential' and not show.get('movies'):
        index = state['positions'].get(name, 0) % len(episodes)
        state['positions'][name] = (index + 1) % len(episodes)
        return episodes[index]
    # No episode comes back until most of the show (or movie list) has aired since.
    history = state['recent'].get(name, [])
    memory = int(len(episodes) * FRESH_SHARE) or (1 if len(episodes) > 1 else 0)
    blocked = set(history[-memory:]) if memory else set()
    fresh = [e for e in episodes if e['id'] not in blocked] or episodes
    choice = fresh[rng.next() % len(fresh)]
    history.append(choice['id'])
    state['recent'][name] = history[-HISTORY:]   # kept far longer than it is used, so a redo can step back
    return choice


def generate(channel, catalog, start, until, state, ads=None, weather=None, bumpers=None):
    programs = []
    t = state.get('cursor') or start
    while t < until:
        block = block_at(channel, t)
        candidates = [(s, pool(catalog, s)) for s in block['shows']]
        candidates = [(s, p) for s, p in candidates if p]
        if not candidates:
            t += 1800
            continue
        rng = SeededRandom(stable_hash(f'{channel["id"]}|{int(t)}'))
        show = pick_show([s for s, _ in candidates], state.get('lastSeries'), rng)
        episodes = next(p for s, p in candidates if s is show)
        episode = pick_episode(show, episodes, state, rng)
        if show.get('language'):
            episode = dict(episode, language=show['language'])
        if ads:
            # Breaks at the episode's marks and after it; the next show starts when they end,
            # whatever the clock says.
            breaks = plan_breaks(episode, channel, ads, rng)
            # About once an hour the break after a show (never one inside it) is the short forecast
            # and then one commercial.
            after = t + episode['duration'] + sum(break_length(b) for b in breaks[:-1])
            last = state.get('lastWeather') or 0
            if weather and weather['fresh'] and not 0 <= after - last < WEATHER_EVERY:
                breaks[-1]['ads'] = [dict(weather['dropin'])] + breaks[-1]['ads'][:1]
                # The host introduces the forecast.
                if weather.get('intros'):
                    intro = weather['intros'][rng.next() % len(weather['intros'])]
                    breaks[-1]['ads'].insert(0, {'file': intro['file'], 'duration': intro['duration']})
                state['lastWeather'] = after
            # The channel's bumper is always the last thing before the next show; never the same one twice running.
            if bumpers:
                choices = [b for b in bumpers if b['file'] != state.get('lastBumper')] or bumpers
                pick = choices[rng.next() % len(choices)]
                breaks[-1]['ads'].append({'file': pick['file'], 'duration': pick['duration']})
                state['lastBumper'] = pick['file']
            episode_end = t + episode['duration'] + sum(break_length(b) for b in breaks[:-1])
            slot_end = math.ceil(episode_end + break_length(breaks[-1]))
            programs.append({'start': t, 'episodeEnd': episode_end, 'slotEnd': slot_end, 'block': block['name'],
                             'episode': episode, 'breaks': breaks})
        else:
            # No commercials to air: fill to the next half hour with the channel card, as before.
            episode_end = t + episode['duration']
            slot_end = next_start(episode_end, block.get('gridMinutes') or channel.get('gridMinutes') or 30,
                                  channel.get('maxFillerMinutes') or 16)
            programs.append({'start': t, 'episodeEnd': episode_end, 'slotEnd': slot_end, 'block': block['name'], 'episode': episode})
        state['lastSeries'] = show['series']
        t = slot_end
    state['cursor'] = t
    return programs


def first_start(now):
    local = time.localtime(now)
    six = time.mktime((local.tm_year, local.tm_mon, local.tm_mday, 6, 0, 0, 0, 0, -1))
    return six if six <= now else six - 86400


def fingerprint(channel, forecast=False, bumpers=None):
    mark = json.dumps(channel, sort_keys=True) + f'|rules{RULES}' + ('|forecast' if forecast else '')
    if bumpers:
        mark += '|' + ','.join(sorted(b['file'] for b in bumpers))
    return hashlib.sha256(mark.encode()).hexdigest()[:16]


def rewind(state, dropped, kept, channel, catalog):
    """Puts a channel's memory back to where it stood before the shows in `dropped` were planned.
    Without this, a redo starts from the memory of two days ahead: shows in order jump forward,
    and what aired an hour ago is forgotten and can come round again."""
    if not dropped:
        return
    owner = {}
    for block in channel.get('blocks', []):
        for show in block['shows']:
            for episode in pool(catalog, show):
                owner.setdefault(episode['id'], show)
    for program in dropped:
        show = owner.get(program['episode']['id'])
        if show and show.get('order') == 'sequential' and not show.get('movies') and show['series'] in state['positions']:
            state['positions'][show['series']] = (state['positions'][show['series']] - 1) % len(pool(catalog, show))
    # Take the dropped picks back off the end of each show's history; what really aired stays remembered.
    for program in reversed(dropped):
        show = owner.get(program['episode']['id'])
        history = state['recent'].get(show['series'], []) if show else []
        for i in range(len(history) - 1, -1, -1):
            if history[i] == program['episode']['id']:
                del history[i]
                break
    # What is still on the books as aired is certainly remembered, even if the history was lost or is new.
    aired = {}
    for program in kept:
        show = owner.get(program['episode']['id'])
        if show:
            aired.setdefault(show['series'], []).append(program['episode']['id'])
    for name, ids in aired.items():
        history = state['recent'].get(name, [])
        if history[-len(ids):] != ids:
            state['recent'][name] = [h for h in history if h not in ids] + ids
    last = owner.get(kept[-1]['episode']['id']) if kept else None
    state['lastSeries'] = last['series'] if last else None
    aired = [p for p in kept if any(a['file'].startswith('weather/') for b in p.get('breaks', []) for a in b['ads'])]
    state['lastWeather'] = aired[-1]['episodeEnd'] if aired else 0


def extend(saved, channels, catalog, now, ads=None, weather=None, bumpers=None, top_up=True):
    """Brings every channel up to date. Returns True when anything changed. With top_up False it only
    redoes channels that changed and leaves the rest exactly as they are."""
    before = json.dumps(saved['programs'], sort_keys=True)
    intros = (bumpers or {}).get('weather-intro')
    if weather and intros:
        weather = dict(weather, intros=intros)
    known = {e['id'] for rows in catalog['series'].values() for e in rows} | {m['id'] for m in catalog['movies'].values()}
    for channel in channels:
        ident = channel['id']
        if channel.get('kind') == 'weather':
            saved['programs'][ident] = weather_programs(channel, weather, now)
            continue
        if channel.get('kind') == 'ambient':
            saved['programs'][ident] = ambient_programs(channel, now)
            continue
        state = saved['states'].setdefault(ident, {})
        state.setdefault('positions', {})
        state.setdefault('recent', {})
        programs = saved['programs'].get(ident, [])
        redo = ident not in saved['programs']
        # A forecast that stops being fresh (or comes back) redoes what is ahead, like a changed channel.
        mine = (bumpers or {}).get(ident)
        mark = fingerprint(channel, bool(weather and weather['fresh']), (mine or []) + (intros or []))
        if saved['fingerprints'].get(ident) != mark:
            # The channel changed: what is on now finishes, everything after it is redone.
            rewind(state, [p for p in programs if p['start'] > now], [p for p in programs if p['start'] <= now], channel, catalog)
            programs = [p for p in programs if p['start'] <= now]
            state['cursor'] = programs[-1]['slotEnd'] if programs else None
            saved['fingerprints'][ident] = mark
            redo = True
        # Something scheduled later was removed from Jellyfin: redo from that point.
        for index, program in enumerate(programs):
            if program['start'] > now and program['episode']['id'] not in known:
                rewind(state, programs[index:], programs[:index], channel, catalog)
                programs = programs[:index]
                state['cursor'] = programs[-1]['slotEnd'] if programs else None
                redo = True
                break
        if not (top_up or redo):
            continue
        programs = [p for p in programs if p['slotEnd'] >= now - KEEP_HOURS * 3600]
        if state.get('cursor') and state['cursor'] < now - 12 * 3600:
            state['cursor'] = None
        programs += generate(channel, catalog, first_start(now), now + AHEAD_HOURS * 3600 + TOP_UP, state, ads, weather, mine)
        saved['programs'][ident] = programs
    live = {c['id'] for c in channels}
    for ident in [k for k in saved['programs'] if k not in live]:
        del saved['programs'][ident]   # the channel's place in its shows (states) is kept in case it returns
    return json.dumps(saved['programs'], sort_keys=True) != before


def published(program):
    """A program as the app needs it: without what only this schedule maker uses."""
    episode = {k: v for k, v in program['episode'].items() if k != 'marks' and not (k == 'language' and v == 'eng')}
    episode['duration'] = round(episode['duration'], 2)
    return dict(program, episode=episode, episodeEnd=round(program['episodeEnd'], 2))


def read(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write(path, data, mode=0o644):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def run_once(catalog, now=None, force=False):
    now = now or time.time()
    lineup = read(LINEUP, {})
    channels = lineup.get('channels') or []
    if not channels:
        raise RuntimeError('the lineup has no channels')
    saved = read(STATE, {})
    for key in ('programs', 'states', 'fingerprints'):
        saved.setdefault(key, {})
    top_up = now - (saved.get('toppedUp') or 0) >= TOP_UP or force
    changed = extend(saved, channels, catalog, now, load_commercials(lineup), load_weather(now), load_bumpers(), top_up)
    order = [c['id'] for c in channels]
    if changed or top_up or saved.get('order') != order or not os.path.exists(OUTPUT):
        if top_up:
            saved['toppedUp'] = now
        saved['order'] = order
        write(STATE, saved, 0o600)
        write(OUTPUT, {'generated': int(now), 'timezone': time.strftime('%Z', time.localtime(now)),
                       'channels': {c: [published(p) for p in saved['programs'].get(c, [])] for c in order}})
    return sum(len(saved['programs'].get(c['id'], [])) for c in channels), len(channels)


def main():
    catalog, fetched = read(CATALOG, None), 0
    while True:
        try:
            if time.time() - fetched > 1800:
                try:
                    catalog = fetch_catalog()
                    write(CATALOG, catalog, 0o600)
                    fetched = time.time()
                except Exception as error:   # keep going with the last list Jellyfin gave
                    log('Jellyfin not readable, using the last catalog:', type(error).__name__)
                    fetched = time.time() - 1500
            if catalog:
                programs, channels = run_once(catalog)
                log(f'{channels} channels, {programs} programs scheduled')
            else:
                log('no catalog yet; waiting for Jellyfin')
        except Exception as error:
            log('schedule not updated:', type(error).__name__, error)
        if '--once' in sys.argv:
            return
        time.sleep(120)


if __name__ == '__main__':
    main()
