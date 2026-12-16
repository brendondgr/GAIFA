#!/usr/bin/env bash
# Covers of your own recordings (optional): SheetSage2 and its MERT encoder (2.8 GB), which write down a recording's
# melody and chords. They run on the CPU in their own environment, so they never take the GPU.
# LICENCE: both are CC BY-NC 4.0, for non-commercial use only. Without this, Music still makes, rewrites and
# restyles its own songs.
set -euo pipefail
cd "$(dirname "$0")/.."
MODELS="$(cd "${GAIFA_MODELS:-../../data/models}" && pwd)"
DEST="$MODELS/music/sheetsage2"
command -v ffmpeg >/dev/null || { echo "get-covers.sh: needs ffmpeg" >&2; exit 2; }
export HF_HOME="${HF_HOME:-$MODELS/hf-cache}" HF_HUB_DISABLE_TELEMETRY=1
HF=(uvx --from huggingface_hub hf)
echo "downloading SheetSage2 and MERT v2 (2.8 GB, about 10 min at 5 MB/s) to $DEST"
"${HF[@]}" download m-a-p/SheetSage2 --revision fc5537d158e6045d5f45b3410c831fce638ca4c1 --local-dir "$DEST/SheetSage2" >/dev/null
"${HF[@]}" download m-a-p/MERT-v2-FullSong --revision ef3b0e441d17b9f6ecd3b031d8d6d2d8f25fc683 --local-dir "$DEST/MERT-v2-FullSong" >/dev/null
uv venv --quiet --allow-existing --python 3.11 --python-preference only-managed runtime/sheetsage
uv pip install --quiet --python runtime/sheetsage/bin/python --index-url https://download.pytorch.org/whl/cpu \
  --extra-index-url https://pypi.org/simple --index-strategy unsafe-best-match -r locks/sheetsage-cpu.txt
CUDA_VISIBLE_DEVICES=-1 runtime/sheetsage/bin/python music/sheet_runner.py --root "$DEST" --check
echo "covers are ready"
