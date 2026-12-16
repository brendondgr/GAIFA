#!/usr/bin/env python3
"""Make a 5-second instrumental through the hub and print what it took (setup/ace-music.md). Standard library only."""

import json
import os
import sys
import time
import urllib.request

BASE = os.environ.get("GAIFA_URL", "http://127.0.0.1:7000") + "/api/s/music"


def call(method, path, body=None):
    r = urllib.request.Request(BASE + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={"content-type": "application/json"})
    with urllib.request.urlopen(r, timeout=60) as f:
        return json.load(f)


song = call("POST", "/v1/songs", {"description": "Soft solo piano instrumental, slow and calm", "title": "Smoke test", "duration_s": 5, "seed": 1})
began = time.time()
while song["state"] in ("queued", "running") and time.time() - began < 900:
    time.sleep(1)
    song = call("GET", f"/v1/songs/{song['id']}")
ok = song["state"] == "done" and (song.get("audio_s") or 0) >= 4
print(json.dumps({"passed": ok, "sentence": f"Music made {song.get('audio_s')} s of sound in {time.time() - began:.0f} s, loading included."
                  if ok else f"Music didn't finish: {song['state']} {song.get('error') or ''}"}))
sys.exit(0 if ok else 1)
