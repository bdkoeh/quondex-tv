"""The channel tools an agent uses to run QUONDEX TV on someone's behalf.

One file, Python standard library only. Each tool is a small, bounded action: read the lineup, read
what the Jellyfin library has, save or remove one channel, switch commercials on and off, and read
what was actually watched. There is no shell and no general file access; the tools read and write
only fixed file names inside the lineup folder.

Every tool that changes something answers with a preview first. The same call repeated with
"execute": true and the returned "confirmation" does it, so an agent can never save something other
than what it previewed. Whether the change is wanted at all is for the person to say, not the tool.

    python cable_tools.py --list
    python cable_tools.py cable.channels
    python cable_tools.py cable.library '{"kind": "movies", "term": "horror"}'
    python cable_tools.py cable.channel_save '{"channel_json": "{...}"}'

Settings come from a JSON file named by QTV_TOOLS_CONFIG (default: cable_tools.json beside this
file); see cable_tools.example.json. Wrap these functions in whatever your agent speaks (an MCP
server, a tool-calling loop, a chat bot): `Gateway(config).call(name, arguments)` is the whole API.
"""
import hashlib
import hmac
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request


class GatewayError(Exception):
    pass


TOOLS = {}


def tool(name, description, required=(), optional=()):
    def register(fn):
        TOOLS[name] = dict(description=description, required=list(required),
                           optional=list(optional), fn=fn)
        return fn
    return register


def integer(value, minimum=1, maximum=2147483647):
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise GatewayError('Expected an integer in the allowed range')
    return value


def text(value, maximum=250):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise GatewayError('Expected nonempty text within the length limit')
    return value.strip()


def boolean(value):
    if not isinstance(value, bool):
        raise GatewayError('Expected true or false')
    return value


def choice(value, values):
    if not isinstance(value, str) or value not in values:
        raise GatewayError('Choose one of: ' + ', '.join(values))
    return value


def pick(row, fields):
    return {k: row[k] for k in fields.split() if k in row}


WRITE = ('execute', 'confirmation')


CABLE_DIR = '/cable'
CABLE_COMMERCIALS = '/commercials/commercials.full.json'
CABLE_DAYS = ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')
CABLE_DECADES = ('80s', '90s', '00s')
CABLE_LOCK = threading.Lock()


def cable_dir(g):
    return g.config.get('cable_dir', CABLE_DIR)


def cable_write(path, data):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        f.write(json.dumps(data, indent=2, ensure_ascii=False) + '\n')
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def cable_read(path, default=None):
    try:
        with open(path, encoding='utf-8') as f:
            return json.loads(f.read(4 * 1024 * 1024))
    except FileNotFoundError:
        if default is not None:
            return default
        raise GatewayError('Cable files are missing; the lineup folder may not be set up') from None
    except (OSError, ValueError):
        raise GatewayError('A cable file could not be read') from None


def cable_channels(g):
    folder = os.path.join(cable_dir(g), 'channels')
    try:
        names = sorted(n for n in os.listdir(folder) if re.fullmatch(r'\d{2,3}-[a-z0-9-]{2,40}\.json', n))
    except OSError:
        raise GatewayError('Cable files are missing; the lineup folder may not be set up') from None
    rows = [(n, cable_read(os.path.join(folder, n))) for n in names]
    return sorted(rows, key=lambda r: r[1].get('number', 0))


def cable_all_commercials(g):
    rows = cable_read(g.config.get('cable_commercials', CABLE_COMMERCIALS)).get('commercials')
    if not isinstance(rows, list):
        raise GatewayError('The commercials list has an unexpected shape')
    return rows


def cable_edits(g):
    return cable_read(os.path.join(cable_dir(g), 'commercial-edits.json'), default={})


def cable_publish(g):
    """Rewrites the one file the app downloads: every channel plus the commercial changes."""
    lineup = {'updated': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
              'channels': [c for _, c in cable_channels(g)], 'commercialEdits': cable_edits(g)}
    cable_write(os.path.join(cable_dir(g), 'lineup.json'), lineup)
    return lineup['updated']


def cable_keep(g, name):
    """Keeps a dated copy of a channel file before it is replaced or removed."""
    folder = os.path.join(cable_dir(g), 'history')
    os.makedirs(folder, exist_ok=True)
    source = os.path.join(cable_dir(g), 'channels', name)
    with open(source, encoding='utf-8') as f:
        body = f.read()
    with open(os.path.join(folder, time.strftime('%Y%m%dT%H%M%SZ', time.gmtime()) + '-' + name), 'w', encoding='utf-8') as f:
        f.write(body)
    old = sorted(os.listdir(folder))
    for stale in old[:-300]:
        os.remove(os.path.join(folder, stale))


