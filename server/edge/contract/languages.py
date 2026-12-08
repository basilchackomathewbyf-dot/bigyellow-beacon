"""
Crew language catalog (Google Cloud Translation NMT codes) + fleet-pinned subset.
"""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

_CATALOG_PATH = Path(__file__).resolve().parent / "translate_languages.json"

with _CATALOG_PATH.open(encoding="utf-8") as _f:
    _CATALOG = json.load(_f)

TRANSLATE_LANGUAGES: List[Dict[str, str]] = _CATALOG["languages"]
PINNED_CREW_LANGUAGE_CODES: List[str] = _CATALOG.get("pinned", ["en", "hi", "tl", "uk", "id"])

_CODE_TO_NAME: Dict[str, str] = {row["code"]: row["name"] for row in TRANSLATE_LANGUAGES}

SUPPORTED_CREW_LANGUAGE_CODES: Set[str] = {row["code"] for row in TRANSLATE_LANGUAGES}

# Fleet microlearning / anchor targets (subset of translate catalog).
BEACON_CREW_LANGUAGES: List[Dict[str, str]] = [
    {"code": code, "label": _CODE_TO_NAME.get(code, code)}
    for code in PINNED_CREW_LANGUAGE_CODES
]

_ALIASES = {
    "english": "en",
    "iw": "he",
    "jw": "jv",
    "zh": "zh-CN",
}


def _canonical_code(code: str) -> Optional[str]:
    if code in SUPPORTED_CREW_LANGUAGE_CODES:
        return code
    lower = code.lower()
    if lower in _ALIASES:
        alt = _ALIASES[lower]
        if alt in SUPPORTED_CREW_LANGUAGE_CODES:
            return alt
    for row in TRANSLATE_LANGUAGES:
        if row["code"].lower() == lower:
            return row["code"]
    return None


def normalize_crew_language(code: Optional[str], default: str = "en") -> str:
    if not code:
        return default
    raw = code.strip()
    if not raw:
        return default
    hit = _canonical_code(raw)
    if hit:
        return hit
    return default


def crew_languages_payload() -> Dict[str, Any]:
    languages = [
        {
            "code": row["code"],
            "name": row["name"],
            "label": row["name"],
            "pinned": row["code"] in PINNED_CREW_LANGUAGE_CODES,
        }
        for row in TRANSLATE_LANGUAGES
    ]
    return {
        "source": _CATALOG.get("source"),
        "languages": languages,
        "pinned": PINNED_CREW_LANGUAGE_CODES,
        "default": "en",
    }