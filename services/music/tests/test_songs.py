import asyncio
import json
from pathlib import Path

import pytest

from music.store import Store, prune_sessions

BODY = {"description": "Warm lo-fi hip hop, 78 BPM", "duration_s": 10, "title": "Rain"}


async def test_a_song_from_start_to_outputs(client, ended, settings):
    r = await client.post("/v1/songs", json={**BODY, "lyrics": "[Verse]\nHello", "bpm": 78, "key": "A minor", "seed": 5})
    assert r.status_code == 202
    sid = r.json()["id"]
    seen, offset, done = set(), 0, False
    while not done:
        p = await client.get(f"/v1/songs/{sid}/pcm", params={"offset": offset, "wait": 0.2})
        offset += len(p.content)
        done = p.headers["X-Done"] == "1"
        st = (await client.get("/v1/status")).json()
        job = next(j for j in st["jobs"] if j["id"] == sid)
        if job.get("live"):
            assert st["busy"]
            seen.add(job["live"]["stage"])
            assert 0 <= job["progress"] < 1
    s = await ended(client, sid)
    assert s["state"] == "done" and s["audio_s"] == 10 and s["seed"] == 5 and seen & {"music", "audio", "loading"}
    assert offset >= 4 * 48000 * 4 * 2                       # most of it could be heard while it was made
    assert s["has_score"] and s["score"].startswith("X:1") and s["can_retake"] and len(s["peaks"]) == 160
    assert "x" not in s["plan"]
    f = Path(s["outputs"][0]["path"])
    assert f.is_relative_to(settings.outputs) and f.name.endswith("-rain.flac")
    side = json.loads(f.with_name(f.name + ".json").read_text())
    assert side["title"] == "Rain" and side["kind"] == "audio" and side["params"]["lyrics"] == "[Verse]\nHello" and side["seed"] == 5
    assert not list(f.parent.glob("*.part"))
    sent = json.loads((settings.sessions / client.app.state.songs.store.get(sid)["session"] / "session.json").read_text())
    assert (sent["caption"], sent["duration"], sent["bpm"], sent["keyscale"], sent["abc"]) == (BODY["description"], 10, 78, "A minor", True)
    assert sent["sampler"] == "ab3" and sent["steps"] == 9          # about a third of the work of the model's own
    assert (await client.get(f"/v1/songs/{sid}/audio")).content == b"fLaC-fake"


async def test_songs_are_made_one_at_a_time(client, ended):
    a, b = [(await client.post("/v1/songs", json=BODY)).json()["id"] for _ in range(2)]
    await asyncio.sleep(0.6)
    states = [(await client.get(f"/v1/songs/{x}")).json()["state"] for x in (a, b)]
    assert states == ["running", "queued"]
    sa, sb = await ended(client, a), await ended(client, b)
    assert sa["state"] == sb["state"] == "done" and sb["started"] >= sa["finished"] - 0.3


async def test_cancel_keeps_what_was_made(client, ended, monkeypatch):
    sid = (await client.post("/v1/songs", json={**BODY, "duration_s": 30})).json()["id"]
    for _ in range(100):
        if (await client.get(f"/v1/songs/{sid}")).json().get("audio_s"):
            break
        await asyncio.sleep(0.05)
    s = (await client.post(f"/v1/songs/{sid}/cancel")).json()
    assert s["state"] == "cancelled" and s["outputs"] and 0 < s["audio_s"] <= 30


async def test_cancel_before_it_starts(client):
    first = (await client.post("/v1/songs", json=BODY)).json()["id"]
    sid = (await client.post("/v1/songs", json=BODY)).json()["id"]
    s = (await client.post(f"/v1/songs/{sid}/cancel")).json()
    assert s["state"] == "cancelled" and "outputs" not in s
    assert (await client.get(f"/v1/songs/{first}")).json()["state"] in ("queued", "running")


