"""How a notification reaches the desktop (plan desktop-notifications 1.1).

`detect()` picks a backend from what this machine has: `notify-send` on a freedesktop desktop (Linux, WSLg), with
actions answered by `--wait`; `osascript` on macOS (title, text; no actions, no persistence); otherwise `NoBackend`,
which says why. Each `send()` runs the tool as a subprocess, so the hub's loop never blocks on the desktop.
"""

from __future__ import annotations

import asyncio
import html
import logging
import shutil
import sys
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger("gaifa.desktop")
NAME_TIMEOUT_S = 5.0


@dataclass
class Note:
    """One notification. `seconds = 0`: it stays until closed. `actions`: (id, label); `default` is a click on it."""

    title: str
    body: str = ""
    icon: str | None = None
    seconds: int = 10
    urgency: str = "normal"            # low | normal | critical
    actions: list[tuple[str, str]] = field(default_factory=list)
    replace_id: int | None = None      # the server's id of an earlier one to replace


@dataclass
class Sent:
    id: int | None = None              # the server's id, to replace it later
    action: str | None = None          # the action chosen, once the notification closed (None: closed or timed out)


def escape(text: str) -> str:
    """Plain text → body markup (servers with `body-markup` read <, > and & as markup)."""
    return html.escape(text, quote=False)


class Backend:
    name = "none"
    actions = False
    persistent = False

    async def available(self) -> tuple[bool, str]:
        return False, "no notification tool"

    async def send(self, note: Note, on_id: Any = None) -> Sent:
        raise NotImplementedError


class NoBackend(Backend):
    def __init__(self, why: str) -> None:
        self.why = why

    async def available(self) -> tuple[bool, str]:
        return False, self.why

    async def send(self, note: Note, on_id: Any = None) -> Sent:
        return Sent()


async def _run(*cmd: str, timeout: float | None = NAME_TIMEOUT_S) -> tuple[int, str]:
    p = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                                             stdin=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(p.communicate(), timeout)
    except (TimeoutError, asyncio.CancelledError):
        p.kill()
        await p.wait()
        raise
    return p.returncode or 0, out.decode(errors="replace")


class FreedesktopBackend(Backend):
    """`org.freedesktop.Notifications` through `notify-send` (libnotify ≥ 0.8 for --action, -p and -r)."""

    name = "freedesktop"
    actions = True
    persistent = True

    def __init__(self, tool: str, gdbus: str | None = None, systemd_run: str | None = None) -> None:
        self.tool, self.gdbus, self.systemd_run = tool, gdbus, systemd_run

    async def available(self) -> tuple[bool, str]:
        if not self.gdbus:
            return True, "notify-send"
        try:
            rc, out = await _run(self.gdbus, "call", "--session", "--dest", "org.freedesktop.Notifications",
                                 "--object-path", "/org/freedesktop/Notifications",
                                 "--method", "org.freedesktop.Notifications.GetServerInformation")
        except (TimeoutError, OSError) as e:
            return False, f"the notification server didn't answer ({type(e).__name__})"
        if rc != 0:
            return False, "no notification server on the session bus: " + out.strip()[:200]
        # "('Plasma', 'KDE', '6.8.3', '1.2')" → "Plasma 6.8.3"
        parts = [p.strip(" '()\n") for p in out.split(",")]
        return True, f"{parts[0]} {parts[2]}" if len(parts) >= 3 else out.strip()

    def command(self, note: Note) -> list[str]:
        cmd = [self.tool, "--app-name=GAIFA", f"--urgency={note.urgency}", f"--expire-time={max(0, note.seconds) * 1000}",
               "--print-id", "--hint=boolean:suppress-sound:true"]   # the hub plays the sound itself (sound.py)
        if note.urgency == "critical" or note.seconds == 0:
            cmd.append("--hint=boolean:resident:true")
        if note.icon:
            cmd.append(f"--icon={note.icon}")
        if note.replace_id:
            cmd.append(f"--replace-id={note.replace_id}")
        for aid, label in note.actions:
            cmd.append(f"--action={aid}={label}")
        cmd += ["--", note.title, note.body]
        return cmd

    def detached(self, note: Note, ref: str, hub: str, route: str | None, python: str, waiter: str) -> list[str] | None:
        """The command that shows `note` from a transient systemd user unit running `waiter.py` (plan desktop-notifications
        5.2): the wait for a click outlives the hub. None without systemd-run."""
        if not self.systemd_run:
            return None
        return [self.systemd_run, "--user", "--quiet", "--collect", f"--unit=gaifa-note-{ref}", "--description=GAIFA notification",
                python, waiter, "--hub", hub, "--ref", ref, *(["--route", route] if route else []), "--", *self.command(note)]

    async def spawn(self, cmd: list[str]) -> tuple[bool, str]:
        """Starts the unit (systemd-run returns once it runs). (ok, why not)."""
        try:
            rc, out = await _run(*cmd, timeout=10)
        except (TimeoutError, OSError) as e:
            return False, f"systemd-run: {type(e).__name__}"
        return rc == 0, out.strip()[:300]

    async def send(self, note: Note, on_id: Any = None) -> Sent:
        """Shows it; with actions, waits until it closes (the caller runs this in a task) and says which was chosen.
        `on_id(id)` is called as soon as the server's id is known, so a later one can replace it."""
        p = await asyncio.create_subprocess_exec(*self.command(note), stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.PIPE, stdin=asyncio.subprocess.DEVNULL)
        assert p.stdout is not None
        sent = Sent()
        try:
            first = (await p.stdout.readline()).decode().strip()
            sent.id = int(first) if first.isdigit() else None
            if on_id and sent.id:
                on_id(sent.id)
            rest = (await p.stdout.read()).decode().strip()
            await p.wait()
        except asyncio.CancelledError:
            if p.returncode is None:
                p.kill()          # stops waiting; the notification itself stays on screen
                await p.wait()
            raise
        if p.returncode:
            err = (await p.stderr.read()).decode(errors="replace").strip() if p.stderr else ""
            log.warning("notify-send failed (%s): %s", p.returncode, err[:300])
        sent.action = rest.splitlines()[-1] if rest else None
        return sent


class MacBackend(Backend):
    name = "macos"

    async def available(self) -> tuple[bool, str]:
        return True, "macOS Notification Center"

    async def send(self, note: Note, on_id: Any = None) -> Sent:
        q = lambda s: '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'  # noqa: E731
        body = html.unescape(note.body)        # macOS shows text, not markup
        await _run("osascript", "-e", f"display notification {q(body)} with title \"GAIFA\" subtitle {q(note.title)}")
        return Sent()


def detect(which: Any = shutil.which, platform: str = sys.platform) -> Backend:
    if platform == "darwin":
        return MacBackend() if which("osascript") else NoBackend("osascript isn't on PATH")
    tool = which("notify-send")
    if tool:
        return FreedesktopBackend(tool, which("gdbus"), which("systemd-run"))
    return NoBackend("notify-send isn't installed (libnotify; e.g. `sudo dnf install libnotify` or `sudo apt install libnotify-bin`)")
