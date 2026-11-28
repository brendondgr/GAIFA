"""A small stand-in for GAIFA's tools API (the real one is tested in utils/tests/tools): the index,
schemas, calls with permissions and approvals, jobs, outputs, skills and the event stream.

Tools: hub_list_services (core, read), fake_get (read), fake_make_image (generate, asks aspect),
fake_render (generate job, `seconds`), fake_wipe (destructive), fake_fail (read, errors),
gen3d_make_3d (generate job), tts_speak (generate), hub_read_document and hub_search_document (core,
read; plan 24.4) over documents added with `doc()`, which also answer `/text` and `/page/{n}.png`, and
hub_set_preference (core, write; in the ask list as in the hub's defaults, so it asks in every mode
except Plan, which refuses it).
"""

from __future__ import annotations

import asyncio
import base64
import fnmatch
import hashlib
import json
import re
import time
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAEElEQVR4nGP4z8AARAwQBQA/5Qf8oNBe9QAAAABJRU5ErkJggg==")


def T(name: str, mod: str, risk: str, props: dict[str, Any], required: list[str] | None = None, core: bool = False,
      ask: list[str] | None = None, job: bool = False, desc: str = "") -> dict[str, Any]:
    return {"name": name, "mod": mod, "risk": risk, "core": core, "summary": desc or name, "available": True,
            "description": desc or name, "parameters": {"type": "object", "properties": props, "required": required or [],
                                                         "additionalProperties": False},
            "ask": ask or [], "examples": [], "job": job, "source": "manifest"}


TOOLS = [
    T("hub_list_services", "hub", "read", {}, core=True, desc="List the mods"),
    T("fake_get", "fake", "read", {"id": {"type": "string"}}, ["id"], desc="Read one item"),
    T("fake_make_image", "fake", "generate", {"prompt": {"type": "string"}, "aspect": {"type": "string", "enum": ["1:1", "16:9"]},
                                               "image": {"type": "string", "format": "gaifa-file", "x-kind": "image"}},
      ["prompt"], ask=["aspect"], desc="Make an image from text"),
    T("fake_render", "fake", "generate", {"prompt": {"type": "string"}, "seconds": {"type": "number"}}, ["prompt"], job=True,
      desc="Render a video job"),
    T("fake_live", "fake", "generate", {"prompt": {"type": "string"}}, ["prompt"], job=True,
      desc="A job that reports live progress (plan 44.2)"),
    T("fake_wipe", "fake", "destructive", {"id": {"type": "string"}}, ["id"], desc="Delete an item"),
    T("fake_fail", "fake", "read", {}, desc="Always fails"),
    T("gen3d_make_3d", "gen3d", "generate", {
        "prompt": {"type": "string"}, "image": {"type": "string", "format": "gaifa-file", "x-kind": "image"},
        "engine": {"type": "string", "enum": ["cube3d", "trellis2", "hunyuan21", "sam3d_body"], "x-options": {   # plan 20.4
            "cube3d": {"label": "Cube3D", "excludes": ["image"], "default": True, "good_for": "a mesh from text"},
            "trellis2": {"label": "TRELLIS.2", "needs": ["image"], "default": True, "good_for": "objects"},
            "hunyuan21": {"label": "Hunyuan3D 2.1", "needs": ["image"], "good_for": "characters"},
            "sam3d_body": {"label": "SAM 3D Body", "needs": ["image"], "good_for": "a person's body"}}}},
      job=True, ask=["engine"], desc="Make a 3D model from text or a picture"),
    T("tts_speak", "tts", "generate", {"text": {"type": "string"}, "name": {"type": "string"}}, ["text"], ask=["name"],
      desc="Speak text aloud"),
    T("hub_read_document", "hub", "read", {"ref": {"type": "string"}, "offset": {"type": "integer"}, "pages": {"type": "string"},
                                           "limit": {"type": "integer"}}, ["ref"], core=True, desc="Read a document's text"),
    T("hub_search_document", "hub", "read", {"ref": {"type": "string"}, "query": {"type": "string"}}, ["ref", "query"], core=True,
      desc="Search a document's text"),
    T("hub_set_preference", "hub", "write", {"tool": {"type": "string"}, "field": {"type": "string"}, "value": {},
                                             "cue": {"type": "string"}}, ["value"], core=True, desc="Save a lasting preference"),
    # structured-memory 3.2: the agent mod's own tools, run by the agent app itself (FakeHub.agent_app)
    T("agent_memory_save", "agent", "write", {"text": {"type": "string"}, "about": {"type": "array", "items": {"type": "string"}},
                                              "kind": {"type": "string"}, "replaces": {"type": "string"}}, ["text"],
      desc="Remember a lasting fact"),
    T("agent_memory_entity", "agent", "write", {"entity": {"type": "string"}, "kind": {"type": "string"}, "rename": {"type": "string"},
                                                "parent": {"type": "string"}, "summary": {"type": "string"}}, ["entity"],
      desc="Make or rename an entry in memory"),
    T("agent_memory_forget", "agent", "destructive", {"fact": {"type": "string"}}, ["fact"], desc="Forget a fact"),
]
ASK = {"hub_set_preference", "agent_memory_save", "agent_memory_entity"}   # the hub's default permissions.ask
AGENT_ROUTES = {"agent_memory_save": "/v1/memory/save", "agent_memory_entity": "/v1/memory/entity",
                "agent_memory_forget": "/v1/memory/forget"}


def _model_view(t: dict[str, Any]) -> dict[str, Any]:
    props = {k: {kk: vv for kk, vv in p.items() if kk != "x-options"} for k, p in t["parameters"]["properties"].items()}
    return {**t, "parameters": {**t["parameters"], "properties": props}}


