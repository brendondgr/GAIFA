"""The `lan` area (plan lan-access 1.3, 2.2): signing in from another device, and the network settings.

    GET    /signin                    the sign-in page (no app code before signing in)
    POST   /api/lan/signin            {password} → the device's cookie; 401 wrong_password, 429 locked
    POST   /api/lan/signout           this device
    GET    /api/lan/status            this machine: on, URLs, devices; a device on the network: its own session
    PUT    /api/lan/settings          this machine only: {enabled?, allow?, names?, https?, session_days?, tailscale?}
    PUT    /api/lan/password          this machine only: {password}; signs every device out
    DELETE /api/lan/sessions/{id}     this machine only: sign a device out ("all": every one)
    POST   /api/lan/pair-code         this machine only: a one-time code and the URL for a QR code (phone-access 2.4)
    GET    /pair, POST /api/lan/pair  a phone signs in with that code (open before sign-in)
    GET    /api/lan/tailscale         this machine only: the tailnet, its certificate, what keeps GAIFA reachable (phone-access 1.4)
    POST   /api/lan/tailscale/check   read the tailnet again and get its certificate now

The guard (`utils/lan/guard.py`) refuses the this-machine-only writes from the network (`limits.py`).
"""

from __future__ import annotations

from html import escape
from typing import Any

from utils.server import HubError
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from utils.lan import addresses
from utils.api_models import LanOk, LanReach, LanStatus
from utils.lan.auth import COOKIE, MIN_LENGTH

router = APIRouter(tags=["lan"])


class SignIn(BaseModel):
    password: str = Field(min_length=1, max_length=1024)


class PairIn(BaseModel):
    code: str = Field(min_length=8, max_length=200)


class PairCode(BaseModel):
    code: str = Field(description="The one-time code (also in url's fragment)")
    url: str = Field(description="What the phone opens: the QR code's text")
    expires: float
    urls: list[str] = Field(description="The other addresses the code works at")


class Password(BaseModel):
    password: str = Field(min_length=MIN_LENGTH, max_length=1024)


class LanSettings(BaseModel):
    enabled: bool | None = None
    allow: list[str] | None = Field(None, max_length=16)
    names: list[str] | None = Field(None, max_length=16)
    https: str | None = Field(None, pattern=r"^(off|also|only)$")
    session_days: int | None = Field(None, ge=1, le=365)
    tailscale: bool | None = None


def _lan(request: Request):
    lan = getattr(request.app.state.hub, "lan", None)
    if lan is None:
        raise HubError(503, "lan_off", "the network settings aren't loaded")
    return lan


def _remote(request: Request) -> dict[str, Any] | None:
    return (request.scope.get("state") or {}).get("lan")


def _client(request: Request) -> str:
    return request.client.host if request.client else ""


@router.post("/api/lan/signin", summary="Sign in from a device on the network: its cookie for `session_days`", response_model=LanOk,
             responses={401: {"description": "wrong_password"}, 429: {"description": "locked: too many wrong passwords from this address"}})
async def sign_in(body: SignIn, request: Request) -> Response:
    lan = _lan(request)
    token, why = lan.auth.sign_in(body.password, _client(request), request.headers.get("user-agent", ""))
    if token is None:
        wait = round(lan.auth.locked_for(_client(request)))
        if why == "locked":
            return JSONResponse({"detail": f"Too many wrong passwords: try again in {wait} s.", "code": "locked", "data": {"retry_after": wait}},
                                status_code=429, headers={"retry-after": str(wait)})
        return JSONResponse({"detail": "That isn't the password.", "code": "wrong_password"}, status_code=401)
    hub = request.app.state.hub
    if hub.activity:
        s = lan.auth.session(token)
        await hub.activity.add(f"{s['label']} at {s['addr']} signed in to GAIFA from the network")
    return _with_cookie(JSONResponse({"ok": True}), token, lan, request)


def _with_cookie(r: Response, token: str, lan: Any, request: Request) -> Response:
    secure = request.url.scheme == "https"
    r.set_cookie(COOKIE, token, max_age=int(lan.cfg.session_days * 86400), httponly=True, samesite="strict", secure=secure, path="/")
    return r


