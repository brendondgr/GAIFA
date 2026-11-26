"""Plan phone-access 2.4: a one-time code signs a phone in without the password."""

from __future__ import annotations

import httpx

from utils.lan.pair import CODE_S, Pairing
from utils.tests.lan.test_guard import HOST, PASSWORD, PHONE, app, device, signed_in  # noqa: F401 - the fixture


def test_a_code_works_once_and_runs_out():
    t = [1000.0]
    p = Pairing(clock=lambda: t[0])
    a = p.new()
    assert len(a["code"]) >= 16 and a["expires"] == 1000 + CODE_S
    assert p.take(a["code"]) and not p.take(a["code"])
    b = p.new()
    t[0] += CODE_S + 1
    assert not p.take(b["code"]) and p.waiting == 0
    assert not p.take("") and not p.take(None) and not p.take("x" * 500)
    for _ in range(20):
        p.new()
    assert p.waiting == 8                                                # the oldest go


def here(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 5)), base_url="http://127.0.0.1:7000")


async def test_pairing_a_phone(app):
    async with here(app) as h:
        r = await h.post("/api/lan/pair-code")
        assert r.status_code == 200, r.text
        made = r.json()
        assert made["url"].endswith("/pair#" + made["code"]) and made["expires"] > 0
    async with device(app) as phone:
        page = await phone.get("/pair")
        assert page.status_code == 200 and "location.hash" in page.text and page.headers["referrer-policy"] == "no-referrer"
        r = await phone.post("/api/lan/pair", json={"code": made["code"]}, headers={"Origin": f"http://{HOST}", "User-Agent": "Chrome/140 Android"})
        assert r.status_code == 200 and "httponly" in r.headers["set-cookie"].lower()
        assert (await phone.get("/api/sessions")).status_code == 200          # signed in
        again = await phone.post("/api/lan/pair", json={"code": made["code"]}, headers={"Origin": f"http://{HOST}"})
        assert again.status_code == 401 and again.json()["code"] == "wrong_code"
    lan = app.state.hub.lan
    devices = lan.auth.devices()
    assert len(devices) == 1 and devices[0]["label"] == "Chrome on Android" and devices[0]["addr"] == PHONE
    assert lan.auth.sign_out(devices[0]["id"])


async def test_codes_are_made_on_this_machine_only_and_wrong_ones_lock_out(app):
    c = await signed_in(app)
    try:
        r = await c.post("/api/lan/pair-code", headers={"Origin": f"http://{HOST}"})
        assert r.status_code == 403 and r.json()["code"] == "this_machine_only"
    finally:
        await c.aclose()
    async with device(app, "192.168.1.77") as other:
        codes = []
        for _ in range(6):
            r = await other.post("/api/lan/pair", json={"code": "not-a-real-code-at-all"}, headers={"Origin": f"http://{HOST}"})
            codes.append(r.status_code)
        assert codes[0] == 401 and codes[-1] == 429


async def test_no_code_while_closed_to_the_network(app):
    from utils.config import LanCfg

    app.state.hub.lan.reconfigure(LanCfg(enabled=False))
    async with here(app) as h:
        r = await h.post("/api/lan/pair-code")
        assert r.status_code == 409 and r.json()["code"] == "lan_off"
