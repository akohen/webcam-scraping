#!/usr/bin/env python3
"""Backfill historic webcam frames from the bergfex archive.

BROKEN: webcams.json was removed in favour of catalogue.json, which has a
different shape (one entry per physical camera, providers nested under
`sources`). This script needs rewiring against it before it will run.


bergfex keeps a rolling ~200-day archive per webcam, exposed as a JSON index
at images.bergfex.at/ajax/webcamsarchive/. Resolution degrades with age
(15-minute for the last ~week, hourly for ~5 months, then 2-hourly), and
anything older than ~200 days is dropped entirely.

This walks back day by day, saves each archived frame into the same layout
the live scraper uses (data/<slug>/<YYYY-MM-DD>/<HH-MM-SS>Z.jpg), and skips
files already on disk so it can be re-run/resumed safely.

Usage:
    python backfill.py                  # full available window, all cameras
    python backfill.py --days 30        # only the last 30 days
    python backfill.py --start 2026-02-01 --end 2026-04-30
    python backfill.py --slug saint-veran-vallee-aigues
    python backfill.py --dry-run        # count what would be downloaded
"""
import argparse
import json
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

ROOT = Path(__file__).parent
CONFIG_PATH = ROOT / "webcams.json"
DATA_DIR = ROOT / "data"
INDEX_URL = "https://images.bergfex.at/ajax/webcamsarchive/"
USER_AGENT = "Mozilla/5.0 (compatible; webcam-scraper/1.0)"
TIMEOUT = 30
# size=6 is the largest the archive offers (1280x720); 5 returns the same file.
ARCHIVE_SIZE = 6
# Be polite to the CDN: a short pause between requests.
DELAY = 0.3
# The archive window is ~200 days; go a bit past it and let empty days stop us.
MAX_DAYS = 210
# Consecutive empty days before we assume we've run past the archive window.
EMPTY_STREAK_LIMIT = 5


def load_webcams(slug=None):
    with CONFIG_PATH.open(encoding="utf-8") as f:
        cams = json.load(f)
    if slug:
        cams = [c for c in cams if c["slug"] == slug]
        if not cams:
            sys.exit(f"no webcam in webcams.json with slug {slug!r}")
    return cams


def archive_id(cam):
    """The numeric bergfex webcam id, taken from the camera's image URL."""
    if "archive_id" in cam:
        return cam["archive_id"]
    url = cam.get("url", "")
    if "id=" in url:
        return url.split("id=")[1].split("&")[0]
    return None


def fetch_index(session, cam_id, day):
    """Return the archive index for one camera-day, or [] if none exists."""
    resp = session.get(
        INDEX_URL,
        params={"id": cam_id, "date": day.isoformat(), "size": ARCHIVE_SIZE},
        timeout=TIMEOUT,
    )
    resp.raise_for_status()
    entries = resp.json()
    return entries or []


def backfill_day(session, slug, cam_id, day, dry_run):
    """Download every archived frame for one camera-day. Returns (saved, skipped)."""
    try:
        entries = fetch_index(session, cam_id, day)
    except (requests.RequestException, ValueError) as exc:
        print(f"[{slug}] {day} index failed: {exc}", file=sys.stderr)
        return 0, 0

    if not entries:
        return 0, 0

    day_dir = DATA_DIR / slug / day.isoformat()
    saved = skipped = 0

    for entry in entries:
        # Name frames by their archive slot, matching the live scraper's layout.
        stamp = f"{entry['hour']:02d}-{entry['min']:02d}-00Z.jpg"
        out_path = day_dir / stamp
        if out_path.exists():
            skipped += 1
            continue
        if dry_run:
            saved += 1
            continue

        try:
            img = session.get(entry["src"], timeout=TIMEOUT)
            img.raise_for_status()
        except requests.RequestException as exc:
            print(f"[{slug}] {day} {stamp} download failed: {exc}", file=sys.stderr)
            continue

        day_dir.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(img.content)
        saved += 1
        time.sleep(DELAY)

    return saved, skipped


def daterange(start, end):
    """Yield days from end back to start, newest first."""
    day = end
    while day >= start:
        yield day
        day -= timedelta(days=1)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int,
                    help=f"how many days back to go (default: up to {MAX_DAYS})")
    ap.add_argument("--start", help="earliest date to fetch, YYYY-MM-DD")
    ap.add_argument("--end", help="latest date to fetch, YYYY-MM-DD (default: today)")
    ap.add_argument("--slug", help="only backfill this one camera")
    ap.add_argument("--dry-run", action="store_true",
                    help="report what would be downloaded without saving")
    args = ap.parse_args()

    end = date.fromisoformat(args.end) if args.end else datetime.now().date()
    if args.start:
        start = date.fromisoformat(args.start)
    else:
        start = end - timedelta(days=(args.days or MAX_DAYS) - 1)

    cams = load_webcams(args.slug)
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT

    for cam in cams:
        slug = cam["slug"]
        cam_id = archive_id(cam)
        if not cam_id:
            print(f"[{slug}] no archive id, skipping", file=sys.stderr)
            continue

        print(f"[{slug}] backfilling {start} .. {end}")
        total_saved = total_skipped = empty_streak = 0

        for day in daterange(start, end):
            saved, skipped = backfill_day(session, slug, cam_id, day, args.dry_run)
            total_saved += saved
            total_skipped += skipped

            if saved == 0 and skipped == 0:
                empty_streak += 1
                if empty_streak >= EMPTY_STREAK_LIMIT:
                    print(f"[{slug}] {empty_streak} empty days at {day}, "
                          "past the archive window - stopping")
                    break
            else:
                empty_streak = 0
                print(f"[{slug}] {day}: {saved} saved, {skipped} already present")

        verb = "would download" if args.dry_run else "downloaded"
        print(f"[{slug}] done - {verb} {total_saved}, "
              f"{total_skipped} already on disk")


if __name__ == "__main__":
    raise SystemExit(main())
