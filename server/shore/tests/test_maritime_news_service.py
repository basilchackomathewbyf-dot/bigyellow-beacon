"""Crew-facing maritime news: relevance and short summaries."""

from services.maritime_news_service import (
    crew_one_or_two_liner,
    format_headline_for_crew,
    pick_relevant_headlines,
    query_terms,
)


def test_crew_one_or_two_liner_caps_sentences():
    text = "First sentence about mooring. Second about snap-back zones. Third should drop."
    assert crew_one_or_two_liner(text) == "First sentence about mooring. Second about snap-back zones."


def test_excludes_finance_headlines():
    terms = query_terms(topic="hydraulic", hazard_type="equipment_failure", title="Crane leak")
    headlines = [
        {
            "title": "Tanker operator reports record quarterly profit",
            "summary": "Share price rose after earnings beat analyst expectations.",
            "source_name": "Biz",
            "url": "https://example.com/1",
        },
        {
            "title": "PSC detentions rise over hydraulic leaks on deck cranes",
            "summary": "Inspectors urge daily checks and spot housekeeping on external decks.",
            "source_name": "Safety",
            "url": "https://example.com/2",
        },
    ]
    picked = pick_relevant_headlines(headlines, terms, limit=2)
    assert len(picked) == 1
    assert "PSC" in picked[0]["title"]
    assert len(picked[0]["summary"]) <= 200


def test_format_headline_for_crew_short_summary():
    terms = query_terms(topic="mooring", hazard_type="unsafe_act", title="Line parted")
    item = format_headline_for_crew(
        {
            "title": "Very long headline " * 10,
            "summary": "Crew must mark snap-back zones. " * 5,
            "source_name": "X",
            "url": "https://example.com",
        },
        terms,
    )
    assert item["crew_relevant"] is True
    assert len(item["title"]) <= 102
    assert item["summary"].count(".") <= 2