"""What keeps GAIFA reachable from your phone (plan phone-access 1.4): each check says whether it holds and, when it
doesn't, the command that fixes it. GAIFA runs none of them: the `sudo` ones and the tailnet's switches are yours.

`checks(lan)` → `[{id, ok, title, detail, fix}]`, where `ok` is True, False or None (couldn't tell). It runs
commands (`firewall-cmd`, `loginctl`, `systemctl`, `gsettings`), so callers run it in a thread.
"""

from __future__ import annotations

import configparser
import getpass
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

from utils.lan import tailscale

Run = Callable[[list[str]], tuple[int, str]]
ADMIN_DNS = "https://login.tailscale.com/admin/dns"


def _run(args: list[str]) -> tuple[int, str]:
    if shutil.which(args[0]) is None:
        return 127, ""
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""
    return r.returncode, (r.stdout or "").strip()


def check(id: str, ok: bool | None, title: str, detail: str = "", fix: str | None = None) -> dict[str, Any]:
    return {"id": id, "ok": ok, "title": title, "detail": detail, "fix": fix if ok is not True else None}


def tailnet_checks(t: tailscale.Tailnet | None, cert: dict[str, Any] | None) -> list[dict[str, Any]]:
    if t is None or not t.up:
        return [check("tailscale", False, "Tailscale runs here", (t.problem if t else None) or "not read yet", t.fix if t else None)]
    out = [check("tailscale", True, "Tailscale runs here", f"{t.peers} other device(s) on your tailnet"),
           check("magicdns", t.magicdns, "MagicDNS is on", t.name or "no name for this machine", f"turn on MagicDNS: {ADMIN_DNS}"),
           check("https", t.https, "HTTPS Certificates are on", "a real certificate for the name, no warning on the phone",
                 f"turn on HTTPS Certificates: {ADMIN_DNS}"),
           check("operator", t.operator, "GAIFA may run tailscale cert", "without root",
                 "sudo tailscale set --operator=$USER")]
    if cert and cert.get("name") and tailscale.cert_problem(t) is None:     # else the switch above already says why
        ok = cert.get("problem") is None and bool(cert.get("ends"))
        out.append(check("cert", ok, "The certificate", cert.get("problem") or "valid", cert.get("fix")))
    return out


def _ranges(spec: str) -> list[tuple[int, int, str]]:
    out = []
    for item in spec.split():
        m = re.fullmatch(r"(\d+)(?:-(\d+))?/(tcp|udp|sctp|dccp)", item)
        if m:
            out.append((int(m.group(1)), int(m.group(2) or m.group(1)), m.group(3)))
    return out


def firewall(ports: list[int], iface: str = "tailscale0", run: Run = _run) -> dict[str, Any]:
    """firewalld: the zone the tailnet interface falls in, and whether it lets the ports in."""
    title = "The firewall lets the tailnet in"
    code, state = run(["firewall-cmd", "--state"])
    if code == 127:
        return check("firewall", None, title, "no firewalld here; if another firewall runs, open TCP " + ", ".join(map(str, ports)))
    if state != "running":
        return check("firewall", True, title, "firewalld isn't running")
    code, zone = run(["firewall-cmd", f"--get-zone-of-interface={iface}"])
    if code != 0 or not zone or zone == "no zone":
        code, zone = run(["firewall-cmd", "--get-default-zone"])
        if code != 0 or not zone:
            return check("firewall", None, title, "couldn't read firewalld's zones")
    code, target = run(["firewall-cmd", f"--zone={zone}", "--get-target"])
    if target in ("ACCEPT", "trusted") or zone == "trusted":
        return check("firewall", True, title, f"{iface} is in the {zone} zone, which accepts everything")
    _, open_ports = run(["firewall-cmd", f"--zone={zone}", "--list-ports"])
    spans = _ranges(open_ports)
    shut = [p for p in ports if not any(lo <= p <= hi and proto == "tcp" for lo, hi, proto in spans)]
    if not shut:
        return check("firewall", True, title, f"{iface} is in the {zone} zone, which opens " + ", ".join(map(str, ports)))
    adds = " ".join(f"--add-port={p}/tcp" for p in shut)
    return check("firewall", False, title, f"the {zone} zone doesn't open " + ", ".join(map(str, shut)),
                 f"sudo firewall-cmd --permanent --zone={zone} {adds} && sudo firewall-cmd --reload")


def linger(run: Run = _run, user: str | None = None) -> dict[str, Any]:
    user = user or getpass.getuser()
    title = "GAIFA starts after a reboot without you logging in"
    code, out = run(["loginctl", "show-user", user, "-p", "Linger", "--value"])
    if code == 127:
        return check("linger", None, title, "no loginctl here")
    if out == "yes":
        return check("linger", True, title, "your user's services start at boot (linger)")
    return check("linger", False, title, "gaifa.service waits until you log in", f"sudo loginctl enable-linger {user}")


def _kde_suspends(home: Path) -> bool | None:
    f = home / ".config" / "powerdevilrc"
    if not f.is_file():
        return None
    cp = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        cp.read_string("".join(line.replace("][", "/") for line in f.read_text().splitlines(True)))
    except configparser.Error:
        return None
    sec = "[AC/SuspendAndShutdown]".strip("[]")
    if not cp.has_section(sec) or not cp.has_option(sec, "AutoSuspendAction"):
        return True                                    # Plasma's default on AC: suspend after 15 minutes
    return cp.get(sec, "AutoSuspendAction").strip() != "0"


def suspend(run: Run = _run, home: Path | None = None) -> dict[str, Any]:
    """Whether the machine goes to sleep on its own when idle (on mains power)."""
    title = "The computer stays awake"
    fix = "turn off sleeping when idle (on AC power) in the system's power settings"
    code, out = run(["systemctl", "is-enabled", "suspend.target"])
    if out == "masked":
        return check("suspend", True, title, "suspend is masked")
    home = home or Path(os.path.expanduser("~"))
    kde = _kde_suspends(home)
    if kde is not None:
        return check("suspend", not kde, title, "Plasma never suspends on AC power" if not kde else "Plasma suspends when idle on AC power", fix)
    code, out = run(["gsettings", "get", "org.gnome.settings-daemon.plugins.power", "sleep-inactive-ac-type"])
    if code == 0 and out:
        sleeps = out.strip("'") != "nothing"
        return check("suspend", not sleeps, title, "GNOME suspends when idle on AC power" if sleeps else "GNOME never suspends on AC power", fix)
    return check("suspend", None, title, "couldn't tell; if it sleeps when idle, your phone can't reach it", fix)


def checks(lan: Any, run: Run = _run) -> list[dict[str, Any]]:
    ports = [lan.hub_port, *([lan.cfg.https_port] if lan.cfg.https != "off" else [])]
    return [*tailnet_checks(lan.tailnet, lan.ts_cert), firewall(ports, run=run), linger(run), suspend(run)]
