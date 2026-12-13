"""Plan phone-access 1.4: what keeps GAIFA reachable from your phone, each check with its fix (fake commands), the
`/api/lan/tailscale` routes and the doctor's line."""

from __future__ import annotations

import socket
from types import SimpleNamespace

import httpx
import pytest

from utils import doctor
from utils.config import LanCfg
from utils.lan import Lan, addresses, reach
from utils.lan.tailscale import Tailnet

NAME = "box.tail1234.ts.net"
READY = Tailnet(name=NAME, ips=("100.101.102.103",), magicdns=True, https=True, operator=True, peers=2)


def fake(answers: dict[tuple[str, ...], tuple[int, str]]):
    def run(args):
        for k, v in answers.items():
            if tuple(args[:len(k)]) == k:
                return v
        return 127, ""
    return run


def test_firewall_zones_and_ports():
    base = {("firewall-cmd", "--state"): (0, "running"), ("firewall-cmd", "--get-zone-of-interface=tailscale0"): (2, "no zone"),
            ("firewall-cmd", "--get-default-zone"): (0, "FedoraWorkstation"), ("firewall-cmd", "--zone=FedoraWorkstation", "--get-target"): (0, "default")}
    c = reach.firewall([7000, 7443], run=fake({**base, ("firewall-cmd", "--zone=FedoraWorkstation", "--list-ports"): (0, "1025-65535/udp 1025-65535/tcp")}))
    assert c["ok"] is True and "FedoraWorkstation" in c["detail"] and c["fix"] is None
    c = reach.firewall([7000, 7443], run=fake({**base, ("firewall-cmd", "--zone=FedoraWorkstation", "--list-ports"): (0, "7000/tcp 7443/udp")}))
    assert c["ok"] is False and "7443" in c["detail"]
    assert c["fix"] == "sudo firewall-cmd --permanent --zone=FedoraWorkstation --add-port=7443/tcp && sudo firewall-cmd --reload"
    c = reach.firewall([7000], run=fake({("firewall-cmd", "--state"): (0, "running"), ("firewall-cmd", "--get-zone-of-interface=tailscale0"): (0, "trusted"),
                                         ("firewall-cmd", "--zone=trusted", "--get-target"): (0, "ACCEPT")}))
    assert c["ok"] is True and "trusted" in c["detail"]
    assert reach.firewall([7000], run=fake({("firewall-cmd", "--state"): (252, "not running")}))["ok"] is True
    assert reach.firewall([7000], run=fake({}))["ok"] is None


def test_linger():
    assert reach.linger(fake({("loginctl",): (0, "yes")}), "me")["ok"] is True
    c = reach.linger(fake({("loginctl",): (0, "no")}), "me")
    assert c["ok"] is False and c["fix"] == "sudo loginctl enable-linger me"
    assert reach.linger(fake({}), "me")["ok"] is None


def test_suspend_on_plasma_gnome_and_masked(tmp_path):
    cfg = tmp_path / ".config"
    cfg.mkdir()
    (cfg / "powerdevilrc").write_text("[AC][SuspendAndShutdown]\nAutoSuspendAction=0\nAutoSuspendIdleTimeoutSec=1800\n")
    assert reach.suspend(fake({}), tmp_path)["ok"] is True
    (cfg / "powerdevilrc").write_text("[AC][SuspendAndShutdown]\nAutoSuspendAction=1\n")
    c = reach.suspend(fake({}), tmp_path)
    assert c["ok"] is False and "power settings" in c["fix"]
    (cfg / "powerdevilrc").write_text("[AC][Display]\nDimDisplayIdleTimeoutSec=120\n")
    assert reach.suspend(fake({}), tmp_path)["ok"] is False                     # Plasma's default suspends
    gnome = tmp_path / "g"
    gnome.mkdir()
    assert reach.suspend(fake({("gsettings",): (0, "'nothing'")}), gnome)["ok"] is True
    assert reach.suspend(fake({("gsettings",): (0, "'suspend'")}), gnome)["ok"] is False
    assert reach.suspend(fake({}), gnome)["ok"] is None
    assert reach.suspend(fake({("systemctl", "is-enabled", "suspend.target"): (1, "masked")}), tmp_path)["ok"] is True


