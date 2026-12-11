"""
Precedent Accident & Incident Similarity Service
Searches accident investigation corpus (MAIB, IMO, USCG, BEA-MER) and fleet tickets.
Learning precedents: keyword + hazard-type match against the near-miss — no embeddings.
"""

import logging
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from db_models import AccidentCorpusModel, TicketModel

logger = logging.getLogger("shore.similarity")

MAX_TICKETS_SCANNED = 50

# Shore ticket hazard_type → best-fit corpus investigations.
HAZARD_CORPUS_AFFINITY: Dict[str, List[str]] = {
    "mooring": ["USCG-2020-04"],
    "enclosed_space": ["IMO-2022-14"],
    "fire": ["MAIB-2021-09"],
    "machinery": ["MAIB-2021-09"],
    "electrical": ["MAIB-2021-09"],
    "chemical": ["MAIB-2021-09"],
    "crane_lifting": ["MAIB-2021-09"],
    "slip_trip_fall": ["BEA-MER-2023-02"],
    "other": [],
}

ACCIDENT_SEED_DATA = [
    {
        "id": "MAIB-2021-09",
        "source": "MAIB",
        "report_code": "MAIB-09/2021",
        "title": "Catastrophic Engine Room Fuel Line Rupture and Flash Fire",
        "year": 2021,
        "vessel_type": "Container Ship",
        "hazard_domain": "Machinery Space Fire",
        "precursor_pattern": "Unscreened low-pressure return line vibration fatigue, missed during routine walkarounds",
        "casualty_outcome": "Total loss of propulsion, blackout, severe burns to 2nd Engineer",
        "key_safety_action": "Mandatory anti-spray tape verification and thermal imaging audits during every watch",
        "similarity_keywords": ["engine", "fuel", "leak", "fire", "pipe", "spray", "machinery", "vibration"],
    },
    {
        "id": "USCG-2020-04",
        "source": "USCG",
        "report_code": "USCG-MISLE-77182",
        "title": "Mooring Snap-Back Line Failure During High Current Operations",
        "year": 2020,
        "vessel_type": "Oil Tanker",
        "hazard_domain": "Mooring Operations",
        "precursor_pattern": "Synthetic line parted at fairlead due to hidden core abrasion and uneven winch tension",
        "casualty_outcome": "Critical trauma to ordinary seaman standing inside snap-back danger zone",
        "key_safety_action": "Strict deck boundary markings repainted and line retirement after shock load events",
        "similarity_keywords": ["mooring", "snap-back", "line", "rope", "winch", "deck", "fairlead", "parted"],
    },
    {
        "id": "IMO-2022-14",
        "source": "IMO",
        "report_code": "IMO-MSC-MEPC.7/Circ.11",
        "title": "Enclosed Space Entry Hypoxia Fatality in Ballast Tank",
        "year": 2022,
        "vessel_type": "Bulk Carrier",
        "hazard_domain": "Enclosed Space Entry",
        "precursor_pattern": "Oxygen meter calibration expired, permit-to-work signed without multi-level ventilation check",
        "casualty_outcome": "Two fatalities due to rapid oxygen depletion (11% O2)",
        "key_safety_action": "Lock-out tag-out on manholes and secondary gas check by Chief Officer required",
        "similarity_keywords": ["enclosed space", "ballast", "oxygen", "tank", "gas", "ventilation", "permit", "entry"],
    },
    {
        "id": "BEA-MER-2023-02",
        "source": "BEA-MER",
        "report_code": "BEA-MER-RPT-2023-02",
        "title": "Pilot Ladder Rung Failure During Night Embarkation in Sea State 4",
        "year": 2023,
        "vessel_type": "Car Carrier (PCTC)",
        "hazard_domain": "Working Aloft / Boarding",
        "precursor_pattern": "Chafed manila side ropes and non-compliant replacement chocks stored without UV protection",
        "casualty_outcome": "Pilot fell into water between pilot boat and hull, rescued with hypothermia",
        "key_safety_action": "ISO 799 ladder certification check and retirement after 30 months mandatory",
        "similarity_keywords": ["pilot", "ladder", "embarkation", "rigging", "fall", "manila", "deck", "gangway"],
    },
]


