"""Voice notes use Gemini multimodal transcription on the gemini plane."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from services import ai_gateway as gw


@pytest.fixture
def gateway(monkeypatch):
    g = gw.AIGateway()
    monkeypatch.setattr(gw, "EDGE_AI_BACKEND", "gemini")
    monkeypatch.setattr(g, "_cloud_configured", lambda: True)
    return g


def test_transcribe_prefers_gemini_on_gemini_plane(gateway, monkeypatch):
    monkeypatch.setattr(
        gateway,
        "_transcribe_with_gemini",
        AsyncMock(return_value="Hydraulic leak near the crane."),
    )
    whisper = AsyncMock(return_value="should not run")
    monkeypatch.setattr(gateway, "_transcribe_with_whisper", whisper)

    text = asyncio.run(gateway.transcribe_audio(b"fake-webm", "voice.webm"))
    assert text == "Hydraulic leak near the crane."
    whisper.assert_not_awaited()


def test_transcribe_falls_back_to_whisper_when_gemini_empty(gateway, monkeypatch):
    monkeypatch.setattr(gateway, "_transcribe_with_gemini", AsyncMock(return_value=""))
    monkeypatch.setattr(
        gateway,
        "_transcribe_with_whisper",
        AsyncMock(return_value="Whisper heard the oil leak."),
    )

    text = asyncio.run(gateway.transcribe_audio(b"fake-webm", "voice.webm"))
    assert text == "Whisper heard the oil leak."


def test_call_gemini_accepts_audio_parts(monkeypatch):
    captured = {}

    class FakePart:
        @staticmethod
        def from_bytes(*, data, mime_type):
            captured["mime"] = mime_type
            captured["len"] = len(data)
            return {"audio": True, "mime": mime_type}

    class FakeModels:
        def generate_content(self, **kwargs):
            captured["contents"] = kwargs["contents"]

            class R:
                text = "  deck crane oil slip  "

            return R()

    class FakeClient:
        models = FakeModels()

    monkeypatch.setattr(gw, "types", type("T", (), {"Part": FakePart, "GenerateContentConfig": lambda **k: k}), raising=False)

    g = gw.AIGateway()
    monkeypatch.setattr(g, "_client", lambda: FakeClient())

    # Import path used inside _call_gemini
    import google.genai.types as genai_types

    monkeypatch.setattr(genai_types, "Part", FakePart)
    monkeypatch.setattr(
        genai_types,
        "GenerateContentConfig",
        lambda **kwargs: kwargs,
    )

    out = g._call_gemini(
        "transcribe",
        0.1,
        False,
        None,
        model="gemini-3.5-flash-lite",
        audio=b"\x1a\x45\xdf\xa3audio",
        audio_mime="audio/webm",
    )
    assert out == "deck crane oil slip"
    assert captured["mime"] == "audio/webm"
    assert any(isinstance(p, dict) and p.get("audio") for p in captured["contents"])


def test_audio_mime_from_filename():
    assert gw._audio_mime("voice.webm", b"x") == "audio/webm"
    assert gw._audio_mime("note.m4a", b"x") == "audio/mp4"
    assert gw._audio_mime("x.bin", b"RIFF....WAVEfmt ") == "audio/wav"
