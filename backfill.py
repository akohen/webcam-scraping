#!/usr/bin/env python3
"""Sample historic frames from the bergfex archive, one per week per camera.

Reads catalogue.json, takes every camera with a bergfex source, and for each
target day (Mondays by default) downloads the archived frame closest to a
target hour (noon by default).

bergfex is the only source in the catalogue with a frame-level archive. Its
window is a rolling ~200 days and the depth differs per camera, so how much
of a past season is reachable depends on when you run this - see the coverage
report it writes.

Availability is deliberately probed day by day rather than binary-searched
for an earliest date: cameras can go dark mid-window (Abriès and Pont de
l'Echalp both have a ~1 month outage in May 2026), so "available on date X"
does not imply available afterwards.

A day with no frame is recorded as missing, never inferred to mean anything
about conditions - a camera being off is an equipment fact, not an
observation.

Usage:
    python backfill.py                                  # winter 2025-26, Mondays at noon
    python backfill.py --start 2026-02-01 --end 2026-04-30
    python backfill.py --weekday sunday --hour 14
    python backfill.py --camera ceillac-espace-nordique
    python backfill.py --dry-run
"""
import argparse
import json
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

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
# Default season: the 2025-26 winter. Most of its early half is already past
# the retention window, which the coverage report makes explicit.
DEFAULT_START = "2025-12-01"
DEFAULT_END = "2026-04-30"

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday",
            "friday", "saturday", "sunday"]


def load_cameras(camera_id=None):
    """Cameras from the catalogue that have a bergfex source."""
    with CATALOGUE_PATH.open(encoding="utf-8") as f:
        catalogue = json.load(f)

    cams = []
    for cam in catalogue["webcams"]:
        source = next((s for s in cam["sources"] if s["provider"] == "bergfex"), None)
        if source:
            cams.append({"id": cam["id"], "name": cam["name"],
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
    (2-hourly beyond ~5 months), so an exact noon frame is not guaranteed."""
    target = hour * 60
    return min(entries, key=lambda e: abs(e["hour"] * 60 + e["min"] - target))


def target_days(start, end, weekday):
    """Every matching weekday in [start, end], oldest first."""
    day = start + timedelta(days=(weekday - start.weekday()) % 7)
    while day <= end:
        yield day
        day += timedelta(days=7)


def sample_day(session, cam, day, hour, dry_run):
    """Fetch one camera-day. Returns a coverage record."""
    record = {"date": day.isoformat(), "status": None}

    try:
        entries = fetch_index(session, cam["bergfex_id"], day)
    except (requests.RequestException, ValueError) as exc:
        record.update(status="error", detail=str(exc))
        return record

    if not entries:
        # Either outside the retention window or the camera was off. The
        # archive does not distinguish the two, so neither do we.
        record["status"] = "unavailable"
        return record

    entry = closest_to_hour(entries, hour)
    stamp = f"{entry['hour']:02d}-{entry['min']:02d}-00"
    out_path = DATA_DIR / cam["id"] / day.isoformat() / f"{stamp}Z.jpg"
    record.update(time=f"{entry['hour']:02d}:{entry['min']:02d}",
                  path=str(out_path.relative_to(ROOT)))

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
        record.update(status="error", detail=str(exc))
        return record

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(img.content)
    record.update(status="downloaded", bytes=len(img.content))
    time.sleep(DELAY)
    return record


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", default=DEFAULT_START, help="YYYY-MM-DD")
    ap.add_argument("--end", default=DEFAULT_END, help="YYYY-MM-DD")
    ap.add_argument("--weekday", default="monday", choices=WEEKDAYS)
    ap.add_argument("--hour", type=int, default=12,
                    help="target hour, local camera time (default 12)")
    ap.add_argument("--camera", help="only this catalogue id")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--report", default="coverage.json",
                    help="where to write the coverage report")
    args = ap.parse_args()

    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    if start > end:
        sys.exit("--start must be on or before --end")
    weekday = WEEKDAYS.index(args.weekday)

    cams = load_cameras(args.camera)
    days = list(target_days(start, end, weekday))
    print(f"{len(cams)} cameras x {len(days)} {args.weekday}s "
          f"({start} .. {end}), target {args.hour:02d}:00")

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    coverage = {}

    for cam in cams:
        records = [sample_day(session, cam, d, args.hour, args.dry_run)
                   for d in days]
        coverage[cam["id"]] = records

        got = [r for r in records
               if r["status"] in ("downloaded", "present", "would-download")]
        counts = {}
        for r in records:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        summary = ", ".join(f"{v} {k}" for k, v in sorted(counts.items()))
        span = f"{got[0]['date']} .. {got[-1]['date']}" if got else "nothing available"
        print(f"  {cam['name'][:38]:<38} {summary}")
        print(f"  {'':<38} covered: {span}")

    report = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "range": {"start": start.isoformat(), "end": end.isoformat()},
        "weekday": args.weekday,
        "target_hour": args.hour,
        "note": "status 'unavailable' means the archive held no frame that day - "
                "either outside the retention window or the camera was off. It "
                "carries no information about conditions.",
        "cameras": coverage,
    }
    (ROOT / args.report).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\ncoverage report: {args.report}")


if __name__ == "__main__":
    raise SystemExit(main())
