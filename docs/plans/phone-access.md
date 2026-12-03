# Plan: GAIFA as an app on your Android phone, from anywhere

**Asked for:** 2026-11-26 · **Status:** In progress

## 1. Introduction

The user wants to use GAIFA from their phone (Android) wherever they are, on mobile data or someone else's Wi-Fi, while it runs at home. They want it to feel like an app, and they want to be told when a chat needs them. [lan-access](lan-access.md) already lets a phone on the home Wi-Fi sign in with a password, over HTTPS on 7443 with a certificate GAIFA makes itself, and use the whole page. Nothing reaches a phone that isn't looking at GAIFA, though, and nothing works off the home network. [desktop-notifications](desktop-notifications.md) (built 2026-11-26) tells the computer when a chat needs you, fails or finishes, and when a mod raises an alert. That is the decision this plan reuses for the phone.

The approach, from research on 2026-11-26 (remote access, app shapes, push, messaging; summarised in this plan's gaps):

- **Tailscale** carries the phone to the home machine. The user already runs it. GAIFA's own listener accepts the tailnet directly, with a real certificate from `tailscale cert`. No proxy goes in front of GAIFA (`tailscale serve`, Funnel, cloudflared, nginx): the guard decides who you are from the connection's address, so anything proxying from this machine would arrive as loopback and skip the password.
- **The page becomes an installable web app** (a manifest, icons, a service worker), reconnecting when it is reopened, with a phone layout for Chat and a list of everything that waits on you.
- **Web Push** sends notifications to the phone when you're away from the computer. Approve and Deny sit on the notification itself, which Android Chrome shows.
- **The agent knows when a message or a decision came from the phone.** A scheduled task may ask the phone and wait, instead of refusing.

Out of scope: messaging apps (the user chose not to), iPhone (web push works there only for home-screen apps and shows no buttons; untested), and a native or Capacitor app. A wrapper app remains a later plan if lock-screen approvals with an unlock, a share target beyond Android's, or widgets are ever wanted.

Touches:
- architecture §2 (the hub's address row), §5 (who may call the hub), §6 (new routes), §9 (`[hub.lan]`, `[push]`), §12 (risks);
- the brief §6 and §11.7 (the push, pairing and pending types);
- `utils/lan/` and `utils/desktop/`;
- the agent mod's origin and its tasks;
- `web/` (manifest, service worker, the phone layout);
- `docs/setup/README.md`;
- lan-access's open phone checks, which Phase 7 runs and ticks.

## 2. Gaps & unanswered questions

- **The order with desktop-notifications.** That plan is built but was not yet committed when this plan was written (another session's working tree: `utils/desktop/`, `utils/routes/desktop.py`, `services/agent/agent/desktop.py`). *Assumption:* it lands first. Phase 4 builds on its `ChatEvent`, `Presence` and `Notifier.alert`. Nothing here starts until it is committed.
- **Android only.** *Answered (2026-11-26, the user):* the phone is Android. The service worker, push and actions are built for and checked in Chrome on Android. Other browsers get whatever works without extra code; nothing is tested there.
- **The machine's name becomes public.** `tailscale cert` gets a Let's Encrypt certificate, and every Let's Encrypt certificate is published in Certificate Transparency logs. The machine's tailnet name (`<machine>.<tailnet>.ts.net`) becomes searchable, though nothing can reach it from outside the tailnet. *Needs a human answer before step 1.3 runs on the installed hub:* keep the current machine name, or rename it in the Tailscale admin console first (a neutral name such as `gaifa`). The code doesn't depend on the answer.
- **What the user does once in Tailscale.** GAIFA never runs `sudo` and never changes the tailnet's settings. *Assumption:* the user turns on MagicDNS and HTTPS Certificates in the Tailscale admin console, and runs `sudo tailscale set --operator=$USER` once so GAIFA can run `tailscale cert` without root. `gaifa lan tailscale` (1.4) checks each and prints the missing command.
- **Which addresses count as the tailnet.** *Assumption:* the tailnet's ranges, `100.64.0.0/10` and `fd7a:115c:a1e0::/48`, arriving on the Tailscale interface, plus the machine's own tailnet name and addresses as allowed `Host`s. Only the user's own devices are on their tailnet; a device shared into it from another account still meets the password. The home Wi-Fi stays allowed too (`[hub.lan]` as today).
- **The firewall.** Fedora's firewalld may block 7443 on `tailscale0`. *Assumption:* `gaifa lan tailscale` checks whether the port answers on the tailnet address and prints the `firewall-cmd` command for the interface's zone. The user runs it.
- **Keeping the machine reachable.** *Assumption:* GAIFA only checks and tells; it changes no system setting. `gaifa doctor` and Settings → Network say:
  - whether the user's systemd manager lingers. Without `loginctl enable-linger`, gaifa.service doesn't start after a reboot until you log in.
  - whether the machine suspends on idle. Waking it from away needs a second always-on device for Wake-on-LAN, which is out of scope.
- **Push goes through Google.** Chrome on Android receives Web Push through Firebase Cloud Messaging (FCM). The hub sends each push outbound to the endpoint the browser gives it. The payload is encrypted for that browser (RFC 8291): Google sees the size, the time and the device, not the content. *Assumption:* acceptable; the user agreed to Web Push in the discussion. `[push] details = false` sends only "GAIFA needs you", and the phone fetches the rest when opened.
- **A new dependency.** *Assumption:* `pywebpush` (with `py-vapid` and `cryptography`), added with `uv add`, and a small MIT QR encoder vendored in `web/vendor/` for pairing. The standard-library CLI stays dependency-free and prints the pairing link, never a QR code.
- **When the phone is told.** *Assumption:* `[push] when = "away"` by default. A chat event goes to the phone when no GAIFA page on this machine has been visible and focused for `away_after_s = 120`, or when a page on the phone is the one watching (then nothing is sent, as on the desktop). `always` sends to the phone too; `off` never sends. Quiet hours, `quiet = "22:00-07:00"` (empty by default), hold everything except approvals and questions unless `quiet_cards = false`. Mod alerts (calendar reminders) follow `[push] mod_alerts = true`.
- **What Approve on a notification may do.** *Assumption:*
  - **Deny** is always one tap.
  - **Approve** is one tap only for risks `read`, `write`, `generate` and `network`, and always as "once" (never a remembered grant).
  - For `execute` and `destructive`, a card that needs `confirm`, a card with `ask_fields` to fill, and anything in a sub-agent's forwarded card, Approve opens the card on the phone instead.
  - The button carries a one-time token, signed by the hub and bound to the card, the action, the device and a 30-minute expiry. The service worker sends it with the device's own session cookie, so a copied token is useless alone.
  - Android Chrome can't require an unlock for a web notification's action. That is the reason for the risk line.
- **Device tokens.** Bearer tokens only matter for a bot or a native app, which this plan leaves out: the installed app uses the same per-device session cookie the browser already has (revocable in `gaifa lan devices`). *Assumption:* what the user needs from "device tokens" is not typing a 12-character password on a phone. **Pairing** (2.4) does that: a one-time QR code shown on this machine signs the phone in.
- **Scheduled tasks that ask.** *Assumption:* a task setting `when_stuck = "refuse" | "ask_phone"` (default `refuse`, today's behavior), with `ask_wait_min = 30`. With `ask_phone`, a card the judge or the mode would ask for, and an `ask_user` question, becomes a normal card in the run's chat and goes to the phone. With no answer in time it is refused as today (`unattended_timeout`), and the run carries on and says what it assumed. Without a phone subscription it is refused at once, as today.
- **Nothing written outside the project root.** Everything new lives under `data/state/lan/` and `data/state/push/`. The Tailscale certificate is written by `tailscale cert --cert-file/--key-file` into `data/state/lan/tls/`.

## 3. Phases and steps

## Phase 1 — Reaching GAIFA over Tailscale (M)

- [x] **1.1 Finding Tailscale: `utils/lan/tailscale.py`, `[hub.lan] tailscale`.**
  - **`utils/lan/tailscale.py`:** `status() -> Tailnet | None` from `tailscale status --json` (the `tailscale` command; none or not logged in → None with why): `{name: "<machine>.<tailnet>.ts.net", ips: [...], magicdns: bool, https: bool (CertDomains present), operator_ok: bool}`. It caches for 30 s and makes no call at import.
  - **Config:** `LanCfg.tailscale: bool = False` in `utils/config.py` and `config.example.toml`. Turning it on needs `enabled` (the network listener); a save with `tailscale = true` and `enabled = false` turns `enabled` on and says so.
  *Done when:* `utils/tests/lan/test_tailscale.py` covers parsing a recorded `status --json` (logged in; logged out; no MagicDNS; no HTTPS certs) with a fake runner, plus a missing command. `utils/tests/settings/test_lan.py` gains the `tailscale` key.
- [x] **1.2 Letting the tailnet in: `utils/lan/addresses.py`, `utils/lan/guard.py` (through `Lan`).**
  - **Who:** with `tailscale` on, `is_local` accepts the tailnet ranges (§2). `interfaces()` keeps skipping `tailscale*` for the home network's own subnets, so the tailnet is admitted by its ranges, not as "this machine's network".
  - **Host:** `host_names()` adds the machine's tailnet name and tailnet addresses from `status()`, so `https://<machine>.<tailnet>.ts.net:7443` and `http://100.x.y.z:7000` pass the `bad_host` check. `urls()` lists the tailnet URL first when on.
  - **Origin:** `origin_ok` accepts the tailnet name on the HTTPS port.
  *Done when:* `utils/tests/lan/test_guard.py` covers, with fake addresses and a fake `status()`: a `100.x` client with the tailnet name signed in passes; the same without a cookie gets `/signin`; with `tailscale` off it is 403 `not_local`; a foreign Host from the tailnet is 421; loopback and the home Wi-Fi are unchanged.
  *As built (2026-11-26, with 1.1):* `Lan.start()` in the hub's lifespan reads the tailnet once, then every 30 s in a task (`refresh_tailnet`, in a thread); a save of `tailscale` reads it again at once. `[hub.lan] tailscale` takes effect only with `enabled`: `PUT /api/lan/settings {tailscale: true}` turns `enabled` on too (a password is still needed), and turning Tailscale off leaves the network as it was. `GET /api/lan/status` gains `tailscale` and `tailnet` (`LanTailnet`, brief §6.4). The test suite never reads the real tailnet (`conftest.py` replaces `tailscale.status`). HTTPS Certificates count only with MagicDNS. On this machine on 2026-11-26: Tailscale runs, MagicDNS is on, the operator is set, HTTPS Certificates are off (the user's switch in the admin console).
- [x] **1.3 A real certificate: `utils/lan/cert.py`, `app.py`.**
  - **Getting it:** `tailscale.cert(dest) -> paths` runs `tailscale cert --cert-file data/state/lan/tls/ts.crt --key-file data/state/lan/tls/ts.key <name>` (key 0600). It renews when fewer than 30 days remain, checked at start and daily in the `Lan` task. A failure is a warning and an alert with the fix (operator, HTTPS Certificates off), never a failed start.
  - **Serving it:** the HTTPS listener (`app.py https_server`) builds its own `ssl.SSLContext` with an SNI callback. The tailnet name gets the Tailscale certificate; every other name and address keeps GAIFA's own (`server.crt`), so the home Wi-Fi works as before. A renewed certificate loads without a restart: the callback swaps the context.
  - Needs the user's answer on the machine name (§2) before it runs on the installed hub; the tests don't.
  *Done when:*
  - `utils/tests/lan/test_tailscale_cert.py`: renewal timing with a fake clock and a fake runner; the failure alerts.
  - `utils/tests/lan/test_https.py`: the SNI choice, with two test certificates and a client sending each name; a swapped certificate is served without a restart.
- [x] **1.4 Turning it on, and what keeps it reachable: `utils/cli.py` (`gaifa lan tailscale`), Settings → General → Network, `gaifa doctor`.**
  - **CLI:** `gaifa lan tailscale [on | off | status]`, standard library only. `status` reports, each with the command to fix it:
    - the tailnet name;
    - MagicDNS, HTTPS Certificates and operator;
    - the certificate's dates;
    - whether 7443 answers on the tailnet address (the `firewall-cmd` line if not);
    - linger (`loginctl show-user $USER -p Linger`);
    - whether the machine suspends on idle.
  - **Settings → Network:** a Tailscale group in `web/settings/blocks-lan.js`: the switch, the address to open on the phone, each check above with Copy for its command. It is read-only on a network device.
  - **Doctor:** a **Phone access** line in What works: "reachable on your tailnet", or what is missing.
  *Done when:* `utils/tests/lan/test_cli.py` (tailscale status/on/off against a fake hub and a fake `tailscale`); `settings-lan.test.mjs`; `utils/tests/core/test_doctor.py` (the new line); on the installed hub after the user's one-time Tailscale settings, `https://<name>:7443` opens on the phone over mobile data with no certificate warning.
- [x] **1.5 Docs.**
  - architecture §2, §5, §9 (`[hub.lan] tailscale`), §12: why no proxy may sit in front of the hub.
  - `docs/setup/README.md` gets "Your phone, from anywhere": Tailscale on both, the admin console's two switches, the operator command, `gaifa lan tailscale on`, the firewall line, linger.
  - The `gaifa` skill's loopback invariant mentions the tailnet (both skill copies).
  *Done when:* the docs and skill-copy tests pass; `gaifa docs --check --strict`.

*As built (2026-11-26, 1.3–1.5 in one commit):* `tailscale.cert()` runs `tailscale cert --min-validity 720h` (Tailscale asks Let's Encrypt for a new one only when fewer than 30 days are left) into `data/state/lan/tls/ts.crt`/`ts.key`, from the `Lan` task once at start and then daily, or at once from **Check again** / `POST /api/lan/tailscale/check` / `gaifa lan tailscale on`; a failure keeps what was served and raises the alert `lan_tailscale_cert` with the fix. `app.py`'s HTTPS listener sets `Lan.sni` as its context's SNI callback (a `uvicorn.Config` subclass), so a renewed certificate is served without a restart. The checks live in `utils/lan/reach.py` behind `GET /api/lan/tailscale` (`LanReach`, this machine only): Tailscale running, MagicDNS, HTTPS Certificates, the operator, the certificate (only when the switches above allow it), firewalld's zone for `tailscale0` (its target or its open ports), linger, and suspending when idle (masked, Plasma's `powerdevilrc`, GNOME's gsettings). The Settings group is `web/settings/blocks-tailscale.js` inside `NetworkCard`; the doctor's line is in `_network` (tested in `utils/tests/lan/test_reach.py`). Checked on a scratch hub (own root, port 7079, HTTPS 7449) reached at this machine's tailnet address, so the guard saw a tailnet client: no cookie → `sign_in`, a foreign Host → 421, sign-in by the tailnet name worked, HTTPS answered by name; the checks showed HTTPS Certificates off (the user's switch) and everything else passing (firewall: FedoraWorkstation opens 1025–65535; linger on; Plasma doesn't suspend on AC); the Settings group rendered with the tailnet URL first.
**Wire — Phase 1:** Settings → Network's Tailscale group and `gaifa lan tailscale` are live.

**Checks & deliverables — Phase 1**
- [ ] The phone on mobile data (Wi-Fi off) opens the tailnet URL, signs in, chats, and opens a generated image.
- [ ] With `tailscale` off, the same phone on mobile data is refused (403), and the home Wi-Fi still works.
- [ ] Delivered: `utils/lan/tailscale.py`, the tailnet in the guard, the Tailscale certificate with SNI, `gaifa lan tailscale`, the Settings group, the doctor line, the docs.

## Phase 2 — An app on the home screen (M)

- [x] **2.1 The manifest and icons: `web/manifest.webmanifest`, `web/icons/`, `web/Hub.dc.html`.**
  - **Manifest:** `name: "GAIFA"`, `short_name`, `start_url: "/#/chat"`, `scope: "/"`, `display: "standalone"`, `background_color` and `theme_color` from the page's tokens. It lists PNG icons at 192 and 512 px, plus 512 maskable, made once from `web/favicon.svg` and committed, with how they were made in `web/PATCHES.md`.
  - **Page:** `<link rel="manifest">` and `apple-touch-icon` in `web/Hub.dc.html`'s head, recorded in `web/PATCHES.md`.
  - **Before sign-in:** the guard's `OPEN` gains `GET /manifest.webmanifest`, `/icons/*` and `/sw.js`. A browser fetches the manifest without cookies, and none of these files holds anything private.
  *Done when:*
  - `utils/tests/web/test_manifest.py` checks the manifest's fields, that each icon exists at its size, and that the page links it.
  - `utils/tests/lan/test_guard.py` checks those files load without a session and nothing else does.
  - Chrome on Android offers **Install app** (checked in Phase 7).
- [x] **2.2 The service worker: `web/sw.js`, its registration in `web/api.js`.**
  - Registered from the page on HTTPS origins and on loopback. It passes everything to the network: the API, streams, outputs and pages are never cached, so nothing stale or private sits on the phone.
  - The one cached file is `web/offline.html`. It is shown when a page load fails ("Can't reach GAIFA. Is Tailscale on, and is the computer awake?"), with Retry.
  - It handles `push` and `notificationclick` (Phase 4–5). It is versioned so a new GAIFA takes over on the next load.
  *Done when:* `utils/tests/web/sw.test.mjs` (Node, with a fake `self`/`caches`/`fetch`): API and stream requests always go to the network; the offline page appears for a failed navigation only; an old cache is dropped. A browser check on a scratch hub shows the registration, with the offline page appearing when the hub stops.
- [x] **2.3 Coming back after the phone sleeps: `web/api.js`, `web/chat/chat-streams.js`.**
  - Android closes streams when the app is in the background. On `visibilitychange` (visible), `pageshow` and `online`, the page reconnects `/api/events` and the agent's shared stream, catching up from the last sequence it has (`after=`; the shared stream's `threads=t:seq`). It refetches what a lost `settings` or `notification` event may have changed.
  - A stream that has been silent longer than its ping interval counts as dead and reconnects, which also covers a phone that changed networks.
  *Done when:* `utils/tests/web/streams-resume.test.mjs`: after a simulated background period, both streams reconnect with the right `after`, and no event is shown twice. A browser check: lock the phone mid-turn, unlock, and the turn's remaining steps and its answer appear (Phase 7).
- [x] **2.4 Pairing a phone without typing the password: `utils/lan/pair.py`, `utils/routes/lan.py`, Settings → Network.**
  - **On this machine:** **Add a phone** in Settings → Network creates a one-time code (`secrets.token_urlsafe(16)`, 5 minutes, single use, held in memory) and shows a QR code of `https://<tailnet name or address>:7443/pair#<code>` with the vendored encoder, plus the link as text. Loopback only: `limits.py` refuses `POST /api/lan/pair-code` from the network.
  - **On the phone:** `GET /pair` (open, a small page like `/signin`) reads the code from the fragment, so it never appears in a URL the server logs. It posts the code to `POST /api/lan/pair` (open), which gives a device session exactly as a password sign-in would (`auth.sign_in`'s session part, labelled from the User-Agent). Wrong codes count toward the address's lockout. This machine gets a `POST /api/notify` toast: "Pixel 9 paired".
  *Done when:* `utils/tests/lan/test_pair.py`: a code works once, expires, is refused from the network for creation, wrong codes lock out, and the session it gives is listed in `gaifa lan devices` and revocable. `settings-lan.test.mjs` covers the QR block.

*As built (2026-11-26):* the icons are rendered once with `rsvg-convert` (192 and 512 from `favicon.svg`; the maskable 512 and the 180 px apple-touch icon from `web/icons/maskable.svg`, the mark at 62 % on the full orange square). The guard lets the shell in before sign-in (`OPEN`, `OPEN_PREFIXES = ("/icons/",)`), and the rest of the page still redirects to `/signin`. `web/pwa.js` registers the worker (HTTPS or this machine only; never plain HTTP on the network) and holds `wake`, which fires after at least 5 s hidden, for a page restored from the back/forward cache, or when the device is back online (at most once per 2 s). There's no separate "silent stream" timer: on Android a page in the background is put away, and `wake` covers its return. On wake the shell refetches the overview and reopens `/api/events` (`onWake`), and the chat pool reopens from each chat's last seq (`pool.wake()`). Pairing: `Auth.issue()` gives the session a password sign-in gives; `Auth.failed()` counts a wrong code toward the lockout; `/pair` reads the code from the fragment, clears it from the address bar, and has `Referrer-Policy: no-referrer` and a strict CSP. A new device's pairing is an activity item and a toast on this machine. The QR code: qrcode-generator 1.4.4 (MIT, Kazuhiko Arase; downloaded from cdnjs with the user's OK on 2026-11-26) is vendored unchanged in `web/vendor/qrcode/` with one `export { qrcode };` line added and its licence beside it; `web/vendor/qrcode.js` (ours) gives `qrSvg(text)`: byte mode, error correction M, the smallest version that fits, a quiet zone of two modules plus the box's white padding. The link and Copy stay under it. An SVG drawn by `qrSvg` for a real pairing link decoded back to that exact link with OpenCV's QR detector, and the code showed at 152 px in Settings on the scratch hub. Checked on the scratch hub through the tailnet address: a code made on this machine signed in a device that sent an Android User-Agent ("Chrome on Android"), reuse → 401 `wrong_code`, the manifest and an icon loaded before sign-in. In the browser pane, the worker registered on `127.0.0.1`, Add a phone showed the link and its time left, and with the hub stopped a reload showed the offline page.
**Wire — Phase 2:** the page is installable; Settings → Network's **Add a phone** is live.

**Checks & deliverables — Phase 2**
- [ ] The phone scans the QR code, is signed in without the password, installs GAIFA to the home screen, and the app opens full screen at Chat.
- [ ] Delivered: the manifest and icons, `sw.js` and `offline.html`, reconnect on resume, pairing.

## Phase 3 — A phone layout for what you do away from the desk (L)

lan-access 2.3 found the pages usable but zoomed out at 390 px, and left "a phone layout is a plan of its own". This is that plan, kept to the Chat page and a new **Needs you** list. The Overview, Settings, mod pages and the Calendar stay as they are unless something blocks use.

- [x] **3.1 Chat at phone width: `web/chat/`, `web/Hub.dc.html`, `web/PATCHES.md`.**
  - Under 700 px:
    - the sidebar becomes a drawer (the menu button, swipe from the edge);
    - one pane only (split and drag-to-split are hidden; an open split shows its focused pane);
    - the composer stays above the keyboard (`visualViewport`);
    - the approval and question dock spans the width with buttons at least 44 px;
    - the model menu and mode picker become sheets from the bottom.
  - No change above 700 px.
  *Done when:* `utils/tests/web/chat-narrow.test.mjs` (the layout decisions as functions); screenshots at 390 × 844 in a browser check of a scratch hub with demo mods (chat, drawer open, a card docked, keyboard open), described in `web/PATCHES.md` (not committed if they show this machine's name).
- [x] **3.2 Everything waiting on you, across chats: the agent's `GET /v1/pending`, `#/chat/pending`.**
  - **Agent:** `GET /v1/pending` in `services/agent/agent/server.py` (or a new `api_pending.py` if `server.py` would pass 800 lines) lists every unresolved approval, question and forwarded sub-agent card in chats that aren't quiet (`desktop.quiet`). Each entry is `{thread, title, kind, id, summary (the desktop reason), risk, created, scheduled}`. A `pending` event on the shared stream fires when the list changes.
  - **Page:** `#/chat/pending` (`web/chat/chat-pending.js`) shows the list. Each row opens its chat at the card; Approve once and Deny sit on rows that may be decided in one tap (the risk line in §2). The sidebar has a **Needs you** row with a count, and the manifest's `shortcuts` include it.
  *Done when:* `services/agent/tests/test_pending.py` covers approvals, questions, forwarded cards, quiet chats left out, a decided card leaving the list, and the event. `utils/tests/web/chat-pending.test.mjs` covers rendering and the one-tap rule. The contract test gains the route.

*As built (2026-11-26):* **The lab** (the user's ask when starting this phase: "a /lab page so I can check out the layout … see and choose things"): the layout's open questions became choices in `[ui.phone]` (`utils/config.py` `PhoneUiCfg`, `PhoneUiSettings`, saved in part like `[ui.chat]`): the width it switches at (600, 700, **760**: Chat already turned narrow at 760, so the plan's 700 became a choice), where Chat opens (**the last chat** or the list as home), the edge swipe (**on**; Android's back gesture starts at the edge too), menus as **sheets** or dropdowns, button height (44, **48**, 56), a card's buttons in a **row** or stacked, Needs you as a row, a bell or **both**, one-tap buttons (**on**), text size (15, **16**, 17). `/lab` (`web/lab.html`, `lab.js`) shows each with what it means and three phone frames of the scripted demo (`/?mock&lab=…`) that follow every choice at once (`gaifa:lab` messages, `web/phone-prefs.js`); Save writes `config.toml`. The chat page's width now starts from the window's (it started at 1000 px, so a phone drew the desktop layout first and, with the list as home, jumped into the last chat). The keyboard: `interactive-widget=resizes-content` in the viewport (Chrome on Android resizes the page, and `100dvh` follows) instead of a `visualViewport` handler. Sheets: the shared `Popover` (`chat-ui.js`) becomes a sheet while the page is in its phone layout, so every Chat menu does, not only the model and mode menus. **The agent:** `agent/pending.py` (server.py is near 800 lines); the rows' "quiet" rule is its own (`nobody_waits`: `dry_run`, `harness`) because desktop-notifications' `desktop.quiet` isn't committed yet, and sub-agents are left out until forwarded, then listed under their parent with `decide_in` the sub-agent's chat. The `pending` event rides the client's one watch connection (`watch=…,pending`). The contract test covers the hub's routes only; `/v1/pending` is the agent's, covered by `test_pending.py` and the client by `chat-pending.test.mjs`. Checked in the browser: the lab's frames at 390 px (the docked card, the list, Needs you), each choice changing them live (stacked 56 px buttons, the list as home with ←, the bell without the row, the mode picker as a sheet), Approve once in a frame's Needs you (3 → 2), Save on a scratch hub writing only `dock = "stacked"` and `text = 17` under `[ui.phone]`, the real (not demo) Chat at 375 px taking them, and the edge swipe opening and closing the list. Screenshots weren't committed (they'd show this machine's chats on a live hub; the lab draws the same at any time).

*Defaults from the lab (2026-12-03):* the user picked their layout on `/lab` and saved it (`home = "list"`, `menus = "dropdown"`, `buttons = 44`, `dock = "stacked"`), and asked for it to be built in: those are now `[ui.phone]`'s defaults (`PhoneUiCfg`, `PhoneUiSettings`, `phone-prefs.js` `DEFAULTS`), so a phone opens on the chat list, Chat's menus stay dropdowns, and a docked card's buttons are 44 px, one per line. The rest keep the defaults above.

**Wire — Phase 3:** Chat's narrow layout and the Needs you list are live.

**Checks & deliverables — Phase 3**
- [ ] On the phone, over the tailnet: start a chat, read a long answer, open an image, decide a card from the dock and from Needs you, all one-handed and without zooming.
- [x] Delivered: the narrow Chat layout, `/v1/pending`, the Needs you page and row (and the lab at `/lab`).

## Phase 4 — Notifications on the phone (L)

Needs desktop-notifications committed (§2).

- [ ] **4.1 Keys and subscriptions: `utils/push/`, `[push]`.**
  - **`utils/push/keys.py`:** a VAPID key pair made on first use in `data/state/push/vapid.json` (0600, in `gaifa backup` with the LAN files).
  - **`utils/push/store.py`:** subscriptions in `data/state/push/subscriptions.json`, each `{id, endpoint, p256dh, auth, device (the LAN session id, or "local"), label, created, last_ok, failures}`. Signing a device out (`auth.sign_out*`) drops its subscriptions.
  - **`utils/push/send.py`:** `send(sub, payload, ttl, urgency, topic)` with `pywebpush` in a thread. `topic` makes a newer push replace an older one about the same chat. A 404 or 410 deletes the subscription; other failures are counted, logged and never raised into the caller.
  - **Config:** `PushCfg` as `[push]` in `utils/config.py` and `config.example.toml`: `enabled = true`, `when = "away"` (`away | always | off`), `away_after_s = 120`, `quiet = ""`, `quiet_cards = true`, `details = true`, `mod_alerts = true`, `finished = "long"` (as `[desktop]`).
  - `pywebpush` is added with `uv add`.
  *Done when:* `utils/tests/push/test_store.py` covers adding, a duplicate endpoint, a session sign-out removing it, and 0600 files. `utils/tests/push/test_send.py`, with a fake transport, covers the encrypted request's headers (TTL, Urgency, Topic), 410 deletion and a failure not raising.
- [ ] **4.2 Subscribing the phone: `utils/routes/push.py`, Settings → General → Notifications.**
  - **Routes:**
    - `GET /api/push/key`: the public VAPID key.
    - `POST /api/push/subscribe`: the browser's subscription. The device comes from the request's LAN session; a loopback page counts as `local`.
    - `DELETE /api/push/subscribe/{id}`.
    - `POST /api/push/test`: a test push to this device.
    - `GET /api/push/status`: on or off, this device's subscription, each device's last delivery.
  - **Page:** a **This phone** group in `web/settings/blocks-desktop.js` (or a new `blocks-push.js`). **Turn on notifications** asks for permission from the tap, as Chrome requires, then subscribes and sends a test. The other `[push]` rows are listed per device.
  *Done when:* `utils/tests/push/test_routes.py` covers subscribing from a fake network session and from loopback, deleting, the test call reaching the fake transport, and status. The settings schema and blocks tests pass, and the contract test covers the routes and types (brief §6, §11.7).
- [ ] **4.3 What goes to the phone, and when: `utils/push/router.py`, `utils/desktop/notifier.py`, `utils/routes/notify.py`.**
  - **One decision point:** `hub.push.chat(event)` and `hub.push.alert(notification)` are called from the same places as the desktop's `chat()` and `alert()`: `POST /api/desktop/chat` and `/api/notify`. Each answers `{sent, why}` and never blocks the other.
  - **Presence:** `Presence` keeps pages from other devices instead of dropping them, keyed by their LAN session. The phone channel uses it twice. A phone page that is visible and focused on the chat means nothing is sent. No local page focused for `away_after_s` means you're away. The desktop's own rule (local pages only) is unchanged.
  - **Rules:** `[push]`'s `when`, `quiet` with `quiet_cards`, `finished` and `mod_alerts` (§2).
  - **Payload:** `{kind, thread, title, reason, card {id, risk, tool, one_tap}, route, tag}`, or `{kind, route, tag}` only with `details = false`. `needs_you` and `question` are sent with `Urgency: high`, a TTL of 30 min and `Topic: card-<id>`; the rest with normal urgency and a 1-day TTL.
  - **Service worker:** shows it as a notification with GAIFA's icon, the chat's title and the reason, tagged per chat, so a newer one replaces it. A tap opens the installed app at the route.
  *Done when:* `utils/tests/push/test_router.py`, with a fake clock, fake presence and a fake sender, covers:
  - away vs at the desk, a phone page watching, quiet hours with and without `quiet_cards`;
  - finished long/all/off, `details = false`, a mod alert;
  - the desktop's tests unchanged.

  `utils/tests/web/sw.test.mjs` adds the `push` handler's notification (title, body, tag, icon) and the click opening the route.
- [ ] **4.4 A card decided elsewhere closes on the phone: `services/agent/agent/desktop.py`, `utils/push/router.py`, `web/sw.js`.**
  - When a card resolves, by any decision, cancel or expiry, the agent posts `{kind: "resolved", thread, key: "card:<id>"}` to `POST /api/desktop/chat` (`ChatEvent.kind` gains `resolved`). The desktop notifier closes its notification with that key, and the phone gets a silent push `{close: "card:<id>"}`. The service worker closes the matching notification, and shows nothing if it has to show something to satisfy Chrome's rule (Chrome requires a notification per push; the worker then shows nothing new only while a GAIFA window is focused, else replaces the card's notification with "Decided"). Check Chrome's current rule while building this step.
  *Done when:* `services/agent/tests/test_desktop_notify.py` adds the resolved event for an approval, a question and a cancel. `utils/tests/desktop/test_routes.py` checks `resolved` closes the desktop note. `sw.test.mjs` checks the close.

**Wire — Phase 4:** Settings → Notifications' This phone group is live; the phone gets chat and calendar notifications.

**Checks & deliverables — Phase 4**
- [ ] Away from the computer (the screen locked, the phone on mobile data with GAIFA closed), a chat's approval card notifies the phone within seconds. A calendar reminder does too. A long turn's finish does. Deciding the card on the computer clears it from the phone.
- [ ] At the computer, with the chat focused, the phone stays silent.
- [ ] Delivered: `utils/push/`, `/api/push/*`, presence from other devices, the resolved event, the service worker's push and close.

## Phase 5 — Approve or deny from the notification (M)

- [ ] **5.1 One-time action tokens: `utils/push/actions.py`, `POST /api/push/act`.**
  - **Token:** `token(card, thread, action, device, exp)`, an HMAC-SHA256 over those fields with a key in `data/state/push/actions.key` (0600), base64url. The hub keeps used tokens until they expire, so each works once.
  - **Route:** `POST /api/push/act {token}` needs the device's own session cookie (the guard's), checks:
    - the signature;
    - the expiry;
    - the device matches the session;
    - unused;
    - the card is still open;
    - the one-tap rule, again on the hub (§2).

    It then decides through the agent: `POST /api/s/agent/v1/threads/{tid}/approval` with `remember: "once"`, or a denial with reason "Denied from the phone". It answers `{done, opened}`: `opened` means the card needs the app.
  - Loopback calls are refused. There is no case for them, and refusing them keeps the route a phone's alone.
  *Done when:* `utils/tests/push/test_actions.py` covers a good token approving once, a replay refused, an expired one refused, another device's session refused, a tampered field refused, an `execute` card refused for one tap and answered `opened`, a card already decided, and deny always allowed.
- [ ] **5.2 The buttons: `utils/push/router.py`, `web/sw.js`.**
  - A `needs_you` payload carries `actions: [{id: "deny", token}, {id: "approve", token} | {id: "open"}]`. Approve has a token only when `one_tap`. A question gets **Open**.
  - The service worker posts the token with `credentials: "include"` and replaces the notification with the result ("Approved: web_fetch", "Denied"). An `opened` answer, or no network, opens the app at the card instead. A failure never decides anything.
  *Done when:* `sw.test.mjs` covers each button's request, the result notification, `opened` opening the card, and an offline tap opening the app. `utils/tests/push/test_router.py` covers which cards get which buttons.

**Checks & deliverables — Phase 5**
- [ ] On the phone, locked and away: Approve on a `network` card from the notification, and the chat continues. Deny on another, and the agent is told. An `execute` card's button opens the app at the card.
- [ ] Delivered: action tokens, `/api/push/act`, the notification buttons.

## Phase 6 — The agent knows it's the phone, and tasks can ask it (M)

- [ ] **6.1 Where a message or decision came from: `utils/proxy.py`, the agent mod, `origin.remote`.**
  - **Hub:** for a request the guard admitted from a network device, the proxy adds `X-GAIFA-Device: <session id>;<label>` toward the mod. It always strips any `X-GAIFA-Device` a client sent, local or not.
  - **Agent:**
    - stores `via: {device, label}` on the `user` event and on card decisions;
    - puts `origin.remote = {device, label}` on that turn's tool calls (`services/agent/agent/loop.py`, where `origin` is built), which keeps lan-access 1.5's promise;
    - tells the model one line ("The user is on their phone"), so answers stay short and don't assume the desktop.
  - **Page:** the approval card and the activity log show "from your phone".
  *Done when:* `utils/tests/core/test_proxy.py` covers the header added for a network session, stripped from a client, and absent on loopback. `services/agent/tests/test_origin_remote.py` covers the user event, the origin on calls and the decision's `via`. The prompt test gains the line.
- [ ] **6.2 Scheduled tasks that ask the phone: `services/agent/agent/tasks/`, `utils/tools/calls.py`, `services/agent/agent/local.py`.**
  - **Task setting:** `when_stuck = "refuse" | "ask_phone"` and `ask_wait_min` (5–240, default 30), in the task model, its page (`#/chat/tasks/<id>`) and the check on save. The check warns when `ask_phone` is set and no phone subscription exists.
  - **The run:** with `ask_phone`, the run's chat settings carry `ask_phone: {wait_min}`, and the origin carries `ask_phone` beside `unattended`.
  - **Hub (`calls.py:231`):** an `ask` verdict with `unattended` and `ask_phone` takes the normal ask path, and the approval expires after `wait_min`, if a phone subscription exists (`hub.push.any()`). Otherwise it refuses as today.
  - **Agent (`local.py:58`):** `ask_user` does the same for questions. A timed-out card is refused with code `unattended_timeout`, and the run goes on as a refused one does today. The desktop and phone notifications come from 4.3 (`scheduled: true`), titled "Scheduled task needs you".
  - The task's judgement log records each ask and its outcome.
  *Done when:*
  - `utils/tests/tools/test_unattended.py`: refuse unchanged; `ask_phone` with a subscription creates a card that expires; `ask_phone` without a subscription refuses.
  - `services/agent/tests/test_tasks_ask_phone.py`: a run's card answered in time continues; a timeout continues with the refusal; an `ask_user` question.
  - The task page and schema tests.

**Checks & deliverables — Phase 6**
- [ ] A scheduled task set to `ask_phone` reaches a card. The phone is notified, approved from the notification, and the run finishes. With no answer it times out and finishes, saying what it skipped.
- [ ] A message sent from the phone shows "from your phone", and the agent's answer is short.
- [ ] Delivered: `X-GAIFA-Device`, `origin.remote`, `when_stuck = "ask_phone"`.

## Phase 7 — On the real phone (S)

The user's Android phone against the installed hub. These also close lan-access's open checks (its lines for Phase 1, 2 and 3), which are ticked there with a pointer here.

- [ ] Pair by QR code, install the app, open it from the home screen over mobile data.
- [ ] Chat; open an image, a 3D model and a document; dictate a message (the microphone over the Tailscale certificate); hold a voice-mode conversation over mobile data and note how its delay compares with home Wi-Fi.
- [ ] Lock the phone mid-turn, unlock: the rest of the turn appears.
- [ ] Notifications: an approval away from the desk, approved from the notification; a question opened from one; a calendar reminder; a long turn's finish; quiet hours holding a finish but passing a card.
- [ ] `gaifa lan devices` lists the phone. **Sign out** ends its stream and its push subscription within seconds. `gaifa lan tailscale off` refuses it on mobile data.
- [ ] Reboot the computer without logging in (with linger on): the phone reaches GAIFA again.
- [ ] Delivered: the checks, ticked here and in lan-access, with anything they found fixed under this plan's slug.

## 4. Deliverables

| Deliverable | Description | Location |
| --- | --- | --- |
| Tailscale | the tailnet's name and addresses, its certificate, checks and the fix for each | `utils/lan/tailscale.py` |
| The tailnet in the guard | tailnet ranges and names admitted, signed in like the home network | `utils/lan/addresses.py`, `utils/lan/guard.py` |
| SNI certificates | the Tailscale certificate for the tailnet name, GAIFA's own for the rest, swapped on renewal | `utils/lan/cert.py`, `app.py` |
| `gaifa lan tailscale` | on, off, status with linger, suspend and firewall checks | `utils/cli.py` |
| Pairing | a one-time QR code on this machine signs a phone in | `utils/lan/pair.py`, `utils/routes/lan.py`, `/pair` |
| The installable app | manifest, icons, service worker, offline page | `web/manifest.webmanifest`, `web/icons/`, `web/sw.js`, `web/offline.html` |
| Resume | streams reconnect and catch up after the phone sleeps | `web/api.js`, `web/chat/chat-streams.js` |
| Phone layout | Chat under 700 px: drawer, one pane, composer above the keyboard, a wide dock | `web/chat/`, `web/Hub.dc.html` |
| Needs you | every waiting card across chats, with one-tap decisions where allowed | agent `GET /v1/pending`, `web/chat/chat-pending.js` |
| Web Push | VAPID keys, subscriptions per device, sending, routing (away, quiet hours, details) | `utils/push/`, `utils/routes/push.py`, `[push]` |
| Notification actions | one-time signed tokens, Approve once and Deny from the notification under the risk rule | `utils/push/actions.py`, `POST /api/push/act` |
| Resolved cards | a card decided anywhere closes its desktop and phone notifications | `services/agent/agent/desktop.py`, `utils/desktop/notifier.py`, `web/sw.js` |
| The phone in the agent | `X-GAIFA-Device`, `origin.remote`, "from your phone" | `utils/proxy.py`, `services/agent/agent/loop.py` |
| Tasks that ask | `when_stuck = "ask_phone"` with a wait, else refused as today | `services/agent/agent/tasks/`, `utils/tools/calls.py`, `services/agent/agent/local.py` |
| Docs | architecture §2, §5, §6, §9, §12; brief §6, §11.7; setup guide; the `gaifa` skill | `docs/`, `.claude/skills/gaifa/`, `.agents/skills/gaifa/` |
| Tests | fake `tailscale`, fake push transport, fake clocks and presence, Node tests for the worker and layout | `utils/tests/lan/`, `utils/tests/push/`, `utils/tests/web/`, `services/agent/tests/` |
