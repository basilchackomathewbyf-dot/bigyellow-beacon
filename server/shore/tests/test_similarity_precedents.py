"""Precedent matching should follow the near-miss hazard and narrative."""

from db_models import AccidentCorpusModel
from services.similarity_service import (
    ACCIDENT_SEED_DATA,
    _score_corpus_match,
    build_precedent_search_query,
)


def _corpus_item(seed: dict) -> AccidentCorpusModel:
    return AccidentCorpusModel(
        id=seed["id"],
        source=seed["source"],
        report_code=seed["report_code"],
        title=seed["title"],
        year=seed["year"],
        vessel_type=seed["vessel_type"],
        hazard_domain=seed["hazard_domain"],
        precursor_pattern=seed["precursor_pattern"],
        casualty_outcome=seed["casualty_outcome"],
        key_safety_action=seed["key_safety_action"],
        similarity_keywords=seed["similarity_keywords"],
        embedding=[0.0] * 384,
    )


def test_mooring_near_miss_prefers_uscg_corpus():
    query = build_precedent_search_query(
        incident_context="Synthetic mooring line parted on aft deck during berthing in strong current.",
        topic="Mooring line failure",
        hazard_type="mooring",
        location_on_board="Aft deck",
    )
    scores = {
        seed["id"]: _score_corpus_match(query, _corpus_item(seed), hazard_type="mooring")
        for seed in ACCIDENT_SEED_DATA
    }
    assert scores["USCG-2020-04"] > scores["MAIB-2021-09"]
    assert scores["USCG-2020-04"] > scores["IMO-2022-14"]


def test_enclosed_space_prefers_imo_corpus():
    query = build_precedent_search_query(
        incident_context="Crew entered ballast tank without gas check; oxygen depleted.",
        hazard_type="enclosed_space",
    )
    scores = {
        seed["id"]: _score_corpus_match(query, _corpus_item(seed), hazard_type="enclosed_space")
        for seed in ACCIDENT_SEED_DATA
    }
    assert scores["IMO-2022-14"] >= max(
        scores["USCG-2020-04"],
        scores["MAIB-2021-09"],
        scores["BEA-MER-2023-02"],
    )