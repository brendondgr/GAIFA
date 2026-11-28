"""desktop-notifications 2.1: at a turn's end the agent tells the hub what it means for you: a question, an approval
card (the tool and what it acts on), a finished turn (the start of the reply, how long it took), an error; once per
card; nothing for eval chats or sub-agents; a hub that refuses doesn't break the turn."""

from __future__ import annotations

from agent.desktop import _approval_reason, quiet

Q = {"questions": [{"question": "Which style?", "options": [{"label": "Photo"}, {"label": "Ink"}]}]}


async def test_question_then_finished(env):
    tid = await env.thread(title="Make a poster")
    env.model.queue({"tool_calls": [{"name": "ask_user", "arguments": Q}]}, {"text": "Here is your poster, in ink."})
    await env.send(tid, "make me a poster")
    assert env.hub.desktop == [{"thread": tid, "title": env.agent.store.thread(tid)["title"], "scheduled": False,
                                "kind": "question", "reason": "Which style?"}]
    q = env.payloads(tid, "question")[-1]
    await env.client.post(f"/v1/threads/{tid}/answer", json={"question_id": q["id"], "answers": {"Which style?": "Ink"}})
    await env.settle(tid)
    last = env.hub.desktop[-1]
    assert last["kind"] == "finished" and last["reason"] == "Here is your poster, in ink." and 0 <= last["seconds_taken"] < 10


async def test_approval_names_the_tool(env):
    tid = await env.thread()
    env.model.queue({"tool_calls": [{"name": "fake_wipe", "arguments": {"id": "a"}}]})
    await env.send(tid, "Clean up")
    assert env.agent.store.thread(tid)["state"] == "waiting"
    ev = env.hub.desktop[-1]
    assert ev["kind"] == "needs_you" and ev["reason"].startswith("Wants to run fake_wipe")
    n = len(env.hub.desktop)
    await env.agent.desktop_notes.turn_ended(tid)
    assert len(env.hub.desktop) == n                     # once per card


async def test_quiet_chats_and_a_refusing_hub(env):
    tid = await env.thread(settings={"dry_run": True})
    env.model.queue({"text": "ok"})
    await env.send(tid, "hi")
    assert env.hub.desktop == []
    env.hub.desktop_status = 500
    tid2 = await env.thread()
    env.model.queue({"text": "fine"})
    await env.send(tid2, "hi")
    assert env.agent.store.thread(tid2)["state"] == "idle" and env.hub.desktop[-1]["kind"] == "finished"


def test_quiet_and_reason():
    assert quiet({"settings": {"harness": 0}}) and quiet({"settings": {"spawn": {"parent": "t"}}}) and quiet({"settings": {"dry_run": True}})
    assert not quiet({"settings": {}}) and not quiet({"settings": {"unattended": True}})
    assert _approval_reason({"tool": "workspace_shell", "arguments": {"command": "rm -rf build"}}) == "Wants to run workspace_shell: rm -rf build"
    assert _approval_reason({"tool": "web_fetch", "why": "a new site"}) == "Wants to run web_fetch (a new site)"
