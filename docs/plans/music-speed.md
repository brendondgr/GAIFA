# Music, faster

Make the `music` mod's songs as quickly as this machine can: the user's goal was a 3-minute song in 1 minute (2026-12-16). Follows [music](music.md). What was measured: [docs/music-eval.md](../music-eval.md#speed). **Size: M.**

**Result:** a 3-minute song takes 2 to 2½ minutes, not 5½ to 8½. One minute isn't reachable on this machine with what is allowed here: see "What is left".

## Rules it kept
- Stock PyTorch and llama.cpp only: no captured GPU graphs, no compiled kernels, no `torch.compile`.
- A faster layer gives what the layer it replaces gives, up to rounding, and a test says so.
- GPU runs are short, hold GAIFA's GPU slot, and the kernel log is read after each.

## Steps
- [x] **1 Measure each part alone.** Streaming ran the language model and the sound models on one GPU at once: the language model fell from 62 to 14 tokens a second, and overlapping windows rendered 1.46 times the song.
- [x] **2 Render once, after the last note** (`MUSIC_WHOLE_SONG`, `streaming: false`). A song can be heard when it is done, not while it is made; a retake still streams.
- [x] **3 Faster layers** (`services/music/speedups/`, `MUSIC_FAST_LAYERS`): the sound model's delta rule and 4-tap filter, the decoder's output layer and deconvolutions, as matrix products and 3x3 convolutions. Loaded into the engine's workers by an import hook; ROCm only; `tests/test_speedups.py`.
- [x] **4 A lighter language model** (`MUSIC_BITS=4`, `MUSIC_LOOP_DEPTH=1`) and 10 runs of the sound model, not 16 (`MUSIC_STEPS=9`).
- [x] **5 Theories** (Theorizer, 4 theories from 21 sources), and tests of the ones that were cheap to test.
- [x] **6 Continue older songs.** The engine continues a song only with the language model that wrote it, so the mod loads that one for a retake (`Songs._written_with`). A retake without a seed always failed: fixed.
- [x] **7 Progress and time left** for a song rendered in one pass (`Songs._estimate_whole`).
- [x] **8 By ear:** the same song with 16 and with 10 runs of the sound model. The user listened on 2026-12-16: "pretty much the same", so 10 stays the default.

## Tried and left out
| Idea | What happened |
|---|---|
| A GPU wait that sleeps (`hipDeviceScheduleBlockingSync`) | MIOpen's convolutions hang |
| Short sleeps between passes | the same speed and the same CPU use |
| Decoder chunks of 256 or 384 frames | no reliable gain on a hot chip |
| Moving the passes toward the end (a time shift of 0.6) | better on one song, worse on three others |
| Scoring only music codes in the language model's last layer | the engine already does |

## What is left
Heat decides now. The chip drops from 2.1 GHz to 600 MHz at 95-99 °C with its fans at full speed, and the sound stages then take twice their time on a cool chip. In order of what they could save:
- **Cooling, and less else running** (the user's): the desktop alone held the chip at 34 W and 70 °C while this was measured. The sound stages of a cool chip would save 30 to 45 s.
- **No melody** (`write_score` off): 13 to 17 s. ACE Music's own tables show little difference, but songs with singing were clearer with it here.
- **`flash-linear-attention`** (custom kernels, needs the user's go-ahead): under 1.3 times on the sound model, 5 to 8 s.
- **The draft model** for the plan and the melody: up to 7 s, another download.
