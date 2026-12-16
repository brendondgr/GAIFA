import asyncio
import shutil
import sys
from pathlib import Path

import httpx
import pytest

from music.config import Settings
from music.server import create_app

FAKE = Path(__file__).with_name("fake_acemusic.py")


@pytest.fixture
def settings(tmp_path, monkeypatch):
    """A set-up mod: the fake engine as its program, and empty files where the weights go."""
    for k in ("GAIFA_URL", "GAIFA_OUTPUTS", "FAKE_MODE"):
        monkeypatch.delenv(k, raising=False)
    s = Settings(models=tmp_path / "models", outputs=tmp_path / "outputs", state=tmp_path / "state", runtime=tmp_path / "runtime",
                 accel="rocm", load_timeout_s=15, estimate_gb=1)
    s.program.parent.mkdir(parents=True)
    s.program.write_text(f"#!{sys.executable}\n" + FAKE.read_text().split("\n", 1)[1])
    s.program.chmod(0o755)
    s.python.parent.mkdir(parents=True)
    s.python.symlink_to(sys.executable)
    for f in s.missing_weights():
        (s.weights / f).parent.mkdir(parents=True, exist_ok=True)
        (s.weights / f).write_text("x")
    return s


@pytest.fixture
async def client(settings):
    app = create_app(settings)
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://music", timeout=60) as c:
        c.app = app
        yield c


@pytest.fixture
def ended():
    async def wait(c, sid, timeout=20):
        for _ in range(int(timeout / 0.1)):
            s = (await c.get(f"/v1/songs/{sid}")).json()
            if s["state"] not in ("queued", "running"):
                return s
            await asyncio.sleep(0.1)
        raise AssertionError(f"still {s['state']}: {s}")
    return wait


has_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
