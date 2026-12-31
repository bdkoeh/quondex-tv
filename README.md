# QUONDEX TV

**Old cable television, made out of your own Jellyfin library, programmed by an AI agent, and hosted by a sarcastic blue squid.**

![QUONDEX TV logo](art/logo-quondex/logo-centre-tape.png)

QUONDEX TV is an Apple TV app (with an iPhone version in progress) that turns a Jellyfin server into
a cable box from around the year 2000. You do not pick something to watch. You turn it on, something
is already half-way through, and you flip channels until you stay.

- **Channels with a schedule.** Every channel airs around the clock on a timetable made two days
  ahead. Tune in at 9:14 and the episode is 14 minutes in. There is no pause, no rewind and no
  "start from the beginning". That is the point.
- **Real commercial breaks.** Two period commercials at a time, at the chapter marks inside an
  episode and after it. (The commercials themselves are not in this repository; a script fetches
  old TV spots from Internet Archive collections for personal use.)
- **A station host.** Quondex, a squid with a bad attitude, reads a short bumper before every
  show in Animalese-style gibberish with captions. The bumpers are made by code, not by hand:
  write three lines of text and a script moves his mouth, rolls his eyes and ages the tape.
- **A weather channel.** An hourly forecast in the style of the 1990s Weather Channel, on worn
  videotape, with music. Once an hour every other channel drops in a 30-second forecast, introduced
  by the squid.
- **A sleep channel.** Long ambient videos, dimmed, no commercials.
- **A camcorder-style guide.** White monospaced capitals, PLAY ▶ in the corner, an orange date stamp.
- **It never touches your watch history.** Nothing is reported back to Jellyfin.

**The guide**, showing what is on every channel right now and next:

![The guide with the live schedule](docs/img/guide.png)

**The weather channel**, remade every hour:

![Weather channel forecast](docs/img/weather.jpg)

**A bumper**: Quondex introducing the next show on the all-Simpsons channel:

![Quondex bumper](docs/img/bumper.jpg)

## The part I care about most: an agent runs the station

I designed QUONDEX TV and directed AI agents to build it. The station is run the same way day to
day: **I never edit a channel file. I tell my personal agent what I want and it does the
programming.**

> "Make me a channel that feels like FOX on a Sunday night in 1997."
>
> "That loud car dealer commercial. Get rid of it."
>
> "How are the channels doing? Try something new this week."

[`agent/`](agent/) has everything an agent needs:

- [`agent/SKILL.md`](agent/SKILL.md) is the skill: how a channel works, what makes a good one, when
  to act and when to ask, and a weekly programming review that reads what was actually watched,
  tunes the lineup lightly and tries one new idea at a time.
- [`agent/cable_tools.py`](agent/cable_tools.py) is the tool belt: a dozen small, bounded actions
  (read the library, save one channel, switch a commercial off, read the viewing report). Every
  change previews first and is checked against the real library, so the agent cannot put a show on
  the air that does not exist, and every replaced channel is kept as a dated copy.

The app reports what is watched (channel, show, seconds; nothing leaves the house) so the agent can
tell a channel you stay on from one you flick past. The rule I gave mine: **variety comes first.**
The goal is to get me to watch something new, not to replay what I already like.

A saved channel is on the TV within minutes. No rebuild, no reinstall.

## How it fits together

```
 agent ── cable_tools.py ──► channels/*.json ──► lineup.json ─┐
                                                              ▼
 Jellyfin ──(what exists)──► server/scheduler.py ──► schedule.json ──► the app (Apple TV, iPhone)
                                    ▲                                     │
 commercials, bumpers, weather ─────┘            viewing report ◄─────────┘
```

| Folder | What it is |
| --- | --- |
| `App/`, `CableCore/` | The tvOS app (SwiftUI). It reads the lineup and the schedule, and plays files exactly as they are with VLCKit. |
| `server/` | The schedule maker (Python, standard library only, with tests) and the web server settings. |
| `agent/` | The agent skill and its tools. |
| `channels/` | A few example channels: a network, a single-show channel, a movie channel, weather, sleep. |
| `weather/` | The weather maker: films a WeatherStar 4000 recreation in a headless browser, adds rain and UV screens, and runs it through a tape filter. |
| `bumpers/` | The bumper maker: text in, talking squid out. |
| `art/` | Quondex, the logo and the icon. |
| `docs/` | [Channel format](docs/CHANNELS.md) and [setting it up](docs/SETUP.md). |

## Status

This is a personal project, shared to show the idea. It runs every day in one living room. It is
not packaged for easy installation: you need a Mac with Xcode to build the app, a Jellyfin server,
and somewhere to run three small containers. Addresses and identifiers in this copy are
placeholders (`tv-server.local`, `com.example`, `YOURTEAMID`).

## Credits

- [Jellyfin](https://jellyfin.org) holds the library.
- [VLCKit](https://code.videolan.org/videolan/VLCKit) plays the files (LGPL; fetched by `tools/fetch-vlckit.sh`, not included).
- [ws4kp](https://github.com/netbymatt/ws4kp) by Matt Walsh is the WeatherStar 4000 recreation the weather channel films (MIT).
- The squid's voice is modelled on [animalese.js](https://github.com/Acedio/animalese.js) by Acedio.
- Weather data: the US National Weather Service and the EPA UV forecast.
- The weather channel's music is used with permission. Please do not reuse it.
- Quondex was drawn with an AI image tool from my description, then animated by the code in `bumpers/`.
