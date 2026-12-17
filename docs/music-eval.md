# Music: what it measured

ACE Music V1 Flash in the `music` mod (plan [music](plans/music.md)), on the machine GAIFA is built on: Ryzen AI MAX+ 395, Radeon 8060S (`gfx1151`), 128 GB shared memory, Fedora 44, kernel 7.3.8. 2026-12-15, ACE Music v0.2.2, PyTorch 2.15 (ROCm) for the sound models and llama.cpp on Vulkan for the language model at 8 bits. Mostly short clips, then three 3-minute songs asked for in Chat.

## Speed

### Now (2026-12-16, plan [music-speed](plans/music-speed.md))

The same 3-minute song (28 sung lines, the same seed), made by the real mod:

| | Plan and melody | Notes | Sound model | Decoder | Whole, with loading |
|---|---|---|---|---|---|
| Before: in windows while it is written (other songs, 2:55 to 3:00) | | | | | 337 to 502 s |
| Rendered once, faster layers | 26 s | 72 s | 46 s | 45 s | 204 s |
| and the language model at 4 bits, loop depth 1 | 20 s | 45 s | 52 s | 43 s | 174 s |
| and 10 runs of the sound model, not 16 (**the defaults**) | 15 s | 37 s | 34 s | 45 s | **143 s** |
| The defaults, already loaded, a song that chose to be 2:52 | | | | | **122 s** |

Each row is one song, and heat moves them by 10 to 20 s. On a cool chip the sound model takes 23 s for 3 minutes (16 runs) and the decoder 21 to 35 s; inside a song both run on a chip at 95 to 99 °C whose clock has dropped from 2.1 GHz to 600-800 MHz.

| Faster layer (`services/music/speedups/`) | Before | After | Difference |
|---|---|---|---|
| Sound model, one run of 768 frames: the delta rule in chunks of 128 with the triangular systems solved by products, the 4-tap filter as shifted multiplications | 510 ms | 368 ms | 42 dB below the signal |
| Decoder, one chunk: the 7x7 output layer as one product and shifted sums, each deconvolution as 3x3 convolutions | 0.86 s | 0.44 s | 58 dB below |

**Fewer runs of the sound model.** Distance from a converged solution on one window of four songs: 16 runs 25 to 28 dB, 10 runs 20 to 23 dB, and ACE Music's own quick preset (`euler16`) 19 dB. Speech recognition follows the words about as well: word error 0.57 (8 bits, 16 runs), 0.35 (4 bits, 16), 0.41 and 0.65 (4 bits, 10; two songs). That measure is noisy on singing. By ear, the user found one song at 16 and at 10 "pretty much the same" (2026-12-16). `MUSIC_STEPS=15` brings 16 back, for about 18 s a song.

**The lighter language model.** ACE Music's benchmark gives loop depth 1 a SongBench mean of 6.463 against 6.484, with slightly less exact words (phoneme error 0.093 against 0.084).

### Before (2026-12-15)

| Song | Loading | Until the first sound | Whole |
|---|---|---|---|
| 10 s instrumental with a melody, as installed by upstream | 87 s | 136 s | 139 s |
| The same with this mod's settings | 9 s | 49 s | 53 s |
| 30 s sung | 10 s | 47 s | 60 s |
| 30 s restyle (loaded) | — | — | 48 s |
| 30 s retake from 0:18 (loaded) | — | — | 22 s |
| 30 s cover, with 35 s of listening on the CPU (loaded) | — | — | 80 s |
| 60 s instrumental | about 10 s | about 50 s | 114 s |
| 3 min K-pop, sung | — | — | 420 s |
| 3 min metal, sung | — | — | 502 s |
| 2:55 funk jazz, instrumental | — | — | 435 s |

A melody takes 8 to 33 s, hardly depending on the length; after that a second of music takes about 1.35 s of work in a short song and 2.1 to 2.6 s in a long one, so a 3-minute song takes 7 to 8.5 minutes. The difference is heat: the GPU was at 94 °C after the second long song and 99 °C at the end of the third, and the same window that took the sound model 13 s cold took up to 32 s. (The first long song also shared the machine with the test suites.) A song plays while it's being made, with pauses to catch up.

Memory: 22 GB in all while loaded (the process's own memory and the GPU's, peak 22.7 GB).

