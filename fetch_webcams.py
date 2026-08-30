#!/usr/bin/env python3
"""Download the current frame from each configured webcam and save it to disk.

BROKEN: webcams.json was removed in favour of catalogue.json, which has a
different shape (one entry per physical camera, providers nested under
`sources`). This script needs rewiring against it before it will run.

Reads webcams.json for the list of cameras, fetches each one's image URL,
and writes it under data/<slug>/<YYYY-MM-DD>/<HH-MM-SS>Z.jpg (UTC). If the
image is byte-identical to the last one saved for that camera, the fetch is
skipped so re-running this more often than a camera actually updates doesn't
pile up duplicate frames.
"""
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).parent
CONFIG_PATH = ROOT / "webcams.json"
DATA_DIR = ROOT / "data"
USER_AGENT = "Mozilla/5.0 (compatible; webcam-scraper/1.0)"
TIMEOUT = 15


def load_webcams():
    with CONFIG_PATH.open(encoding="utf-8") as f:
        return json.load(f)


def fetch(url):
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    resp.raise_for_status()
    return resp.content


def save_if_new(slug, content, now):
    cam_dir = DATA_DIR / slug
    cam_dir.mkdir(parents=True, exist_ok=True)
    hash_path = cam_dir / ".last_hash"
    digest = hashlib.sha256(content).hexdigest()

    if hash_path.exists() and hash_path.read_text().strip() == digest:
        return None

    day_dir = cam_dir / now.strftime("%Y-%m-%d")
    day_dir.mkdir(exist_ok=True)
    out_path = day_dir / f"{now.strftime('%H-%M-%S')}Z.jpg"
    out_path.write_bytes(content)
    hash_path.write_text(digest)
    return out_path


def main():
    webcams = load_webcams()
    now = datetime.now(timezone.utc)
    exit_code = 0

    for cam in webcams:
        slug = cam["slug"]
        try:
            content = fetch(cam["url"])
        except requests.RequestException as exc:
            print(f"[{slug}] fetch failed: {exc}", file=sys.stderr)
            exit_code = 1
            continue

        saved = save_if_new(slug, content, now)
        if saved:
            print(f"[{slug}] saved {saved.relative_to(ROOT)}")
        else:
            print(f"[{slug}] unchanged, skipped")

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