CABLE_LIBRARY_CACHE = {}


def cable_library(g):
    """Series (with real episode counts) and movies from Jellyfin, remembered for five minutes."""
    cached = CABLE_LIBRARY_CACHE.get(id(g))
    if cached and time.time() - cached[0] < 300:
        return cached[1], cached[2]

    def items(kind, fields=''):
        return g.request('jellyfin', 'GET', '/Items', params={
            'Recursive': 'true', 'IncludeItemTypes': kind, 'Limit': 30000, 'Fields': fields,
            'EnableImages': 'false', 'EnableUserData': 'false'}).get('Items', [])
    series, movies = items('Series', 'Genres'), items('Movie', 'Genres')
    counts, seasons, ticks = {}, {}, {}
    for e in items('Episode'):
        name = e.get('SeriesName')
        counts[name] = counts.get(name, 0) + 1
        ticks[name] = ticks.get(name, 0) + (e.get('RunTimeTicks') or 0)
        seasons.setdefault(name, set()).add(e.get('ParentIndexNumber'))
    for r in series:
        name = r.get('Name')
        r['RecursiveItemCount'] = counts.get(name, 0)
        r['ChildCount'] = len(seasons.get(name, ()))
        r['EpisodeMinutes'] = round(ticks.get(name, 0) / 600000000 / counts[name]) if counts.get(name) else None
    CABLE_LIBRARY_CACHE[id(g)] = (time.time(), series, movies)
    return series, movies


def cable_only(row, allowed, where):
    if not isinstance(row, dict):
        raise GatewayError(f'{where} must be an object')
    extra = set(row) - set(allowed)
    if extra:
        raise GatewayError(f'{where} has unknown fields: ' + ', '.join(sorted(extra)))


def cable_time(value, where):
    if not isinstance(value, str) or not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', value):
        raise GatewayError(f'{where} must be a 24-hour time like "21:00"')


def cable_grid(row, where):
    if 'gridMinutes' in row and row['gridMinutes'] not in (5, 10, 15, 20, 30, 60):
        raise GatewayError(f'{where} gridMinutes must be one of 5, 10, 15, 20, 30, 60')


