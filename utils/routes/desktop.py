"""The `desktop` area (plan desktop-notifications 1.2): notifications on this computer.

`POST /api/desktop/chat` is the agent mod telling the hub that a chat needs you, failed or finished; the hub decides
from `[desktop]` and from what GAIFA pages on this machine show (`PUT /api/desktop/presence`) whether it becomes a
notification. `POST /api/desktop/test`, `POST /api/desktop/startup` (the day's list now) and `GET /api/desktop/status`
are Settings → General → Notifications."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Path, Request
from pydantic import BaseModel, ConfigDict, Field

from utils.services import ServiceError

router = APIRouter(tags=["desktop"])


class ChatEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thread: str = Field(min_length=1, max_length=100)
    title: str | None = Field(None, max_length=300, description="The chat's title")
    kind: Literal["needs_you", "question", "failed", "finished"]
    reason: str | None = Field(None, max_length=2000, description="Why: the tool it asks for, its question, the error, the start of its reply")
    seconds_taken: float | None = Field(None, ge=0, description="The turn's length (finished)")
    scheduled: bool = Field(False, description="A scheduled task's run")


class Presence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client: str = Field(min_length=1, max_length=64, description="The page's own id")
    visible: bool
    focused: bool
    threads: list[str] = Field([], max_length=32, description="The chats open in its panes")
    can_notify: bool = Field(False, description="The browser lets this tab show notifications: notes go through it, and a click brings it forward")


class NoteEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event: Literal["shown", "closed"]
    id: int | None = Field(None, description="The notification server's id")
    action: str | None = Field(None, max_length=40, description="The action chosen (default, open, dismiss); null: closed or timed out")
    token: str | None = Field(None, max_length=500, description="The click's activation token (xdg-activation), so the browser may come forward")
    route: str | None = Field(None, max_length=300, pattern=r"^#/", description="Where Open goes, for a hub restarted since it was shown")


class Ok(BaseModel):
    ok: bool = Field(description="False: a note this hub doesn't know (it restarted) that wasn't a click to open")


class Counted(BaseModel):
    counted: bool = Field(description="False: a page on another device, which doesn't count")


class Sent(BaseModel):
    sent: bool
    why: str | None = Field(description="Why it wasn't shown")


class DesktopStatus(BaseModel):
    backend: str = Field(description="freedesktop (notify-send), macos (osascript) or none")
    available: bool = Field(description="The desktop's notification server answers")
    server: str | None = Field(description="Its name and version (Plasma 6.8.3)")
    problem: str | None
    off: str | None = Field(description="Why GAIFA sends none (Settings, a test instance, no tool); null: it does")
    sound_player: str | None = Field(description="What plays the sound (pw-play, paplay, canberra-gtk-play)")
    actions: bool = Field(description="Its notifications have Open buttons")
    sent: int
    last: dict[str, Any] | None = Field(description="The last note: title, ts, key and how it went out (page, unit, process)")
    last_open: dict[str, Any] | None = Field(None, description="The last click that opened a page: route, ok, how")
    tab: bool = Field(False, description="An open GAIFA tab on this machine shows the notes (a click brings it forward)")
    survives_restart: bool = Field(False, description="Clicks are waited for in their own systemd unit, so they work after a hub restart")
    startup: dict[str, Any] | None = Field(None, description="The startup list: the boot it was last shown for, and when")


def _desktop(request: Request) -> Any:
    d = getattr(request.app.state.hub, "desktop", None)
    if d is None:
        raise ServiceError(503, "not_ready", "The desktop notifier hasn't started")
    return d


@router.post("/api/desktop/chat", summary="A chat needs you, failed or finished: a notification on this computer, if wanted", response_model=Sent)
async def chat(request: Request, body: ChatEvent) -> dict[str, Any]:
    return await _desktop(request).chat(body.model_dump())


@router.put("/api/desktop/presence", summary="What a GAIFA page shows: chats open in a focused page on this machine don't notify", response_model=Counted)
async def presence(request: Request, body: Presence) -> dict[str, Any]:
    host = request.client.host if request.client else None
    counted = _desktop(request).presence.update(body.client, body.visible, body.focused, body.threads, host, body.can_notify)
    return {"counted": counted}


@router.post("/api/desktop/notes/{ref}", summary="What became of a note: shown (its id) or closed (the action, the click's token); Open opens its page",
             response_model=Ok)
async def note_event(request: Request, body: NoteEvent, ref: str = Path(pattern=r"^[0-9a-f]{12}$")) -> dict[str, Any]:
    ok = await _desktop(request).note_event(ref, body.event, body.id, body.action, body.token, body.route)
    return {"ok": ok}


@router.post("/api/desktop/test", summary="A test notification, with the sound", response_model=Sent)
async def test(request: Request) -> dict[str, Any]:
    return await _desktop(request).test()


@router.post("/api/desktop/startup", summary="The startup list now: today's events, to-dos and reminders, until closed", response_model=Sent)
async def startup(request: Request) -> dict[str, Any]:
    hub = request.app.state.hub
    st = getattr(hub, "desktop_startup", None)
    if st is None:
        raise ServiceError(503, "not_ready", "The desktop notifier hasn't started")
    return await st.show(force=True)


@router.get("/api/desktop/status", summary="Whether GAIFA can notify this desktop, how, and why not", response_model=DesktopStatus)
async def status(request: Request) -> dict[str, Any]:
    hub = request.app.state.hub
    out = await _desktop(request).status()
    st = getattr(hub, "desktop_startup", None)
    out["startup"] = st.last() if st is not None else None
    return out