def test_tailnet_checks():
    assert [c["id"] for c in reach.tailnet_checks(READY, None)] == ["tailscale", "magicdns", "https", "operator"]
    assert all(c["ok"] for c in reach.tailnet_checks(READY, None))
    off = Tailnet(name=NAME, magicdns=True, https=False, operator=None)
    https = {c["id"]: c for c in reach.tailnet_checks(off, None)}
    assert https["https"]["ok"] is False and "admin/dns" in https["https"]["fix"] and https["operator"]["ok"] is None
    down = reach.tailnet_checks(Tailnet(problem="Tailscale isn't logged in on this machine", fix="sudo tailscale up"), None)
    assert len(down) == 1 and down[0]["ok"] is False and down[0]["fix"] == "sudo tailscale up"
    c = reach.tailnet_checks(READY, {"name": NAME, "ends": None, "problem": "tailscale cert failed: rate limited", "fix": None})[-1]
    assert c["id"] == "cert" and c["ok"] is False and "rate limited" in c["detail"]
    no_https = reach.tailnet_checks(off, {"name": NAME, "ends": None, "problem": "HTTPS Certificates are off on your tailnet", "fix": "x"})
    assert "cert" not in [c["id"] for c in no_https]                    # the switch already says why


@pytest.fixture
async def app(make_app, monkeypatch):
    monkeypatch.setattr(reach, "firewall", lambda ports, iface="tailscale0", run=None: reach.check("firewall", True, "The firewall lets the tailnet in"))
    monkeypatch.setattr(reach, "linger", lambda run=None, user=None: reach.check("linger", False, "GAIFA starts after a reboot", "", "sudo loginctl enable-linger me"))
    monkeypatch.setattr(reach, "suspend", lambda run=None, home=None: reach.check("suspend", None, "The computer stays awake"))
    app = make_app(port=7000, extra_hosts=())
    async with app.router.lifespan_context(app):
        lan = app.state.hub.lan
        # This machine's LAN address in the test, not whatever the real Wi-Fi lease is today.
        lan._fixed = addresses.interfaces({"wlp194s0": [(socket.AF_INET, "192.168.1.19", "255.255.255.0")]})
        lan.tailnet = READY
        lan.reconfigure(LanCfg(enabled=True, tailscale=True))
        lan.listening = lan.https_listening = True
        lan.auth.set_password("a long enough password")
        yield app


async def test_the_routes(app, monkeypatch):
    from utils.lan import tailscale

    renewed = []
    monkeypatch.setattr(tailscale, "status", lambda run=None: READY)

    async def fake_renew():
        renewed.append(1)
        return {}
    monkeypatch.setattr(app.state.hub.lan, "renew_cert", fake_renew)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 5)), base_url="http://127.0.0.1:7000") as here:
        r = (await here.get("/api/lan/tailscale")).json()
        assert r["tailscale"] is True and r["on"] is True and r["url"] == f"https://{NAME}:7443"
        assert [c["id"] for c in r["checks"]] == ["tailscale", "magicdns", "https", "operator", "firewall", "linger", "suspend"]
        assert r["ready"] is False                                          # linger is off
        r = (await here.post("/api/lan/tailscale/check")).json()
        assert renewed == [1] and r["tailnet"]["name"] == NAME
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("192.168.1.50", 5)), base_url="http://192.168.1.19:7000") as phone:
        assert (await phone.get("/api/lan/tailscale")).status_code in (401, 403)   # never from the network


async def test_the_doctor_line(app, monkeypatch):
    hub = app.state.hub
    checks = doctor._network(SimpleNamespace(lan=hub.lan, services=None))
    line = [c for c in checks if c["area"] == "what works"]
    assert line and line[0]["level"] == "warn" and "1 thing(s) to fix" in line[0]["title"] and line[0]["fix"] == "sudo loginctl enable-linger me"
    monkeypatch.setattr(reach, "linger", lambda run=None, user=None: reach.check("linger", True, "GAIFA starts after a reboot"))
    line = [c for c in doctor._network(SimpleNamespace(lan=hub.lan, services=None)) if c["area"] == "what works"]
    assert line[0]["level"] == "ok" and NAME in line[0]["detail"]
    hub.lan.reconfigure(LanCfg(enabled=True, tailscale=False))
    assert not [c for c in doctor._network(SimpleNamespace(lan=hub.lan, services=None)) if c["area"] == "what works"]
