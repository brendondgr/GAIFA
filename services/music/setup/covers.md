<!-- gaifa-setup
id = "music-covers"
title = "Covers of recordings (Music)"
models = ["music/sheetsage2/**"]
scan = []
summary = "Music: cover your own recordings, keeping their tune in another style (non-commercial use only)"
gpu = false
disk_gb = 1.2
needs = ["uv", "ffmpeg"]
after = ["music"]
check = "runtime/sheetsage/bin/python music/sheet_runner.py --root ../../data/models/music/sheetsage2 --check"

[[steps]]
run = "scripts/get-covers.sh"
what = "downloads SheetSage2 and its MERT encoder (2.8 GB, about 10 min at 5 MB/s) and makes runtime/sheetsage, a Python 3.11 with PyTorch for the CPU (1 GB installed)"
ask = "SheetSage2 and MERT v2 are CC BY-NC 4.0: free for non-commercial use only (https://creativecommons.org/licenses/by-nc/4.0/). Use them that way and download them?"

[[variants]]
accel = "cpu"
os = ["linux", "wsl"]
tested = true
-->

# Covers of recordings: setup

## What it is

An optional part of the Music mod ([ace-music.md](ace-music.md)). [SheetSage2](https://huggingface.co/m-a-p/SheetSage2) listens to a recording and writes down its melody and chords, and Music then makes a new song that follows them in the style you describe. Without it, Music still makes songs, writes them again from a point, and restyles the ones it made.

It runs on the CPU in an environment of its own, so it never takes the GPU.

**Non-commercial use only.** SheetSage2 and its encoder, [MERT v2 FullSong](https://huggingface.co/m-a-p/MERT-v2-FullSong), are CC BY-NC 4.0. Cover only recordings you may use.

## Tested with

`m-a-p/SheetSage2` at `fc5537d158e6045d5f45b3410c831fce638ca4c1` and `m-a-p/MERT-v2-FullSong` at `ef3b0e441d17b9f6ecd3b031d8d6d2d8f25fc683`, with Python 3.11 and `locks/sheetsage-cpu.txt` (torch 2.8.0 for the CPU, transformers 4.45.2).

## Install

```bash
gaifa setup music-covers
```

It asks about the licence, then runs `scripts/get-covers.sh`. Restarting Music isn't needed.

## Check

```bash
curl -s "$(gaifa url api/s/music/v1/status)"
```

Expect `"covers": true`. On the Music page, **Songs → Cover a recording** then takes a file; in Chat, attach a recording and ask for a cover.

## When it fails

| What you see | What to check | The fix |
|---|---|---|
| `covers_missing` | `"covers"` in the status | `gaifa setup music-covers` |
| `bad_audio` | `ffprobe <file>` | send a WAV, FLAC, MP3, OGG or M4A file |
| `no_score` | the recording | use one with a clear tune: speech and drums alone have none |

## What to look for

- **The words aren't taken from the recording.** Pass the lyrics, or the cover is an instrumental.
- **Its code comes with the model.** SheetSage2 loads Python from its repository; it is pinned to the commit above, which was read before it was run here, and it runs offline.
- Recordings sent to the page are kept for two days in `data/state/music/recordings/`.
