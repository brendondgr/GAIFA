"""GAIFA over HTTP (the only way a mod talks to the hub): tools, calls, approvals, outputs,
skills and the event stream."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import quote

import httpx

log = logging.getLogger("agent.hub")
RETRY_S = 30.0          # how long a call waits out a hub that is restarting
RETRY_FIRST_S = 0.5


class HubAPI:
    def __init__(self, url: str) -> None:
        self.url = url.rstrip("/")
        self.client = httpx.AsyncClient(base_url=self.url, trust_env=False, timeout=httpx.Timeout(120, connect=5))
        self._index: tuple[float, list[dict[str, Any]]] = (0.0, [])
        self._full: dict[str, tuple[float, dict[str, Any]]] = {}

    async def close(self) -> None:
        await self.client.aclose()

    async def _json(self, method: str, path: str, **kw: Any) -> Any:
        r = await self._request(method, path, **kw)
        if r.status_code >= 400:
            try:
                body = r.json()
            except ValueError:
                body = {"detail": r.text[:300]}
            raise HubCallError(r.status_code, body.get("code") or "hub_error", body.get("detail") or str(body), body.get("data"))
        return r.json() if r.content else None

    async def _request(self, method: str, path: str, **kw: Any) -> httpx.Response:
        """One request, waiting out a hub restart: a connection that couldn't be made never reached
        the hub, so it is retried for up to RETRY_S whatever the method; a connection dropped after
        sending is retried only for GET (a POST may have run)."""
        deadline, delay = time.monotonic() + RETRY_S, RETRY_FIRST_S
        while True:
            try:
                return await self.client.request(method, path, **kw)
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.RemoteProtocolError, httpx.ReadError) as e:
                sent = not isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout))
                if (sent and method != "GET") or time.monotonic() + delay > deadline:
                    raise
                log.warning("hub unreachable (%s %s: %s); retrying in %.1f s", method, path, type(e).__name__, delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 4.0)

    # ---- tools -------------------------------------------------------------------------------

    async def index(self, max_age: float = 10) -> list[dict[str, Any]]:
        ts, cached = self._index
        if cached and time.time() - ts < max_age:
            return cached
        data = await self._json("GET", "/api/tools/index")
        self._index = (time.time(), data)
        return data

    async def tools(self, names: list[str]) -> list[dict[str, Any]]:
        """Full schemas, cached for 30 s each."""
        now = time.time()
        want = [n for n in names if n not in self._full or now - self._full[n][0] > 30]
        if want:
            try:
                for t in await self._json("GET", "/api/tools", params={"names": ",".join(want), "view": "model"}):
                    self._full[t["name"]] = (now, t)
            except HubCallError as e:
                if e.code != "unknown_tool":
                    raise
                for n in want:   # one at a time, skipping the unknown ones
                    try:
                        for t in await self._json("GET", "/api/tools", params={"names": n, "view": "model"}):
                            self._full[t["name"]] = (now, t)
                    except HubCallError:
                        self._full.pop(n, None)
        return [self._full[n][1] for n in names if n in self._full]

    async def search(self, q: str) -> list[dict[str, Any]]:
        return await self._json("GET", "/api/tools", params={"q": q, "view": "model"})

    async def call(self, name: str, arguments: dict[str, Any], origin: dict[str, Any], mode: str, wait: float = 20) -> dict[str, Any]:
        try:
            return await self._json("POST", f"/api/tools/{name}/call", params={"wait": wait},
                                    json={"arguments": arguments, "origin": origin, "mode": mode})
        except HubCallError as e:
            return {"status": "error", "tool": name, "error": {"code": e.code, "detail": e.detail}}

    async def call_status(self, call_id: str, wait: float = 20, changed: bool = False) -> dict[str, Any]:
        params: dict[str, Any] = {"wait": wait}
        if changed:
            params["changed"] = "true"      # plan 44.2: answer at the next progress, for live cards
        return await self._json("GET", f"/api/tools/calls/{call_id}", params=params)

    async def cancel_call(self, call_id: str) -> dict[str, Any]:
        return await self._json("POST", f"/api/tools/calls/{call_id}/cancel")

    async def call_result(self, call_id: str, offset: int, limit: int) -> dict[str, Any]:
        return await self._json("GET", f"/api/tools/calls/{call_id}/result", params={"offset": offset, "limit": limit})

    async def desktop(self, event: dict[str, Any]) -> dict[str, Any] | None:
        """A chat needs you, failed or finished: the hub may show it on the desktop (plan desktop-notifications 2.1).
        One short try: a hub that is down or older (404) just doesn't notify."""
        try:
            r = await self.client.post("/api/desktop/chat", json=event, timeout=5)
        except httpx.HTTPError:
            return None
        return r.json() if r.status_code == 200 else None

    async def approval(self, aid: str) -> dict[str, Any]:
        return await self._json("GET", f"/api/approvals/{aid}")

    async def decide(self, aid: str, approve: bool, arguments: dict[str, Any] | None, reason: str | None,
                     remember: str = "once", confirm: bool = False) -> dict[str, Any]:
        return await self._json("POST", f"/api/approvals/{aid}", params={"wait": 0},
                                json={"approve": approve, "arguments": arguments, "reason": reason, "remember": remember, "confirm": confirm})

    async def add_grant(self, tid: str, tool: str, kind: str | None = None, key: str | None = None,
                        note: str = "") -> dict[str, Any]:
        """A grant for this chat ahead of any call (a scheduled run's pre-allows, plan scheduled-tasks 2.2)."""
        body = {"tool": tool, "thread": tid, "note": note, **({"kind": kind} if kind else {}), **({"key": key} if key else {})}
        return await self._json("POST", "/api/grants", json=body)

    async def judge_status(self) -> dict[str, Any]:
        """Whether the Auto judge's model answers (`GET /api/judge/status`)."""
        return await self._json("GET", "/api/judge/status")

    async def end_grants(self, tid: str) -> None:
        """A deleted chat's "allow in this chat" grants end with it (plan 25.2); best effort."""
        try:
            await self._json("DELETE", "/api/grants", params={"thread": tid})
        except Exception:  # noqa: BLE001: the chat is gone either way; a stale thread grant matches nothing
            log.warning("ending the grants of thread %s", tid)

    async def chat_folders(self, tid: str, environment: str | dict[str, Any] | None) -> dict[str, Any]:
        """The workspace folders this chat can use (plan 34): its environment's and those the user allowed in it
        (folder grants), as the workspace mod resolves them for the chat's calls: `{folders, environment}`."""
        return await self._json("GET", "/api/s/workspace/v1/folders", headers=await self._chat_origin(tid, environment))

    async def calendar_next(self, item: str, after: str) -> dict[str, Any]:
        """A calendar item's next occurrence starting at or after `after` (calendar 6.2): `{next, rev}`; 404 when gone."""
        return await self._json("GET", f"/api/s/calendar/v1/items/{item}/next", params={"after": after})

    async def calendar_agenda(self, day: str, project: str | None) -> dict[str, Any]:
        """Today's and tomorrow's items as text for the prompt (calendar 5.2): `{text, rev, date}` from the calendar mod."""
        return await self._json("GET", "/api/s/calendar/v1/agenda/prompt", params={"date": day, **({"project": project} if project else {})})

    async def chat_skills(self, tid: str, environment: str | dict[str, Any] | None) -> dict[str, Any]:
        """Other agents' skills and instruction files in this chat's workspace folders (skill-sources 2.2):
        `{skills, instructions}` from the workspace mod."""
        return await self._json("GET", "/api/s/workspace/v1/skills", headers=await self._chat_origin(tid, environment))

    async def chat_skill_read(self, tid: str, environment: str | dict[str, Any] | None, sid: str, raw: bool = False) -> dict[str, Any]:
        """A workspace skill (`<folder>:<skill>`; `raw`: its SKILL.md whole), one of its files (`…/<path>`) or an
        instruction file."""
        return await self._json("POST", "/api/s/workspace/v1/skills/read", json={"id": sid, **({"raw": True} if raw else {})},
                                headers=await self._chat_origin(tid, environment))

    async def _chat_origin(self, tid: str, environment: str | dict[str, Any] | None) -> dict[str, str]:
        """The origin a chat's workspace calls carry: its environment (or, for a project chat, `{environment,
        environments}` from projects/origin.py) and the folders allowed in it (folder grants; none without a chat, as
        for a new one)."""
        grants = await self._json("GET", "/api/grants", params={"thread": tid}) if tid else []
        allowed = [{"path": g["key"][len("folder:"):], "level": "read"} for g in grants or []
                   if g.get("kind") == "folder" and str(g.get("key") or "").startswith("folder:/")]
        envs = environment if isinstance(environment, dict) else {"environment": environment} if environment else {}
        origin = {"service": "agent", "thread": tid, **{k: v for k, v in envs.items() if v},
                  **({"folders": allowed} if allowed else {})}
        return {"X-GAIFA-Origin": json.dumps(origin)}

    # ---- preferences and feedback (plan 21.4) -------------------------------------------------

    async def prefs(self, **query: Any) -> list[dict[str, Any]]:
        return await self._json("GET", "/api/prefs", params={k: v for k, v in query.items() if v})

    async def create_pref(self, body: dict[str, Any]) -> dict[str, Any]:
        return await self._json("POST", "/api/prefs", json=body)

    async def delete_pref(self, pid: str) -> dict[str, Any]:
        return await self._json("DELETE", f"/api/prefs/{pid}")

    async def update_pref(self, pid: str, patch: dict[str, Any]) -> dict[str, Any]:
        return await self._json("PATCH", f"/api/prefs/{pid}", json=patch)

    async def approvals(self, state: str = "all", limit: int = 1000) -> list[dict[str, Any]]:
        return await self._json("GET", "/api/approvals", params={"state": state, "limit": limit})

    async def decide_pref(self, pid: str, approve: bool) -> dict[str, Any]:
        return await self._json("POST", f"/api/prefs/{pid}/{'approve' if approve else 'reject'}")

    async def output_feedback(self, oid: str, value: str, note: str, origin: dict[str, Any]) -> dict[str, Any]:
        return await self._json("POST", f"/api/outputs/{oid}/feedback", json={"value": value, "note": note, "origin": origin})

    async def settings(self) -> dict[str, Any]:
        return await self._json("GET", "/api/settings")

    # ---- outputs, services, skills -----------------------------------------------------------

    async def output(self, oid: str) -> dict[str, Any]:
        return await self._json("GET", f"/api/outputs/{oid}")

    async def output_bytes(self, oid: str, preview: bool = False) -> tuple[bytes, str]:
        r = await self._request("GET", f"/api/outputs/{oid}/{'preview' if preview else 'file'}")
        if r.status_code >= 400:
            raise HubCallError(r.status_code, "not_found", f"output {oid}: HTTP {r.status_code}")
        return r.content, r.headers.get("content-type", "")

    async def output_text(self, oid: str, **params: Any) -> dict[str, Any]:
        """A window of a text or document output's text (plan 24.3): offset, limit, page, pages. Screened as the hub's
        `[agent.screen]` says (a fetched page always; plan 30.8), since the model reads it."""
        q = {"screened": "true", **{k: v for k, v in params.items() if v is not None}}
        return await self._json("GET", f"/api/outputs/{oid}/text", params=q)

    async def output_page(self, oid: str, n: int, width: int = 1024) -> bytes:
        """Page n of a PDF output as a PNG."""
        r = await self._request("GET", f"/api/outputs/{oid}/page/{n}.png", params={"width": width})
        if r.status_code >= 400:
            try:
                body = r.json()
            except ValueError:
                body = {}
            raise HubCallError(r.status_code, body.get("code") or "not_found", body.get("detail") or f"page {n}: HTTP {r.status_code}")
        return r.content

    async def output_file(self, oid: str, path: str) -> tuple[bytes, str]:
        r = await self._request("GET", f"/api/outputs/{oid}/files/{path}")
        if r.status_code >= 400:
            raise HubCallError(r.status_code, "not_found", f"output {oid}/{path}: HTTP {r.status_code}")
        return r.content, r.headers.get("content-type", "")

    async def services(self) -> list[dict[str, Any]]:
        return await self._json("GET", "/api/services")

    async def memory(self) -> dict[str, Any]:
        return await self._json("GET", "/api/memory")

    async def skills(self) -> list[dict[str, Any]]:
        try:
            return await self._json("GET", "/api/skills")
        except (HubCallError, httpx.HTTPError):
            return []

    async def skill(self, mod: str, name: str) -> dict[str, Any]:
        return await self._json("GET", f"/api/skills/{mod}/{name}")

    async def skill_file(self, mod: str, name: str, path: str) -> dict[str, Any]:
        return await self._json("GET", f"/api/skills/{mod}/{name}/files/{quote(path)}")

    # ---- events ------------------------------------------------------------------------------

    async def follow_events(self, on_event: Callable[[dict[str, Any]], Awaitable[None]], stop: asyncio.Event) -> None:
        """Follow `/api/events` until `stop`, reconnecting with a back-off."""
        delay = 1.0
        while not stop.is_set():
            try:
                async with self.client.stream("GET", "/api/events", timeout=httpx.Timeout(None, connect=5)) as r:
                    delay = 1.0
                    async for line in r.aiter_lines():
                        if stop.is_set():
                            return
                        if line.startswith("data:"):
                            try:
                                ev = json.loads(line[5:].strip())
                            except ValueError:
                                continue
                            try:
                                await on_event(ev)
                            except Exception:  # noqa: BLE001
                                log.exception("hub event handler")
            except (httpx.HTTPError, OSError):
                pass
            try:
                await asyncio.wait_for(stop.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass
            delay = min(delay * 2, 30)


class HubCallError(Exception):
    def __init__(self, status: int, code: str, detail: str, data: Any = None) -> None:
        super().__init__(detail)
        self.status, self.code, self.detail, self.data = status, code, detail, data
