import base64
from io import BytesIO

from PIL import Image

from services.image_generators.stability_ai_generator import (
    StabilityAiGenerator,
    generate_learning_png_bytes,
    stability_configured,
)
from services.learning_image_prompt import finalize_stability_prompt


def test_finalize_stability_prompt_has_reference_suffix():
    p = finalize_stability_prompt("Crane deck safety")
    assert "Crane deck safety" in p
    assert "realistic camera-captured" in p


def test_stability_not_configured_without_key(monkeypatch):
    monkeypatch.setattr("services.image_generators.stability_ai_generator.STABILITY_AI_API_KEY", "")
    assert not stability_configured()
    assert generate_learning_png_bytes("test prompt for ship", 1) == []


def test_generate_learning_png_bytes_uses_sdk(monkeypatch):
    monkeypatch.setattr("services.image_generators.stability_ai_generator.STABILITY_AI_API_KEY", "key")
    monkeypatch.setattr("services.image_generators.stability_ai_generator.stability_sdk_available", lambda: True)

    png = Image.new("RGB", (8, 8), color=(10, 20, 30))
    buf = BytesIO()
    png.save(buf, format="PNG")
    fake_bytes = [buf.getvalue()]

    class _FakeGen:
        model_label = "stability/fake"

        def generate_png_bytes(self, prompt, **kwargs):
            return fake_bytes

    monkeypatch.setattr(
        "services.image_generators.stability_ai_generator.StabilityAiGenerator",
        lambda: _FakeGen(),
    )

    blobs = generate_learning_png_bytes("Hydraulic safety on main deck", 1)
    assert len(blobs) == 1
    assert blobs[0][:8] == b"\x89PNG\r\n\x1a\n"


def test_sdxl_rest_decodes_base64_png(monkeypatch):
    png = Image.new("RGB", (8, 8), color=(1, 2, 3))
    buf = BytesIO()
    png.save(buf, format="PNG")
    raw = buf.getvalue()
    payload = {"artifacts": [{"base64": base64.b64encode(raw).decode(), "finishReason": "SUCCESS"}]}

    class _Resp:
        status_code = 200
        text = ""

        def json(self):
            return payload

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            assert "/v1/generation/stable-diffusion-xl-1024-v1-0/text-to-image" in url
            assert kwargs["json"]["width"] == 1024
            return _Resp()

    monkeypatch.setattr("services.image_generators.stability_ai_generator.stability_sdk_available", lambda: False)
    monkeypatch.setattr("services.image_generators.stability_ai_generator.STABILITY_AI_API_KEY", "sk-test")
    monkeypatch.setattr("services.image_generators.stability_ai_generator.COMFY_API_KEY", "")
    monkeypatch.setattr("services.image_generators.stability_ai_generator.STABILITY_AI_REST_HOST", "https://api.stability.ai")
    monkeypatch.setattr("services.image_generators.stability_ai_generator.httpx.Client", _Client)

    blobs = generate_learning_png_bytes("Mooring line snap-back on the main deck", 1)
    assert blobs[0][:8] == b"\x89PNG\r\n\x1a\n"