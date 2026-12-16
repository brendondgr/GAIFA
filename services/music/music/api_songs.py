"""Songs over HTTP: make one, change one, follow it, hear it."""

from __future__ import annotations

import asyncio
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Literal

from fastapi import APIRouter, File, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from . import recordings, sheet
from .config import MAX_SECONDS, MAX_TEXT, SAMPLE_RATE
from .hub import MusicError
from .outputs import ffmpeg
from .store import ACTIVE

CHUNK = SAMPLE_RATE * 4 * 10        # 10 s of stereo 16-bit
DESCRIBE = ("What a listener would hear, in a short paragraph (40 to 80 words): genre, the voice and how it sings, the main instruments, mood and "
            "how it builds, production, tempo. Describe a style; don't name a singer to imitate.")
LYRICS = ("The words to sing, in sections. Each starts with a tag and an arrangement note on its own line: [Verse 1 - Breathy Female Lead, Soft "
          "Piano], [Chorus - Belted Lead, Stacked Harmonies, Full Band]. Write each chorus out; ad-libs in parentheses. Leave it out for an instrumental.")


class SongOptions(BaseModel):
    title: str = Field("", max_length=80, description="A short name for the song")
    language: str | None = Field(None, pattern="^[a-z]{2,3}$", description="The language sung, as a code (en, es, ja); found from the lyrics when left out")
    seed: int | None = Field(None, ge=0, le=2**32 - 1, description="The same seed and words give the same song; random when left out")


class SongBody(SongOptions):
    description: str = Field(min_length=3, max_length=2000, description=DESCRIBE)
    lyrics: str = Field("", max_length=3500, description=LYRICS)
    duration_s: int | None = Field(None, ge=5, le=MAX_SECONDS, description="The length to aim for, in seconds. Leave it out and the song picks a length that fits its words; pass it only when the user gives a length.")
    bpm: int | None = Field(None, ge=40, le=240, description="Tempo; chosen from the description when left out")
    key: str | None = Field(None, max_length=20, description="Musical key, such as 'A minor' or 'B♭ major'; chosen when left out")
    write_score: bool = Field(True, description="Write melody and chords first: clearer words, and the song can be restyled later. Leave it on for singing; off saves about 20 s")
    score: str | None = Field(None, max_length=60_000, description="A score in ABC notation to follow instead of writing one")


class RetakeBody(BaseModel):
    from_s: float = Field(ge=0, le=MAX_SECONDS, description="Keep the song up to this second and write the rest again")
    seed: int | None = Field(None, ge=0, le=2**32 - 1, description="Random when left out")


class RestyleBody(SongOptions):
    description: str = Field(min_length=3, max_length=2000, description="The new style: " + DESCRIBE)
    lyrics: str | None = Field(None, max_length=3500, description="New words for the same tune: the same sections in the same order, about as many syllables per line. The song's own when left out")
    key_shift: int = Field(0, ge=-12, le=12, description="Move the melody by semitones, for another voice (5 or 7 suits a woman singing a man's song)")


class CoverBody(SongOptions):
    recording: str = Field(description="The recording to cover: output:<id> of an audio output or upload",
                           json_schema_extra={"format": "gaifa-file", "x-kind": "audio"})
    description: str = Field(min_length=3, max_length=2000, description="The style of the cover: " + DESCRIBE)
    lyrics: str = Field("", max_length=3500, description="The words to sing. They are not taken from the recording: pass them, or leave it out for an instrumental cover.")
    duration_s: int | None = Field(None, ge=5, le=MAX_SECONDS, description="The recording's own length when left out; shorter covers its start")
    key_shift: int = Field(0, ge=-12, le=12, description="Move the melody by semitones")


def _fits(description: str, lyrics: str) -> None:
    if len(description) + len(lyrics) > MAX_TEXT:
        raise MusicError(422, f"the description and lyrics together must fit {MAX_TEXT} characters", "too_long", fix="shorten the lyrics")


def _options(body: BaseModel, *drop: str) -> dict[str, Any]:
    return {k: v for k, v in body.model_dump().items() if v is not None and k not in ("title", *drop)}


