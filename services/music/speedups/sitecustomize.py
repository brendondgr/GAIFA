"""Loaded by the engine's Python workers (this folder is on their PYTHONPATH): swaps a few slow layers for faster ones
with the same result, as their modules are imported. MUSIC_FAST_LAYERS=0 leaves the engine as it was installed.

Only for PyTorch on ROCm: `acemusic_fast` says why. A layer whose module changed upstream is left alone.
"""

import importlib.abc
import importlib.machinery
import os
import sys

TARGETS = {"transformers.models.qwen3_5.modeling_qwen3_5": "patch_tower", "acemusic.backend.pytorch.audio_decoder_model": "patch_decoder"}


class _After(importlib.abc.MetaPathFinder):
    """Find a target module the usual way, then run its patch once it has loaded."""

    def find_spec(self, name, path, target=None):
        patch = TARGETS.get(name)
        if not patch:
            return None
        spec = importlib.machinery.PathFinder.find_spec(name, path)
        if spec is None or spec.loader is None:
            return None
        load = spec.loader.exec_module

        def exec_module(module):
            load(module)
            try:
                import acemusic_fast
                getattr(acemusic_fast, patch)(module)
            except Exception as e:      # never stop the engine over a speedup
                print(f"music: {patch} skipped: {type(e).__name__}: {e}", file=sys.stderr, flush=True)

        spec.loader.exec_module = exec_module
        return spec


if os.environ.get("MUSIC_FAST_LAYERS", "1") == "1":
    sys.meta_path.insert(0, _After())
