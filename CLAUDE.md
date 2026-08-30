# Notes for Claude

Read `README.md` first for what the project is. This file is the working
agreements and the things that have already cost time.

## How to work here

**Agree the goal before writing code.** This was asked for explicitly after a
session that answered "can we access historic data?" and "which webcams
exist?" by building scripts instead of answering, then re-ran a multi-minute
network scan purely to reformat output from data already on disk.

- Exploratory question → answer it in conversation. Throwaway shell commands
  for investigation are fine; committing a script to the repo is not, until
  we agree a script is the goal.
- If a script does seem warranted, say what you intend to build and get
  agreement first.
- Don't reformat, polish, or re-run something when the data is already local.

**Don't claim more than you tested.** `catalogue.json` currently overstates
its own history fields because six cameras were marked `verified` after only
one was actually probed — see the README's Known issues. Every history claim
carries a `status`: `verified` means fetched, `likely` means inferred, and the
distinction is load-bearing. Keep it honest.

**Stay in the catchment(s).** Scope is the Guil catchment, plus the Gyronde
catchment once it's scoped — never the wider region. An early session scanned
all 137 cameras across 44 resorts of Provence-Alpes-Côte d'Azur, which was far
wider than the project needs — the images within a catchment must be
comparable observations of one snowpack. Don't widen without asking.

Gyronde's geographic scope (which communes/valley) is **not yet decided** —
don't discover or add Gyronde cameras until that's explicitly defined. See
README's "The catchments" section.

**Target cadence is one picture per hour per webcam**, produced by
`backfill.py` run on a recurring cron (weekly, maybe twice) — this is
implemented, it's `backfill.py`'s default behavior now. No "last run"
timestamp is tracked — the script re-attempts every daylight hourly slot
(05-21) inside a fixed rolling download window (`--window`, 15 days by
default) and skips what's already on disk, so a missed run self-heals and
there's no state to corrupt. Keep the window within the shallowest archive
retention in play. This only works where the source has an hourly-or-better
archive; a live-frame-only source needs a separate, more frequent poll, to be
added if/when such a source is in scope — don't build that poll
preemptively. See README's "Cron cadence" section.

## Gotchas

**bergfex offline camera** — serves a 264-byte 160x120 **PNG** placeholder, not
an error. Detect a live frame by JPEG magic (`\xff\xd8`) plus a size threshold,
never by HTTP status.

**bergfex camera with no archive** — the archive endpoint returns **HTTP 404**,
not an empty list. That is a real answer, not a transient failure: read it as
"no archive" and do not retry it. Aiguilles (11373) behaves this way.

**Archive availability is not monotonic.** Cameras go dark mid-window (Abriès
and Pont de l'Echalp have a ~1 month hole in May 2026). Never binary-search for
an earliest available date — probe day by day, or you will silently skip data
that exists on the far side of a gap.

**Archive retention differs per camera** (~200 days, but Ceillac and Abriès
reach roughly a month deeper). Never assume one camera's depth applies to
another; measure per camera.

**bergfex `size` param** tops out at 6. `size=5` returns the identical file.

**bergfex archive timestamps are approximate.** `hour`/`min` is a 15-minute
grid label, not a measurement. `filetime` (what `backfill.py` uses for
filenames/`archive_time`) is bergfex's receipt timestamp — closer, but still
measured a ~2m48s gap against a frame's own burned-in overlay in one
spot-check. The literal capture instant is only in that overlay, which the
archive doesn't expose and this project doesn't OCR. Don't claim more
precision than a few minutes.

**Vision-Environnement current frame** is not on the player page you would
expect — it is
`https://s1.vision-environnement.com/live/modules/timelapse/capture/<id>.jpg`.
Their newer player pages render via JavaScript and expose only HLS, but the
capture JPEG still works for those cameras. VE's site also embeds a national
station list as JSON with lat/lon — filter it geographically rather than by
guessing at name substrings.

**Don't reach for the YouTube stream.** The Saint-Véran cam has one, but every
camera worth capturing has a static JPEG endpoint. yt-dlp + ffmpeg buys nothing
and adds failure modes.

## Verifying things

```bash
# is a bergfex camera live? (JPEG = yes, tiny PNG = no)
curl -s "https://images.bergfex.at/webcams/?id=26204&format=4" | file -

# what does the archive hold on a date?
curl -s "https://images.bergfex.at/ajax/webcamsarchive/?id=26204&date=2026-03-01&size=6"

# view a fetched image: downscale first, they are 1280x720+
.venv/bin/python -c "from PIL import Image; im=Image.open('PATH'); im.thumbnail((1000,1000)); im.save('/tmp/x.jpg')"
```

Images are large; downscale before reading one, and don't dump whole scraped
HTML pages into context — grep or parse them.

## Layout

| Path | |
| --- | --- |
| `catalogue.json` | source of truth: cameras (both catchments), providers, URLs, status |
| `backfill.py` | working — the cron script; rolling hourly window by default, weekly/historical mode via flags |
| `fetch_webcams.py` | **broken, and not currently needed** — still targets the removed `webcams.json`; bergfex's archive already gives hourly coverage |
| `data/<catchment>/<webcam-id>/` | images + that webcam's `pictures.json`, written by `backfill.py` |
| `data/` | git-ignored in full — images and `pictures.json` alike are data, not code |
| `data/<camera-id>/...` (old flat path) + `coverage.json` | frozen historical artifact from before the catchment/hourly layout; `coverage.json` is tracked (predates `pictures.json`), no longer written |

`webcams.json` and `inventory.py` were deleted deliberately (superseded by
`catalogue.json`); they are in git history if ever needed. Don't recreate them.

## Environment

Python venv at `.venv` (`requests`, `pillow`). Not on PATH — invoke as
`.venv/bin/python`.
