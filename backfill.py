#!/usr/bin/env python3
"""Backfill archived frames from the bergfex archive, one per hour per camera.

This is the script the cron runs. Reads catalogue.json, takes every camera
with a bergfex source, and for each day in a rolling window (default: the
last 15 days) downloads, for each daylight hour, the archived frame closest
to that hour. Already-downloaded files are skipped, so re-running (e.g. on
the next cron tick) only fetches what's actually missing.

Rather than tracking a "last run" timestamp, the window is simply attempted
in full every run. This is deliberately more than a cron gap needs: a missed
or delayed run self-heals on the next one, and there is no state file to
persist or corrupt. Keep the window comfortably inside the shallowest
archive retention in play (bergfex is ~200 days).

bergfex is the only source in the catalogue with a frame-level archive. Its
window is a rolling ~200 days and the depth differs per camera, so how much
history is reachable depends on when you run this - see each camera's
pictures.json for what was actually found.

Availability is deliberately probed day by day rather than binary-searched
for an earliest date: cameras can go dark mid-window (Abriès and Pont de
l'Echalp both have a ~1 month outage in May 2026), so "available on date X"
does not imply available afterwards.

An hour with no frame is recorded as missing, never inferred to mean
anything about conditions - a camera being off is an equipment fact, not an
observation.

Usage:
    python backfill.py                                  # rolling 15-day window, hourly, all cameras
    python backfill.py --window 30
    python backfill.py --camera ceillac-espace-nordique
    python backfill.py --dry-run

    # one-off historical/weekly sampling (the old default):
    python backfill.py --start 2025-12-01 --end 2026-04-30 --weekday monday --hour 12
"""
import argparse
import json
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).parent
CATALOGUE_PATH = ROOT / "catalogue.json"
DATA_DIR = ROOT / "data"
INDEX_URL = "https://images.bergfex.at/ajax/webcamsarchive/"
USER_AGENT = "Mozilla/5.0 (compatible; webcam-scraper/1.0)"
TIMEOUT = 30
RETRIES = 3
DELAY = 0.3
# size=6 is the largest the archive offers (1280x720); 5 returns the same file.
ARCHIVE_SIZE = 6
# The archive's hour/min fields are a 15-minute grid label, not the real
# capture time - entry["filetime"] (a Unix epoch) is bergfex's own receipt
# timestamp, which is closer but still not exact: it can lag the time
# actually burned into the image's overlay by a couple of minutes. There is
# no source of the literal capture instant other than that overlay, which is
# not otherwise exposed by the archive. Used only to render filetime in the
# cameras' own local time for filenames/records.
CAMERA_TZ = ZoneInfo("Europe/Paris")

# Rolling backfill window: how many days back from today to (re-)attempt.
DEFAULT_WINDOW_DAYS = 15
# The archive itself is daylight-only (roughly 05:00-21:00, narrower in
# winter), so there is nothing to find outside this range.
DAYLIGHT_START_HOUR = 5
DAYLIGHT_END_HOUR = 21  # inclusive

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday",
            "friday", "saturday", "sunday"]

# pictures.json only distinguishes whether a picture exists or not - whether
# this run downloaded it or found it already present is scraper bookkeeping,
# not something a consumer of the file needs. That distinction still shows
# up in this run's console summary, from the pre-collapse status below.
STATUS_FOR_FILE = {"downloaded": "ok", "present": "ok", "would-download": "ok"}


def load_cameras(camera_id=None):
    """Cameras from the catalogue that have a bergfex source."""
    with CATALOGUE_PATH.open(encoding="utf-8") as f:
        catalogue = json.load(f)

    cams = []
    for cam in catalogue["webcams"]:
        source = next((s for s in cam["sources"] if s["provider"] == "bergfex"), None)
        if source:
            cams.append({"id": cam["id"], "name": cam["name"],
                         "catchment": cam["catchment"],
                         "bergfex_id": source["camera_id"]})

    if camera_id:
        cams = [c for c in cams if c["id"] == camera_id]
        if not cams:
            sys.exit(f"no camera in catalogue.json with id {camera_id!r} "
                     "(or it has no bergfex source)")
    return cams


def fetch_index(session, bergfex_id, day):
    """Archive index for one camera-day. [] if the camera has nothing that day."""
    for attempt in range(RETRIES):
        try:
            resp = session.get(
                INDEX_URL,
                params={"id": bergfex_id, "date": day.isoformat(),
                        "size": ARCHIVE_SIZE},
                timeout=TIMEOUT,
            )
            # A camera with no archive at all 404s rather than returning an
            # empty list (Aiguilles does this). That is a real answer, not a
            # transient failure, so take it at face value and don't retry.
            if resp.status_code == 404:
                return []
            resp.raise_for_status()
            if not resp.text.strip():
                return []
            return resp.json() or []
        except (requests.RequestException, ValueError):
            if attempt == RETRIES - 1:
                raise
            time.sleep(1 + attempt)
    return []


