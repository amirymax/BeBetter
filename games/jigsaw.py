"""
Jigsaw levels: one photo per level, more pieces as levels go up.
Photos: Unsplash License (via picsum.photos), credits in jigsaw_credits.json; files in static/jigsaw/.
To add a level: put NN.jpg (800×800) in static/jigsaw/, a 240×240 copy in static/jigsaw/thumbs/,
and a line in jigsaw_credits.json.
"""
import json
from functools import lru_cache
from pathlib import Path

from django.conf import settings

# (last level of the tier, pieces per side)
TIERS = [(5, 3), (10, 4), (18, 5), (27, 6), (38, 7), (10_000, 8)]


@lru_cache
def photos() -> list[dict]:
    return json.loads((Path(__file__).parent / "jigsaw_credits.json").read_text())


def level_count() -> int:
    return len(photos())


def grid(level: int) -> int:
    return next(side for last, side in TIERS if level <= last)


def level_json(level: int) -> dict:
    p = photos()[level - 1]
    base = f"/{settings.STATIC_URL.strip('/')}/jigsaw"
    return {
        "level": level,
        "grid": grid(level),
        "image": f"{base}/{p['file']}",
        "thumb": f"{base}/thumbs/{p['file']}",
        "author": p["author"],
        "source": p["source"],
    }
