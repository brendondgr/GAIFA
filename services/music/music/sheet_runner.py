"""Write down a recording's melody and chords with SheetSage2, in its own environment and on the CPU only.

Run by sheet.py with runtime/sheetsage/bin/python; it imports nothing from this mod. After upstream's
acemusic/cover/sheetsage2_runner.py (Apache-2.0). SheetSage2 and MERT are CC BY-NC 4.0: non-commercial use only.

    python sheet_runner.py --root FOLDER --check
    python sheet_runner.py --root FOLDER --audio song.flac --out DIR --result FILE
"""

import argparse
import json
import os
import time
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = os.environ["HIP_VISIBLE_DEVICES"] = "-1"
os.environ.setdefault("HF_HUB_OFFLINE", "1")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--check", action="store_true")
    p.add_argument("--audio", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--result", type=Path)
    a = p.parse_args()
    import torch
    from transformers import AutoModel

    model_dir, encoder = a.root / "SheetSage2", a.root / "MERT-v2-FullSong"
    missing = [str(f.relative_to(a.root)) for f in (model_dir / "config.json", model_dir / "model.safetensors",
                                                    encoder / "model.safetensors") if not f.is_file()]
    if a.check:
        print(json.dumps({"ok": not missing, "missing": missing, "torch": torch.__version__, "device": "cpu"}))
        raise SystemExit(1 if missing else 0)
    torch.set_num_threads(min(8, os.cpu_count() or 4))
    t0 = time.perf_counter()
    model = AutoModel.from_pretrained(str(model_dir), trust_remote_code=True, base_model_path=str(encoder)).eval()
    t1 = time.perf_counter()
    out = model.transcribe(str(a.audio), output_dir=str(a.out), dtype="fp32")
    a.result.write_text(json.dumps({"abc": out.get("abc") or "", "abc_error": out.get("abc_error"),
                                    "warnings": [str(w) for w in out.get("warnings") or []][:5],
                                    "load_s": round(t1 - t0, 1), "seconds": round(time.perf_counter() - t1, 1)}))


if __name__ == "__main__":
    main()
