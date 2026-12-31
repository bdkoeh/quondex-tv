#!/bin/sh
cd /c; mkdir -p out
B=/usr/bin/chromium
{ printf '<script>window.SQ="data:image/png;base64,'; base64 -w0 squid.png; printf '"</script>'; cat page.html; } > full.html
shot() { "$B" --headless=new --no-sandbox --disable-gpu --hide-scrollbars --virtual-time-budget=8000 --window-size=$2,$3 --screenshot=/c/$4 "file:///c/full.html?l=$1" >/dev/null 2>&1; }
shot icon 2000 1200 src-icon.png
shot shelf 3840 1440 src-shelf.png
shot shelf 4640 1440 src-shelfwide.png
# worn-tape look: work at 480 lines, then enlarge
tape() { # in, work width, out width, out height, out
ffmpeg -y -loglevel error -loop 1 -t 1 -i $1 -filter_complex "[0:v]scale=$2:480:flags=bilinear,format=yuv444p,boxblur=luma_radius=1:luma_power=1:chroma_radius=4:chroma_power=1,chromashift=cbh=4:crh=-3:cbv=1,eq=saturation=1.15:contrast=1.04:gamma=0.97,noise=c0s=9:c0f=t+u:c1s=12:c1f=t:c2s=12:c2f=t,crop=iw-8:ih-6:4:3,scale=$3:$4:flags=bilinear,drawgrid=w=$3:h=$4/160:t=1:c=black@0.10,vignette=PI/7,format=rgba[v]" -map "[v]" -frames:v 1 -update 1 out/$5; }
tape src-icon.png 800 400 240 back@1x.png
tape src-icon.png 800 800 480 back@2x.png
tape src-icon.png 800 1280 768 store-back@1x.png
tape src-shelf.png 1280 1920 720 shelf@1x.png
tape src-shelf.png 1280 3840 1440 shelf@2x.png
tape src-shelfwide.png 1546 2320 720 shelfwide@1x.png
tape src-shelfwide.png 1546 4640 1440 shelfwide@2x.png
for s in 400x240 800x480 1280x768; do ffmpeg -y -loglevel error -f lavfi -i "color=black@0.0:s=$s,format=rgba" -frames:v 1 -update 1 out/clear-$s.png; done
ls -la out | cut -c24-
