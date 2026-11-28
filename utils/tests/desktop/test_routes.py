"""desktop-notifications 1.2: /api/desktop/*: a chat event shown or not (and why), presence from a page on this
machine, test and status, the startup list now (a mod's
/api/notify on the desktop: utils/tests/routes/test_notify.py)."""

from __future__ import annotations

from utils.desktop.notifier import Notifier
from utils.tests.desktop.fakes import FakeBackend, FakePlayer


def _fake(hub) -> FakeBackend:
    be = FakeBackend()
    hub.desktop = Notifier(hub, be, FakePlayer(), test_instance=False)
    hub.desktop_startup.notifier = hub.desktop
    return be


async def test_test_hub_is_off(app, client):
    r = await client.get("/api/desktop/status")
    assert r.status_code == 200 and "test instance" in r.json()["off"]
    assert (await client.post("/api/desktop/test")).json()["sent"] is False


async def test_chat_events(app, client):
    be = _fake(app.state.hub)
    r = await client.post("/api/desktop/chat", json={"thread": "t1", "title": "Plan the trip", "kind": "question",
                                                     "reason": "Which city first?"})
    assert r.json() == {"sent": True, "why": None}
    assert be.notes[0].title == "Plan the trip" and "Which city first?" in be.notes[0].body
    r = await client.post("/api/desktop/chat", json={"thread": "t1", "kind": "finished", "seconds_taken": 3})
    assert r.json()["sent"] is False and "shorter" in r.json()["why"]
    r = await client.put("/api/desktop/presence", json={"client": "p1", "visible": True, "focused": True, "threads": ["t1"]})
    assert r.json() == {"counted": True}                      # the ASGI client is 127.0.0.1
    r = await client.post("/api/desktop/chat", json={"thread": "t1", "kind": "needs_you"})
    assert r.json()["why"] == "you're looking at this chat"
    assert (await client.post("/api/desktop/chat", json={"thread": "t1", "kind": "nope"})).status_code == 422
    assert (await client.post("/api/desktop/test")).json()["sent"] is True
    st = (await client.get("/api/desktop/status")).json()
    assert st["available"] and st["server"] == "Fake 1.0" and st["off"] is None and st["sent"] == 2 and st["sound_player"] == "pw-play"
    await app.state.hub.desktop.close()


async def test_startup_now_without_calendar(app, client):
    _fake(app.state.hub)
    r = await client.post("/api/desktop/startup")
    assert r.json() == {"sent": False, "why": "the calendar mod isn't installed"}