def ensure_corpus_seeded(db: Session):
    count = db.query(AccidentCorpusModel).count()
    if count == 0:
        for record in ACCIDENT_SEED_DATA:
            db_item = AccidentCorpusModel(
                id=record["id"],
                source=record["source"],
                report_code=record["report_code"],
                title=record["title"],
                year=record["year"],
                vessel_type=record["vessel_type"],
                hazard_domain=record["hazard_domain"],
                precursor_pattern=record["precursor_pattern"],
                casualty_outcome=record["casualty_outcome"],
                key_safety_action=record["key_safety_action"],
                similarity_keywords=record["similarity_keywords"],
                embedding=[0.0] * 384,
            )
            db.add(db_item)
        db.commit()


def compute_keyword_similarity(text1: str, keywords: List[str]) -> float:
    text_lower = text1.lower()
    matches = sum(1 for kw in keywords if kw.lower() in text_lower)
    return min(1.0, matches / max(1, len(keywords)) * 2.0)


def _norm_hazard(hazard_type: Optional[str]) -> str:
    return (hazard_type or "").strip().lower().replace("-", "_").replace(" ", "_")


def _score_corpus_match(
    query_text: str,
    item: AccidentCorpusModel,
    *,
    hazard_type: Optional[str] = None,
) -> float:
    kw = item.similarity_keywords or []
    score = compute_keyword_similarity(query_text, kw)
    blob = " ".join(
        filter(
            None,
            [
                item.title,
                item.hazard_domain,
                item.precursor_pattern,
                item.key_safety_action,
                " ".join(kw),
            ],
        )
    ).lower()
    query_lower = query_text.lower().replace("_", " ")
    for token in set(query_lower.split()):
        if len(token) >= 4 and token in blob:
            score += 0.12
    ht = _norm_hazard(hazard_type)
    if ht:
        if item.id in HAZARD_CORPUS_AFFINITY.get(ht, []):
            score += 0.55
        ht_words = ht.replace("_", " ").split()
        if any(w in blob for w in ht_words if len(w) >= 4):
            score += 0.25
    return min(1.0, score)


def build_precedent_search_query(
    *,
    incident_context: str,
    topic: str = "",
    key_safety_action: str = "",
    hazard_type: Optional[str] = None,
    location_on_board: Optional[str] = None,
    title: Optional[str] = None,
    description: Optional[str] = None,
) -> str:
    parts = [
        (incident_context or "").strip(),
        (topic or "").strip(),
        (title or "").strip(),
        (description or "").strip()[:400],
        (key_safety_action or "").strip(),
        (location_on_board or "").strip(),
    ]
    ht = _norm_hazard(hazard_type)
    if ht:
        parts.append(f"hazard type {ht.replace('_', ' ')}")
    return " ".join(p for p in parts if p).strip()


def _corpus_result(item: AccidentCorpusModel, score: float) -> Dict[str, Any]:
    return {
        "type": "accident_corpus",
        "id": item.id,
        "source": item.source,
        "report_code": item.report_code,
        "title": item.title,
        "year": item.year,
        "vessel_type": item.vessel_type,
        "hazard_domain": item.hazard_domain,
        "precursor_pattern": item.precursor_pattern,
        "casualty_outcome": item.casualty_outcome,
        "key_safety_action": item.key_safety_action,
        "similarity_score": round(score, 3),
        "method": "content_match",
    }


def corpus_report_url(source: str, report_code: str) -> str:
    _ = report_code
    s = (source or "").upper()
    if s == "MAIB":
        return "https://www.gov.uk/maib-reports"
    if s == "USCG":
        return "https://www.dco.uscg.mil/Mariners/Marine-Casualty-Reports/"
    if s == "IMO":
        return "https://www.imo.org/en/OurWork/HumanElement/Pages/Accidents.aspx"
    if s == "BEA-MER":
        return "https://www.bea-mer.eu/en/"
    return "https://www.gov.uk/maib-reports"


