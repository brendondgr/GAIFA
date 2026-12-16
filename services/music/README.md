# Music

Songs with singing, or instrumentals, from a description and lyrics, on a page and in GAIFA's Chat. Made with [ACE Music](https://acemusic.ai) V1 Flash, running on this machine.

- **Make** a song: describe the style and, for singing, give the words. In Chat the agent writes both for you.
- **Change** one: write it again from a second you choose, restyle it with the same tune, or edit its score.
- **Cover** a recording of yours (optional setup, non-commercial use only).

Set it up with `gaifa setup music` ([setup/ace-music.md](setup/ace-music.md)), and covers with `gaifa setup music-covers` ([setup/covers.md](setup/covers.md)). What it measured: [docs/music-eval.md](../../docs/music-eval.md). Why it's built this way: [docs/plans/music.md](../../docs/plans/music.md).

## Licences

| What | Licence |
|---|---|
| ACE Music's program and source, fetched by `install.sh`; two statements changed by `scripts/shorten-warmup.py` | Apache-2.0 |
| ACE Music V1 Flash's weights, fetched by `scripts/get-model.sh` | [its own community licence](https://huggingface.co/ACE-Music/ACE-Music-V1-Flash/blob/main/LICENSE): your songs are yours; products others use must show "ACE Music" linked to https://acemusic.ai |
| SheetSage2 and MERT v2, fetched by `scripts/get-covers.sh` | CC BY-NC 4.0, non-commercial |

None of these are in this repository: each is downloaded when you set it up. `music/sheet_runner.py` follows the way ACE Music's own SheetSage2 runner calls the model (Apache-2.0).
