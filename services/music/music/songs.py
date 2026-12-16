"""Songs as jobs. One is made at a time: it waits for GAIFA's GPU slot, loads the engine, follows its events, and
saves the FLAC to Outputs. A retake, a restyle and a cover are songs too, with a `parent` or a given score.

The sound made so far is kept here as 16-bit stereo PCM, so a page can draw and play it. A new song is rendered in one
pass after its last note (less than half the time), so it can be heard when it is done; a retake plays as it is made.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from . import config, outputs
from .config import AUTO_MAX_SECONDS, SAMPLE_RATE, Settings
from .engine import Engine
from .gpu_slot import GpuCancelled, GpuSlot, Lease
from .hub import MusicError
from .store import ACTIVE, Store, new_id, prune_sessions

log = logging.getLogger(__name__)
POLL_S = 0.5
CHUNK_S = 30                    # upstream serves at most 32 s of PCM a request
PEAKS = 160
PLAN_S, LOAD_S = 4, 10           # seconds, measured (docs/music-eval.md)
STAGES = [("plan", "Planning"), ("score", "Writing the score"), ("music", "Writing the music"), ("audio", "Making the sound")]
PUBLIC = ("id", "kind", "title", "description", "lyrics", "duration_s", "language", "bpm", "key", "seed", "state", "error", "parent",
          "plan", "created", "started", "finished", "audio_s", "seconds", "outputs")


def peaks(pcm: np.ndarray, n: int = PEAKS) -> list[int]:
    """`n` bar heights, 0–100, over interleaved 16-bit stereo."""
    if pcm.size < n:
        return []
    per = pcm.size // n
    m = np.abs(pcm[:per * n].astype(np.int32)).reshape(n, per).max(axis=1)
    return [int(v) for v in np.round(m / max(1, int(m.max())) * 100)]


class Live:
    """What one running song shows: not saved."""

    def __init__(self) -> None:
        self.stage = "queued"
        self.done: set[str] = set()
        self.waiting: Lease | None = None
        self.progress = 0.0
        self.eta_s: float | None = None
        self.music_at: float | None = None      # when the melody was done and the music began
        self.sound_at: float | None = None      # when the music was written and its sound began (a song rendered whole)
        self.pcm = bytearray()
        self.changed = asyncio.Event()
        self.tokens = 0
        self.session: str | None = None
        self.url: str | None = None
        self.cancelled = False
        self.peaks_at, self.peaks = 0, []

    def bump(self) -> None:
        self.changed.set()
        self.changed = asyncio.Event()


class Songs:
    def __init__(self, settings: Settings, engine: Engine, store: Store, slot: GpuSlot | None = None) -> None:
        self.settings, self.engine, self.store = settings, engine, store
        self.slot = slot or GpuSlot(service="music", cls="job", group="music")
        self.live: dict[str, Live] = {}
        self.tasks: dict[str, asyncio.Task[None]] = {}
        self._one = asyncio.Lock()
        self.speed_path = settings.state / "speed.json"

    # ---- speed, for the time left before the first progress

    def speeds(self) -> dict[str, float]:
        """Learned from the last songs: `write` and `sound`, seconds per second of music to write it and then to
        render it whole; `music`, both at once, for a song rendered in windows while it is written (a retake); and
        `score`, the seconds a melody takes, which hardly depends on the song's length."""
        out = {"write": 0.25, "sound": 0.45, "music": 1.4, "score": 15.0}
        with contextlib.suppress(OSError, ValueError, TypeError, AttributeError):
            out.update({k: float(v) for k, v in json.loads(self.speed_path.read_text()).items() if k in out and float(v) > 0})
        return out

    def _learn(self, what: str, value: float) -> None:
        now = self.speeds()
        with contextlib.suppress(OSError):
            self.speed_path.write_text(json.dumps({**now, what: round(0.5 * now[what] + 0.5 * value, 3)}))

    def _before_music(self, song: dict[str, Any]) -> float:
        """Seconds for the plan and, when one is written, the melody."""
        return PLAN_S + (self.speeds()["score"] if song.get("write_score", True) and not song.get("score") and song["kind"] != "retake" else 0)

    def whole(self, song: dict[str, Any]) -> bool:
        """Rendered once after the last note, rather than in windows. The engine always streams a retake."""
        return self.settings.whole_song and song["kind"] != "retake"

    def rate(self, song: dict[str, Any]) -> float:
        """Seconds of work per second of music, the melody aside."""
        now = self.speeds()
        return now["write"] + now["sound"] if self.whole(song) else now["music"]

    def estimate(self, song: dict[str, Any]) -> float:
        """Seconds of work for a song that hasn't started."""
        length = (song.get("duration_s") or (150 if song["kind"] == "song" else 60)) - ((song.get("parent") or {}).get("from_s") or 0 if song["kind"] == "retake" else 0)
        return self._before_music(song) + max(5, length) * self.rate(song) + (0 if self.engine.state == "ready" else LOAD_S)

    # ---- starting one

    def start(self, kind: str, options: dict[str, Any], *, title: str = "", parent: dict[str, Any] | None = None,
              score_from: Callable[[], Awaitable[dict[str, Any]]] | None = None) -> dict[str, Any]:
        self.engine.check()             # refuse now, with the fix, rather than as a failed job
        desc = options["description"]
        song: dict[str, Any] = {"id": new_id(), "kind": kind, "title": (title or desc.split(".")[0].split(",")[0])[:80].strip() or "Song",
                                "state": "queued", "created": time.time(), "parent": parent, "outputs": [], "error": None, **options}
        self.store.save(song)
        self.live[song["id"]] = Live()
        self.tasks[song["id"]] = asyncio.create_task(self._run(song, score_from))
        return self.public(song)

    async def _run(self, song: dict[str, Any], score_from: Callable[[], Awaitable[dict[str, Any]]] | None) -> None:
        live = self.live[song["id"]]
        try:
            if score_from:
                song["state"], live.stage = "running", "listening"
                self._changed(song, live)
                got = await score_from()
                song["score"] = got["abc"]
                song["duration_s"] = song.get("duration_s") or got["seconds"]
                song["state"], live.stage = "queued", "queued"
                self._changed(song, live)
            async with self._one:
                est = self.estimate(song)
                live.eta_s = est

                def waiting(lease: Lease) -> None:
                    live.waiting = lease

                async with self.slot.slot(f"Music: {song['title']}", est_s=est, on_wait=waiting):
                    live.waiting = None
                    await self._make(song, live)
        except GpuCancelled:
            song.update(state="cancelled")
        except asyncio.CancelledError:
            song.update(state="cancelled")
        except MusicError as e:
            song.update(state="failed", error=e.detail + (f" Fix: {e.fix}" if e.fix else ""))
        except Exception as e:  # noqa: BLE001: the song reports it
            log.exception("song %s", song["id"])
            song.update(state="failed", error=str(e)[:400] or type(e).__name__)
        finally:
            song["finished"] = time.time()
            if song.get("started"):
                song["seconds"] = round(song["finished"] - song["started"], 1)
            self.store.save(song)
            live.bump()
            self.live.pop(song["id"], None)
            self.tasks.pop(song["id"], None)

    def _changed(self, song: dict[str, Any], live: Live) -> None:
        self.store.save(song)
        live.bump()

    # ---- making it

    def _written_with(self, song: dict[str, Any]) -> tuple[str, int] | None:
        """The language model a retake's song was written with (bits, loop depth); None for a new song, or when its
        session doesn't say."""
        if song["kind"] != "retake":
            return None
        try:
            kept = json.loads((self.settings.sessions / song["parent"]["session"] / "session.json").read_text())["options"]
            return "8" if str(kept.get("flash_precision")).startswith("Q8") else "4", int(kept["loop_depth"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _request(self, song: dict[str, Any]) -> dict[str, Any]:
        body: dict[str, Any] = {"caption": song["description"], "lyrics": song.get("lyrics") or "", "abc": bool(song.get("write_score", True))}
        for ours, theirs in (("duration_s", "duration"), ("seed", "seed"), ("language", "language"), ("bpm", "bpm"), ("key", "keyscale"),
                             ("score", "score"), ("key_shift", "score_semitones")):
            if song.get(ours) not in (None, ""):
                body[theirs] = song[ours]
        if not song.get("duration_s") and song["kind"] == "song":
            body["max_duration"] = AUTO_MAX_SECONDS       # the engine's plan picks the length
        if self.whole(song):
            body["streaming"] = False
        if self.settings.sampler:
            body["sampler"] = self.settings.sampler
        if self.settings.steps:
            body["steps"] = self.settings.steps
        return body

    async def _make(self, song: dict[str, Any], live: Live) -> None:
        self.engine.users += 1
        try:
            song["state"], song["started"], live.stage = "running", time.time(), "loading"
            self._changed(song, live)
            url = await self.engine.ensure(self._written_with(song))
            async with httpx.AsyncClient(base_url=url, timeout=httpx.Timeout(10, read=120)) as c:
                began = time.time()
                parent = song.get("parent") or {}
                if song["kind"] == "retake":
                    if song.get("seed") is None:            # the engine picks one for a new song, but asks for it here
                        song["seed"] = secrets.randbelow(2**32)
                    r = await c.post(f"/api/sessions/{parent['session']}/retake",
                                     json={"seconds": parent["from_s"], "seed": song["seed"]})
                else:
                    r = await c.post("/api/sessions", json=self._request(song))
                if r.status_code >= 400:
                    raise MusicError(r.status_code, _error(r), "engine_refused")
                made = r.json()
                song["session"] = live.session = made["id"]
                live.url = url
                song["seed"] = (made.get("options") or {}).get("seed", song.get("seed"))
                if song["kind"] == "retake":          # the engine keeps the length it had
                    song["duration_s"] = (made.get("options") or {}).get("duration") or song.get("duration_s")
                try:
                    status = await self._follow(c, song, live, began)
                except asyncio.CancelledError:
                    live.cancelled = True
                    with contextlib.suppress(httpx.HTTPError):
                        await c.post(f"/api/sessions/{live.session}/stop", json={})
                    raise
                if status == "failed":
                    raise MusicError(500, song.get("error") or "the music engine failed on this song", "song_failed")
                live.stage = "saving"
                self._changed(song, live)
                if live.pcm:
                    song["peaks"] = peaks(np.frombuffer(live.pcm, dtype="<i2"))
                    await self._save(c, song)
                song["state"] = "cancelled" if live.cancelled else "done"
                new = (song.get("audio_s") or 0) - (parent.get("from_s") or 0 if song["kind"] == "retake" else 0)
                if not live.cancelled and live.music_at and new >= 10:
                    if not self.whole(song):
                        self._learn("music", (time.time() - live.music_at) / new)
                    elif live.sound_at:
                        self._learn("write", (live.sound_at - live.music_at) / new)
                        self._learn("sound", (time.time() - live.sound_at) / new)
        finally:
            self.engine.users -= 1
            self.engine.last_used = time.time()

    async def _save(self, c: httpx.AsyncClient, song: dict[str, Any]) -> None:
        r = await c.get(f"/api/sessions/{song['session']}/flac")
        if r.status_code >= 400:
            raise MusicError(500, "the finished song couldn't be read back: " + _error(r), "save_failed")
        path = await outputs.save(self.settings.outputs, song, r.content)
        song["file"] = str(path)
        song["outputs"] = [{"path": str(path), "title": song["title"], "duration_s": song.get("audio_s")}]

    async def _follow(self, c: httpx.AsyncClient, song: dict[str, Any], live: Live, began: float) -> str:
        """Read the engine's events until the song ends; its final status."""
        since, expected = 0, song.get("duration_s")
        while True:
            r = await c.get(f"/api/sessions/{live.session}/events", params={"since": since, "progress": 1})
            if r.status_code >= 400:
                raise MusicError(502, _error(r), "engine_failed")
            page = r.json()
            for e in page.get("events") or []:
                since = max(since, e.get("seq") or 0)
                kind = e.get("event")
                if kind == "metadata":
                    song["plan"] = {k: v for k, v in (e.get("metadata") or {}).items() if k in ("bpm", "keyscale", "timesignature", "duration", "language", "caption")}
                    expected = song["plan"].get("duration") or expected
                elif kind in ("abc", "abc_final"):
                    song["score"], live.stage = e.get("text"), "score"
                elif kind == "lm_progress":
                    live.stage = {"plan": "plan", "abc": "score", "music": "music"}.get(e.get("stage"), live.stage)
                    live.tokens = e.get("tokens") or 0 if e.get("stage") == "music" else 0
                elif kind == "stage_end":
                    live.done.add({"abc": "score"}.get(e.get("stage"), e.get("stage")))
                elif kind == "audio":
                    await self._pull(c, song, live, e.get("end") or 0)
                elif kind == "error":
                    song["error"] = str(e.get("message") or "")[:400]
            p = page.get("progress") or {}
            if p.get("stage") in ("first_window", "music"):
                live.tokens = max(live.tokens, p.get("current") or 0)
            self._estimate(song, live, expected, began)
            live.bump()
            status = page.get("status")
            if status in ("complete", "stopped", "failed"):
                if len(page.get("events") or []) >= 256:      # more events to read first
                    continue
                live.done.update(("plan", "score", "music", "audio"))
                return status
            if status == "paused":
                raise MusicError(500, "the music engine paused this song", "song_failed")
            await asyncio.sleep(POLL_S)

    def _estimate(self, song: dict[str, Any], live: Live, expected: float | None, began: float) -> None:
        made, spent = len(live.pcm) / 4 / SAMPLE_RATE, time.time() - began
        if not expected:
            return
        if self.whole(song):
            self._estimate_whole(song, live, expected, spent)
            return
        p = 0.04 * ("plan" in live.done) + 0.04 * ("score" in live.done) + 0.46 * min(1, live.tokens / 25 / expected) + 0.46 * min(1, made / expected)
        if "music" in live.done:
            p = max(p, 0.54 + 0.46 * min(1, made / expected))
        live.progress = max(live.progress, min(0.99, p))
        if made and live.stage != "saving":
            live.stage = "audio" if "music" in live.done else "music"
        from_s = (song.get("parent") or {}).get("from_s") or 0 if song["kind"] == "retake" else 0
        rate = self.speeds()["music"]
        if live.music_at is None and live.stage in ("music", "audio"):
            live.music_at = time.time()
            if "score" in live.done and song.get("write_score", True):
                self._learn("score", max(1, spent - PLAN_S))
        if live.music_at is None:
            live.eta_s = max(2, self._before_music(song) - spent) + rate * max(5, expected - from_s)
        else:               # never less than half of what the part still missing usually takes
            live.eta_s = max(1, rate * max(5, expected - from_s) - (time.time() - live.music_at), 0.5 * rate * (expected - max(made, from_s)))

    def _estimate_whole(self, song: dict[str, Any], live: Live, expected: float, spent: float) -> None:
        """A song rendered in one pass: its notes are counted as they are written; the sound reports nothing until it
        is done, so its share goes by the clock."""
        now, t = self.speeds(), time.time()
        if live.music_at is None and (live.stage == "music" or "music" in live.done):
            live.music_at = t
            if "score" in live.done and song.get("write_score", True):
                self._learn("score", max(1, spent - PLAN_S))
        if live.sound_at is None and "music" in live.done:
            live.sound_at = t
        if live.sound_at is not None and live.stage != "saving":
            live.stage = "audio"
        before, write, sound = self._before_music(song), now["write"] * expected, now["sound"] * expected
        if live.sound_at is not None:
            over = t - live.sound_at
            done, left = before + write + min(over, 0.97 * sound), max(1, sound - over, 0.03 * sound)
        elif live.music_at is not None:
            share = min(1, live.tokens / 25 / expected)
            done, left = before + write * share, write * (1 - share) + sound
        else:
            done = min(spent, 0.9 * before)
            left = max(2, before - spent) + write + sound
        live.progress = max(live.progress, min(0.99, done / (before + write + sound)))
        live.eta_s = left

    async def _pull(self, c: httpx.AsyncClient, song: dict[str, Any], live: Live, end: int) -> None:
        at = len(live.pcm) // 4
        while at < end:
            to = min(end, at + CHUNK_S * SAMPLE_RATE)
            r = await c.get(f"/api/sessions/{live.session}/pcm", params={"start": at, "end": to, "mix": "preview"})
            if r.status_code >= 400:
                log.warning("pcm %s–%s: %s", at, to, _error(r))
                return
            f = np.frombuffer(r.content[:len(r.content) // 8 * 8], dtype="<f4")
            live.pcm.extend((np.clip(f, -1, 1) * 32767).astype("<i2").tobytes())
            at = to
        song["audio_s"] = round(len(live.pcm) / 4 / SAMPLE_RATE, 2)

    @staticmethod
    def _live_peaks(song: dict[str, Any], live: Live) -> list[int]:
        """The bars of the part made so far: as many of PEAKS as its share of the whole song."""
        size = len(live.pcm) // 4 * 4
        if live.peaks_at != size:
            whole = (song.get("plan") or {}).get("duration") or song.get("duration_s") or size / 4 / SAMPLE_RATE
            n = max(1, min(PEAKS, round(PEAKS * size / 4 / SAMPLE_RATE / max(1, whole))))
            live.peaks_at, live.peaks = size, peaks(np.frombuffer(bytes(live.pcm[:size]), dtype="<i2"), n)
        return live.peaks

    # ---- the rest

    async def cancel(self, song: dict[str, Any]) -> dict[str, Any]:
        """Stop it. What was already made is kept and saved; a song that hasn't started is just dropped."""
        live, task = self.live.get(song["id"]), self.tasks.get(song["id"])
        if song["state"] in ACTIVE and live and task:
            if live.session and live.url and not live.cancelled:
                live.cancelled = True
                with contextlib.suppress(httpx.HTTPError):
                    async with httpx.AsyncClient(timeout=10) as c:
                        await c.post(f"{live.url}/api/sessions/{live.session}/stop", json={})
                with contextlib.suppress(TimeoutError, asyncio.CancelledError):
                    await asyncio.wait_for(asyncio.shield(task), 30)
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            if song["state"] in ACTIVE:             # cancelled before its task ran at all
                song.update(state="cancelled", finished=time.time())
                self._changed(song, live)
                self.live.pop(song["id"], None)
                self.tasks.pop(song["id"], None)
        return self.public(song)

    def can_retake(self, song: dict[str, Any]) -> bool:
        s = song.get("session")
        return song["state"] in ("done", "cancelled") and bool(song.get("audio_s")) and bool(s) and (self.settings.sessions / s).is_dir()

    def prune(self) -> list[str]:
        """Old session folders, while the engine is stopped."""
        if self.engine.alive():
            return []
        return prune_sessions(self.settings.sessions, self.settings.keep_gb)

    async def stop_all(self) -> None:
        for t in list(self.tasks.values()):
            t.cancel()
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)

    def public(self, song: dict[str, Any], full: bool = False) -> dict[str, Any]:
        out = {k: song.get(k) for k in PUBLIC if song.get(k) not in (None, "", [], {})}
        out["label"] = f"Music: {song['title']}"
        out["has_score"], out["can_retake"] = bool(song.get("score")), self.can_retake(song)
        if isinstance(out.get("parent"), dict):
            out["parent"] = {k: v for k, v in out["parent"].items() if k != "session"}
        if song.get("file"):
            out["audio"] = f"/v1/songs/{song['id']}/audio"
            out["file_missing"] = not Path(song["file"]).is_file()
        live = self.live.get(song["id"])
        if full:
            out.update(score=song.get("score"), peaks=self._live_peaks(song, live) if live and live.pcm else song.get("peaks") or [])
        if live and song["state"] in ACTIVE:
            out["progress"] = round(live.progress, 3)
            stages = [{"id": i, "label": label, "state": "done" if i in live.done else "running" if i == live.stage else "waiting"} for i, label in STAGES]
            out["live"] = {"stage": live.stage, "stages": stages, **({"eta_s": round(live.eta_s, 1)} if live.eta_s is not None else {}),
                           **({"audio": f"/v1/songs/{song['id']}/pcm"} if live.pcm else {})}
            if live.waiting:
                out.update(stage="waiting_gpu", ahead=live.waiting.ahead, eta_s=live.waiting.eta_s)
                out["live"]["stage"] = "waiting_gpu"
        elif song["state"] == "done":
            out["progress"] = 1.0
        return out


def _error(r: httpx.Response) -> str:
    with contextlib.suppress(ValueError, AttributeError):
        return str(r.json().get("error") or r.text)[:400]
    return f"HTTP {r.status_code}"
