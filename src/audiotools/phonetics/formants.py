"""LPC formant estimation and waveform periodicity."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

import librosa
import numpy as np
from scipy.signal import lfilter

from audiotools.phonetics.segment_types import FRAME_MS, HOP_MS


@dataclass
class FormantEstimate:
    """LPC formant estimate with frequency, bandwidth, and relative amplitude."""

    f1: float
    f2: float
    f3: float
    bw1: float  # Hz — narrower = more formant-like
    bw2: float
    bw3: float
    # Amplitudes of the LPC envelope at each formant frequency, normalized
    # to the envelope's max. If F2's relative amplitude is very low, the
    # spectrum has an antiformant (zero) near F2 — classic nasal signature.
    amp1: float
    amp2: float
    amp3: float


def _lpc_formants(
    frame: np.ndarray,
    sr: int,
    order: Optional[int] = None,
    target_sr: int = 10000,
) -> FormantEstimate:
    """Estimate F1, F2, F3 from LPC roots, plus bandwidths and envelope amps.

    Downsamples to target_sr (default ~10 kHz) before LPC so formants up to
    target_sr/2 dominate the pole budget. Standard Praat/ESPS practice: at
    higher sample rates LPC spends poles on high-frequency detail and misses
    F1. Order defaults to 2 + target_sr/1000 (~12 for a 10 kHz target).

    Returns zeros if estimation fails.
    """
    null = FormantEstimate(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    if len(frame) < 64:
        return null

    if sr > target_sr:
        x = librosa.resample(frame.astype(np.float64), orig_sr=sr, target_sr=target_sr)
        work_sr = target_sr
    else:
        x = frame.astype(np.float64)
        work_sr = sr

    if order is None:
        order = 2 + work_sr // 1000

    if len(x) < order + 2:
        return null
    x = x - x.mean()
    x = x * np.hanning(len(x))
    # Pre-emphasis to flatten the spectral tilt.
    x = lfilter([1.0, -0.97], [1.0], x)
    try:
        a = librosa.lpc(x, order=order)
    except Exception:
        return null
    roots = np.roots(a)
    roots = roots[np.imag(roots) > 0]
    if len(roots) == 0:
        return null
    angles = np.arctan2(np.imag(roots), np.real(roots))
    # Pole radius r = exp(-pi * B / fs), so B = -(fs / pi) * ln(r).
    bandwidth = -(work_sr / np.pi) * np.log(np.abs(roots) + 1e-12)
    freqs = angles * (work_sr / (2 * np.pi))
    # Keep plausible formant candidates: above F0 range, below Nyquist edge,
    # reasonably narrow bandwidth. Bandwidth cutoff is generous -- F1 in
    # low/back vowels and F1 under nasalization can run 300-500 Hz wide.
    keep = (freqs > 90) & (freqs < work_sr / 2 - 200) & (bandwidth < 800)
    freqs = freqs[keep]
    bws = bandwidth[keep]
    order_idx = np.argsort(freqs)
    freqs = freqs[order_idx]
    bws = bws[order_idx]

    # Evaluate the LPC envelope at a frequency grid so we can read off
    # each formant's amplitude relative to the envelope max.
    n_grid = 512
    w = np.linspace(0, np.pi, n_grid, endpoint=False)
    # H(w) = 1 / A(e^{jw})
    denom = np.polyval(a, np.exp(-1j * w))
    env = 1.0 / (np.abs(denom) + 1e-12)
    env_norm = env / (env.max() + 1e-12)

    def env_amp(fhz: float) -> float:
        if fhz <= 0 or fhz >= work_sr / 2:
            return 0.0
        idx = int(round((fhz / (work_sr / 2)) * n_grid))
        idx = max(0, min(n_grid - 1, idx))
        return float(env_norm[idx])

    f1 = float(freqs[0]) if len(freqs) > 0 else 0.0
    f2 = float(freqs[1]) if len(freqs) > 1 else 0.0
    f3 = float(freqs[2]) if len(freqs) > 2 else 0.0
    bw1 = float(bws[0]) if len(bws) > 0 else 0.0
    bw2 = float(bws[1]) if len(bws) > 1 else 0.0
    bw3 = float(bws[2]) if len(bws) > 2 else 0.0
    return FormantEstimate(
        f1=f1,
        f2=f2,
        f3=f3,
        bw1=bw1,
        bw2=bw2,
        bw3=bw3,
        amp1=env_amp(f1),
        amp2=env_amp(f2),
        amp3=env_amp(f3),
    )


LPC_SR = 10000


# Vowel formant ceilings follow Praat's defaults: 5000 Hz for men and
# 5500 Hz for women (shorter vocal tract, higher formants). Order stays at
# the 2 + kHz rule (13 at 11 kHz): Praat's order 10 scored lower here, with
# the bandwidth filter in _lpc_formants discarding the spare poles.
# On 120 served Spanish clips the female ceiling moved maria 94 -> 103/147.
TRACK_LPC_ORDER: Optional[int] = None
TRACK_CEILING_HZ = {"male": 5000, "female": 5500}


def _formant_track(
    seg: np.ndarray,
    sr: int,
    ceiling_hz: int = LPC_SR // 2,
    order: Optional[int] = None,
) -> np.ndarray:
    """Per-frame (F1, F2, F3) over a segment, on FRAME_MS frames every HOP_MS.

    Rows with no usable F1/F2 are NaN; F3 is 0 where LPC found no third
    formant. The segment is resampled once to twice the formant ceiling,
    then each frame gets its own LPC fit.
    """
    work_sr = min(sr, 2 * ceiling_hz)
    if sr > work_sr:
        x = librosa.resample(seg.astype(np.float64), orig_sr=sr, target_sr=work_sr)
    else:
        x = seg.astype(np.float64)
    n = int(round(FRAME_MS * work_sr / 1000))
    hop = int(round(HOP_MS * work_sr / 1000))
    rows: List[Tuple[float, float, float]] = []
    for start in range(0, max(1, len(x) - n + 1), hop):
        fe = _lpc_formants(x[start : start + n], work_sr, order=order, target_sr=work_sr)
        if fe.f1 > 0 and fe.f2 > 0:
            rows.append((fe.f1, fe.f2, fe.f3))
        else:
            rows.append((np.nan, np.nan, np.nan))
    return np.array(rows, dtype=float).reshape(-1, 3)


def _track_point(track: np.ndarray, frac: float, half_width: float = 0.1) -> Tuple[float, float]:
    """Median (F1, F2) of the frames within +/- half_width of frac."""
    n = len(track)
    if n == 0:
        return 0.0, 0.0
    track = track[:, :2]
    centers = (np.arange(n) + 0.5) / n
    sel = track[np.abs(centers - frac) <= half_width]
    sel = sel[~np.isnan(sel).any(axis=1)]
    if len(sel) == 0:
        sel = track[~np.isnan(track).any(axis=1)]
    if len(sel) == 0:
        return 0.0, 0.0
    return float(np.median(sel[:, 0])), float(np.median(sel[:, 1]))


def _acf_periodicity(seg: np.ndarray, sr: int) -> Tuple[float, float]:
    """Measure waveform self-similarity at its dominant period.

    Returns (peak_height, period_hz):
      * peak_height: ACF(lag) / ACF(0) at the strongest peak inside the
        f0 search window [60, 500] Hz. 0 = no periodicity, 1 = perfect.
      * period_hz: sr / lag of that peak, or 0 if no peak found.

    A nasal murmur concentrates energy in 1-2 low harmonics, producing a
    near-sinusoidal waveform that autocorrelates strongly (h ~0.7+). A
    vowel spreads energy across many formants, producing a richer waveform
    that autocorrelates more weakly (h ~0.25-0.50). Voiced stop closures
    and some approximants pattern with nasals on this cue; for the leading
    /m/ vs. /u/ confusion this is the cleanest discriminator we have.

    Returns (0.0, 0.0) if estimation isn't feasible.
    """
    if len(seg) < sr // 50:
        return 0.0, 0.0
    x = seg.astype(np.float64)
    x = x - x.mean()
    if np.max(np.abs(x)) < 1e-8:
        return 0.0, 0.0

    n = len(x)
    n_fft = 1
    while n_fft < 2 * n:
        n_fft *= 2
    spec = np.fft.rfft(x, n=n_fft)
    acf_full = np.fft.irfft(spec * np.conj(spec), n=n_fft)[:n]
    if acf_full[0] <= 0:
        return 0.0, 0.0
    acf = acf_full / acf_full[0]

    lag_min = max(2, int(round(sr / 500.0)))
    lag_max = min(n - 2, int(round(sr / 60.0)))
    if lag_max <= lag_min:
        return 0.0, 0.0

    best_lag = 0
    best_h = -1.0
    for k in range(lag_min + 1, lag_max):
        if acf[k] > acf[k - 1] and acf[k] > acf[k + 1] and acf[k] > best_h:
            best_h = float(acf[k])
            best_lag = k
    if best_lag == 0 or best_h <= 0:
        return 0.0, 0.0
    return best_h, float(sr / best_lag)
