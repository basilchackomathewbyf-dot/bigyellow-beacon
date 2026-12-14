import services.learning_image_service as learning_image_service
from services.content_screen import ScreenResult


def _allow(monkeypatch):
    monkeypatch.setattr(
        "services.content_screen.screen_report",
        lambda text: ScreenResult(blocked=False, category="none"),
    )


def test_stability_then_gemini_fallback(monkeypatch):
    _allow(monkeypatch)
    monkeypatch.setattr("services.runtime_settings.stored_image_provider", lambda: None)
    monkeypatch.setattr(
        "services.learning_image_service.DEFAULT_IMAGE_GENERATOR",
        "stability",
    )
    monkeypatch.setattr("services.learning_image_service.LEARNING_IMAGE_GEMINI_ENABLED", True)
    monkeypatch.setattr("services.image_generators.factory.LEARNING_IMAGE_GEMINI_ENABLED", True)
    monkeypatch.setattr("services.learning_image_service.stability_configured", lambda: True)
    monkeypatch.setattr("services.learning_image_service.GeminiLearningImageGenerator.is_configured", lambda: True)

    calls = []

    def _fake_provider(provider, prompt, count, *, stability_options=None):
        calls.append(provider)
        if provider == "stability":
            return [], "stability/failed"
        return [b"\x89PNG\r\n\x1a\n\x00"], "gemini/gemini-nano-banana-3"

    monkeypatch.setattr(learning_image_service, "_generate_with_provider", _fake_provider)
    monkeypatch.setattr(
        learning_image_service,
        "save_hero_images",
        lambda blobs, origin: [{"id": "x", "kind": "image", "url": "/media/x.png", "bytes": 8, "origin": origin}],
    )

    items, label = learning_image_service.generate_learning_images(title="Deck safety lesson")
    assert calls == ["stability", "gemini"]
    assert len(items) == 1
    assert label.startswith("gemini/")


def test_available_when_either_provider_configured(monkeypatch):
    monkeypatch.setattr("services.learning_image_service.stability_configured", lambda: True)
    monkeypatch.setattr("services.learning_image_service.GeminiLearningImageGenerator.is_configured", lambda: False)
    assert learning_image_service.image_generation_available()


def test_saved_gemini_does_not_call_stability(monkeypatch):
    _allow(monkeypatch)
    monkeypatch.setattr("services.runtime_settings.stored_image_provider", lambda: "gemini")
    monkeypatch.setattr("services.learning_image_service.stability_configured", lambda: True)
    calls = []

    def _fake_provider(provider, prompt, count, *, stability_options=None):
        calls.append(provider)
        return [b"\x89PNG\r\n\x1a\n\x00"], "gemini/gemini-nano-banana-3"

    monkeypatch.setattr(learning_image_service, "_generate_with_provider", _fake_provider)
    monkeypatch.setattr(
        learning_image_service,
        "save_hero_images",
        lambda blobs, origin: [{"id": "x", "kind": "image", "url": "/media/x.png", "origin": origin}],
    )
    items, label = learning_image_service.generate_learning_images(title="Deck safety lesson")
    assert calls == ["gemini"]
    assert items[0]["origin"] == "gemini-image"
    assert label.startswith("gemini/")


def test_no_gemini_fallback_when_disabled(monkeypatch):
    _allow(monkeypatch)
    monkeypatch.setattr("services.runtime_settings.stored_image_provider", lambda: None)
    monkeypatch.setattr("services.learning_image_service.LEARNING_IMAGE_GEMINI_ENABLED", False)
    monkeypatch.setattr("services.image_generators.factory.LEARNING_IMAGE_GEMINI_ENABLED", False)
    monkeypatch.setattr("services.learning_image_service.stability_configured", lambda: True)
    calls = []

    def _fake_provider(provider, prompt, count, *, stability_options=None):
        calls.append(provider)
        return [], "stability/failed"

    monkeypatch.setattr(learning_image_service, "_generate_with_provider", _fake_provider)
    items, _ = learning_image_service.generate_learning_images(title="Deck")
    assert calls == ["stability"]
    assert items == []


def test_blocked_report_does_not_call_the_image_model(monkeypatch):
    called = []
    monkeypatch.setattr(
        "services.content_screen.screen_report",
        lambda text: ScreenResult(blocked=True, category="sexual"),
    )
    monkeypatch.setattr(
        learning_image_service,
        "_generate_with_provider",
        lambda *args, **kwargs: called.append("called") or ([], "should-not-run"),
    )
    try:
        learning_image_service.generate_learning_images(title="not a safety report")
    except Exception as ex:
        assert ex.__class__.__name__ == "ContentBlocked"
    else:
        raise AssertionError("expected the image call to stop")
    assert called == []


def test_stability_options_passed_through(monkeypatch):
    _allow(monkeypatch)
    monkeypatch.setattr("services.runtime_settings.stored_image_provider", lambda: None)
    monkeypatch.setattr("services.learning_image_service.LEARNING_IMAGE_GEMINI_ENABLED", False)
    monkeypatch.setattr("services.learning_image_service.stability_configured", lambda: True)
    captured = {}

    def _fake_provider(provider, prompt, count, *, stability_options=None):
        captured["opts"] = stability_options
        return [b"\x89PNG"], "stability/xl"

    monkeypatch.setattr(learning_image_service, "_generate_with_provider", _fake_provider)
    monkeypatch.setattr(
        learning_image_service,
        "save_hero_images",
        lambda blobs, origin: [{"id": "x", "kind": "image", "url": "/media/x.png"}],
    )
    learning_image_service.generate_learning_images(
        title="t",
        stability_options={"width": 1024, "height": 1024, "model_id": "stable-diffusion-xl-1024-v1-0"},
    )
    assert captured["opts"]["width"] == 1024


def test_nano_banana_quota_message(monkeypatch):
    from services import gemini_image_service

    monkeypatch.setattr(
        gemini_image_service,
        "_LAST_IMAGE_ERROR",
        "429 RESOURCE_EXHAUSTED. generate_content_free_tier_requests",
    )
    message = gemini_image_service.image_failure_message()
    assert "quota" in message.lower()
    assert "STABILITY" not in message