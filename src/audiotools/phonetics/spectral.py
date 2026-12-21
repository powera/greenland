"""Signal measurements shared by the segmenter: spectra, band levels, autocorrelation.

These return measurements only. Thresholds and phonetic decisions stay with
the modules that make them.
"""

from __future__ import annotations

from typing import Optional, Sequence, Tuple

import librosa
import numpy as np
from scipy.signal import butter, sosfiltfilt

# Release detection compares a high band (burst and frication noise) with a
# low band (voicing and F1).
ATTACK_HIGH_HZ = 2500
ATTACK_LOW_HZ = 1000


def resample(samples: np.ndarray, orig_sr: int, target_sr: int) -> np.ndarray:
    """Double-precision copy of samples at target_sr."""
    return np.asarray(
        librosa.resample(samples.astype(np.float64), orig_sr=orig_sr, target_sr=target_sr)
    )


def power_spectra(frames: np.ndarray, fft_size: Optional[int] = None) -> np.ndarray:
    """Hann-windowed power spectrum along the last axis (one frame or a stack)."""
    tapered = frames * np.hanning(frames.shape[-1])
    return np.asarray(np.abs(np.fft.rfft(tapered, n=fft_size)) ** 2)


def band_levels(samples: np.ndarray, sr: int, edges: Sequence[float]) -> list[float]:
    """Energy per band in dB relative to the window's total energy.

    Empty when the window is too short to measure.
    """
    if len(samples) < 32:
        return []
    spectrum = power_spectra(samples)
    freqs = np.fft.rfftfreq(len(samples), 1 / sr)
    total = spectrum.sum() + 1e-20
    return [
        float(10 * np.log10(spectrum[(freqs >= lo) & (freqs < hi)].sum() / total + 1e-20))
        for lo, hi in zip(edges[:-1], edges[1:])
    ]


def autocorrelation(frame: np.ndarray) -> Optional[np.ndarray]:
    """Autocorrelation of the mean-removed frame, scaled to 1 at lag 0.

    None for a frame with no energy. Longer lags overlap fewer samples and
    are not compensated, so peaks shrink with lag.
    """
    centered = frame - frame.mean()
    size = 1 << (2 * len(centered) - 1).bit_length()
    spectrum = np.fft.rfft(centered, n=size)
    correlation = np.fft.irfft(np.abs(spectrum) ** 2)[: len(centered)]
    if correlation[0] <= 0:
        return None
    return np.asarray(correlation / correlation[0])


def envelope_db(samples: np.ndarray, sr: int) -> np.ndarray:
    """Energy in 3 ms windows every 1 ms, in dB."""
    hop, win = max(1, sr // 1000), max(1, 3 * sr // 1000)
    if len(samples) <= win:
        return np.zeros(0)
    energy = np.convolve(samples**2, np.ones(win) / win, mode="valid")[::hop]
    return np.asarray(10 * np.log10(energy + 1e-14))


def attack_envelopes_db(samples: np.ndarray, sr: int) -> Tuple[np.ndarray, np.ndarray]:
    """1 ms envelopes of the high and low attack bands, as (high, low)."""
    high_pass = butter(4, ATTACK_HIGH_HZ, "high", fs=sr, output="sos")
    low_pass = butter(4, ATTACK_LOW_HZ, "low", fs=sr, output="sos")
    return (
        envelope_db(sosfiltfilt(high_pass, samples), sr),
        envelope_db(sosfiltfilt(low_pass, samples), sr),
    )
