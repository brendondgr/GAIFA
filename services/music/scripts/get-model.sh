#!/usr/bin/env bash
# ACE Music V1 Flash's weights (10.6 GB) into data/models/music/ace-music-v1-flash, then what the installed variant
# runs, converted here: the language model as an 8-bit and a 4-bit GGUF, and on vulkan and cpu the audio models too.
# Safe to run again: finished files are kept. Needs install.sh first. The licence is the ACE Music v1 Flash
# Community License (LICENSE in that folder); by downloading the weights you accept it.
set -euo pipefail
cd "$(dirname "$0")/.."
REPO=ACE-Music/ACE-Music-V1-Flash
REVISION=24af681c6be59f85cca8213a898de2e0b854ea04
MODELS="$(cd "${GAIFA_MODELS:-../../data/models}" && pwd)"
DEST="$MODELS/music/ace-music-v1-flash"
PY="$PWD/runtime/venv/bin/python"
ACCEL="$(cat runtime/accel 2>/dev/null || true)"
[ -n "$ACCEL" ] || { echo "get-model.sh: run ./install.sh first" >&2; exit 2; }

mkdir -p "$DEST/gguf"
LOG="$PWD/runtime/get-model.log"; : > "$LOG"
trap '[ $? = 0 ] || { echo "get-model.sh failed; the end of $LOG:" >&2; tail -5 "$LOG" >&2; }' EXIT
echo "downloading $REPO@${REVISION:0:8} (10.6 GB, about 35 min at 5 MB/s) to $DEST"
HF_HOME="${HF_HOME:-$MODELS/hf-cache}" HF_HUB_DISABLE_TELEMETRY=1 runtime/venv/bin/hf download "$REPO" --revision "$REVISION" \
  --local-dir "$DEST" --include config.json --include "LICENSE*" --include "lm/*" --include "dit/*" --include "decoder/*" >>"$LOG" 2>&1

# Conversion runs on the CPU only: hide the GPU from PyTorch.
export HIP_VISIBLE_DEVICES=-1 CUDA_VISIBLE_DEVICES=-1
G="$DEST/gguf" CONV=runtime/src/src/cpp/convert
if [ ! -s "$G/lm-Q8_0.gguf" ] || [ ! -s "$G/lm-Q4_K_M.gguf" ]; then
  echo "converting the language model (about 8 GB of temporary files in $G)"
  rm -f "$G"/*.tmp.gguf
  PYTHONPATH=runtime/llama-src/gguf-py "$PY" runtime/llama-src/convert_hf_to_gguf.py "$DEST/lm" --outfile "$G/lm-24.tmp.gguf" --outtype f16 >>"$LOG" 2>&1
  PYTHONPATH=runtime/llama-src/gguf-py "$PY" "$CONV/convert_lm.py" --gguf "$G/lm-24.tmp.gguf" --lm "$DEST/lm" --out "$G/lm.tmp.gguf" >>"$LOG" 2>&1
  for q in Q8_0 Q4_K_M; do
    runtime/cpp/llama-quantize "$G/lm.tmp.gguf" "$G/q.tmp.gguf" "$q" >>"$LOG" 2>&1
    mv "$G/q.tmp.gguf" "$G/lm-$q.gguf"
  done
  rm -f "$G"/*.tmp.gguf
fi
if [ "$ACCEL" = vulkan ] || [ "$ACCEL" = cpu ]; then
  ln -sfn lm-Q8_0.gguf "$G/lm.gguf"       # the C++ audio worker only reads its vocabulary
  for part in dit decoder; do
    [ -s "$G/$part.gguf" ] && continue
    echo "converting the $part"
    script=convert_dit.py extra=""
    [ "$part" = decoder ] && { script=convert_audio_decoder.py; extra=--f16; }
    PYTHONPATH=runtime/llama-src/gguf-py "$PY" "$CONV/$script" "--$part" "$DEST/$part" --out "$G/$part.tmp.gguf" $extra >>"$LOG" 2>&1
    mv "$G/$part.tmp.gguf" "$G/$part.gguf"
  done
fi
du -sh "$DEST"
echo "ACE Music V1 Flash is ready"
