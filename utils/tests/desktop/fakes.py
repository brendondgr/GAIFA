"""A fake desktop for the notifier's tests: what would have been shown and played, never the real desktop."""

from __future__ import annotations

import asyncio
from typing import Any

from utils.desktop.backend import Backend, Note, Sent


class FakeBackend(Backend):
    name = "freedesktop"
    actions = True

    def __init__(self, answer: str | None = None, up: bool = True) -> None:
        self.notes: list[Note] = []
        self.answer, self.up, self.next_id = answer, up, 100
        self.hold: asyncio.Event | None = None      # set: each note stays "on screen" until it is set

    async def available(self) -> tuple[bool, str]:
        return (True, "Fake 1.0") if self.up else (False, "no server")

    async def send(self, note: Note, on_id: Any = None) -> Sent:
        self.notes.append(note)
        self.next_id += 1
        nid = note.replace_id or self.next_id
        if on_id:
            on_id(nid)
        await asyncio.sleep(0)
        if self.hold is not None:
            await self.hold.wait()
        return Sent(nid, self.answer)


class FakePlayer:
    def __init__(self) -> None:
        self.played: list[str] = []

    def describe(self) -> str:
        return "pw-play"

    async def play(self, name: str) -> bool:
        self.played.append(name)
        return True
