import math
import json, os, tempfile, time, unittest
os.environ['TZ'] = 'America/Los_Angeles'
if hasattr(time, 'tzset'):
    time.tzset()
import scheduler as s


def catalog():
    eps = lambda name, n, minutes: [{'id': f'{name}{i}', 'series': name, 'season': 1, 'number': i, 'title': f'E{i}', 'duration': minutes * 60} for i in range(1, n + 1)]
    movie = {'id': 'm1', 'series': 'House', 'season': 0, 'number': 0, 'title': 'House', 'duration': 5280, 'year': 1977}
    return {'series': {'A': eps('A', 10, 22), 'B': eps('B', 30, 44)}, 'movies': {'House': movie, 'House (1977)': movie}}


CHANNEL = {'number': 2, 'id': 'one', 'name': 'One', 'blocks': [
    {'name': 'Night', 'start': '21:00', 'end': '02:00', 'shows': [{'series': 'B', 'order': 'sequential'}]},
    {'name': 'Day', 'start': '00:00', 'end': '00:00', 'shows': [{'series': 'A'}, {'series': 'Films', 'movies': ['House (1977)']}, {'series': 'Missing'}]}]}


class Tests(unittest.TestCase):
    def setUp(self):
        s.IN_ORDER = True    # most tests lean on the in-order code for a predictable schedule

    def test_nothing_airs_in_order_any_more(self):
        s.IN_ORDER = False
        channel = {'number': 2, 'id': 'r', 'name': 'r', 'blocks': [{'name': 'Day', 'start': '00:00', 'end': '00:00', 'shows': [{'series': 'B', 'order': 'sequential'}]}]}
        programs = s.generate(channel, catalog(), 1798603200, 1798603200 + 12 * 3600, {'positions': {}, 'recent': {}})
        numbers = [p['episode']['number'] for p in programs]
        self.assertNotEqual(numbers[:6], [1, 2, 3, 4, 5, 6])
        self.assertEqual(len(set(numbers[:10])), 10)

    def test_between_top_ups_nothing_changes_unless_a_channel_does(self):
        now, saved = 1798603200 + 3600, {'programs': {}, 'states': {}, 'fingerprints': {}}
        self.assertTrue(s.extend(saved, [CHANNEL], catalog(), now))
        before = json.dumps(saved, sort_keys=True)
        self.assertFalse(s.extend(saved, [CHANNEL], catalog(), now + 120, top_up=False))
        self.assertEqual(json.dumps(saved, sort_keys=True), before)
        # A changed channel is redone at once, and still reaches two days ahead.
        self.assertTrue(s.extend(saved, [dict(CHANNEL, tagline='new')], catalog(), now + 240, top_up=False))
        self.assertGreaterEqual(saved['programs']['one'][-1]['slotEnd'], now + 240 + s.AHEAD_HOURS * 3600)
        # A new channel is filled at once too.
        self.assertTrue(s.extend(saved, [dict(CHANNEL, tagline='new'), dict(CHANNEL, id='two')], catalog(), now + 360, top_up=False))
        self.assertGreater(len(saved['programs']['two']), 20)

    def test_the_published_copy_leaves_out_what_the_app_never_reads(self):
        program = {'start': 1, 'episodeEnd': 2.123456, 'slotEnd': 3, 'block': 'b',
                   'episode': {'id': 'x', 'series': 'A', 'duration': 1320.123456, 'marks': [300.0], 'language': 'eng'}}
        out = s.published(program)
        self.assertEqual(out['episode'], {'id': 'x', 'series': 'A', 'duration': 1320.12})
        self.assertEqual(program['episode']['marks'], [300.0])
        self.assertEqual(s.published(dict(program, episode=dict(program['episode'], language='jpn')))['episode']['language'], 'jpn')

    def test_hash_and_random_match_the_app(self):
        # Values produced by the Swift stableHash and SeededRandom for the same input.
        self.assertEqual(s.stable_hash(''), 0xcbf29ce484222325)
        self.assertEqual(s.stable_hash('a'), 0xaf63dc4c8601ec8c)
        self.assertEqual(s.SeededRandom(0).next(), 0xE220A8397B1DCDAF)

    def test_programs_are_back_to_back_and_on_the_grid(self):
        state = {'positions': {}, 'recent': {}}
        start = 1798603200  # a whole half hour
        programs = s.generate(CHANNEL, catalog(), start, start + 86400, state)
        self.assertGreater(len(programs), 20)
        for a, b in zip(programs, programs[1:]):
            self.assertEqual(a['slotEnd'], b['start'])
            self.assertGreater(a['slotEnd'], a['episodeEnd'])
            self.assertLessEqual(a['slotEnd'] - a['episodeEnd'], 16 * 60 + 60)
            self.assertEqual(a['start'] % 300, 0)
        night = [p for p in programs if p['block'] == 'Night']
        self.assertEqual([p['episode']['number'] for p in night[:3]], [1, 2, 3])
        self.assertTrue(any(p['episode']['id'] == 'm1' for p in programs))

    def test_same_input_gives_same_schedule_and_changes_keep_what_is_on(self):
        now = 1798610000
        one, two = {'programs': {}, 'states': {}, 'fingerprints': {}}, {'programs': {}, 'states': {}, 'fingerprints': {}}
        s.extend(one, [CHANNEL], catalog(), now)
        s.extend(two, [CHANNEL], catalog(), now)
        self.assertEqual(one['programs'], two['programs'])
        on_air = next(p for p in one['programs']['one'] if p['start'] <= now < p['slotEnd'])
        changed = json.loads(json.dumps(CHANNEL))
        changed['blocks'][1]['shows'] = [{'series': 'B'}]
        s.extend(one, [changed], catalog(), now)
        self.assertIn(on_air, one['programs']['one'])
        later = [p for p in one['programs']['one'] if p['start'] > now and p['block'] == 'Day']
        self.assertTrue(later and all(p['episode']['series'] == 'B' for p in later))
        self.assertGreater(one['programs']['one'][-1]['slotEnd'], now + 47 * 3600)

    def test_removed_episode_is_rescheduled_and_dropped_channels_leave(self):
        now = 1798610000
        saved = {'programs': {}, 'states': {}, 'fingerprints': {}}
        s.extend(saved, [CHANNEL], catalog(), now)
        smaller = catalog()
        del smaller['series']['A']
        s.extend(saved, [CHANNEL], smaller, now + 60)
        self.assertFalse([p for p in saved['programs']['one'] if p['start'] > now + 60 and p['episode']['series'] == 'A'])
        s.extend(saved, [dict(CHANNEL, id='two')], catalog(), now + 120)
        self.assertEqual(list(saved['programs']), ['two'])


    def test_a_redo_does_not_skip_ahead_or_repeat_what_just_aired(self):
        now = 1798610000
        cat = catalog()
        cat['series']['A'] = [{'id': f'A{i}', 'series': 'A', 'season': 1, 'number': i, 'title': f'E{i}', 'duration': 660} for i in range(1, 51)]
        cat['series']['B'] = [dict(e, duration=1320) for e in cat['series']['B']] * 1
        for name, show in (('rand', {'series': 'A'}), ('seq', {'series': 'B', 'order': 'sequential'})):
            channel = {'number': 2, 'id': name, 'name': name, 'blocks': [{'name': 'Day', 'start': '00:00', 'end': '00:00', 'shows': [show]}]}
            saved = {'programs': {}, 'states': {}, 'fingerprints': {}}
            s.extend(saved, [channel], cat, now)
            for step in range(1, 4):   # the channel changes three times, a few minutes apart
                s.extend(saved, [dict(channel, tagline=str(step))], cat, now + step * 300)
            rows = saved['programs'][name]
            if name == 'seq':
                numbers = [p['episode']['number'] for p in rows]
                self.assertTrue(all(b == a % 30 + 1 for a, b in zip(numbers, numbers[1:])))
            else:
                ids = [p['episode']['id'] for p in rows if p['start'] < now + 8 * 3600]
                for i, one in enumerate(ids):
                    self.assertNotIn(one, ids[max(0, i - 12):i])

    def test_an_episode_waits_for_most_of_the_show_even_across_redos(self):
        s.IN_ORDER = False
        now = 1798610000
        cat = catalog()
        cat['series']['A'] = [{'id': f'A{i}', 'series': 'A', 'season': 1, 'number': i, 'title': f'E{i}', 'duration': 660} for i in range(1, 51)]
        channel = {'number': 2, 'id': 'r', 'name': 'r', 'blocks': [{'name': 'Day', 'start': '00:00', 'end': '00:00', 'shows': [{'series': 'A'}]}]}
        saved = {'programs': {}, 'states': {}, 'fingerprints': {}}
        aired = []
        for step in range(40):   # two days, hour by hour, with the channel redone every few hours
            at = now + step * 3600
            s.extend(saved, [dict(channel, tagline=str(step // 5))], cat, at)
            for p in saved['programs']['r']:
                if p['start'] <= at and p['episode']['id'] not in [x for _, x in aired if _ == p['start']]:
                    if (p['start'], p['episode']['id']) not in aired: aired.append((p['start'], p['episode']['id']))
        ids = [e for _, e in sorted(aired)]
        self.assertGreater(len(ids), 150)
        for i, one in enumerate(ids):
            self.assertNotIn(one, ids[max(0, i - 39):i])

    def test_break_marks_follow_chapters(self):
        # A 22-minute show: marks near one third and two thirds, never in the first three minutes.
        self.assertEqual(s.break_marks(1320, [0, 60, 430, 880, 1290]), [430, 880])
        self.assertEqual(s.break_marks(1320, [0, 60]), [])
        self.assertEqual(s.break_marks(1320, []), [])
        hour = s.break_marks(2640, [0, 100, 500, 1000, 1100, 1600, 2100, 2600])
        self.assertEqual(hour, [500, 1100, 1600, 2100])

    def test_breaks_have_two_commercials_and_no_grid(self):
        cat = catalog()
        cat['series']['A'][0]['marks'] = [430.0, 880.0]
        ads = [{'id': f'c{i}', 'file': f'80s/c{i}.mp4', 'duration': 30.0, 'decade': '80s' if i % 2 else '90s'} for i in range(40)]
        channel = {'number': 3, 'id': 'two', 'name': 'Two', 'adDecades': ['80s'],
                   'blocks': [{'name': 'Day', 'start': '00:00', 'end': '00:00', 'shows': [{'series': 'A', 'order': 'sequential'}]}]}
        start = 1798603200
        programs = s.generate(channel, cat, start, start + 7200, {'positions': {}, 'recent': {}}, ads)
        first, second = programs[0], programs[1]
        self.assertEqual([b['at'] for b in first['breaks']], [430.0, 880.0, 1320])
        self.assertEqual([b['at'] for b in second['breaks']], [1320])
        for program in programs:
            for one in program['breaks']:
                self.assertEqual(len(one['ads']), 2)
            files = [a['file'] for b in program['breaks'] for a in b['ads']]
            self.assertEqual(len(files), len(set(files)))
        # Both decades air on every channel, whatever its adDecades says.
        aired = [int(a['file'][5:-4]) % 2 for p in programs for b in p['breaks'] for a in b['ads']]
        self.assertTrue(0 in aired and 1 in aired)
        # Three breaks of 63 seconds each: the show ends 189 seconds after its running time.
        self.assertEqual(first['slotEnd'] - first['start'], 1320 + 3 * 63)
        self.assertEqual(first['episodeEnd'] - first['start'], 1320 + 2 * 63)
        self.assertEqual(second['start'], first['slotEnd'])
        self.assertNotEqual(second['start'] % 300, 0)


    def test_original_language(self):
        lang = s.original_language
        self.assertEqual(lang({'OriginalTitle': '\u846c\u9001\u306e\u30d5\u30ea\u30fc\u30ec\u30f3'}), 'jpn')
        self.assertEqual(lang({'OriginalTitle': 'AKIRA', 'ProductionLocations': ['Japan']}), 'jpn')
        self.assertEqual(lang({'OriginalTitle': 'GHOST IN THE SHELL', 'ProductionLocations': ['United Kingdom', 'Japan'], 'Genres': ['Animation']}), 'jpn')
        self.assertEqual(lang({'OriginalTitle': '\u9b54', 'ProductionLocations': ['Hong Kong']}), 'zho')
        self.assertEqual(lang({'OriginalTitle': '\uc0b4\uc778\uc758 \ucd94\uc5b5'}), 'kor')
        self.assertEqual(lang({'OriginalTitle': 'The X-Files'}), 'eng')
        self.assertEqual(lang({'OriginalTitle': 'Dancer in the Dark', 'ProductionLocations': ['Sweden', 'Denmark', 'France']}), 'eng')
        self.assertEqual(lang({'OriginalTitle': 'Incendies', 'ProductionLocations': ['France', 'Canada']}), 'eng')
        self.assertEqual(lang({'OriginalTitle': 'Amour', 'ProductionLocations': ['France', 'Austria']}), 'fra')
        self.assertEqual(lang({'OriginalTitle': 'The Hobbit', 'ProductionLocations': ['United States', 'Japan'], 'Genres': ['Animation']}), 'eng')

    def test_lineup_can_overrule_the_language(self):
        channel = {'number': 4, 'id': 'three', 'name': 'Three', 'blocks': [
            {'name': 'Day', 'start': '00:00', 'end': '00:00', 'shows': [{'series': 'A', 'language': 'jpn'}]}]}
        programs = s.generate(channel, catalog(), 1798603200, 1798603200 + 7200, {'positions': {}, 'recent': {}})
        self.assertTrue(all(p['episode']['language'] == 'jpn' for p in programs))

    def test_commercials_keep_to_the_wanted_years(self):
        ads = {'commercials': [{'id': a, 'file': a + '.mp4', 'duration': 30, 'decade': d, 'year': y}
                               for a, d, y in (('old', '80s', 1989), ('mid', '90s', 1994), ('late', '90s', 1998), ('new', '00s', 2002), ('none', '80s', None))]}
        real = s.read
        s.read = lambda path, default=None: ads
        try:
            self.assertEqual([a['id'] for a in s.load_commercials({})], ['late', 'new'])
            self.assertEqual([a['id'] for a in s.load_commercials({'adYears': [1985, 1995]})], ['old', 'mid'])
            self.assertEqual(len(s.load_commercials({'adYears': [2010, 2012]})), 5)
        finally:
            s.read = real


    def test_weather_airs_after_a_show_about_once_an_hour(self):
        cat = catalog()
        cat['series']['A'][0]['marks'] = [430.0]
        ads = [{'id': f'c{i}', 'file': f'90s/c{i}.mp4', 'duration': 30.0, 'decade': '90s'} for i in range(60)]
        channel = {'number': 3, 'id': 'w', 'name': 'W',
                   'blocks': [{'name': 'Day', 'start': '00:00', 'end': '00:00', 'shows': [{'series': 'A', 'order': 'sequential'}]}]}
        weather = {'fresh': True, 'loop': 150, 'dropin': {'file': 'weather/dropin.mp4', 'duration': 30.0}}
        start = 1798603200
        programs = s.generate(channel, cat, start, start + 6 * 3600, {'positions': {}, 'recent': {}}, ads, weather)
        times = []
        for program in programs:
            for one in program['breaks'][:-1]:
                self.assertNotIn('weather/dropin.mp4', [a['file'] for a in one['ads']])
            files = [a['file'] for a in program['breaks'][-1]['ads']]
            if 'weather/dropin.mp4' in files:
                self.assertEqual(files[0], 'weather/dropin.mp4')
                self.assertEqual(len(files), 2)
                times.append(program['episodeEnd'])
        self.assertGreaterEqual(len(times), 5)
        self.assertTrue(all(b - a >= 55 * 60 for a, b in zip(times, times[1:])))
        stale = s.generate(channel, cat, start, start + 7200, {'positions': {}, 'recent': {}}, ads, dict(weather, fresh=False))
        self.assertFalse(any(a['file'].startswith('weather/') for p in stale for b in p['breaks'] for a in b['ads']))

    def test_weather_channel_is_one_looping_video(self):
        now = 1798603200 + 1234
        saved = {'programs': {}, 'states': {}, 'fingerprints': {}}
        channel = {'number': 8, 'id': 'weather', 'name': 'Quondex Weather', 'kind': 'weather', 'blocks': []}
        weather = {'fresh': True, 'loop': 150, 'dropin': {'file': 'weather/dropin.mp4', 'duration': 30.0}}
        s.extend(saved, [channel], catalog(), now, [], weather)
        rows = saved['programs']['weather']
        on = [p for p in rows if p['start'] <= now < p['slotEnd']]
        self.assertEqual(len(on), 1)
        self.assertEqual(on[0]['episode']['file'], 'weather/channel.mp4')
        self.assertEqual(on[0]['start'] % 3600, 0)
        self.assertTrue(all(b['start'] == a['slotEnd'] for a, b in zip(rows, rows[1:])))
        s.extend(saved, [channel], catalog(), now, [], None)
        self.assertEqual(saved['programs']['weather'], [])


    def test_ambient_channel_alternates_its_videos_without_breaks(self):
        now = 1798603200 + 1234
        saved = {'programs': {}, 'states': {}, 'fingerprints': {}}
        channel = {'number': 43, 'id': 'sleepytime', 'name': 'Sleepytime', 'kind': 'ambient', 'dim': 0.5, 'blocks': [],
                   'files': [{'file': 'ambient/a.mp4', 'title': 'A', 'duration': 36000}, {'file': 'ambient/b.mp4', 'title': 'B', 'duration': 39000}]}
        s.extend(saved, [channel], catalog(), now, [{'id': 'c', 'file': '90s/c.mp4', 'duration': 30, 'decade': '90s'}],
                 {'fresh': True, 'loop': 150, 'dropin': {'file': 'weather/dropin.mp4', 'duration': 30.0}})
        rows = saved['programs']['sleepytime']
        self.assertEqual(len([p for p in rows if p['start'] <= now < p['slotEnd']]), 1)
        self.assertTrue(all(b['start'] == a['slotEnd'] for a, b in zip(rows, rows[1:])))
        self.assertTrue(all(a['episode']['file'] != b['episode']['file'] for a, b in zip(rows, rows[1:])))
        self.assertTrue(all('breaks' not in p and p['episode']['dim'] == 0.5 for p in rows))
        again = {'programs': {}, 'states': {}, 'fingerprints': {}}
        s.extend(again, [channel], catalog(), now + 600, [], None)
        self.assertEqual([p['start'] for p in again['programs']['sleepytime']][:2], [p['start'] for p in rows][:2])


    def test_bumper_is_the_last_thing_before_every_show(self):
        cat = catalog()
        cat['series']['A'][0]['marks'] = [430.0]
        ads = [{'id': f'c{i}', 'file': f'90s/c{i}.mp4', 'duration': 30.0, 'decade': '90s'} for i in range(60)]
        channel = {'number': 3, 'id': 'w', 'name': 'W',
                   'blocks': [{'name': 'Day', 'start': '00:00', 'end': '00:00', 'shows': [{'series': 'A', 'order': 'sequential'}]}]}
        weather = {'fresh': True, 'loop': 150, 'dropin': {'file': 'weather/dropin.mp4', 'duration': 30.0}}
        bumpers = [{'file': f'bumpers/w/0{i}.mp4', 'duration': 10.0} for i in range(1, 5)]
        start = 1798603200
        programs = s.generate(channel, cat, start, start + 6 * 3600, {'positions': {}, 'recent': {}}, ads, weather, bumpers)
        seen = []
        for program in programs:
            for one in program['breaks'][:-1]:
                self.assertFalse(any(a['file'].startswith('bumpers/') for a in one['ads']))
            last = program['breaks'][-1]['ads']
            self.assertTrue(last[-1]['file'].startswith('bumpers/w/'))
            self.assertEqual(len(last), 3)
            self.assertEqual(program['slotEnd'], math.ceil(program['episodeEnd'] + sum(a['duration'] + 1 for a in last) + 1))
            seen.append(last[-1]['file'])
        self.assertTrue(all(a != b for a, b in zip(seen, seen[1:])))
        self.assertEqual(len(set(seen)), 4)

    def test_host_introduces_the_forecast(self):
        cat = catalog()
        ads = [{'id': f'c{i}', 'file': f'90s/c{i}.mp4', 'duration': 30.0, 'decade': '90s'} for i in range(60)]
        channel = {'number': 3, 'id': 'w', 'name': 'W',
                   'blocks': [{'name': 'Day', 'start': '00:00', 'end': '00:00', 'shows': [{'series': 'A', 'order': 'sequential'}]}]}
        intros = [{'file': f'bumpers/weather-intro/0{i}.mp4', 'duration': 10.0} for i in range(1, 5)]
        weather = {'fresh': True, 'loop': 150, 'dropin': {'file': 'weather/dropin.mp4', 'duration': 30.0}, 'intros': intros}
        start = 1798603200
        programs = s.generate(channel, cat, start, start + 6 * 3600, {'positions': {}, 'recent': {}}, ads, weather, None)
        found = 0
        for program in programs:
            files = [a['file'] for one in program['breaks'] for a in one['ads']]
            for i, f in enumerate(files):
                if f == 'weather/dropin.mp4':
                    found += 1
                    self.assertTrue(files[i - 1].startswith('bumpers/weather-intro/'))
            self.assertEqual(sum(f.startswith('bumpers/weather-intro/') for f in files), files.count('weather/dropin.mp4'))
        self.assertGreater(found, 0)


if __name__ == '__main__':
    unittest.main()
