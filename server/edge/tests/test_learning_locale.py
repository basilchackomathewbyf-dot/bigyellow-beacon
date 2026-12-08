import asyncio
import sys
from pathlib import Path

EDGE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(EDGE_DIR))

from services.learning_locale import localize_learning


def test_localize_l1_hindi_static():
    base = {
        "id": "l1",
        "title": "Hydraulic leaks on deck cranes",
        "context": "English context",
        "situation": "English situation",
        "do_points": ["a"],
        "dont_points": ["b"],
        "check_question": {"q": "Q?", "options": ["a", "b", "c"], "answer_index": 1},
        "priority": "normal",
        "acked": False,
        "created_at": "2026-01-01T00:00:00Z",
    }
    out = asyncio.run(localize_learning(base, "hi"))
    assert out["content_language"] == "hi"
    assert "डेक" in out["title"]