@pytest.mark.parametrize("mode,says", [("songfail", "out of memory"), ("crash", "")])
async def test_a_song_that_fails_says_why(client, ended, monkeypatch, mode, says):
    monkeypatch.setenv("FAKE_MODE", mode)
    s = await ended(client, (await client.post("/v1/songs", json=BODY)).json()["id"])
    assert s["state"] == "failed" and says in s["error"]
    monkeypatch.setenv("FAKE_MODE", "ok")
    if mode == "crash":                                      # the next song starts the engine again
        assert (await ended(client, (await client.post("/v1/songs", json=BODY)).json()["id"]))["state"] == "done"


async def test_an_engine_that_refuses(client, ended):
    s = await ended(client, (await client.post("/v1/songs", json={**BODY, "description": "refuse me"})).json()["id"])
    assert s["state"] == "failed" and "caption is refused" in s["error"]


@pytest.mark.parametrize("bad", [{"duration_s": 601}, {"duration_s": 1}, {"description": ""}, {"bpm": 500}, {"lyrics": "x" * 3501}])
async def test_limits(client, bad):
    assert (await client.post("/v1/songs", json={**BODY, **bad})).status_code == 422


async def test_words_that_dont_fit_together(client):
    r = await client.post("/v1/songs", json={**BODY, "description": "d" * 1500, "lyrics": "x" * 3000})
    assert r.status_code == 422 and r.json()["code"] == "too_long" and r.json()["fix"]


async def test_not_set_up_is_refused_at_once(client, settings):
    (settings.weights / "dit" / "weights.safetensors").unlink()
    r = await client.post("/v1/songs", json=BODY)
    assert r.status_code == 409 and r.json()["code"] == "model_missing" and r.json()["fix"] == "gaifa setup music"
    assert (await client.get("/v1/status")).json()["missing"] == ["dit/weights.safetensors"]


def test_a_restart_marks_running_songs(tmp_path):
    Store(tmp_path).save({"id": "m_1", "state": "running", "title": "x"})
    (tmp_path / "m_bad.json").write_text("{")
    s = Store(tmp_path)
    s.open()
    assert s.get("m_1")["state"] == "failed" and "stopped" in s.get("m_1")["error"] and len(s.songs) == 1


async def test_list_search_and_delete(client, ended):
    sid = (await client.post("/v1/songs", json=BODY)).json()["id"]
    assert (await client.delete(f"/v1/songs/{sid}")).status_code == 409
    s = await ended(client, sid)
    r = (await client.get("/v1/songs", params={"q": "rain lo-fi"})).json()
    assert r["total"] == 1 and r["songs"][0]["id"] == sid and "score" not in r["songs"][0]
    assert (await client.get("/v1/songs", params={"q": "polka"})).json()["total"] == 0
    f = Path(s["outputs"][0]["path"])
    assert (await client.delete(f"/v1/songs/{sid}")).status_code == 200
    assert not f.exists() and not f.with_name(f.name + ".json").exists()
    assert (await client.get(f"/v1/songs/{sid}")).status_code == 404


def test_old_sessions_go_first_and_only_session_folders(tmp_path):
    import os
    for i, name in enumerate(("a" * 32, "b" * 32, "c" * 32)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "audio.f32").write_bytes(b"0" * 1000)
        os.utime(tmp_path / name, (1000 + i, 1000 + i))
    (tmp_path / "keep-me").mkdir()
    assert prune_sessions(tmp_path, 2000 / 1e9) == ["a" * 32]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["b" * 32, "c" * 32, "keep-me"]


async def test_the_widget(client, ended):
    await ended(client, (await client.post("/v1/songs", json=BODY)).json()["id"])
    w = (await client.get("/v1/widgets/songs", params={"range": "7d"})).json()
    assert len(w["categories"]) == len(w["series"][0]["values"]) == 7 and w["series"][0]["values"][-1] == 1


