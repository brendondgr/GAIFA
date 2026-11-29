"""The day's list when the computer starts (plan desktop-notifications 3.1).

The first time the hub runs in a boot (`/proc/sys/kernel/random/boot_id`, kept in `data/state/desktop/startup.json`),
once the desktop's notification server and the calendar mod answer, one notification lists every item of the day:
reminders that fired and are still unread, today's events (all-day first), to-dos and reminders due today, overdue
to-dos and open to-dos with no date. It is critical and has no timeout, so it stays until it is closed. A `gaifa
restart` in the same boot shows nothing; `POST /api/desktop/startup` shows it now.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Any

import httpx

from utils.desktop.backend import Note, escape
from utils.paths import write_atomic

log = logging.getLogger("gaifa.desktop")
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
UNDATED_MAX = 10


def boot_id(path: Path = BOOT_ID) -> str | None:
    try:
        return path.read_text().strip() or None
    except OSError:
        return None


def _hm(iso: str | None) -> str:
    return iso[11:16] if iso and len(iso) >= 16 else ""


def _day(iso: str | None) -> str:
    return iso[:10] if iso else ""


def build(agenda: dict[str, Any], alerts: list[dict[str, Any]]) -> tuple[str, str, int]:
    """(title, body markup, number of items) for the day in `agenda` (GET /v1/agenda) and `alerts` (GET /v1/alerts)."""
    today = _day(agenda.get("from"))
    items = agenda.get("items") or []
    events = [i for i in items if i.get("kind") == "event"]
    events.sort(key=lambda e: (not e.get("all_day"), e.get("start") or ""))
    todos = [i for i in items if i.get("kind") == "todo" and not i.get("done")]
    todos.sort(key=lambda t: t.get("due") or "")
    overdue = agenda.get("overdue_todos") or []
    undated = agenda.get("undated_todos") or []
    unread = [a for a in alerts if a.get("state") == "unread"]
    sections: list[tuple[str, list[str]]] = []
    if unread:
        sections.append(("Reminders waiting", [f"{escape(a.get('title') or '')}" + (f" · {escape(a['body'])}" if a.get("body") else "")
                                               for a in unread]))
    if events:
        sections.append(("Today", [("All day" if e.get("all_day") else f"{_hm(e.get('start'))}–{_hm(e.get('end'))}")
                                   + f"  {escape(e.get('title') or '')}" + (f" · {escape(e['location'])}" if e.get("location") else "")
                                   for e in events]))
    if todos:
        sections.append(("To-dos and reminders due today", [(f"{_hm(t.get('due'))}  " if _hm(t.get("due")) else "")
                                                            + escape(t.get("title") or "") for t in todos]))
    if overdue:
        sections.append(("Overdue", [escape(t.get("title") or "") + (f" · due {_day(t.get('due'))}" if t.get("due") else "")
                                     for t in overdue]))
    if undated:
        more = len(undated) - UNDATED_MAX
        sections.append(("Open to-dos", [escape(t.get("title") or "") for t in undated[:UNDATED_MAX]]
                         + ([f"and {more} more"] if more > 0 else [])))
    count = len(unread) + len(events) + len(todos) + len(overdue) + len(undated)
    body = "\n\n".join(f"<b>{h}</b>\n" + "\n".join("• " + line for line in lines) for h, lines in sections)
    parts = [f"{len(events)} event{'s' if len(events) != 1 else ''}"] if events else []
    if todos or overdue:
        parts.append(f"{len(todos) + len(overdue)} to-do{'s' if len(todos) + len(overdue) != 1 else ''}")
    if unread:
        parts.append(f"{len(unread)} reminder{'s' if len(unread) != 1 else ''}")
    title = f"Your day ({today})" + (": " + ", ".join(parts) if parts else "")
    return title, body, count


class Startup:
    def __init__(self, hub: Any, notifier: Any, fetch: Any = None, boot: Any = boot_id,
                 server_wait_s: float = 600, calendar_wait_s: float = 300, poll_s: float = 5) -> None:
        self.hub, self.notifier = hub, notifier
        self.fetch = fetch or self._fetch
        self.boot = boot
        self.server_wait_s, self.calendar_wait_s, self.poll_s = server_wait_s, calendar_wait_s, poll_s
        self.file = hub.paths.state / "desktop" / "startup.json"
        self.task: asyncio.Task[Any] | None = None

    def last(self) -> dict[str, Any] | None:
        try:
            return json.loads(self.file.read_text())
        except (OSError, ValueError):
            return None

    def _keep(self, boot: str | None, shown: bool, count: int) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(self.file, json.dumps({"boot": boot, "ts": time.time(), "shown": shown, "items": count,
                                            "id": self.notifier.ids.get("startup")}) + "\n")

    def _keep_id(self) -> None:
        """The list's notification id, so a hub restarted in this boot replaces it instead of adding a second (5.4)."""
        cur = self.last() or {"boot": self.boot(), "ts": time.time(), "shown": True, "items": 0}
        cur["id"] = self.notifier.ids.get("startup")
        self.file.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(self.file, json.dumps(cur) + "\n")

    def start(self) -> None:
        self.task = asyncio.create_task(self.run())

    async def close(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def run(self) -> dict[str, Any]:
        """At the hub's start: the list, once per boot."""
        if not self.hub.config.desktop.startup or self.notifier.off_reason():
            return {"sent": False, "why": "off"}
        boot = self.boot()
        if boot is not None and (self.last() or {}).get("boot") == boot:
            return {"sent": False, "why": "already shown this boot"}
        try:
            if not await self._wait_server():
                return {"sent": False, "why": "no notification server"}
            out = await self.show(force=False)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001: never breaks the hub
            log.exception("the startup list")
            return {"sent": False, "why": "error"}
        if out.get("why") != "the calendar didn't answer":      # tried again at the next hub start otherwise
            self._keep(boot, out["sent"], out.get("items", 0))
        return out

    async def _wait_server(self) -> bool:
        deadline = time.monotonic() + self.server_wait_s
        while True:
            ok, _ = await self.notifier.backend.available()
            if ok:
                return True
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(self.poll_s)

    async def _items(self, wait: bool) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
        deadline = time.monotonic() + (self.calendar_wait_s if wait else 0)
        while True:
            got = await self.fetch()
            if got is not None or time.monotonic() >= deadline:
                return got
            await asyncio.sleep(self.poll_s)

    async def _fetch(self) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
        """The calendar mod through the hub's own proxy (which starts a mod set to start on use)."""
        base = f"http://127.0.0.1:{self.hub.port}/api/s/calendar"
        try:
            async with httpx.AsyncClient(timeout=30, trust_env=False) as c:
                a = await c.get(base + "/v1/agenda", params={"day": "today", "todos": "true"})
                b = await c.get(base + "/v1/alerts")
            if a.status_code != 200:
                return None
            return a.json(), (b.json().get("alerts") or []) if b.status_code == 200 else []
        except (httpx.HTTPError, ValueError):
            return None

    def has_calendar(self) -> bool:
        mgr = self.hub.services
        return mgr is not None and any(s.id == "calendar" for s in mgr.list())

    async def show(self, force: bool = True) -> dict[str, Any]:
        why = self.notifier.off_reason()
        if why:
            return {"sent": False, "why": why}
        if not self.has_calendar():
            return {"sent": False, "why": "the calendar mod isn't installed"}
        got = await self._items(wait=not force)
        if got is None:
            return {"sent": False, "why": "the calendar didn't answer"}
        title, body, count = build(*got)
        if not count:
            if not force:
                return {"sent": False, "why": "nothing on today", "items": 0}
            body = "Nothing on your calendar today, and no open to-dos."
        last = self.last() or {}
        if "startup" not in self.notifier.ids and last.get("id") and last.get("boot") == self.boot():
            self.notifier.ids["startup"] = int(last["id"])          # still on screen from before a hub restart: replace it
        await self.notifier.send(Note(title=title, body=body, icon=self.notifier.icon(), seconds=0, urgency="critical",
                                      actions=[("default", "Open calendar"), ("open", "Open calendar"), ("dismiss", "Dismiss")]),
                                 key="startup", route="#/calendar")
        if force:
            self._keep_id()
        return {"sent": True, "why": None, "items": count}
