"""GAIFA from other devices on your network (plan lan-access): off by default.

With `[hub.lan] enabled` and a password set, the hub listens on every address (plan 1.4) and `guard.py` lets in
only devices on this machine's own network that have signed in; this machine (loopback) is never asked anything,
and mods stay on loopback. `Lan` holds what the guard and the routes read: the settings, the networks and names
(found again every 30 s, so a new Wi-Fi address is followed), and the sign-in (`auth.py`).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import ssl
import time
from pathlib import Path
from typing import Any

from utils.lan import addresses
from utils.lan import cert
from utils.lan import tailscale
from utils.lan.auth import Auth
from utils.lan.pair import Pairing

REFRESH_S = 30.0
CERT_CHECK_S = 86400.0                                 # tailscale cert again once a day (it renews 30 days early)
CERT_ALERT = "lan_tailscale_cert"
log = logging.getLogger(__name__)


class Lan:
    def __init__(self, cfg: Any, state_dir: Path, hub_port: int, ifaces: list[addresses.Iface] | None = None,
                 tailnet: tailscale.Tailnet | None = None) -> None:
        self.cfg = cfg                                    # utils.config.LanCfg
        self.hub_port = hub_port
        self.auth = Auth(state_dir / "lan", session_days=cfg.session_days)
        self.pairing = Pairing()                          # one-time codes that sign a phone in (phone-access 2.4)
        self.listening = False                            # app.py bound the network sockets
        self.https_listening = False                      # app.py serves HTTPS on https_port (Phase 3)
        self._fixed = ifaces                              # tests
        self.tailnet = tailnet                            # this machine on its tailnet (phone-access 1.1), read by watch()
        self._watch: asyncio.Task[Any] | None = None
        self.tls_dir = state_dir / "lan" / "tls"
        self.alerts: Any = None                           # hub.alerts, from start()
        self.ts_ctx: ssl.SSLContext | None = None         # the tailnet name's certificate (phone-access 1.3), served by sni()
        self.ts_name: str | None = None
        self.ts_cert: dict[str, Any] = {"name": None, "ends": None, "problem": None, "fix": None}
        self._cert_at = 0.0
        self._at = 0.0
        self._nets: list[addresses.Net] = []
        self._hosts: set[str] = set()

    # ---- the tailnet (phone-access 1.1) -------------------------------------------------------

    async def refresh_tailnet(self) -> tailscale.Tailnet:
        self.tailnet = await asyncio.to_thread(tailscale.status)
        self._at = 0.0
        return self.tailnet

    async def start(self, alerts: Any = None) -> None:
        """Reads the tailnet once (so its name is a known Host from the first request), then every REFRESH_S; the
        tailnet name's certificate in the same task (it may take a minute the first time)."""
        self.alerts = alerts
        try:
            await asyncio.wait_for(self.refresh_tailnet(), tailscale.TIMEOUT_S * 2)
        except Exception:  # noqa: BLE001 - Tailscale never stops the hub
            log.warning("couldn't read Tailscale's status", exc_info=True)
        self._watch = asyncio.create_task(self._loop())

    async def _loop(self) -> None:
        while True:
            try:
                if self.cert_due():
                    await self.renew_cert()
            except Exception:  # noqa: BLE001
                log.warning("Tailscale's certificate", exc_info=True)
            await asyncio.sleep(REFRESH_S)
            try:
                await self.refresh_tailnet()
            except Exception:  # noqa: BLE001
                log.warning("couldn't read Tailscale's status", exc_info=True)

    # ---- the tailnet name's certificate (phone-access 1.3) -----------------------------------

    def cert_due(self) -> bool:
        t = self.tailnet
        if not self.tailnet_on or t is None or not t.up or not t.name:
            return False
        return t.name != self.ts_name or time.monotonic() - self._cert_at > CERT_CHECK_S or not self._cert_at

    async def renew_cert(self) -> dict[str, Any]:
        """`tailscale cert` (renewed by Tailscale when due) and the context `sni()` serves; a failure keeps what was
        served and raises an alert with the fix."""
        self._cert_at = time.monotonic()
        t = self.tailnet
        try:
            crt, key = await asyncio.to_thread(tailscale.cert, t, self.tls_dir)
            ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
            ctx.load_cert_chain(str(crt), str(key))
        except (tailscale.TailscaleError, OSError, ssl.SSLError) as e:
            self.ts_cert = {**self.ts_cert, "name": t.name if t else None, "problem": str(e), "fix": getattr(e, "fix", None)}
            if self.alerts is not None:
                self.alerts.set(CERT_ALERT, "warn", f"Your phone gets no trusted certificate for {t.name if t else 'GAIFA'}: {e}"
                                + (f" Fix: {e.fix}" if getattr(e, "fix", None) else ""),
                                action={"label": "Network", "route": "#/settings/general"})
            return self.ts_cert
        self.ts_ctx, self.ts_name = ctx, t.name
        cur = cert._current(crt)
        self.ts_cert = {"name": t.name, "ends": cur[1] if cur else None, "problem": None, "fix": None}
        if self.alerts is not None:
            self.alerts.clear(CERT_ALERT)
        return self.ts_cert

    def sni(self, sslobj: ssl.SSLObject | ssl.SSLSocket, server_name: str | None, _ctx: ssl.SSLContext) -> None:
        """The HTTPS listener's SNI callback: the tailnet name gets Tailscale's certificate, anything else GAIFA's own."""
        if server_name and self.ts_ctx is not None and self.tailnet_on and server_name.lower() == self.ts_name:
            sslobj.context = self.ts_ctx

    async def close(self) -> None:
        if self._watch is not None:
            self._watch.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._watch
            self._watch = None

    @property
    def tailnet_on(self) -> bool:
        """Tailnet devices may sign in: `[hub.lan] tailscale` on (with `enabled`)."""
        return bool(self.cfg.enabled and getattr(self.cfg, "tailscale", False))

    def _tailnet_hosts(self) -> list[str]:
        t = self.tailnet
        if not self.tailnet_on or t is None or not t.up:
            return []
        return [*([t.name] if t.name else []), *t.ips]

    def reconfigure(self, cfg: Any) -> None:
        self.cfg = cfg
        self.auth.session_days = cfg.session_days
        self._at = 0.0

    @property
    def on(self) -> bool:
        """Devices on the network may sign in: turned on, with a password, and listening."""
        return bool(self.cfg.enabled and self.listening and self.auth.has_password())

    @property
    def https_port(self) -> int | None:
        return self.cfg.https_port if self.https_listening else None

    def _refresh(self) -> None:
        if self._fixed is None and time.monotonic() - self._at < REFRESH_S and self._at:
            return
        ifaces = self._fixed if self._fixed is not None else addresses.interfaces()
        self._nets = addresses.networks([*self.cfg.allow, *(tailscale.RANGES if self.tailnet_on else ())], ifaces)
        self._hosts = addresses.host_names([*self.cfg.names, *self._tailnet_hosts()], ifaces)
        self._at = time.monotonic()

    def is_local(self, client: str | None) -> bool:
        self._refresh()
        return addresses.is_local(client, self._nets)

    def hosts(self) -> set[str]:
        self._refresh()
        return self._hosts

    def ports(self) -> set[int]:
        return {self.hub_port, *([self.https_port] if self.https_port else [])}

    def urls(self) -> list[str]:
        ifaces = self._fixed if self._fixed is not None else addresses.interfaces()
        out = addresses.urls(self.hub_port, self.https_port, self.cfg.names, ifaces)
        t = self.tailnet
        if self.tailnet_on and t is not None and t.up and t.name:      # the tailnet name first: it works from anywhere
            out = [*([f"https://{t.name}:{self.https_port}"] if self.https_port else []), f"http://{t.name}:{self.hub_port}", *out]
        return out

    def status(self) -> dict[str, Any]:
        return {"enabled": self.cfg.enabled, "listening": self.listening, "on": self.on, "has_password": self.auth.has_password(),
                "urls": self.urls() if self.cfg.enabled else [], "port": self.hub_port, "https": self.cfg.https,
                "https_port": self.cfg.https_port, "allow": list(self.cfg.allow), "names": list(self.cfg.names),
                "session_days": self.cfg.session_days, "devices": self.auth.devices(), "https_listening": self.https_listening,
                "ca_fingerprint": cert.fingerprint(self.auth.folder.parent),
                "tailscale": bool(getattr(self.cfg, "tailscale", False)), "tailnet": self.tailnet.as_dict() if self.tailnet else None,
                "tailnet_cert": dict(self.ts_cert) if self.ts_cert.get("name") else None}
