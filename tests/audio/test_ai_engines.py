"""Moteurs IA sur les vrais modèles (marqueur ``models``) : la conversion est réelle et mesurée."""

import numpy as np
import pytest
import torch

from conftest import REPO, SR
from voxshift.voice_engine.base import StreamSettings
from voxshift.voice_engine.dsp_utils import resample

pytestmark = pytest.mark.models
M = REPO / "models/base"


def _f0(x):
    from voxshift.voice_engine.engines.rvc.pitch import RMVPEPitch

    r = RMVPEPitch(M / "rmvpe.pt")
    f = r.extract(resample(x, SR, 16000))
    return float(np.median(f[f > 0]))


def _stream(eng, x):
    from voxshift.voice_engine.base import render_offline

    return render_offline(eng, x)


@pytest.fixture(scope="module")
def male():
    from voxshift.audio.audio_io import read_wav

    x, _ = read_wav(REPO / "assets/samples/demo_voices_sp0307.wav", SR)
    return x


def test_hubert_shapes_and_determinism():
    from voxshift.voice_engine.engines.rvc.hubert import HubertContentEncoder

    h = HubertContentEncoder.from_dir(M / "hubert_base")
    wav = torch.randn(1, 16000) * 0.1
    a, b = h.extract(wav), h.extract(wav)
    assert a.shape == (1, 49, 768) and torch.equal(a, b)
    assert h.extract(wav, "v1").shape[-1] == 256


def test_llvc_converts_male_to_female_in_realtime(male):
    import time

    from voxshift.voice_engine.engines.llvc.engine import LLVCEngine

    torch.set_num_threads(3)
    eng = LLVCEngine(StreamSettings(SR, 80), M / "llvc/G_500000.pth")
    eng.warmup()
    n = eng.block_frames
    ts = []
    outs = []
    for i in range(0, len(male) - n, n):
        t0 = time.perf_counter()
        outs.append(eng.process(male[i : i + n]))
        ts.append(time.perf_counter() - t0)
    y = np.concatenate(outs)
    assert np.isfinite(y).all() and np.sqrt(np.mean(y**2)) > 0.02
    f_in, f_out = _f0(male), _f0(y)
    assert f_in < 170 and f_out > 200, (f_in, f_out)  # voix grave → voix féminine (mesuré par RMVPE)
    assert np.percentile(ts, 95) < n / SR  # temps réel tenu (p95 < durée d'un bloc)


@pytest.mark.slow
def test_rvc_finetuned_voice_follows_target_pitch(male):
    from voxshift.voice_engine.engines.rvc.engine import RVCEngine, RVCModelPaths

    torch.set_num_threads(3)
    eng = RVCEngine(
        StreamSettings(SR, 500, 50, 500),
        RVCModelPaths(M / "rvc_voices/f_8312_32k-325.pth", M / "hubert_base", M / "rmvpe.pt"),
    )
    eng.configure({"pitch_mode": "target", "target_f0_hz": 220.0, "user_f0_hz": 140.0})
    y = _stream(eng, male[: 3 * SR])
    assert np.isfinite(y).all() and np.sqrt(np.mean(y**2)) > 0.02
    f_out = _f0(y)
    assert abs(f_out - 220.0) / 220.0 < 0.15, f_out
    # l'enveloppe d'intensité (rythme, accents) suit celle de l'entrée
    from voxshift.voice_engine.dsp_utils import frame_rms

    a, b = frame_rms(male[: 3 * SR], 960, 480), frame_rms(y, 960, 480)
    m = min(len(a), len(b))
    assert np.corrcoef(a[:m], b[:m])[0, 1] > 0.6


def test_rvc_speaker_embeddings_change_timbre(male):
    from voxshift.voice_engine.engines.rvc.engine import RVCEngine, RVCModelPaths

    torch.set_num_threads(3)
    eng = RVCEngine(
        StreamSettings(SR, 1000, 50, 300),
        RVCModelPaths(M / "pretrained_v2/f0G32k.pth", M / "hubert_base", M / "rmvpe.pt"),
    )
    cents = {}
    for sid in (28, 84):
        eng.reset()
        eng.configure(
            {"speaker_id": sid, "pitch_mode": "target", "target_f0_hz": 120, "user_f0_hz": 139, "f0_method": "yin"}
        )
        y = _stream(eng, male[: int(2.5 * SR)])
        s = np.abs(np.fft.rfft(y))
        f = np.fft.rfftfreq(len(y), 1 / SR)
        b = (f > 300) & (f < 5000)
        cents[sid] = float((s[b] * f[b]).sum() / s[b].sum())
    assert cents[84] > cents[28] * 1.1  # timbres réellement différents
