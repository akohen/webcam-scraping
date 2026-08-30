# webcam-scraping

Collects periodic snapshots from mountain webcams in the **Guil catchment**
(Queyras, Hautes-Alpes), to later analyze for snow/no-snow at each point in
time. Capture needs to be running from **2026-09-01**.

Low resolution is fine — the downstream computer-vision model works on small
images. History is a nice-to-have, not a requirement.

## The camera catalogue

`catalogue.json` is the source of truth: **7 physical cameras, 15 feeds,
6 currently online**. One entry per physical camera, with each provider that
carries it listed under `sources` and one marked `preferred`.

Several cameras are redistributed by more than one provider — the Saint-Véran
village view, for instance, is Vision-Environnement's camera which bergfex
republishes downscaled (confirmed by comparing frames). Grouping by physical
camera avoids capturing the same view twice.

Per camera: name, town/valley/coords, whether the page publishes temperature,
public viewing URL, current-frame URL, history pattern, and online status.
Every history claim carries a `status` — `verified` (actually fetched),
`likely` (strong evidence, not fetched), or `unknown` — so inferences are not
mistaken for facts.

### Providers

| Provider | Resolution | Frame access | History |
| --- | --- | --- | --- |
| Vision-Environnement | 3632x1632 | direct JPEG | rolling 24h timelapse MP4 only |
| bergfex | 1280x720 | direct JPEG | **verified** frame archive, ~200 days |
| Viewsurf | 4934x959 | epoch-addressed JPEG | likely, needs an index to enumerate |
| Neos360 | ? | none found (JS-driven) | likely (datepicker), not established |

`lequeyras.com/webcams/` is an aggregator, not a source — useful for
discovering cameras in this catchment, but it embeds the four above.

## Historic data (bergfex)

bergfex keeps a **rolling ~200-day archive** per webcam, indexed by:

```
https://images.bergfex.at/ajax/webcamsarchive/?id=<camId>&date=<YYYY-MM-DD>&size=6
```

It returns `{hour, min, filetime, src}` entries; `src` is a direct 1280x720
JPEG. `size` ranges 1..6; 6 is the largest (5 returns the same file). Dates
outside the window return `null`.

Cadence degrades with age:

| Age            | Cadence   | Frames/day |
| -------------- | --------- | ---------- |
| last ~6 days   | 15 min    | ~63        |
| ~7d to ~5 mo   | hourly    | ~17        |
| ~5 mo to ~200d | 2-hourly  | ~6         |

Daylight only (roughly 05:00-21:00, narrower in winter). A full backfill is
roughly **3,200 images / ~700 MB** per camera.

Because the window rolls, last winter's snow imagery ages out a day at a
time — worth backfilling sooner rather than later if history is wanted.

## Scripts

> **Both scripts are currently broken.** They were written against an earlier
> flat `webcams.json` config that has since been removed in favour of
> `catalogue.json`, whose shape differs (nested `sources`, no top-level
> `slug`/`url`). Neither will run until rewired.

- `fetch_webcams.py` — fetches each camera's current frame and saves it to
  `data/<slug>/<YYYY-MM-DD>/<HH-MM-SS>Z.jpg` (UTC), skipping writes when the
  image is byte-identical to the last one saved.
- `backfill.py` — walks the bergfex archive into that same layout, skipping
  files already on disk so it is resumable.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Open decisions

- **Scraper config** — whether `fetch_webcams.py` reads `catalogue.json`
  directly (selecting online cameras and their preferred source) or keeps a
  separate derived config. Leaning toward reading it directly: only seven
  cameras, and a second file is what just caused drift.
- **Preferred source** — currently Vision-Environnement where available, on
  the grounds that it is the upstream operator. Worth revisiting: resolution
  is not needed, and bergfex is the only source with a verified frame-level
  archive and a stable one-URL-per-fetch pattern.
- **Scheduling** — how capture runs recurrently (local cron, GitHub Actions,
  etc.) is not set up.
- **Storage** — images land on local disk under `data/` (git-ignored). May
  move to object storage depending on volume and where scheduling runs.
