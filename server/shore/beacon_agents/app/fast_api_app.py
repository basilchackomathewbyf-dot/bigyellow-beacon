"""Agent Runtime entrypoint. The container runs `uvicorn app.fast_api_app:app`."""

from __future__ import annotations

import os

from dotenv import load_dotenv
from fastapi import FastAPI
from google.adk.runners import Runner

from app.app_utils import services
from app.app_utils.reasoning_engine_adapter import attach_reasoning_engine_routes

load_dotenv()

app = FastAPI(title="agents", description="Beacon shore agent")


@app.on_event("startup")
async def _startup() -> None:
    from app.agent import app as adk_app

    app.state.runner = Runner(
        app=adk_app,
        session_service=services.get_session_service(),
        memory_service=services.get_memory_service(),
        auto_create_session=True,
    )


attach_reasoning_engine_routes(app)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8080")))
