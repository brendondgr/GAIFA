"""desktop-notifications 3.1: the day's list: what it holds and in what order, once per boot, nothing to show sends
nothing (Show now still does), no calendar mod, a late notification server, critical with no timeout."""

from __future__ import annotations

from types import SimpleNamespace

from utils.desktop.notifier import Notifier
from utils.desktop.startup import Startup, build
from utils.tests.desktop.fakes import FakeBackend, FakePlayer
from utils.tests.desktop.test_notifier import _hub

AGENDA = {"from": "2026-11-26T00:00-05:00", "items": [
    {"id": "c1", "kind": "event", "title": "Standup", "start": "2026-11-26T09:30", "end": "2026-11-26T09:45"},
    {"id": "c2", "kind": "event", "title": "Paper <due>", "start": "2026-11-26", "end": "2026-11-27", "all_day": True},
    {"id": "c3", "kind": "todo", "title": "Call the bank", "due": "2026-11-26T16:00", "done": False},
    {"id": "c4", "kind": "todo", "title": "Done already", "due": "2026-11-26T08:00", "done": True}],
    "overdue_todos": [{"id": "c5", "kind": "todo", "title": "Taxes", "due": "2026-11-20"}],
    "undated_todos": [{"id": f"u{i}", "title": f"Someday {i}"} for i in range(12)]}
ALERTS = [{"title": "Pick up parcel", "body": "today", "state": "unread"}, {"title": "Old", "state": "seen"}]


def test_build():
    title, body, n = build(AGENDA, ALERTS)
    assert n == 1 + 2 + 1 + 1 + 12
    assert title == "Your day (2026-11-26): 2 events, 2 to-dos, 1 reminder"
    order = [body.index(s) for s in ("Reminders waiting", "<b>Today", "due today", "Overdue", "Open to-dos")]
    assert order == sorted(order)
    assert body.index("All day  Paper &lt;due&gt;") < body.index("09:30–09:45  Standup")      # all-day first, escaped
    assert "• 16:00  Call the bank" in body and "Done already" not in body and "Old" not in body
    assert "• Taxes · due 2026-11-20" in body and "Someday 9" in body and "Someday 10" not in body and "and 2 more" in body
    assert build({"from": "2026-11-26", "items": []}, [])[2] == 0


def _startup(tmp_path, got=(AGENDA, ALERTS), boot="b1", up=True, calendar=True, **desktop):
    hub = _hub(tmp_path, **desktop)
    hub.services = SimpleNamespace(list=lambda: [SimpleNamespace(id="calendar")] if calendar else [])
    be = FakeBackend(up=up)
    n = Notifier(hub, be, FakePlayer(), test_instance=False)

    async def fetch():
        return got
    return Startup(hub, n, fetch=fetch, boot=lambda: boot, server_wait_s=0, calendar_wait_s=0, poll_s=0), be


async def test_once_per_boot(tmp_path):
    s, be = _startup(tmp_path)
    r = await s.run()
    assert r["sent"] and r["items"] == 17
    note = be.notes[0]
    assert note.urgency == "critical" and note.seconds == 0 and ("dismiss", "Dismiss") in note.actions
    assert (await s.run())["why"] == "already shown this boot" and len(be.notes) == 1
    s.boot = lambda: "b2"                                # the next boot
    assert (await s.run())["sent"] and len(be.notes) == 2
    assert s.last()["boot"] == "b2"
    await s.notifier.close()


async def test_nothing_to_show(tmp_path):
    s, be = _startup(tmp_path, got=({"from": "2026-11-26", "items": []}, []))
    assert (await s.run())["why"] == "nothing on today" and be.notes == [] and s.last()["boot"] == "b1"
    r = await s.show(force=True)                         # Show now: says so
    assert r["sent"] and "Nothing on your calendar" in be.notes[0].body
    await s.notifier.close()


async def test_no_calendar_no_server_off(tmp_path):
    s, be = _startup(tmp_path, calendar=False)
    assert (await s.show())["why"] == "the calendar mod isn't installed"
    s, be = _startup(tmp_path / "b", got=None)
    assert (await s.run())["why"] == "the calendar didn't answer" and s.last() is None     # tried again next start
    s, be = _startup(tmp_path / "c", up=False)
    assert (await s.run())["why"] == "no notification server" and be.notes == []
    s, be = _startup(tmp_path / "d", startup=False)
    assert (await s.run())["why"] == "off"
    assert (await s.show())["sent"]                       # Show now works with the startup list off
    await s.notifier.close()


async def test_a_restarted_hub_replaces_the_list(tmp_path):
    """5.4: the list's id is kept with the boot, so Show now after a hub restart replaces it instead of adding a second."""
    s, be = _startup(tmp_path)
    await s.run()
    assert s.last()["id"] == 101
    s2, be2 = _startup(tmp_path)                       # the hub restarted: a new notifier, the same file and boot
    await s2.show(force=True)
    assert be2.notes[0].replace_id == 101 and s2.last()["id"] == 101
    s3, be3 = _startup(tmp_path, boot="b9")            # another boot: a new one
    await s3.show(force=True)
    assert be3.notes[0].replace_id is None
    await s.notifier.close(); await s2.notifier.close(); await s3.notifier.close()