@router.post("/api/lan/pair-code", summary="A one-time code that signs a phone in without the password (plan phone-access 2.4): "
             "shown as a QR code on this machine, good for 5 minutes, once", response_model=PairCode)
async def pair_code(request: Request) -> dict[str, Any]:
    lan = _lan(request)
    if _remote(request) is not None:
        raise HubError(403, "this_machine_only", "A phone is paired from the GAIFA machine itself.")
    if not lan.on:
        raise HubError(409, "lan_off", "Open GAIFA to your network first (Settings → General → Network), with a password.")
    made = lan.pairing.new()
    urls = lan.urls()
    base = next((u for u in urls if u.startswith("https://")), urls[0] if urls else f"http://127.0.0.1:{lan.hub_port}")
    return {"code": made["code"], "url": f"{base}/pair#{made['code']}", "expires": made["expires"], "urls": urls}


@router.post("/api/lan/pair", summary="A phone signs in with a pairing code: its cookie, as a password sign-in gives", response_model=LanOk,
             responses={401: {"description": "wrong_code"}, 429: {"description": "locked"}})
async def pair(body: PairIn, request: Request) -> Response:
    lan, addr = _lan(request), _client(request)
    if lan.auth.locked_for(addr):
        wait = round(lan.auth.locked_for(addr))
        return JSONResponse({"detail": f"Too many wrong tries: try again in {wait} s.", "code": "locked", "data": {"retry_after": wait}},
                            status_code=429, headers={"retry-after": str(wait)})
    if not lan.pairing.take(body.code):
        lan.auth.failed(addr)
        return JSONResponse({"detail": "That code doesn't work: it was used, it's more than 5 minutes old, or GAIFA restarted. "
                             "Make a new one on the GAIFA machine (Settings → General → Network → Add a phone).", "code": "wrong_code"}, status_code=401)
    token = lan.auth.issue(addr, request.headers.get("user-agent", ""))
    hub = request.app.state.hub
    s = lan.auth.session(token) or {}
    if hub.activity:
        await hub.activity.add(f"{s.get('label', 'A device')} at {addr} was paired with GAIFA")
    if getattr(hub, "bus", None) is not None:
        import time
        import uuid

        hub.bus.publish({"type": "notification", "id": uuid.uuid4().hex[:12], "ts": time.time(), "service": "hub",
                         "title": f"{s.get('label', 'A device')} is paired", "body": f"It signed in from {addr}. Settings → Network lists it.",
                         "level": "info", "route": "#/settings/general", "key": f"pair:{s.get('id')}", "actions": []})
    return _with_cookie(JSONResponse({"ok": True}), token, lan, request)


@router.get("/pair", include_in_schema=False)
async def pair_page(request: Request) -> HTMLResponse:
    return HTMLResponse(PAIR_PAGE, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                                            "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'"})


@router.post("/api/lan/signout", summary="Sign this device out", response_model=LanOk)
async def sign_out(request: Request) -> Response:
    from utils.lan.guard import cookie

    lan = _lan(request)
    token = cookie({"cookie": request.headers.get("cookie", "")})
    if token:
        lan.auth.sign_out_token(token)
    r = JSONResponse({"ok": True})
    r.delete_cookie(COOKIE, path="/")
    return r


@router.get("/api/lan/status", summary="Whether GAIFA is open to the network, its addresses and the devices signed in", response_model=LanStatus,
            response_model_exclude_none=True)
async def status(request: Request) -> dict[str, Any]:
    lan = _lan(request)
    me = _remote(request)
    if me is not None:                                          # a device on the network sees only itself
        return {"remote": True, "me": me, "on": lan.on}
    return {"remote": False, **lan.status()}


@router.put("/api/lan/settings", summary="Open GAIFA to the network or close it, and its other settings ([hub.lan]); "
            "turning it on or off takes a restart of GAIFA (restart_required)", response_model=LanStatus, response_model_exclude_none=True)
