"""A recording → its score (ABC), for covers: SheetSage2 in a process of its own, on the CPU, one at a time."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from .config import MAX_SECONDS, Settings
from .hub import MusicError
from .outputs import ffmpeg

_one = asyncio.Lock()
FIX = "gaifa setup music-covers (2.8 GB; non-commercial use only)"


async def seconds_of(path: Path) -> float:
    exe = shutil.which("ffprobe")
    if not exe:
        raise MusicError(409, "covers need ffmpeg", "ffmpeg_missing", fix="install ffmpeg")
    p = await asyncio.create_subprocess_exec(exe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1",
                                             str(path), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await p.communicate()
    try:
        return float(out.decode().strip().splitlines()[0])
    except (ValueError, IndexError):
        raise MusicError(422, "that file couldn't be read as audio", "bad_audio", fix="send a WAV, FLAC, MP3, OGG or M4A file") from None


async def transcribe(s: Settings, audio: Path, runner: Path | None = None) -> dict[str, Any]:
    """{abc, seconds (the recording's), took_s}. Raises covers_missing, bad_audio or no_score."""
    if not s.covers_ready():
        raise MusicError(409, "covers of recordings aren't set up", "covers_missing", fix=FIX)
    length = min(await seconds_of(audio), MAX_SECONDS)
    (s.state / "tmp").mkdir(parents=True, exist_ok=True)
    async with _one:
        with TemporaryDirectory(dir=s.state / "tmp") as tmp:
            wav, result = Path(tmp) / "in.wav", Path(tmp) / "result.json"
            if not await ffmpeg("-i", str(audio), "-vn", "-t", str(MAX_SECONDS), "-ac", "2", "-ar", "48000", str(wav)):
                raise MusicError(422, "that file couldn't be read as audio", "bad_audio", fix="send a WAV, FLAC, MP3, OGG or M4A file")
            env = {**os.environ, "CUDA_VISIBLE_DEVICES": "-1", "HIP_VISIBLE_DEVICES": "-1", "HF_HUB_OFFLINE": "1",
                   "HF_MODULES_CACHE": str(s.state / "engine" / "cache" / "hf-modules"), "TMPDIR": tmp}
            p = await asyncio.create_subprocess_exec(
                str(s.sheet_python), str(runner or Path(__file__).with_name("sheet_runner.py")), "--root", str(s.sheetsage),
                "--audio", str(wav), "--out", str(Path(tmp) / "out"), "--result", str(result),
                env=env, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
            try:
                _, err = await p.communicate()
            except asyncio.CancelledError:
                p.kill()
                await p.wait()
                raise
            if p.returncode or not result.is_file():
                raise MusicError(500, "writing down the recording's score failed: " + " ".join(err.decode(errors="replace").strip().splitlines()[-2:])[-400:], "score_failed")
            r = json.loads(result.read_text())
    if r.get("abc_error") or not r.get("abc"):
        raise MusicError(422, f"no melody could be written down from that recording ({r.get('abc_error') or 'nothing found'})", "no_score",
                         fix="use a recording with a clear tune, or describe the song instead")
    return {"abc": r["abc"], "seconds": round(length, 1), "took_s": r.get("seconds")}
