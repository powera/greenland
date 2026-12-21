"""LPC formant estimation and waveform periodicity."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

import librosa
import numpy as np
from scipy.signal import lfilter

from audiotools.phonetics.segment_types import FRAME_MS, HOP_MS
from audiotools.phonetics.spectral import autocorrelation, resample

LPC_SR = 10000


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


def fit_lpc(frame: np.ndarray, sr: int, target_sr: int) -> Optional[Tuple[np.ndarray, int]]:
    """LPC coefficients of one frame and the sample rate they describe.

    Downsamples to target_sr before LPC so formants up to target_sr/2
    dominate the pole budget. Standard Praat/ESPS practice: at higher sample
    rates LPC spends poles on high-frequency detail and misses F1. Order is
    2 + kHz (12 at 10 kHz). Praat's order 10 scored lower on the calibration
    clips; the bandwidth filter in _lpc_formants discards the spare poles.

    None when the frame is too short or the fit fails.
    """
    if len(frame) < 64:
        return None
    work_sr = min(sr, target_sr)
    x = resample(frame, sr, work_sr) if sr > work_sr else frame.astype(np.float64)
    order = 2 + work_sr // 1000
    if len(x) < order + 2:
        return None
    # Pre-emphasis flattens the spectral tilt.
    x = lfilter([1.0, -0.97], [1.0], (x - x.mean()) * np.hanning(len(x)))
    try:
        return librosa.lpc(x, order=order), work_sr
    except (FloatingPointError, librosa.ParameterError):
        return None


def _lpc_formants(frame: np.ndarray, sr: int, target_sr: int = LPC_SR) -> FormantEstimate:
    """Estimate F1, F2, F3 from LPC roots, plus bandwidths and envelope amps.

    See fit_lpc for the analysis rate. Returns zeros if estimation fails.
    """
    null = FormantEstimate(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    fit = fit_lpc(frame, sr, target_sr)
    if fit is None:
        return null
    a, work_sr = fit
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


# Vowel formant ceilings follow Praat's defaults: 5000 Hz for men and
# 5500 Hz for women (shorter vocal tract, higher formants). On 1,058 eval
# clips either value used for every voice scored worse than this pair.
TRACK_CEILING_HZ = {"male": 5000, "female": 5500}

# Median vowel F0 below this selects the male vowel templates and ceiling.
# The served voices fall in two groups, with medians of 99-109 Hz and
# 150-184 Hz. The earlier cutoff of 165 Hz ran through the second group, so
# one speaker's clips were split between the two template sets.
MALE_F0_CEILING_HZ = 140.0


def voice_type(base_f0: float) -> str:
    """ "male" or "female" vowel space for a clip, from its median vowel F0.

    The only place this is decided. Measurements taken before the vowels are
    known (coarse labels, onset and transition cues) use LPC_SR for every
    voice, and their thresholds were set that way. A clip with no measured
    pitch counts as "female".
    """
    return "male" if 0 < base_f0 < MALE_F0_CEILING_HZ else "female"


def _formant_track(seg: np.ndarray, sr: int, ceiling_hz: int = LPC_SR // 2) -> np.ndarray:
    """Per-frame (F1, F2, F3) over a segment, on FRAME_MS frames every HOP_MS.

    Rows with no usable F1/F2 are NaN; F3 is 0 where LPC found no third
    formant. The segment is resampled once to twice the formant ceiling,
    then each frame gets its own LPC fit.
    """
    work_sr = min(sr, 2 * ceiling_hz)
    x = resample(seg, sr, work_sr) if sr > work_sr else seg.astype(np.float64)
    n = int(round(FRAME_MS * work_sr / 1000))
    hop = int(round(HOP_MS * work_sr / 1000))
    rows: List[Tuple[float, float, float]] = []
    for start in range(0, max(1, len(x) - n + 1), hop):
        fe = _lpc_formants(x[start : start + n], work_sr, target_sr=work_sr)
        if fe.f1 > 0 and fe.f2 > 0:
            rows.append((fe.f1, fe.f2, fe.f3))
        else:
            rows.append((np.nan, np.nan, np.nan))
    return np.array(rows, dtype=float).reshape(-1, 3)


def _track_point(
    track: np.ndarray, frac: float, half_width: float = 0.1
) -> Tuple[float, float, float]:
    """Median (F1, F2, F3) of the frames within +/- half_width of frac.

    Falls back to the whole track when no frame there has F1 and F2, and
    returns zeros when none does. F3 is the median of the frames that have
    one, or 0.
    """
    measured = ~np.isnan(track[:, :2]).any(axis=1)
    centers = (np.arange(len(track)) + 0.5) / max(1, len(track))
    near = measured & (np.abs(centers - frac) <= half_width)
    sel = track[near if near.any() else measured]
    if len(sel) == 0:
        return 0.0, 0.0, 0.0
    thirds = sel[sel[:, 2] > 0, 2]
    return (
        float(np.median(sel[:, 0])),
        float(np.median(sel[:, 1])),
        float(np.median(thirds)) if len(thirds) else 0.0,
    )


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
    acf = autocorrelation(seg.astype(np.float64))
    if acf is None:
        return 0.0, 0.0

    lag_min = max(2, int(round(sr / 500.0)))
    lag_max = min(len(acf) - 2, int(round(sr / 60.0)))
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
