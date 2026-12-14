"""
Maritime industry headlines for ticket-based microlearning drafts.
Fetches public RSS feeds when enabled; uses a small curated fallback when offline.
No crew identifiers or reporter_ref are sent in queries.
"""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional, Sequence, Set

import httpx

from config import MARITIME_NEWS_ENABLED, MARITIME_NEWS_RSS_URLS

logger = logging.getLogger("shore.maritime_news")

_CACHE_AT: Optional[datetime] = None
_CACHE_ITEMS: List[Dict[str, Any]] = []
_CACHE_TTL = timedelta(minutes=30)

_DEFAULT_RSS = (
    ("Maritime Executive", "https://maritime-executive.com/rss"),
    ("Splash247", "https://splash247.com/feed/"),
)

_CURATED_FALLBACK: List[Dict[str, Any]] = [
    {
        "title": "PSC focus: crane hydraulics and oily decks",
        "summary": "Leaking crane hydraulics and slippery walkways remain common detainable findings—fix leaks and keep decks clean.",
        "source_name": "Fleet safety bulletin",
        "url": "https://maritime-executive.com",
        "origin": "curated-fallback",
    },
    {
        "title": "Mooring snap-back training in the spotlight",
        "summary": "Mark snap-back zones and replace shock-loaded synthetic tails before the next berthing.",
        "source_name": "Fleet safety bulletin",
        "url": "https://splash247.com",
        "origin": "curated-fallback",
    },
    {
        "title": "Enclosed-space entry: test the atmosphere first",
        "summary": "Use a calibrated gas meter and a signed permit before anyone enters a tank or void space.",
        "source_name": "IMO",
        "url": "https://www.imo.org",
        "origin": "curated-fallback",
    },
]

_STRIP_TAGS = re.compile(r"<[^>]+>")
_WORD = re.compile(r"[a-z][a-z0-9_-]{3,}", re.I)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
# Shore-side / finance headlines — not useful on board.
_EXCLUDE_CREW = re.compile(
    r"\b("
    r"ipo|merger|acquir|quarterly\s+earnings|stock\s+price|dividend|"
    r"charter\s+rate|freight\s+index|newbuilding|shipyard\s+order|"
    r"appoints?\s+(ceo|chairman)|chief\s+executive|"
    r"conference\s+agenda|exhibition\s+booth|webinar\s+registration|"
    r"revenue\s+growth|profit\s+warning|share\s+buyback"
    r")\b",
    re.I,
)
_CREW_ONBOARD_TOPICS = frozenset(
    {
        "safety",
        "fire",
        "mooring",
        "snap-back",
        "snapback",
        "enclosed",
        "confined",
        "loto",
        "lockout",
        "tagout",
        "hydraulic",
        "crane",
        "liferaft",
        "lifeboat",
        "muster",
        "drill",
        "psc",
        "detention",
        "casualty",
        "injury",
        "fatality",
        "hypoxia",
        "toxic",
        "bunker",
        "spill",
        "pilot ladder",
        "gangway",
        "hot work",
        "permit",
        "seafarer",
        "deck",
        "engine",
        "cargo",
        "lashing",
        "ppe",
        "slip",
        "trip",
        "fall",
        "line of fire",
        "whip check",
        "breathing",
        "gas meter",
        "maintenance",
        "housekeeping",
        "inspection",
    }
)


def _strip_html(text: str) -> str:
    if not text:
        return ""
    cleaned = _STRIP_TAGS.sub(" ", text)
    return " ".join(cleaned.split())


def crew_one_or_two_liner(text: str, *, max_sentences: int = 2, max_chars: int = 180) -> str:
    """Short summary for crew cards — at most two sentences."""
    cleaned = _strip_html(text).strip()
    if not cleaned:
        return ""
    sentences = [s.strip() for s in _SENTENCE_SPLIT.split(cleaned) if s.strip()]
    if not sentences:
        sentences = [cleaned]
    kept: List[str] = []
    total = 0
    for sentence in sentences:
        if len(kept) >= max_sentences:
            break
        if kept and total + len(sentence) > max_chars:
            break
        kept.append(sentence)
        total += len(sentence) + 1
    out = " ".join(kept)
    if len(out) > max_chars:
        out = out[: max_chars - 1].rsplit(" ", 1)[0] + "…"
    return out


def _crew_title(text: str, max_chars: int = 100) -> str:
    t = _strip_html(text).strip()
    if len(t) <= max_chars:
        return t
    return t[: max_chars - 1].rsplit(" ", 1)[0] + "…"


def _text_is_crew_relevant(text: str, terms: Set[str]) -> bool:
    lowered = text.lower()
    if _EXCLUDE_CREW.search(lowered):
        return False
    if any(t in lowered for t in terms if len(t) >= 4):
        return True
    return any(topic in lowered for topic in _CREW_ONBOARD_TOPICS)


def format_headline_for_crew(item: Dict[str, Any], terms: Set[str]) -> Dict[str, Any]:
    """Normalize RSS/curated rows for shipboard crew (short, actionable)."""
    title = _crew_title(item.get("title") or "")
    raw_summary = item.get("summary") or title
    summary = crew_one_or_two_liner(raw_summary)
    if not summary and title:
        summary = crew_one_or_two_liner(title)
    out = dict(item)
    out["title"] = title
    out["summary"] = summary
    out["crew_relevant"] = _text_is_crew_relevant(f"{title} {summary}", terms)
    return out


