"""phone-access 3.2: every card waiting on you, across chats (`GET /v1/pending`): approvals with the one-tap rule,
questions, a sub-agent's card once its parent forwards it (decided in the sub-agent's chat), eval chats left out, a
decided card leaving the list, and the `pending` event on a watching stream."""

from __future__ import annotations

import asyncio
import json

import pytest

from agent.pending import ONE_TAP, entries, nobody_waits, summary

Q = {"questions": [{"question": "Which style?", "options": [{"label": "Photo"}, {"label": "Ink"}]},
                   {"question": "Which size?", "options": [{"label": "A4"}, {"label": "A3"}]}]}


@pytest.fixture(autouse=True)
def _big_window(env):
    env.model.models["main"]["context_length"] = 32000


async def _until(cond, timeout=10):
    for _ in range(int(timeout / 0.05)):
        if cond():
            return
        await asyncio.sleep(0.05)
    raise TimeoutError


async def _pending(env):
    r = await env.client.get("/v1/pending")
    assert r.status_code == 200, r.text
    return r.json()


async def test_an_approval_and_a_question(env):
    wipe = await env.thread(title="Clean up")
    env.model.queue({"match": "Clean up", "tool_calls": [{"name": "fake_wipe", "arguments": {"id": "a"}}]})
    await env.send(wipe, "Clean up")
    poster = await env.thread(title="Poster")
    env.model.queue({"match": "poster", "tool_calls": [{"name": "ask_user", "arguments": Q}]})
    await env.send(poster, "make me a poster")
    got = await _pending(env)
    assert got["count"] == 2
    q, a = got["items"]                                   # newest first
    assert (q["thread"], q["kind"], q["summary"], q["one_tap"]) == (poster, "question", "Which style? (and 1 more)", False)
    assert (a["thread"], a["kind"], a["tool"], a["risk"], a["decide_in"]) == (wipe, "approval", "fake_wipe", "destructive", wipe)
    assert a["summary"] == "Wants to run fake_wipe: a" and a["one_tap"] is False and a["approval_id"] and a["created"]
    assert a["title"] == env.agent.store.thread(wipe)["title"] and a["scheduled"] is False


async def test_a_decided_card_leaves_the_list(env):
    tid = await env.thread()
    env.model.queue({"match": "Clean up", "tool_calls": [{"name": "fake_wipe", "arguments": {"id": "a"}}]}, {"text": "Gone."})
    await env.send(tid, "Clean up")
    row = (await _pending(env))["items"][0]
    r = await env.client.post(f"/v1/threads/{tid}/approval", json={"approval_id": row["approval_id"], "approve": False})
    assert r.status_code == 202, r.text
    await env.settle(tid)
    assert (await _pending(env)) == {"items": [], "count": 0}


async def test_eval_chats_are_left_out(env):
    tid = await env.thread(settings={"dry_run": True})
    env.model.queue({"match": "Clean up", "tool_calls": [{"name": "fake_wipe", "arguments": {"id": "a"}}]})
    await env.send(tid, "Clean up")
    assert env.agent.store.thread(tid)["state"] == "waiting"
    assert (await _pending(env))["count"] == 0
    assert nobody_waits({"settings": {"harness": 0}}) and not nobody_waits({"settings": {"unattended": True}})


WIPER = {"name": "agent", "arguments": {"prompt": "wipe item a", "label": "Wiper", "write": True}}
WIPE = {"match": "wipe item a", "tool_calls": [{"name": "fake_wipe", "arguments": {"id": "a"}}]}


async def test_a_sub_agents_card_once_forwarded(env):
    env.model.queue({"match": "Clean up", "tool_calls": [WIPER]}, WIPE,
                    {"match": "needs_review", "tool_calls": [{"name": "agent_review", "arguments": {"action": "forward", "reason": "yours"}}]},
                    {"match": "agent_review", "text": "It's up to you."},
                    {"match": "you started in the background", "text": "a is gone."})
    tid = await env.thread(title="Tidy")
    await env.send(tid, "Clean up.")
    kid = json.loads(env.payloads(tid, "tool_result")[0]["content"])["child"]
    await _until(lambda: env.payloads(tid, "agent_review"))
    rows = (await _pending(env))["items"]
    assert [(r["thread"], r["decide_in"], r["child"], r["label"], r["tool"]) for r in rows] == [(tid, kid, kid, "Wiper", "fake_wipe")]
    r = await env.client.post(f"/v1/threads/{kid}/approval", json={"approval_id": rows[0]["approval_id"], "approve": True})
    assert r.status_code == 202, r.text
    await _until(lambda: env.payloads(tid, "assistant") and env.payloads(tid, "assistant")[-1]["text"] == "a is gone.")
    assert (await _pending(env))["count"] == 0


async def test_a_sub_agents_card_before_its_parent_reviews_it(env):
    env.model.queue({"match": "Clean up", "tool_calls": [WIPER]}, WIPE, {"match": "needs_review", "text": "Let me think.", "delay": 2})
    tid = await env.thread()
    asyncio.get_running_loop().create_task(env.send(tid, "Clean up."))
    await _until(lambda: env.payloads(tid, "agent_request"))
    assert (await _pending(env))["count"] == 0          # the parent's to review first


async def test_the_pending_event(env):
    seen = []
    env.agent.live.watchers.add(q := asyncio.Queue())
    tid = await env.thread()
    env.model.queue({"match": "Clean up", "tool_calls": [{"name": "fake_wipe", "arguments": {"id": "a"}}]})
    await env.send(tid, "Clean up")
    await _until(lambda: not q.empty())
    while not q.empty():
        seen.append(q.get_nowait())
    assert [e["count"] for e in seen if e["type"] == "pending"] == [1]
    assert env.agent.pending_watch.check() is False      # the same list: nothing new to say


def test_summary_and_the_one_tap_rule():
    assert ONE_TAP == {"read", "write", "generate", "network"}
    assert summary({"kind": "approval", "tool": "workspace_shell", "arguments": {"command": "rm -rf build"}}) == "Wants to run workspace_shell: rm -rf build"
    assert summary({"kind": "approval", "tool": "web_fetch", "arguments": {}, "why": "a new site"}) == "Wants to run web_fetch (a new site)"
    assert summary({"kind": "question", "questions": [{"question": "Go?"}]}) == "Go?"
    assert len(summary({"kind": "approval", "tool": "x", "arguments": {"text": "y" * 500}})) == 200


def test_entries_on_an_empty_store(env):
    assert entries(env.agent) == []
