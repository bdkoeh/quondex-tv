#!/usr/bin/env python3
"""Quondex talks without generating anything: picks one of a few drawn poses for every frame, from when each letter of his
voice sounds (letters.txt from animalese3.py). Vowels open his mouth, consonants and pauses close it; he blinks and rolls
his eyes in the pauses and ends on a smirk. Same input, same film, every time.
usage: flap.py voice_dir frames_dir > frames.txt   (a list for ffmpeg's concat reader, 12 pictures a second, 10 s)"""
import sys
vdir, fdir = sys.argv[1], sys.argv[2]
FPS, LENGTH, LETTER = 12, 10.0, 0.075
POSE = {'closed': 10, 'smirk': 211, 'open': 4, 'round': 7, 'roll': 70, 'roll_open': 76, 'half': 106, 'blink': 109}   # frame numbers in the drawn clip
letters = [(float(a), c) for a, c in (l.rstrip('\n').split('\t') for l in open(f'{vdir}/letters.txt', encoding='utf-8'))]
lines = [(float(a), float(b)) for a, b, _ in (l.rstrip('\n').split('\t') for l in open(f'{vdir}/times.txt', encoding='utf-8'))]
voice_end = max(a for a, c in letters if c.isalpha()) + LETTER
# pauses between caption lines: first one gets an eye-roll, the next a blink
gaps = []
for (a, b), (a2, _) in zip(lines, lines[1:]):
    last = max(t for t, c in letters if c.isalpha() and t < a2) + LETTER
    if a2 - last > 0.3:
        gaps.append((last, a2))
def mouth(t):
    for a, c in letters:
        if a <= t < a + LETTER and c.isalpha():
            return 'round' if c in 'OUW' else 'open' if c in 'AEIY' else 'closed'
    return None
out, spoke = [], False
for n in range(int(LENGTH * FPS)):
    t = (n + 0.5) / FPS
    m = mouth(t)
    if m == 'closed' and out and spoke and out[-1] == 'closed':
        m = 'open'                       # never hold his mouth shut through a run of consonants
    spoke = m is not None
    pose = m or ('smirk' if t > voice_end + 0.25 else 'closed')
    for k, (g0, g1) in enumerate(gaps):
        if g0 <= t < g1:
            if k % 2 == 0:
                pose = 'roll'
            else:
                mid = (g0 + g1) / 2
                pose = 'blink' if abs(t - mid) < 0.09 else 'half' if abs(t - mid) < 0.17 else 'closed'
    if t < 0.35: pose = 'smirk'
    if voice_end + 1.0 < t < voice_end + 1.17: pose = 'blink'
    out.append(pose)
for pose in out:
    print(f"file '{fdir}/f{POSE[pose]:03d}.png'\nduration {1 / FPS:.5f}")
print(f"file '{fdir}/f{POSE[out[-1]]:03d}.png'")
sys.stderr.write(' '.join(p[0] if p != 'roll' else 'R' for p in out) + '\n')
