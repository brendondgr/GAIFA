<!-- gaifa-setup
id = "music"
title = "Music (ACE Music V1 Flash)"
models = ["music/ace-music-v1-flash/**"]
scan = []
summary = "Music: songs with singing in 30 languages, or instrumentals, from a description and lyrics, on a page and in Chat"
gpu = true
disk_gb = 1.5
needs = ["uv", "curl", "tar", "ffmpeg"]
check = "gaifa check music --start"
smoke = "gaifa start music >/dev/null && scripts/smoke.py"

[[steps]]
run = "./install.sh"
what = "makes .venv/ (the server), and runtime/: ACE Music's program v0.2.2 and its C++ workers (each checked against its sha256), and the engine's Python with PyTorch for this machine's variant (on gfx1151 the same ROCm build as decide and embed, so it is often cached already; otherwise about 2 GB of wheels)"

[[steps]]
run = "scripts/get-model.sh"
what = "downloads ACE Music V1 Flash (10.6 GB, about 35 min at 5 MB/s) and converts its language model to 8-bit and 4-bit files on the CPU (under a minute; 8 GB of temporary space, 14 GB kept)"
ask = "ACE Music V1 Flash comes under its own licence: your songs are yours, commercial use is free below USD 500,000 of yearly revenue, offering it to others as a music service needs a separate licence, and imitating a real singer without consent is not allowed (https://huggingface.co/ACE-Music/ACE-Music-V1-Flash/blob/main/LICENSE). Download it and accept that licence?"

[[variants]]
accel = "rocm"
os = ["linux"]
tested = true

[[variants]]
accel = "cuda"
os = ["linux", "wsl"]
note = "the sound models on CUDA, the language model on Vulkan"

[[variants]]
accel = "vulkan"
os = ["linux"]
note = "everything in C++ on Vulkan; its makers say the sound models are several times slower this way"

[[variants]]
accel = "cpu"
os = ["linux", "wsl"]
note = "very slow: for trying it only"
-->

# Music: setup

