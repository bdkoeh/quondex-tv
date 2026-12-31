#!/bin/sh
cd /c
B=$(command -v chromium || command -v chromium-browser || command -v google-chrome || ls /usr/bin/*chrom* 2>/dev/null | head -1); echo "browser: $B"
{ printf '<script>window.SQ="data:image/png;base64,'; base64 -w0 squid.png; printf '"</script>'; cat page.html; } > full.html
shot() { "$B" --headless=new --no-sandbox --disable-gpu --hide-scrollbars --allow-file-access-from-files --virtual-time-budget=8000 --window-size=$2,$3 --screenshot=/c/$4 "file:///c/full.html?l=$1" >/dev/null 2>&1; ls -la /c/$4 | cut -c20-; }
shot side 1600 1200 logo-side.png
shot centre 1600 1200 logo-centre.png
shot icon 2000 1200 icon-rings.png
for n in logo-side logo-centre; do
ffmpeg -y -loglevel error -loop 1 -t 1 -i /c/$n.png -filter_complex "[0:v]scale=640:480:flags=bilinear,format=yuv444p,boxblur=luma_radius=1:luma_power=1:chroma_radius=4:chroma_power=1,chromashift=cbh=4:crh=-3:cbv=1,eq=saturation=1.15:contrast=1.04:gamma=0.97,noise=c0s=9:c0f=t+u:c1s=12:c1f=t:c2s=12:c2f=t,crop=632:474:4:3,scale=1440:1080:flags=bilinear,vignette=PI/7[v]" -map "[v]" -frames:v 1 -update 1 /c/$n-tape.png
done
