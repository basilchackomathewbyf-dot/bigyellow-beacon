"""Session debug NDJSON (agent instrumentation). Do not log secrets or PII."""

from __future__ import annotations

import json
import time
from typing import Any, Dict

_LOG_PATH = "/Users/amarjeetray/Documents/Repositories/beacon-poc/.cursor/debug-c88c5d.log"
_SESSION = "c88c5d"


def agent_debug_log(
    location: str,
    message: str,
    data: Dict[str, Any],
    *,
    hypothesis_id: str,
    run_id: str = "pre-fix",
) -> None:
    # #region agent log
    try:
        payload = {
            "sessionId": _SESSION,
            "runId": run_id,
            "hypothesisId": hypothesis_id,
            "location": location,
            "message": message,
            "data": data,
            "timestamp": int(time.time() * 1000),
        }
        with open(_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(payload, default=str) + "\n")
    except OSError:
        pass
    # #endregion