## What was changed, and why

| Change | Before | After |
|---|---|---|
| The load's self-check makes 5 s in one step, not 51 s at full quality (`scripts/shorten-warmup.py`) | 87 s to load | 9 s |
| The sampler `ab3`, not `midpoint`: 16 runs of the sound model, not 32 | 13.7 s per 10 s window | 6.7 s |

With the same seed, `ab3` differs from `midpoint` by 21 dB below the signal (log-spectral distance 1.8 dB): the same song to a spectrum, not yet compared by ear.

Tried and left out:

- **The decoder in 32-bit**: 3.5 times slower (49 s against 14 s a window).
- **MIOpen's normal kernel search** (`MIOPEN_FIND_MODE=1`): fails in this ROCm build (`miopenStatusUnknownError`), so the fast one stays.
- **The language model at 4 bits** (`MUSIC_BITS=4`): writes 82 tokens a second rather than 50 to 70, but the sound models set the pace of a longer song, so 8 bits was kept then; 4 bits is the default since songs are rendered after they are written.

## Why a song can sound tinny (2026-12-17)

The user heard low quality at the start of songs and a tinny sound throughout. Share of the sound at 8 to 12 kHz, against the whole (`.25-2k` sits near -5 dB in all of them):

| | 8-12 kHz | First 8 s, below 120 Hz |
|---|---|---|
| Nine songs with sleigh bells in the request | -11 to -18 dB | |
| Three without | -23 to -24 dB | |
| "Wrap Me Up (For Christmas)": bells, hi-hats, claps, "bright" | -11.0 dB | -39 dB |
| The same words and seed, warm bass, mellow piano, none of those | -15.3 dB | -32 dB |

- **Not our settings:** that song's first minute rendered from the same notes as delivered (10 runs, faster layers, 16-bit decoder) and at the most careful (32 runs of `midpoint`, stock layers, 32-bit decoder) has the same balance within 0.3 dB in every band, from the first second. The language model's settings can't be compared on one song (they write another one), but "Snowfall in Seoul", written at 8 bits and two passes, is as bright, and ACE Music's own table has production quality at 8.216 for one pass and 8.207 for two.
- **The request:** bells, music box and hi-hats fill the treble almost without a pause. The songwriting guide's own example asked for them; it now says to use one at most and to name the low end.
- **The start:** intros come out soft and nearly without bass whatever their note asks. The guide now says to keep them short, or to start at the verse.
- **The model:** acemusic.ai runs ACE Music v1 and v1.1, not Flash, the smaller edition made for local use. ACE Music publishes no sound comparison of the two.

## Does it do what was asked?

- **Words:** the four lines of a sung verse came back word for word from speech recognition (large-v3-turbo). The chorus after it, in the last 10 s, wasn't recognised: 30 s was short for that many words.
- **Length:** a target. A 15 s request with two sung lines and no melody ended at 10 s by itself.
- **Styles, in Chat:** "Make me three songs, each about three minutes long: a K-pop Christmas song, a metal song about a cat walking down a street, and a funk jazz song with no lyrics. Write the lyrics yourself." made all three, 2:55 to 3:00, with the chat's model writing the words. Speech recognition followed much of the metal song and heard no words in the funk jazz one. It made out almost none of the K-pop song's words, and ACE Music's own plan called that one J-pop. The chat's lyrics for it were all English with one stray Chinese word; the songwriting skill now asks for a style's own language and a read-through.
- **Seed:** the same seed and words gave bit-identical sound.
- **Retake from 0:18:** the first 18 s are the same (35 dB below the signal), the rest is new.
- **Cover:** the score written down from a finished song matches the score that song was made from nearly note for note.
- **Joins:** no gap or click where the one-minute song's windows meet.
- **In Chat:** the four cases in `services/agent/evals/music.py` pass (one dry run each, Swift 1.5), and a real song was asked for, approved and played in the browser.

## Safety

No ring timeout, reset or page fault in the kernel log during any of these songs, and no new disk errors. Long songs run the chip at its heat limit (99 °C at the GPU's edge): several in a row are hard on a laptop. The same held for the faster settings (2026-12-16). The backends that replay captured GPU graphs were never run (plan music, "Which backend").