def cable_validate(channel, series_names, movie_names):
    """Checks a whole channel. Returns notes for the caller; raises on anything the app could not use."""
    cable_only(channel, ('number', 'id', 'name', 'tagline', 'color', 'adDecades', 'gridMinutes', 'maxFillerMinutes', 'blocks', 'kind', 'files', 'dim'), 'The channel')
    for field in ('number', 'id', 'name', 'blocks'):
        if field not in channel:
            raise GatewayError('The channel needs ' + field)
    integer(channel['number'], 2, 999)
    if not isinstance(channel['id'], str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{1,39}', channel['id']):
        raise GatewayError('id must be 2 to 40 lowercase letters, digits or dashes')
    text(channel['name'], 40)
    if 'tagline' in channel:
        text(channel['tagline'], 80)
    if 'color' in channel and (not isinstance(channel['color'], str) or not re.fullmatch(r'#[0-9A-Fa-f]{6}', channel['color'])):
        raise GatewayError('color must look like "#E4002B"')
    if 'adDecades' in channel:
        decades = channel['adDecades']
        if not isinstance(decades, list) or not decades or any(d not in CABLE_DECADES for d in decades):
            raise GatewayError('adDecades must be a list from: ' + ', '.join(CABLE_DECADES))
    cable_grid(channel, 'The channel')
    if 'maxFillerMinutes' in channel:
        integer(channel['maxFillerMinutes'], 4, 30)
    blocks = channel['blocks']
    if 'kind' in channel:
        # The weather channel: one forecast video the home server remakes every hour. It has no shows.
        if channel['kind'] not in ('weather', 'ambient') or blocks != []:
            raise GatewayError('kind can only be "weather" or "ambient", and such a channel has "blocks": []')
        if channel['kind'] == 'weather':
            if 'files' in channel or 'dim' in channel:
                raise GatewayError('files and dim belong to an ambient channel only')
            return ['A weather channel plays the hourly forecast video; it has no shows to choose.'], 0
        # An ambient channel: long videos kept beside the commercials, played in turn with no commercials.
        files = channel.get('files')
        if not isinstance(files, list) or not 1 <= len(files) <= 20:
            raise GatewayError('An ambient channel needs "files": 1 to 20 videos')
        for one in files:
            cable_only(one, ('file', 'title', 'duration'), 'A video')
            if not isinstance(one.get('file'), str) or not re.fullmatch(r'ambient/[A-Za-z0-9][A-Za-z0-9._-]{0,60}\.mp4', one['file']):
                raise GatewayError('file must look like "ambient/name.mp4"')
            text(one.get('title'), 60)
            if isinstance(one.get('duration'), bool) or not isinstance(one.get('duration'), (int, float)) or not 60 <= one['duration'] <= 86400:
                raise GatewayError('duration is the length of the video in seconds, 60 to 86400')
        if 'dim' in channel and (isinstance(channel['dim'], bool) or not isinstance(channel['dim'], (int, float)) or not 0 <= channel['dim'] <= 0.9):
            raise GatewayError('dim is how much to darken the picture, 0 to 0.9')
        return ['An ambient channel plays its videos in turn with no commercials.'], 0
    if 'files' in channel or 'dim' in channel:
        raise GatewayError('files and dim belong to an ambient channel only')
    if not isinstance(blocks, list) or not 1 <= len(blocks) <= 24:
        raise GatewayError('blocks must be a list of 1 to 24 blocks')
    notes, shows_total, covered = [], 0, set()
    for block in blocks:
        cable_only(block, ('name', 'days', 'start', 'end', 'gridMinutes', 'shows'), 'A block')
        for field in ('name', 'start', 'end', 'shows'):
            if field not in block:
                raise GatewayError('Every block needs name, start, end and shows')
        where = 'Block "' + text(block['name'], 40) + '"'
        cable_time(block['start'], where + ' start')
        cable_time(block['end'], where + ' end')
        cable_grid(block, where)
        days = block.get('days', list(CABLE_DAYS))
        if not isinstance(days, list) or not days or any(d not in CABLE_DAYS for d in days):
            raise GatewayError(where + ' days must be a list from: ' + ', '.join(CABLE_DAYS))
        start = int(block['start'][:2]) * 60 + int(block['start'][3:])
        end = int(block['end'][:2]) * 60 + int(block['end'][3:])
        length = (end - start - 1) % 1440 + 1
        for day in days:
            base = CABLE_DAYS.index(day) * 1440 + start
            covered.update((base + m) % 10080 for m in range(0, length, 5))
        shows = block['shows']
        if not isinstance(shows, list) or not 1 <= len(shows) <= 80:
            raise GatewayError(where + ' needs 1 to 80 shows')
        labels = set()
        for show in shows:
            cable_only(show, ('series', 'movies', 'order', 'weight', 'seasons'), 'A show in ' + where)
            label = text(show.get('series'), 120)
            if label in labels:
                raise GatewayError(f'{where} lists "{label}" twice')
            labels.add(label)
            if 'weight' in show:
                integer(show['weight'], 1, 20)
            if 'order' in show and show['order'] not in ('shuffle', 'sequential'):
                raise GatewayError('order is "shuffle" or "sequential"')
            if 'movies' in show:
                movies = show['movies']
                if not isinstance(movies, list) or not 1 <= len(movies) <= 300 or any(not isinstance(m, str) for m in movies):
                    raise GatewayError(where + ': movies must be a list of 1 to 300 titles')
                missing = [m for m in movies if m not in movie_names]
                if missing:
                    raise GatewayError('Not in the Jellyfin movie library (use cable.library kind=movies for exact titles): ' + '; '.join(missing[:15]))
                if 'seasons' in show or show.get('order') == 'sequential':
                    raise GatewayError('A movie list takes no seasons and is always shuffled')
                if len(movies) < 8:
                    notes.append(f'{where}: only {len(movies)} movies in "{label}", so they will repeat often')
            else:
                if label not in series_names:
                    raise GatewayError(f'"{label}" is not a series in Jellyfin (use cable.library for exact names)')
                if 'seasons' in show:
                    seasons = show['seasons']
                    if not isinstance(seasons, list) or not seasons or any(isinstance(n, bool) or not isinstance(n, int) or not 0 <= n <= 99 for n in seasons):
                        raise GatewayError('seasons must be a list of season numbers')
                if series_names[label] == 0:
                    notes.append(f'"{label}" has no episodes in Jellyfin yet and will be skipped')
            shows_total += 1
    if len(covered) < 2016:
        notes.append('Some hours of the week have no block; the channel then airs anything from any of its blocks')
    return notes, shows_total


def cable_summary(channel):
    return {'number': channel.get('number'), 'id': channel.get('id'), 'name': channel.get('name'),
            'tagline': channel.get('tagline'), 'adDecades': channel.get('adDecades'),
            'blocks': [{'name': b.get('name'), 'days': b.get('days', 'every day'), 'start': b.get('start'), 'end': b.get('end'),
                        'shows': len(b.get('shows', []))} for b in channel.get('blocks', [])]}


@tool('cable.status', 'QUONDEX TV overview: channels on the air, commercials available and switched off, when the lineup was last published.')
def cable_status(g, a):
    rows = cable_channels(g)
    spots, edits = cable_all_commercials(g), cable_edits(g)
    off = sum(1 for e in edits.values() if e.get('disabled'))
    lineup = cable_read(os.path.join(cable_dir(g), 'lineup.json'), default={})
    return {'channels': len(rows), 'channel_numbers': [c.get('number') for _, c in rows],
            'commercials_total': len(spots), 'commercials_switched_off': off,
            'commercials_by_decade': {d: sum(1 for s in spots if edits.get(s['id'], {}).get('decade', s.get('decade')) == d) for d in CABLE_DECADES},
            'commercials_changed': len(edits), 'lineup_published': lineup.get('updated'),
            'note': 'The Apple TV app picks up a published lineup within about 10 minutes, or when it is opened.'}


@tool('cable.channels', 'List every QUONDEX TV channel with its blocks (no show lists).')
def cable_channel_list(g, a):
    return {'channels': [cable_summary(c) for _, c in cable_channels(g)]}


@tool('cable.channel', 'Read one channel in full, by its id from cable.channels. The result is the exact object cable.channel_save takes.', ('channel',))
def cable_channel(g, a):
    ident = text(a['channel'], 40)
    for _, channel in cable_channels(g):
        if channel.get('id') == ident:
            return {'channel': channel}
    raise GatewayError('No channel has that id')


@tool('cable.library', 'What Jellyfin has to program with. kind is series (default) or movies. Returns exact names, year, genres, and episode count or runtime minutes. Optional term filters by name or genre.', (), ('kind', 'term', 'offset', 'limit'))
def cable_library_tool(g, a):
    kind = choice(a.get('kind', 'series'), ('series', 'movies'))
    series, movies = cable_library(g)
    rows = []
    for r in (series if kind == 'series' else movies):
        row = {'name': r.get('Name'), 'year': r.get('ProductionYear'), 'genres': r.get('Genres') or []}
        if kind == 'series':
            row['episodes'] = r.get('RecursiveItemCount')
            row['seasons'] = r.get('ChildCount')
            row['episode_minutes'] = r.get('EpisodeMinutes')
        else:
            row['minutes'] = round((r.get('RunTimeTicks') or 0) / 600000000)
        rows.append(row)
    if 'term' in a:
        term = text(a['term'], 60).lower()
        rows = [r for r in rows if term in (r['name'] or '').lower() or any(term in x.lower() for x in r['genres'])]
    rows.sort(key=lambda r: (r['name'] or '').lower())
    offset, limit = integer(a.get('offset', 0), 0), integer(a.get('limit', 100), 1, 300)
    if kind == 'series':
        used = {}
        for _, channel in cable_channels(g):
            for block in channel.get('blocks', []):
                for show in block.get('shows', []):
                    if 'movies' not in show:
                        used.setdefault(show.get('series'), set()).add(channel.get('number'))
        for r in rows:
            r['on_channels'] = sorted(used.get(r['name'], []))
    return {'kind': kind, 'total': len(rows), 'items': rows[offset:offset + limit]}


@tool('cable.channel_save', 'Preview/save one whole channel: creates it when its id is new, replaces it otherwise. channel_json is the full channel object as JSON text (read the current one with cable.channel first). Every series and movie title is checked against Jellyfin.', ('channel_json',), WRITE)
def cable_channel_save(g, a):
    raw = a['channel_json']
    if not isinstance(raw, str) or not 2 <= len(raw) <= 200000:
        raise GatewayError('channel_json must be JSON text under 200,000 characters')
    try:
        channel = json.loads(raw)
    except ValueError:
        raise GatewayError('channel_json is not valid JSON') from None
    series, movies = cable_library(g)
    series_names = {r.get('Name'): (r.get('RecursiveItemCount') or 0) for r in series}
    movie_names = set()
    for r in movies:
        movie_names.add(r.get('Name'))
        movie_names.add(f'{r.get("Name")} ({r.get("ProductionYear")})')
    notes, shows_total = cable_validate(channel, series_names, movie_names)
    with CABLE_LOCK:
        rows = cable_channels(g)
        previous = next((n for n, c in rows if c.get('id') == channel['id']), None)
        clash = next((c for _, c in rows if c.get('number') == channel['number'] and c.get('id') != channel['id']), None)
        if clash:
            raise GatewayError(f'Channel number {channel["number"]} is already "{clash.get("name")}"')
        if previous is None and len(rows) >= 60:
            raise GatewayError('The lineup is limited to 60 channels')
        digest = hashlib.sha256(json.dumps(channel, sort_keys=True).encode()).hexdigest()[:10]
        kind = 'REPLACE' if previous else 'CREATE'
        confirm = f'{kind} channel {channel["number"]} {channel["id"]}: {channel["name"]} blocks={len(channel["blocks"])} shows={shows_total} check={digest}'

        def write():
            name = f'{channel["number"]:02d}-{channel["id"]}.json'
            if previous:
                cable_keep(g, previous)
                if previous != name:
                    os.remove(os.path.join(cable_dir(g), 'channels', previous))
            cable_write(os.path.join(cable_dir(g), 'channels', name), channel)
            return {'saved': name, 'published': cable_publish(g), 'notes': notes}
        result = g.mutate(a, confirm, write)
    if result.get('preview'):
        result['summary'] = cable_summary(channel)
        result['notes'] = notes
    return result


@tool('cable.channel_delete', 'Preview/remove one channel from the lineup by id. A dated copy is kept on the server.', ('channel',), WRITE)
def cable_channel_delete(g, a):
    ident = text(a['channel'], 40)
    with CABLE_LOCK:
        rows = cable_channels(g)
        found = next(((n, c) for n, c in rows if c.get('id') == ident), None)
        if not found:
            raise GatewayError('No channel has that id')
        if len(rows) <= 1:
            raise GatewayError('The last channel cannot be removed')
        name, channel = found

        def remove():
            cable_keep(g, name)
            os.remove(os.path.join(cable_dir(g), 'channels', name))
            return {'removed': name, 'published': cable_publish(g)}
        return g.mutate(a, f'DELETE channel {channel.get("number")} {ident}: {channel.get("name")}', remove)


def cable_spot(spot, edit):
    row = {'id': spot['id'], 'title': edit.get('title', spot.get('title')), 'decade': edit.get('decade', spot.get('decade')),
           'seconds': spot.get('duration'), 'source': spot.get('source'), 'on': not edit.get('disabled', False)}
    if edit:
        row['changed'] = sorted(edit)
        if 'title' in edit:
            row['original_title'] = spot.get('title')
    return row


@tool('cable.commercials', 'List/search the retro commercials. Optional: decade (80s, 90s or 00s), term (in title or source), state (all, on, off, changed), offset, limit.', (), ('decade', 'term', 'state', 'offset', 'limit'))
def cable_commercials(g, a):
    edits = cable_edits(g)
    rows = [cable_spot(s, edits.get(s['id'], {})) for s in cable_all_commercials(g)]
    if 'decade' in a:
        decade = choice(a['decade'], CABLE_DECADES)
        rows = [r for r in rows if r['decade'] == decade]
    if 'term' in a:
        term = text(a['term'], 60).lower()
        rows = [r for r in rows if term in (r['title'] or '').lower() or term in (r['source'] or '').lower()]
    state = choice(a.get('state', 'all'), ('all', 'on', 'off', 'changed'))
    if state != 'all':
        rows = [r for r in rows if (state == 'changed' and 'changed' in r) or (state == 'on' and r['on']) or (state == 'off' and not r['on'])]
    offset, limit = integer(a.get('offset', 0), 0), integer(a.get('limit', 50), 1, 200)
    return {'total': len(rows), 'items': rows[offset:offset + limit]}


@tool('cable.commercial_edit', 'Preview/change up to 100 commercials at once. ids is a comma-separated list from cable.commercials. action: off (stop airing), on, decade (value 80s, 90s or 00s), title (value is the new title; one id only), reset (undo every change to them). Files are never deleted.', ('ids', 'action'), ('value',) + WRITE)
def cable_commercial_edit(g, a):
    ids = [i.strip() for i in text(a['ids'], 2000).split(',') if i.strip()]
    action = choice(a['action'], ('off', 'on', 'decade', 'title', 'reset'))
    if not 1 <= len(ids) <= 100 or len(set(ids)) != len(ids):
        raise GatewayError('Give 1 to 100 different ids')
    known = {s['id']: s for s in cable_all_commercials(g)}
    unknown = [i for i in ids if i not in known]
    if unknown:
        raise GatewayError('Unknown commercial ids: ' + ', '.join(unknown[:10]))
    value = None
    if action == 'decade':
        value = choice(a.get('value'), CABLE_DECADES)
    elif action == 'title':
        if len(ids) != 1:
            raise GatewayError('Retitle one commercial at a time')
        value = text(a.get('value'), 120)
    elif 'value' in a:
        raise GatewayError('value is only for decade and title')
    digest = hashlib.sha256(','.join(sorted(ids)).encode()).hexdigest()[:10]
    sample = '; '.join(str(known[i].get('title'))[:40] for i in ids[:3])
    confirm = f'COMMERCIALS {action}{" " + value if value else ""} x{len(ids)} check={digest}: {sample}'

    def write():
        with CABLE_LOCK:
            edits = cable_edits(g)
            for ident in ids:
                edit = dict(edits.get(ident, {}))
                if action == 'off':
                    edit['disabled'] = True
                elif action == 'on':
                    edit.pop('disabled', None)
                elif action == 'reset':
                    edit = {}
                else:
                    edit[action] = value
                    if value == known[ident].get(action):
                        edit.pop(action)
                if edit:
                    edits[ident] = edit
                else:
                    edits.pop(ident, None)
            cable_write(os.path.join(cable_dir(g), 'commercial-edits.json'), edits)
            return {'changed': len(ids), 'published': cable_publish(g)}
    return g.mutate(a, confirm, write)


CABLE_VIEWING = '/viewing/watch.log'


@tool('cable.viewing', 'What was actually watched on QUONDEX TV, from the Apple TV app\'s own reports: minutes per channel, per show and per hour of day, quick flick-pasts, channels never watched, and recent lineup changes to compare against. days is 1 to 90 (default 14). Read-only.', (), ('days',))
def cable_viewing(g, a):
    days = integer(a.get('days', 14), 1, 90)
    path = g.config.get('cable_viewing', CABLE_VIEWING)
    try:
        size = os.path.getsize(path)
        with open(path, 'rb') as f:
            f.seek(max(0, size - 16 * 1024 * 1024))
            lines = f.read().decode('utf-8', 'replace').splitlines()
    except OSError:
        lines = []
    since = time.time() - days * 86400
    channels, shows, hours, dates = {}, {}, {}, {}
    total = last = 0
    for line in lines:
        try:
            row = json.loads(line)
            when = float(row['t'])
            seconds = int(row['s'])
        except (ValueError, KeyError, TypeError):
            continue
        if when < since or not 0 < seconds <= 900:
            continue
        field = lambda k: urllib.parse.unquote_plus(str(row.get(k, '')))[:120]
        channel, series, kind, why = field('ch'), field('series'), field('kind'), field('why')
        if not re.fullmatch(r'[a-z0-9-]{2,40}', channel):
            continue
        last = max(last, when)
        c = channels.setdefault(channel, {'channel': channel, 'minutes': 0, 'ad_minutes': 0, 'visits': 0, 'flick_pasts': 0, 'last_watched': 0})
        c['last_watched'] = max(c['last_watched'], when)
        if why in ('leave', 'close'):
            c['visits'] += 1
            c['_stay'] = c.get('_stay', 0) + seconds
            if c['_stay'] < 90:
                c['flick_pasts'] += 1
            c['_stay'] = 0
        else:
            c['_stay'] = c.get('_stay', 0) + seconds
        if kind == 'ads':
            c['ad_minutes'] += seconds / 60
            continue
        c['minutes'] += seconds / 60
        total += seconds
        key = (channel, series)
        s = shows.setdefault(key, {'series': series, 'channel': channel, 'kind': kind, 'block': field('block'), 'minutes': 0})
        s['minutes'] += seconds / 60
        local = time.localtime(when)
        hours[local.tm_hour] = hours.get(local.tm_hour, 0) + seconds / 60
        day = time.strftime('%Y-%m-%d %a', local)
        dates[day] = dates.get(day, 0) + seconds / 60
    stamp = lambda t: time.strftime('%Y-%m-%d %H:%M', time.localtime(t)) if t else None
    lineup = [c for _, c in cable_channels(g)]
    names = {c.get('id'): c.get('name') for c in lineup}
    rows = []
    for c in channels.values():
        c.pop('_stay', None)
        c.update(name=names.get(c['channel'], '(removed channel)'), minutes=round(c['minutes']), ad_minutes=round(c['ad_minutes']), last_watched=stamp(c['last_watched']))
        rows.append(c)
    rows.sort(key=lambda c: -c['minutes'])
    top = sorted(shows.values(), key=lambda s: -s['minutes'])[:40]
    for s in top:
        s['minutes'] = round(s['minutes'])
    changes = []
    try:
        for name in sorted(os.listdir(os.path.join(cable_dir(g), 'history')))[-40:]:
            m = re.fullmatch(r'(\d{8})T(\d{4})\d\dZ-\d+-(.+)\.json', name)
            if m:
                changes.append(f'{m.group(1)} {m.group(2)} UTC: {m.group(3)} replaced or removed')
    except OSError:
        pass
    return {'days': days, 'timezone': time.strftime('%Z'), 'total_minutes': round(total / 60), 'last_report': stamp(last),
            'reports_started': '2026-12-29',
            'note': 'Minutes are time on screen for shows and movies; ad_minutes are commercial breaks. A flick-past is a stay under 90 seconds. No data for a period can simply mean the TV app was not used or is an older build.',
            'channels': rows, 'never_watched': [{'channel': c.get('id'), 'name': c.get('name')} for c in lineup if c.get('id') not in channels],
            'top_shows': top, 'minutes_by_hour': {f'{h:02d}': round(m) for h, m in sorted(hours.items())},
            'minutes_by_day': {d: round(m) for d, m in sorted(dates.items())}, 'lineup_changes': changes}


@tool('cable.jellyfin_history', 'What the viewer has watched in Jellyfin itself (their own account, outside QUONDEX TV): per series how many episodes were played and when last, movies played, and favourites. A taste signal for programming. Optional days limits it to things played in the last N days (1 to 3650). Read-only.', (), ('days',))
def cable_jellyfin_history(g, a):
    wanted = g.config.get('cable_jellyfin_user', '')
    user = next((u for u in g.request('jellyfin', 'GET', '/Users') if str(u.get('Name', '')).lower() == wanted), None)
    if not user or not re.fullmatch(r'[0-9a-f]{32}', str(user.get('Id', ''))):
        raise GatewayError('Set cable_jellyfin_user to the name of the Jellyfin account to read')
    cutoff = None
    if 'days' in a:
        cutoff = time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(time.time() - integer(a['days'], 1, 3650) * 86400))

    def items(kind, filters):
        return g.request('jellyfin', 'GET', f'/Users/{user["Id"]}/Items', params={
            'Recursive': 'true', 'IncludeItemTypes': kind, 'Filters': filters, 'Limit': 30000,
            'EnableImages': 'false', 'Fields': 'Genres'}).get('Items', [])

    def played(row):
        return ((row.get('UserData') or {}).get('LastPlayedDate') or '')[:19]
    series_rows, _ = cable_library(g)
    totals = {r.get('Name'): r.get('RecursiveItemCount') for r in series_rows}
    shows = {}
    for e in items('Episode', 'IsPlayed'):
        when = played(e)
        if cutoff and when < cutoff:
            continue
        name = e.get('SeriesName')
        row = shows.setdefault(name, {'series': name, 'episodes_played': 0, 'episodes_in_library': totals.get(name), 'last_played': ''})
        row['episodes_played'] += 1
        row['last_played'] = max(row['last_played'], when)
    movies = [{'movie': m.get('Name'), 'year': m.get('ProductionYear'), 'genres': m.get('Genres') or [], 'last_played': played(m)}
              for m in items('Movie', 'IsPlayed') if not cutoff or played(m) >= cutoff]
    favourites = [{'name': f.get('Name'), 'type': f.get('Type')} for f in items('Series,Movie', 'IsFavorite')]
    in_progress = [{'name': r.get('SeriesName') or r.get('Name'), 'type': r.get('Type')} for r in items('Episode,Movie', 'IsResumable')][:40]
    return {'account': wanted, 'played_since': cutoff,
            'note': 'Jellyfin only knows what was played through Jellyfin apps. QUONDEX TV never marks anything as played, so the two histories do not overlap; use cable.viewing for the cable side.',
            'series': sorted(shows.values(), key=lambda r: r['last_played'], reverse=True),
            'movies': sorted(movies, key=lambda r: r['last_played'], reverse=True)[:300],
            'favourites': favourites, 'in_progress': in_progress}


