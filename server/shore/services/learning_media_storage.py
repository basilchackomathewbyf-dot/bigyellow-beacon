"""Persist generated hero images under MEDIA_DIR (served at /media/{id}.png)."""

from __future__ import annotations

from typing import Any, Dict, List

from config import MEDIA_DIR
from contract.uuid7 import uuid7_str


def save_hero_images(image_bytes_list: List[bytes], *, origin: str) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    for data in image_bytes_list:
        if not data:
            continue
        media_id = uuid7_str()
        path = MEDIA_DIR / f"{media_id}.png"
        path.write_bytes(data)
        items.append(
            {
                "id": media_id,
                "kind": "image",
                "url": f"/media/{media_id}.png",
                "bytes": len(data),
                "primary": False,
                "origin": origin,
            }
        )
    return items