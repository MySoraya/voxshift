"""Spectrogramme linéaire identique à openvoice.mel_processing.spectrogram_torch (sans librosa)."""

import torch

_windows: dict[str, torch.Tensor] = {}


def spectrogram(y: torch.Tensor, n_fft: int, hop: int, win: int) -> torch.Tensor:
    key = f"{win}_{y.dtype}_{y.device}"
    if key not in _windows:
        _windows[key] = torch.hann_window(win).to(dtype=y.dtype, device=y.device)
    pad = int((n_fft - hop) / 2)
    y = torch.nn.functional.pad(y.unsqueeze(1), (pad, pad), mode="reflect").squeeze(1)
    spec = torch.stft(
        y,
        n_fft,
        hop_length=hop,
        win_length=win,
        window=_windows[key],
        center=False,
        pad_mode="reflect",
        normalized=False,
        onesided=True,
        return_complex=True,
    )
    return torch.sqrt(spec.real.pow(2) + spec.imag.pow(2) + 1e-6)
