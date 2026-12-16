"""ACE Music's own service (`acemusic serve`) as this mod's child: started on a free loopback port when a song needs
it, stopped when idle.

The child sees only folders inside GAIFA (its settings, data, caches and songs are under data/state/music/engine),
never updates itself, and never runs a language-model backend that captures GPU graphs unless
MUSIC_ALLOW_CAPTURED_GRAPHS=1 (docs/plans/music.md, "Which backend").
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import signal
import socket
import time
from pathlib import Path
from typing import Any

import httpx

from . import config
from .config import Settings
from .hub import Hub, MusicError

log = logging.getLogger(__name__)
SETUP = "gaifa setup music"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Engine:
    def __init__(self, settings: Settings, hub: Hub) -> None:
        self.settings, self.hub = settings, hub
        self.state = "unloaded"                 # unloaded | loading | ready | failed
        self.error: str | None = None
        self.port: int | None = None
        self.proc: asyncio.subprocess.Process | None = None
        self.loaded_at: float | None = None
        self.load_s: float | None = None
        self.last_used = time.time()
        self.users = 0                          # songs using the engine now: never unloaded under them
        self.lm = (settings.bits, settings.loop_depth)      # the language model it was started with: bits, loop depth
        self.home = settings.state / "engine"
        self.log_path = self.home / "engine.log"
        self._lock = asyncio.Lock()

    # ---- the child

    def alive(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    def check(self) -> None:
        """Why this engine can't start, as an error with its fix."""
        s = self.settings
        audio, lm = s.backends
        if (audio in config.GRAPH_BACKENDS or lm in config.GRAPH_BACKENDS) and not s.allow_graphs:
            raise MusicError(409, f"the {lm} backend captures GPU graphs, which is off here for safety", "backend_refused",
                             fix="leave MUSIC_LM_BACKEND unset (llama.cpp), or set MUSIC_ALLOW_CAPTURED_GRAPHS=1 if you accept the risk")
        if not s.program.is_file() or not s.python.exists():
            raise MusicError(409, "the music engine isn't installed", "engine_missing", fix=SETUP)
        if missing := s.missing_weights():
            raise MusicError(409, f"the music model isn't downloaded: {', '.join(missing[:3])} missing in {s.weights}", "model_missing", fix=SETUP)

    def argv(self, port: int) -> list[str]:
        s, (bits, depth) = self.settings, self.lm
        audio, lm = s.backends
        out = [str(s.program), "serve", "--port", str(port), "--models", str(s.weights), "--out", str(self.home / "songs"),
               "--backend", audio, "--lm-backend", lm]
        if lm in ("cpp", "nanovllm"):
            out += ["--bits", bits]
        if depth:
            out += ["--loop-depth", str(depth)]
        return out

    def env(self) -> dict[str, str]:
        s, h = self.settings, self.home
        env = {k: v for k, v in os.environ.items() if not k.startswith("ACEMUSIC_") and k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
        env.update({
            # its settings, data and caches stay inside GAIFA
            "XDG_CONFIG_HOME": str(h / "config"), "XDG_DATA_HOME": str(h / "data"), "XDG_CACHE_HOME": str(h / "cache"),
            "ACEMUSIC_RUNTIME_DIR": str(h / "runtime"), "ACEMUSIC_PYTHON": str(s.python), "ACEMUSIC_CPP_DIR": str(s.runtime / "cpp"),
            "MIOPEN_USER_DB_PATH": str(h / "cache" / "miopen-db"), "MIOPEN_CUSTOM_CACHE_DIR": str(h / "cache" / "miopen"),
            "TRITON_CACHE_DIR": str(h / "cache" / "triton"), "TMPDIR": str(h / "tmp"),
            # exactly what argv says: no configuration of its own, no compiled kernels, no downloads
            "ACEMUSIC_AUTO_CONFIG": "0", "ACEMUSIC_COMPILE": "0", "ACEMUSIC_DECODER_HALF": "1" if s.decoder_half else "0", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
            # as the other ROCm mods (services/tts/workers)
            "MIOPEN_FIND_MODE": "2", "MIOPEN_LOG_LEVEL": "3", "ROCPROFILER_REGISTER_ENABLED": "0",
        })
        if s.accel == "rocm" and s.fast_layers:
            # stock PyTorch, same result, about twice as fast here (speedups/, docs/music-eval.md)
            env.update({"PYTHONPATH": str(config.MOD_DIR / "speedups"), "MUSIC_FAST_LAYERS": "1"})
        if s.accel in ("rocm", "vulkan"):
            env.setdefault("AMD_VULKAN_ICD", "RADV")
        return env

    def _prepare(self) -> None:
        for d in ("config/acemusic", "data", "cache/miopen-db", "cache/miopen", "cache/triton", "runtime", "songs", "tmp"):
            (self.home / d).mkdir(parents=True, exist_ok=True)
        (self.home / "config" / "acemusic" / "settings.json").write_text(
            json.dumps({"check_updates": False, "auto_download_updates": False}) + "\n")

    async def load(self, make_room: bool = False, lm: tuple[str, int] | None = None) -> dict[str, Any]:
        lm = lm or (self.settings.bits, self.settings.loop_depth)
        async with self._lock:
            if self.state == "ready" and self.alive() and lm == self.lm:
                self.last_used = time.time()
                return self.status()
            self.check()
            await self._stop()
            self.state, self.error, self.lm = "loading", None, lm
            began = time.monotonic()
            try:
                await self.hub.acquire(self.settings.estimate_gb, config.MODEL, make_room)
                await self._start()
            except BaseException as e:
                cancelled = isinstance(e, asyncio.CancelledError)
                await self._stop()
                self.state = "unloaded" if cancelled or getattr(e, "code", "") == "needs_room" else "failed"
                self.error = None if cancelled else getattr(e, "detail", None) or str(e)
                raise
            self.state, self.loaded_at, self.last_used = "ready", time.time(), time.time()
            self.load_s = round(time.monotonic() - began, 1)
            return self.status()

    async def _start(self) -> None:
        self._prepare()
        port = free_port()
        with self.log_path.open("wb") as out:
            self.proc = await asyncio.create_subprocess_exec(*self.argv(port), stdout=out, stderr=out, stdin=asyncio.subprocess.DEVNULL,
                                                             env=self.env(), cwd=self.home, start_new_session=True)
        self.port = port
        deadline = time.monotonic() + self.settings.load_timeout_s
        async with httpx.AsyncClient(timeout=5) as c:
            while time.monotonic() < deadline:
                if not self.alive():
                    raise MusicError(500, f"the music engine stopped while loading (exit {self.proc.returncode}): {self.log_tail()}", "engine_failed")
                with contextlib.suppress(httpx.HTTPError, ValueError):
                    ready = (await c.get(f"http://127.0.0.1:{port}/api/info")).json().get("readiness")
                    if ready == "ready":
                        return
                    if ready == "failed":
                        raise MusicError(500, f"the music model failed to load: {self.log_tail()}", "engine_failed")
                await asyncio.sleep(0.4)
        raise MusicError(504, f"the music model didn't load in {self.settings.load_timeout_s:.0f} s: {self.log_tail()}", "engine_timeout")

    async def _stop(self) -> None:
        proc, port = self.proc, self.port
        self.proc, self.port = None, None
        if proc is not None and proc.returncode is None:
            with contextlib.suppress(httpx.HTTPError):
                async with httpx.AsyncClient(timeout=3) as c:
                    await c.post(f"http://127.0.0.1:{port}/api/shutdown", json={})
            for sig, wait in ((None, 12), (signal.SIGTERM, 8), (signal.SIGKILL, 5)):
                if sig is not None:
                    with contextlib.suppress(ProcessLookupError, PermissionError):
                        os.killpg(proc.pid, sig)        # its own session: the workers go with it
                try:
                    await asyncio.wait_for(proc.wait(), wait)
                    break
                except TimeoutError:
                    continue
        if proc is not None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)     # a worker that outlived the service
        self.state, self.loaded_at = "unloaded", None

    async def unload(self) -> dict[str, Any]:
        if self.users:
            raise MusicError(409, "a song is being made: cancel it first", "busy")
        async with self._lock:
            await self._stop()
            self.error = None
        return self.status()

    async def shutdown(self) -> None:
        await self._stop()

    async def ensure(self, lm: tuple[str, int] | None = None) -> str:
        """The child's address, loading it (or starting it again after it died) when needed. `lm` is what a song
        being continued was written with (bits, loop depth): the engine refuses another, so it is started again with it."""
        if self.state == "ready" and not self.alive():
            log.warning("the music engine died (exit %s); starting it again", self.proc.returncode if self.proc else "?")
            self.state = "unloaded"
        if self.state != "ready" or self.lm != (lm or (self.settings.bits, self.settings.loop_depth)):
            await self.load(lm=lm)
        self.last_used = time.time()
        return f"http://127.0.0.1:{self.port}"

    async def idle_check(self) -> bool:
        s = self.settings.idle_unload_s
        if s > 0 and self.state == "ready" and not self.users and time.time() - self.last_used > s:
            log.info("idle for %.0f s: unloading", s)
            await self.unload()
            return True
        return False

    def log_tail(self, n: int = 4) -> str:
        try:
            return " | ".join(self.log_path.read_text(errors="replace").strip().splitlines()[-n:])[-700:]
        except OSError:
            return ""

    def status(self) -> dict[str, Any]:
        audio, lm = self.settings.backends
        state = "failed" if self.state == "ready" and not self.alive() else self.state
        return {"state": state, "model": config.MODEL, "accel": self.settings.accel, "audio_backend": audio, "lm_backend": lm,
                "bits": int(self.lm[0]), "loop_depth": self.lm[1], "pid": self.proc.pid if self.alive() else None, "loaded_at": self.loaded_at,
                "load_s": self.load_s, "error": self.error}
