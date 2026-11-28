"""desktop-notifications 4.1: [desktop] in GET/PUT /api/settings and /defaults: the defaults, a save written to
config.toml and applied at once (the notifier reads hub.config), bad values refused, defaults leave the file alone."""

from __future__ import annotations

import tomllib

import httpx

from utils.config import DesktopCfg
from utils.tests.settings.test_settings import _file

DEFAULTS = {"enabled": True, "chats": True, "failed": True, "finished": "long", "finished_after_s": 30, "mod_alerts": True,
            "startup": True, "seconds": 10, "sound": "message-new-instant", "when_watching": False}


def test_defaults():
    assert DesktopCfg().model_dump() == DEFAULTS


async def test_saved_in_config_toml(rig, serve):
    served = await serve()
    async with httpx.AsyncClient(base_url=served.url) as c:
        assert (await c.get("/api/settings")).json()["desktop"] == DEFAULTS
        assert (await c.get("/api/settings/defaults")).json()["desktop"] == DEFAULTS
        r = await c.put("/api/settings", json={"desktop": {"finished": "all", "sound": "bell", "seconds": 20}})
        assert r.status_code == 200, r.text
        assert tomllib.loads(_file(served))["desktop"] == {"finished": "all", "sound": "bell", "seconds": 20}
        assert served.hub.desktop.cfg.sound == "bell"                      # the notifier follows at once
        for bad in ({"finished": "sometimes"}, {"seconds": 0}, {"seconds": 500}, {"sound": "../../x"}, {"enabled": "yes please"}):
            assert (await c.put("/api/settings", json={"desktop": bad})).status_code == 422, bad
        r = await c.put("/api/settings", json={"desktop": {"enabled": False}})
        assert (await c.get("/api/desktop/status")).json()["off"] == "turned off in Settings"
        await c.put("/api/settings", json={"desktop": DEFAULTS})
        assert "desktop" not in tomllib.loads(_file(served))
