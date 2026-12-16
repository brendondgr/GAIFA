"""Every song this mod made or was asked for: one JSON file each in data/state/music/songs/, read at start."""

from __future__ import annotations

import json
import logging
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)
ACTIVE = ("queued", "running")


def new_id() -> str:
    return "m_" + uuid.uuid4().hex[:10]


class Store:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.songs: dict[str, dict[str, Any]] = {}

    def open(self) -> None:
        """Read them all; a song that was being made when the mod stopped is marked as interrupted."""
        self.folder.mkdir(parents=True, exist_ok=True)
        for p in self.folder.glob("m_*.json"):
            try:
                song = json.loads(p.read_text())
                self.songs[song["id"]] = song
            except (OSError, ValueError, KeyError, TypeError) as e:
                log.warning("skipping %s: %s", p.name, e)
                continue
            if song.get("state") in ACTIVE:
                song.update(state="failed", error="Music stopped while this song was being made", finished=time.time())
                self.save(song)

    def save(self, song: dict[str, Any]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        p = self.folder / f"{song['id']}.json"
        part = p.with_suffix(".part")
        part.write_text(json.dumps(song, ensure_ascii=False))
        part.replace(p)
        self.songs[song["id"]] = song

    def get(self, sid: str) -> dict[str, Any] | None:
        return self.songs.get(sid)

    def delete(self, sid: str) -> None:
        self.songs.pop(sid, None)
        (self.folder / f"{sid}.json").unlink(missing_ok=True)

    def list(self, q: str = "", limit: int = 50, offset: int = 0) -> tuple[list[dict[str, Any]], int]:
        words = q.lower().split()
        hits = [s for s in self.songs.values()
                if all(w in f"{s.get('title', '')} {s.get('description', '')} {s.get('lyrics', '')}".lower() for w in words)]
        hits.sort(key=lambda s: s.get("created", 0), reverse=True)
        return hits[offset:offset + limit], len(hits)


def prune_sessions(sessions: Path, keep_gb: float, protect: set[str] = frozenset()) -> list[str]:
    """Remove the engine's oldest song folders beyond `keep_gb` (a retake needs one; the FLAC in Outputs doesn't).
    Only called while the engine is stopped. Returns the ids removed."""
    if not sessions.is_dir():
        return []
    rows = []
    for d in sessions.iterdir():
        if d.is_dir() and not d.is_symlink() and len(d.name) == 32 and all(c in "0123456789abcdef" for c in d.name):
            try:
                rows.append((d.stat().st_mtime, sum(f.stat().st_size for f in d.rglob("*") if f.is_file()), d))
            except OSError:
                continue
    rows.sort(reverse=True, key=lambda r: r[0])
    used, gone = 0, []
    for _, size, d in rows:
        used += size
        if used > keep_gb * 1e9 and d.name not in protect:
            shutil.rmtree(d, ignore_errors=True)
            gone.append(d.name)
            used -= size
    return gone
