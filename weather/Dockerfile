# The weather maker: films the WeatherStar 4000 recreation once an hour and writes the videos
# the weather channel and the hourly drop-ins play. See render.mjs.
FROM node:22-bookworm-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends chromium ffmpeg git ca-certificates tzdata \
 && rm -rf /var/lib/apt/lists/*
# netbymatt/ws4kp (MIT), fixed at the version the screens were approved on.
RUN git clone https://github.com/netbymatt/ws4kp.git /opt/ws4kp \
 && cd /opt/ws4kp && git checkout 307f5cc7df31f6b1000260c254addccb8f7578d1 \
 && npm ci --omit=dev --ignore-scripts && rm -rf .git /root/.npm
COPY render.mjs screen.html logo-corner.svg /app/
COPY music /app/music
COPY host /app/host
ENV WX_WS4KP=/opt/ws4kp WX_OUT=/out WX_WORK=/tmp/wx WX_MUSIC=/app/music WX_CHROME=chromium \
    WX_EVERY_MINUTES=60 TZ=America/New_York
CMD ["node", "/app/render.mjs"]
