#!/usr/bin/env python3
"""Two other open-source Animalese methods, rebuilt without their dependencies so the output can be timed to captions.
  equalo : equalo-official/animalese-generator (MIT). One recorded sound per letter plus "th" and "sh", each played
           about five times faster and higher with a random wobble, doubled letters skipped, joined end to end.
  acedio : Acedio/animalese.js (MIT). One letter library file, 0.15 s per letter; each letter plays for 0.075 s.
usage: animalese3.py equalo <sounds/level dir> out_dir  |  animalese3.py acedio <animalese.wav> out_dir [pitch]
Lines come from lines.txt next to this script: caption<TAB>words to speak. TARGET env = second he should finish by."""
import array, os, random, sys, wave

method, source, out = sys.argv[1], sys.argv[2], sys.argv[3]
pitch = float(sys.argv[4]) if len(sys.argv) > 4 else 1.0
RATE = 44100
rows = [l.rstrip('\n').split('\t') for l in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), os.environ.get('LINES', 'lines.txt')), encoding='utf-8') if l.strip()]
rng = random.Random(11)

def load(path):
    with wave.open(path) as w:
        n, width, ch, rate = w.getnframes(), w.getsampwidth(), w.getnchannels(), w.getframerate()
        raw = w.readframes(n)
    if width == 1:
        data = [(b - 128) * 256 for b in raw]
    else:
        data = list(array.array('h', raw))
    if ch == 2:
        data = [(data[i] + data[i + 1]) // 2 for i in range(0, len(data) - 1, 2)]
    return data, rate

def faster(data, factor):
    n = int(len(data) / factor)
    return [data[min(int(k * factor), len(data) - 1)] for k in range(n)]

def speak_equalo(text):
    keys = list('abcdefghijklmnopqrstuvwxyz') + ['th', 'sh', ' ', '.']
    files = {k: os.path.join(source, f'sound{i + 1:02d}.wav') for i, k in enumerate(keys)}
    wobble = .35 if os.path.basename(source.rstrip('/\\')) == 'med' else .25
    s, picks = text.lower(), []
    for i, c in enumerate(s):
        nxt, prev = s[i + 1:i + 2], s[i - 1:i] if i else ''
        if c == 's' and nxt == 'h': picks.append('sh'); continue
        if c == 't' and nxt == 'h': picks.append('th'); continue
        if c == 'h' and prev in ('s', 't') and prev: continue
        if c in ',?': picks.append('.'); continue
        if c == prev and c != ' ': continue
        if c == ' ': picks.append(' '); continue
        if not c.isalpha() and c != '.': continue
        picks.append(c)
    res = []
    for k in picks:
        data, rate = load(files[k])
        octaves = rng.random() * wobble + 2.3
        res += faster(data, (rate / RATE) * 2.0 ** octaves) if k not in (' ', '.') else [0] * int(RATE * (0.045 if k == ' ' else 0.22))
    return res

def speak_acedio(text):
    lib, rate = load(source)
    cell, n = int(0.15 * rate), int(0.075 * RATE)
    res = []
    for c in text.upper():
        MARKS.append((len(res) / RATE, c))
        if 'A' <= c <= 'Z':
            start = cell * (ord(c) - 65)
            seg = [lib[min(start + int(i * pitch * rate / RATE), len(lib) - 1)] for i in range(n)]
            for i in range(200):                       # soften the join between letters
                seg[i] = seg[i] * i // 200; seg[-1 - i] = seg[-1 - i] * i // 200
            res += seg
        elif c == ' ':
            res += [0] * n
        elif c in '.,?!':
            res += [0] * (n * 3)
    return res

speak = speak_equalo if method == 'equalo' else speak_acedio
MARKS, parts, marks = [], [], []
for r in rows:
    MARKS = []
    parts.append(speak(r[1] if len(r) > 1 else r[0]))
    marks.append(MARKS)
target = float(os.environ.get('TARGET', 0))
natural = 0.40 + sum(len(p) for p in parts) / RATE
gap = max(0.12, min(1.0, (target - natural) / max(1, len(parts) - 1))) if target else 0.12
buf, times, t, letters = [0] * int(0.40 * RATE), [], 0.40, []
for i, p in enumerate(parts):
    times.append((t, rows[i][0]))
    letters += [(t + off, ch) for off, ch in marks[i]]
    buf += p; t += len(p) / RATE
    if i + 1 < len(parts):
        buf += [0] * int(gap * RATE); t += gap
end = t
buf += [0] * int(0.3 * RATE)
peak = max(1, max(abs(v) for v in buf)); g = min(4.0, 29000 / peak)
os.makedirs(out, exist_ok=True)
with wave.open(os.path.join(out, 'voice.wav'), 'w') as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
    w.writeframes(array.array('h', [max(-32768, min(32767, int(v * g))) for v in buf]).tobytes())
with open(os.path.join(out, 'times.txt'), 'w', encoding='utf-8', newline='\n') as f:
    for i, (a, line) in enumerate(times):
        b = times[i + 1][0] if i + 1 < len(times) else end + 0.15
        f.write(f'{a:.2f}\t{b:.2f}\t{line}\n')
with open(os.path.join(out, 'letters.txt'), 'w', encoding='utf-8', newline='\n') as f:   # when each letter sounds, for the mouth
    for a, ch in letters:
        f.write(f'{a:.3f}\t{ch}\n')
print(f'{end:.2f}')
