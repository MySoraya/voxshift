"""Tatouage audio invisible (AudioSeal, Meta, MIT) : prouver qu'un enregistrement a été transformé.

La marque est ajoutée aux fichiers produits par VoxShift (conversion, clonage, anonymisation) et
détectée ensuite par ``voxshift-cli watermark detect``. Elle est conçue pour résister à la compression
et au ré-échantillonnage.

Sécurité : les poids sont téléchargés par VoxShift (empreinte SHA-256) puis relus par un chargeur à
liste blanche : seules des classes de données (configuration OmegaConf, conteneurs) sont acceptées.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch

from voxshift.core.exceptions import EngineUnavailableError
from voxshift.voice_engine.dsp_utils import resample
from voxshift.voice_engine.model_loader import restricted_torch_load

log = logging.getLogger(__name__)
SR = 16000


OMEGACONF_DATA_CLASSES = {
    ("omegaconf.dictconfig", "DictConfig"),
    ("omegaconf.listconfig", "ListConfig"),
    ("omegaconf.base", "ContainerMetadata"),
    ("omegaconf.base", "Metadata"),
    ("omegaconf.nodes", "AnyNode"),
}


@dataclass
class Detection:
    probability: float
    watermarked: bool


class Watermarker:
    THRESHOLD = 0.5

    def __init__(self, model_dir: Path, generator_sha256: str | None = None, detector_sha256: str | None = None):
        try:
            from audioseal.builder import AudioSealDetectorConfig, AudioSealWMConfig, create_detector, create_generator
            from audioseal.loader import (
                AudioSeal,
                convert_state_dict_for_scriptable_model,
                load_local_model_config,
                load_state_dict,
            )
            from omegaconf import OmegaConf
        except ImportError as exc:
            raise EngineUnavailableError(
                "Module audioseal absent.", hint="pip install audioseal omegaconf einops"
            ) from exc
        model_dir = Path(model_dir)

        def build(card: str, filename: str, sha, cfg_type, factory):
            ckpt = restricted_torch_load(model_dir / filename, sha, OMEGACONF_DATA_CLASSES)
            cfg = OmegaConf.to_container(load_local_model_config(card))
            cfg.pop("checkpoint", None)
            if "xp.cfg" in ckpt:
                xp = ckpt["xp.cfg"]
                xp = xp if isinstance(xp, dict) else OmegaConf.to_container(xp)
                cfg = {**xp, **cfg}
            conf = AudioSeal.parse_config(cfg, config_type=cfg_type, nbits=16)
            state = ckpt["best_state"]["model"] if "best_state" in ckpt else ckpt.get("model", ckpt)
            model = factory(conf)
            load_state_dict(model, state_dict=convert_state_dict_for_scriptable_model(state))
            return model.eval()

        self.generator = build(
            "audioseal_wm_16bits", "generator_base.pth", generator_sha256, AudioSealWMConfig, create_generator
        )
        self.detector = build(
            "audioseal_detector_16bits", "detector_base.pth", detector_sha256, AudioSealDetectorConfig, create_detector
        )

    @torch.inference_mode()
    def embed(self, audio: np.ndarray, sample_rate: int) -> np.ndarray:
        """Renvoie l'audio tatoué (même fréquence, même longueur)."""
        x16 = resample(np.asarray(audio, dtype=np.float32), sample_rate, SR)
        wm16 = self.generator.get_watermark(torch.from_numpy(x16)[None, None], sample_rate=SR)[0, 0].numpy()
        wm = resample(wm16, SR, sample_rate)[: len(audio)]
        wm = np.pad(wm, (0, len(audio) - len(wm))) if len(wm) < len(audio) else wm
        return np.clip(np.asarray(audio, dtype=np.float32) + wm, -1.0, 1.0).astype(np.float32)

    @torch.inference_mode()
    def detect(self, audio: np.ndarray, sample_rate: int) -> Detection:
        x16 = resample(np.asarray(audio, dtype=np.float32), sample_rate, SR)
        prob, _message = self.detector.detect_watermark(torch.from_numpy(x16)[None, None], sample_rate=SR)
        p = float(prob if not torch.is_tensor(prob) else prob.mean())
        return Detection(p, p >= self.THRESHOLD)