def router() -> APIRouter:
    r = APIRouter()

    def songs(req: Request) -> Any:
        return req.app.state.songs

    def song_of(req: Request, song_id: str) -> dict[str, Any]:
        s = req.app.state.songs.store.get(song_id)
        if not s:
            raise MusicError(404, f"there is no song {song_id}", "song_missing", fix="GET /v1/songs lists them")
        return s

    @r.post("/v1/songs", status_code=202, summary="Make a song: a job, followed at GET /v1/songs/{id}")
    async def make(req: Request, body: SongBody) -> dict[str, Any]:
        _fits(body.description, body.lyrics)
        return songs(req).start("song", _options(body), title=body.title)

    @r.get("/v1/songs", summary="The songs made here, newest first")
    async def listing(req: Request, q: str = Query("", max_length=200, description="Words in the title, description or lyrics"),
                      limit: int = Query(30, ge=1, le=200), offset: int = Query(0, ge=0)) -> dict[str, Any]:
        rows, total = songs(req).store.list(q, limit, offset)
        return {"songs": [songs(req).public(s) for s in rows], "total": total}

    @r.get("/v1/songs/{song_id}", summary="One song: its state and progress, words, plan and score")
    async def one(req: Request, song_id: str) -> dict[str, Any]:
        return songs(req).public(song_of(req, song_id), full=True)

    @r.post("/v1/songs/{song_id}/cancel", summary="Stop making it (what is already made is kept)")
    async def cancel(req: Request, song_id: str) -> dict[str, Any]:
        return await songs(req).cancel(song_of(req, song_id))

    @r.delete("/v1/songs/{song_id}", summary="Forget a song and delete its file")
    async def delete(req: Request, song_id: str) -> dict[str, Any]:
        s = song_of(req, song_id)
        if s["state"] in ACTIVE:
            raise MusicError(409, "that song is still being made", "busy", fix="cancel it first")
        if s.get("file"):
            p = Path(s["file"]).resolve()
            if p.is_relative_to(req.app.state.settings.outputs.resolve()):
                p.unlink(missing_ok=True)
                p.with_name(p.name + ".json").unlink(missing_ok=True)
        songs(req).store.delete(song_id)
        return {"deleted": song_id}

    @r.post("/v1/songs/{song_id}/retake", status_code=202, summary="Keep the start and write the rest again, as a new song")
    async def retake(req: Request, song_id: str, body: RetakeBody) -> dict[str, Any]:
        s = song_of(req, song_id)
        if not songs(req).can_retake(s):
            raise MusicError(409, "this song's working files are gone, so it can't be continued from a point", "no_session",
                             fix="make it again, or restyle it")
        if body.from_s >= (s.get("audio_s") or 0):
            raise MusicError(422, f"from_s must be before the end ({s.get('audio_s')} s)", "invalid_input")
        keep = {k: s[k] for k in ("description", "lyrics", "language", "bpm", "key", "duration_s") if s.get(k) is not None}
        return songs(req).start("retake", {**keep, **({"seed": body.seed} if body.seed is not None else {})}, title=s["title"],
                                parent={"id": song_id, "from_s": body.from_s, "session": s["session"]})

    @r.post("/v1/songs/{song_id}/restyle", status_code=202, summary="The same tune in another style, as a new song")
    async def restyle(req: Request, song_id: str, body: RestyleBody) -> dict[str, Any]:
        s, st = song_of(req, song_id), req.app.state.settings
        lyrics = body.lyrics if body.lyrics is not None else s.get("lyrics") or ""
        _fits(body.description, lyrics)
        opts = {**_options(body, "lyrics"), "lyrics": lyrics, "duration_s": round(s.get("audio_s") or s.get("duration_s") or 60)}
        read = None
        if s.get("score"):
            opts["score"] = s["score"]
        elif s.get("file") and Path(s["file"]).is_file() and st.covers_ready():
            def read() -> Any:
                return sheet.transcribe(st, Path(s["file"]))
        else:
            raise MusicError(409, "this song has no score to follow", "no_score",
                             fix="make it again with write_score, or set up covers: " + sheet.FIX)
        return songs(req).start("restyle", opts, title=body.title or f"{s['title']} (restyled)", parent={"id": song_id}, score_from=read)

    @r.post("/v1/covers", status_code=202, summary="Cover a recording: its tune in another style (non-commercial use only)")
    async def cover(req: Request, body: CoverBody) -> dict[str, Any]:
        st = req.app.state.settings
        _fits(body.description, body.lyrics)
        if not st.covers_ready():
            raise MusicError(409, "covers of recordings aren't set up", "covers_missing", fix=sheet.FIX)
        path = await recordings.resolve(st, req.app.state.hub, body.recording)
        return songs(req).start("cover", _options(body, "recording"), title=body.title or "Cover",
                                parent={"recording": body.recording}, score_from=lambda: sheet.transcribe(st, path))

    @r.post("/v1/recordings", status_code=201, summary="Send a recording to cover; kept for two days")
    async def recording(req: Request, file: UploadFile = File(description="WAV, FLAC, MP3, OGG or M4A, up to 300 MB")) -> dict[str, Any]:
        ref, path = recordings.new_file(req.app.state.settings)
        size = 0
        with path.open("wb") as f:
            while block := await file.read(1 << 20):
                size += len(block)
                if size > recordings.MAX_BYTES:
                    path.unlink(missing_ok=True)
                    raise MusicError(413, "that file is over 300 MB", "too_big")
                f.write(block)
        try:
            length = await sheet.seconds_of(path)
        except MusicError:
            path.unlink(missing_ok=True)
            raise
        return {"recording": ref, "name": file.filename, "seconds": round(length, 1)}

    @r.get("/v1/songs/{song_id}/audio", summary="The finished song", response_class=FileResponse)
    async def audio(req: Request, song_id: str, format: Literal["flac", "mp3"] = "flac", download: bool = False) -> Response:
        s = song_of(req, song_id)
        p = Path(s.get("file") or "/nonexistent")
        if not p.is_file():
            raise MusicError(404, "this song has no file yet, or it was deleted", "no_audio")
        name = f"{p.stem}.{format}"
        if format == "flac":
            return FileResponse(p, media_type="audio/flac", filename=name if download else None)
        tmp = req.app.state.settings.state / "tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=tmp, suffix=".mp3", delete=False) as t:
            out = Path(t.name)
        if not await ffmpeg("-i", str(p), "-map_metadata", "0", "-b:a", "256k", str(out)):
            out.unlink(missing_ok=True)
            raise MusicError(409, "MP3 needs ffmpeg", "ffmpeg_missing", fix="install ffmpeg, or download the FLAC")
        return FileResponse(out, media_type="audio/mpeg", filename=name if download else None, background=BackgroundTask(out.unlink, missing_ok=True))

    @r.get("/v1/songs/{song_id}/pcm", summary="The sound so far (s16le, 48 kHz stereo) after `offset` bytes; X-Done: 1 at the end")
    async def pcm(req: Request, song_id: str, offset: int = Query(0, ge=0), wait: float = Query(5, ge=0, le=20)) -> Response:
        song_of(req, song_id)
        live = songs(req).live.get(song_id)
        data, done = b"", live is None
        if live:
            end = asyncio.get_running_loop().time() + wait
            while len(live.pcm) <= offset and song_id in songs(req).live and (left := end - asyncio.get_running_loop().time()) > 0:
                try:
                    await asyncio.wait_for(live.changed.wait(), left)
                except TimeoutError:
                    break
            data = bytes(live.pcm[offset:offset + CHUNK])
            done = song_id not in songs(req).live and offset + len(data) >= len(live.pcm)
        return Response(data, media_type="application/octet-stream", headers={"X-Done": "1" if done else "0", "X-Sample-Rate": str(SAMPLE_RATE),
                                                                              "X-Channels": "2", "Cache-Control": "no-store"})

    return r
