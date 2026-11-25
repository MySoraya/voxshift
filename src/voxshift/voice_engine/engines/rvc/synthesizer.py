"""Chargement des synthétiseurs RVC (générateur NSF-HiFiGAN conditionné).

Deux formats sont acceptés :

1. **Modèle de voix RVC exporté** (``.pth`` produit par l'entraînement RVC) :
   ``{"weight": state_dict, "config": [...], "f0": 1, "version": "v2", "sr": "40k"}``.
2. **Générateur de base pré-entraîné** (``pretrained_v2/f0G40k.pth``) :
   ``{"model": state_dict, ...}``. Selon les auteurs de RVC, il a été entraîné
   sur ~50 h du corpus VCTK (CC BY 4.0) ; son embedding de locuteur contient
   une entrée par locuteur, ce qui fournit des timbres utilisables sans
   entraînement supplémentaire.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import torch

from voxshift.core.exceptions import ModelError
from voxshift.voice_engine.model_loader import safe_torch_load

log = logging.getLogger(__name__)

_COMMON = [192, 192, 768, 2, 6, 3, 0, "1", [3, 7, 11], [[1, 3, 5], [1, 3, 5], [1, 3, 5]]]
# spec_channels, segment_size, ... , upsample_rates, upsample_initial_channel, upsample_kernel_sizes, spk_embed_dim, gin_channels, sr
KNOWN_CONFIGS: dict[int, list] = {
    32000: [513, 32, *_COMMON, [10, 8, 2, 2], 512, [20, 16, 4, 4], 109, 256, 32000],
    40000: [1025, 32, *_COMMON, [10, 10, 2, 2], 512, [16, 16, 4, 4], 109, 256, 40000],
    48000: [1025, 32, *_COMMON, [12, 10, 2, 2], 512, [24, 20, 4, 4], 109, 256, 48000],
}
_KERNEL_TO_SR = {20: 32000, 16: 40000, 24: 48000}


@dataclass
class LoadedSynthesizer:
    net_g: torch.nn.Module
    tgt_sr: int
    version: str
    if_f0: bool
    n_speakers: int
    source: str  # "voice" | "pretrained"


def load_synthesizer(path: Path, sha256: str | None = None) -> LoadedSynthesizer:
    from .infer_pack.models import (
        SynthesizerTrnMs256NSFsid,
        SynthesizerTrnMs256NSFsid_nono,
        SynthesizerTrnMs768NSFsid,
        SynthesizerTrnMs768NSFsid_nono,
    )

    cpt = safe_torch_load(path, expected_sha256=sha256)
    if not isinstance(cpt, dict):
        raise ModelError(f"Format de modèle RVC inconnu : {Path(path).name}")

    if "weight" in cpt and "config" in cpt:
        state = cpt["weight"]
        config = list(cpt["config"])
        version = cpt.get("version", "v1")
        if_f0 = int(cpt.get("f0", 1)) == 1
        source = "voice"
    elif "model" in cpt:
        state = cpt["model"]
        w = state.get("dec.ups.0.weight", state.get("dec.ups.0.weight_v"))
        if w is None:
            w = state.get("dec.ups.0.parametrizations.weight.original1")
        kernel = int(w.shape[-1])
        sr = _KERNEL_TO_SR.get(kernel)
        if sr is None:
            raise ModelError(f"Impossible de déduire la fréquence du générateur pré-entraîné {Path(path).name}")
        config = list(KNOWN_CONFIGS[sr])
        emb_in = state["enc_p.emb_phone.weight"].shape[1]
        version = "v2" if emb_in == 768 else "v1"
        if_f0 = "enc_p.emb_pitch.weight" in state
        source = "pretrained"
    else:
        raise ModelError(f"Format de modèle RVC inconnu : {Path(path).name}")

    n_spk = int(state["emb_g.weight"].shape[0])
    config[-3] = n_spk
    if isinstance(config[-1], str):
        config[-1] = {"32k": 32000, "40k": 40000, "48k": 48000}[config[-1]]

    if version == "v1":
        cls = SynthesizerTrnMs256NSFsid if if_f0 else SynthesizerTrnMs256NSFsid_nono
    else:
        cls = SynthesizerTrnMs768NSFsid if if_f0 else SynthesizerTrnMs768NSFsid_nono
    kwargs = {"is_half": False} if if_f0 else {}
    net_g = cls(*config, **kwargs)
    del net_g.enc_q
    state = {k: v.float() if torch.is_floating_point(v) else v for k, v in state.items() if not k.startswith("enc_q.")}
    missing, unexpected = net_g.load_state_dict(state, strict=False)
    if missing:
        raise ModelError(f"Poids manquants dans {Path(path).name} : {missing[:6]}")
    if unexpected:
        log.debug("Clés ignorées dans %s : %s", Path(path).name, unexpected[:6])
    net_g = net_g.float().eval()
    net_g.remove_weight_norm()
    tgt_sr = int(config[-1])
    log.info(
        "Synthétiseur RVC chargé : %s (%s, %d Hz, f0=%s, %d locuteur(s))",
        Path(path).name,
        version,
        tgt_sr,
        if_f0,
        n_spk,
    )
    return LoadedSynthesizer(net_g, tgt_sr, version, if_f0, n_spk, source)
