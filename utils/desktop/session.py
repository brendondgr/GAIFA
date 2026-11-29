"""Opening a GAIFA page from a notification click (plan desktop-notifications 5.1).

The hub starts at boot, before the desktop session, so its own environment has no display (`WAYLAND_DISPLAY`,
`DISPLAY`): a browser started from it has nowhere to draw. `session_env()` reads the session's current values from
the user's systemd manager (`systemctl --user show-environment`, which Plasma and GNOME fill at login) and lays them
over the process's own. `open_url()` starts the default browser with them, and with the activation token the
notification server gave for the click (`XDG_ACTIVATION_TOKEN` on Wayland, `DESKTOP_STARTUP_ID` on X11), so the
browser may come to the front. Standard library only: `waiter.py` uses it outside the hub too.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping

SESSION_KEYS = ("WAYLAND_DISPLAY", "DISPLAY", "XAUTHORITY", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "XDG_SESSION_DESKTOP",
                "DESKTOP_SESSION", "KDE_FULL_SESSION", "XDG_DATA_DIRS", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")


def parse_environment(text: str) -> dict[str, str]:
    """`systemctl --user show-environment` → {key: value}; values it had to quote ($'…') are taken as they read."""
    out = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if not sep or not key.replace("_", "").isalnum():
            continue
        if value.startswith("$'") and value.endswith("'"):
            value = value[2:-1].encode().decode("unicode_escape")
        out[key] = value
    return out


def manager_environment(run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> dict[str, str]:
    if not shutil.which("systemctl"):
        return {}
    try:
        r = run(["systemctl", "--user", "show-environment"], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return parse_environment(r.stdout) if r.returncode == 0 else {}


def session_env(base: Mapping[str, str] | None = None, manager: Mapping[str, str] | None = None) -> dict[str, str]:
    """The process's environment with the desktop session's display values laid over it."""
    env = dict(os.environ if base is None else base)
    m = manager_environment() if manager is None else manager
    env.update({k: m[k] for k in SESSION_KEYS if m.get(k)})
    return env


def open_command(url: str, platform: str = sys.platform, which: Callable[[str], str | None] = shutil.which) -> list[str] | None:
    if platform == "darwin":
        return ["open", url] if which("open") else None
    for tool in ("xdg-open", "gio"):
        if which(tool):
            return [tool, url] if tool == "xdg-open" else ["gio", "open", url]
    return None


def open_url(url: str, token: str | None = None, env: Mapping[str, str] | None = None,
             run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> tuple[bool, str]:
    """Opens `url` in the default browser in the desktop session. (ok, what happened)."""
    if os.environ.get("WSL_DISTRO_NAME"):
        from utils.cli_platform import open_url as wsl_open   # WSL: wslview or explorer.exe

        return wsl_open(url) == 0, "wsl"
    cmd = open_command(url)
    if cmd is None:
        return False, "no xdg-open, gio or open on PATH"
    e = dict(session_env() if env is None else env)
    if token:
        e["XDG_ACTIVATION_TOKEN"] = token          # Wayland: lets the browser raise its window (xdg-activation)
        e["DESKTOP_STARTUP_ID"] = token            # X11's startup notification
    try:
        r = run(cmd, env=e, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as ex:
        return False, f"{cmd[0]}: {ex}"
    if r.returncode != 0:
        return False, f"{cmd[0]} exited {r.returncode}: {(r.stderr or r.stdout).strip()[-300:]}"
    return True, cmd[0]
