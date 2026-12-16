"""The Music mod's app: health, status, load and unload, the widget; songs are in api_songs.py."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
from typing import Any

import uvicorn
from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse

from . import api_songs, config, outputs, recordings
from .config import Settings
from .engine import Engine
from .gpu_slot import GpuSlot
from .hub import Hub, MusicError
from .songs import Songs
from .store import ACTIVE, Store

log = logging.getLogger(__name__)


def create_app(settings: Settings | None = None, hub: Hub | None = None, slot: GpuSlot | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    hub = hub or Hub(settings.hub_url)
    engine = Engine(settings, hub)
    store = Store(settings.state / "songs")
    songs = Songs(settings, engine, store, slot)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        await asyncio.to_thread(store.open)
        await asyncio.to_thread(recordings.sweep, settings)
        await asyncio.to_thread(songs.prune)

        async def watch() -> None:
            while True:
                await asyncio.sleep(5)
                try:
                    if await engine.idle_check():
                        await asyncio.to_thread(songs.prune)
                except Exception:  # noqa: BLE001
                    log.exception("idle check")

        task = asyncio.create_task(watch())
        try:
            yield
        finally:
            task.cancel()
            await songs.stop_all()
            await engine.shutdown()

    app = FastAPI(title="Music", version="0.1.0", lifespan=lifespan,
                  description=f"Songs and instrumental music with {config.MODEL} ({config.CREDIT_URL}).")
    app.state.settings, app.state.hub, app.state.engine, app.state.songs = settings, hub, engine, songs

    @app.exception_handler(MusicError)
    async def failed(_: Request, e: MusicError) -> JSONResponse:
        data = {**(e.data or {}), **({"fix": e.fix} if e.fix else {})}
        return JSONResponse({"detail": e.detail, "code": e.code, **({"fix": e.fix} if e.fix else {}), **({"data": data} if data else {})}, e.status)

    @app.get("/health", summary="Ready when the server answers (the model loads with the first song)")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/v1/status", summary="Whether the model is loaded, the songs being made, today's count")
    def status() -> dict[str, Any]:
        e = engine.status()
        now = time.time()
        rows = sorted((s for s in store.songs.values() if s["state"] in ACTIVE or now - (s.get("finished") or 0) < 600),
                      key=lambda s: s["created"], reverse=True)[:12]
        jobs = []
        for s in rows:
            p = songs.public(s)
            jobs.append({k: p[k] for k in ("id", "label", "state", "progress", "live", "stage", "ahead", "eta_s", "error") if k in p} | {"route": "#/s/music/songs"})
        out = {"loaded": e["state"] == "ready", "busy": engine.users > 0 or e["state"] == "loading" or any(s["state"] in ACTIVE for s in rows),
               "idle_s": round(now - engine.last_used, 1), "memory_estimate_gb": settings.estimate_gb, "engine": e,
               "credit": {"text": "ACE Music", "url": config.CREDIT_URL}, "speed": songs.speeds(), "covers": settings.covers_ready(),
               "missing": settings.missing_weights(),
               "stats": [{"label": "Songs today", "value": outputs.per_day(settings.outputs, 1)[1][0], "reset": "daily"},
                         {"label": "Songs", "value": len(store.songs)}], "jobs": jobs}
        if not settings.covers_ready():
            out["tools_off"] = {"cover_recording": {"why": "covers of recordings aren't set up", "fix": "tell the user covers need an optional download of 2.8 GB, "
                                                    "for non-commercial use only: gaifa setup music-covers"}}
        return out

    @app.post("/v1/load", summary="Load the model (a song loads it by itself)")
    async def load(make_room: bool = False) -> dict[str, Any]:
        return await engine.load(make_room)

    @app.post("/v1/unload", summary="Stop the engine and free its memory")
    async def unload() -> dict[str, Any]:
        out = await engine.unload()
        await asyncio.to_thread(songs.prune)
        return out

    @app.get("/v1/widgets/songs", summary="Songs per day (dashboard widget)")
    def widget(span: str = Query("7d", alias="range", description="7d or 30d")) -> dict[str, Any]:
        labels, counts = outputs.per_day(settings.outputs, 30 if span == "30d" else 7)
        return {"unit": "songs", "categories": labels, "series": [{"name": "Songs", "values": counts}]}

    app.include_router(api_songs.router())
    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)       # the engine is asked for news twice a second
    uvicorn.run(create_app(), host="127.0.0.1", port=int(os.environ.get("GAIFA_PORT", "5111")), log_level="info", access_log=False)
