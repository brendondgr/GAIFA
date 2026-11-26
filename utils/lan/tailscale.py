"""Your phone from anywhere (plan phone-access 1.1): this machine on your Tailscale network (a tailnet).

GAIFA never runs `sudo` and never changes the tailnet's settings: it reads `tailscale status --json` (and the
operator from `tailscale debug prefs`) and says what is missing, with the command to fix it. With `[hub.lan]
tailscale` on, the guard lets the tailnet's addresses in (`RANGES`) and accepts this machine's tailnet name as a
`Host`; devices still sign in. No proxy goes in front of the hub (`tailscale serve`, Funnel): the guard decides who
you are from the connection's address, and a proxy on this machine would arrive as loopback.

`status()` runs the command (a few milliseconds; callers run it in a thread). `parse()` is the pure part.
"""

from __future__ import annotations

import getpass
import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable

#: every tailnet's addresses (Tailscale's CGNAT range and its IPv6 prefix)
RANGES = ("100.64.0.0/10", "fd7a:115c:a1e0::/48")
TIMEOUT_S = 5.0

Run = Callable[[list[str]], tuple[int, str, str]]


def _run(args: list[str]) -> tuple[int, str, str]:
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, "", str(e)
    return r.returncode, r.stdout, r.stderr


@dataclass(frozen=True)
class Tailnet:
    """This machine on its tailnet. `problem` says why it can't be used (not installed, logged out, stopped)."""
    name: str | None = None                            # box.tail1234.ts.net (MagicDNS)
    ips: tuple[str, ...] = ()
    magicdns: bool = False
    https: bool = False                                # HTTPS Certificates are on for the tailnet (tailscale cert works)
    operator: bool | None = None                       # this user may run `tailscale cert` without root; None: unknown
    problem: str | None = None
    fix: str | None = None
    peers: int = 0
    extra: dict[str, Any] = field(default_factory=dict, compare=False)

    @property
    def up(self) -> bool:
        return self.problem is None

    def as_dict(self) -> dict[str, Any]:
        return {"up": self.up, "name": self.name, "ips": list(self.ips), "magicdns": self.magicdns, "https": self.https,
                "operator": self.operator, "problem": self.problem, "fix": self.fix, "peers": self.peers}


def parse(data: dict[str, Any], operator: bool | None = None) -> Tailnet:
    """`tailscale status --json` → Tailnet."""
    state = data.get("BackendState")
    if state == "NeedsLogin":
        return Tailnet(problem="Tailscale isn't logged in on this machine", fix="sudo tailscale up")
    if state == "Stopped":
        return Tailnet(problem="Tailscale is stopped on this machine", fix="tailscale up")
    if state != "Running":
        return Tailnet(problem=f"Tailscale isn't running ({state or 'no state'})", fix="sudo systemctl enable --now tailscaled")
    me = data.get("Self") or {}
    tn = data.get("CurrentTailnet") or {}
    name = (me.get("DNSName") or "").rstrip(".").lower() or None
    magicdns = bool(tn.get("MagicDNSEnabled", bool(name)))
    certs = [str(c).rstrip(".").lower() for c in data.get("CertDomains") or []]
    ips = tuple(str(i) for i in (data.get("TailscaleIPs") or me.get("TailscaleIPs") or []))
    return Tailnet(name=name if magicdns else None, ips=ips, magicdns=magicdns, https=bool(magicdns and name and name in certs),
                   operator=operator, peers=len(data.get("Peer") or {}))


def _operator(run: Run) -> bool | None:
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return True
    code, out, _ = run(["tailscale", "debug", "prefs"])
    if code != 0:
        return None
    try:
        user = json.loads(out).get("OperatorUser") or ""
    except ValueError:
        return None
    return user == getpass.getuser()


def status(run: Run | None = None) -> Tailnet:
    """This machine on its tailnet, now."""
    if run is None:
        if shutil.which("tailscale") is None:
            return Tailnet(problem="Tailscale isn't installed on this machine", fix="https://tailscale.com/download/linux")
        run = _run
    code, out, err = run(["tailscale", "status", "--json"])
    if code != 0 and not out.strip():
        return Tailnet(problem=f"tailscale status failed: {(err or '').strip()[:200] or code}",
                       fix="sudo systemctl enable --now tailscaled")
    try:
        data = json.loads(out)
    except ValueError:
        return Tailnet(problem="tailscale status didn't answer in JSON")
    t = parse(data)
    if not t.up:
        return t
    return replace(t, operator=_operator(run))


# ---- a real certificate for the tailnet name (phone-access 1.3) -----------------------------------------------------

#: renew when fewer days than this are left (Let's Encrypt certificates last 90 days)
RENEW_DAYS = 30
CERT_TIMEOUT_S = 120.0


class TailscaleError(Exception):
    def __init__(self, message: str, fix: str | None = None) -> None:
        super().__init__(message)
        self.fix = fix


def cert_problem(t: Tailnet | None) -> tuple[str, str | None] | None:
    """Why `tailscale cert` can't run for this tailnet, with the fix; None when it can."""
    if t is None or not t.up:
        return ((t.problem if t else None) or "Tailscale's state isn't known yet"), (t.fix if t else None)
    if not t.magicdns or not t.name:
        return "MagicDNS is off on your tailnet", "turn on MagicDNS: https://login.tailscale.com/admin/dns"
    if not t.https:
        return "HTTPS Certificates are off on your tailnet", "turn on HTTPS Certificates: https://login.tailscale.com/admin/dns"
    if t.operator is False:
        return "this user may not run tailscale cert", "sudo tailscale set --operator=$USER"
    return None


def cert(t: Tailnet, folder: Path, run: Run | None = None) -> tuple[Path, Path]:
    """`tailscale cert` for this machine's tailnet name into `folder` (ts.crt, ts.key 0600): Tailscale keeps the
    certificate and asks Let's Encrypt for a new one only when fewer than RENEW_DAYS are left."""
    if (why := cert_problem(t)) is not None:
        raise TailscaleError(*why)
    folder.mkdir(parents=True, exist_ok=True)
    crt, key = folder / "ts.crt", folder / "ts.key"
    new_crt, new_key = folder / ".ts.crt.new", folder / ".ts.key.new"
    run = run or (lambda args: _run_long(args))
    code, _, err = run(["tailscale", "cert", "--cert-file", str(new_crt), "--key-file", str(new_key),
                        "--min-validity", f"{RENEW_DAYS * 24}h", str(t.name)])
    if code != 0 or not new_crt.is_file() or not new_key.is_file():
        for p in (new_crt, new_key):
            p.unlink(missing_ok=True)
        msg = (err or "").strip().splitlines()[-1:] or [f"exit {code}"]
        fix = "sudo tailscale set --operator=$USER" if "access denied" in (err or "").lower() else None
        raise TailscaleError(f"tailscale cert failed: {msg[0][:300]}", fix)
    os.chmod(new_key, 0o600)
    os.replace(new_key, key)
    os.replace(new_crt, crt)
    return crt, key


def _run_long(args: list[str]) -> tuple[int, str, str]:
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=CERT_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, "", str(e)
    return r.returncode, r.stdout, r.stderr
