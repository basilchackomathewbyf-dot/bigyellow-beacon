"""Gemini lesson read-aloud: API-key REST path and TTS client selection."""

import base64
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

EDGE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(EDGE_DIR))

import services.ai_gateway as gw
from services.ai_gateway import AIGateway


def _fake_pcm_wav_payload() -> str:
    pcm = b"\x00\x01" * 512
    return base64.b64encode(pcm).decode("ascii")


def test_call_gemini_tts_rest_parses_inline_audio(monkeypatch):
    gateway = AIGateway()
    monkeypatch.setattr(gw, "GEMINI_API_KEY", "test-key")

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "inlineData": {
                                "mimeType": "audio/L16;rate=24000",
                                "data": _fake_pcm_wav_payload(),
                            }
                        }
                    ]
                }
            }
        ]
    }

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def post(self, url, params=None, json=None):
            assert params["key"] == "test-key"
            assert json["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"][
                "voiceName"
            ]
            return mock_response

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(gw.httpx, "Client", _FakeClient)

    wav = gateway._call_gemini_tts_rest("Say hello")
    assert wav is not None
    assert wav[:4] == b"RIFF"


def test_client_for_tts_prefers_api_key_over_vertex(monkeypatch):
    gateway = AIGateway()
    monkeypatch.setattr(gw, "GEMINI_API_KEY", "key")
    monkeypatch.setattr(gw, "GOOGLE_CLOUD_PROJECT", "my-project")
    monkeypatch.setattr(gw, "GOOGLE_TTS_VERTEX_LOCATION", "global")

    created = []

    class _FakeGenaiClient:
        def __init__(self, **kwargs):
            created.append(kwargs)

    fake_genai = MagicMock()
    fake_genai.Client = _FakeGenaiClient
    monkeypatch.setitem(sys.modules, "google", MagicMock(genai=fake_genai))
    monkeypatch.setitem(
        sys.modules,
        "google.genai",
        MagicMock(types=MagicMock(HttpOptions=MagicMock(return_value=object()))),
    )

    gateway._gemini_tts_client = None
    client = gateway._client_for_tts()
    assert client is not None
    assert created
    assert created[0].get("api_key") == "key"
    assert "vertexai" not in created[0]