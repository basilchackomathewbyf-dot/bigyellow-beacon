from services.gemini_client_factory import create_genai_client


def test_api_key_preferred_over_vertex_project(monkeypatch):
    monkeypatch.setattr("services.gemini_client_factory.GEMINI_API_KEY", "test-key")
    monkeypatch.setattr("services.gemini_client_factory.GOOGLE_CLOUD_PROJECT", "my-gcp-project")
    captured = {}

    def fake_client(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr("google.genai.Client", fake_client)
    create_genai_client(timeout_ms=1000)
    assert captured.get("api_key") == "test-key"
    assert "vertexai" not in captured