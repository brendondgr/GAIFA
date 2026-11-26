"""Plan phone-access 1.3: a real certificate for this machine's tailnet name, from `tailscale cert`, and the HTTPS
listener serving it by name (SNI) beside GAIFA's own."""

from __future__ import annotations

import socket
import ssl
import threading
from pathlib import Path

import pytest

from utils.config import LanCfg
from utils.lan import Lan, cert, tailscale
from utils.lan.tailscale import Tailnet, TailscaleError

NAME = "box.tail1234.ts.net"
READY = Tailnet(name=NAME, ips=("100.101.102.103",), magicdns=True, https=True, operator=True)


class FakeAlerts:
    def __init__(self):
        self.now: dict[str, str] = {}

    def set(self, id, level, text, service=None, action=None):
        self.now[id] = text

    def clear(self, id):
        return self.now.pop(id, None) is not None


def make_cert(folder: Path, name: str, stem: str) -> tuple[Path, Path]:
    """A self-signed certificate for `name` (openssl), as ts.crt/ts.key or any stem."""
    folder.mkdir(parents=True, exist_ok=True)
    crt, key = folder / f"{stem}.crt", folder / f"{stem}.key"
    cert._run("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", str(key),
              "-out", str(crt), "-days", "90", "-subj", f"/CN={name}", "-addext", f"subjectAltName=DNS:{name}")
    return crt, key


def runner_writing(folder: Path | None, code: int = 0, err: str = ""):
    calls = []

    def run(args):
        calls.append(args)
        if code == 0 and folder is not None:
            crt = Path(args[args.index("--cert-file") + 1])
            key = Path(args[args.index("--key-file") + 1])
            c, k = make_cert(folder / "made", args[-1], "x")
            crt.write_bytes(c.read_bytes())
            key.write_bytes(k.read_bytes())
        return code, "", err
    run.calls = calls
    return run


@pytest.mark.parametrize("t, words, fix", [
    (Tailnet(problem="Tailscale isn't logged in on this machine", fix="sudo tailscale up"), "logged in", "sudo tailscale up"),
    (Tailnet(name=None, magicdns=False), "MagicDNS", "admin/dns"),
    (Tailnet(name=NAME, magicdns=True, https=False), "HTTPS Certificates", "admin/dns"),
    (Tailnet(name=NAME, magicdns=True, https=True, operator=False), "may not run", "--operator=$USER"),
])
def test_what_stops_tailscale_cert(tmp_path, t, words, fix):
    run = runner_writing(tmp_path)
    with pytest.raises(TailscaleError) as e:
        tailscale.cert(t, tmp_path / "tls", run)
    assert words in str(e.value) and fix in (e.value.fix or "") and run.calls == []


@pytest.mark.skipif(not cert.available(), reason="needs the openssl command")
def test_tailscale_cert_writes_the_files(tmp_path):
    run = runner_writing(tmp_path)
    crt, key = tailscale.cert(READY, tmp_path / "tls", run)
    assert crt.name == "ts.crt" and key.name == "ts.key" and (key.stat().st_mode & 0o777) == 0o600
    args = run.calls[0]
    assert args[:2] == ["tailscale", "cert"] and args[-1] == NAME and "--min-validity" in args and "720h" in args
    assert not list((tmp_path / "tls").glob(".ts.*.new"))


def test_a_failed_tailscale_cert_says_why(tmp_path):
    with pytest.raises(TailscaleError) as e:
        tailscale.cert(READY, tmp_path / "tls", runner_writing(None, 1, "500 Internal Server Error: Access denied: cert access denied"))
    assert "Access denied" in str(e.value) and e.value.fix == "sudo tailscale set --operator=$USER"
    assert not (tmp_path / "tls" / "ts.crt").exists()


@pytest.mark.skipif(not cert.available(), reason="needs the openssl command")
async def test_the_hub_renews_when_due_and_alerts_on_failure(tmp_path, monkeypatch):
    lan = Lan(LanCfg(enabled=True, tailscale=True), tmp_path, 7000, ifaces=[], tailnet=READY)
    alerts = FakeAlerts()
    lan.alerts = alerts
    calls = []

    def fake_cert(t, folder):
        calls.append(t.name)
        if len(calls) == 2:
            raise TailscaleError("tailscale cert failed: rate limited", None)
        return make_cert(folder, t.name, "ts")

    monkeypatch.setattr(tailscale, "cert", fake_cert)
    assert lan.cert_due()
    st = await lan.renew_cert()
    assert st["name"] == NAME and st["problem"] is None and st["ends"] and lan.ts_ctx is not None
    assert not lan.cert_due()                                          # checked: not again for a day
    ctx = lan.ts_ctx
    st = await lan.renew_cert()
    assert "rate limited" in st["problem"] and lan.ts_ctx is ctx       # a failure keeps what was served
    assert "rate limited" in alerts.now["lan_tailscale_cert"]
    await lan.renew_cert()
    assert "lan_tailscale_cert" not in alerts.now
    assert lan.status()["tailnet_cert"]["name"] == NAME
    lan.reconfigure(LanCfg(enabled=True, tailscale=False))
    assert not lan.cert_due()


def _handshake(ctx: ssl.SSLContext, name: str) -> str:
    """The server certificate's subject CN a client sees when it asks for `name`."""
    a, b = socket.socketpair()
    server = ctx.wrap_socket(a, server_side=True, do_handshake_on_connect=False)
    t = threading.Thread(target=lambda: _quiet(server.do_handshake), daemon=True)
    t.start()
    client = ssl.create_default_context()
    client.check_hostname = False
    client.verify_mode = ssl.CERT_NONE
    c = client.wrap_socket(b, server_hostname=name)
    der = c.getpeercert(binary_form=True)
    t.join(5)
    c.close()
    server.close()
    from cryptography import x509

    return x509.load_der_x509_certificate(der).subject.rfc4514_string()


def _quiet(fn):
    try:
        fn()
    except (ssl.SSLError, OSError):
        pass


@pytest.mark.skipif(not cert.available(), reason="needs the openssl command")
async def test_sni_serves_the_tailnet_certificate_by_name(tmp_path, monkeypatch):
    pytest.importorskip("cryptography")
    own_crt, own_key = make_cert(tmp_path / "own", "gaifa-own", "server")
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(str(own_crt), str(own_key))
    lan = Lan(LanCfg(enabled=True, tailscale=True), tmp_path, 7000, ifaces=[], tailnet=READY)
    ctx.sni_callback = lan.sni
    assert _handshake(ctx, NAME) == "CN=gaifa-own"                     # none yet: GAIFA's own
    monkeypatch.setattr(tailscale, "cert", lambda t, folder: make_cert(folder, t.name, "ts"))
    await lan.renew_cert()
    assert _handshake(ctx, NAME) == f"CN={NAME}"
    assert _handshake(ctx, "192-168-1-19.example") == "CN=gaifa-own"
    monkeypatch.setattr(tailscale, "cert", lambda t, folder: make_cert(folder, "renewed." + t.name, "ts"))
    await lan.renew_cert()                                             # a renewed certificate, no restart
    assert _handshake(ctx, NAME) == f"CN=renewed.{NAME}"
    lan.reconfigure(LanCfg(enabled=True, tailscale=False))
    assert _handshake(ctx, NAME) == "CN=gaifa-own"
