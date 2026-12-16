"""Settings, read from the environment service.toml sets. Nothing here touches the disk or starts anything."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

MOD_DIR = Path(__file__).resolve().parent.parent
MODEL = "ACE Music V1 Flash"
CREDIT_URL = "https://acemusic.ai"          # the licence asks for this link wherever songs are made or played
MAX_SECONDS = 600
AUTO_MAX_SECONDS = 300                      # the longest a song may choose to be when no length was asked for
MAX_TEXT = 4096                             # upstream's limit on the description and the lyrics together
SAMPLE_RATE = 48000
# How each installed variant runs: (audio models, language model). `nanovllm` replays custom kernels inside captured
# GPU graphs and `vllm` captures graphs too: neither is ever picked here (docs/plans/music.md, "Which backend").
BACKENDS = {"rocm": ("pytorch", "cpp"), "cuda": ("pytorch", "cpp"), "vulkan": ("cpp", "cpp"), "cpu": ("cpp", "cpp")}
GRAPH_BACKENDS = ("nanovllm", "vllm")
LM_FILES = {"8": "lm-Q8_0.gguf", "4": "lm-Q4_K_M.gguf"}


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        return default


@dataclass
class Settings:
    models: Path = field(default_factory=lambda: MOD_DIR.parents[1] / "data" / "models" / "music")
    outputs: Path = field(default_factory=lambda: MOD_DIR.parents[1] / "outputs" / "music")
    state: Path = field(default_factory=lambda: MOD_DIR.parents[1] / "data" / "state" / "music")
    runtime: Path = MOD_DIR / "runtime"
    hub_url: str | None = None
    accel: str = "cpu"
    audio_backend: str = ""                 # "" = the variant's
    lm_backend: str = ""
    bits: str = "4"                         # upstream's own default; 8 reads twice as much for each note
    loop_depth: int = 1                     # passes through the language model's shared layers, 1 to 3; 0 = its own (2)
    steps: int = 9                          # the sampler's steps, one pass more than this each; 0 = its own (15)
    sampler: str = "ab3"                    # half the work of the model's own midpoint, the same sound (docs/music-eval.md)
    decoder_half: bool = True               # 32-bit decodes 3.5 times slower on gfx1151 (docs/music-eval.md)
    whole_song: bool = True                 # render once after the last music token, not in overlapping windows while it writes
    fast_layers: bool = True                # speedups/: the engine's slow layers as matrix products (ROCm only)
    allow_graphs: bool = False
    idle_unload_s: float = 180
    keep_gb: float = 5
    load_timeout_s: float = 420
    estimate_gb: float = 22

    @classmethod
    def from_env(cls) -> Settings:
        e, base = os.environ, cls()
        runtime = Path(e.get("MUSIC_RUNTIME_DIR") or base.runtime)
        accel = e.get("GAIFA_ACCEL") or ""
        if accel not in BACKENDS:
            try:
                accel = (runtime / "accel").read_text().strip()
            except OSError:
                accel = "cpu"
        return cls(
            models=Path(e.get("MUSIC_MODELS_DIR") or base.models),
            outputs=Path(e.get("GAIFA_OUTPUTS") or base.outputs),
            state=Path(e.get("MUSIC_STATE_DIR") or base.state),
            runtime=runtime,
            hub_url=e.get("GAIFA_URL") or None,
            accel=accel if accel in BACKENDS else "cpu",
            audio_backend=e.get("MUSIC_AUDIO_BACKEND") or "",
            lm_backend=e.get("MUSIC_LM_BACKEND") or "",
            bits=e.get("MUSIC_BITS") if e.get("MUSIC_BITS") in LM_FILES else base.bits,
            loop_depth=min(3, max(0, int(_float("MUSIC_LOOP_DEPTH", base.loop_depth)))),
            steps=int(_float("MUSIC_STEPS", base.steps)),
            sampler=e.get("MUSIC_SAMPLER") or base.sampler,
            decoder_half=(e.get("MUSIC_DECODER_HALF") or ("1" if base.decoder_half else "0")) == "1",
            whole_song=(e.get("MUSIC_WHOLE_SONG") or "1") == "1",
            fast_layers=(e.get("MUSIC_FAST_LAYERS") or "1") == "1",
            allow_graphs=e.get("MUSIC_ALLOW_CAPTURED_GRAPHS") == "1",
            idle_unload_s=_float("MUSIC_IDLE_UNLOAD_S", _float("GAIFA_IDLE_UNLOAD_S", 180)),
            keep_gb=_float("MUSIC_KEEP_GB", 5),
            load_timeout_s=_float("MUSIC_LOAD_TIMEOUT_S", 420),
            estimate_gb=_float("MUSIC_ESTIMATE_GB", 22),
        )

    # ---- where things are

    @property
    def weights(self) -> Path:
        return self.models / "ace-music-v1-flash"

    @property
    def sheetsage(self) -> Path:
        return self.models / "sheetsage2"

    @property
    def program(self) -> Path:
        return self.runtime / "program" / "acemusic"

    @property
    def python(self) -> Path:
        return self.runtime / "venv" / "bin" / "python"

    @property
    def sheet_python(self) -> Path:
        return self.runtime / "sheetsage" / "bin" / "python"

    @property
    def sessions(self) -> Path:
        """The engine's own song folders: a retake reads them."""
        return self.state / "engine" / "songs" / "versions"

    @property
    def backends(self) -> tuple[str, str]:
        audio, lm = BACKENDS[self.accel]
        return self.audio_backend or audio, self.lm_backend or lm

    def missing_weights(self) -> list[str]:
        audio, lm = self.backends
        w = self.weights
        need = [w / "lm" / "config.json", w / "dit" / "config.json", w / "decoder" / "config.json"]
        if lm == "cpp":
            need.append(w / "gguf" / LM_FILES[self.bits])
        else:
            need.append(w / "lm" / "model.safetensors")
        need += ([w / "gguf" / f for f in ("dit.gguf", "decoder.gguf", "lm.gguf")] if audio == "cpp"
                 else [w / "dit" / "weights.safetensors", w / "decoder" / "weights.safetensors"])
        return [str(p.relative_to(w)) for p in need if not p.is_file()]

    def covers_ready(self) -> bool:
        return all(p.is_file() for p in (self.sheet_python, self.sheetsage / "SheetSage2" / "model.safetensors",
                                         self.sheetsage / "MERT-v2-FullSong" / "model.safetensors"))
