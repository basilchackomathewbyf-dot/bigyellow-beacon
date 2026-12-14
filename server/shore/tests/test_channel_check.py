"""Connection checks talk to Teams or WhatsApp and report the result."""

import httpx

from services.channel_check import check_connection


class _Response:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


def test_teams_check_posts_a_short_message(monkeypatch):
    seen = {}

    class Client:
        def __init__(self, timeout):
            seen["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json):
            seen["url"] = url
            seen["json"] = json
            return _Response(200)

    monkeypatch.setattr(httpx, "Client", Client)
    result = check_connection("teams", webhook="https://example.invalid/webhook")
    assert result["connected"] is True
    assert seen["url"] == "https://example.invalid/webhook"
    assert "Beacon connection check" in seen["json"]["text"]


def test_teams_check_rejects_a_missing_url():
    result = check_connection("teams", webhook="")
    assert result["connected"] is False


def test_whatsapp_check_reads_the_phone_and_does_not_send(monkeypatch):
    seen = {}

    class Client:
        def __init__(self, timeout):
            seen["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, params, headers):
            seen["url"] = url
            seen["params"] = params
            seen["auth"] = headers["Authorization"].startswith("Bearer ")
            return _Response(200, {"verified_name": "Beacon", "display_phone_number": "+91 90000 00000"})

        def post(self, *args, **kwargs):
            raise AssertionError("a connection check must not send a WhatsApp message")

    monkeypatch.setattr(httpx, "Client", Client)
    monkeypatch.setattr("services.runtime_settings.whatsapp_api_url", lambda: "https://graph.facebook.com/v21.0")
    result = check_connection("whatsapp", phone_id="123", access_token="token")
    assert result["connected"] is True
    assert "Beacon" in result["detail"]
    assert seen["url"].endswith("/123")
    assert seen["auth"] is True


def test_whatsapp_check_reports_a_rejected_token(monkeypatch):
    class Client:
        def __init__(self, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, params, headers):
            return _Response(401)

    monkeypatch.setattr(httpx, "Client", Client)
    monkeypatch.setattr("services.runtime_settings.whatsapp_api_url", lambda: "https://graph.facebook.com/v21.0")
    result = check_connection("whatsapp", phone_id="123", access_token="nope")
    assert result["connected"] is False
    assert "access token" in result["detail"]