class FakeHub:
    def __init__(self) -> None:
        self.tools = {t["name"]: t for t in TOOLS}
        self.more_services: list[dict[str, Any]] = []
        self.refuse: dict[str, dict[str, Any]] = {}       # tool → the error the hub answers it with at once
        self.calls: list[dict[str, Any]] = []         # every executed call: {name, arguments, mode}
        self.attempts: list[dict[str, Any]] = []      # every call request
        self.approvals: dict[str, dict[str, Any]] = {}
        self.running: dict[str, dict[str, Any]] = {}
        self.outputs: dict[str, dict[str, Any]] = {}
        self.cancelled: list[str] = []
        self.decisions: list[dict[str, Any]] = []     # every POST /api/approvals/{id} body
        self.ended_grants: list[str] = []             # DELETE /api/grants?thread= (plan 25.2)
        self.desktop: list[dict[str, Any]] = []       # POST /api/desktop/chat (desktop-notifications 2.1)
        self.desktop_status = 200
        self.views: list[str] = []
        self.prefs: list[dict[str, Any]] = []         # /api/prefs (plan 21.4)
        self.feedback: list[dict[str, Any]] = []      # /api/outputs/{id}/feedback                    # the `view` each GET /api/tools asked for
        self.subs: set[asyncio.Queue[dict[str, Any]]] = set()
        self.skills = {("fake", "drawing"): {"description": "How to pick image settings", "body": "Use 16:9 for landscapes."}}
        self.app = self._app()
        self.n = 0
        self.page_views: list[tuple[str, int]] = []
        self.texts: dict[str, dict[str, Any]] = {}     # documents (plan 24): oid → {text, pages: [(start, end)], outline}
        self.chats: dict[str, dict[str, Any]] = {}     # the embed mod's `chats` (plan 28.5): tid → {title, summary, …}
        self.chat_deletes: list[str] = []
        self.embed_up = True
        self.learning = True                           # False: hub_set_preference answers learning_off
        self.agent_app: Any = None                     # the agent's app: agent_memory_* calls go to it (structured-memory 3.2)
        self.workspace: dict[str, Any] | None = None   # plan 34: the workspace mod's folders by environment (None: not running)
        self.grants: list[dict[str, Any]] = []         # GET /api/grants
        self.folder_origins: list[dict[str, Any]] = []  # the X-GAIFA-Origin of each GET /api/s/workspace/v1/folders
        self.ws_envs: dict[str, Any] = {}             # plan projects 2.3: the workspace mod's environments by id
        self.pages: dict[str, str] = {}               # plan projects 3.1: /api/web/read's pages by URL
        self.page_fail: set[str] = set()
        self.page_delay = 0.0
        self.page_reads: list[str] = []
        # skill-sources 2.2: the workspace's skills by environment ({skills, instructions}) and what reads return by id
        self.ws_skills: dict[str, dict[str, Any]] = {}
        self.ws_texts: dict[str, dict[str, Any]] = {}
        self.screen_down = False
        self.calendar: str | None = None                # calendar 5.2: the agenda's text (None: the mod isn't running)
        self.cal_items: dict[str, list[dict[str, Any]]] = {}   # calendar 6.2: an item's occurrences ({occurrence, ts, end_ts, title})
        self.cal_down = False
        self.agenda_calls: list[dict[str, Any]] = []
        self.texts: dict[str, dict[str, Any]] = {}       # structured-memory 2.1: the embed mod's text collections
        self.embed_down = False
        self.search_delay = 0.0                          # chat-responsive 1.1: a slow search by meaning
        self.synonyms: list[tuple[str, str]] = []        # (query word, text word) pairs the fake treats as close in meaning
        self.judge_up = True                             # scheduled-tasks 2.2: GET /api/judge/status
        self.grant_fail: set[str] = set()                # tools POST /api/grants refuses (unknown_tool)
        self.settings_extra: dict[str, Any] = {}         # more of GET /api/settings (agent-workflows: `workflows`)

    def publish(self, ev: dict[str, Any]) -> None:
        for q in list(self.subs):
            q.put_nowait(ev)

    def _output(self, kind: str, title: str, prompt: str) -> dict[str, Any]:
        self.n += 1
        oid = hashlib.sha1(f"{title}{self.n}".encode()).hexdigest()[:12]
        o = {"id": oid, "service": "fake", "kind": kind, "title": title, "url": f"/api/outputs/{oid}/file",
             "preview": f"/api/outputs/{oid}/preview", "meta": {"prompt": prompt}, "files": [], "created_ts": time.time(),
             "size_bytes": len(PNG), "path": f"outputs/fake/{oid}.png"}
        self.outputs[oid] = o
        return {"output_id": oid, "ref": f"output:{oid}", "kind": kind, "title": title, "url": o["url"],
                "preview": o["preview"], "summary": title, "prompt": prompt}

    def doc(self, title: str, pages: list[str] | None = None, text: str | None = None, kind: str = "document",
            subtype: str = "pdf", outline: list[dict[str, Any]] | None = None) -> str:
        """A text or document output, as the hub extracts it: PDF pages start `--- page N ---`. Returns its id."""
        self.n += 1
        oid = hashlib.sha1(f"{title}{self.n}".encode()).hexdigest()[:12]
        spans, parts, at = [], [], 0
        for i, p in enumerate(pages or []):
            chunk = ("\f" if i else "") + f"--- page {i + 1} ---\n" + p
            spans.append((at, at + len(chunk)))
            parts.append(chunk)
            at += len(chunk)
        body = "".join(parts) if pages else (text or "")
        self.texts[oid] = {"text": body, "pages": spans, "outline": outline or []}
        self.outputs[oid] = {"id": oid, "service": "uploads", "kind": kind, "subtype": subtype, "title": title,
                             "url": f"/api/outputs/{oid}/file", "preview": None, "meta": {}, "files": [], "created_ts": time.time(),
                             "size_bytes": len(body), "path": f"outputs/uploads/{oid}-{title}"}
        return oid

    def window(self, oid: str, offset: int = 0, limit: int = 12000, page: int | None = None, pages: str | None = None) -> dict[str, Any]:
        d = self.texts[oid]
        text, spans = d["text"], d["pages"]
        spec = pages or (str(page) if page else None)
        start, stop = offset, len(text)
        if spec:
            a, _, b = spec.partition("-")
            a, b = int(a), int(b or a)
            if not spans or b > len(spans) or a < 1:
                raise HTTPException(404, {"code": "no_page", "detail": f"No page {spec}"})
            start, stop = spans[a - 1][0], spans[b - 1][1]
        end = min(stop, start + limit)
        page_of = next((i + 1 for i, (s, e) in enumerate(spans) if s <= start < e), None)
        scanned = [i + 1 for i, (s, e) in enumerate(spans) if len(text[s:e].split("---\n", 1)[-1].strip()) < 20]
        return {"text": text[start:end], "offset": start, "next_offset": end if end < len(text) else None, "total_chars": len(text),
                "tokens": (len(text) + 3) // 4, "pages": len(spans), "lines": text.count("\n") + (0 if text.endswith("\n") else 1) if text else 0, "page_of_offset": page_of,
                "outline": d["outline"], "scanned": scanned, "truncated": False, "notes": []}

    async def _execute(self, cid: str, name: str, args: dict[str, Any], mode: str) -> dict[str, Any]:
        self.calls.append({"name": name, "arguments": args, "mode": mode, "call_id": cid})
        if name == "fake_fail":
            return {"status": "error", "call_id": cid, "tool": name, "error": {"code": "upstream_error", "detail": "it broke", "fix": "try later"}}
        if name == "fake_make_image":
            return {"status": "done", "call_id": cid, "tool": name, "result": {"aspect": args.get("aspect")},
                    "outputs": [self._output("image", args["prompt"], args["prompt"])]}
        if name == "tts_speak":
            return {"status": "done", "call_id": cid, "tool": name, "result": {"voice": args.get("name")},
                    "outputs": [self._output("audio", args["text"][:40], args["text"])]}
        if name == "fake_live":
            return {"status": "done", "call_id": cid, "tool": name, "result": {"state": "done"}, "outputs": [self._output("image", args["prompt"], args["prompt"])]}
        if name in ("fake_render", "gen3d_make_3d"):
            await asyncio.sleep(float(args.get("seconds") or 0.3))
            kind = "video" if name == "fake_render" else "model3d"
            return {"status": "done", "call_id": cid, "tool": name, "result": {"state": "done"},
                    "outputs": [self._output(kind, args["prompt"], args["prompt"])]}
        if name in ("hub_read_document", "hub_search_document"):
            oid = str(args.get("ref", "")).removeprefix("output:")
            if oid not in self.texts:
                return {"status": "error", "call_id": cid, "tool": name, "error": {"code": "unknown_output", "detail": f"{args.get('ref')!r}?"}}
            if name == "hub_search_document":
                q = str(args["query"]).lower()
                text = self.texts[oid]["text"]
                hits = [f"[line {i + 1}] {line}" for i, line in enumerate(text.split("\n")) if all(w in line.lower() for w in q.split())]
                return {"status": "done", "call_id": cid, "tool": name, "result": f"{len(hits)} hit(s):\n<untrusted source=\"output:{oid}\">\n"
                        + "\n".join(hits) + "\n</untrusted>"}
            try:
                w = self.window(oid, int(args.get("offset") or 0), int(args.get("limit") or 12000), pages=args.get("pages"))
            except HTTPException as e:
                return {"status": "error", "call_id": cid, "tool": name, "error": e.detail}
            nxt = f"next: offset {w['next_offset']}" if w["next_offset"] is not None else "end of the document"
            return {"status": "done", "call_id": cid, "tool": name,
                    "result": f"output:{oid}\n<untrusted source=\"output:{oid}\">\n{w['text']}\n</untrusted>\n{nxt}"}
        if name == "hub_set_preference":
            if not self.learning:
                return {"status": "error", "call_id": cid, "tool": name,
                        "error": {"code": "learning_off", "detail": "learning is turned off (Settings → Learning)"}}
            p = {"id": f"pref_{len(self.prefs) + 1}", "scope": "tool" if args.get("tool") else "agent", "tool": args.get("tool"),
                 "field": args.get("field"), "thread": None, "value": args["value"], "when": {}, "cue": args.get("cue") or "",
                 "source": "stated", "state": "active", "evidence": [], "seen": 1}
            self.prefs.append(p)
            return {"status": "done", "call_id": cid, "tool": name,
                    "result": {"saved": {k: p[k] for k in ("id", "scope", "tool", "field", "value", "when")}}}
        if name in AGENT_ROUTES and self.agent_app is not None:     # the hub proxies these to the agent mod
            import httpx
            origin = json.dumps({"service": "agent", "thread": self.attempts[-1]["origin"].get("thread")} if self.attempts else {})
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.agent_app), base_url="http://agent") as c:
                r = await c.post(AGENT_ROUTES[name], json=args, headers={"X-GAIFA-Origin": origin})
            if r.status_code >= 400:
                return {"status": "error", "call_id": cid, "tool": name, "error": r.json()}
            return {"status": "done", "call_id": cid, "tool": name, "result": r.json()}
        if name == "hub_list_services":
            return {"status": "done", "call_id": cid, "tool": name, "result": {"services": [{"id": "fake", "state": "ready"}]}}
        return {"status": "done", "call_id": cid, "tool": name, "result": {"ok": True, **args}}

    def _start(self, name: str, args: dict[str, Any], mode: str) -> dict[str, Any]:
        cid = f"call_{len(self.running) + len(self.calls) + 1}_{int(time.time() * 1000) % 100000}"
        st: dict[str, Any] = {"status": "running", "call_id": cid, "tool": name, "progress": 0.0, "changed": asyncio.Event()}

        async def run() -> None:
            try:
                if name == "fake_live":                       # plan 44.2: three steps, each with a new preview frame
                    for i in range(1, 4):
                        st["progress"], st["live"] = i / 4, {"stage": "sampling", "step": i, "steps": 3,
                                                             "preview": {"url": "/api/s/fake/v1/p", "seq": i}}
                        st["changed"].set()
                        st["changed"] = asyncio.Event()
                        await asyncio.sleep(1.5)
                st.update(await self._execute(cid, name, args, mode))
            except asyncio.CancelledError:
                st.update({"status": "cancelled"})
                self.cancelled.append(cid)

        st["task"] = asyncio.create_task(run())
        self.running[cid] = st
        return st

    @staticmethod
    def public(st: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in st.items() if k not in ("task", "changed")}

    async def _wait(self, st: dict[str, Any], wait: float) -> dict[str, Any]:
        try:
            await asyncio.wait_for(asyncio.shield(st["task"]), timeout=wait)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            pass
        return self.public(st)

    def _app(self) -> FastAPI:
        app = FastAPI()

        @app.get("/api/tools/index")
        def index() -> list:
            return [{k: t[k] for k in ("name", "mod", "risk", "core", "summary", "available", "group", "state", "why", "turn_on") if k in t} for t in self.tools.values()]

        @app.get("/api/tools")
        def tools(names: str | None = None, q: str | None = None, view: str = "full") -> list:
            self.views.append(view)
            if view == "model":                        # the hub writes x-options into the descriptions; here they're just dropped
                return [_model_view(t) for t in tools_full(names, q)]
            return tools_full(names, q)

        def tools_full(names: str | None, q: str | None) -> list:
            if q is not None:
                words = q.lower().split()
                return [t for t in self.tools.values() if any(w in (t["name"] + t["description"]).lower() for w in words)][:8]
            if names:
                want = names.split(",")
                missing = [n for n in want if n not in self.tools]
                if missing:
                    raise HTTPException(404, {"code": "unknown_tool"})
                return [self.tools[n] for n in want]
            return list(self.tools.values())

        @app.post("/api/tools/{name}/call")
        async def call(name: str, request: Request, wait: float = 1800) -> dict:
            body = await request.json()
            args, mode = body.get("arguments") or {}, body.get("mode") or "manual"
            self.attempts.append({"name": name, "arguments": args, "mode": mode, "origin": body.get("origin")})
            t = self.tools.get(name)
            if t is None:
                return {"status": "error", "tool": name, "error": {"code": "unknown_tool", "detail": f"no tool {name}"}}
            if name in self.refuse:                         # capability-enablement 2.3: a tool the hub refuses at once
                return {"status": "error", "tool": name, "error": dict(self.refuse[name])}
            if name == "hub_enable_service":                # turns a mod on: its tools stop being refused
                for n in [n for n, tt in self.tools.items() if tt["mod"] == args.get("id")]:
                    self.refuse.pop(n, None)
                return {"status": "done", "tool": name, "call_id": "call_en", "result": {"id": args.get("id"), "enabled": True, "state": "ready"}}
            filled = []
            for k, p in t["parameters"]["properties"].items():     # x-options defaults, as the hub fills them (plan 20.1)
                o = p.get("x-options") or {}
                if k not in args and o:
                    pick = next((v for v, x in o.items() if x.get("default") and all(n in args for n in x.get("needs", []))
                                 and not any(n in args for n in x.get("excludes", []))), None)
                    if pick:
                        args = {**args, k: pick}
                        filled.append(k)
            missing = [r for r in t["parameters"]["required"] if r not in args]
            if missing:
                return {"status": "error", "tool": name, "error": {"code": "invalid_arguments", "detail": f"{missing[0]} is required",
                                                                   "fix": f"add {missing[0]}"}}
            risk = t["risk"]
            if (body.get("origin") or {}).get("read_only") and risk not in ("read", "network"):   # agent-workflows 1.4
                return {"status": "denied", "tool": name, "error": {"code": "read_only", "detail": f"{name}: this sub-agent only reads",
                                                                   "fix": "say what should change"}}
            if mode in ("plan", "read_only") and risk != "read":
                return {"status": "denied", "tool": name, "error": {"code": "denied", "detail": "Plan mode: only tools that read can run"}}
            asks = name in ASK or (risk != "read" and not (mode in ("accept_edits", "auto", "bypass") and risk != "destructive"))
            origin = body.get("origin") or {}
            grant = next((g for g in self.grants if g.get("thread") in (origin.get("thread"), origin.get("root") or origin.get("thread"))
                          and fnmatch.fnmatchcase(name, g["tool"])
                          and (g.get("key") in (None, "*") or g.get("key") in str(args.get("url") or ""))), None)
            if asks and grant is not None:               # scheduled-tasks 2.1: a chat's grant runs it
                return {**await self._wait(self._start(name, args, mode), wait), "grant_id": grant["id"]}
            if asks and origin.get("unattended"):       # no one to ask: refused (scheduled-tasks 2.1)
                return {"status": "denied", "tool": name, "error": {"code": "unattended", "detail": f"{name}: asks first; no one is here",
                                                                   "fix": "do without it"}}
            if asks:
                aid = f"ap_{len(self.approvals) + 1}"
                a = {"id": aid, "tool": name, "arguments": args, "ask_fields": t["ask"], "risk": risk, "origin": body.get("origin") or {},
                     "state": "pending", "created_ts": time.time(), "call_id": None, "final": None}
                self.approvals[aid] = a
                self.publish({"type": "approval", "approval": a})
                return {**({"filled": filled} if filled else {}), "status": "needs_approval", "tool": name, "approval_id": aid, "arguments": args, "ask_fields": t["ask"],
                        "risk": risk, "schema": t["parameters"], "description": t["description"]}
            return await self._wait(self._start(name, args, mode), wait)

        @app.get("/api/tools/calls/{cid}")
        async def call_status(cid: str, wait: float = 0, changed: bool = False) -> dict:
            st = self.running.get(cid)
            if st is None:
                raise HTTPException(404, "no call")
            if changed and st["status"] == "running":        # plan 44.2: answer at the next progress
                waits = [asyncio.ensure_future(asyncio.shield(st["task"])), asyncio.ensure_future(st["changed"].wait())]
                await asyncio.wait(waits, timeout=wait, return_when=asyncio.FIRST_COMPLETED)
                for w in waits:
                    w.cancel()
                return self.public(st)
            return await self._wait(st, wait)

        @app.post("/api/tools/calls/{cid}/cancel")
        async def cancel(cid: str) -> dict:
            st = self.running.get(cid)
            if st is None:
                raise HTTPException(404, "no call")
            st["task"].cancel()
            await asyncio.gather(st["task"], return_exceptions=True)
            return self.public(st)

        @app.get("/api/tools/calls/{cid}/result")
        def call_result(cid: str, offset: int = 0, limit: int = 8000) -> dict:
            st = self.running[cid]
            text = json.dumps(st.get("result"))
            return {"call_id": cid, "offset": offset, "limit": limit, "total": len(text), "text": text[offset:offset + limit]}

        @app.get("/api/approvals/{aid}")
        def approval(aid: str) -> dict:
            return self.approvals[aid]

        @app.post("/api/desktop/chat")
        async def desktop_chat(request: Request):
            self.desktop.append(await request.json())
            return JSONResponse({"sent": True, "why": None}, status_code=self.desktop_status)

        @app.post("/api/approvals/{aid}")
        async def decide(aid: str, request: Request, wait: float = 0) -> Any:
            body = await request.json()
            self.decisions.append(body)
            a = self.approvals.get(aid)
            if a is None:
                raise HTTPException(404, "no approval")
            if a["state"] != "pending":
                return Response(json.dumps({"detail": "already decided", "code": "already_decided"}), 409, media_type="application/json")
            args = body.get("arguments") if body.get("arguments") is not None else a["arguments"]
            t = self.tools[a["tool"]]
            if "aspect" in args and args["aspect"] not in t["parameters"]["properties"].get("aspect", {}).get("enum", [args["aspect"]]):
                return Response(json.dumps({"detail": "aspect: not allowed", "code": "invalid_arguments"}), 422, media_type="application/json")
            if not body.get("approve"):
                a.update(state="denied", reason=body.get("reason"))
                self.publish({"type": "approval", "approval": a})
                return {"status": "denied", "tool": a["tool"], "approval_id": aid,
                        "error": {"code": "denied_by_user", "detail": body.get("reason") or "the user said no"}}
            st = self._start(a["tool"], args, "approved")
            a.update(state="approved", final=args, call_id=st["call_id"])
            self.publish({"type": "approval", "approval": a})
            out = await self._wait(st, wait)
            if body.get("remember") in ("thread", "always"):
                out = {**out, "grant": {"id": "gr_" + aid, "scope": body["remember"]}}
                if body["remember"] == "thread":                # agent-workflows 1.4: a workflow's grant is its root's
                    o = a.get("origin") or {}
                    self.grants.append({"id": "gr_" + aid, "tool": a["tool"], "thread": o.get("root") or o.get("thread"),
                                        "scope": "thread", "key": None})
            return out

        @app.get("/api/grants")
        def grants(thread: str | None = None) -> list:
            return [g for g in self.grants if not thread or g.get("thread") == thread]

        @app.post("/api/grants", status_code=201)       # scheduled-tasks 2.1: a chat's grant ahead of time
        async def add_grant(request: Request) -> Any:
            body = await request.json()
            if body["tool"] in self.grant_fail:
                return JSONResponse({"detail": f"no tool matches {body['tool']!r}", "code": "unknown_tool"}, status_code=422)
            g = {"id": f"gr_{len(self.grants) + 1}", "scope": "thread", "key": "*" if body.get("kind") == "url:any" else body.get("key"), **{k: v for k, v in body.items() if k != "key"}}
            self.grants.append(g)
            return g

        @app.get("/api/judge/status")
        def judge_status() -> dict:
            return {"available": self.judge_up, "backend": "decide", "model": "d3-lite", "detail": "" if self.judge_up else "the decide mod is off", "choices": []}

        @app.get("/api/s/workspace/v1/folders")
        def ws_folders(request: Request) -> dict:
            o = json.loads(request.headers.get("x-gaifa-origin") or "{}")
            self.folder_origins.append(o)
            granted = [{"id": f["path"].rsplit("/", 1)[-1].lower(), "path": f["path"], "level": "read", "granted": True}
                       for f in o.get("folders") or []]
            many = [self.workspace[e] for e in o.get("environments") or [] if e in (self.workspace or {})]
            if many:                                   # plan projects 2.1: the union, as the workspace mod answers it
                folders = list({f["id"]: f for e in many for f in e["folders"]}.values())
                return {"folders": [*folders, *granted], "environment": {"id": many[0]["id"], "name": many[0]["name"]},
                        "environments": [{"id": e["id"], "name": e["name"]} for e in many]}
            env = (self.workspace or {}).get(o.get("environment") or "default") or (self.workspace or {})["default"]
            return {"folders": [*env["folders"], *granted], "environment": {"id": env["id"], "name": env["name"]}}

        # plan projects 3.1: the hub's POST /api/web/read: a new text output per fetch (self.pages: url → text;
        # self.page_fail: urls that time out; self.page_delay: seconds each read takes)
        @app.post("/api/web/read")
        async def web_read(request: Request) -> Any:
            url = (await request.json())["url"]
            self.page_reads.append(url)
            if self.page_delay:
                await asyncio.sleep(self.page_delay)
            if url in self.page_fail or url not in self.pages:
                return JSONResponse({"detail": "the page didn't answer in 20 s", "code": "timeout"}, 504)
            title = url.rstrip("/").rsplit("/", 1)[-1].replace("-", " ").title()
            oid = self.doc(title, text=self.pages[url], kind="text", subtype="markdown")
            return {"output": self.outputs[oid], "url": url, "final_url": url, "title": title, "kind": "text",
                    "chars": len(self.pages[url]), "screening": None}

        # plan projects 2.3: the workspace mod's environments, enough for a project's own folders (Read by default,
        # anything under a GAIFA folder capped at Read, as the mod does)
        def ws_env(eid: str) -> Any:
            e = self.ws_envs.get(eid)
            return e if e else JSONResponse({"detail": f"there is no environment {eid!r}", "code": "unknown_environment"}, 404)

        @app.post("/api/s/workspace/v1/environments")
        async def ws_env_create(request: Request) -> Any:
            body = await request.json()
            if any(e["name"].lower() == body["name"].lower() for e in self.ws_envs.values()):
                return JSONResponse({"detail": "exists", "code": "exists"}, 409)
            e = {"id": body.get("id") or body["name"].lower(), "name": body["name"], "folders": [],
                 **({"project": body["project"]} if body.get("project") else {})}
            self.ws_envs[e["id"]] = e
            return e

        @app.get("/api/s/workspace/v1/environments/{eid}")
        def ws_env_get(eid: str) -> Any:
            return ws_env(eid)

        @app.delete("/api/s/workspace/v1/environments/{eid}")
        def ws_env_delete(eid: str) -> Any:
            return {"deleted": eid} if self.ws_envs.pop(eid, None) else ws_env(eid)

        @app.post("/api/s/workspace/v1/environments/{eid}/folders")
        async def ws_env_add(eid: str, request: Request) -> Any:
            e, body = ws_env(eid), await request.json()
            if not isinstance(e, dict):
                return e
            if "GAIFA" in body["path"] and body.get("level", "read") != "read":
                return JSONResponse({"detail": f"{body['path']} can't go above Read", "code": "capped"}, 422)
            f = {"id": body["path"].rstrip("/").rsplit("/", 1)[-1].lower(), "path": body["path"], "level": body.get("level", "read"),
                 "exists": not body["path"].startswith("/nowhere")}   # scheduled-tasks 3.1: a missing folder
            e["folders"].append(f)
            return f

        @app.patch("/api/s/workspace/v1/environments/{eid}/folders/{fid}")
        async def ws_env_change(eid: str, fid: str, request: Request) -> Any:
            e = ws_env(eid)
            f = next((x for x in e["folders"] if x["id"] == fid), None) if isinstance(e, dict) else None
            if f is None:
                return JSONResponse({"detail": f"there is no folder {fid!r}", "code": "unknown_folder"}, 404)
            f["level"] = (await request.json())["level"]
            return f

        @app.delete("/api/s/workspace/v1/environments/{eid}/folders/{fid}")
        def ws_env_remove(eid: str, fid: str) -> Any:
            e = ws_env(eid)
            if not isinstance(e, dict) or not any(x["id"] == fid for x in e["folders"]):
                return JSONResponse({"detail": f"there is no folder {fid!r}", "code": "unknown_folder"}, 404)
            e["folders"] = [x for x in e["folders"] if x["id"] != fid]
            return {"removed": fid}

        @app.get("/api/s/workspace/v1/skills")
        def ws_skills(request: Request) -> dict:
            o = json.loads(request.headers.get("x-gaifa-origin") or "{}")
            return self.ws_skills.get(o.get("environment") or "default") or {"skills": [], "instructions": []}

        @app.post("/api/screen")                                       # skill-sources 3.1: fixed patterns only
        async def screen_text(request: Request) -> Any:
            if self.screen_down:
                return JSONResponse({"detail": "the hub is restarting", "code": "unavailable"}, 503)
            text = (await request.json())["text"]
            return {"findings": [{"passage": 1, "line": i + 1, "why": "phrases aimed at an AI", "excerpt": ln[:80]}
                                 for i, ln in enumerate(text.split("\n")) if "ignore previous instructions" in ln.lower()],
                    "checked": "patterns"}

        @app.post("/api/s/workspace/v1/skills/read")
        async def ws_skill_read(request: Request) -> Any:
            body = await request.json()
            sid = body["id"]
            if body.get("raw") and f"{sid}#raw" in self.ws_texts:
                return self.ws_texts[f"{sid}#raw"]
            o = json.loads(request.headers.get("x-gaifa-origin") or "{}")
            listed = self.ws_skills.get(o.get("environment") or "default") or {}
            folder = sid.split(":", 1)[0]
            if not any(x["folder"]["id"] == folder for x in [*listed.get("skills", []), *listed.get("instructions", [])]):
                return JSONResponse({"detail": f"{folder!r} isn't one of this chat's folders", "code": "unknown_folder"}, 404)
            r = self.ws_texts.get(sid)
            return r if r else JSONResponse({"detail": f"no skill {sid!r}", "code": "not_found"}, 404)

        @app.delete("/api/grants")
        def end_grants(thread: str) -> dict:
            self.ended_grants.append(thread)
            return {"deleted": 1}

        @app.get("/api/outputs/{oid}")
        def output(oid: str) -> dict:
            if oid not in self.outputs:
                raise HTTPException(404, "no output")
            return self.outputs[oid]

        @app.post("/api/outputs/upload", status_code=201)
        async def upload(name: str, request: Request) -> dict:
            data = await request.body()
            pdf = name.lower().endswith(".pdf")
            oid = self.doc(name, text=f"(uploaded {len(data)} bytes)", kind="document" if pdf else "text", subtype="pdf" if pdf else "plain")
            return self.outputs[oid]

        @app.get("/api/outputs/{oid}/text")
        def output_text(oid: str, offset: int = 0, limit: int = 12000, page: int | None = None, pages: str | None = None) -> dict:
            if oid not in self.texts:
                raise HTTPException(409 if oid in self.outputs else 404, "no text")
            return self.window(oid, offset, limit, page, pages)

        @app.get("/api/outputs/{oid}/page/{n}.png")
        def output_page(oid: str, n: int, width: int = 1200) -> Response:
            d = self.texts.get(oid)
            if d is None or not 1 <= n <= len(d["pages"]):
                return JSONResponse({"code": "no_page", "detail": f"No page {n}"}, 404)   # the hub's error envelope
            self.page_views.append((oid, n))
            return Response(PNG, media_type="image/png")

        @app.get("/api/outputs/{oid}/file")
        @app.get("/api/outputs/{oid}/preview")
        def output_file(oid: str) -> Response:
            if oid not in self.outputs:
                raise HTTPException(404, "no output")
            return Response(PNG, media_type="image/png")

        @app.get("/api/services")
        def services() -> list:
            return [{"id": "fake", "name": "Fake", "state": "ready", "load": "loaded"},
                    *([{"id": "workspace", "name": "Workspace", "state": "ready"}] if self.workspace is not None else []),
                    *([{"id": "calendar", "name": "Calendar", "state": "ready"}] if self.calendar is not None else []),
                    *self.more_services]                     # capability-enablement 2.1: mods a test adds

        @app.get("/api/s/calendar/v1/items/{iid}")
        def cal_item(iid: str) -> dict:
            if self.cal_down:
                raise HTTPException(503, "calendar down")
            if iid not in self.cal_items:
                raise HTTPException(404, "no such item")
            return {"id": iid, "title": (self.cal_items[iid] or [{}])[0].get("title", "")}

        @app.get("/api/s/calendar/v1/items/{iid}/next")
        def cal_next(iid: str, after: str) -> dict:
            from datetime import datetime
            if self.cal_down:
                raise HTTPException(503, "calendar down")
            if iid not in self.cal_items:
                raise HTTPException(404, "no such item")
            t = datetime.fromisoformat(after).timestamp()
            nxt = next((o for o in sorted(self.cal_items[iid], key=lambda o: o["ts"]) if o["ts"] >= t), None)
            return {"item_id": iid, "next": nxt, "rev": 1}

        @app.get("/api/s/calendar/v1/agenda/prompt")
        def agenda_prompt(date: str, project: str | None = None) -> dict:
            self.agenda_calls.append({"date": date, "project": project})
            return {"text": (self.calendar or "") + (f"\nThis project's dates: {project}" if project else ""), "rev": 1, "date": date}

        @app.get("/api/memory")
        def memory() -> dict:
            return {"total_bytes": 128e9, "available_bytes": 90e9}

        @app.get("/api/approvals")
        def list_approvals(state: str = "pending", limit: int = 100) -> list:
            return [a for a in self.approvals.values() if state == "all" or a["state"] == state][:limit]

        @app.get("/api/prefs")
        def prefs(state: str | None = None, tool: str | None = None, scope: str | None = None) -> list:
            return [p for p in self.prefs if (not state or p["state"] == state) and (not tool or p.get("tool") == tool)
                    and (not scope or p["scope"] == scope)]

        @app.post("/api/prefs")
        async def new_pref(request: Request) -> dict:
            b = await request.json()
            p = {"id": f"pref_{len(self.prefs) + 1}", "scope": b.get("scope") or ("tool" if b.get("tool") else "agent"),
                 "tool": b.get("tool"), "field": b.get("field"), "thread": b.get("thread"), "value": b.get("value"), "when": b.get("when") or {},
                 "cue": b.get("cue") or "", "source": b.get("source") or "stated",
                 "state": b.get("state") or ("proposed" if b.get("source") == "inferred" else "active"),
                 "evidence": b.get("evidence") or [], "seen": b.get("seen") or 1}
            self.prefs.append(p)
            return p

        @app.patch("/api/prefs/{pid}")
        async def patch_pref(pid: str, request: Request) -> dict:
            p = next(x for x in self.prefs if x["id"] == pid)
            p.update({k: v for k, v in (await request.json()).items() if v is not None})
            return p

        @app.delete("/api/prefs/{pid}")
        def del_pref(pid: str) -> dict:
            self.prefs[:] = [p for p in self.prefs if p["id"] != pid]
            return {"id": pid, "deleted": True}

        @app.post("/api/prefs/{pid}/{verb}")
        def decide_pref(pid: str, verb: str) -> dict:
            p = next(x for x in self.prefs if x["id"] == pid)
            p["state"] = "active" if verb == "approve" else "rejected"
            return p

        @app.post("/api/outputs/{oid}/feedback")
        async def out_feedback(oid: str, request: Request) -> dict:
            b = await request.json()
            self.feedback.append({"output_id": oid, **b})
            return {"output_id": oid, "value": b["value"], "note": b.get("note", ""), "ts": time.time()}

        @app.get("/api/settings")
        def settings() -> dict:
            return {"learning": {"enabled": True, "nightly_at": "03:00", "idle_min": 60, "infer_after": 2, "fade_days": 60},
                    **self.settings_extra}

        @app.get("/api/skills")
        def skills() -> list:
            return [{"mod": m, "name": n, "description": s["description"]} for (m, n), s in self.skills.items()]

        @app.get("/api/skills/{mod}/{name}")
        def skill(mod: str, name: str) -> dict:
            s = self.skills.get((mod, name))
            if s is None:
                raise HTTPException(404, "no skill")
            return {"mod": mod, "name": name, **{k: v for k, v in s.items() if k != "file_texts"}}

        @app.get("/api/skills/{mod}/{name}/files/{path:path}")      # skill-sources 1.2
        def skill_file(mod: str, name: str, path: str) -> Any:
            s = self.skills.get((mod, name))
            text = (s or {}).get("file_texts", {}).get(path)
            if text is None:
                return JSONResponse({"detail": f"no file {path!r} in this skill", "code": "not_found"}, 404)
            return {"path": path, "text": text}

        # the embed mod's text collections (structured-memory 2.1), proxied: ranked by shared words
        @app.put("/api/s/embed/v1/texts/{ns}/{tid}")
        async def put_text(ns: str, tid: str, request: Request) -> Any:
            if self.embed_down:
                return JSONResponse({"detail": "embed is not running", "code": "service_not_running"}, 503)
            self.texts.setdefault(ns, {})[tid] = await request.json()
            return {"ns": ns, "id": tid}

        @app.delete("/api/s/embed/v1/texts/{ns}/{tid}")
        def delete_text(ns: str, tid: str) -> Any:
            if self.embed_down:
                return JSONResponse({"detail": "embed is not running", "code": "service_not_running"}, 503)
            if self.texts.get(ns, {}).pop(tid, None) is None:
                return JSONResponse({"detail": "no text", "code": "not_found"}, 404)
            return {"deleted": tid}

        @app.delete("/api/s/embed/v1/texts/{ns}")
        def delete_ns(ns: str, ids: str | None = None) -> Any:
            if ids is not None:                        # ?ids=a,b: only those (plan projects 3.2)
                got = self.texts.get(ns, {})
                return {"deleted": sum(got.pop(i, None) is not None for i in ids.split(",") if i)}
            return {"deleted": len(self.texts.pop(ns, {}))}

        @app.get("/api/s/embed/v1/texts/{ns}")
        def text_counts(ns: str) -> Any:
            if self.embed_down:
                return JSONResponse({"detail": "embed is not running", "code": "service_not_running"}, 503)
            return {"pending": 0, "done": len(self.texts.get(ns, {}))}

        @app.post("/api/s/embed/v1/texts/{ns}/search")
        async def search_texts(ns: str, request: Request) -> Any:
            if self.search_delay:
                await asyncio.sleep(self.search_delay)
            if self.embed_down:
                return JSONResponse({"detail": "embed is not running", "code": "service_not_running"}, 503)
            b = await request.json()
            q = set(re.findall(r"\w+", b["query"].lower()))
            hits = []
            for tid, t in self.texts.get(ns, {}).items():
                if b.get("ids") is not None and tid not in b["ids"]:
                    continue
                words = set(re.findall(r"\w+", (t["text"] + " " + t.get("title", "")).lower()))
                syn = sum(1 for a, z in self.synonyms if a in q and z in words)
                score = 0.5 + 0.1 * (len(q & words) + syn)
                hits.append({"id": tid, "title": t.get("title", ""), "meta": t.get("meta", {}), "score": round(score, 3)})
            hits.sort(key=lambda h: -h["score"])
            return {"results": hits[: b.get("limit", 10)], "pending": 0}

        # the embed mod's chats collection (plan 28.5), proxied as /api/s/embed/…: ranked by shared words
        @app.put("/api/s/embed/v1/chats/{tid}")
        async def put_chat(tid: str, request: Request) -> Any:
            if not self.embed_up:
                return JSONResponse({"detail": "no such service", "code": "not_found"}, 404)
            self.chats[tid] = await request.json()
            return {"thread_id": tid, "state": "pending"}

        @app.delete("/api/s/embed/v1/chats/{tid}")
        def delete_chat(tid: str) -> Any:
            self.chat_deletes.append(tid)
            if self.chats.pop(tid, None) is None:
                return JSONResponse({"detail": "not found", "code": "not_found"}, 404)
            return {"deleted": tid}

        @app.post("/api/s/embed/v1/chats/search")
        async def search_chats(request: Request) -> Any:
            if not self.embed_up:
                return JSONResponse({"detail": "no such service", "code": "not_found"}, 404)
            body = await request.json()
            words = set(body["query"].lower().split())
            scored = sorted(((len(words & set(c["summary"].lower().split())) / max(1, len(words)), tid, c)
                             for tid, c in self.chats.items()), key=lambda x: -x[0])
            return {"results": [{"thread_id": tid, "title": c.get("title"), "summary": c["summary"], "score": round(sc, 3)}
                                for sc, tid, c in scored if sc > 0][: body.get("limit", 8)], "pending": 0}

        @app.get("/api/events")
        async def events(request: Request) -> StreamingResponse:
            q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
            self.subs.add(q)

            async def gen():
                try:
                    yield ": hi\n\n"
                    while True:
                        try:
                            ev = await asyncio.wait_for(q.get(), timeout=1)
                        except asyncio.TimeoutError:
                            yield ": ping\n\n"
                            continue
                        yield f"data: {json.dumps(ev)}\n\n"
                finally:
                    self.subs.discard(q)

            return StreamingResponse(gen(), media_type="text/event-stream")

        return app
