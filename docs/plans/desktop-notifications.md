# Plan: notifications on the desktop, and the day's reminders at startup

**Asked for:** 2026-11-26 · **Status:** Built (2026-11-26); a real reboot and the sound are the user's to try

## 1. Introduction

GAIFA tells you things only inside its own page: an approval or a question docks on the chat's composer, a finished turn changes the chat's row, a calendar reminder is a toast (`POST /api/notify`, calendar plan 2.1). With the page in a background tab or closed, nothing reaches you, so a chat can wait for an hour on a card nobody sees. The user asked for notifications on the computer itself: when a chat needs you (and why), when a long one finishes, with GAIFA's logo, the chat's title and the reason, on screen for some seconds, with a quiet standard notification sound; and, when the computer starts, one notification that lists every calendar item of the day (events, to-dos, reminders, overdue ones) and stays until you close it. All of it can be turned off in Settings.

The hub sends them (it runs in the user's session as `gaifa.service`, so it has the session bus): `utils/desktop/` talks to the desktop's notification server through `notify-send` (freedesktop, any Linux desktop; actions by `--wait`) or `osascript` on macOS, and plays the sound itself (`pw-play` / `paplay` / `canberra-gtk-play`, the freedesktop sound theme's `message-new-instant`). The agent mod decides *what* happened at the end of each turn (it alone knows the chat's title, its question, its card and how long the turn took) and posts it to a new hub route; the hub decides *whether* to show it (settings, test instances, whether you are already looking at that chat). Mods' own `POST /api/notify` toasts (calendar reminders) go to the desktop too. Touches architecture §6 (routes), §9 (`[desktop]`), §14 (the agent), the brief §6 (the settings type) and §11.7.

## 2. Gaps & unanswered questions

- **What a "test instance" is:** *Assumption:* a hub started with `--dev` or `--demo-mods` (scratch hubs, the evals' hubs), any hub with `GAIFA_DESKTOP=off` in its environment (the test suite's `conftest.py` sets it), and in the agent, chats with `settings.dry_run` or `settings.harness` (eval and learner-gate chats). Sub-agents never notify on their own: what they need reaches you through their parent chat.
- **Which chat events notify:** *Assumption:* needs you (an approval card, a question, a sub-agent's forwarded card), failed (the turn ended in an error), and finished, only for turns longer than `finished_after_s` (30 s) so short back-and-forth doesn't ping you; `finished = "all"` or `"off"` change that. A scheduled task's run notifies when it finishes or fails, whatever its length.
- **When you are already looking:** *Assumption:* no chat notification for a chat that is open in a GAIFA page on this machine that is visible and focused (the page reports it, `PUT /api/desktop/presence`; pages on other devices don't count). `[desktop] when_watching = true` notifies anyway. Mod alerts and the startup list always show.
- **"When the computer first starts up":** *Assumption:* the first time the hub starts in a boot (`/proc/sys/kernel/random/boot_id`, kept in `data/state/desktop/startup.json`), once the notification server answers (it may come up after the hub at login; waited for up to 10 minutes) and the calendar mod answers (started on use if it is set to). A `gaifa restart` in the same boot shows nothing. Shown only when there is at least one item. Settings has **Show it now**.
- **What the startup list holds:** *Assumption:* today's events (with times; all-day ones first), to-dos and reminders due today, overdue to-dos, undated open to-dos (up to 10), and reminders that fired and are still unread. Every item, in one notification: critical urgency and no timeout, so the desktop keeps it until you close it (Plasma, GNOME and most servers do; one that doesn't is noted in the status). Actions: **Open calendar** and **Dismiss**.
- **The sound:** *Assumption:* the hub plays it (the same on every desktop, and testable), and tells the server not to play its own (`suppress-sound`). Default `message-new-instant` from the freedesktop sound theme; `bell`, `message`, `complete` and `dialog-information` are the other choices, `off` none. The startup list uses the same sound.
- **How long it stays:** *Assumption:* `seconds = 10` for chat and mod notifications (1–120), 0 for the startup list.
- **Clicking a notification:** *Assumption:* its default action and **Open chat** open `http://127.0.0.1:<port>/#/chat/<thread>` (or the mod's route) with `xdg-open` / `open`. A newer notification about the same chat replaces the older one.
- **Other systems:** *Assumption:* Linux with a freedesktop notification server (and WSL2 with WSLg, which has one), macOS through `osascript` (title, text and sound; no actions, no persistence). Anything else: `GET /api/desktop/status` says notifications aren't available here and nothing is sent. Not tested off this machine.
- **Nothing written outside the project root:** the only file is `data/state/desktop/startup.json`.

## 3. Phases and steps

## Phase 1 — The notifier in the hub (M)

- [x] **1.1 `[desktop]` and the sender: `utils/config.py`, `utils/desktop/`.**
  - **Config:** `DesktopCfg` in `utils/config.py` as `[desktop]`: `enabled = true`, `chats = true` (needs you), `failed = true`, `finished = "long"` (`long | all | off`), `finished_after_s = 30`, `mod_alerts = true`, `startup = true`, `seconds = 10`, `sound = "message-new-instant"` (or `off`), `when_watching = false`; in `config.example.toml`.
  - **`utils/desktop/backend.py`:** `detect()` → a `Backend` (`FreedesktopBackend` with `notify-send`, `MacBackend` with `osascript`, `NoBackend` with its reason), `available()` (the server answers: `gdbus … GetServerInformation`), `send(Note) → handle`, where `Note` is `{title, body, icon, seconds, urgency, actions, replace_key}`; with actions it waits for the click in a task and returns the action id. `body-markup` escaped.
  - **`utils/desktop/sound.py`:** `play(name)`: the first of `pw-play`, `paplay`, `canberra-gtk-play` found, on the theme file (`/usr/share/sounds/freedesktop/stereo/<name>.oga`), never blocking the caller.
  - **`utils/desktop/notifier.py`:** `Notifier(hub)`: `off_reason()` (disabled, a test instance, no backend), `chat(event)`, `alert(notification)`, `send_test()`, `status()`; per-key replacement; the icon is `web/favicon.svg` (GAIFA's logo); opening a route with `utils/cli_platform.open_url`'s rule. Started in `create_app()`'s lifespan as `hub.desktop` (no import-time work).
  *Done when:* `utils/tests/desktop/test_notifier.py`: with a fake backend and player, a test instance (`--dev`, `GAIFA_DESKTOP=off`) sends nothing; disabled sends nothing; a note has the logo, the title, the reason, the seconds and the sound; same key replaces; markup is escaped; the click opens the chat's URL; `detect()` on a PATH without the tools says why.
- [x] **1.2 The routes: `utils/routes/desktop.py`.**
  - `POST /api/desktop/chat` (from the agent mod): `{thread, title, kind: "needs_you" | "question" | "failed" | "finished", reason, seconds_taken, scheduled}`; the hub applies `[desktop]` and presence; answers `{sent, why}`.
  - `PUT /api/desktop/presence`: `{client, visible, focused, threads}` from a page; kept 90 s; only loopback clients count.
  - `POST /api/desktop/test`: a test notification with the sound. `GET /api/desktop/status`: the backend, whether the server answers, its name, the sound player, why it's off.
  - `/api/notify` (`utils/routes/notify.py`): a mod's toast with a title also goes to `hub.desktop.alert` (`mod_alerts`).
  - Response models in `utils/routes/desktop.py` (as `notify.py` keeps its own); the area registered as live.
  *Done when:* `utils/tests/desktop/test_routes.py`: each kind with the settings that allow and stop it (`finished` long/all/off and the 30 s line, `chats`, `failed`), a chat open in a focused local page sends nothing unless `when_watching`, a page on another address doesn't count, presence expires, a calendar `/api/notify` reaches the backend and the badge-only one doesn't, test and status.

**Wire — Phase 1:** nothing in the UI yet; `POST /api/desktop/test` shows a notification on this desktop.

**Checks & deliverables — Phase 1**
- [x] On the installed hub (`gaifa restart`): `curl -X POST :7000/api/desktop/test` shows GAIFA's logo, the text and plays the sound. *(2026-11-28: sent to Plasma 6.8.3, the sound by pw-play.)*
- [x] Delivered: `[desktop]`, `utils/desktop/`, `utils/routes/desktop.py`.

## Phase 2 — Chats that need you (S)

- [x] **2.1 The agent tells the hub: `services/agent/agent/desktop.py`.**
  - An `on_turn_end` hook (`server.py`): skips `dry_run`, `harness` and sub-agent chats; reads the thread's state: `waiting` → the unresolved `approval` (the tool and its `why`/description), `question` (the first question) or forwarded `agent_review` (a sub-agent's card) → `needs_you` / `question`; `error` → `failed` with the error's detail; `idle` → `finished` with the start of the last reply and the turn's length (from its `state: running` event); a scheduled run (`settings.unattended` / task) says so. Each card notifies once. `HubAPI.desktop(...)` posts it; a failure never touches the turn.
  *Done when:* `services/agent/tests/test_desktop_notify.py`: each case's kind and reason, the skips, once per card, a hub that refuses doesn't break the turn.
- [x] **2.2 The page says what you're looking at: `web/desktop-presence.js`.**
  - Every GAIFA page sends `PUT /api/desktop/presence` on focus, blur, visibility changes and every 30 s, with the chats open in the Chat page's panes (`web/chat/chat-layout.js`'s pane list) when the Chat page is shown; `api.js` gains `desktopPresence`, `desktopStatus`, `desktopTest`, `desktopStartup`; `web/mock.js`.
  *Done when:* `utils/tests/web/desktop-presence.test.mjs` (what it sends, when); browser check: with the chat focused a long turn doesn't notify, with another tab focused it does.

**Checks & deliverables — Phase 2**
- [ ] On the installed hub: a chat that asks for approval while its page is in the background notifies with the chat's title and the tool; a question does; a 30 s+ turn notifies when it finishes; an eval chat doesn't. *(The failed case ran live on 2026-11-28; the question and approval cases need a chat model answering, and pass in `test_desktop_notify.py`.)*

## Phase 3 — The day's reminders at startup (S)

- [x] **3.1 `utils/desktop/startup.py`.**
  - `Startup(hub).run()` in the lifespan: if `[desktop] startup` and this boot's id isn't the one in `data/state/desktop/startup.json`, wait for the notification server and the calendar mod (`GET /api/s/calendar/v1/agenda?day=today&todos=true`, `GET /api/s/calendar/v1/alerts`), build the list (§2), send it critical with no timeout, the sound, **Open calendar** (`#/calendar`) and **Dismiss**, and keep the boot id. `POST /api/desktop/startup` shows it now (whatever the boot).
  *Done when:* `utils/tests/desktop/test_startup.py`: the body for a day (events with times, all-day first, overdue and undated to-dos, unread reminders, escaping), once per boot, nothing to show sends nothing, no calendar mod sends nothing, waiting for a late server, Show now.

## Phase 4 — Settings (S)

- [x] **4.1 Settings → General → Notifications: `web/settings/schema.js`, `web/settings/blocks-desktop.js`.**
  - `desktop` in `utils/settings.py` (view, defaults, save) and `utils/api_models.py` (`DesktopSettings`, `Settings`, `SettingsPatch`); rows: Desktop notifications (on/off), When a chat needs you, When a chat fails, When a chat finishes (Long turns / Every turn / Off) and Long means (seconds), Alerts from mods (calendar reminders), Today's reminders at startup, Stays for (seconds), Sound (choices), Also when I'm looking at the chat; a block with the status (what sends them, the sound player), **Send a test** and **Show today's list now**.
  - Docs: architecture §6, §9, §14; the brief §6 (`Settings`) and §11.7; `docs/structure.md`; `web/PATCHES.md`; `CLAUDE.md`'s status line.
  *Done when:* `utils/tests/settings/test_desktop_settings.py` (default, save, Reset), `settings-schema.test.mjs`, the contract test; browser check on the installed hub: turning it off stops a test notification's chat counterpart, Send a test shows one.

**Checks & deliverables — Phases 2–4**
- [x] The whole flow on the installed hub, then `uv run pytest` green. *(2026-11-28: the hub's suite 2239 passed, the agent's 584; a real chat whose turn failed (no chat model answering) notified with its title; the question and approval cases wait for a chat model.)*
- [ ] The user: a real reboot shows the day's list *(it ran once already: the computer booted at 2026-11-27 11:10:05 and the list was shown at 11:10:34 with 1 item, `data/state/desktop/startup.json`; a restart in the same boot showed nothing)* and it stays until closed; the sound is the one they want.

## Phase 5 — A click that opens the page (S)

Asked for 2026-11-29: **Open calendar** on the day's list did nothing. Two causes, both found live: the hub starts at boot before the desktop session, so its environment has no `WAYLAND_DISPLAY`/`DISPLAY` and `xdg-open` found no browser it could start ("no method available", exit 3); and the wait for the click ran inside the hub, so a `gaifa restart` left the list on screen with buttons nobody listened to. The user also wants a click to bring GAIFA's open tab forward when there is one, else open the browser at the page. A browser brings a tab forward only from that tab's own notification, so notes go through the open tab when it may show them.

- [x] **5.1 The session's display: `utils/desktop/session.py`.** `session_env()` lays `systemctl --user show-environment`'s display keys (`WAYLAND_DISPLAY`, `DISPLAY`, `XDG_CURRENT_DESKTOP`, …) over the process's; `open_url(url, token)` runs `xdg-open` (or `gio open`, `open`; WSL as before) with them and the click's activation token (`XDG_ACTIVATION_TOKEN`, `DESKTOP_STARTUP_ID`) so the browser may come to the front. `Notifier.open(route, token)` uses it and keeps `last_open` for the status.
  *Done when:* `utils/tests/desktop/test_click.py` (the overlay, the token and env passed, a failing `xdg-open` reported).
- [x] **5.2 The click outlives the hub: `utils/desktop/waiter.py`.** `FreedesktopBackend.detached()` starts `waiter.py` in a transient user unit (`systemd-run --user --collect --unit=gaifa-note-<ref>`); it runs `notify-send --activation-token-fd`, posts `POST /api/desktop/notes/{ref}` `{event: shown, id}` and, when it closes, `{event: closed, action, route, token}`; a hub restarted since opens the route it sends (only `#/…`); with the hub down, the waiter opens the page itself. Without `systemd-run` (macOS, no systemd) the wait stays in the hub. The status says `survives_restart`.
  *Done when:* `test_click.py` (a fake `notify-send` that writes a token: told, or opened by the waiter; the unit's command; a restarted hub; a foreign URL refused; the fallback), `test_routes.py` (the notes route).
- [x] **5.3 GAIFA's open tab shows them: `web/desktop-presence.js`, `utils/desktop/notifier.py`.** The page reports `can_notify` (the browser allowed it); the hub sends a note to the most recently heard such tab as `{type: "desktop_note", ref, client, title, body (text), route, tag, sticky, seconds}` and waits 2 s for its `shown`; the tab shows a browser notification (silent: the hub plays the sound; `requireInteraction` for the day's list) whose click focuses the tab and sets `location.hash` to the route; no answer → the unit. Settings → General → Notifications says which and has **Allow in this browser**.
  *Done when:* `desktop-presence.test.mjs` (another tab's note ignored, the click, not allowed → nothing, `allow()`), `test_click.py` (the event, plain text, `page`).
- [x] **5.4 One list after a restart: `utils/desktop/startup.py`.** The list's notification id is kept in `startup.json` with the boot, so Show now after a hub restart replaces it instead of adding a second.
  *Done when:* `test_startup.py::test_a_restarted_hub_replaces_the_list`.

**Checks & deliverables — Phase 5**
- [x] On the installed hub (2026-11-29): the list shown by a unit, `gaifa restart` with it on screen (the unit kept running), **Open calendar** pressed through Plasma (`org.kde.NotificationManager.InvokeAction`): the restarted hub got `closed: open` and `xdg-open` opened `#/calendar` (`ok`; it had failed with exit 3 from the hub's own environment).
- [ ] The user: a real click brings LibreWolf forward (Plasma's activation token comes only with a real click); after **Allow in this browser**, a note from the open tab brings that tab forward.

## 4. Deliverables

| Deliverable | Description | Location |
| --- | --- | --- |
| `[desktop]` | the settings | `utils/config.py`, `config.example.toml` |
| The sender | backends (freedesktop, macOS), the sound, the notifier, the startup list | `utils/desktop/` |
| Routes | chat events, presence, test, status, Show now; `/api/notify` to the desktop | `utils/routes/desktop.py`, `utils/routes/notify.py` |
| The agent's hook | what each turn's end means for you | `services/agent/agent/desktop.py` |
| Presence | what this page shows | `web/desktop-presence.js` |
| Settings | General → Notifications | `web/settings/schema.js`, `web/settings/blocks-desktop.js` |
| Opening a page | the session's display, the waiter in its own unit, notes through the open tab | `utils/desktop/session.py`, `utils/desktop/waiter.py`, `web/desktop-presence.js` |
| Tests | fake backend and player, routes, the agent hook, the page | `utils/tests/desktop/`, `services/agent/tests/test_desktop_notify.py`, `utils/tests/web/` |
