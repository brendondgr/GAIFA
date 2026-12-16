import importlib.util
from pathlib import Path

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("shorten_warmup", ROOT / "scripts" / "shorten-warmup.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def engine(tmp_path, body):
    f = tmp_path / "lib" / "python3.12" / "site-packages" / "acemusic" / "engine.py"
    f.parent.mkdir(parents=True)
    f.write_text(body)
    return f


def test_both_statements_change_once(tmp_path):
    body = "def a(self):\n        if 1:\n" + mod.CHANGES[0][0] + "\ndef b(self, session):\n" + mod.CHANGES[1][0]
    f = engine(tmp_path, body)
    assert mod.main(str(tmp_path)) == 0
    once = f.read_text()
    assert "frames = 128" in once and "expected = [(0, 128)]" in once and '"steps": 1' in once
    assert mod.main(str(tmp_path)) == 0 and f.read_text() == once


def test_an_unknown_version_is_left_alone(tmp_path, capsys):
    f = engine(tmp_path, "x = 1\n")
    assert mod.main(str(tmp_path)) == 0 and f.read_text() == "x = 1\n"
    assert "left its warm-up" in capsys.readouterr().err


def test_no_engine(tmp_path):
    assert mod.main(str(tmp_path)) == 1
