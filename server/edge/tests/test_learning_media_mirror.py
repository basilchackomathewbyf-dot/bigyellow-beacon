from pathlib import Path

from services.learning_media_mirror import mirror_learning_media


def test_mirror_copies_shore_media_into_uploads(monkeypatch, tmp_path: Path):
    monkeypatch.setattr("services.learning_media_mirror.UPLOADS_DIR", tmp_path)
    monkeypatch.setattr("services.learning_media_mirror.SHORE_URL", "http://shore.test")

    class _Resp:
        status_code = 200
        content = b"\x89PNG\r\n\x1a\nhero"

    def _get(url, timeout=0):
        assert url == "http://shore.test/media/hero.png"
        assert timeout == 30.0
        return _Resp()

    monkeypatch.setattr("services.learning_media_mirror.httpx.get", _get)
    mirror_learning_media([{"url": "/media/hero.png", "kind": "image", "primary": True}])
    assert (tmp_path / "hero.png").read_bytes().startswith(b"\x89PNG")


def test_mirror_skips_non_media_urls(monkeypatch, tmp_path: Path):
    monkeypatch.setattr("services.learning_media_mirror.UPLOADS_DIR", tmp_path)
    called = []
    monkeypatch.setattr("services.learning_media_mirror.httpx.get", lambda *a, **k: called.append(a))
    mirror_learning_media([{"url": "https://images.unsplash.com/photo-1"}])
    assert called == []
    assert list(tmp_path.iterdir()) == []
