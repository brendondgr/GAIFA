"""The hub's desktop notifier (plan desktop-notifications 1.1–1.2): decides whether a chat's event or a mod's alert
becomes a notification on this computer, and sends it with GAIFA's logo, a quiet sound and an Open action.

Off on test instances: a hub started with `--dev` or `--demo-mods`, or with `GAIFA_DESKTOP=off` (the test suite).
A chat that is open in a focused GAIFA page on this machine doesn't notify (`Presence`) unless `when_watching`.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any

from utils.desktop.backend import Backend, Note, Sent, detect, escape
from utils.desktop.sound import Player

log = logging.getLogger("gaifa.desktop")
PRESENCE_TTL_S = 90.0
HEADLINES = {"needs_you": "Needs your approval", "question": "Has a question for you", "failed": "Stopped with an error",
             "finished": "Finished"}
LOCAL = {"127.0.0.1", "::1", "localhost"}


class Presence:
    """What GAIFA pages on this machine show: `{client: (ts, visible, focused, threads)}`, kept PRESENCE_TTL_S."""

    def __init__(self, clock: Any = time.time) -> None:
        self.clock = clock
        self.pages: dict[str, tuple[float, bool, bool, frozenset[str]]] = {}

    def update(self, client: str, visible: bool, focused: bool, threads: list[str], host: str | None) -> bool:
        if (host or "") not in LOCAL:
            return False                # a page on another device: you aren't at this computer
        self.pages[client] = (self.clock(), visible, focused, frozenset(threads))
        return True

    def watching(self, thread: str) -> bool:
        now = self.clock()
        for c, (ts, visible, focused, threads) in list(self.pages.items()):
            if now - ts > PRESENCE_TTL_S:
                del self.pages[c]
            elif visible and focused and thread in threads:
                return True
        return False


class Notifier:
    def __init__(self, hub: Any, backend: Backend | None = None, player: Player | None = None,
                 test_instance: bool | None = None, clock: Any = time.time) -> None:
        self.hub = hub
        self.backend = backend or detect()
        self.player = player or Player(mac=self.backend.name == "macos")
        self._test = test_instance
        self.presence = Presence(clock)
        self.ids: dict[str, int] = {}            # a key (a chat, a mod's alert) → the server's id, to replace it
        self.tasks: set[asyncio.Task[Any]] = set()
        self.sent_count = 0
        self.last: dict[str, Any] | None = None

    # ---- whether -----------------------------------------------------------------------------

    @property
    def cfg(self) -> Any:
        return self.hub.config.desktop

    def test_instance(self) -> bool:
        if self._test is not None:
            return self._test
        o = self.hub.options
        return bool(o.dev or o.demo_mods or os.environ.get("GAIFA_DESKTOP", "").lower() in ("off", "0", "false"))

    def off_reason(self) -> str | None:
        if not self.cfg.enabled:
            return "turned off in Settings"
        if self.test_instance():
            return "a test instance of GAIFA (--dev, --demo-mods or GAIFA_DESKTOP=off)"
        if self.backend.name == "none":
            return getattr(self.backend, "why", "no notification tool")
        return None

    def chat_wanted(self, ev: dict[str, Any]) -> str | None:
        """Why this chat event isn't shown, or None when it is."""
        cfg, kind = self.cfg, ev.get("kind")
        if kind in ("needs_you", "question") and not cfg.chats:
            return "chats that need you: off"
        if kind == "failed" and not cfg.failed:
            return "failed chats: off"
        if kind == "finished":
            if cfg.finished == "off":
                return "finished chats: off"
            if cfg.finished == "long" and not ev.get("scheduled") and float(ev.get("seconds_taken") or 0) < cfg.finished_after_s:
                return f"a turn shorter than {cfg.finished_after_s} s"
        if not cfg.when_watching and self.presence.watching(str(ev.get("thread"))):
            return "you're looking at this chat"
        return None

    # ---- what --------------------------------------------------------------------------------

    def icon(self) -> str | None:
        p = self.hub.paths.root / "web" / "favicon.svg"
        return str(p) if p.is_file() else None

    def url(self, route: str | None) -> str:
        return f"http://127.0.0.1:{self.hub.port}/{route or ''}"

    async def chat(self, ev: dict[str, Any]) -> dict[str, Any]:
        why = self.off_reason() or self.chat_wanted(ev)
        if why:
            return {"sent": False, "why": why}
        title = (ev.get("title") or "").strip() or "A chat"
        head = HEADLINES.get(ev.get("kind") or "", "")
        if ev.get("scheduled"):
            head = {"finished": "Scheduled task finished", "failed": "Scheduled task failed"}.get(ev["kind"], head)
        reason = (ev.get("reason") or "").strip()
        body = f"<b>{escape(head)}</b>" + (f"\n{escape(reason[:400])}" if reason else "")
        route = "#/chat/" + str(ev.get("thread"))
        await self.send(Note(title=title[:120], body=body, icon=self.icon(), seconds=self.cfg.seconds,
                             actions=[("default", "Open"), ("open", "Open chat")]), key="chat:" + str(ev.get("thread")), route=route)
        return {"sent": True, "why": None}

    async def alert(self, n: dict[str, Any], mod_name: str | None = None) -> dict[str, Any]:
        """A mod's `/api/notify` toast (a calendar reminder) on the desktop too."""
        why = self.off_reason() or (None if self.cfg.mod_alerts else "alerts from mods: off")
        if why:
            return {"sent": False, "why": why}
        body = escape(n.get("body") or "")
        if mod_name:
            body = (body + "\n" if body else "") + f"<i>{escape(mod_name)}</i>"
        key = f"mod:{n.get('service')}:{n.get('key') or n.get('id')}"
        await self.send(Note(title=str(n.get("title") or "")[:120], body=body, icon=self.icon(), seconds=self.cfg.seconds,
                             urgency="critical" if n.get("level") == "warn" else "normal",
                             actions=[("default", "Open"), ("open", "Open")]), key=key, route=n.get("route"))
        return {"sent": True, "why": None}

    async def test(self) -> dict[str, Any]:
        why = self.off_reason()
        if why:
            return {"sent": False, "why": why}
        await self.send(Note(title="GAIFA notifications work", icon=self.icon(), seconds=self.cfg.seconds,
                             body="<b>A test</b>\nThis is how a chat that needs you will look and sound.",
                             actions=[("default", "Open")]), key="test", route="#/settings/general")
        return {"sent": True, "why": None}

    # ---- how ---------------------------------------------------------------------------------

    async def send(self, note: Note, key: str | None = None, route: str | None = None, wait: bool = False) -> None:
        """Shows `note` (replacing the last one with the same key) and plays the sound; a click on an action opens
        `route`. Returns once the server has it; the wait for a click runs in a task (`wait`: in this call)."""
        if key and key in self.ids:
            note.replace_id = self.ids[key]
        shown = asyncio.Event()

        def on_id(i: int) -> None:
            if key:
                self.ids[key] = i
            shown.set()

        async def run() -> None:
            try:
                sent: Sent = await self.backend.send(note, on_id)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001: a notification never breaks the hub
                log.exception("desktop notification")
                return
            finally:
                shown.set()
            if key and sent.id and self.ids.get(key) == sent.id and sent.action is None:
                self.ids.pop(key, None)          # closed: the next one about it is a new one
            if sent.action in ("default", "open") and route is not None:
                await self.open(route)

        self.sent_count += 1
        self.last = {"title": note.title, "ts": time.time(), "key": key}
        sound = self.cfg.sound
        if sound != "off":
            self._spawn(self.player.play(sound))
        task = self._spawn(run())
        if wait:
            await task
        else:
            try:
                await asyncio.wait_for(shown.wait(), 5)
            except TimeoutError:
                pass

    async def open(self, route: str) -> None:
        from utils.cli_platform import open_url

        await asyncio.to_thread(open_url, self.url(route))

    def _spawn(self, coro: Any) -> asyncio.Task[Any]:
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)
        return t

    async def status(self) -> dict[str, Any]:
        ok, server = await self.backend.available() if self.backend.name != "none" else (False, self.off_reason() or "")
        return {"backend": self.backend.name, "server": server if ok else None, "available": ok,
                "problem": None if ok else server, "off": self.off_reason(), "sound_player": self.player.describe(),
                "actions": self.backend.actions, "sent": self.sent_count, "last": self.last}

    async def close(self) -> None:
        for t in list(self.tasks):
            t.cancel()
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)
