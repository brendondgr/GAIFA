"""phone-access 3.1: `[ui.phone]`, Chat on a phone as chosen on the /lab page: served with its defaults, saved in part
(only what differs from the defaults is written), refused when not one of its choices, and the /lab page itself."""

from __future__ import annotations

import tomllib
from pathlib import Path

import httpx

from utils.tests.settings.test_settings import _file, _hub

WEB = Path(__file__).resolve().parents[3] / "web"
PHONE = {"width": 760, "home": "chat", "swipe": True, "menus": "sheet", "buttons": 48, "dock": "row", "needs_you": "both",
         "one_tap": True, "text": 16}


async def test_phone_round_trip(rig, serve):
    served = await _hub(rig, serve, "# mine\n[ui]\ntheme = \"dark\"\n")
    async with httpx.AsyncClient(base_url=served.url) as c:
        assert (await c.get("/api/settings")).json()["ui"]["phone"] == PHONE
        assert (await c.get("/api/settings/defaults")).json()["ui"]["phone"] == PHONE
        r = await c.put("/api/settings", json={"ui": {"phone": {"dock": "stacked", "text": 17}}, "base": {"ui": {"phone": PHONE}}})
        assert r.status_code == 200, r.text
        assert r.json()["settings"]["ui"]["phone"] == {**PHONE, "dock": "stacked", "text": 17}
        cfg = tomllib.loads(_file(served))
        assert cfg["ui"]["phone"] == {"dock": "stacked", "text": 17} and cfg["ui"]["theme"] == "dark" and "# mine" in _file(served)
        await c.put("/api/settings", json={"ui": {"phone": {"home": "list"}}})        # a part changes only that part
        assert tomllib.loads(_file(served))["ui"]["phone"] == {"dock": "stacked", "text": 17, "home": "list"}
        await c.put("/api/settings", json={"ui": {"phone": PHONE}})                   # all back to the defaults: the table goes
        assert "phone" not in tomllib.loads(_file(served))["ui"]
        assert served.hub.config.ui.phone.home == "chat"


async def test_bad_phone_values_are_refused(rig, serve):
    served = await _hub(rig, serve)
    async with httpx.AsyncClient(base_url=served.url) as c:
        for phone, field in (({"width": 500}, "ui.phone.width"), ({"home": "grid"}, "ui.phone.home"), ({"buttons": 40}, "ui.phone.buttons"),
                             ({"text": 20}, "ui.phone.text"), ({"extra": 1}, "ui.phone.extra")):
            r = await c.put("/api/settings", json={"ui": {"phone": phone}})
            assert r.status_code == 422 and r.json()["code"] == "invalid_config", phone
            assert r.json()["data"]["field"] == field
        assert "phone" not in _file(served)


async def test_the_lab_page(make_app, root):
    (root / "web").symlink_to(WEB)
    app = make_app()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://hub") as c:
            r = await c.get("/lab")
            assert r.status_code == 200 and "Phone layout lab" in r.text and '<script type="module" src="/lab.js">' in r.text
            assert r.headers["cache-control"] == "no-cache"
            js = await c.get("/lab.js")
            assert js.status_code == 200 and "frameUrl" in js.text