CABLE_SCHEDULE = '/schedule/schedule.json'


@tool('cable.schedule', 'What is on QUONDEX TV now and next, from the schedule made on the home server that every Apple TV follows. Optional channel (an id from cable.channels; left out means every channel) and hours ahead (1 to 48, default 3). Times are local time. Read-only: the schedule itself is changed only by changing channels.', (), ('channel', 'hours'))
def cable_schedule(g, a):
    hours = integer(a.get('hours', 3), 1, 48)
    data = cable_read(g.config.get('cable_schedule', CABLE_SCHEDULE))
    rows = data.get('channels')
    if not isinstance(rows, dict):
        raise GatewayError('The schedule has an unexpected shape')
    now = time.time()
    age = int(now - (data.get('generated') or 0))
    names = {c.get('id'): c for _, c in cable_channels(g)}
    wanted = [text(a['channel'], 40)] if 'channel' in a else [c for c in names if c in rows]
    if 'channel' in a and wanted[0] not in rows:
        raise GatewayError('No scheduled channel has that id')
    clock = lambda t: time.strftime('%a %H:%M', time.localtime(t))
    out = []
    for ident in wanted:
        listing = []
        for p in rows[ident]:
            if p['slotEnd'] <= now or p['start'] >= now + hours * 3600:
                continue
            e = p.get('episode') or {}
            movie = bool(e.get('year'))
            listing.append({'start': clock(p['start']), 'ends': clock(p['episodeEnd']), 'next_starts': clock(p['slotEnd']),
                            'on_now': p['start'] <= now, 'block': p.get('block'),
                            'title': e.get('series'), 'kind': 'movie' if movie else 'show',
                            'episode': None if movie else f'S{e.get("season")}E{e.get("number")} {e.get("title", "")}'.strip()})
        out.append({'channel': ident, 'number': (names.get(ident) or {}).get('number'), 'name': (names.get(ident) or {}).get('name'), 'programs': listing})
    return {'now': clock(now), 'timezone': data.get('timezone'), 'schedule_age_seconds': age, 'stale': age > 1800,
            'note': 'A changed channel keeps what is on now and is rescheduled after it within a few minutes.', 'channels': out}


