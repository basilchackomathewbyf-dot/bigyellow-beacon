"""Copy shore learning hero files into edge uploads so crew can load /media/{name}."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import httpx

from config import SHORE_URL

logger = logging.getLogger("edge.learning_media")

UPLOADS_DIR = Path(__file__).resolve().parent.parent / "uploads"
_MEDIA_NAME = re.compile(r"/media/([^/?#]+)")
_UPLOADS_NAME = re.compile(r"/uploads/([^/?#]+)")


def mirror_learning_media(media: Any) -> None:
    if not isinstance(media, list):
        return
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    for item in media:
        if isinstance(item, dict):
            _mirror_one(str(item.get("url") or ""))


def _mirror_one(url: str) -> None:
    raw = (url or "").strip()
    if not raw:
        return
    kind = "media"
    match = _MEDIA_NAME.search(raw)
    if not match:
        match = _UPLOADS_NAME.search(raw)
        if match:
            kind = "uploads"
    if not match:
        return
    name = Path(match.group(1)).name
    if not name or name in (".", ".."):
        return
    dest = UPLOADS_DIR / name
    if dest.is_file() and dest.stat().st_size > 0:
        return
    if kind == "uploads":
        # Ticket photos authored on edge already live here; shore may reference /uploads paths.
        return
    source = f"{SHORE_URL.rstrip('/')}/media/{name}"
    try:
        res = httpx.get(source, timeout=30.0)
    except httpx.HTTPError as ex:
        logger.warning("Could not fetch learning media %s: %s", name, ex)
        return
    if res.status_code != 200 or not res.content:
        logger.warning("Learning media %s returned HTTP %s from shore", name, res.status_code)
        return
    dest.write_bytes(res.content)
    logger.info("Mirrored learning media %s (%s bytes)", name, len(res.content))
