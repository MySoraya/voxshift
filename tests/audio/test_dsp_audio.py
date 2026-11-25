"""Traitement audio : hauteur, formants, robot, raccords, ré-échantillonnage en flux, limiteur."""

import numpy as np
import pytest

from conftest import SR, harmonic_voice
from voxshift.voice_engine.base import StreamSettings
from voxshift.voice_engine.dsp_utils import StreamResampler, median_f0, resample, yin_f0
from voxshift.voice_engine.engines.dsp import DSPEngine, PassthroughEngine
from voxshift.voice_engine.postprocessing import Limiter, SolaCrossfader
from voxshift.voice_engine.preprocessing import HighPassFilter, NoiseGate


def f0_of(x: np.ndarray) -> float:
    return median_f0(yin_f0(resample(x, SR, 16000), 16000, 160))


def stream(engine, x):
    n = engine.block_frames
    x = np.concatenate([x, np.zeros((-len(x)) % n + n * 4, dtype=np.float32)])
    return np.concatenate([engine.process(x[i : i + n]) for i in range(0, len(x), n)])


@pytest.mark.parametrize("f0", [100.0, 150.0, 240.0])
def test_yin_accuracy(f0):
    assert abs(f0_of(harmonic_voice(f0, 1.0)) - f0) / f0 < 0.01


