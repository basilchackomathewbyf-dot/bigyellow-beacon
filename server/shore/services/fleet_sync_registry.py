"""
Ensures vessels exist for edge HMAC sync (GET /sync/pull, POST /sync/push).
Idempotent — safe on every shore startup.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone, timedelta

from sqlalchemy.orm import Session

from db_models import VesselModel

# Default dev vessel matching server/edge/.env (BSM_ABC); tests use MV-PACIFIC-STAR.
_BUILTIN_VESSELS = [
    {
        "id": "BSM_ABC",
        "name": "MV BSM ABC",
        "imo_number": "9900001",
        "api_key": "vessel-api-key-bsm-abc",
    },
    {
        "id": "MV-PACIFIC-STAR",
        "name": "MV Pacific Star",
        "imo_number": "9481234",
        "api_key": "vessel-api-key-mv-pacific-star",
    },
]


def ensure_sync_vessels(db: Session) -> None:
    """Register built-in and env-configured vessels if missing."""
    extras = []
    env_id = os.getenv("SHORE_DEV_EDGE_VESSEL_ID", "").strip()
    env_key = os.getenv("SHORE_DEV_EDGE_VESSEL_API_KEY", "").strip()
    env_name = os.getenv("SHORE_DEV_EDGE_VESSEL_NAME", "").strip() or "Dev edge vessel"
    if env_id and env_key:
        extras.append(
            {
                "id": env_id,
                "name": env_name,
                "imo_number": os.getenv("SHORE_DEV_EDGE_VESSEL_IMO", "9999999"),
                "api_key": env_key,
            }
        )

    now = datetime.now(timezone.utc)
    for spec in _BUILTIN_VESSELS + extras:
        row = db.query(VesselModel).filter(VesselModel.id == spec["id"]).first()
        if row:
            if row.api_key != spec["api_key"]:
                row.api_key = spec["api_key"]
            continue
        db.add(
            VesselModel(
                id=spec["id"],
                name=spec["name"],
                imo_number=str(spec["imo_number"]),
                api_key=spec["api_key"],
                connection_status="ONLINE",
                last_sync_timestamp=now - timedelta(minutes=5),
            )
        )
    db.commit()