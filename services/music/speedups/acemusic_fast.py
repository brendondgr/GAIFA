"""The engine's slow layers, written as a few large matrix products in stock PyTorch operations.

Measured on gfx1151 (docs/music-eval.md, "Speed"): without compiled kernels the DiT spends two thirds of its time in
Transformers' reference delta rule and a 4-tap filter, and the decoder two thirds in convolutions that MIOpen runs far
below the chip's speed. Nothing here is compiled or captured: only matmul, add, exp and one 3x3 convolution.
Each function returns what the layer it replaces returns, up to rounding (tests/test_speedups.py).
"""

from __future__ import annotations

import torch
import torch.nn.functional as F

CHUNK = 128             # tokens per chunk of the delta rule: 64 and 256 were slower


# ---- the DiT and the text encoders (transformers.models.qwen3_5)

def unit_lower_inverse(low: torch.Tensor) -> torch.Tensor:
    """The inverse of unit lower triangular matrices [..., n, n], n a power of two, by doubling the solved blocks."""
    n = low.shape[-1]
    a = low.reshape(-1, n, n)
    b, dev = a.shape[0], a.device
    x = torch.eye(n, dtype=a.dtype, device=dev).repeat(b, 1, 1)
    m = 1
    while m < n:
        k = n // (2 * m)
        j = torch.arange(k, device=dev)
        xb, ab = x.view(b, k, 2 * m, k, 2 * m), a.view(b, k, 2 * m, k, 2 * m)
        xd, ad = xb[:, j, :, j], ab[:, j, :, j]         # [k, b, 2m, 2m]: the blocks on the diagonal
        xb[:, j, m:, j, :m] = -(xd[..., m:, m:] @ ad[..., m:, :m] @ xd[..., :m, :m])
        m *= 2
    return x.reshape(low.shape)


def delta_rule(query, key, value, g=None, beta=None, chunk_size=64, initial_state=None, output_final_state=False,
               use_qk_l2norm_in_kernel=False, **_):
    """`torch_chunk_gated_delta_rule` with chunks of 128 and the triangular systems solved by products."""
    if key.shape[2] != value.shape[2]:          # grouped value heads: query and key heads are shared
        r = value.shape[2] // key.shape[2]
        query, key = query.repeat_interleave(r, dim=2), key.repeat_interleave(r, dim=2)
    dtype, (b, n, h, d), c = query.dtype, key.shape, CHUNK
    q, k, v, be, de = (x.transpose(1, 2).float() for x in (query, key, value, beta, g))
    if use_qk_l2norm_in_kernel:
        q, k = (x * torch.rsqrt((x * x).sum(-1, keepdim=True) + 1e-6) for x in (q, k))
    q = q * d ** -0.5
    if pad := -n % c:
        q, k, v = (F.pad(x, (0, 0, 0, pad)) for x in (q, k, v))
        be, de = (F.pad(x, (0, pad)) for x in (be, de))
    m = (n + pad) // c
    q, k, v = (x.reshape(b, h, m, c, -1) for x in (q, k, v))
    be, cum = be.reshape(b, h, m, c, 1), de.reshape(b, h, m, c).cumsum(-1)
    upper = torch.ones(c, c, dtype=torch.bool, device=q.device).triu(1)
    pair = (cum.unsqueeze(-1) - cum.unsqueeze(-2)).masked_fill_(upper, float("-inf")).exp_()
    kt, kb, decay = k.transpose(-1, -2), k * be, cum.exp().unsqueeze(-1)
    inverse = unit_lower_inverse(((kb @ kt) * pair).tril(-1) + torch.eye(c, device=q.device))
    new, old = inverse @ (v * be), inverse @ (kb * decay)
    inside = (q @ kt) * pair
    read, write = q * decay, (k * (cum[..., -1:] - cum).exp().unsqueeze(-1)).transpose(-1, -2)
    fade = cum[..., -1].exp()[..., None, None]
    state = None if initial_state is None else initial_state.float()
    out = []
    for i in range(m):
        step = new[:, :, i] if state is None else new[:, :, i] - old[:, :, i] @ state
        got = inside[:, :, i] @ step
        out.append(got if state is None else got + read[:, :, i] @ state)
        if i < m - 1 or output_final_state:
            add = write[:, :, i] @ step
            state = add if state is None else state * fade[:, :, i] + add
    y = torch.stack(out, 2).reshape(b, h, n + pad, -1)[:, :, :n]
    return y.transpose(1, 2).to(dtype).contiguous(), (state if output_final_state else None)