def _rank_corpus(
    corpus_records: List[AccidentCorpusModel],
    query_text: str,
    *,
    hazard_type: Optional[str] = None,
    limit: int,
) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    for item in corpus_records:
        score = _score_corpus_match(query_text, item, hazard_type=hazard_type)
        if score < 0.15:
            continue
        results.append(_corpus_result(item, score))

    if not results and hazard_type:
        preferred = HAZARD_CORPUS_AFFINITY.get(_norm_hazard(hazard_type), [])
        for item in corpus_records:
            if item.id in preferred:
                results.append(_corpus_result(item, 0.5))

    results.sort(key=lambda x: x["similarity_score"], reverse=True)
    return results[:limit]


def find_corpus_precedents_for_learning(
    db: Session,
    query_text: str,
    limit: int = 3,
    *,
    hazard_type: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Pick corpus investigations that match this near-miss for crew 'read more' cards."""
    if not (query_text or "").strip():
        return []
    ensure_corpus_seeded(db)
    corpus_records = db.query(AccidentCorpusModel).all()
    hits = _rank_corpus(corpus_records, query_text.strip(), hazard_type=hazard_type, limit=limit)
    precedents: List[Dict[str, Any]] = []
    for r in hits:
        vessel = (r.get("vessel_type") or "").strip()
        domain = (r.get("hazard_domain") or "").strip()
        location = " · ".join(x for x in (vessel, domain) if x) or "At sea"
        precursor = (r.get("precursor_pattern") or "").strip()
        outcome = (r.get("casualty_outcome") or "").strip()
        what = f"{precursor} {outcome}".strip()
        if len(what) > 360:
            what = what[:357] + "..."
        precedents.append(
            {
                "source": r.get("source"),
                "report_code": r.get("report_code"),
                "title": r.get("title"),
                "year": r.get("year"),
                "location": location,
                "what_happened": what,
                "lesson": (r.get("key_safety_action") or "").strip(),
                "url": corpus_report_url(str(r.get("source") or ""), str(r.get("report_code") or "")),
            }
        )
    return precedents


def _ticket_result(t: TicketModel, score: float) -> Dict[str, Any]:
    return {
        "type": "ticket",
        "id": t.id,
        "vessel_id": t.vessel_id,
        "title": t.title,
        "hazard_type": t.hazard_type,
        "severity": t.severity,
        "similarity_score": round(score, 3),
        "method": "content_match",
    }


def find_similar_precedents(
    db: Session,
    query_text: str,
    limit: int = 5,
    *,
    hazard_type: Optional[str] = None,
    corpus_only: bool = False,
) -> List[Dict[str, Any]]:
    """Corpus + optional fleet tickets ranked by keyword / hazard match."""
    ensure_corpus_seeded(db)
    corpus_records = db.query(AccidentCorpusModel).all()
    results = _rank_corpus(
        corpus_records,
        query_text,
        hazard_type=hazard_type,
        limit=limit if corpus_only else limit + 5,
    )

    if not corpus_only:
        query_lower = query_text.lower()
        tickets = db.query(TicketModel).order_by(TicketModel.created_at.desc()).limit(MAX_TICKETS_SCANNED).all()
        for t in tickets:
            if not (t.title and t.description):
                continue
            blob = f"{t.title} {t.description} {t.hazard_type or ''}".lower()
            score = compute_keyword_similarity(query_text, [w for w in blob.split() if len(w) >= 5][:40])
            if t.hazard_type and t.hazard_type.lower() in query_lower:
                score = min(1.0, score + 0.35)
            if score < 0.12:
                continue
            results.append(_ticket_result(t, score))

    results.sort(key=lambda x: x["similarity_score"], reverse=True)
    return results[:limit]