"""Plan phone-access 2.1: the app's manifest and icons, linked from the page."""

from __future__ import annotations

import json
import struct
from pathlib import Path

WEB = Path(__file__).resolve().parents[3] / "web"


def png_size(p: Path) -> tuple[int, int]:
    head = p.read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n", p
    return struct.unpack(">II", head[16:24])


def test_the_manifest_makes_an_installable_app():
    m = json.loads((WEB / "manifest.webmanifest").read_text())
    assert m["name"] == "GAIFA" and m["display"] == "standalone" and m["scope"] == "/" and m["start_url"].startswith("/")
    assert m["background_color"] and m["theme_color"]
    sizes = {(i["sizes"], i.get("purpose", "any")) for i in m["icons"]}
    assert {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= sizes
    for i in m["icons"]:
        w, h = png_size(WEB / i["src"].lstrip("/"))
        assert f"{w}x{h}" == i["sizes"], i["src"]
    for s in m.get("shortcuts", []):
        assert s["url"].startswith("/#/")
    assert "/#/chat/pending" in {s["url"] for s in m["shortcuts"]}      # phone-access 3.2: Needs you


def test_the_page_links_it():
    head = (WEB / "Hub.dc.html").read_text().split("<x-dc>")[0]
    assert '<link rel="manifest" href="/manifest.webmanifest">' in head
    assert png_size(WEB / "icons" / "apple-touch-icon.png") == (180, 180)
    assert (WEB / "sw.js").is_file() and (WEB / "offline.html").is_file()