async def test_a_song_picks_its_own_length_unless_one_is_asked_for(client, ended, settings):
    sid = (await client.post("/v1/songs", json={"description": BODY["description"], "lyrics": "[Verse 1 - Soft Lead]\nHello"})).json()["id"]
    s = await ended(client, sid)
    sent = json.loads((settings.sessions / client.app.state.songs.store.get(sid)["session"] / "session.json").read_text())
    assert s["state"] == "done" and "duration" not in sent and sent["max_duration"] == 300
    sid = (await client.post("/v1/songs", json=BODY)).json()["id"]
    await ended(client, sid)
    sent = json.loads((settings.sessions / client.app.state.songs.store.get(sid)["session"] / "session.json").read_text())
    assert sent["duration"] == 10 and "max_duration" not in sent


async def test_the_time_left_counts_the_melody_apart_from_the_length(client, ended, settings):
    songs = client.app.state.songs
    songs.speed_path.parent.mkdir(parents=True, exist_ok=True)
    songs.speed_path.write_text(json.dumps({"write": 0.5, "sound": 1.5, "music": 3.0, "score": 30.0, "per_second": 9}))
    song = {"kind": "song", "duration_s": 60, "write_score": True}
    songs.engine.state = "ready"
    assert songs.estimate(song) == 4 + 30 + 120
    assert songs.estimate({**song, "write_score": False}) == songs.estimate({**song, "score": "X:1"}) == 4 + 120
    assert songs.estimate({**song, "kind": "retake", "parent": {"from_s": 50}}) == 4 + 30      # in windows
    songs.engine.state = "unloaded"
    assert songs.estimate(song) == 4 + 30 + 120 + 10
    sid = (await client.post("/v1/songs", json=BODY)).json()["id"]
    await ended(client, sid)
    now = songs.speeds()
    assert now["write"] < 0.5 and now["sound"] < 1.5 and now["score"] < 30      # learned from a quick song
    assert now["music"] == 3.0                                       # only a retake teaches this one
    songs.speed_path.write_text("not json")
    assert songs.speeds() == {"write": 0.25, "sound": 0.45, "music": 1.4, "score": 15.0}


async def test_a_new_song_is_rendered_whole_and_a_retake_is_not(client, ended, settings):
    songs = client.app.state.songs
    assert songs._request({"kind": "song", "description": "x"})["streaming"] is False
    assert "streaming" not in songs._request({"kind": "retake", "description": "x"})
    sid = (await client.post("/v1/songs", json=BODY)).json()["id"]
    seen = []
    while (s := (await client.get(f"/v1/songs/{sid}")).json())["state"] in ("queued", "running"):
        seen.append((s["live"]["stage"], s["progress"], s.get("audio_s")))
        await asyncio.sleep(0.05)
    assert s["state"] == "done" and s["audio_s"] == 10
    sound = [x for x in seen if x[0] == "audio"]
    assert sound and all(not x[2] for x in seen if x[0] == "music")            # nothing to hear until the notes are done
    assert [x[1] for x in seen] == sorted(x[1] for x in seen) and sound[-1][1] < 1


async def test_a_song_written_by_another_language_model_is_continued_with_it(client, ended, settings):
    songs = client.app.state.songs
    sid = (await client.post("/v1/songs", json=BODY)).json()["id"]
    await ended(client, sid)
    kept = settings.sessions / songs.store.get(sid)["session"] / "session.json"
    assert json.loads(kept.read_text())["options"]["loop_depth"] == 1 and songs.engine.lm == ("4", 1)
    kept.write_text(json.dumps({**json.loads(kept.read_text()), "options": {"loop_depth": 2, "flash_precision": "Q8_0"}}))    # an older song
    r = (await client.post(f"/v1/songs/{sid}/retake", json={"from_s": 5})).json()
    assert (await ended(client, r["id"]))["state"] == "done" and songs.engine.lm == ("8", 2)
    s = await ended(client, (await client.post("/v1/songs", json=BODY)).json()["id"])                  # and back
    assert s["state"] == "done" and songs.engine.lm == ("4", 1)
