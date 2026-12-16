#!/usr/bin/env bash
# Builds the Music mod (setup/ace-music.md). Run by `gaifa install music`; running it again is safe.
#   install.sh [--accel rocm|cuda|vulkan|cpu] [--server-only]
# 1. .venv/: this mod's own light server.
# 2. runtime/: ACE Music's program (v0.2.2) and its C++ workers, its source and llama.cpp's (for the converter),
#    each pinned and checked against a sha256, and runtime/venv/, the engine's Python.
# Everything stays in this folder. ACE Music's own installer and `acemusic setup` are never run: they write to
# your home folder. The weights and their conversion are scripts/get-model.sh; covers of recordings are
# scripts/get-covers.sh (setup/covers.md).
set -euo pipefail
cd "$(dirname "$0")"
ACCEL="${GAIFA_ACCEL:-}" SERVER_ONLY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --accel) ACCEL="$2"; shift 2 ;;
    --server-only) SERVER_ONLY=1; shift ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "install.sh: unknown option $1" >&2; exit 2 ;;
  esac
done
if [ -z "$ACCEL" ]; then
  if [ -f runtime/accel ]; then ACCEL="$(cat runtime/accel)"
  elif [ -e /dev/kfd ]; then ACCEL=rocm
  elif command -v nvidia-smi >/dev/null 2>&1; then ACCEL=cuda
  elif ls /usr/share/vulkan/icd.d/*.json >/dev/null 2>&1; then ACCEL=vulkan
  else ACCEL=cpu; fi
fi
case "$ACCEL" in rocm|cuda|vulkan|cpu) ;; *) echo "install.sh: no Music variant for $ACCEL (rocm, cuda, vulkan, cpu)" >&2; exit 2 ;; esac

uv venv --quiet --allow-existing --python 3.12 --python-preference only-managed .venv
uv pip install --quiet --python .venv/bin/python -r requirements-dev.txt
[ "$SERVER_ONLY" = 1 ] && { echo "installed the music server into .venv"; exit 0; }

VERSION=v0.2.2
COMMIT=009c3c6b22ec88ce1309a5f461a0ed292bb120a1
LLAMA=ed2153e708de813c35559102aed43b3085179c27
REPO=https://github.com/ACE-Music/ACE-Music-V1-Flash
case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) ;;
  *) echo "install.sh: ACE Music's Linux program is x86-64 only" >&2; exit 2 ;;
esac
case "$ACCEL" in
  cpu) CPP=acemusic-cpp-linux-x64-cpu.tar.gz; CPP_SHA=8ac6d88bdc3008b091a217cecad3783de637103d9afa62ebb647fe24c4dd6cc8 ;;
  *)   CPP=acemusic-cpp-linux-x64-vulkan.tar.gz; CPP_SHA=6bfcc3623cd26273d973bb04b95108041c585d8e4249d108292f1062bc17861b ;;
esac

# fetch <file> <url> <sha256>: into runtime/vendor/ unless it's there, then checked.
fetch() {
  local to="runtime/vendor/$1"
  mkdir -p runtime/vendor
  if [ ! -f "$to" ]; then
    echo "fetching $1"
    curl -fL --retry 3 -sS -o "$to.part" "$2" && mv "$to.part" "$to"
  fi
  echo "$3  $to" | sha256sum -c --quiet - || { echo "install.sh: $to doesn't match its checksum; delete it and try again" >&2; exit 1; }
}
# unpack <tarball> <folder> <strip>: replaces the folder, only when the tarball changed.
unpack() {
  local from="runtime/vendor/$1" to="runtime/$2"
  local mark; mark="$(sha256sum "$from" | cut -d' ' -f1)"
  [ "$(cat "$to/.from" 2>/dev/null || true)" = "$mark" ] && return 0
  rm -rf "$to.tmp" && mkdir -p "$to.tmp"
  tar -xzf "$from" -C "$to.tmp" --strip-components="$3"
  echo "$mark" > "$to.tmp/.from"
  rm -rf "$to" && mv "$to.tmp" "$to"
}

fetch acemusic-linux-x86_64.tar.gz "$REPO/releases/download/$VERSION/acemusic-linux-x86_64.tar.gz" \
  67a6bb042cb21aacbd88ea4f782dff8d65e23aab65adde0a243b79779690dfeb
fetch "$CPP" "$REPO/releases/download/$VERSION/$CPP" "$CPP_SHA"
fetch acemusic-src.tar.gz "$REPO/archive/$COMMIT.tar.gz" 215306519f647d345013cdb88081ec38e82977b459aaefdef7635b3954192af0
fetch llama-src.tar.gz "https://github.com/ggml-org/llama.cpp/archive/$LLAMA.tar.gz" \
  6f8b8d144bbbfca47c5c0e9b3b636d6b320f84b2978ba507dc275d155479ae06
unpack acemusic-linux-x86_64.tar.gz program 0
unpack "$CPP" cpp 1
unpack acemusic-src.tar.gz src 1
unpack llama-src.tar.gz llama-src 1

PY=runtime/venv/bin/python
uv venv --quiet --allow-existing --python 3.12 --python-preference only-managed runtime/venv
pip() { uv pip install --quiet --python "$PY" "$@"; }
if [ "$ACCEL" = rocm ] && [ "${GAIFA_GPU_ARCH:-gfx1151}" = gfx1151 ]; then
  # The exact packages tested on gfx1151: the same ROCm PyTorch as decide and embed, so uv's cache usually has it.
  pip --index-url https://nightly.repo.amd.com/rocm/whl-next/ --extra-index-url https://pypi.org/simple \
    --index-strategy unsafe-best-match -r locks/rocm-gfx1151.txt
else
  # vulkan and cpu run the models in C++; PyTorch's CPU build is only for converting the language model.
  pip --index-url "$(.venv/bin/python torch_index.py "$ACCEL")" --extra-index-url https://pypi.org/simple \
    --index-strategy unsafe-best-match "torch>=2.14" -r requirements-engine.txt
fi
pip --no-deps ./runtime/src
"$PY" scripts/shorten-warmup.py runtime/venv     # loads in about 15 s instead of 90
echo "$ACCEL" > runtime/accel
echo "installed music ($ACCEL, ACE Music $VERSION): the weights are next, scripts/get-model.sh"
