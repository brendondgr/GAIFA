import json
import os

import pytest

from music.engine import Engine
from music.hub import Hub, MusicError


def engine(s):
    return Engine(s, Hub(None))


def recorded(s):
    return json.loads((s.state / "engine" / "songs" / "fake.json").read_text())


async def test_load_and_unload(settings):
    e = engine(settings)
    st = await e.load()
    assert st["state"] == "ready" and st["pid"] and st["load_s"] >= 0
    pid = st["pid"]
    assert (await e.load())["pid"] == pid                     # already loaded: the same child
    assert (await e.unload())["state"] == "unloaded"
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


async def test_the_child_stays_inside_gaifa_and_takes_the_safe_backend(settings, monkeypatch):
    monkeypatch.setenv("ACEMUSIC_LM_BACKEND", "nanovllm")      # nothing of the user's own acemusic leaks in
    e = engine(settings)
    await e.load()
    r = recorded(settings)
    await e.unload()
    argv, env = r["argv"], r["env"]
    assert argv[argv.index("--backend") + 1] == "pytorch" and argv[argv.index("--lm-backend") + 1] == "cpp"
    assert argv[argv.index("--bits") + 1] == "4" and argv[argv.index("--loop-depth") + 1] == "1"
    assert "ACEMUSIC_LM_BACKEND" not in env
    assert env["ACEMUSIC_AUTO_CONFIG"] == env["ACEMUSIC_COMPILE"] == "0" and env["HF_HUB_OFFLINE"] == "1"
    for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "ACEMUSIC_RUNTIME_DIR", "MIOPEN_USER_DB_PATH", "MIOPEN_CUSTOM_CACHE_DIR", "TMPDIR"):
        assert env[k].startswith(str(settings.state)), k
    saved = json.loads((settings.state / "engine" / "config" / "acemusic" / "settings.json").read_text())
    assert saved["check_updates"] is False


@pytest.mark.parametrize("lm", ["nanovllm", "vllm"])
async def test_graph_backends_are_refused_unless_allowed(settings, lm):
    settings.lm_backend = lm
    with pytest.raises(MusicError) as x:
        await engine(settings).load()
    assert x.value.code == "backend_refused"
    settings.allow_graphs = True
    settings.weights.joinpath("lm", "model.safetensors").write_text("x")
    engine(settings).check()


async def test_missing_pieces_say_the_fix(settings):
    (settings.weights / "gguf" / "lm-Q4_K_M.gguf").unlink()
    with pytest.raises(MusicError) as x:
        await engine(settings).load()
    assert (x.value.status, x.value.code, x.value.fix) == (409, "model_missing", "gaifa setup music")
    settings.program.unlink()
    with pytest.raises(MusicError) as x:
        await engine(settings).load()
    assert x.value.code == "engine_missing"


@pytest.mark.parametrize("mode,says", [("die", "no GPU found"), ("warmfail", "failed to load")])
async def test_a_load_that_fails_is_reported(settings, monkeypatch, mode, says):
    monkeypatch.setenv("FAKE_MODE", mode)
    e = engine(settings)
    with pytest.raises(MusicError, match=says):
        await e.load()
    assert e.status()["state"] == "failed" and not e.alive()


async def test_ensure_starts_a_dead_child_again(settings):
    e = engine(settings)
    await e.load()
    first = e.proc.pid
    e.proc.kill()
    await e.proc.wait()
    await e.ensure()
    assert e.proc.pid != first
    await e.unload()


async def test_idle_unload_waits_for_songs(settings):
    e = engine(settings)
    settings.idle_unload_s = 0.01
    await e.load()
    e.last_used -= 10
    e.users = 1
    assert not await e.idle_check()
    with pytest.raises(MusicError):
        await e.unload()
    e.users = 0
    assert await e.idle_check() and not e.alive()
