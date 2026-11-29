"""The hub's desktop notifier (plan desktop-notifications 1.1–1.2): decides whether a chat's event or a mod's alert
becomes a notification on this computer, and sends it with GAIFA's logo, a quiet sound and an Open action.

Off on test instances: a hub started with `--dev` or `--demo-mods`, or with `GAIFA_DESKTOP=off` (the test suite).
A chat that is open in a focused GAIFA page on this machine doesn't notify (`Presence`) unless `when_watching`.

How a note is shown (plan desktop-notifications 5): through GAIFA's open tab when one on this machine may show
notifications (a `desktop_note` event; the browser brings that tab forward on a click and the tab goes to the route);
else by `waiter.py` in a transient systemd unit (the click still works after a hub restart); else in this process.
A click on the last two opens the route with `session.open_url` in the desktop session, with the click's
activation token so the browser comes to the front.
"""

from __future__ import annotations

import asyncio
import html
import logging
import os
import re
import secrets
import sys
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

from utils.desktop import session
from utils.desktop.backend import Backend, Note, Sent, detect, escape
from utils.desktop.sound import Player

log = logging.getLogger("gaifa.desktop")
PRESENCE_TTL_S = 90.0
HEADLINES = {"needs_you": "Needs your approval", "question": "Has a question for you", "failed": "Stopped with an error",
             "finished": "Finished"}
LOCAL = {"127.0.0.1", "::1", "localhost"}
OPEN_ACTIONS = ("default", "open")
NOTES_KEPT = 500
PAGE_WAIT_S = 2.0
WAITER = Path(__file__).with_name("waiter.py")
ROUTE = re.compile(r"^#/[^\s]{0,300}$")


def plain(body: str) -> str:
    """Body markup → text, for the browser's notifications."""
    return html.unescape(re.sub(r"<[^>]+>", "", body))