async def save_settings(body: LanSettings, request: Request) -> dict[str, Any]:
    from utils import config as config_mod

    lan, hub = _lan(request), request.app.state.hub
    changes = body.model_dump(exclude_none=True)
    try:
        if "allow" in changes:
            changes["allow"] = config_mod.Replace([addresses.check_cidr(c) for c in changes["allow"]] or None)
        if "names" in changes:
            changes["names"] = config_mod.Replace([n.strip().lower() for n in changes["names"] if n.strip()] or None)
    except ValueError as e:
        raise HubError(422, "invalid_settings", str(e)) from None
    if changes.get("tailscale") and not changes.get("enabled", lan.cfg.enabled):
        changes["enabled"] = True               # the tailnet comes in through the network listener (phone-access 1.1)
    if changes.get("enabled") and not lan.auth.has_password():
        raise HubError(409, "no_password", "Set a password first: every device on the network will need it.")
    was = lan.cfg.enabled
    try:
        cfg = config_mod.save(hub.paths.config_file, {"hub": {"lan": changes}}) if changes else hub.config
    except config_mod.ConfigError as e:
        raise HubError(422, "invalid_settings", str(e)) from None
    hub.config = cfg
    lan.reconfigure(cfg.hub.lan)
    restart = cfg.hub.lan.enabled != lan.listening and (cfg.hub.lan.enabled or was)
    if "tailscale" in changes:
        await lan.refresh_tailnet()
    if hub.activity and "enabled" in changes:
        await hub.activity.add(("GAIFA opened to the network" if cfg.hub.lan.enabled else "GAIFA closed to the network")
                               + (" (restart GAIFA to apply)" if restart else ""))
    return {"remote": False, **lan.status(), "restart_required": bool(restart)}


@router.put("/api/lan/password", summary="Set the password devices on the network sign in with; every device is signed out", response_model=LanOk)
async def set_password(body: Password, request: Request) -> dict[str, Any]:
    lan = _lan(request)
    lan.auth.set_password(body.password)
    return {"ok": True, "has_password": True}


@router.delete("/api/lan/sessions/{sid}", summary="Sign a device out (`all`: every one)", response_model=LanOk)
async def drop_session(sid: str, request: Request) -> dict[str, Any]:
    lan = _lan(request)
    if sid == "all":
        lan.auth.sign_out_all()
        return {"ok": True}
    if not lan.auth.sign_out(sid):
        raise HubError(404, "not_found", f"no device {sid!r}")
    return {"ok": True}


async def _reach(lan: Any) -> dict[str, Any]:
    import asyncio

    from utils.lan import reach

    checks = await asyncio.to_thread(reach.checks, lan)
    t = lan.tailnet
    url = f"https://{t.name}:{lan.cfg.https_port}" if t is not None and t.up and t.name and lan.cfg.https != "off" else None
    return {"tailscale": bool(lan.cfg.tailscale), "on": lan.tailnet_on and lan.on, "url": url,
            "tailnet": t.as_dict() if t else None, "cert": dict(lan.ts_cert) if lan.ts_cert.get("name") else None,
            "checks": checks, "ready": all(c["ok"] is not False for c in checks)}


@router.get("/api/lan/tailscale", summary="Your phone from anywhere (plan phone-access 1.4): the tailnet, its certificate and "
            "what keeps GAIFA reachable, each with its fix; this machine only", response_model=LanReach)
async def tailscale_status(request: Request) -> dict[str, Any]:
    lan = _lan(request)
    if _remote(request) is not None:
        raise HubError(403, "this_machine_only", "The tailnet's checks are shown on the GAIFA machine.")
    return await _reach(lan)


@router.post("/api/lan/tailscale/check", summary="Read the tailnet again and get its certificate now (it renews itself daily)",
             response_model=LanReach)
