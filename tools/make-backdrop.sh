#!/bin/sh
# Makes the app's background picture (Quondex, dark and out of focus) from the sharp one, so the
# app does not have to blur it live. Needs ffmpeg.   usage: make-backdrop.sh sharp.png soft.jpg [blur]
# The blur is in pixels of a 1920-wide screen; the picture is saved at half that size.
BLUR=${3:-14}
ffmpeg -y -loglevel error -i "$1" -vf "scale=1920:-1,crop=1920:1080,scale=960:540,gblur=sigma=$(awk "BEGIN{print $BLUR/2}"),colorlevels=romax=0.38:gomax=0.38:bomax=0.38,format=yuvj444p" -frames:v 1 -update 1 -q:v 3 "$2"
