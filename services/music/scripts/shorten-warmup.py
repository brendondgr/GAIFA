#!/usr/bin/env python3
"""Shorten the engine's warm-up (run by install.sh on runtime/venv).

ACE Music checks each load by making 51 s of music at full quality and throwing it away: about 80 s of GPU work on
gfx1151, where loading the models takes 8 s (docs/music-eval.md). This changes two statements of the installed
acemusic/engine.py (ACE Music, Apache-2.0) so the check makes 5 s in one step. It still has to produce sound, so a
broken install still fails to load. Running it again changes nothing; a source it doesn't know is left alone.
"""

import sys
from pathlib import Path

MARK = "# GAIFA: a short warm-up (services/music/scripts/shorten-warmup.py)"
CHANGES = [
    ("            frames = WINDOW_FRAMES + HOP if self.args.fixed_window else WINDOW_FRAMES\n",
     f"            frames = 128  {MARK}\n            preset = {{**preset, \"steps\": 1}}\n"),
    ("        actual = [(event[\"start\"], event[\"end\"]) for event in session.events if event[\"event\"] == \"decoder\"]\n",
     f"        expected = [(0, 128)]  {MARK}\n"
     "        actual = [(event[\"start\"], event[\"end\"]) for event in session.events if event[\"event\"] == \"decoder\"]\n"),
]


def main(venv: str) -> int:
    found = list(Path(venv).glob("lib/python*/site-packages/acemusic/engine.py"))
    if len(found) != 1:
        print(f"shorten-warmup: no acemusic in {venv}", file=sys.stderr)
        return 1
    text = found[0].read_text()
    if MARK in text:
        return 0
    if any(text.count(old) != 1 for old, _ in CHANGES):
        print("shorten-warmup: this ACE Music version is different; left its warm-up as it is", file=sys.stderr)
        return 0
    for old, new in CHANGES:
        text = text.replace(old, new)
    compile(text, str(found[0]), "exec")
    found[0].unlink()           # uv may have hard-linked it from its cache
    found[0].write_text(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
