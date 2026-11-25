"""Lecture/écriture WAV (bibliothèque standard ``wave``) avec conversion float32 mono."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

from voxshift.voice_engine.dsp_utils import resample


def _read_riff_float(path: Path) -> tuple[np.ndarray, int, int]:
    """WAV IEEE float (format 3), non géré par le module ``wave``."""
    data = Path(path).read_bytes()
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("fichier WAV invalide")
    pos, fmt, sr, ch, bits, pcm = 12, None, 0, 1, 32, None
    while pos + 8 <= len(data):
        cid, size = data[pos : pos + 4], int.from_bytes(data[pos + 4 : pos + 8], "little")
        body = data[pos + 8 : pos + 8 + size]
        if cid == b"fmt ":
            fmt = int.from_bytes(body[0:2], "little")
            ch = int.from_bytes(body[2:4], "little")
            sr = int.from_bytes(body[4:8], "little")
            bits = int.from_bytes(body[14:16], "little")
            if fmt == 0xFFFE and len(body) >= 26:  # WAVE_FORMAT_EXTENSIBLE
                fmt = int.from_bytes(body[24:26], "little")
        elif cid == b"data":
            pcm = body
        pos += 8 + size + (size & 1)
    if fmt != 3 or pcm is None:
        raise ValueError("format WAV non pris en charge")
    x = np.frombuffer(pcm, dtype="<f4" if bits == 32 else "<f8").astype(np.float32)
    return x, sr, ch


def read_wav(path: Path, target_sr: int | None = 48000) -> tuple[np.ndarray, int]:
    try:
        with wave.open(str(path), "rb") as w:
            sr = w.getframerate()
            ch = w.getnchannels()
            width = w.getsampwidth()
            raw = w.readframes(w.getnframes())
    except wave.Error:
        x, sr, ch = _read_riff_float(Path(path))
        if ch > 1:
            x = x.reshape(-1, ch).mean(axis=1)
        if target_sr and sr != target_sr:
            x = resample(x, sr, target_sr)
            sr = target_sr
        return x.astype(np.float32), sr
    if width == 2:
        x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        v = b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16)
        v = np.where(v >= 1 << 23, v - (1 << 24), v)
        x = v.astype(np.float32) / float(1 << 23)
    elif width == 4:
        x = np.frombuffer(raw, dtype="<i4").astype(np.float32) / float(1 << 31)
    elif width == 1:
        x = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        raise ValueError(f"Largeur d'échantillon non prise en charge : {width}")
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if target_sr and sr != target_sr:
        x = resample(x, sr, target_sr)
        sr = target_sr
    return x.astype(np.float32), sr


def write_wav(path: Path, audio: np.ndarray, sr: int) -> None:
    x = np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0)
    pcm = (x * 32767.0).astype("<i2")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(sr))
        w.writeframes(pcm.tobytes())


def export_audio(path: Path, audio: np.ndarray, sr: int) -> Path:
    """WAV directement ; .ogg/.opus (Opus, idéal pour WhatsApp), .mp3, .m4a via ffmpeg."""
    import shutil
    import subprocess
    import tempfile

    path = Path(path)
    if path.suffix.lower() == ".wav":
        write_wav(path, audio, sr)
        return path
    ff = shutil.which("ffmpeg")
    if not ff:
        raise ValueError("ffmpeg est nécessaire pour ce format (sudo apt install ffmpeg) ; choisissez .wav")
    codec = {
        ".ogg": ["-c:a", "libopus", "-b:a", "48k"],
        ".opus": ["-c:a", "libopus", "-b:a", "48k"],
        ".mp3": ["-c:a", "libmp3lame", "-q:a", "3"],
        ".m4a": ["-c:a", "aac", "-b:a", "96k"],
    }.get(path.suffix.lower())
    if codec is None:
        raise ValueError(f"Format non pris en charge : {path.suffix}")
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / "a.wav"
        write_wav(tmp, audio, sr)
        subprocess.run([ff, "-y", "-loglevel", "error", "-i", str(tmp), *codec, str(path)], check=True, timeout=120)
    return path
