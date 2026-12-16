"""What this mod asks of GAIFA over HTTP: memory before a load. Without a hub there is nothing to ask."""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

log = logging.getLogger(__name__)


class MusicError(Exception):
    """An error as the API answers it: {detail, code, data: {fix}}."""

    def __init__(self, status: int, detail: str, code: str, fix: str | None = None, data: dict[str, Any] | None = None) -> None:
        super().__init__(detail)
        self.status, self.detail, self.code, self.fix, self.data = status, detail, code, fix, data


class Hub:
    def __init__(self, url: str | None, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.url = (url or "").rstrip("/") or None
        self.service = os.environ.get("GAIFA_SERVICE_ID", "music")
        self.transport = transport

    async def acquire(self, gb: float, reason: str, make_room: bool = False) -> None:
        if not self.url or gb <= 0:
            return
        try:
            async with httpx.AsyncClient(base_url=self.url, transport=self.transport, timeout=httpx.Timeout(10, read=180)) as c:
                r = await c.post("/api/memory/acquire", params={"make_room": "1"} if make_room else None,
                                 json={"service": self.service, "needs_bytes": int(gb * 1e9), "reason": reason})
        except httpx.HTTPError as e:
            log.warning("GAIFA not reachable for memory (%s); loading anyway", e)
            return
        if r.status_code == 409:
            body = r.json()
            raise MusicError(409, body.get("detail") or "not enough free memory", body.get("code") or "needs_room", data=body.get("data"))
        if r.status_code >= 400:
            log.warning("memory acquire answered %s: %s", r.status_code, r.text[:200])
