#!/bin/bash
# Builds and starts the weather maker on the home server. Run from a copy of this folder on the home server.
set -e
mkdir -p /srv/quondextv/commercials/weather
docker build -t quondextv-weather:1 .
docker rm -f quondextv-weather 2>/dev/null || true
docker run -d --name quondextv-weather --restart unless-stopped --memory 3g --cpus 3 --shm-size 512m \
  -v /srv/quondextv/commercials/weather:/out quondextv-weather:1
