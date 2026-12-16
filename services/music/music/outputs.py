"""Finished songs in Outputs (architecture §4.7): <outputs>/<date>/<HHMMSS>-<slug>.flac and its .json sidecar."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

from .config import CREDIT_URL, MODEL


def slug(text: str, n: int = 48) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:n].strip("-") or "song"


def new_path(base: Path, title: str, ext: str = "flac", now: float | None = None) -> Path:
    t = time.localtime(now or time.time())
    folder = base / time.strftime("%Y-%m-%d", t)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{time.strftime('%H%M%S', t)}-{slug(title)}"
    path, n = folder / f"{stem}.{ext}", 2
    while path.exists() or path.with_name(path.name + ".part").exists():
        path, n = folder / f"{stem}-{n}.{ext}", n + 1
    return path


async def ffmpeg(*args: str) -> bool:
    exe = shutil.which("ffmpeg")
    if not exe:
        return False
    p = await asyncio.create_subprocess_exec(exe, "-v", "error", "-nostdin", "-y", *args, stdin=asyncio.subprocess.DEVNULL,
                                             stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    return await p.wait() == 0


async def save(base: Path, song: dict[str, Any], flac: bytes) -> Path:
    """Write the FLAC (tagged as AI-generated) and its sidecar; returns the file."""
    path = new_path(base, song["title"])
    part = path.with_name(path.name + ".part")
    part.write_bytes(flac)
    tagged = path.with_name(path.name + ".tagged.part")
    tags = ["-metadata", f"title={song['title']}", "-metadata", f"comment=AI-generated with {MODEL} ({CREDIT_URL})"]
    if song.get("lyrics"):
        tags += ["-metadata", f"lyrics={song['lyrics']}"]
    if await ffmpeg("-i", str(part), "-map", "0:a", "-c", "copy", *tags, "-f", "flac", str(tagged)):
        tagged.replace(part)
    tagged.unlink(missing_ok=True)
    part.replace(path)
    side = path.with_name(path.name + ".json")
    tmp = side.with_name(side.name + ".part")
    tmp.write_text(json.dumps(sidecar(song), ensure_ascii=False, indent=2))
    tmp.replace(side)
    return path


def sidecar(song: dict[str, Any]) -> dict[str, Any]:
    params = {k: song.get(k) for k in ("lyrics", "duration_s", "language", "bpm", "key", "kind", "parent", "plan", "score")}
    return {"title": song["title"], "kind": "audio", "prompt": song["description"], "model": MODEL, "seed": song.get("seed"),
            "duration_s": song.get("audio_s"), "params": {k: v for k, v in params.items() if v not in (None, "", {})},
            "source": {"service": "music", "song_id": song["id"]}}


def per_day(base: Path, days: int, now: float | None = None) -> tuple[list[str], list[int]]:
    now = now or time.time()
    labels = [time.strftime("%Y-%m-%d", time.localtime(now - 86400 * i)) for i in range(days - 1, -1, -1)]
    return labels, [len(list((base / d).glob("*.flac"))) if (base / d).is_dir() else 0 for d in labels]
