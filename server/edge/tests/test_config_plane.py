"""BEACON_PLANE resolves EDGE_AI_BACKEND and EDGE_VISION_BACKEND."""

import importlib
import sys
from pathlib import Path

EDGE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(EDGE_DIR))


def _reload_config(monkeypatch, **env):
    for key, value in env.items():
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    import config

    return importlib.reload(config)


def test_beacon_plane_gemini_forces_gemini_backends(monkeypatch):
    cfg = _reload_config(
        monkeypatch,
        BEACON_PLANE="gemini",
        EDGE_AI_BACKEND=None,
        EDGE_VISION_BACKEND=None,
    )
    assert cfg.BEACON_PLANE == "gemini"
    assert cfg.EDGE_AI_BACKEND == "gemini"
    assert cfg.EDGE_VISION_BACKEND == "gemini"


def test_beacon_plane_vertex_forces_vertex_backends(monkeypatch):
    cfg = _reload_config(
        monkeypatch,
        BEACON_PLANE="vertex",
        EDGE_AI_BACKEND="ollama",
        EDGE_VISION_BACKEND="ollama",
    )
    assert cfg.EDGE_AI_BACKEND == "vertex"
    assert cfg.EDGE_VISION_BACKEND == "vertex"


def test_beacon_plane_edge_defaults_to_ollama(monkeypatch):
    cfg = _reload_config(
        monkeypatch,
        BEACON_PLANE="edge",
        EDGE_AI_BACKEND="",
        EDGE_VISION_BACKEND="",
    )
    assert cfg.EDGE_AI_BACKEND == "ollama"
    assert cfg.EDGE_VISION_BACKEND == "inherit"


def test_beacon_plane_edge_allows_auto_override(monkeypatch):
    cfg = _reload_config(
        monkeypatch,
        BEACON_PLANE="edge",
        EDGE_AI_BACKEND="auto",
        EDGE_VISION_BACKEND="gemini",
    )
    assert cfg.EDGE_AI_BACKEND == "auto"
    assert cfg.EDGE_VISION_BACKEND == "gemini"