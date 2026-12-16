"""The faster layers give what the layers they replace give. Runs on the CPU, in the engine's Python when it is installed
(torch and transformers are the engine's, not the mod's)."""

import os
import subprocess
from pathlib import Path

import pytest

MOD = Path(__file__).resolve().parents[1]
PYTHON = MOD / "runtime" / "venv" / "bin" / "python"
CHECK = r'''
import sys, types, torch, torch.nn.functional as F
import acemusic_fast as fast
torch.manual_seed(0); rel = lambda a, b: ((a - b).norm() / b.norm()).item()
from transformers.models.qwen3_5 import modeling_qwen3_5 as q
assert torch.version.hip is None or q.torch_chunk_gated_delta_rule is fast.delta_rule, "the import hook did not patch the tower"
from transformers.models.qwen3_5.modeling_qwen3_5 import torch_recurrent_gated_delta_rule as slow     # token by token: never patched
for n in (5, 128, 300):
    a = [torch.randn(1, n, 4, 128) for _ in range(3)]; kw = dict(g=-torch.rand(1, n, 4) * .2, beta=torch.rand(1, n, 4), use_qk_l2norm_in_kernel=True, output_final_state=True)
    for start in (None, torch.randn(1, 4, 128, 128)):
        (y, s), (y0, s0) = fast.delta_rule(*a, initial_state=start, **kw), slow(*a, initial_state=start, **kw)
        assert y.shape == y0.shape and rel(y, y0) < 1e-5 and rel(s, s0) < 1e-5, (n, rel(y, y0), rel(s, s0))
x, w, b = torch.randn(1, 64, 50), torch.randn(64, 4), torch.randn(64)
assert rel(fast.causal_filter(x, w, b, "silu"), F.silu(F.conv1d(x, w[:, None], b, padding=3, groups=64)[..., :50])) < 1e-5
from acemusic.backend.pytorch import audio_decoder_model as m
x, w = torch.randn(1, 8, 70, 40), torch.randn(2, 8, 7, 7)
assert rel(fast.few_output_conv(x, w, (3, 3), rows=32), F.conv2d(x, w, padding=3)) < 1e-5
for s in (2, 4):
    layer = torch.nn.ConvTranspose2d(8, 5, (3, 2 * s), stride=(1, s), padding=(1, s // 2)); assert fast.splittable(layer)
    assert rel(fast.split_deconv(x, fast.split_weight(layer.weight, s // 2), s, layer.bias), layer(x)) < 1e-5
if torch.version.hip is None: sys.exit(0)
d = m.SpecDecoder(C0=4, n_fft=4096).eval(); new = m.DecoderBlock.forward       # the whole network against its own layers
z = torch.randn(1, 128, 8)
with torch.no_grad():
    y = d(z); fast.splittable = lambda layer: False; y0 = d(z)
assert all(rel(a, b) < 1e-5 for a, b in zip(y, y0)), "the decoder differs"
print("ok")
'''


@pytest.mark.skipif(not PYTHON.exists(), reason="the engine isn't installed")
def test_faster_layers_match_the_ones_they_replace():
    env = {**os.environ, "PYTHONPATH": str(MOD / "speedups"), "HIP_VISIBLE_DEVICES": "-1", "CUDA_VISIBLE_DEVICES": "-1", "HF_HUB_OFFLINE": "1"}
    r = subprocess.run([str(PYTHON), "-c", CHECK], env=env, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr[-2000:]
    assert "skipped" not in r.stderr, r.stderr[-2000:]
