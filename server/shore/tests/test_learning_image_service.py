import services.learning_image_service as learning_image_service


def test_stability_then_gemini_fallback(monkeypatch):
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


def test_no_gemini_fallback_when_disabled(monkeypatch):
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


def test_stability_options_passed_through(monkeypatch):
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