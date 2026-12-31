#!/bin/sh
# inside the weather image: /b/raw.mp4 + /b/voice.wav + /b/times.txt -> /b/out.mp4
F=""; n=0; last=0
while IFS="$(printf '\t')" read -r a b text; do
  n=$((n+1)); printf '%s' "$text" > /b/c$n.txt; last=$b
  F="$F,drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf:textfile=/b/c$n.txt:fontsize=44:fontcolor=white:box=1:boxcolor=black@0.82:boxborderw=14:x=(w-text_w)/2:y=h-150:enable='between(t,$a,$b)'"
done < /b/times.txt
ffmpeg -y -loglevel error -i /b/raw.mp4 -i /b/voice.wav -i /b/tail.mp4 -filter_complex \
 "[0:v]null${F}[v];[1:a]anull[voice];[2:a]volume='if(lt(t,$last),0,1)':eval=frame,afade=t=in:st=$last:d=0.25[orig];[voice][orig]amix=inputs=2:normalize=0:duration=longest[a]" \
 -map "[v]" -map "[a]" -c:v libx264 -crf 18 -preset medium -pix_fmt yuv420p -c:a aac -b:a 192k -t 10 -movflags +faststart /b/out.mp4 && echo "burned, voice ends $last"
ffmpeg -y -loglevel error -ss 3 -i /b/out.mp4 -frames:v 1 -vf scale=960:-1 /b/frame.png