@pytest.mark.parametrize("semitones", [-5.0, 5.0, 12.0])
def test_dsp_pitch_shift_is_accurate(semitones):
    eng = DSPEngine(StreamSettings(SR, 40))
    eng.configure({"semitones": semitones, "formant_shift": 0.0})
    y = stream(eng, harmonic_voice(140.0, 2.0))
    expected = 140.0 * 2 ** (semitones / 12)
    assert abs(f0_of(y[SR // 2 :]) - expected) / expected < 0.04


def test_dsp_target_mode_uses_calibration():
    eng = DSPEngine(StreamSettings(SR, 40))
    eng.configure({"pitch_mode": "target", "target_f0_hz": 210.0, "user_f0_hz": 120.0})
    y = stream(eng, harmonic_voice(120.0, 2.0))
    assert abs(f0_of(y[SR // 2 :]) - 210.0) / 210.0 < 0.04


def _centroid_8k(y):
    s = np.abs(np.fft.rfft(y))
    f = np.fft.rfftfreq(len(y), 1 / SR)
    b = f < 8000
    return float((s[b] * f[b]).sum() / s[b].sum())


def test_dsp_formant_shift_keeps_pitch_and_moves_spectrum():
    x = harmonic_voice(150.0, 2.0)
    base = DSPEngine(StreamSettings(SR, 40))
    up = DSPEngine(StreamSettings(SR, 40))
    up.configure({"formant_shift": 4.0})
    yb, yu = stream(base, x), stream(up, x)
    assert abs(f0_of(yu[SR // 2 :]) - 150.0) < 6.0
    assert _centroid_8k(yu[SR // 2 :]) > _centroid_8k(yb[SR // 2 :]) * 1.1


def test_dsp_formants_on_real_speech(speech):
    res = {}
    for fs in (-4.0, 0.0, 4.0):
        e = DSPEngine(StreamSettings(SR, 40))
        e.configure({"formant_shift": fs})
        y = stream(e, speech)
        res[fs] = (_centroid_8k(y), f0_of(y))
    assert res[-4.0][0] < res[0.0][0] < res[4.0][0]
    assert abs(res[4.0][1] - res[0.0][1]) / res[0.0][1] < 0.05  # hauteur inchangée


def test_dsp_robot_has_constant_pitch():
    eng = DSPEngine(StreamSettings(SR, 40))
    eng.configure({"robot": True})
    y = stream(eng, harmonic_voice(140.0, 2.0, vibrato=0.08))
    f0 = yin_f0(resample(y[SR // 2 :], SR, 16000), 16000, 160)
    v = f0[f0 > 0]
    assert v.size > 50 and np.std(v) / np.mean(v) < 0.03  # hauteur quasi constante malgré le vibrato d'entrée


def test_dsp_output_length_latency_and_continuity():
    eng = DSPEngine(StreamSettings(SR, 40))
    x = harmonic_voice(140.0, 1.0)
    y = stream(eng, x)
    assert len(y) >= len(x)
    assert np.isfinite(y).all() and np.max(np.abs(y)) < 1.5
    d = round(eng.algorithmic_latency_s * SR) - eng.block_frames
    assert d == eng.n_fft
    # pas de saut brutal aux frontières de blocs (la dérivée reste bornée)
    assert np.max(np.abs(np.diff(y[d + 4800 : d + SR - 4800]))) < 0.2


def test_passthrough_identity():
    eng = PassthroughEngine(StreamSettings(SR, 20))
    x = harmonic_voice(140.0, 0.2)[: eng.block_frames]
    np.testing.assert_array_equal(eng.process(x), x)


def test_sola_crossfade_is_continuous():
    sola = SolaCrossfader(1920, 480)
    t = np.arange(SR) / SR
    sig = np.sin(2 * np.pi * 220 * t).astype(np.float32)
    out = []
    b = 4800
    for k in range(0, SR - b - 2400, b):
        out.append(sola.process(sig[k : k + b + 1920 + 480], b))
    y = np.concatenate(out)
    assert np.max(np.abs(np.diff(y[b:]))) < 0.06  # sinus 220 Hz : pente max ≈ 0,029


def test_stream_resampler_has_no_block_artifacts():
    x = harmonic_voice(180.0, 1.0)
    down, up = StreamResampler(3, "down"), StreamResampler(3, "up")
    blocks = [up.process(down.process(x[i : i + 1000])) for i in range(0, len(x), 1000)]
    y = np.concatenate(blocks)
    d = 2 * down.delay_high_rate
    err = y[d + 2000 : len(x) - 2000] - x[2000 : len(x) - 2000 - d]
    assert np.sqrt(np.mean(err**2)) < 0.05 * np.sqrt(np.mean(x**2)) + 0.01


def test_limiter_never_exceeds_ceiling():
    lim = Limiter(SR, -1.0)
    x = (np.random.default_rng(0).standard_normal(SR) * 2).astype(np.float32)
    y = np.concatenate([lim.process(x[i : i + 960]) for i in range(0, SR, 960)])
    assert np.max(np.abs(y)) <= 10 ** (-1 / 20) + 1e-6


def test_noise_gate_and_highpass():
    gate = NoiseGate(SR, -40.0)
    quiet = (np.random.default_rng(1).standard_normal(SR // 2) * 0.001).astype(np.float32)
    assert np.max(np.abs(gate.process(quiet)[4800:])) < 1e-6
    loud = harmonic_voice(150.0, 0.5)
    assert np.sqrt(np.mean(gate.process(loud)[4800:] ** 2)) > 0.05
    hpf = HighPassFilter(SR, 70.0)
    dc = np.ones(SR, dtype=np.float32) * 0.5
    assert abs(float(np.mean(hpf.process(dc)[SR // 2 :]))) < 1e-3


def test_denoiser_reduces_background_noise_and_keeps_voice(speech):
    from voxshift.voice_engine.preprocessing import SpectralDenoiser

    rng = np.random.default_rng(0)
    sig = np.concatenate([np.zeros(SR * 2, dtype=np.float32), speech])
    noise = (rng.standard_normal(len(sig)) * 0.02).astype(np.float32)
    d = SpectralDenoiser(SR, 0.5)
    n = 3840
    noisy = sig + noise
    y = np.concatenate([d.process(noisy[i : i + n]) for i in range(0, len(noisy) - n + 1, n)])[d.latency_frames :]
    db = lambda a: 20 * np.log10(np.sqrt(np.mean(a**2)) + 1e-12)
    assert db(y[SR : 2 * SR]) < db(noisy[SR : 2 * SR]) - 8.0  # bruit seul : au moins −8 dB
    seg = slice(2 * SR, min(len(y), len(sig)))
    assert abs(db(y[seg]) - db(sig[seg])) < 1.5  # la voix garde son niveau
