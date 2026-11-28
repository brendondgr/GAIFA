"""What a turn's end means for you, told to the hub for a desktop notification (plan desktop-notifications 2.1).

An `on_turn_end` hook. The chat is waiting on you (an approval card, a question, a sub-agent's card forwarded to
you) → `needs_you` / `question`; its turn ended in an error → `failed`; it answered → `finished`, with the turn's
length (the hub shows only long ones by default). Eval and learner chats (`dry_run`, `harness`) and sub-agents (their
cards reach you through their parent) say nothing. The hub decides whether it is shown (`POST /api/desktop/chat`);
a failure here never touches the turn.
"""

from __future__ import annotations

import logging
import time
from typing import Any

log = logging.getLogger("agent.desktop")
REASON_MAX = 300
TOLD_MAX = 2000


def _first_line(text: str | None, n: int = REASON_MAX) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def quiet(thread: dict[str, Any] | None) -> bool:
    """Chats nobody is waiting on: evals, the learner's runs, sub-agents."""
    s = (thread or {}).get("settings") or {}
    return bool(s.get("dry_run") or s.get("harness") is not None or s.get("spawn"))


def _approval_reason(p: dict[str, Any]) -> str:
    tool = p.get("tool") or "a tool"
    why = p.get("why") or (p.get("description") or "").split("\n")[0]
    args = p.get("arguments") or {}
    detail = next((str(args[k]) for k in ("command", "path", "url", "query", "title", "prompt", "text") if args.get(k)), "")
    out = f"Wants to run {tool}" + (f": {detail}" if detail else "")
    return _first_line(out + (f" ({why})" if why and not detail else ""))


def describe(agent: Any, tid: str) -> dict[str, Any] | None:
    """The event for the hub, or None. `key` names what it is about, so each card notifies once."""
    t = agent.store.thread(tid)
    if t is None or quiet(t):
        return None
    s = t.get("settings") or {}
    base = {"thread": tid, "title": t.get("title") or "", "scheduled": bool(s.get("unattended") or s.get("task"))}
    evs = agent.store.events(tid)
    start = next((i for i in range(len(evs) - 1, -1, -1)
                  if evs[i]["type"] == "state" and evs[i]["payload"].get("state") == "running"), 0)
    turn = evs[start:]
    state = t.get("state")
    if state == "waiting":
        open_ids = {e["payload"].get("id") for e in agent._unresolved(tid)}
        for e in reversed(turn):
            p = e["payload"]
            if e["type"] == "approval" and p.get("id") in open_ids:
                return {**base, "kind": "needs_you", "reason": _approval_reason(p), "key": f"card:{p.get('id')}"}
            if e["type"] == "question" and p.get("id") in open_ids:
                qs = p.get("questions") or [{}]
                more = f" (and {len(qs) - 1} more)" if len(qs) > 1 else ""
                return {**base, "kind": "question", "reason": _first_line(qs[0].get("question")) + more, "key": f"card:{p.get('id')}"}
            if e["type"] == "agent_review" and p.get("action") == "forward":
                label = p.get("tool") or p.get("kind") or "a card"
                return {**base, "kind": "needs_you", "reason": _first_line(f"A sub-agent needs you: {label}"), "key": f"card:{p.get('id')}"}
        return None
    if state == "error":
        err = next((e["payload"] for e in reversed(turn) if e["type"] == "error"), {})
        return {**base, "kind": "failed", "reason": _first_line(err.get("detail") or "the turn ended in an error"), "key": f"end:{evs[-1]['seq']}"}
    if state == "idle":
        if any(e["type"] == "tool_result" and (e["payload"].get("error") or {}).get("code") == "cancelled" for e in turn):
            return None                       # stopped by you: you were there
        reply = next((e["payload"].get("text") for e in reversed(turn) if e["type"] == "assistant" and e["payload"].get("text")), None)
        if reply is None:
            return None
        took = max(0.0, time.time() - float(evs[start]["ts"])) if turn else 0.0
        return {**base, "kind": "finished", "reason": _first_line(reply), "seconds_taken": round(took, 1), "key": f"end:{evs[-1]['seq']}"}
    return None


class DesktopNotes:
    def __init__(self, agent: Any, hub: Any) -> None:
        self.agent, self.hub = agent, hub
        self.told: dict[str, None] = {}          # keys already sent, oldest first

    async def turn_ended(self, tid: str) -> None:
        try:
            ev = describe(self.agent, tid)
            if ev is None:
                return
            key = f"{tid}:{ev.pop('key')}"
            if key in self.told:
                return
            self.told[key] = None
            while len(self.told) > TOLD_MAX:
                self.told.pop(next(iter(self.told)))
            await self.hub.desktop(ev)
        except Exception as e:  # noqa: BLE001: a notification never breaks a turn
            log.warning("desktop notification for %s: %s", tid, e)
