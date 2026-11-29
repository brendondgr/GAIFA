"""desktop-notifications 5: a click opens the page. The desktop session's display is used, not the hub's boot-time
environment, with the click's activation token; GAIFA's open tab shows the note when the browser lets it; else the
waiter in its own systemd unit (so a hub restart doesn't break the click); a hub restarted since still opens the
route the waiter sends; a route that isn't #/… is never opened."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from types import SimpleNamespace

from utils.desktop import session, waiter
from utils.desktop.backend import FreedesktopBackend, Note
from utils.desktop.notifier import Notifier
from utils.tests.desktop.fakes import FakeBackend, FakePlayer
from utils.tests.desktop.test_notifier import _hub

MANAGER = "DISPLAY=:0\nWAYLAND_DISPLAY=wayland-1\nXDG_CURRENT_DESKTOP=KDE\nHOME=/home/x\nODD=$'a\\tb'\n"


def test_session_env_lays_the_display_over_the_boot_environment():
    m = session.parse_environment(MANAGER)
    assert m["WAYLAND_DISPLAY"] == "wayland-1" and m["ODD"] == "a\tb"
    env = session.session_env({"PATH": "/usr/bin", "HOME": "/root"}, m)
    assert env["WAYLAND_DISPLAY"] == "wayland-1" and env["DISPLAY"] == ":0" and env["XDG_CURRENT_DESKTOP"] == "KDE"
    assert env["HOME"] == "/root" and env["PATH"] == "/usr/bin"          # only the session's display keys change


def test_open_url_passes_the_session_and_the_token(monkeypatch):
    monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
    monkeypatch.setattr(session, "open_command", lambda url: ["xdg-open", url])
    seen = {}

    def run(cmd, env, **kw):
        seen.update(cmd=cmd, env=env)
        return subprocess.CompletedProcess(cmd, 0, "", "")
    ok, how = session.open_url("http://127.0.0.1:7000/#/calendar", "tok-1", env={"WAYLAND_DISPLAY": "wayland-1"}, run=run)
    assert ok and how == "xdg-open" and seen["cmd"] == ["xdg-open", "http://127.0.0.1:7000/#/calendar"]
    assert seen["env"]["XDG_ACTIVATION_TOKEN"] == "tok-1" and seen["env"]["DESKTOP_STARTUP_ID"] == "tok-1" and seen["env"]["WAYLAND_DISPLAY"] == "wayland-1"
    fail = lambda cmd, env, **kw: subprocess.CompletedProcess(cmd, 3, "", "xdg-open: no method available")  # noqa: E731
    ok, how = session.open_url("http://x/", None, env={}, run=fail)
    assert not ok and "no method available" in how


def _fake_notify_send(tmp_path, action: str) -> str:
    """A notify-send that prints an id, writes a token to --activation-token-fd and prints the action."""
    f = tmp_path / "notify-send"
    f.write_text(f"""#!{sys.executable}
