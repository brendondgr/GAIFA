"""Plan phone-access 1.1: this machine on its tailnet, read from `tailscale status --json` with a fake runner."""

from __future__ import annotations

import json

import pytest

from utils.config import ConfigError, LanCfg, load
from utils.lan import tailscale
from utils.lan.tailscale import parse
from utils.lan.tailscale import status as real_status

NAME = "box.tail1234.ts.net"


def sample(**over):
    d = {"BackendState": "Running", "TailscaleIPs": ["100.101.102.103", "fd7a:115c:a1e0::1"],
         "Self": {"DNSName": NAME + ".", "HostName": "box", "TailscaleIPs": ["100.101.102.103", "fd7a:115c:a1e0::1"]},
         "CurrentTailnet": {"Name": "someone", "MagicDNSSuffix": "tail1234.ts.net", "MagicDNSEnabled": True},
         "CertDomains": [NAME], "Peer": {"a": {}, "b": {}}}
    d.update(over)
    return d


def runner(status: dict | None, prefs: dict | None = None, code: int = 0):
    calls = []

    def run(args):
        calls.append(args)
        if args[1] == "status":
            return (code, json.dumps(status) if status is not None else "", "" if code == 0 else "failed to connect to local tailscaled")
        if args[1:3] == ["debug", "prefs"]:
            return (0, json.dumps(prefs), "") if prefs is not None else (1, "", "no")
        raise AssertionError(args)
    run.calls = calls
    return run


def test_a_running_tailnet_with_https():
    t = parse(sample())
    assert t.up and t.name == NAME and t.magicdns and t.https and t.peers == 2
    assert t.ips == ("100.101.102.103", "fd7a:115c:a1e0::1")


def test_https_certificates_off_and_no_magicdns():
    t = parse(sample(CertDomains=None))
    assert t.up and t.name == NAME and not t.https
    t = parse(sample(CurrentTailnet={"MagicDNSEnabled": False}))
    assert t.up and t.name is None and not t.magicdns and not t.https


@pytest.mark.parametrize("state, fix", [("NeedsLogin", "sudo tailscale up"), ("Stopped", "tailscale up"),
                                        ("Starting", "sudo systemctl enable --now tailscaled")])
def test_not_running_says_how_to_fix(state, fix):
    t = parse({"BackendState": state})
    assert not t.up and t.problem and t.fix == fix and t.name is None


def test_status_reads_the_operator(monkeypatch):
    monkeypatch.setattr(tailscale.getpass, "getuser", lambda: "me")
    monkeypatch.setattr(tailscale.os, "geteuid", lambda: 1000)
    assert real_status(runner(sample(), {"OperatorUser": "me"})).operator is True
    assert real_status(runner(sample(), {"OperatorUser": "someone"})).operator is False
    assert real_status(runner(sample(), None)).operator is None
    run = runner({"BackendState": "NeedsLogin"})
    assert real_status(run).operator is None and len(run.calls) == 1        # no prefs read when it isn't up


def test_status_when_the_daemon_or_the_command_is_missing(monkeypatch):
    t = real_status(runner(None, code=1))
    assert not t.up and "failed to connect" in t.problem
    monkeypatch.setattr(tailscale.shutil, "which", lambda _: None)
    t = real_status()
    assert not t.up and "isn't installed" in t.problem and t.fix.startswith("https://tailscale.com")


def test_the_setting(tmp_path):
    assert LanCfg().tailscale is False
    f = tmp_path / "config.toml"
    f.write_text("[hub.lan]\nenabled = true\ntailscale = true\n")
    assert load(f).hub.lan.tailscale is True
    f.write_text("[hub.lan]\ntailscale = \"yes please\"\n")
    with pytest.raises(ConfigError):
        load(f)


def test_the_ranges_pass_the_allow_check():
    from utils.lan.addresses import check_cidr

    assert [check_cidr(r) for r in tailscale.RANGES] == list(tailscale.RANGES)