def _parse_rss(xml_text: str, source_name: str) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return items
    channel = root.find("channel")
    if channel is None and root.tag.endswith("rss"):
        channel = root.find("./channel")
    nodes = channel.findall("item") if channel is not None else root.findall(".//item")
    for node in nodes[:25]:
        title = (node.findtext("title") or "").strip()
        link = (node.findtext("link") or "").strip()
        desc = _strip_html(node.findtext("description") or node.findtext("summary") or "")
        pub = node.findtext("pubDate") or node.findtext("published")
        published_at: Optional[str] = None
        if pub:
            try:
                published_at = parsedate_to_datetime(pub).astimezone(timezone.utc).isoformat()
            except (TypeError, ValueError, OverflowError):
                published_at = None
        if not title:
            continue
        items.append(
            {
                "title": _crew_title(title, max_chars=120),
                "summary": crew_one_or_two_liner(desc or title),
                "source_name": source_name,
                "url": link or "https://maritime-executive.com",
                "published_at": published_at,
                "origin": "rss",
            }
        )
    return items


def _rss_feeds() -> Sequence[tuple[str, str]]:
    if MARITIME_NEWS_RSS_URLS.strip():
        pairs: List[tuple[str, str]] = []
        for entry in MARITIME_NEWS_RSS_URLS.split(","):
            part = entry.strip()
            if not part:
                continue
            if "|" in part:
                name, url = part.split("|", 1)
                pairs.append((name.strip() or "Maritime news", url.strip()))
            else:
                pairs.append(("Maritime news", part))
        return pairs or _DEFAULT_RSS
    return _DEFAULT_RSS


def fetch_headlines(force_refresh: bool = False) -> List[Dict[str, Any]]:
    """Load recent headlines (cached). Returns curated fallback if RSS is disabled or unreachable."""
    global _CACHE_AT, _CACHE_ITEMS
    now = datetime.now(timezone.utc)
    if (
        not force_refresh
        and _CACHE_AT
        and _CACHE_ITEMS
        and now - _CACHE_AT < _CACHE_TTL
    ):
        return list(_CACHE_ITEMS)

    from services.runtime_settings import stored_maritime_news

    news_on = stored_maritime_news()
    if news_on is None:
        news_on = MARITIME_NEWS_ENABLED
    if not news_on:
        return [dict(x) for x in _CURATED_FALLBACK]

    collected: List[Dict[str, Any]] = []
    timeout = httpx.Timeout(10.0, connect=5.0)
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            for source_name, url in _rss_feeds():
                try:
                    res = client.get(url, headers={"User-Agent": "Beacon-Shore/1.0 (microlearning-news)"})
                    if res.status_code != 200:
                        continue
                    collected.extend(_parse_rss(res.text, source_name))
                except (httpx.HTTPError, OSError) as ex:
                    logger.debug("RSS fetch failed for %s: %s", url, ex)
    except Exception as ex:  # noqa: BLE001 — network stack varies; fallback is intentional
        logger.warning("Maritime news fetch failed: %s", ex)

    if not collected:
        logger.info("Using curated maritime news fallback (RSS unavailable)")
        _CACHE_ITEMS = [dict(x) for x in _CURATED_FALLBACK]
    else:
        _CACHE_ITEMS = collected
    _CACHE_AT = now
    return list(_CACHE_ITEMS)


def query_terms(
    *,
    topic: str,
    hazard_type: str = "",
    title: str = "",
    description: str = "",
) -> Set[str]:
    blob = " ".join(filter(None, [topic, hazard_type, title, description[:400]])).lower()
    terms = {w.lower() for w in _WORD.findall(blob)}
    hazard = (hazard_type or "").lower().replace("_", " ")
    for token in hazard.split():
        if len(token) >= 4:
            terms.add(token)
    return terms


def pick_relevant_headlines(
    headlines: Sequence[Dict[str, Any]],
    terms: Set[str],
    limit: int = 2,
) -> List[Dict[str, Any]]:
    if not headlines:
        return []
    scored: List[tuple[int, int, Dict[str, Any]]] = []
    safety_boost = {"safety", "fire", "mooring", "hydraulic", "crane", "injury", "casualty", "psc", "detention"}
    for idx, item in enumerate(headlines):
        formatted = format_headline_for_crew(dict(item), terms)
        if not formatted.get("crew_relevant"):
            continue
        text = f"{formatted.get('title', '')} {formatted.get('summary', '')}".lower()
        score = sum(2 for t in terms if len(t) >= 4 and t in text)
        score += sum(1 for k in safety_boost if k in text)
        if score <= 0 and terms:
            continue
        formatted.pop("crew_relevant", None)
        scored.append((score, -idx, formatted))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [dict(s[2]) for s in scored[:limit]]


def pick_news_for_near_miss(
    *,
    topic: str,
    hazard_type: str = "",
    title: str = "",
    description: str = "",
    limit: int = 2,
) -> List[Dict[str, Any]]:
    terms = query_terms(topic=topic, hazard_type=hazard_type, title=title, description=description)
    headlines = fetch_headlines()
    selected = pick_relevant_headlines(headlines, terms, limit=limit)
    fetched_at = datetime.now(timezone.utc).isoformat()
    for item in selected:
        item["fetched_at"] = fetched_at
    return selected