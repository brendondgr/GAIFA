"""The recording a cover follows: an output of GAIFA (`output:<id>`) or a file sent to POST /v1/recordings."""

from __future__ import annotations

import re
import time
import uuid
from pathlib import Path

import httpx

from .config import Settings
from .hub import Hub, MusicError

MAX_BYTES = 300_000_000
KEEP_S = 2 * 86400


def folder(s: Settings) -> Path:
    d = s.state / "recordings"
    d.mkdir(parents=True, exist_ok=True)
    return d


def sweep(s: Settings) -> None:
    for p in folder(s).iterdir():
        if p.is_file() and time.time() - p.stat().st_mtime > KEEP_S:
            p.unlink(missing_ok=True)


def new_file(s: Settings) -> tuple[str, Path]:
    rid = uuid.uuid4().hex[:12]
    return f"recording:{rid}", folder(s) / f"{rid}.audio"


async def resolve(s: Settings, hub: Hub, ref: str) -> Path:
    """The file of `output:<id>` (fetched from GAIFA) or `recording:<id>`."""
    ref = ref.strip()
    if m := re.fullmatch(r"recording:([0-9a-f]{12})", ref):
        p = folder(s) / f"{m[1]}.audio"
        if not p.is_file():
            raise MusicError(404, "that recording is gone (they are kept for two days)", "recording_missing", fix="send the file again")
        return p
    if not (m := re.fullmatch(r"output:([A-Za-z0-9_.:-]{1,120})", ref)):
        raise MusicError(422, "recording must be output:<id> or recording:<id>", "invalid_input", fix="use an audio output's output:<id>")
    if not hub.url:
        raise MusicError(409, "outputs need GAIFA", "no_hub")
    _, p = new_file(s)
    try:
        async with httpx.AsyncClient(base_url=hub.url, transport=hub.transport, timeout=httpx.Timeout(10, read=120), follow_redirects=True) as c:
            async with c.stream("GET", f"/api/outputs/{m[1]}/file") as r:
                if r.status_code >= 400:
                    raise MusicError(404, f"there is no output {m[1]}", "output_missing", fix="list the outputs and use an audio one's id")
                size = 0
                with p.open("wb") as f:
                    async for block in r.aiter_bytes():
                        size += len(block)
                        if size > MAX_BYTES:
                            raise MusicError(413, "that file is over 300 MB", "too_big")
                        f.write(block)
    except httpx.HTTPError as e:
        p.unlink(missing_ok=True)
        raise MusicError(502, f"GAIFA didn't answer for that output ({e})", "hub_unreachable") from e
    except MusicError:
        p.unlink(missing_ok=True)
        raise
    return p