import os, sys
fd = next(int(a.split('=')[1]) for a in sys.argv if a.startswith('--activation-token-fd='))
print(42, flush=True)
os.write(fd, b'tok-9'); os.close(fd)
print({action!r}, flush=True)
""")
    f.chmod(0o755)
    return str(f)


def test_waiter_tells_the_hub_or_opens_by_itself(tmp_path):
    args = SimpleNamespace(hub="http://127.0.0.1:7000", ref="abcdef123456", route="#/calendar")
    posts, opened = [], []
    out = waiter.run(args, [_fake_notify_send(tmp_path, "open"), "--", "T", "B"], post_fn=lambda h, r, b: posts.append(b) or True,
                     opener=lambda url, tok: opened.append((url, tok)))
    assert posts == [{"event": "shown", "id": 42}, {"event": "closed", "id": 42, "action": "open", "route": "#/calendar", "token": "tok-9"}]
    assert out["told"] and opened == []                                   # the hub opens it
    out = waiter.run(args, [_fake_notify_send(tmp_path, "open")], post_fn=lambda h, r, b: False, opener=lambda url, tok: opened.append((url, tok)) or True)
    assert opened == [("http://127.0.0.1:7000/#/calendar", "tok-9")]      # the hub is down: opened here
    opened.clear()
    waiter.run(args, [_fake_notify_send(tmp_path, "dismiss")], post_fn=lambda h, r, b: False, opener=lambda url, tok: opened.append(url))
    assert opened == []


class UnitBackend(FakeBackend):
    def __init__(self, ok=True):
        super().__init__()
        self.systemd_run, self.ok, self.spawned = "/usr/bin/systemd-run", ok, []

    def detached(self, note, ref, hub, route, python, waiter_path):
        return FreedesktopBackend("/usr/bin/notify-send", None, self.systemd_run).detached(note, ref, hub, route, python, waiter_path)

    async def spawn(self, cmd):
        self.spawned.append(cmd)
        return self.ok, "" if self.ok else "Failed to connect to bus"


def _n(tmp_path, backend):
    hub = _hub(tmp_path)
    events = []
    hub.bus = SimpleNamespace(publish=events.append)
    return Notifier(hub, backend, FakePlayer(), test_instance=False), events


async def test_the_open_tab_shows_it(tmp_path):
    n, events = _n(tmp_path, UnitBackend())
    n.presence.update("tab1", False, False, [], "127.0.0.1", can_notify=True)
    task = asyncio.create_task(n.send(Note(title="Your day", body="<b>Today</b>\n• 09:30 Standup &amp; coffee", seconds=0), key="startup", route="#/calendar"))
    await asyncio.sleep(0.01)
    ev = events[0]
    assert ev["type"] == "desktop_note" and ev["client"] == "tab1" and ev["route"] == "#/calendar" and ev["sticky"]
    assert ev["body"] == "Today\n• 09:30 Standup & coffee"                 # plain text for the browser
    assert await n.note_event(ev["ref"], "shown")
    assert await task == "page" and n.backend.spawned == []
    await n.close()


async def test_a_unit_waits_for_the_click_and_open_uses_the_token(tmp_path, monkeypatch):
    n, events = _n(tmp_path, UnitBackend())
    opened = []
    monkeypatch.setattr(session, "open_url", lambda url, token=None: opened.append((url, token)) or (True, "xdg-open"))
    n.presence.update("tab1", True, False, [], "127.0.0.1", can_notify=True)
    import utils.desktop.notifier as nm
    monkeypatch.setattr(nm, "PAGE_WAIT_S", 0.05)                          # the tab doesn't answer: the unit takes it
    task = asyncio.create_task(n.send(Note(title="x", actions=[("open", "Open")]), key="startup", route="#/calendar"))
    await asyncio.sleep(0.2)
    cmd = n.backend.spawned[0]
    assert cmd[:4] == ["/usr/bin/systemd-run", "--user", "--quiet", "--collect"] and cmd[cmd.index("--route") + 1] == "#/calendar"
    assert cmd[cmd.index("--hub") + 1] == "http://127.0.0.1:7000" and cmd[cmd.index("--") + 1] == "/usr/bin/notify-send"
    ref = cmd[cmd.index("--ref") + 1]
    await n.note_event(ref, "shown", 77)
    assert await task == "unit" and n.ids["startup"] == 77
    await n.note_event(ref, "closed", 77, "open", "tok-3")
    assert opened == [("http://127.0.0.1:7000/#/calendar", "tok-3")] and "startup" not in n.ids
    assert n.last_open["ok"] and n.last_open["token"]
    await n.note_event("0123456789ab", "closed", 5, "default", None, "#/chat/t_1")    # a hub restarted since: the waiter's route
    await n.note_event("0123456789ab", "closed", 5, "default", None, "https://evil.example")
    await n.note_event("0123456789ab", "closed", 5, "dismiss", None, "#/calendar")
    assert [u for u, _ in opened] == ["http://127.0.0.1:7000/#/calendar", "http://127.0.0.1:7000/#/chat/t_1"]
    await n.close()


async def test_no_systemd_run_falls_back_in_process(tmp_path):
    n, _ = _n(tmp_path, UnitBackend(ok=False))
    assert await n.send(Note(title="x"), key="k", route="#/calendar") == "process"
    assert n.backend.notes and n.backend.notes[0].title == "x"
    await n.close()


def test_status_says_how(tmp_path):
    n, _ = _n(tmp_path, UnitBackend())
    st = asyncio.run(n.status())
    assert st["survives_restart"] is (sys.platform != "darwin") and st["tab"] is False