class Presence:
    """What GAIFA pages on this machine show: `{client: (ts, visible, focused, threads, can_notify)}`, kept PRESENCE_TTL_S."""

    def __init__(self, clock: Any = time.time) -> None:
        self.clock = clock
        self.pages: dict[str, tuple[float, bool, bool, frozenset[str], bool]] = {}

    def update(self, client: str, visible: bool, focused: bool, threads: list[str], host: str | None, can_notify: bool = False) -> bool:
        if (host or "") not in LOCAL:
            return False                # a page on another device: you aren't at this computer
        self.pages[client] = (self.clock(), visible, focused, frozenset(threads), can_notify)
        return True

    def fresh(self) -> dict[str, tuple[float, bool, bool, frozenset[str], bool]]:
        now = self.clock()
        for c, page in list(self.pages.items()):
            if now - page[0] > PRESENCE_TTL_S:
                del self.pages[c]
        return self.pages

    def watching(self, thread: str) -> bool:
        return any(visible and focused and thread in threads for _, visible, focused, threads, _ in self.fresh().values())

    def notifier_page(self) -> str | None:
        """The open GAIFA tab that may show notifications (the browser allowed it), the most recently heard first."""
        pages = [(ts, c) for c, (ts, _, _, _, can) in self.fresh().items() if can]
        return max(pages)[1] if pages else None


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
        self.notes: OrderedDict[str, dict[str, Any]] = OrderedDict()   # ref → {key, route, shown}: notes waiting on a click
        self.last_open: dict[str, Any] | None = None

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

    async def send(self, note: Note, key: str | None = None, route: str | None = None, wait: bool = False) -> str:
        """Shows `note` (replacing the last one with the same key) and plays the sound; a click opens `route`. Returns how
        it went out (`page`, `unit`, `process`) once it is on screen; the wait for a click never blocks the caller."""
        if key and key in self.ids:
            note.replace_id = self.ids[key]
        ref = secrets.token_hex(6)
        shown = asyncio.Event()
        self.notes[ref] = {"key": key, "route": route, "shown": shown, "ts": time.time()}
        while len(self.notes) > NOTES_KEPT:
            self.notes.popitem(last=False)
        self.sent_count += 1
        self.last = {"title": note.title, "ts": time.time(), "key": key}
        if self.cfg.sound != "off":
            self._spawn(self.player.play(self.cfg.sound))
        page = self.presence.notifier_page() if route is not None and self.hub_bus() is not None else None
        if page:
            self.hub_bus().publish({"type": "desktop_note", "ref": ref, "client": page, "title": note.title, "body": plain(note.body),
                                    "route": route, "tag": key or ref, "sticky": note.seconds == 0, "seconds": note.seconds})
            if await self._shown(shown, PAGE_WAIT_S):
                return self._went("page")
        cmd = self.unit_command(note, ref, route)
        if cmd:
            ok, why = await self.backend.spawn(cmd)
            if ok:
                await self._shown(shown, 5)
                return self._went("unit")
            log.warning("systemd-run didn't start the notification's unit: %s", why)
        return await self._in_process(note, key, route, shown, ref, wait)

    def hub_bus(self) -> Any:
        return getattr(self.hub, "bus", None)

    def unit_command(self, note: Note, ref: str, route: str | None) -> list[str] | None:
        detached = getattr(self.backend, "detached", None)
        if detached is None or sys.platform == "darwin":
            return None
        return detached(note, ref, f"http://127.0.0.1:{self.hub.port}", route, sys.executable, str(WAITER))

    def _went(self, how: str) -> str:
        if self.last is not None:
            self.last["via"] = how
        return how

    async def _shown(self, ev: asyncio.Event, timeout: float) -> bool:
        try:
            await asyncio.wait_for(ev.wait(), timeout)
            return True
        except TimeoutError:
            return False

    async def _in_process(self, note: Note, key: str | None, route: str | None, shown: asyncio.Event, ref: str, wait: bool) -> str:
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
            await self.note_event(ref, "closed", sent.id, sent.action, None, None)

        task = self._spawn(run())
        if wait:
            await task
        else:
            await self._shown(shown, 5)
        return self._went("process")

    async def note_event(self, ref: str, event: str, nid: int | None = None, action: str | None = None,
                         token: str | None = None, route: str | None = None) -> bool:
        """What became of a note: `shown` (its id, from the waiter or the page) or `closed` (the action chosen, the
        click's activation token). A click on Open opens its route; a hub restarted since takes the route sent along."""
        n = self.notes.get(ref)
        key = n["key"] if n else None
        if event == "shown":
            if n is None:
                return False
            if key and nid:
                self.ids[key] = nid
            log.info("notification %s (%s) shown", nid, key or ref)
            n["shown"].set()
            return True
        self.notes.pop(ref, None)
        log.info("notification %s (%s) closed: %s", nid, key or ref, action or "no action (closed or timed out)")
        if key and nid and self.ids.get(key) == nid:
            self.ids.pop(key, None)              # closed: the next one about it is a new one
        target = (n or {}).get("route") or route
        if action in OPEN_ACTIONS and target and ROUTE.match(target):
            await self.open(target, token)
        return True

    async def open(self, route: str, token: str | None = None) -> bool:
        """The page in the desktop session's browser, brought to the front with the click's activation token."""
        url = self.url(route)
        ok, how = await asyncio.to_thread(session.open_url, url, token)
        self.last_open = {"route": route, "ts": time.time(), "ok": ok, "how": how, "token": bool(token)}
        if not ok:
            log.warning("couldn't open %s: %s", url, how)
        return ok

    def _spawn(self, coro: Any) -> asyncio.Task[Any]:
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)
        return t

    async def status(self) -> dict[str, Any]:
        ok, server = await self.backend.available() if self.backend.name != "none" else (False, self.off_reason() or "")
        return {"backend": self.backend.name, "server": server if ok else None, "available": ok,
                "problem": None if ok else server, "off": self.off_reason(), "sound_player": self.player.describe(),
                "actions": self.backend.actions, "sent": self.sent_count, "last": self.last, "last_open": self.last_open,
                "tab": self.presence.notifier_page() is not None,
                "survives_restart": bool(getattr(self.backend, "systemd_run", None)) and sys.platform != "darwin"}

    async def close(self) -> None:
        for t in list(self.tasks):
            t.cancel()
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)