def closest_to_hour(entries, hour):
    """The entry nearest a target hour. Archive cadence is coarse when old
    (2-hourly beyond ~5 months), so an exact on-the-hour frame is not
    guaranteed - two adjacent target hours can resolve to the same entry."""
    target = hour * 60
    return min(entries, key=lambda e: abs(e["hour"] * 60 + e["min"] - target))


def target_days(start, end, weekday=None):
    """Days in [start, end], oldest first. Every day, unless weekday (0=Monday)
    is given, in which case only that weekday."""
    if weekday is None:
        day = start
        while day <= end:
            yield day
            day += timedelta(days=1)
    else:
        day = start + timedelta(days=(weekday - start.weekday()) % 7)
        while day <= end:
            yield day
            day += timedelta(days=7)


def daylight_hours():
    return range(DAYLIGHT_START_HOUR, DAYLIGHT_END_HOUR + 1)


def load_pictures(cam):
    path = DATA_DIR / cam["catchment"] / cam["id"] / "pictures.json"
    if path.exists():
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    return {"webcam_id": cam["id"], "catchment": cam["catchment"], "pictures": {}}


def write_pictures(cam, pictures):
    pictures["updated"] = datetime.now().isoformat(timespec="seconds")
    path = DATA_DIR / cam["catchment"] / cam["id"] / "pictures.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(pictures, indent=2), encoding="utf-8")


def sample_hour(session, cam, day, hour, entries, dry_run):
    """Resolve one camera-day-hour against an already-fetched day index.
    Returns a pictures.json record."""
    if not entries:
        # Either outside the retention window or the camera was off. The
        # archive does not distinguish the two, so neither do we.
        return {"status": "unavailable"}

    entry = closest_to_hour(entries, hour)
    capture_time = datetime.fromtimestamp(entry["filetime"], tz=CAMERA_TZ)
    stamp = capture_time.strftime("%H-%M-%S")
    out_path = DATA_DIR / cam["catchment"] / cam["id"] / day.isoformat() / f"{stamp}.jpg"
    record = {"archive_time": capture_time.isoformat(timespec="seconds"),
              "path": str(out_path.relative_to(ROOT))}

    if out_path.exists():
        record["status"] = "present"
        return record
    if dry_run:
        record["status"] = "would-download"
        return record

    try:
        img = session.get(entry["src"], timeout=TIMEOUT)
        img.raise_for_status()
    except requests.RequestException as exc:
        return {"status": "error", "detail": str(exc)}

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(img.content)
    record.update(status="downloaded", bytes=len(img.content))
    time.sleep(DELAY)
    return record


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", help="YYYY-MM-DD (default: --window days before today)")
    ap.add_argument("--end", help="YYYY-MM-DD (default: today)")
    ap.add_argument("--window", type=int, default=DEFAULT_WINDOW_DAYS,
                    help=f"rolling window size in days, ending today "
                         f"(default {DEFAULT_WINDOW_DAYS}); ignored if --start is given")
    ap.add_argument("--weekday", choices=WEEKDAYS,
                    help="only attempt this weekday (default: every day)")
    ap.add_argument("--hour", type=int,
                    help="only attempt this target hour, local camera time "
                         f"(default: every hour {DAYLIGHT_START_HOUR:02d}-"
                         f"{DAYLIGHT_END_HOUR:02d})")
    ap.add_argument("--camera", help="only this catalogue id")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    end = date.fromisoformat(args.end) if args.end else date.today()
    start = (date.fromisoformat(args.start) if args.start
             else end - timedelta(days=args.window - 1))
    if start > end:
        sys.exit("--start must be on or before --end")
    weekday = WEEKDAYS.index(args.weekday) if args.weekday else None
    hours = [args.hour] if args.hour is not None else list(daylight_hours())

    cams = load_cameras(args.camera)
    days = list(target_days(start, end, weekday))
    print(f"{len(cams)} cameras x {len(days)} days x {len(hours)} hours/day "
          f"({start} .. {end})")

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT

    for cam in cams:
        pictures = load_pictures(cam)
        counts = {}

        for day in days:
            try:
                entries = fetch_index(session, cam["bergfex_id"], day)
            except (requests.RequestException, ValueError) as exc:
                entries, day_error = [], str(exc)
            else:
                day_error = None

            day_key = day.isoformat()
            day_records = pictures["pictures"].setdefault(day_key, {})
            for hour in hours:
                if day_error is not None:
                    record = {"status": "error", "detail": day_error}
                else:
                    record = sample_hour(session, cam, day, hour, entries, args.dry_run)
                counts[record["status"]] = counts.get(record["status"], 0) + 1

                file_record = dict(record)
                file_record["status"] = STATUS_FOR_FILE.get(record["status"], record["status"])
                day_records[f"{hour:02d}"] = file_record

        if not args.dry_run:
            write_pictures(cam, pictures)

        summary = ", ".join(f"{v} {k}" for k, v in sorted(counts.items()))
        print(f"  {cam['name'][:38]:<38} {summary}")


if __name__ == "__main__":
    raise SystemExit(main())