async def tailscale_check(request: Request) -> dict[str, Any]:
    lan = _lan(request)
    await lan.refresh_tailnet()
    if lan.tailnet_on and lan.tailnet is not None and lan.tailnet.up:
        await lan.renew_cert()
    return await _reach(lan)


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>Sign in · GAIFA</title><style>
:root{color-scheme:light dark;--bg:#f5f6f8;--card:#fff;--tx:#151a22;--mut:#5b6474;--bd:#d6dbe3;--acc:#3563e9;--rd:#c4352b}
@media (prefers-color-scheme:dark){:root{--bg:#0b0e14;--card:#11151d;--tx:#e6eaf2;--mut:#8a94a6;--bd:#2a3547;--acc:#5b8cff;--rd:#f0786e}}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--tx);
font:15px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;padding:16px}
form{width:100%;max-width:360px;background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:24px;display:grid;gap:14px}
h1{margin:0;font-size:20px}p{margin:0;color:var(--mut);font-size:13.5px}label{display:grid;gap:6px;font-weight:600;font-size:13.5px}
input{font:inherit;padding:10px 12px;border-radius:8px;border:1px solid var(--bd);background:transparent;color:var(--tx)}
input:focus-visible,button:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
button{font:inherit;font-weight:600;padding:10px 12px;border:0;border-radius:8px;background:var(--acc);color:#fff;cursor:pointer}
button:disabled{opacity:.6;cursor:default}#err{color:var(--rd);min-height:1.2em}</style></head><body>
<form id="f"><h1>GAIFA</h1><p>This is __HOST__. Sign in with the password set on the GAIFA machine (Settings → General → Network). For the microphone, use its HTTPS address; <a href="/lan/trust" style="color:var(--acc)">trusting it on this device</a> stops the warning.</p>
<label>Password<input id="pw" type="password" autocomplete="current-password" required autofocus></label>
<div id="err" role="alert"></div><button id="go">Sign in</button></form>
<script>
const next = new URLSearchParams(location.search).get('next') || '/';
const safe = next.startsWith('/') && !next.startsWith('//') ? next : '/';
document.getElementById('f').addEventListener('submit', async e => {
  e.preventDefault(); const go = document.getElementById('go'), err = document.getElementById('err'); go.disabled = true; err.textContent = '';
  try {
    const r = await fetch('/api/lan/signin', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ password: document.getElementById('pw').value }) });
    if (r.ok) { location.replace(safe); return; }
    const b = await r.json().catch(() => ({})); err.textContent = b.detail || 'Signing in failed.';
  } catch { err.textContent = 'GAIFA didn’t answer.'; }
  go.disabled = false;
});
</script></body></html>"""


@router.get("/signin", include_in_schema=False)
async def signin_page(request: Request) -> HTMLResponse:
    import socket

    return HTMLResponse(PAGE.replace("__HOST__", escape(socket.gethostname())), headers={
        "cache-control": "no-store", "x-frame-options": "DENY",
        "content-security-policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; form-action 'none'; frame-ancestors 'none'"})


TRUST = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Trust GAIFA · GAIFA</title><style>
:root{color-scheme:light dark;--bg:#f5f6f8;--card:#fff;--tx:#151a22;--mut:#5b6474;--bd:#d6dbe3;--acc:#3563e9}
@media (prefers-color-scheme:dark){:root{--bg:#0b0e14;--card:#11151d;--tx:#e6eaf2;--mut:#8a94a6;--bd:#2a3547;--acc:#5b8cff}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;padding:16px}
main{max-width:640px;margin:0 auto;background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:20px 22px}
h1{font-size:20px;margin:0 0 8px}h2{font-size:15px;margin:18px 0 4px}p,li{color:var(--mut);font-size:14px}code{font-size:12.5px;overflow-wrap:anywhere}
a.b{display:inline-block;margin:6px 0;padding:9px 14px;border-radius:8px;background:var(--acc);color:#fff;text-decoration:none;font-weight:600}</style></head><body><main>
<h1>Trust GAIFA on this device</h1>
<p>GAIFA makes its own certificate, so browsers warn once before they open its HTTPS address (the microphone needs HTTPS). You can go past the warning, or trust GAIFA's certificate authority on this device so it never warns. It is only good for this machine's names and addresses.</p>
<a class="b" href="/lan/ca.crt" download="gaifa-ca.crt">Download GAIFA's certificate</a>
<p>Its SHA-256 fingerprint, to compare with Settings → General → Network on the GAIFA machine:<br><code>__FP__</code></p>
<h2>iPhone and iPad</h2><ol><li>Download it in Safari and allow the profile.</li><li>Settings → General → VPN &amp; Device Management → the GAIFA profile → Install.</li><li>Settings → General → About → Certificate Trust Settings → turn GAIFA on.</li></ol>
<h2>Android</h2><ol><li>Download it.</li><li>Settings → Security → More security settings → Encryption &amp; credentials → Install a certificate → CA certificate, and pick the file.</li></ol>
<h2>Windows</h2><ol><li>Open the file → Install Certificate → Current User → Place all certificates in → Trusted Root Certification Authorities.</li></ol>
<h2>macOS</h2><ol><li>Open the file (Keychain Access) → double-click GAIFA's certificate → Trust → Always Trust.</li></ol>
<h2>Linux</h2><ol><li>Firefox: Settings → Privacy &amp; Security → Certificates → View Certificates → Authorities → Import. Chrome: Settings → Privacy and security → Security → Manage certificates → Authorities → Import.</li></ol>
<p><a href="/">Back to GAIFA</a></p></main></body></html>"""


