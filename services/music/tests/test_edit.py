import json
import shutil
import sys

import httpx
import pytest

from conftest import has_ffmpeg
from music.hub import Hub

BODY = {"description": "Folk ballad", "duration_s": 10, "title": "River", "lyrics": "[Verse]\nDown", "language": "en"}


@pytest.fixture
async def song(client, ended):
    return await ended(client, (await client.post("/v1/songs", json=BODY)).json()["id"])


def sent(client, settings, s):
    return json.loads((settings.sessions / client.app.state.songs.store.get(s["id"])["session"] / "session.json").read_text())


async def test_retake_keeps_the_start_and_the_original(client, ended, song, settings):
    r = await client.post(f"/v1/songs/{song['id']}/retake", json={"from_s": 4})
    assert r.status_code == 202
    s = await ended(client, r.json()["id"])
    assert s["state"] == "done" and s["kind"] == "retake" and s["parent"] == {"id": song["id"], "from_s": 4} and s["lyrics"] == BODY["lyrics"]
    assert sent(client, settings, s)["retake_from"] == 4
    assert (await client.get(f"/v1/songs/{song['id']}")).json() == {**song, "can_retake": True}


async def test_retake_after_the_engine_was_unloaded(client, ended, song):
    assert (await client.post("/v1/unload")).json()["state"] == "unloaded"
    s = await ended(client, (await client.post(f"/v1/songs/{song['id']}/retake", json={"from_s": 2})).json()["id"])
    assert s["state"] == "done"


async def test_retake_refusals(client, song, settings):
    assert (await client.post(f"/v1/songs/{song['id']}/retake", json={"from_s": 10})).status_code == 422
    shutil.rmtree(settings.sessions / client.app.state.songs.store.get(song["id"])["session"])
    r = await client.post(f"/v1/songs/{song['id']}/retake", json={"from_s": 4})
    assert r.status_code == 409 and r.json()["code"] == "no_session" and r.json()["fix"]
    assert not (await client.get(f"/v1/songs/{song['id']}")).json()["can_retake"]


async def test_restyle_follows_the_score(client, ended, song, settings):
    s = await ended(client, (await client.post(f"/v1/songs/{song['id']}/restyle", json={"description": "Jazz trio", "key_shift": 5})).json()["id"])
    o = sent(client, settings, s)
    assert o["score"] == song["score"] and o["caption"] == "Jazz trio" and o["lyrics"] == BODY["lyrics"] and o["duration"] == 10 and o["score_semitones"] == 5
    assert s["title"] == "River (restyled)" and s["parent"] == {"id": song["id"]}


async def test_restyle_without_a_score(client, ended):
    s = await ended(client, (await client.post("/v1/songs", json={**BODY, "write_score": False})).json()["id"])
    r = await client.post(f"/v1/songs/{s['id']}/restyle", json={"description": "Jazz trio"})
    assert r.status_code == 409 and r.json()["code"] == "no_score"


# ---- covers of recordings

RUNNER = '''
import argparse, json, os, pathlib
p = argparse.ArgumentParser()
for a in ("root", "audio", "out", "result"): p.add_argument("--" + a)
a = p.parse_args()
assert os.environ["HIP_VISIBLE_DEVICES"] == os.environ["CUDA_VISIBLE_DEVICES"] == "-1"
assert pathlib.Path(a.audio).stat().st_size > 1000
pathlib.Path(a.result).write_text(json.dumps({"abc": os.environ.get("FAKE_ABC", "X:1\\nK:G\\nGABc|"), "seconds": 0.1}))
'''


@pytest.fixture
def covers(settings, tmp_path, monkeypatch):
    settings.sheet_python.parent.mkdir(parents=True)
    settings.sheet_python.symlink_to(sys.executable)
    for d in ("SheetSage2", "MERT-v2-FullSong"):
        (settings.sheetsage / d).mkdir(parents=True)
        (settings.sheetsage / d / "model.safetensors").write_text("x")
    runner = tmp_path / "runner.py"
    runner.write_text(RUNNER)
    from music import sheet
    real = sheet.transcribe
    monkeypatch.setattr(sheet, "transcribe", lambda s, audio: real(s, audio, runner))


@pytest.fixture
def tone(tmp_path):
    import subprocess
    f = tmp_path / "tone.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=440:d=6", str(f)], check=True)
    return f


async def test_covers_not_set_up(client):
    r = await client.post("/v1/covers", json={"recording": "output:x", "description": "Jazz trio"})
    assert r.status_code == 409 and r.json()["code"] == "covers_missing" and "non-commercial" in r.json()["fix"]
    assert "cover_recording" in (await client.get("/v1/status")).json()["tools_off"]


@has_ffmpeg
async def test_cover_an_uploaded_recording(client, ended, covers, tone, settings):
    up = (await client.post("/v1/recordings", files={"file": ("tone.mp3", tone.read_bytes())})).json()
    assert up["recording"].startswith("recording:") and 5.5 < up["seconds"] < 6.5
    r = await client.post("/v1/covers", json={"recording": up["recording"], "description": "Jazz trio", "title": "Tone"})
    s = await ended(client, r.json()["id"])
    o = sent(client, settings, s)
    assert s["state"] == "done" and s["kind"] == "cover" and o["score"] == "X:1\nK:G\nGABc|" and 5.5 < o["duration"] < 6.5
    assert "tools_off" not in (await client.get("/v1/status")).json()


@has_ffmpeg
async def test_cover_an_output(client, ended, covers, tone):
    def answer(req):
        return httpx.Response(200, content=tone.read_bytes()) if req.url.path == "/api/outputs/abc/file" else httpx.Response(404)
    client.app.state.hub.url, client.app.state.hub.transport = "http://hub", httpx.MockTransport(answer)
    s = (await client.post("/v1/covers", json={"recording": "output:abc", "description": "Jazz trio"})).json()
    client.app.state.hub.url = None                            # no memory question to this fake hub
    assert (await ended(client, s["id"]))["state"] == "done"
    client.app.state.hub.url = "http://hub"
    assert (await client.post("/v1/covers", json={"recording": "output:nope", "description": "Jazz trio"})).status_code == 404


@has_ffmpeg
async def test_a_recording_with_no_tune(client, ended, covers, tone, monkeypatch):
    monkeypatch.setenv("FAKE_ABC", "")
    up = (await client.post("/v1/recordings", files={"file": ("t.mp3", tone.read_bytes())})).json()
    s = await ended(client, (await client.post("/v1/covers", json={"recording": up["recording"], "description": "Jazz trio"})).json()["id"])
    assert s["state"] == "failed" and "no melody" in s["error"]


@has_ffmpeg
async def test_bad_recordings(client, covers):
    assert (await client.post("/v1/recordings", files={"file": ("x.txt", b"not audio")})).json()["code"] == "bad_audio"
    for ref in ("../../etc/passwd", "recording:../../x", "output:../x"):
        assert (await client.post("/v1/covers", json={"recording": ref, "description": "Jazz trio"})).status_code == 422


def test_hub_without_url():
    assert Hub(None).url is None