def causal_filter(hidden_states, weight, bias=None, activation=None, dilation=1, **_):
    """`causal_conv1d_fn`: a depthwise filter of a few taps, as shifted multiplications."""
    from transformers.activations import ACT2FN
    y = hidden_states.to(weight.dtype)
    taps, n = weight.shape[-1], y.shape[-1]
    y = F.pad(y, ((taps - 1) * dilation, 0))
    out = y[..., :n] * weight[:, :1]
    for i in range(1, taps):
        out = torch.addcmul(out, y[..., i * dilation:i * dilation + n], weight[:, i:i + 1])
    if bias is not None:
        out = out + bias[:, None]
    return (ACT2FN[activation](out) if activation is not None else out).to(hidden_states.dtype)


def patch_tower(qwen) -> None:
    if torch.version.hip is None:
        return
    for name in ("torch_chunk_gated_delta_rule", "causal_conv1d_fn"):
        getattr(qwen, name)                     # both or neither
    qwen.torch_chunk_gated_delta_rule, qwen.causal_conv1d_fn = delta_rule, causal_filter


# ---- the decoder (acemusic.backend.pytorch.audio_decoder_model)

def few_output_conv(x: torch.Tensor, weight: torch.Tensor, pad: tuple[int, int], rows: int = 128) -> torch.Tensor:
    """`conv2d` of [1, C, T, F] with few output channels: one product to every (output, tap) plane, then shifted sums."""
    o, c, kt, kf = weight.shape
    _, _, t, f = x.shape
    pt, pf = pad
    out = torch.zeros(o, t + 2 * pt, f + 2 * pf, dtype=torch.float32, device=x.device)
    flat = weight.permute(0, 2, 3, 1).reshape(o * kt * kf, c).to(x.dtype)
    for s in range(0, t, rows):
        z = x[0, :, s:s + rows]
        n = z.shape[1]
        y = (flat @ z.reshape(c, -1)).view(o, kt, kf, n, f)
        for a in range(kt):
            for e in range(kf):
                out[:, s + 2 * pt - a:s + 2 * pt - a + n, 2 * pf - e:2 * pf - e + f] += y[:, a, e]
    return out[:, pt:pt + t, pf:pf + f].unsqueeze(0).to(x.dtype)


def split_weight(weight: torch.Tensor, pf: int) -> torch.Tensor:
    """The weight of a ConvTranspose2d (kernel 3 x 2s, stride 1 x s) as s ordinary 3x3 convolutions, one per output phase."""
    cin, co, _, kf = weight.shape
    s = kf // 2
    v = weight.new_zeros(co, s, cin, 3, 3)
    for r in range(s):
        for d in (-1, 0, 1):
            k = r + pf - s * d
            if 0 <= k < kf:
                v[:, r, :, :, d + 1] = weight[:, :, :, k].flip(-1).permute(1, 0, 2)
    return v.reshape(co * s, cin, 3, 3)


def split_deconv(x: torch.Tensor, weight: torch.Tensor, s: int, bias: torch.Tensor | None = None) -> torch.Tensor:
    y = F.conv2d(x, weight, padding=1)
    b, _, t, f = y.shape
    y = y.view(b, -1, s, t, f).permute(0, 1, 3, 4, 2).reshape(b, -1, t, f * s)
    return y if bias is None else y + bias.view(1, -1, 1, 1)


def splittable(layer) -> bool:
    (st, sf), (kt, kf) = layer.stride, layer.kernel_size
    return st == 1 and sf > 1 and kt == 3 and kf == 2 * sf and layer.padding == (1, sf // 2) and layer.groups == 1


def patch_decoder(model) -> None:
    if torch.version.hip is None:
        return
    block = model.DecoderBlock
    model._tiled_output_conv                    # both or neither
    whole = block.forward

    def forward(self, x):
        layer = self.transposed_conv
        if not splittable(layer):
            return whole(self, x)
        shortcut = self.projection(x) if self.has_shortcut else x
        shortcut = F.interpolate(shortcut, scale_factor=self.stride, mode="nearest")
        w, made = layer.weight, getattr(self, "_split", None)
        if made is None or made[0] is not w:
            made = self._split = (w, split_weight(w, layer.padding[1]))
        return split_deconv(self.act(self.conv1(self.act(x))), made[1], self.stride[1], layer.bias) + shortcut

    block.forward = forward
    model._tiled_output_conv = lambda conv, z, tile_rows=32: few_output_conv(z, conv.weight, conv.padding) + (
        0 if conv.bias is None else conv.bias.view(1, -1, 1, 1))
