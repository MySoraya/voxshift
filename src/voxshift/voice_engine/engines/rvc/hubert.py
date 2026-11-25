"""HuBERT/ContentVec minimal pour RVC (inférence seule).

Implémentation compacte compatible avec les poids au format *transformers*
publiés par le projet RVC (``hubert_base/pytorch_model.bin``), sans dépendre
de fairseq (incompatible Python 3.12) ni de transformers.

Architecture (HuBERT base, ``do_stable_layer_norm=False``) :
7 convolutions (GroupNorm sur la 1re) → LayerNorm + projection 512→768 →
convolution positionnelle (k=128, 16 groupes, weight-norm) → LayerNorm →
12 couches Transformer post-LN.
RVC v2 utilise la sortie de la 12e couche ; RVC v1 la 9e + ``final_proj``.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import torch
import torch.nn.functional as F
from torch import nn

from voxshift.voice_engine.model_loader import safe_torch_load

log = logging.getLogger(__name__)


class _ConvLayer(nn.Module):
    def __init__(self, cin: int, cout: int, k: int, s: int, group_norm: bool):
        super().__init__()
        self.conv = nn.Conv1d(cin, cout, k, s, bias=False)
        self.layer_norm = nn.GroupNorm(cout, cout, affine=True) if group_norm else None

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = self.conv(x)
        if self.layer_norm is not None:
            x = self.layer_norm(x)
        return F.gelu(x)


class _FeatureExtractor(nn.Module):
    def __init__(self, dims, kernels, strides):
        super().__init__()
        layers = []
        cin = 1
        for i, (d, k, s) in enumerate(zip(dims, kernels, strides, strict=True)):
            layers.append(_ConvLayer(cin, d, k, s, group_norm=(i == 0)))
            cin = d
        self.conv_layers = nn.ModuleList(layers)

    def forward(self, wav: torch.Tensor) -> torch.Tensor:
        x = wav[:, None, :]
        for layer in self.conv_layers:
            x = layer(x)
        return x  # (B, C, T)


class _FeatureProjection(nn.Module):
    def __init__(self, cin: int, hidden: int, eps: float):
        super().__init__()
        self.layer_norm = nn.LayerNorm(cin, eps=eps)
        self.projection = nn.Linear(cin, hidden)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.projection(self.layer_norm(x))


class _PosConv(nn.Module):
    def __init__(self, hidden: int, k: int, groups: int):
        super().__init__()
        self.conv = nn.Conv1d(hidden, hidden, k, padding=k // 2, groups=groups)
        self.remove = 1 if k % 2 == 0 else 0

    def forward(self, x: torch.Tensor) -> torch.Tensor:  # x: (B, T, C)
        y = self.conv(x.transpose(1, 2))
        if self.remove:
            y = y[:, :, : -self.remove]
        return F.gelu(y).transpose(1, 2)


class _Attention(nn.Module):
    def __init__(self, hidden: int, heads: int):
        super().__init__()
        self.heads = heads
        self.head_dim = hidden // heads
        self.q_proj = nn.Linear(hidden, hidden)
        self.k_proj = nn.Linear(hidden, hidden)
        self.v_proj = nn.Linear(hidden, hidden)
        self.out_proj = nn.Linear(hidden, hidden)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        b, t, c = x.shape

        def split(z: torch.Tensor) -> torch.Tensor:
            return z.view(b, t, self.heads, self.head_dim).transpose(1, 2)

        q, k, v = split(self.q_proj(x)), split(self.k_proj(x)), split(self.v_proj(x))
        y = F.scaled_dot_product_attention(q, k, v)
        return self.out_proj(y.transpose(1, 2).reshape(b, t, c))


class _FeedForward(nn.Module):
    def __init__(self, hidden: int, inter: int):
        super().__init__()
        self.intermediate_dense = nn.Linear(hidden, inter)
        self.output_dense = nn.Linear(inter, hidden)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.output_dense(F.gelu(self.intermediate_dense(x)))


class _EncoderLayer(nn.Module):
    def __init__(self, hidden: int, heads: int, inter: int, eps: float):
        super().__init__()
        self.attention = _Attention(hidden, heads)
        self.layer_norm = nn.LayerNorm(hidden, eps=eps)
        self.feed_forward = _FeedForward(hidden, inter)
        self.final_layer_norm = nn.LayerNorm(hidden, eps=eps)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = self.layer_norm(x + self.attention(x))
        return self.final_layer_norm(x + self.feed_forward(x))


class _Encoder(nn.Module):
    def __init__(self, cfg: dict):
        super().__init__()
        h = cfg["hidden_size"]
        eps = cfg.get("layer_norm_eps", 1e-5)
        self.pos_conv_embed = _PosConv(h, cfg["num_conv_pos_embeddings"], cfg["num_conv_pos_embedding_groups"])
        self.layer_norm = nn.LayerNorm(h, eps=eps)
        self.layers = nn.ModuleList(
            _EncoderLayer(h, cfg["num_attention_heads"], cfg["intermediate_size"], eps)
            for _ in range(cfg["num_hidden_layers"])
        )

    def forward(self, x: torch.Tensor, output_layer: int) -> torch.Tensor:
        x = self.layer_norm(x + self.pos_conv_embed(x))
        for i, layer in enumerate(self.layers):
            x = layer(x)
            if i + 1 == output_layer:
                break
        return x


class HubertContentEncoder(nn.Module):
    """Extracteur de contenu phonétique (HuBERT base) utilisé par RVC."""

    SAMPLE_RATE = 16000
    HOP = 320  # 20 ms

    def __init__(self, cfg: dict):
        super().__init__()
        if cfg.get("do_stable_layer_norm", False):
            raise ValueError("Variante HuBERT 'stable layer norm' non prise en charge")
        self.cfg = cfg
        self.feature_extractor = _FeatureExtractor(cfg["conv_dim"], cfg["conv_kernel"], cfg["conv_stride"])
        self.feature_projection = _FeatureProjection(
            cfg["conv_dim"][-1], cfg["hidden_size"], cfg.get("layer_norm_eps", 1e-5)
        )
        self.encoder = _Encoder(cfg)
        self.final_proj = nn.Linear(cfg["hidden_size"], cfg.get("classifier_proj_size", 256))

    @torch.inference_mode()
    def extract(self, wav16k: torch.Tensor, version: str = "v2") -> torch.Tensor:
        """``wav16k`` : (B, N) float32 → caractéristiques (B, T, 768|256), T ≈ N/320."""
        x = self.feature_extractor(wav16k).transpose(1, 2)
        x = self.feature_projection(x)
        if version == "v1":
            return self.final_proj(self.encoder(x, output_layer=9))
        return self.encoder(x, output_layer=self.cfg["num_hidden_layers"])

    # ------------------------------------------------------------- chargement
    @classmethod
    def from_dir(cls, model_dir: Path, sha256: str | None = None) -> HubertContentEncoder:
        model_dir = Path(model_dir)
        cfg = json.loads((model_dir / "config.json").read_text(encoding="utf-8"))
        state = safe_torch_load(model_dir / "pytorch_model.bin", expected_sha256=sha256)
        model = cls(cfg)
        state = _remap_state_dict(state)
        missing, unexpected = model.load_state_dict(state, strict=False)
        unexpected = [k for k in unexpected if not k.startswith("masked_spec_embed")]
        if missing or unexpected:
            raise RuntimeError(f"Poids HuBERT incompatibles. Manquants={missing[:5]} inattendus={unexpected[:5]}")
        return model.float().eval()


def _remap_state_dict(state: dict) -> dict:
    """Normalise les clés (préfixe éventuel, weight-norm ancienne/nouvelle API)."""
    out: dict[str, torch.Tensor] = {}
    for k, v in state.items():
        if k.startswith("hubert."):
            k = k[len("hubert.") :]
        out[k] = v.float() if torch.is_floating_point(v) else v
    # Weight-norm de la convolution positionnelle : on matérialise le poids.
    p = "encoder.pos_conv_embed.conv."
    g = out.pop(p + "weight_g", None)
    vv = out.pop(p + "weight_v", None)
    if g is None:
        g = out.pop(p + "parametrizations.weight.original0", None)
        vv = out.pop(p + "parametrizations.weight.original1", None)
    if g is not None and vv is not None:
        # weight_norm(dim=2) : norme calculée sur toutes les dimensions sauf la 2e
        norm = vv.norm(dim=(0, 1), keepdim=True)
        out[p + "weight"] = g * vv / norm
    return out
