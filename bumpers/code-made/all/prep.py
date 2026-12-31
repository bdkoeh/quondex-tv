import sys, os, re, subprocess, collections
base, wav = sys.argv[1], sys.argv[2]
W = {'0':'zero','1':'one','2':'two','3':'three','4':'four','5':'five','6':'six','7':'seven','8':'eight','9':'nine','10':'ten','11':'eleven','12':'twelve','13':'thirteen','14':'fourteen','15':'fifteen','16':'sixteen','17':'seventeen','18':'eighteen','19':'nineteen','20':'twenty','21':'twenty one','22':'twenty two','24':'twenty four','25':'twenty five','26':'twenty six','27':'twenty seven','28':'twenty eight','29':'twenty nine','30':'thirty','31':'thirty one','32':'thirty two','33':'thirty three','35':'thirty five','36':'thirty six','37':'thirty seven','38':'thirty eight','39':'thirty nine','40':'forty','41':'forty one','42':'forty two'}
count = collections.Counter()
for row in open(f'{base}/lines-all.txt', encoding='utf-8'):
    cid, *caps = row.rstrip('\n').split('|')
    count[cid] += 1
    d = f'{base}/job/{cid}-{count[cid]:02d}'
    os.makedirs(d, exist_ok=True)
    spoken = [re.sub(r'\d+', lambda m: W[m.group()], c).lower() for c in caps]
    n = sum(ch.isalpha() for s in spoken for ch in s)
    if n > 76 or max(map(len, caps)) > 34: print('LONG', cid, count[cid], n, max(map(len, caps)))
    with open(f'{d}/lines.txt', 'w', encoding='utf-8', newline='\n') as f:
        for c, s in zip(caps, spoken): f.write(f'{c}\t{s}\n')
    env = dict(os.environ, LINES=f'{d}/lines.txt', TARGET='8.0')
    end = subprocess.run([sys.executable, '-X', 'utf8', '-I', 'animalese3.py', 'acedio', wav, f'{d}/v', '1.0'], env=env, capture_output=True, text=True).stdout.strip()
    if float(end.split()[-1]) > 8.2: print('VOICE LONG', cid, count[cid], end)
    fr = subprocess.run([sys.executable, '-X', 'utf8', '-I', 'flap.py', f'{d}/v', '/c/fr'], capture_output=True, text=True, env=dict(os.environ, MSYS_NO_PATHCONV='1')).stdout
    open(f'{d}/frames.txt', 'w', encoding='utf-8', newline='\n').write(fr)
print(len(count), 'channels', sum(count.values()), 'bumpers', [c for c, n in count.items() if n != 4])
