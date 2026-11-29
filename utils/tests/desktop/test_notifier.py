"""desktop-notifications 1.1: the notifier decides and sends: off on test instances and when turned off, a chat's
note has the logo, its title and the reason, the seconds and the sound; the same chat replaces its last note; markup is
escaped; Open opens the chat; `detect()` says why when there is no tool; the sound command per player."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from utils import config
from utils.desktop.backend import FreedesktopBackend, Note, detect
from utils.desktop.notifier import Notifier
from utils.desktop.sound import Player
from utils.tests.desktop.fakes import FakeBackend, FakePlayer


def _hub(tmp_path: Path, **desktop) -> SimpleNamespace:
    (tmp_path / "web").mkdir(parents=True, exist_ok=True)
    (tmp_path / "web" / "favicon.svg").write_text("<svg/>")
    cfg = config.Config.model_validate({"desktop": desktop})
    return SimpleNamespace(config=cfg, paths=SimpleNamespace(root=tmp_path, state=tmp_path / "state"), port=7000,
                           options=SimpleNamespace(dev=False, demo_mods=False))


def _notifier(tmp_path, answer=None, test=False, **desktop):
    be, pl = FakeBackend(answer), FakePlayer()
    return Notifier(_hub(tmp_path, **desktop), be, pl, test_instance=test), be, pl


async def test_test_instance_and_off_send_nothing(tmp_path, monkeypatch):
    n, be, pl = _notifier(tmp_path, test=None)        # GAIFA_DESKTOP=off from conftest
    assert "test instance" in n.off_reason()
    assert (await n.chat({"thread": "t1", "kind": "needs_you"}))["sent"] is False
    monkeypatch.delenv("GAIFA_DESKTOP")
    assert n.off_reason() is None
    n.hub.options.dev = True
    assert "test instance" in n.off_reason()
    n2, be2, _ = _notifier(tmp_path, enabled=False)
    assert (await n2.test()) == {"sent": False, "why": "turned off in Settings"}
    assert be.notes == [] and be2.notes == [] and pl.played == []


async def test_chat_note(tmp_path):
    n, be, pl = _notifier(tmp_path, seconds=7)
    be.hold = asyncio.Event()                       # notes stay on screen until released
    r = await n.chat({"thread": "t1", "title": "Fix <the> build & test", "kind": "needs_you", "reason": "Run shell: rm -rf build/"})
    assert r == {"sent": True, "why": None}
    note = be.notes[0]
    assert note.title == "Fix <the> build & test"          # the summary is plain text
    assert note.body == "<b>Needs your approval</b>\nRun shell: rm -rf build/"
    assert note.icon.endswith("web/favicon.svg") and note.seconds == 7 and ("open", "Open chat") in note.actions
    await asyncio.sleep(0.01)
    assert pl.played == ["message-new-instant"]
    await n.chat({"thread": "t1", "kind": "question", "reason": "Which <style>?"})
    assert be.notes[0].replace_id is None and be.notes[1].replace_id == 101      # the same chat replaces its note
    await n.chat({"thread": "t2", "kind": "question"})
    assert be.notes[2].replace_id is None
    be.hold.set()
    assert "Which &lt;style&gt;?" in be.notes[1].body and be.notes[1].title == "A chat"
    await n.close()


async def test_finished_rules(tmp_path):
    n, be, _ = _notifier(tmp_path)
    assert (await n.chat({"thread": "t", "kind": "finished", "seconds_taken": 5}))["why"] == "a turn shorter than 30 s"
    assert (await n.chat({"thread": "t", "kind": "finished", "seconds_taken": 31}))["sent"]
    assert (await n.chat({"thread": "t", "kind": "finished", "seconds_taken": 2, "scheduled": True}))["sent"]
    n.hub.config.desktop.finished = "all"
    assert (await n.chat({"thread": "t", "kind": "finished", "seconds_taken": 1}))["sent"]
    n.hub.config.desktop.finished = "off"
    assert not (await n.chat({"thread": "t", "kind": "finished", "seconds_taken": 100}))["sent"]
    n.hub.config.desktop.chats = False
    n.hub.config.desktop.failed = False
    assert (await n.chat({"thread": "t", "kind": "question"}))["why"] == "chats that need you: off"
    assert (await n.chat({"thread": "t", "kind": "failed"}))["why"] == "failed chats: off"
    await n.close()


async def test_watching_and_presence(tmp_path):
    clock = [1000.0]
    n, be, _ = _notifier(tmp_path)
    n.presence.clock = lambda: clock[0]
    assert n.presence.update("page1", True, True, ["t1"], "127.0.0.1")
    assert not n.presence.update("phone", True, True, ["t2"], "192.168.1.20")     # another device doesn't count
    assert (await n.chat({"thread": "t1", "kind": "needs_you"}))["why"] == "you're looking at this chat"
    assert (await n.chat({"thread": "t2", "kind": "needs_you"}))["sent"]
    n.presence.update("page1", True, False, ["t1"], "127.0.0.1")                  # the window lost focus
    assert (await n.chat({"thread": "t1", "kind": "needs_you"}))["sent"]
    n.presence.update("page1", True, True, ["t1"], "127.0.0.1")
    n.hub.config.desktop.when_watching = True
    assert (await n.chat({"thread": "t1", "kind": "needs_you"}))["sent"]
    n.hub.config.desktop.when_watching = False
    clock[0] += 91                                                                  # the page stopped reporting
    assert (await n.chat({"thread": "t1", "kind": "needs_you"}))["sent"]
    await n.close()


async def test_open_on_click(tmp_path, monkeypatch):
    n, be, _ = _notifier(tmp_path, answer="open")
    opened = []
    monkeypatch.setattr("utils.desktop.session.open_url", lambda url, token=None: opened.append(url) or (True, "xdg-open"))
    await n.send(Note(title="x", actions=[("open", "Open chat")]), key="chat:t9", route="#/chat/t9", wait=True)
    assert opened == ["http://127.0.0.1:7000/#/chat/t9"]
    assert "chat:t9" not in n.ids               # clicked: it closed, so the next one is new
    n.backend.answer = None                     # closed without a click: forgotten, the next one is new
    await n.send(Note(title="y"), key="chat:t8", wait=True)
    assert "chat:t8" not in n.ids


async def test_alert_and_sound_off(tmp_path):
    n, be, pl = _notifier(tmp_path, sound="off")
    await n.alert({"service": "calendar", "title": "Lunch", "body": "in 10 min", "route": "#/calendar", "key": "f_1"}, "Calendar")
    assert be.notes[0].title == "Lunch" and be.notes[0].body == "in 10 min\n<i>Calendar</i>"
    await asyncio.sleep(0.01)
    assert pl.played == []
    n.hub.config.desktop.mod_alerts = False
    assert (await n.alert({"service": "calendar", "title": "x"}))["why"] == "alerts from mods: off"
    await n.close()


def test_detect_and_command(tmp_path):
    none = detect(which=lambda _: None, platform="linux")
    assert none.name == "none" and "notify-send" in none.why
    assert detect(which=lambda t: "/usr/bin/" + t, platform="darwin").name == "macos"
    be = detect(which=lambda t: "/usr/bin/" + t, platform="linux")
    assert isinstance(be, FreedesktopBackend)
    cmd = be.command(Note(title="T", body="B", icon="/x.svg", seconds=0, urgency="critical", actions=[("open", "Open")], replace_id=5))
    assert cmd[0] == "/usr/bin/notify-send" and "--expire-time=0" in cmd and "--urgency=critical" in cmd
    assert "--replace-id=5" in cmd and "--action=open=Open" in cmd and "--icon=/x.svg" in cmd and cmd[-2:] == ["T", "B"]
    assert "--hint=boolean:suppress-sound:true" in cmd and "--hint=boolean:resident:true" in cmd


def test_sound_command(tmp_path):
    (tmp_path / "message-new-instant.oga").write_bytes(b"x")
    p = Player(which=lambda t: "/usr/bin/" + t if t == "paplay" else None, dirs=(tmp_path,))
    assert p.command("message-new-instant") == ["paplay", str(tmp_path / "message-new-instant.oga")]
    assert p.command("bell") is None and p.command("../etc/passwd") is None
    p = Player(which=lambda t: t if t == "canberra-gtk-play" else None, dirs=(tmp_path,))
    assert p.command("bell") == ["canberra-gtk-play", "-i", "bell"]
    assert Player(which=lambda _: None, dirs=(tmp_path,)).describe() is None