@router.get("/lan/ca.crt", include_in_schema=False)
async def ca_certificate(request: Request) -> Response:
    """GAIFA's certificate authority (its public certificate only), for a device to trust (plan lan-access 3.3)."""
    from utils.lan import cert

    p = cert.ca_file(request.app.state.hub.paths.state)
    if not p.is_file():
        raise HubError(404, "not_found", "GAIFA has no certificate yet: HTTPS starts when GAIFA is opened to the network")
    return Response(p.read_bytes(), media_type="application/x-x509-ca-cert", headers={"content-disposition": 'attachment; filename="gaifa-ca.crt"'})


@router.get("/lan/trust", include_in_schema=False)
async def trust_page(request: Request) -> HTMLResponse:
    from utils.lan import cert

    fp = cert.fingerprint(request.app.state.hub.paths.state) or "(no certificate yet)"
    return HTMLResponse(TRUST.replace("__FP__", escape(fp)), headers={"cache-control": "no-store",
                        "content-security-policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"})



PAIR_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><meta name="theme-color" content="#0B0E14"><title>Pairing · GAIFA</title><style>
:root{color-scheme:light dark;--bg:#f5f6f8;--card:#fff;--tx:#151a22;--mut:#5b6474;--bd:#d6dbe3;--acc:#3563e9;--rd:#c4352b}
@media (prefers-color-scheme:dark){:root{--bg:#0b0e14;--card:#11151d;--tx:#e6eaf2;--mut:#8a94a6;--bd:#2a3547;--acc:#5b8cff;--rd:#f0786e}}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--tx);
font:15px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;padding:16px}
main{width:100%;max-width:360px;background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:24px;display:grid;gap:12px}
h1{margin:0;font-size:20px}p{margin:0;color:var(--mut)}#err{color:var(--rd)}a{color:var(--acc)}</style></head><body>
<main><h1>GAIFA</h1><p id="msg">Pairing this device…</p><p id="err" role="alert"></p></main>
<script>
const code = location.hash.slice(1), msg = document.getElementById('msg'), err = document.getElementById('err');
history.replaceState(null, '', '/pair');
if (!code) { msg.textContent = 'No pairing code here. On the GAIFA machine, open Settings → General → Network → Add a phone, and scan its code.'; }
else fetch('/api/lan/pair', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code }) })
  .then(async r => {
    if (r.ok) { msg.textContent = 'Paired. Opening GAIFA…'; location.replace('/#/chat'); return; }
    const b = await r.json().catch(() => ({}));
    msg.textContent = 'This device isn\u2019t paired.'; err.textContent = b.detail || ('Error ' + r.status);
  }, () => { msg.textContent = 'GAIFA can\u2019t be reached from this device.'; });
</script></body></html>"""
