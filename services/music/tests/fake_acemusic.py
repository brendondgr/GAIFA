#!/usr/bin/env python3
"""A stand-in for `acemusic serve`: the routes this mod uses, with a song made in about a second.

FAKE_MODE: ok | die (exits while loading) | warmfail (readiness failed) | songfail | slow (a song takes 60 s) | crash (dies mid-song).
Records its argv and environment in <out>/fake.json.
"""
import json
import math
import os
import struct
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

args = sys.argv[1:]
opt = {args[i][2:]: args[i + 1] for i in range(1, len(args) - 1) if args[i].startswith("--")}
MODE, OUT = os.environ.get("FAKE_MODE", "ok"), Path(opt["out"])
(OUT / "versions").mkdir(parents=True, exist_ok=True)
(OUT / "fake.json").write_text(json.dumps({"argv": args, "env": dict(os.environ)}))
if MODE == "die":
    print("no GPU found")
    sys.exit(3)
LM = {"loop_depth": int(opt.get("loop-depth") or 2), "flash_precision": "Q8_0" if opt.get("bits") == "8" else "Q4_K_M"}
SR, BORN, SONGS = 48000, time.time(), {}


class Song:
    def __init__(self, options):
        self.id, self.o, self.events, self.status, self.samples = uuid.uuid4().hex, options, [], "running", 0
        self.folder = OUT / "versions" / self.id
        self.folder.mkdir()
        (self.folder / "session.json").write_text(json.dumps({**options, "options": LM}))
        SONGS[self.id] = self
        threading.Thread(target=self.run, daemon=True).start()

    def add(self, event, **kw):
        self.events.append({"seq": len(self.events) + 1, "event": event, "id": self.id, **kw})

    def run(self):
        d = float(self.o.get("duration") or 10)
        self.add("status", status="running", seed=self.o["seed"])
        self.add("metadata", metadata={"bpm": 90, "keyscale": "C major", "timesignature": "4", "duration": d, "language": "en", "caption": "plan", "x": 1})
        self.add("stage_end", stage="plan")
        if self.o.get("abc", True):
            self.add("abc", text=self.o.get("score") or "X:1\nK:C\nCDEF|")
            self.add("abc_final", text=self.o.get("score") or "X:1\nK:C\nCDEF GABc|")
            self.add("stage_end", stage="abc")
        parts = 5
        for i in range(1, parts + 1):
            time.sleep(12 if MODE == "slow" else 0.15)
            if self.status == "stopped":
                return
            if MODE == "crash" and i == 2:
                os._exit(9)
            if MODE == "songfail" and i == 2:
                self.add("error", message="out of memory")
                self.status = "failed"
                return
            start, self.samples = self.samples, int(d * SR * i / parts)
            self.add("lm_progress", stage="music", tokens=int(d * 25 * i / parts), seconds=1)
            if self.o.get("streaming", True):
                self.add("audio", start=start, end=self.samples, sample_rate=SR)
        self.add("stage_end", stage="music")
        if not self.o.get("streaming", True):           # the sound of the whole song in one go, after the last note
            time.sleep(0.6)
            self.add("audio", start=0, end=self.samples, sample_rate=SR)
        self.status = "complete"
        self.add("status", status="complete", samples=self.samples)

    def public(self):
        return {"id": self.id, "status": self.status, "options": self.o, "song": {"title": "t"}}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, status=200, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        q, p = {k: v[0] for k, v in parse_qs(u.query).items()}, u.path.strip("/").split("/")
        if u.path == "/api/info":
            return self.send({"readiness": "failed" if MODE == "warmfail" else "ready" if time.time() - BORN > 0.3 else "warming"})
        s = SONGS.get(p[2]) if len(p) > 2 else None
        if not s:
            return self.send({"error": "unknown session or range"}, 404)
        if p[3:] == ["events"]:
            return self.send({"events": [e for e in s.events if e["seq"] > int(q.get("since", 0))][:256], "status": s.status, "progress": None})
        if p[3:] == ["pcm"]:
            a, b = int(q["start"]), int(q["end"])
            return self.send(b"".join(struct.pack("<ff", v, v) for v in (0.5 * math.sin(i / 20) for i in range(a, b))), kind="application/octet-stream")
        if p[3:] == ["flac"]:
            return self.send(b"fLaC-fake" if s.samples else {"error": "This version has no audio yet"}, 200 if s.samples else 400, "audio/flac")
        return self.send(s.public())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        p = urlparse(self.path).path.strip("/").split("/")
        if p == ["api", "shutdown"]:
            self.send({"shutting_down": True}, 202)
            return threading.Timer(0.05, lambda: os._exit(0)).start()
        if p == ["api", "sessions"]:
            if body["caption"] == "refuse me":
                return self.send({"error": "caption is refused"}, 400)
            body.setdefault("seed", 1234)
            return self.send(Song(body).public())
        s = SONGS.get(p[2])
        if p[3] == "stop" and s:
            s.status = "stopped"
            return self.send(s.public())
        if p[3] == "retake":                      # the source may come from an earlier run of the engine
            if "seed" not in body:
                return self.send({"error": "'seed'"}, 400)
            o = json.loads((OUT / "versions" / p[2] / "session.json").read_text())
            if o.pop("options") != LM:
                return self.send({"error": "Initialize the model as it was before resuming this version"}, 400)
            return self.send(Song({**o, "seed": body["seed"], "retake_from": body["seconds"]}).public())
        return self.send({"error": "Not found"}, 400)


ThreadingHTTPServer(("127.0.0.1", int(opt["port"])), H).serve_forever()
