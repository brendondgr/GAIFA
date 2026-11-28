"""The notification sound (plan desktop-notifications 1.1): a short sound from the freedesktop sound theme, played by
the hub (the same on every desktop; the server is told not to play its own). Never blocks the caller."""

from __future__ import annotations

import asyncio
import logging
import shutil
from pathlib import Path
from typing import Any

log = logging.getLogger("gaifa.desktop")
SOUNDS = ("message-new-instant", "message", "bell", "complete", "dialog-information")
THEME_DIRS = (Path("/usr/share/sounds/freedesktop/stereo"), Path("/usr/local/share/sounds/freedesktop/stereo"))
MAC_SOUNDS = {"message-new-instant": "Glass", "message": "Tink", "bell": "Ping", "complete": "Hero", "dialog-information": "Pop"}


class Player:
    def __init__(self, which: Any = shutil.which, dirs: tuple[Path, ...] = THEME_DIRS, mac: bool = False) -> None:
        self.which, self.dirs, self.mac = which, dirs, mac

    def file(self, name: str) -> Path | None:
        for d in self.dirs:
            for ext in (".oga", ".ogg", ".wav"):
                if (d / f"{name}{ext}").is_file():
                    return d / f"{name}{ext}"
        return None

    def command(self, name: str) -> list[str] | None:
        """The command that plays `name`, or None (no player, or no such sound here)."""
        if name not in SOUNDS:
            return None
        if self.mac:
            f = Path(f"/System/Library/Sounds/{MAC_SOUNDS[name]}.aiff")
            return ["afplay", str(f)] if self.which("afplay") else None
        f = self.file(name)
        for tool in ("pw-play", "paplay"):
            if f and self.which(tool):
                return [tool, str(f)]
        if self.which("canberra-gtk-play"):
            return ["canberra-gtk-play", "-i", name]
        return None

    def describe(self) -> str | None:
        cmd = self.command("message-new-instant")
        return cmd[0] if cmd else None

    async def play(self, name: str) -> bool:
        cmd = self.command(name) if name != "off" else None
        if not cmd:
            return False
        try:
            p = await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.DEVNULL,
                                                     stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            await asyncio.wait_for(p.wait(), 10)
            return p.returncode == 0
        except (OSError, TimeoutError) as e:
            log.warning("couldn't play %s: %s", name, e)
            return False
