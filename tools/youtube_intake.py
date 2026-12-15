"""Resolve one YouTube video and locate previous StrataPainter audits offline."""

import argparse
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit


DOCS = Path(__file__).resolve().parents[1] / "docs"
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")


def video_id(link):
    url = urlsplit(link.strip())
    if url.scheme not in {"https", "http"} or url.username is not None or url.port:
        raise ValueError("Expected a direct YouTube video URL.")
    path = url.path.rstrip("/")
    candidate = ""
    if url.hostname == "youtu.be":
        candidate = path[1:]
    elif url.hostname in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
        if path == "/watch":
            ids = parse_qs(url.query, keep_blank_values=True).get("v", [])
            if len(ids) == 1:
                candidate = ids[0]
        elif path.startswith(("/shorts/", "/live/", "/embed/")):
            candidate = path.split("/", 2)[2]
    if not VIDEO_ID.fullmatch(candidate):
        raise ValueError("Expected one YouTube watch, short, live, embed or youtu.be video.")
    return candidate


def intake(link):
    key = video_id(link)
    # Ignore time offsets and share tokens for identity. Never persist the input URL.
    report = f"docs/videos/{key}.md"
    matches = []
    for path in sorted(DOCS.rglob("*.md")):
        if key in path.read_text(encoding="utf-8") and path.name != "YOUTUBE_FEATURE_TRACKER.md":
            matches.append(path.relative_to(DOCS.parent).as_posix())
    return {
        "video_id": key,
        "watch": f"https://www.youtube.com/watch?v={key}",
        "existing_references": matches,
        "report_if_new": report,
        "tracker": "docs/YOUTUBE_FEATURE_TRACKER.md",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    args = parser.parse_args()
    try:
        result = intake(args.url)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
