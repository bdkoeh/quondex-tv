#!/bin/sh
for D in /a/job/*; do [ -f $D/out.mp4 ] && continue; (
set -e
ffmpeg -y -loglevel error -f concat -safe 0 -i $D/frames.txt -vf "fps=24,format=yuv420p" -c:v libx264 -crf 14 -t 10 $D/silent.mp4
mkdir -p /b; rm -f /b/c*.txt /b/out.mp4; cp $D/silent.mp4 /b/raw.mp4; cp /c/raw1080.mp4 /b/tail.mp4; cp $D/v/voice.wav $D/v/times.txt /b/
sh /a/burn.sh
ffmpeg -y -loglevel error -i /b/out.mp4 -filter_complex "[0:v]fps=30,scale=640:480:flags=bilinear,format=yuv444p,boxblur=luma_radius=1:luma_power=1:chroma_radius=5:chroma_power=1,chromashift=cbh=5:crh=-4:cbv=1,eq=saturation=1.3:contrast=1.08:brightness=0.02:gamma=0.97,noise=c0s=11:c0f=t+u:c1s=16:c1f=t:c2s=16:c2f=t,crop=632:474:4:3,scale=1440:1080:flags=bilinear,split=3[a][b][c];[b]crop=1440:18:0:1062,noise=alls=60:allf=t,hue=s=0.2,eq=brightness=0.05[band];[c]crop=1440:10:0:540,noise=alls=45:allf=t,eq=brightness=0.10[line];[a][band]overlay=x=-14:y=1062[d];[d][line]overlay=x=0:y='if(between(mod(t,7),4,5),(mod(t,7)-4)*1120-20,-40)',drawgrid=w=1440:h=4:t=1:c=black@0.16,vignette=PI/6,format=yuv420p[v]" -map "[v]" -map 0:a -af "lowpass=f=9000" -c:v libx264 -crf 25 -preset medium -c:a aac -b:a 160k -movflags +faststart $D/out.tmp.mp4
) > $D/log.txt 2>&1 && mv $D/out.tmp.mp4 $D/out.mp4; done; echo finished > /a/done.txt
