# Plan: music, a mod that makes songs (ACE Music V1 Flash), also from Chat

**Asked for:** 2026-12-15 · **Status:** In progress (2026-12-15): built and working on this machine, from the page and from Chat ([music-eval](../music-eval.md)); open: listening to the songs, a light-mode and split-pane look, a song waiting behind ComfyUI, and a setup from a fresh clone

## 1. Introduction

The user wants to generate music in GAIFA, on a page of its own and from Chat, with [ACE-Music/ACE-Music-V1-Flash](https://huggingface.co/ACE-Music/ACE-Music-V1-Flash). The model writes a whole song from a description and optional lyrics: up to 10 minutes, 48 kHz stereo, sung in 30 languages or instrumental, streamed while it's written. It can also write the score (melody and chords in ABC notation), follow an edited score, and write a song again from a chosen second.

It is three models in a chain: a 2B language model that writes a plan and 25 music tokens per second, a 2B DiT, and an audio decoder. Upstream ships `acemusic`, a small Rust service with an HTTP API (queue, events, partial audio, retakes, scores) that runs the models in a Python environment you point it at.

**The approach: a new mod, `music` (port 5111), an adapter like `vllm`.** Our FastAPI server is always light. It starts `acemusic serve` as a child on a private loopback port when a song is asked for, translates its API into GAIFA's jobs, live progress and outputs, and stops it when idle. Phase 1 proves the model on this machine before anything is built. Touches architecture §2 (ports), §7 (memory, GPU queue), §10, §14.1; [chat-cards](chat-cards.md) (live cards), [capability-enablement](capability-enablement.md) (setup).

### What it downloads

Sizes read from Hugging Face, PyPI and GitHub on 2026-12-15. Times are at 5 MB/s (megabytes).

| What | Size | Time |
| --- | --- | --- |
| `dit/` (the DiT and its tokenizer) | 5.90 GB | 19 min 40 s |
| `lm/` (the language model, BF16) | 3.93 GB | 13 min 6 s |
| `decoder/` (the audio decoder) | 0.72 GB | 2 min 25 s |
| Python packages not already cached (at most) | 0.10 GB | 20 s |
| The `acemusic` program, its Vulkan workers, its source, llama.cpp's source (converter) | 0.11 GB | 23 s |
| **Total** | **10.8 GB** | **about 36 min** |

- **PyTorch isn't downloaded again.** The runtime needs `torch >= 2.14`; uv's cache has 2.15 for ROCm 10.2 (gfx1151), the build in `services/decide/locks/decide.txt`. A dry run on 2026-12-15 found it all cached.
- **Not the whole repository** (26.7 GB, 89 min): the rest is other precisions of the same language model and a draft model this setup doesn't use.
- **On disk:** about 13 GB when done (the weights plus an 8-bit copy of the language model made here), about 20 GB while converting. 170 GB is free.

### Which backend, and why it matters here

Upstream's fastest AMD language-model backend, `nanovllm`, replays custom Triton kernels inside captured HIP graphs. That is what the Drama 3 lab did on 2026-10-20, when this machine had disk corruption and a crash. The cause was never proven, and `services/tts/setup/kokoro.md` has said since: no custom kernels or HIP graphs. So:

| Backend (`--backend` / `--lm-backend`) | Verdict |
| --- | --- |
| `pytorch` / `cpp`: stock PyTorch for the DiT and decoder, llama.cpp on Vulkan for the language model | **First choice.** No captured graphs; llama.cpp on Vulkan is what `lcpp` and `voice` run here |
| `cpp` / `cpp`: everything in ggml on Vulkan | Fallback. No ROCm at all, but upstream says its DiT and decoder are several times slower |
| `pytorch` / `transformers` | Second fallback for the language model; stock and slow |
| `pytorch` / `vllm` (upstream's default on Linux AMD) | Not used: about 3 GB more, and it captures graphs by default |
| `pytorch` / `nanovllm` | **Never on this machine** without the user's explicit yes |

**Speed is unknown until Phase 1.** The only figures found for this GPU are a third party's: a 3-minute song took 527 s with a ggml/HIP build and 78–125 s with their own custom-kernel engine. Ours should land between those.

## 2. Gaps & unanswered questions

- **Downloading 10.8 GB.** *Answered (2026-12-15):* yes.
- **The first GPU runs.** A new GPU workload has frozen this desktop before (Idol, 2026-11-21). *Answered (2026-12-15):* yes, sparingly: only small tasks for now, so clips of seconds and not the 3-minute songs of 1.3 and 1.4, then small speed-ups. The same evening the user asked for no tests before 8:15 PM.
- **Covers of your own recordings.** Turning an audio file into a score needs SheetSage2 and MERT: 2.76 GB more plus a separate environment, for non-commercial use only (CC BY-NC 4.0). *Answered (2026-12-15):* yes, and available to anyone who sets GAIFA up. It is a setup of its own, `music-covers`, which asks about the licence first; it runs on the CPU, so it never takes the GPU.
- **The licence** (ACE Music v1 Flash Community License): commercial use is allowed below USD 500,000 yearly revenue, outputs are yours, and imitating a real singer without consent is forbidden. GAIFA's repository is public, so anything built on the model must show "ACE Music" linked to https://acemusic.ai where songs are made or played, and in the README. Steps 3.1, 4.2 and 5.1 do it.
- **Language-model precision.** *Assumption:* 8-bit (`lm-Q8_0.gguf`), converted here from the official weights; 4-bit is compared in step 1.4. Community GGUFs would save little and come from third parties.
- **Who writes the lyrics.** *Assumption:* in Chat, the chat's own model, shown on the approval card where you can edit them. On the page, you do.
- **Format.** *Assumption:* FLAC in Outputs, MP3 as a download choice.
- **Old songs' working files.** A retake needs the engine's session folder (tens of MB per song). *Assumption:* the newest 5 GB are kept in `data/state/music/`; older ones are removed, and their FLACs stay in Outputs.
- **Memory.** *Assumption:* about 10 GB loaded, unloaded after 180 idle seconds; step 1.4 measures it.
- **Repository.** *Assumption:* part of GAIFA, not a submodule.

## Phase 1 — Prove it on this machine (S)

Work in `data/state/music-spike/` (gitignored). Nothing tracked changes but the report and this plan.

- [x] **1.1 Download (after the user's yes).**
  - Weights at revision `24af681c6be59f85cca8213a898de2e0b854ea04`: `config.json`, `LICENSE`, `lm/*`, `dit/*`, `decoder/*` into `data/models/music/ace-music-v1-flash/`.
  - Release **v0.2.2** (commit `009c3c6b22ec88ce1309a5f461a0ed292bb120a1`): `acemusic-linux-x86_64.tar.gz` and `acemusic-cpp-linux-x64-vulkan.tar.gz`, each checked against its `.sha256`, plus the source at that commit and llama.cpp's source at `ed2153e708de813c35559102aed43b3085179c27`.
  - Never run upstream's `install.sh` or `acemusic setup`: they write to `~/.local` and install the vLLM environment.
  *Done when:* every weight file matches Hugging Face's sha256, and the report lists sizes and hashes. *As built (2026-12-15):* straight into the mod's own folders, by the scripts it ships (2.1, 5.1), so the spike tests the real thing. SheetSage2 and MERT came down with it (2.76 GB).
- [x] **1.2 The environment and the conversion (CPU only).**
  - A Python 3.12 venv with `decide`'s ROCm PyTorch pins and the runtime's own requirements; the `acemusic` package from the pinned source with `--no-deps`. Leave out `flash-linear-attention` (a Triton kernel; the runtime falls back to plain PyTorch).
  - Convert `lm/` with llama.cpp's `convert_hf_to_gguf.py` and upstream's `convert_lm.py`, then `llama-quantize` to `Q8_0` and `Q4_K_M` in `gguf/`. Delete the F16 intermediates.
  *Done when:* `import acemusic, torch` works in the venv, and the GGUFs exist with their sizes in the report.
- [x] **1.3 The first song (after the user's yes).**
  - Environment: `ACEMUSIC_PYTHON`, `ACEMUSIC_CPP_DIR`, `ACEMUSIC_RUNTIME_DIR`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME` and MIOpen's database and cache folders all inside the spike folder; `ACEMUSIC_AUTO_CONFIG=0`, `ACEMUSIC_COMPILE=0`, `MIOPEN_FIND_MODE=2`, `ROCPROFILER_REGISTER_ENABLED=0`; `check_updates: false` in its `settings.json`.
  - Start `acemusic serve --backend pytorch --lm-backend cpp --bits 8` with every other GPU mod unloaded. Make 10 s, then 30 s at most (the user's "only small tasks"), through the mod and the GPU queue, reading `journalctl -k` after each.
  - **Stop at once** on a ring timeout, GPU reset or Btrfs checksum error, and tell the user. Try `cpp`/`cpp` only after they say so.
  *Done when:* a 30-second song plays, the kernel log is clean, the desktop stayed usable, and nothing was written outside the project (compare `~/.config`, `~/.local/share` and `~/.cache` before and after).
- [x] **1.4 Measure and decide: `docs/music-eval.md`.**
  - For clips of 10 to 30 s, sung and instrumental, at 8 and 4 bits and with fewer sound-model steps: load time, time to first audio, total time, peak memory, idle power. Record the events as they arrive, a retake, a song that follows an edited score, and a stop midway.
  - Edit §2 and Phases 2–5 for what was found (backend, `estimate_gb`, whether playing while it writes works).
  *As built:* loading went from 87 s to 9 s (a shorter self-check, `scripts/shorten-warmup.py`) and the sampler is `ab3`, half the work of `midpoint`; 8 bits stays. *Done when:* the report has the table, and the user has listened to the songs. **The bar to go on:** a clean kernel log and less than 3.3 s of work per second of music (a 3-minute song in under 10 minutes, worked out from the short clips).

**Checks & deliverables — Phase 1**
- [ ] The user has heard one sung and one instrumental song and wants to go on.
- [x] Delivered: `docs/music-eval.md`, this plan updated, the weights in `data/models/music/`.

## Phase 2 — The `music` mod (M)

`gaifa new music --port 5111`. Follow docs/mods.md and the `gaifa-mod` skill.

- [x] **2.1 The manifest and the engine: `services/music/service.toml`, `music/engine.py`, `music/config.py`.**
  - `service.toml`: `[memory]` with `estimate_gb` from 1.4, `load`, `unload`, `triggers = ["POST /v1/songs", "POST /v1/songs/{id}/retake"]`, `idle_unload_s = 180`; `[gpu] class = "job"`, `group = "music"`; `[models] dirs = ["music"]`; `[outputs] kinds = ["audio"]`; `[agent] provides = "make songs and instrumental music"`.
  - `engine.py` `Engine`: one `acemusic serve` child on a free loopback port with 1.3's environment, pointed at `data/state/music/`. It waits for `readiness: "ready"`, reports `{state, backend, bits, pid, loaded_at}`, restarts once if the child dies, and unloads with `POST /api/shutdown`, then SIGTERM. It refuses `nanovllm` unless `MUSIC_ALLOW_CAPTURED_GRAPHS=1`.
  - Routes in `music/server.py`: `GET /health`, `GET /v1/status`, `POST /v1/load`, `POST /v1/unload`.
  *Done when:* `services/music/tests/test_engine.py`, with a fake `acemusic`, covers load, unload, a child that dies, missing weights (`409 model_missing` with the fix) and the `nanovllm` refusal.
- [x] **2.2 Songs as jobs: `music/songs.py`, `music/api_songs.py`, `music/gpu_slot.py`.**
  - `POST /v1/songs {description, lyrics?, instrumental?, duration_s?, title?, language?, bpm?, key?, seed?, write_score?, score?}` → a job. `GET /v1/songs` (newest first, `q`, `limit`), `GET /v1/songs/{id}`, `POST /v1/songs/{id}/cancel` (keeps what was made), `DELETE /v1/songs/{id}`.
  - Each song takes the GPU slot (`gpu_slot.py`, the shared reference copy) with `est_s` from measured speed, and runs one at a time.
  - Upstream's events become the job's `live`: stages `plan`, `score`, `music`, `audio`; the fraction and `eta_s`; `audio` = `GET /v1/songs/{id}/audio`, a WAV of what exists so far.
  - When done, the FLAC goes to `outputs/music/<date>/` with a sidecar (`title`, `prompt`, `model`, `seed`, `params` with the lyrics, plan and score) and a "made with ACE Music, AI-generated" comment in its tags.
  - A hub or mod restart marks the running song as interrupted, never stuck.
  *Done when:* `test_songs.py`, against the fake engine, covers a whole song, the queue, a cancel that keeps its audio, a failure, a restart, the sidecar, and the limits (0–600 s, lyrics' length).
- [x] **2.3 Changing a song: in `music/api_songs.py`, `music/store.py`.**
  - `POST /v1/songs/{id}/retake {from_s, seed?}`: keep the start, write the rest again.
  - `POST /v1/songs/{id}/restyle {description, lyrics?, key_shift?}`: a new song that follows this one's score (`409 no_score` with the fix when it has none).
  - `GET /v1/songs/{id}/score` (ABC), and `POST /v1/songs` with an edited `score`.
  - `POST /v1/covers {recording, description, lyrics?, duration_s?, key_shift?}`: `music/sheet.py` writes down the recording's score with SheetSage2 (its own Python 3.11 in `runtime/sheetsage/`, CPU only), then a song follows it. `recording` is `output:<id>` or the `recording:<id>` that `POST /v1/recordings` answers. `409 covers_missing` until `music-covers` is set up, and the status's `tools_off` tells the agent.
  - `store.prune_sessions` keeps the newest 5 GB of sessions (`MUSIC_KEEP_GB`); a song whose session is gone says it can't be retaken.
  *Done when:* `test_edit.py` and `test_songs.py` pass; the original song is never changed.

**Wire — Phase 2:** Music appears in Services and on the Overview; its songs show in Jobs and Outputs.

**Checks & deliverables — Phase 2**
- [x] Live on the installed hub: a song through the API, a cancel, a retake, a restyle, an unload; `gaifa check music --start` passes.
- [ ] A song asked for while ComfyUI renders waits its turn and says so.

## Phase 3 — The Music page (M)

- [x] **3.1 Create: `services/music/ui/page.js`, `ui/logo.svg`.**
  - Description, lyrics with buttons for `[Verse]`, `[Chorus]` and `[Bridge]`, an Instrumental switch, length, and language; tempo, key, seed and Write the score first under More. A few example prompts.
  - The running song as a card: its stage, time left, the waveform growing (`waveform` from `/mod-charts.js`), and Play while it writes when 1.4 found it keeps up.
  - "Made with ACE Music", linked to https://acemusic.ai, always visible on the page.
  *As built:* made and played from the page, also while being made; light mode not looked at. *Done when:* a browser check in light and dark makes a song from the page; with the mod off or not set up it shows the standard box.
- [ ] **3.2 Songs: `ui/songs.js`.**
  - The list with search and a player; a song's lyrics, plan and seed; Write again from here (at the playhead), Restyle, Edit score, Cover a recording, Download FLAC or MP3, Delete.
  - The "Songs per day" widget in `service.toml`.
  *Done when:* each action works in the browser against the live mod, and a removed session shows why a retake is unavailable.

## Phase 4 — Music in Chat (M)

- [x] **4.1 The tools: `[tools]` in `service.toml`.**
  - `make_song` (`generate`, a job, `ask = ["description", "lyrics", "duration_s"]`): the approval card shows the lyrics, editable before anything runs.
  - `retake_song`, `restyle_song` and `cover_recording` (`generate`, jobs), `list_songs` and `get_song` (`read`), `delete_song` (`confirm = true`).
  - `@song:<title>` through `[[agent.mentions]]`, filling `song_id`.
  *Done when:* `gaifa check music` passes, and `/api/tools?view=model` reads clearly with no engine settings in it.
- [x] **4.2 The live card: `services/music/ui/chat.js`.**
  - `live:music_make_song` (and retake, restyle): title, stage, time left, the growing waveform, the lyrics, Play; when done, a player with the output's buttons, and the ACE Music link. `registerStep` words for each tool.
  *Done when:* a Node test covers the card's states, and a browser check shows it in one chat and in split panes.
- [x] **4.3 The skill and an eval: `services/music/skills/songwriting/SKILL.md`, `services/agent/evals/music.py`.**
  - The skill: how to describe a style (genre, instruments, mood, voice, tempo), lyric structure and length for a duration, when to ask first, and how to change a song instead of starting over. Describe a style rather than naming a singer to imitate; write original lyrics.
  - The eval (dry run, no GPU): "make a 1-minute lo-fi instrumental", "write me a birthday song for Ana and sing it", "make the second half sadder", "the same song as jazz", and one that should not call a tool ("what key is that song in?").
  *As built:* four cases, one dry run each on Swift 1.5, all passed. *Done when:* the eval passes on the chat's default model, with results in `docs/agent-eval.md`.

**Checks & deliverables — Phase 4**
- [x] Live, in a real chat: ask for a song, see its lyrics on the card, hear it; three 3-minute songs by style in one message.
- [x] The guide follows ACE Music's `docs/PROMPTING.md` (93 % of the tags in its 200 examples carry an arrangement note), a song picks its own length unless one is given (at most 5 minutes), and a setting that is on by default shows ticked on the card (2026-12-16).
- [ ] In a chat: edit the lyrics on the card, then ask for a change that uses `retake_song`.
- [ ] With the mod turned off, the agent says so and offers to turn it on.

## Phase 5 — Setup and docs (S)

- [ ] **5.1 `services/music/setup/ace-music.md`, `setup/covers.md`, `install.sh`, `scripts/`, `locks/`.**
  - `install.sh`: the server's `.venv/`, then `runtime/` (the pinned programs with their sha256, the locked ROCm environment) and the GGUF conversion. All inside the project, and safe to run again.
  - The `gaifa-setup` block: steps with their sizes, the weights as the required model (revision, files, size, licence), a check, and a smoke that makes 5 seconds of audio. Variants: ROCm on gfx1151 tested; CUDA, Vulkan, MPS and CPU marked untested, or left out where a path isn't written.
  - README.md: the mod's row and the ACE Music link. Docs: architecture §2 and §10, `docs/platforms.md`, `docs/structure.md`, CLAUDE.md's status.
  *Done when:* `gaifa setup music --plan` shows the steps and sizes, a fresh install in a second clone passes its check, and `gaifa docs --check --strict` and `uv run pytest` pass.

## Out of scope
LoRA styles, YuE2 and ACE-Step models, splitting a song into stems, and the ComfyUI version of this model (6.9 GB; no score or retakes).

## Deliverables

| Deliverable | Description | Location |
| --- | --- | --- |
| Spike report | speed, memory, safety and the backend chosen | `docs/music-eval.md` |
| Engine supervisor | starts, watches and unloads `acemusic serve` | `services/music/music/engine.py` |
| Songs API | jobs, live progress, outputs, retakes, restyles, scores | `services/music/music/songs.py`, `store.py`, `outputs.py`, `api_songs.py` |
| Covers | a recording to a score on the CPU; an optional setup | `services/music/music/sheet.py`, `sheet_runner.py`, `recordings.py`, `setup/covers.md` |
| Page | Create and Songs | `services/music/ui/page.js`, `ui/songs.js` |
| Chat | tools, live card, skill, `@song` | `services/music/service.toml`, `ui/chat.js`, `skills/songwriting/` |
| Setup | pinned install, setup doc | `services/music/install.sh`, `locks/`, `setup/ace-music.md` |
| Tests | a fake engine; songs, edits, retention, the card; the agent eval | `services/music/tests/`, `utils/tests/web/`, `services/agent/evals/music.py` |
