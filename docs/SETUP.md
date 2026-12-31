# Setting it up

This is a sketch, not an installer. Everything below uses placeholder names.

## What runs where

| Piece | Where | What it needs |
| --- | --- | --- |
| Jellyfin | your server | a TV library, a movie library, and an API key in a file |
| Web server (nginx) | your server | serves `/cable/lineup.json`, `/schedule/schedule.json` and `/commercials/…`, and logs the app's viewing reports (`server/nginx-default.conf`) |
| Schedule maker | your server | `python server/scheduler.py`, with the folders below |
| Weather maker (optional) | your server | `weather/Dockerfile`; set `WX_LAT`, `WX_LON`, `WX_ZIP`, `WX_PLACE` |
| Agent tools | wherever your agent runs | `agent/cable_tools.py` and its settings file |
| The app | Apple TV | built with Xcode from `project.yml` ([XcodeGen](https://github.com/yonaskolb/XcodeGen)) |

## Folders on the server

```
/srv/quondextv/cable/channels/*.json     the channels (the agent writes these)
/srv/quondextv/cable/lineup.json         every channel in one file (written on each save)
/srv/quondextv/commercials/              commercials.json, 90s/…, 00s/…, bumpers/, weather/, ambient/
/srv/quondextv/quondextv-scheduler/      state/ and public/schedule.json
```

The schedule maker reads its places from environment variables (`QTV_LINEUP`, `QTV_STATE`,
`QTV_CATALOG`, `QTV_OUTPUT`, `QTV_JELLYFIN`, `QTV_KEY_FILE`, `QTV_COMMERCIALS`, `QTV_WEATHER`,
`QTV_BUMPERS`); the defaults are at the top of `server/scheduler.py`. Run it in a small container
with the lineup and commercials mounted read-only. It checks every two minutes, tops the schedule
up once an hour, and rewrites it at once when a channel changes.

Run the tests with `python -m unittest test_scheduler` in `server/`.

## The app

1. `sh tools/fetch-vlckit.sh` (downloads VLCKit into `Vendor/`).
2. Put your Apple team id in `project.yml`, and your server's address in `App/TVModel.swift`
   (search for `tv-server.local`).
3. `xcodegen generate`, then build to an Apple TV. `Install on Apple TV.command` does both for every
   Apple TV paired with the Mac.
4. Sign in to Jellyfin on the TV once.

## Commercials, bumpers, weather

- `tools/fetch-commercials.sh` and `tools/build_commercials.py` download and list old commercials
  from Internet Archive collections. None are included here.
- `bumpers/` needs ffmpeg. `animalese3.py` turns caption lines into the voice and its timing;
  `flap.py` picks a mouth picture for every frame from eight poses cut out of
  `toon-squid-desk-raw.mp4`; `burn.sh` adds the captions; the tape filter is in `code-made/run.sh`.
  `bumpers/code-made/` has finished examples.
- `weather/run-weather.sh` builds and starts the weather maker.
