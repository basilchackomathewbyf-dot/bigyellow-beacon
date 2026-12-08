"""EDGE_AI_BACKEND sends the same structuring task to Gemma or Gemini."""

import asyncio
import sys
from pathlib import Path

EDGE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(EDGE_DIR))

import services.ai_gateway as gw

STRUCTURE_JSON = """{
  "title_en": "Hydraulic leak near the crane",
  "description_en": "A hydraulic leak was seen near the deck crane.",
  "location_on_board": "Main Deck Crane Station",
  "hazard_type": "machinery",
  "ism_category": "equipment_failure",
  "severity": 3,
  "immediate_action": "Area isolated and cleaned.",
  "clarifying_question": null,
  "confidence": 0.9
}"""


class _Ticket:
    id = "t1"
    title = "Hydraulic leak near crane"
    description = "Leak on the deck crane walkway"


class _Query:
    def filter(self, *args, **kwargs):
        return self

    def all(self):
        return [_Ticket()]


class _DB:
    def query(self, model):
        return _Query()


def _gemini_gateway(monkeypatch):
    monkeypatch.setattr(gw, "EDGE_AI_BACKEND", "gemini")
    monkeypatch.setattr(gw, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(gw, "GOOGLE_CLOUD_PROJECT", "")
    monkeypatch.setattr(gw, "GEMINI_MODEL", "gemini-2.5-flash")
    return gw.AIGateway()


def test_gemini_structures_without_calling_ollama(monkeypatch):
    gateway = _gemini_gateway(monkeypatch)

    async def ollama_called(*args, **kwargs):
        raise AssertionError("Ollama should not be called when EDGE_AI_BACKEND=gemini")

    monkeypatch.setattr(gateway, "_call_ollama", ollama_called)
    monkeypatch.setattr(gateway, "_call_gemini", lambda *args, **kwargs: STRUCTURE_JSON)

    result = asyncio.run(gateway.structure_near_miss_report("draft-1", "hydraulic leak near the crane"))

    assert result["model"] == "gemini/gemini-2.5-flash"
    assert result["fields"]["hazard_type"] == "machinery"
    assert result["fields"]["location_on_board"] == "Main Deck Crane Station"


def test_ollama_structures_without_calling_gemini(monkeypatch):
    monkeypatch.setattr(gw, "EDGE_AI_BACKEND", "ollama")
    gateway = gw.AIGateway()

    async def fake_ollama(*args, **kwargs):
        return STRUCTURE_JSON

    def gemini_called(*args, **kwargs):
        raise AssertionError("Gemini should not be called when EDGE_AI_BACKEND=ollama")

    monkeypatch.setattr(gateway, "_call_ollama", fake_ollama)
    monkeypatch.setattr(gateway, "_call_gemini", gemini_called)

    result = asyncio.run(gateway.structure_near_miss_report("draft-2", "hydraulic leak near the crane"))

    assert result["model"] == f"ollama/{gw.OLLAMA_STRUCTURE_MODEL}"
    assert result["fields"]["title_en"] == "Hydraulic leak near the crane"


def test_gemini_failure_uses_keyword_fallback(monkeypatch):
    gateway = _gemini_gateway(monkeypatch)
    monkeypatch.setattr(gateway, "_call_gemini", lambda *args, **kwargs: None)

    result = asyncio.run(gateway.structure_near_miss_report("draft-3", "hydraulic leak on the crane"))

    assert result["model"] == "keyword-fallback"
    assert result["fields"]["hazard_type"] == "crane_lifting"


def test_gemini_without_credentials_does_not_call_the_api(monkeypatch):
    monkeypatch.setattr(gw, "EDGE_AI_BACKEND", "gemini")
    monkeypatch.setattr(gw, "GEMINI_API_KEY", "")
    monkeypatch.setattr(gw, "GOOGLE_CLOUD_PROJECT", "")
    gateway = gw.AIGateway()
    called = {"n": 0}

    def gemini_called(*args, **kwargs):
        called["n"] += 1
        return STRUCTURE_JSON

    monkeypatch.setattr(gateway, "_call_gemini", gemini_called)
    result = asyncio.run(gateway.structure_near_miss_report("draft-4", "hydraulic leak on the crane"))

    assert called["n"] == 0
    assert result["model"] == "keyword-fallback"


def test_gemini_duplicate_search_skips_embeddings(monkeypatch):
    monkeypatch.setattr(gw, "EDGE_AI_BACKEND", "gemini")
    gateway = gw.AIGateway()

    async def embed_called(*args, **kwargs):
        raise AssertionError("embeddinggemma should not run when EDGE_AI_BACKEND=gemini")

    monkeypatch.setattr(gateway, "_embed_text", embed_called)
    result = asyncio.run(
        gateway.check_duplicate_tickets(
            _DB(),
            "Hydraulic leak near crane",
            "Leak on the deck crane walkway",
            threshold=0.1,
        )
    )

    assert result["method"] == "token_overlap"
    assert result["matched_ticket_id"] == "t1"


def test_gemini_describes_photos_without_ollama(monkeypatch):
    gateway = _gemini_gateway(monkeypatch)
    monkeypatch.setattr(gw, "GEMINI_VISION_MODEL", "gemini-2.5-flash")

    async def ollama_called(*args, **kwargs):
        raise AssertionError("Ollama should not run for photos when EDGE_AI_BACKEND=gemini")

    def gemini_vision(*args, **kwargs):
        images = kwargs.get("images") or (args[3] if len(args) > 3 else None)
        assert images and len(images) == 1
        return "Corroded handrail on the main deck walkway with loose securing bolts."

    monkeypatch.setattr(gateway, "_call_ollama", ollama_called)
    monkeypatch.setattr(gateway, "_call_gemini", gemini_vision)

    desc = asyncio.run(gateway.describe_hazard_photos([b"\x89PNG\r\n\x1a\n"]))
    assert "handrail" in desc.lower()


def test_vision_backend_gemini_while_structure_stays_ollama(monkeypatch):
    monkeypatch.setattr(gw, "EDGE_AI_BACKEND", "ollama")
    monkeypatch.setattr(gw, "EDGE_VISION_BACKEND", "gemini")
    monkeypatch.setattr(gw, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(gw, "GEMINI_VISION_MODEL", "gemini-2.5-flash")
    gateway = gw.AIGateway()

    async def ollama_called(*args, **kwargs):
        raise AssertionError("Ollama vision should be skipped when EDGE_VISION_BACKEND=gemini")

    monkeypatch.setattr(gateway, "_call_ollama", ollama_called)
    monkeypatch.setattr(
        gateway,
        "_call_gemini",
        lambda *args, **kwargs: "Oil stain under hydraulic hose in engine room.",
    )

    desc = asyncio.run(gateway.describe_hazard_photos([b"fake-jpeg"]))
    assert desc.startswith("Oil stain")


def test_master_brief_uses_selected_backend(monkeypatch):
    gateway = _gemini_gateway(monkeypatch)
    monkeypatch.setattr(
        gateway,
        "_call_gemini",
        lambda *args, **kwargs: '{"headline":"Check the crane","recommended_action":"Isolate it","fleet_context":"Sister ships reported the same leak"}',
    )

    result = asyncio.run(gateway.generate_master_brief("one open hydraulic leak"))

    assert result["model"] == "gemini/gemini-2.5-flash"
    assert result["headline"] == "Check the crane"


def test_keyword_fallback_does_not_treat_deck_as_a_slip():
    fields = gw.AIGateway()._generate_fallback_fields(
        "On the main deck a mooring line snapped near the winch. Nobody was hurt."
    )
    assert fields.hazard_type == "mooring"
