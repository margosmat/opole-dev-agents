import argparse
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from google.adk.cli.fast_api import get_fast_api_app
from opentelemetry import trace

from demo_support import model_mode
from .catalog import ROOT, WORKFLOWS
from .tracing import LiveTraceProcessor

ASSETS = Path(__file__).with_name("static")


def create_app(*, use_local_storage: bool = True, port: int = 8000):
    live = LiveTraceProcessor()

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            live.shutdown()

    app = get_fast_api_app(
        agents_dir=str(ROOT), web=True, use_local_storage=use_local_storage,
        auto_create_session=True, port=port, lifespan=lifespan,
    )
    trace.get_tracer_provider().add_span_processor(live)
    app.state.live_traces = live
    app.mount("/meetup/assets", StaticFiles(directory=ASSETS), name="meetup-assets")

    @app.get("/meetup/api/config")
    async def config():
        return {"mode": model_mode(), "workflows": WORKFLOWS}

    @app.get("/meetup/api/execution/{session_id}")
    async def execution(session_id: str):
        return {"spans": live.for_session(session_id)}

    @app.get("/meetup")
    @app.get("/meetup/")
    async def index():
        return RedirectResponse("/meetup/complaints")

    @app.get("/meetup/{workflow}")
    async def page(workflow: str):
        if workflow not in WORKFLOWS:
            raise HTTPException(status_code=404, detail="Nieznany workflow")
        return FileResponse(ASSETS / "index.html")

    return app


def main():
    parser = argparse.ArgumentParser(description="ADK z interfejsem meetupowym")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    print(f"Workflow UI · http://127.0.0.1:{args.port}/meetup", flush=True)
    uvicorn.run(create_app(port=args.port), host="127.0.0.1", port=args.port)