class Gateway:
    """Holds the settings, talks to Jellyfin (read-only), and runs one tool at a time."""

    def __init__(self, config):
        self.config = config

    def request(self, service, method, path, data=None, params=None):
        if service != 'jellyfin' or method != 'GET' or not path.startswith('/') or '://' in path or '..' in path:
            raise GatewayError('Only reads from Jellyfin are allowed')
        try:
            with open(self.config['jellyfin_key_file'], encoding='utf-8-sig') as f:
                key = f.read().strip()
        except (OSError, KeyError):
            raise GatewayError('Set jellyfin_key_file to a file holding a Jellyfin API key') from None
        url = self.config.get('jellyfin', 'http://localhost:8096').rstrip('/') + path
        if params:
            url += '?' + urllib.parse.urlencode(params)
        request = urllib.request.Request(url, headers={'Accept': 'application/json', 'Authorization': f'MediaBrowser Token="{key}"'})
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=35) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as e:
            raise GatewayError(f'Jellyfin returned HTTP {e.code}') from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            raise GatewayError('Jellyfin is unreachable or gave an unreadable answer') from None

    def mutate(self, args, confirmation, operation):
        if not boolean(args.get('execute', False)):
            return {'preview': True, 'confirmation': confirmation,
                    'instruction': 'Execute only for an explicit request from the person. Repeat the same arguments with execute=true and this confirmation.'}
        if not hmac.compare_digest(str(args.get('confirmation', '')), confirmation):
            raise GatewayError('Confirmation does not match the current target; obtain a fresh preview')
        return operation()

    def call(self, name, args):
        if not isinstance(name, str) or name not in TOOLS:
            raise GatewayError('Tool not available')
        spec = TOOLS[name]
        if not isinstance(args, dict) or set(args) - set(spec['required'] + spec['optional']):
            raise GatewayError('Unknown arguments; see --list')
        if set(spec['required']) - set(args):
            raise GatewayError('Missing required arguments: ' + ', '.join(spec['required']))
        return spec['fn'](self, args)


def main():
    if len(sys.argv) < 2 or sys.argv[1] == '--list':
        for name, spec in TOOLS.items():
            print(f"{name}  required={spec['required']} optional={spec['optional']}\n    {spec['description']}")
        return
    path = os.environ.get('QTV_TOOLS_CONFIG', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cable_tools.json'))
    try:
        with open(path, encoding='utf-8') as f:
            config = json.load(f)
        result = Gateway(config).call(sys.argv[1], json.loads(sys.argv[2]) if len(sys.argv) > 2 else {})
    except (OSError, ValueError) as error:
        sys.exit(f'Could not read the settings or the arguments: {error}')
    except GatewayError as error:
        sys.exit(f'Refused: {error}')
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
