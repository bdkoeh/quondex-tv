# Channels

A channel is one small JSON file in `channels/`. You are not meant to write these by hand: an agent
does it with `agent/cable_tools.py`, which checks every title against the library and republishes
the lineup. The examples in [`channels/`](../channels/) show the kinds: a network with a prime-time
block, a single-show channel, a movie channel with a weekend feature, the weather channel and the
sleep channel.

## A channel

| Field | Meaning |
| --- | --- |
| `number` | Channel number on the guide. Must be unique. |
| `id` | Short lowercase name used internally. Must be unique. Changing it restarts that channel's schedule. |
| `name`, `tagline` | Shown on the guide and on the channel's idents. |
| `color` | Hex colour for the channel's cards. |
| `kind` | `"weather"` makes this the weather channel: one forecast video, remade every hour by `weather/render.mjs`, looping all day. Give it `"blocks": []`. `"ambient"` is a channel of long videos (sleep sounds) played one after another with no commercials: also give `"files": [{"file": "ambient/name.mp4", "title": "...", "duration": seconds}]` (files under the commercials folder) and optionally `"dim": 0.5` to darken the picture (0 to 0.9). |
| `adDecades` | Which commercials fit: `"80s"`, `"90s"`, `"00s"`. No longer used: every channel airs the spots inside the years that air (1996 to 2005 unless the lineup has a top-level `"adYears": [first, last]`), half from each decade among them. |
| `gridMinutes` | Shows start on multiples of this (default 30). Use 15 for channels with long dramas or 11-minute shorts. |
| `maxFillerMinutes` | Longest allowed gap of idents and commercials (default 16). When the grid would need more, the next show starts on the next 5-minute mark. |
| `blocks` | The programming blocks, described below. |

## A block

A block says which shows air during part of the day.

- `start`, `end`: 24-hour local time, `"HH:mm"`. An end at or before the start runs past midnight
  (`"21:00"` to `"02:00"`). `"00:00"` to `"00:00"` is the whole day.
- `days`: optional list of `"mon"` to `"sun"`. Left out means every day. A block that runs past
  midnight belongs to the day it started on.
- `gridMinutes`: optional override for this block.
- **The first block that matches the current time wins**, so put special blocks (one weekday,
  a short window) above the general ones.
- If no block covers a time, the channel airs anything from any of its blocks.

## A show in a block

- `series`: the name exactly as Jellyfin shows it. The agent tools refuse a name Jellyfin does not have.
- `order`: ignored. Every show is shuffled; no episode comes back until most of the show has aired since.
- `weight`: airs more often the bigger the number (default 1).
- `seasons`: optional list of season numbers to limit it to.

## A movie list in a block

Instead of a series, an entry can be a pool of movies:

```json
{ "series": "Midnight Video", "movies": ["The Thing", "Videodrome", "House (1977)"] }
```

- `series` is then only a label for the list (keep it unique within the channel).
- `movies`: titles exactly as Jellyfin shows them. Add the year in brackets when two movies share
  a title. Movies are always shuffled, without repeating one until many others have aired.
- Series and movie lists can be mixed in one block. A missing movie is skipped.

A show missing from the library is skipped, so a channel file never breaks the app. The same show
may be on several channels; each channel keeps its own place in it.

A show missing from the library is skipped, so a channel file never breaks the app.

## What the schedule maker does with it

- Picks a show by weight, never the same show twice running, then an episode that has not aired
  recently.
- Puts two commercials at each chapter mark inside the episode (about two breaks in a half-hour
  show, four in an hour) and two after it. The last thing before the next show is always the
  channel's bumper.
- About once an hour the break after a show is the host's introduction, the 30-second forecast and
  one commercial.
- Shows start whenever the last break ends. Odd start times are intended.
