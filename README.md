# webcam-scraping

Collects snapshots from mountain webcams in the **Guil** catchment (Queyras,
Hautes-Alpes, France), with the **Gyronde** catchment planned as a second,
separate addition, to analyze for snow / no-snow at points in time.

Target cadence is **one picture per hour per webcam**. The outputs — webcam
metadata, per-picture metadata, and the images themselves — feed a downstream
computer-vision model that is out of scope for this project.

Live capture needs to be running from **2026-09-01**.

Low resolution is fine — the downstream computer-vision model works on small
images. History is a nice-to-have, not a requirement.

## Status

| | |
| --- | --- |
| Camera catalogue | complete for Guil — 7 physical cameras, 15 feeds, 6 online |
| Gyronde catalogue | not started — geographic scope not yet decided |
| Winter 2025-26 sample | fetched — 74 images, weekly at noon |
| Live hourly capture | **not working** — `fetch_webcams.py` needs rewiring |
| Scheduling | not set up |

## Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

.venv/bin/python backfill.py --dry-run      # see what is reachable
.venv/bin/python backfill.py                # weekly winter sample
```

## The catchments

Each catchment is scoped and catalogued independently — the images within one
catchment must be comparable observations of the same snowpack, but the two
catchments are not merged into one region.

### Guil

The **Guil catchment** — everything draining into the Guil river, from its
source near Mont Viso down to the confluence at Mont-Dauphin. Covers
Saint-Véran and Molines (via the Aigues), Arvieux, Ceillac (via the
Cristillan), Abriès-Ristolas and Aiguilles.

Ceillac sits at the edge — the Cristillan does join the Guil, but it may be
worth excluding on snowpack grounds.

### Gyronde (planned)

A second catchment, to be added later. **Geographic scope (which
communes/valley it covers) is not yet decided** — don't discover or add
Gyronde cameras until that's defined. Once scoped, it gets its own catalogue
entries, image folder, and pictures.json files, following the same layout as
Guil below — not a merge into the Guil catalogue.

## The camera catalogue

`catalogue.json` is the source of truth: **7 physical cameras, 15 feeds,
6 currently online**. One entry per physical camera, with each provider that
carries it listed under `sources`, one marked `preferred`.

Several cameras are redistributed by more than one provider — the Saint-Véran
village view is Vision-Environnement's camera, which bergfex republishes
downscaled (confirmed by comparing frames). Grouping by physical camera avoids
capturing the same view twice.

Per camera: name, town/valley/coords, whether the page publishes temperature,
public viewing URL, current-frame URL, history pattern, online status. Every
history claim carries a `status` — `verified` (actually fetched), `likely`
(strong evidence, not fetched), `unknown` — so inference is not mistaken for
fact.

**Planned additions** (not yet in the file): a `catchment` field per webcam
so Guil and Gyronde entries can coexist in one catalogue, and a
`view_direction` field (compass bearing the camera points) — scraped/inferred
from provider pages where published, `null` otherwise until supplied
manually. `catalogue.json` remains the single source of truth for webcam
metadata across both catchments; it is not split per catchment.

### Cameras

| Camera | Town | Online | bergfex id |
| --- | --- | --- | --- |
| Saint-Véran - Centre Village | Saint-Véran | yes | 26204 |
| Saint-Véran - La Chalp | Saint-Véran | yes | 26205 |
| Arvieux - Espace Nordique | Arvieux | yes | 26203 |
| Ceillac - Espace Nordique | Ceillac | yes | 23677 |
| Abriès - Espace Nordique | Abriès-Ristolas | yes | 23585 |
| Pont de l'Echalp | Abriès-Ristolas | yes | 26200 |
| Aiguilles | Aiguilles | **no** | 11373 |

Only La Chalp and Ceillac publish a temperature (a `stream4weather` overlay,
station codes 05157 and 05026). For the others none was found — which is not
proof of absence, since the newer Vision-Environnement players build their
overlay in JavaScript that a plain fetch does not execute.

### Providers

| Provider | Resolution | Frame access | History |
| --- | --- | --- | --- |
| Vision-Environnement | 3632x1632 | direct JPEG | rolling 24h timelapse MP4 only |
| bergfex | 1280x720 | direct JPEG | **verified** frame archive, ~200 days |
| Viewsurf | 4934x959 | epoch-addressed JPEG | likely, needs an index to enumerate |
| Neos360 | ? | none found (JS-driven) | likely (datepicker), not established |

`lequeyras.com/webcams/` is an aggregator, not a source — useful for
discovering cameras in this catchment, but it embeds the four above.

Vision-Environnement is the upstream operator for four of the cameras and
serves the highest resolution, but its only history is a 24h timelapse video.
**bergfex is the only source with a frame-level archive.**

## The bergfex archive

Indexed by:

```
https://images.bergfex.at/ajax/webcamsarchive/?id=<camId>&date=<YYYY-MM-DD>&size=6
```

Returns `{hour, min, filetime, src}` entries; `src` is a direct 1280x720 JPEG.
`size` ranges 1..6; 6 is the largest (5 returns the same file). Dates outside
the window return `null`; a camera with **no archive at all returns HTTP 404**.

Cadence degrades with age:

| Age | Cadence | Frames/day |
| --- | --- | --- |
| last ~6 days | 15 min | ~63 |
| ~7d to ~5 mo | hourly | ~17 |
| ~5 mo to ~200d | 2-hourly | ~6 |

Daylight only (roughly 05:00-21:00, narrower in winter).

### Retention is per-camera, and not continuous

The window is roughly 200 days but **differs by camera**, and has holes.
Measured 2026-08-30:

| Camera | Reaches back to | Notes |
| --- | --- | --- |
| Ceillac, Abriès | ~2026-01-15 | deepest |
| Saint-Véran ×2, Arvieux, Pont de l'Echalp | ~2026-02-11 | |
| Aiguilles | — | no archive at all (404) |

Abriès and Pont de l'Echalp additionally have a **~1 month outage** spanning
early May to early June 2026 — they went dark together, same site.

So availability is **not monotonic**: reachable on one date does not imply
reachable later. Do not binary-search for an earliest date; probe day by day
or you will silently skip real data.

Because the window rolls, imagery ages out daily. **December 2025 is already
gone for every camera**, so the 2025-26 season's first half — including snow
onset — is not recoverable from this source.

## Scripts

- **`backfill.py`** — working. Reads `catalogue.json`, samples one archived
  frame per week per camera (Mondays at noon by default), writes a coverage
  report. Resumable: skips files already on disk.

  ```bash
  .venv/bin/python backfill.py --dry-run
  .venv/bin/python backfill.py --start 2026-02-01 --end 2026-04-30
  .venv/bin/python backfill.py --weekday sunday --hour 14
  .venv/bin/python backfill.py --camera ceillac-espace-nordique
  ```

- **`fetch_webcams.py`** — **broken.** Still targets the removed flat
  `webcams.json`. Intended to fetch each camera's current frame hourly,
  skipping writes when byte-identical to the last saved image. This is the
  piece needed for 2026-09-01.

### Cron cadence

The main script is meant to run on a schedule (at least weekly, maybe twice a
week). Rather than tracking a "last run" timestamp, it re-attempts every
hourly slot inside a fixed **download window** (e.g. the last 15-30 days) and
skips whatever is already on disk. No state file to persist or corrupt, and a
missed or delayed run self-heals on the next one, since the window is
comfortably larger than the cron gap. The window just needs to stay well
within the shallowest archive retention in play — for a future source with a
much shorter archive than bergfex's ~200 days, the window would need to
respect that source's own retention, not just one global constant.

For a source with an hourly-or-better archive (bergfex today), this window
approach is sufficient — the run catches up on every hour retroactively. If a
source only ever exposes its *current* live frame (no archive), the window
approach cannot produce hourly data for it, since there's nothing to backfill
from; the plan is to add a separate, more frequent poll (e.g. hourly) for
just that source if/when one is added, rather than building that capability
preemptively.

## Data

**Planned layout** (see Open decisions — the current tree predates this):
one folder per catchment, one subfolder per webcam within it, containing both
the images and that webcam's own `pictures.json`:

```
data/<catchment>/<webcam-id>/<YYYY-MM-DD>/<HH-MM-SS>Z.jpg
data/<catchment>/<webcam-id>/pictures.json
```

`pictures.json` holds one record per picture for that webcam (date/time,
filename, plus whatever extra fields the provider exposes — e.g. temperature
— captured verbatim rather than forced into a fixed schema). It's kept
per-webcam, not global, so the file doesn't grow unbounded as history
accumulates across every camera.

Images themselves stay git-ignored; `pictures.json` is tracked, same
reasoning as `coverage.json` below — it's the only record of what was
captured once the underlying image directory is ignored.

Currently on disk (pre-dating the planned layout above): the winter 2025-26
weekly sample — 74 images, 13 MB, every one landing exactly on 12:00, under
the old flat `data/<camera-id>/...` path.

| Cameras | Weeks | Covered |
| --- | --- | --- |
| Ceillac, Abriès | 15 | 2026-01-19 → 04-27 |
| Saint-Véran ×2, Arvieux, Pont de l'Echalp | 11 | 2026-02-16 → 04-27 |
| Aiguilles | 0 | no archive |

`coverage.json` records every camera-week and its status. It is tracked in
git, because `data/` is ignored and it is otherwise the only record of what
the archive did and did not hold.

## Data quality notes

**A camera being off is not an observation.** It means equipment state —
seasonal shutdown, outage, maintenance — not weather. Encoding off-days as
"no snow" would inject systematically wrong labels, clustered in exactly the
shoulder-season periods where the snow boundary matters most. The archive
cannot distinguish "outside retention" from "camera was off", so `backfill.py`
records both as `unavailable` and infers nothing from either. Treat these as
missing data and keep them out of the training set.

**Weather obscures the view.** A noon sample catches whiteouts, fog and low
cloud — the Saint-Véran frame for 2026-02-16 is heavy snowfall with the valley
completely invisible. Correctly labelled snow, but useless for reading the
snowpack. A usable-visibility filter, or several frames per day to fall back
on, is likely needed before the CV stage.

## Open decisions

- **Scraper config** — whether `fetch_webcams.py` reads `catalogue.json`
  directly (selecting online cameras and their preferred source) or keeps a
  derived config. Leaning toward reading it directly: only seven cameras, and
  a second file is what previously caused drift.
- **Preferred source** — currently Vision-Environnement where available, as
  the upstream operator. Worth revisiting: resolution is not needed, and
  bergfex is the only source with a verified frame-level archive and a stable
  one-URL-per-fetch pattern.
- **Scheduling** — how capture runs recurrently (local cron, GitHub Actions,
  etc.) is not set up.
- **Storage** — images land on local disk under `data/`. May move to object
  storage depending on volume and where scheduling runs.
- **Gyronde geographic scope** — which communes/valley it covers is not yet
  decided; camera discovery for it hasn't started.
- **`catalogue.json` schema migration** — adding `catchment` and
  `view_direction` per webcam, and migrating existing entries to the new
  `data/<catchment>/<webcam-id>/...` folder layout, is designed but not yet
  implemented.

## Known issues

- `catalogue.json` history fields overstate what was tested: all six online
  cameras are marked `verified`, but the ~200-day depth was only measured on
  Saint-Véran village. The per-camera retention table above supersedes it. The
  Aiguilles entry says `unknown` where it should say no archive exists, and
  the Abriès / Pont de l'Echalp May outage is not recorded.
