"""Everything waiting on you, across chats (plan phone-access 3.2): `GET /v1/pending` and the `pending` event.

A row is a card nobody has decided yet: an approval or a question in a chat whose turn waits on it, or a sub-agent's
card its parent forwarded to you (agent-workflows 2.2). Chats nobody waits on are left out: evals and the learner's runs
(`dry_run`, `harness`), and a sub-agent's cards until its parent forwards them (before that they're the parent's to
review). Each row says where to decide it (`decide_in`: the sub-agent's chat for a forwarded card) and whether one tap
may decide it (`one_tap`: Approve once is offered only for read, write, generate and network; Deny always).

When the list changes, every stream that watches (`/v1/streams?watch=…`) gets `{type: "pending", count}`; the page then
fetches the list again. The check runs a moment after an event that can change it, at most once per `DELAY_S`.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import FastAPI, Request

from .workflows.requests import open_cards, requests_of

ONE_TAP = frozenset({"read", "write", "generate", "network"})
TRIGGERS = frozenset({"approval", "question", "decision", "answer", "tool_result", "state", "agent_request", "agent_review"})
DELAY_S = 0.3
SUMMARY_MAX = 200
DETAIL_KEYS = ("command", "path", "url", "query", "title", "prompt", "text", "id")


def _line(text: Any, n: int = SUMMARY_MAX) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def nobody_waits(thread: dict[str, Any] | None) -> bool:
    """Eval chats and the learner's runs: no one is waiting on their cards."""
    s = (thread or {}).get("settings") or {}
    return bool(s.get("dry_run") or s.get("harness") is not None)


def summary(card: dict[str, Any]) -> str:
    """One line for the row: what the tool would act on, or the first question."""
    if card["kind"] == "question":
        qs = card.get("questions") or [{}]
        more = f" (and {len(qs) - 1} more)" if len(qs) > 1 else ""
        return _line(str(qs[0].get("question") or "A question") + more)
    args = card.get("arguments") or {}
    detail = next((args[k] for k in DETAIL_KEYS if isinstance(args, dict) and args.get(k)), "") if isinstance(args, dict) else ""
    why = card.get("why") or ""
    return _line(f"Wants to run {card.get('tool') or 'a tool'}" + (f": {detail}" if detail else f" ({why})" if why else ""))


def _row(agent: Any, card: dict[str, Any], where: dict[str, Any], decide_in: str, extra: dict[str, Any]) -> dict[str, Any]:
    ev = agent._find(decide_in, card["kind"], card["call"])
    s = where.get("settings") or {}
    risk = card.get("risk")
    return {"thread": where["id"], "title": where.get("title") or "", "kind": card["kind"], "id": card["call"],
            "approval_id": card.get("approval_id"), "decide_in": decide_in, "tool": card.get("tool"), "risk": risk,
            "summary": summary(card), "created": ev["ts"] if ev else where.get("updated"),
            "scheduled": bool(s.get("unattended") or s.get("task")),
            "one_tap": card["kind"] == "approval" and risk in ONE_TAP, **extra}


def entries(agent: Any) -> list[dict[str, Any]]:
    """Every card waiting on you, newest first."""
    rows: list[dict[str, Any]] = []
    for t in agent.store.waiting():
        if nobody_waits(t):
            continue
        sp = (t.get("settings") or {}).get("spawn") or {}
        if not sp:
            rows += [_row(agent, c, t, t["id"], {}) for c in open_cards(agent, t["id"])]
            continue
        parent = agent.store.thread(str(sp.get("parent") or ""))
        if parent is None or nobody_waits(parent):
            continue
        forwarded = {r["call"] for r in requests_of(agent, parent["id"]) if r["child"] == t["id"] and r["waiting"] and not r["open"]}
        rows += [_row(agent, c, parent, t["id"], {"child": t["id"], "label": sp.get("label") or t.get("title") or ""})
                 for c in open_cards(agent, t["id"]) if c["call"] in forwarded]
    rows.sort(key=lambda r: r["created"] or 0, reverse=True)
    return rows


class PendingWatch:
    """Tells the watching streams when the list changed (`{type: "pending", count}`)."""

    def __init__(self, agent: Any, delay: float = DELAY_S) -> None:
        self.agent, self.delay = agent, delay
        self.last: tuple[tuple[str, str], ...] | None = None
        self.task: asyncio.Task[Any] | None = None

    def on_emit(self, tid: str, ev: dict[str, Any]) -> None:
        if ev.get("type") not in TRIGGERS or (self.task is not None and not self.task.done()):
            return
        try:
            self.task = asyncio.get_running_loop().create_task(self._later())
        except RuntimeError:            # no loop (a script, a sync test): nobody is watching
            pass

    async def _later(self) -> None:
        await asyncio.sleep(self.delay)
        self.check()

    def check(self) -> bool:
        """Compare with the last list; broadcast when it changed. True when it did."""
        rows = entries(self.agent)
        key = tuple((r["decide_in"], r["id"]) for r in rows)
        if key == self.last:
            return False
        self.last = key
        self.agent.live.broadcast({"type": "pending", "thread_id": None, "seq": None, "ts": time.time(), "count": len(rows)})
        return True


def install(agent: Any) -> PendingWatch:
    w = PendingWatch(agent)
    agent.emitted.append(w.on_emit)
    agent.pending_watch = w
    return w


def add_routes(app: FastAPI) -> None:
    @app.get("/v1/pending", summary="Every card waiting on you, across chats: approvals, questions and sub-agents' cards "
                                    "forwarded to you (phone-access 3.2)")
    async def pending(request: Request) -> dict:
        rows = entries(request.app.state.agent)
        return {"items": rows, "count": len(rows)}
