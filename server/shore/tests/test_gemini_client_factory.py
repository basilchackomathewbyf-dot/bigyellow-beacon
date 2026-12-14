from services.gemini_client_factory import clear_client_cache, create_genai_client


def _capture(monkeypatch):
    clear_client_cache()
    captured = {}

    def fake_client(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr("google.genai.Client", fake_client)
    return captured


def test_vertex_adc_wins_over_env_api_key(monkeypatch):
    monkeypatch.setattr("services.gemini_client_factory.GEMINI_API_KEY", "env-key")
    monkeypatch.setattr("services.gemini_client_factory.GOOGLE_CLOUD_PROJECT", "byf-beacon-aicup-511908")
    monkeypatch.setattr("services.gemini_client_factory._settings_api_key", lambda: "")
    captured = _capture(monkeypatch)
    create_genai_client(timeout_ms=1000)
    assert captured.get("vertexai") is True
    assert captured.get("project") == "byf-beacon-aicup-511908"
    assert "api_key" not in captured


def test_settings_api_key_overrides_vertex(monkeypatch):
    monkeypatch.setattr("services.gemini_client_factory.GOOGLE_CLOUD_PROJECT", "byf-beacon-aicup-511908")
    monkeypatch.setattr("services.gemini_client_factory._settings_api_key", lambda: "settings-key")
    captured = _capture(monkeypatch)
    create_genai_client(timeout_ms=1000)
    assert captured.get("api_key") == "settings-key"
    assert "vertexai" not in captured