The format is in [docs/mods.md §9](../../../docs/mods.md#9-setup-docs).

## What it is

The Music mod (`music`, port 5111) makes songs with [ACE Music](https://acemusic.ai) V1 Flash: a description and, for singing, lyrics become a finished 48 kHz stereo song. Its server is light. The model runs in ACE Music's own service, `acemusic serve`, which the mod starts for the first song and stops after three idle minutes. Covers of outside recordings are a separate, optional setup: [covers.md](covers.md).

## Tested with

| Part | Version |
|---|---|
| ACE Music | v0.2.2, commit `009c3c6b22ec88ce1309a5f461a0ed292bb120a1` (its program and Vulkan workers by sha256 in `install.sh`) |
| Weights | `ACE-Music/ACE-Music-V1-Flash` at `24af681c6be59f85cca8213a898de2e0b854ea04` |
| Converter | llama.cpp `ed2153e708de813c35559102aed43b3085179c27` |
| Engine Python | 3.12; on gfx1151 exactly `locks/rocm-gfx1151.txt` (torch 2.15.0a0+rocm10.2.0a20260926, transformers 5.27.1) |

What it measured on this machine is in [docs/music-eval.md](../../../docs/music-eval.md).

## Prerequisites

[host.md](../../../docs/setup/host.md): uv, ffmpeg, and for a GPU the `video` and `render` groups and a Vulkan driver. Linux on x86-64 only. No account: the weights are public.

## Install

```bash
gaifa setup music
```

It asks about covers of recordings too: say no to leave them out; you can add them later with `gaifa setup music-covers`.

Or step by step, in `services/music/`:

```bash
./install.sh
```

Builds both environments and fetches the pinned programs (about 110 MB, plus PyTorch when uv doesn't have it). `--accel rocm|cuda|vulkan|cpu` chooses the variant.

```bash
scripts/get-model.sh
```

Downloads the weights into `data/models/music/ace-music-v1-flash/` and converts the language model. Run it again after a break: finished files are kept.

**Don't run ACE Music's own installer or `acemusic setup`** for this: they write to your home folder and, on an AMD card, install a different language-model runtime (below).

## Choosing models

The mod runs one model. `MUSIC_BITS` picks the language model's size: `4` (the default) or `8` (slower). Only the BF16 language model, the sound model and the decoder are downloaded: 10.6 GB of the repository's 26.7 GB.

## Configuration

Set in `config.toml [services.music].env`:

| Key | Default | Meaning |
|---|---|---|
| `MUSIC_BITS`, `MUSIC_LOOP_DEPTH` | `4`, `1` | the language model's size (4 or 8) and the passes through its shared layers (1 to 3); `8` and `2` are slower and follow the words a little more exactly |
| `MUSIC_WHOLE_SONG` | `1` | a song is rendered once, after its last note; `0` renders it while it is written: heard sooner, finished more than twice as late |
| `MUSIC_FAST_LAYERS` | `1` | on ROCm, faster versions of the engine's slow layers with the same result (`speedups/`) |
| `MUSIC_SAMPLER`, `MUSIC_STEPS` | `ab3`, 9 | how the sound model works: `midpoint` is ACE Music's own choice, with twice the work for the same sound |
| `MUSIC_KEEP_GB` | `5` | working files kept, so a song can be continued from a point; the oldest go first, never the songs |
| `MUSIC_IDLE_UNLOAD_S` | from `idle_unload_s` (180) | unload after this many idle seconds; 0 never |
| `MUSIC_AUDIO_BACKEND`, `MUSIC_LM_BACKEND` | the variant's | `pytorch` or `cpp`; `cpp`, `transformers` |
| `MUSIC_ALLOW_CAPTURED_GRAPHS` | unset | `1` lifts the refusal of the `nanovllm` and `vllm` backends (What to look for) |

## Check

```bash
gaifa check music --start
```

Expect `music: all checks passed`. It starts the server and loads no model.

```bash
curl -s "$(gaifa url api/s/music/v1/status)"
```

Expect `"missing": []`. Anything listed there isn't downloaded or converted.

```bash
services/music/scripts/smoke.py
```

Makes a 5-second instrumental through the hub and prints what it took (44 s on gfx1151, loading included).

## When it fails

| What you see | What to check | The fix |
|---|---|---|
| `engine_missing` | `ls services/music/runtime/program/acemusic` | `services/music/install.sh` |
| `model_missing` | `"missing"` in the status | `services/music/scripts/get-model.sh` |
| `engine_failed`, or a song that fails while loading | `tail -40 data/state/music/engine/engine.log` | the last lines say why; not enough memory is the usual reason |
| `needs_room` | the Overview's memory | unload another mod, or choose Make room |
| `backend_refused` | `MUSIC_LM_BACKEND` in `config.toml` | remove it |
| A song waits | `curl -s http://127.0.0.1:7000/api/gpu` | another mod is using the GPU; it starts by itself |

## What to look for

- **No captured GPU graphs.** ACE Music's fastest runtimes on AMD, `nanovllm` (upstream's choice on Windows) and `vllm` (its choice on Linux), replay GPU work from captured graphs, `nanovllm` with kernels of its own. On the machine this mod was built on, another program that did that coincided with disk corruption and a crash; the cause was never proven. So the mod uses llama.cpp on Vulkan and plain PyTorch, refuses the other two, leaves out `flash-linear-attention` (custom kernels) and turns `torch.compile` off. Watch `journalctl -k` after the first songs on a new machine: a ring timeout or a GPU reset is a reason to stop.
- **Memory:** about 22 GB while loaded.
- **A short warm-up.** `install.sh` runs `scripts/shorten-warmup.py`, which changes the engine's self-check on loading from 51 seconds of music to 5: 9 s to load instead of 87. A version it doesn't know is left as it is.
- **One song at a time.** The mod queues songs and takes GAIFA's GPU slot for each.
- **Everything stays in GAIFA's folder**: the engine's settings, caches and songs are under `data/state/music/engine/`, its update check is off, and it runs offline.
- **Songs are labelled.** Each file's comment tag says it was made by AI.

## If you share something built on this

ACE Music's licence asks any product that uses the model and that others can use to show "ACE Music", linked to https://acemusic.ai, where songs are made or played. The Music page and the Chat cards do; keep the link if you change them.

## Known gaps

- CUDA, Vulkan-only and CPU are untested. macOS isn't covered: upstream has an MLX build, which this mod doesn't install.
- The pinned ROCm wheels are nightlies, and the index drops old ones ([kokoro.md](../../tts/setup/kokoro.md) says what to do then).
