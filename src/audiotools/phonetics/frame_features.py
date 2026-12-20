"""Per-frame STFT features, boundary detection and segment statistics."""

from __future__ import annotations

from typing import List, Tuple

import librosa
import numpy as np
from scipy.signal import find_peaks

from audiotools.phonetics.formants import LPC_SR, _lpc_formants
from audiotools.phonetics.segment_types import (
    FRAME_MS,
    HIGH_BAND,
    HOP_MS,
    LOW_BAND,
    MID_BAND,
    N_FFT,
    BoundaryCandidate,
    FrameFeatures,
)

# ---------- step 1 & 2: STFT + per-frame features ----------


def _band_energy(mag: np.ndarray, freqs: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Return per-frame energy in [lo, hi], normalized by total energy."""
    band = (freqs >= lo) & (freqs < hi)
    band_e = (mag[band] ** 2).sum(axis=0)
    total_e = (mag**2).sum(axis=0) + 1e-12
    return np.asarray(band_e / total_e)


def _safe_ratio(num: np.ndarray, den: np.ndarray) -> np.ndarray:
    return np.asarray(num / (den + 1e-12))


def _spectral_shape_features(
    mag: np.ndarray, freqs: np.ndarray
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Per-frame spectral slope, rolloff(85/95), skewness, kurtosis."""
    power = mag**2 + 1e-18
    n = mag.shape[1]
    log_power = np.log(power)
    mean_log = np.mean(log_power, axis=0, keepdims=True)
    mean_f = float(np.mean(freqs))
    var_f = float(np.var(freqs) + 1e-12)
    slope = np.sum((freqs[:, None] - mean_f) * (log_power - mean_log), axis=0) / var_f

    csum = np.cumsum(power, axis=0)
    total = csum[-1, :]
    r85 = np.zeros(n)
    r95 = np.zeros(n)
    target85 = 0.85 * total
    target95 = 0.95 * total
    for i in range(n):
        idx85 = min(len(freqs) - 1, int(np.searchsorted(csum[:, i], target85[i])))
        idx95 = min(len(freqs) - 1, int(np.searchsorted(csum[:, i], target95[i])))
        r85[i] = freqs[idx85]
        r95[i] = freqs[idx95]

    p = power / (np.sum(power, axis=0, keepdims=True) + 1e-18)
    mu = np.sum(freqs[:, None] * p, axis=0)
    sigma = np.sqrt(np.sum(((freqs[:, None] - mu[None, :]) ** 2) * p, axis=0) + 1e-18)
    z = (freqs[:, None] - mu[None, :]) / sigma[None, :]
    skew = np.sum((z**3) * p, axis=0)
    kurt = np.sum((z**4) * p, axis=0) - 3.0
    return slope, r85, r95, skew, kurt


ACF_VOICING_THRESHOLD = 0.3


def _autocorr_pitch(
    frame: np.ndarray, sr: int, fmin: float = 60.0, fmax: float = 400.0
) -> Tuple[float, float]:
    """Autocorrelation periodicity of one analysis frame.

    Returns (peak, f0_hz): the normalized autocorrelation peak in the
    plausible F0 lag range, and the F0 that lag implies. No taper window:
    a Hann window roughly halves the peak one pitch period out in a 25 ms
    frame, which once made this helper call nearly every frame unvoiced.
    On the calibration clips voiced vowels peak at ~0.4-0.5 and /s/ at
    ~0.13; ACF_VOICING_THRESHOLD sits between them.
    """
    if len(frame) < 64:
        return 0.0, 0.0
    x = frame - frame.mean()
    # Full autocorrelation via FFT.
    n = 1 << (2 * len(x) - 1).bit_length()
    X = np.fft.rfft(x, n=n)
    ac = np.fft.irfft(np.abs(X) ** 2)[: len(x)]
    ac0 = ac[0]
    if ac0 <= 0:
        return 0.0, 0.0
    ac = ac / ac0
    lag_min = max(2, int(sr / fmax))
    lag_max = min(len(ac) - 1, int(sr / fmin))
    if lag_max <= lag_min:
        return 0.0, 0.0
    peak_lag = int(np.argmax(ac[lag_min:lag_max])) + lag_min
    return float(ac[peak_lag]), float(sr / peak_lag)


def compute_frame_features(y: np.ndarray, sr: int) -> List[FrameFeatures]:
    frame_len = int(round(FRAME_MS * sr / 1000))
    hop_len = int(round(HOP_MS * sr / 1000))

    # Magnitude STFT — used for spectral features.
    S = np.abs(
        librosa.stft(y, n_fft=N_FFT, win_length=frame_len, hop_length=hop_len, window="hann")
    )
    freqs = librosa.fft_frequencies(sr=sr, n_fft=N_FFT)

    low_e = _band_energy(S, freqs, *LOW_BAND)
    mid_e = _band_energy(S, freqs, *MID_BAND)
    high_e = _band_energy(S, freqs, *HIGH_BAND)
    e_2_4k = _band_energy(S, freqs, 2000, 4000)
    e_4_8k = _band_energy(S, freqs, 4000, 8000)
    e_8k_plus = _band_energy(S, freqs, 8000, sr / 2 + 1)
    centroid = librosa.feature.spectral_centroid(S=S, sr=sr)[0]
    flatness = librosa.feature.spectral_flatness(S=S)[0]
    spec_slope, rolloff85, rolloff95, spec_skew, spec_kurt = _spectral_shape_features(S, freqs)
    rms = librosa.feature.rms(S=S, frame_length=N_FFT, hop_length=hop_len)[0]
    rms_db = librosa.amplitude_to_db(rms, ref=np.max)
    zcr = librosa.feature.zero_crossing_rate(
        y, frame_length=frame_len, hop_length=hop_len, center=True
    )[0]

    # Align ZCR length to STFT length just in case.
    n = S.shape[1]
    zcr = np.resize(zcr, n)

    # Pitch + voicing from librosa.pyin — the autocorrelation approach
    # we used before produced voiced_frac near 0 on real speech. pyin is
    # a probabilistic YIN variant and returns a per-frame voiced flag plus
    # an F0 estimate that is NaN when unvoiced.
    f0_pyin, voiced_flag, _ = librosa.pyin(
        y,
        fmin=55.0,
        fmax=450.0,
        sr=sr,
        frame_length=N_FFT,
        hop_length=hop_len,
    )
    # Pad/truncate to STFT length.
    if len(f0_pyin) < n:
        pad = n - len(f0_pyin)
        f0_pyin = np.concatenate([f0_pyin, np.full(pad, np.nan)])
        voiced_flag = np.concatenate([voiced_flag, np.zeros(pad, dtype=bool)])
    else:
        f0_pyin = f0_pyin[:n]
        voiced_flag = voiced_flag[:n]
    voiced = np.asarray(voiced_flag, dtype=bool)
    f0 = np.nan_to_num(f0_pyin, nan=0.0)
    # pyin misses whole vowels on the OpenAI TTS voices (voiced probability
    # ~0.01 on a clean /ɑ/), so fall back to a per-frame autocorrelation on
    # the same 25 ms frames. Frames are centered like the STFT's.
    half = frame_len // 2
    y_padded = np.pad(y, (half, half))
    for i in range(n):
        if voiced[i]:
            continue
        frame = y_padded[i * hop_len : i * hop_len + frame_len]
        peak, acf_f0 = _autocorr_pitch(frame, sr)
        if peak >= ACF_VOICING_THRESHOLD:
            voiced[i] = True
            f0[i] = acf_f0
    # Final gate: if pyin thinks a frame is voiced but RMS is at the noise
    # floor, override. Avoids ghost pitch on silence.
    noise_floor = float(np.percentile(rms_db, 5))
    voiced = voiced & (rms_db > noise_floor + 6.0)
    f0 = np.where(voiced, f0, 0.0)

    times = librosa.frames_to_time(np.arange(n), sr=sr, hop_length=hop_len)

    out: List[FrameFeatures] = []
    for i in range(n):
        out.append(
            FrameFeatures(
                t=float(times[i]),
                rms_db=float(rms_db[i]),
                voiced=bool(voiced[i]),
                f0_hz=float(f0[i]),
                low_e=float(low_e[i]),
                mid_e=float(mid_e[i]),
                high_e=float(high_e[i]),
                centroid=float(centroid[i]),
                flatness=float(flatness[i]),
                zcr=float(zcr[i]),
                spec_slope=float(spec_slope[i]),
                rolloff85=float(rolloff85[i]),
                rolloff95=float(rolloff95[i]),
                spec_skew=float(spec_skew[i]),
                spec_kurtosis=float(spec_kurt[i]),
                e_2_4k=float(e_2_4k[i]),
                e_4_8k=float(e_4_8k[i]),
                e_8k_plus=float(e_8k_plus[i]),
            )
        )
    return out


# Spectral flatness below this is phonation, not noise. Creaky voice (vocal
# fry) at word ends has irregular periods that both pitch trackers reject,
# but its spectrum keeps the vowel's harmonics and formants. On the Dec 2026
# English eval clips, creak and the breathy-creaky offsets before a closure
# sat at 0.001-0.006 (the vowels themselves at 0.0005-0.008), while word-
# initial /h/ sat at 0.015-0.22, aspiration at 0.012-0.27 and /s/ near 0.05.
CREAK_MAX_FLATNESS = 0.006


def _recover_creaky_voicing(frames: List[FrameFeatures], quiet_floor_db: float) -> int:
    """Mark tonal frames the pitch trackers missed as voiced; return how many.

    Without this, creak inside or at the end of a sonorant flips the voicing
    flag, which forces a boundary and leaves a "voiceless" piece that the
    classifier calls /h/ or a fricative. A frame is recovered only when it
    is above the quiet floor, tonal by flatness, and connected through other
    such frames to a frame that is already voiced. F0 stays 0: the period
    is not measurable, and F0 statistics only use frames with F0 > 0.
    """
    n = len(frames)
    candidate = [
        not f.voiced and f.rms_db >= quiet_floor_db and f.flatness < CREAK_MAX_FLATNESS
        for f in frames
    ]
    recovered = [False] * n
    for step in (1, -1):
        order = range(n) if step == 1 else range(n - 1, -1, -1)
        reachable = False
        for i in order:
            if frames[i].voiced:
                reachable = True
            elif candidate[i] and reachable:
                recovered[i] = True
            else:
                reachable = False
    for i, f in enumerate(frames):
        if recovered[i]:
            f.voiced = True
    return sum(recovered)


# ---------- step 3: segmentation by spectral novelty ----------


def _feature_matrix(frames: List[FrameFeatures]) -> np.ndarray:
    """Stack a scale-normalized feature matrix for novelty computation."""
    X = np.array(
        [
            [
                f.rms_db,
                f.low_e,
                f.mid_e,
                f.high_e,
                f.centroid,
                f.flatness,
                f.zcr,
                f.rolloff95,
                f.spec_slope,
                1.0 if f.voiced else 0.0,
            ]
            for f in frames
        ]
    )
    # Z-score each column so novelty isn't dominated by dB.
    mu = X.mean(axis=0)
    sd = X.std(axis=0) + 1e-9
    return np.asarray((X - mu) / sd)


def _novelty_curve(X: np.ndarray, smooth_frames: int = 3) -> np.ndarray:
    """Cosine distance between each frame and the next, smoothed."""
    # Smooth features first so micro-jitter doesn't create spurious peaks.
    kernel = np.ones(smooth_frames) / smooth_frames
    Xs = np.vstack([np.convolve(X[:, j], kernel, mode="same") for j in range(X.shape[1])]).T
    norms = np.linalg.norm(Xs, axis=1) + 1e-9
    cos = np.sum(Xs[:-1] * Xs[1:], axis=1) / (norms[:-1] * norms[1:])
    nov = 1.0 - cos
    return np.concatenate([[0.0], nov])


def find_boundaries(
    frames: List[FrameFeatures], quiet_floor_db: float, min_segment_ms: float = 30.0
) -> List[int]:
    """Return boundary indices after scoring candidate boundary strength.

    Each frame transition gets component scores:
      - novelty: cosine-distance novelty from feature vectors
      - rms_transition: normalized loudness jump across the transition
      - voicing_change: voiced<->unvoiced toggle (0/1)
    Then a weighted strength score is thresholded with adaptive constraints:
      - minimum segment duration (ms) varies with local rate/energy
      - minimum boundary strength varies with local rate/energy
    """
    if len(frames) < 2:
        return [0, len(frames)]

    X = _feature_matrix(frames)
    nov = _novelty_curve(X)

    # Component score preparation.
    rms = np.array([f.rms_db for f in frames])
    voiced = np.array([f.voiced for f in frames], dtype=np.int32)
    nov_n = nov / (np.percentile(nov, 95) + 1e-9)
    nov_n = np.clip(nov_n, 0.0, 1.5)
    drms = np.abs(np.diff(rms, prepend=rms[0]))
    rms_n = drms / (np.percentile(drms, 95) + 1e-9)
    rms_n = np.clip(rms_n, 0.0, 1.5)
    vchg = np.abs(np.diff(voiced, prepend=voiced[0])).astype(float)

    # Local context (rate + energy) to adapt constraints.
    energy_n = (rms - np.percentile(rms, 10)) / (
        np.percentile(rms, 90) - np.percentile(rms, 10) + 1e-9
    )
    energy_n = np.clip(energy_n, 0.0, 1.0)
    win = max(3, int(round(120.0 / HOP_MS)))
    kernel = np.ones(win, dtype=float) / win
    local_toggle_rate = np.convolve(vchg, kernel, mode="same")
    local_novelty_rate = np.convolve((nov_n > 0.55).astype(float), kernel, mode="same")
    local_rate = np.clip(0.6 * local_toggle_rate + 0.4 * local_novelty_rate, 0.0, 1.0)

    # Candidate scoring.
    candidates: List[BoundaryCandidate] = []
    for i in range(1, len(frames)):
        strength = 0.55 * float(nov_n[i]) + 0.25 * float(rms_n[i]) + 0.20 * float(vchg[i])
        candidates.append(
            BoundaryCandidate(
                idx=i,
                novelty=float(nov_n[i]),
                rms_transition=float(rms_n[i]),
                voicing_change=float(vchg[i]),
                strength=float(strength),
            )
        )

    boundaries = {0, len(frames)}

    # Always keep quiet-region transitions to preserve SIL/QUIET structure.
    is_quiet = rms < quiet_floor_db
    for i in range(1, len(frames)):
        if is_quiet[i] != is_quiet[i - 1]:
            boundaries.add(i)

    # Adaptive acceptance based on local speaking rate and energy.
    last_boundary = 0
    base_min_frames = max(1, int(round(min_segment_ms / HOP_MS)))
    base_strength = 0.32
    for c in candidates:
        lr = float(local_rate[c.idx])
        le = float(energy_n[c.idx])
        min_frames = int(
            np.clip(
                round(base_min_frames * (1.18 - 0.32 * lr) * (1.12 - 0.22 * le)),
                1,
                max(1, int(round(80.0 / HOP_MS))),
            )
        )
        min_strength = float(np.clip(base_strength * (1.10 - 0.30 * lr - 0.25 * le), 0.18, 0.50))

        must_keep = c.voicing_change > 0.5 and c.strength >= (min_strength * 0.80)
        strong_enough = c.strength >= min_strength
        long_enough = (c.idx - last_boundary) >= min_frames
        if (strong_enough and long_enough) or (must_keep and long_enough):
            boundaries.add(c.idx)
            last_boundary = c.idx

    return sorted(boundaries)


F1_JUMP_LOW_HZ = 350.0  # murmur / closure / glide side of a jump
F1_JUMP_RATIO = 1.6  # vowel-side F1 at least this multiple of the low side
F1_JUMP_SIDE_FRAMES = 3  # frames that must agree on each side (30 ms)


def _f1_jump_boundaries(
    y: np.ndarray, sr: int, frames: List[FrameFeatures], boundaries: List[int]
) -> List[int]:
    """Add boundaries where F1 jumps between a low-F1 stretch and a vowel.

    Nasal murmur (/m/ in "my") and the low-F1 phase of glides run straight
    into the vowel with no voicing change or loudness step, so the other
    cues miss the boundary and the consonant ends up inside the VOWEL
    segment. The F1 track shows it plainly (~200 Hz murmur, then 600+ Hz).
    Only voiced runs are tracked; existing boundaries within the side
    window suppress a new one.
    """
    n_frames = len(frames)
    k = F1_JUMP_SIDE_FRAMES
    if n_frames < 2 * k + 1:
        return boundaries
    y10 = librosa.resample(y.astype(np.float64), orig_sr=sr, target_sr=LPC_SR)
    half = int(round(FRAME_MS * LPC_SR / 2000))
    f1 = np.full(n_frames, np.nan)
    for i, fr in enumerate(frames):
        if not fr.voiced:
            continue
        c = int(round(fr.t * LPC_SR))
        if c - half < 0 or c + half > len(y10):
            continue
        fe = _lpc_formants(y10[c - half : c + half], LPC_SR)
        if fe.f1 > 0:
            f1[i] = fe.f1
    existing = sorted(boundaries)
    added: List[int] = []
    for i in range(k, n_frames - k + 1):
        before = f1[i - k : i]
        after = f1[i : i + k]
        if np.isnan(before).any() or np.isnan(after).any():
            continue
        # Every frame on the low side stays under F1_JUMP_LOW_HZ, and every
        # frame on the vowel side clears F1_JUMP_RATIO times the low side's max.
        before_max, before_min = float(np.max(before)), float(np.min(before))
        after_max, after_min = float(np.max(after)), float(np.min(after))
        rising = before_max <= F1_JUMP_LOW_HZ and after_min >= F1_JUMP_RATIO * before_max
        falling = after_max <= F1_JUMP_LOW_HZ and before_min >= F1_JUMP_RATIO * after_max
        if not (rising or falling):
            continue
        if any(abs(i - b) < k for b in existing + added):
            continue
        added.append(i)
    return sorted(set(existing) | set(added))


def _voiced_valleys(
    frames: List[FrameFeatures], boundaries: List[int], quiet_floor_db: float
) -> List[int]:
    """Bracket a short constriction inside a continuous voiced interval.

    Look for two nuclei separated by a local dip even when the whole run
    stays above the quiet floor. Use the half-prominence crossings as the
    two edges. The ordinary classifier decides what fills the interval.
    """
    flank = round(60 / HOP_MS)
    added: List[int] = []
    for a, b in zip(boundaries, boundaries[1:]):
        # find_boundaries already split every crossing of the quiet floor.
        if b - a < 2 * flank + 2 or frames[a].rms_db < quiet_floor_db:
            continue
        levels = np.array([f.rms_db for f in frames[a:b]])
        _, shape = find_peaks(-levels, prominence=8, width=(1.5, 9))
        last = a
        for left, right in zip(shape["left_ips"], shape["right_ips"]):
            start, end = a + int(np.ceil(left)), a + int(np.ceil(right))
            if start - last < flank or b - end < flank or end - start < 2:
                continue
            if not all(f.voiced for f in frames[start - 3 : end + 3]):
                continue
            added.extend((start, end))
            last = end
    return sorted(boundaries + added)


def _split_aspirated_bursts(frames: List[FrameFeatures], boundaries: List[int]) -> List[int]:
    """Split unvoiced segments shaped like [sharp transient + noise plateau].

    English word-initial aspirated stops (/tʰ/, /pʰ/, /kʰ/) produce a single
    unvoiced region containing a ~15 ms burst followed by 40-80 ms of
    aspiration noise. The aggregate segment gets mislabeled as FRICATIVE
    because the duration and spectral flatness look fricative-like. Detect
    the transient+tail shape here and inject an extra boundary so the burst
    becomes its own short STOP-BURST segment and the aspiration trails as
    a separate FRICATIVE.

    Rule: within frames[a:b], find the peak RMS frame in the first 40 ms.
    The peak must be >=7 dB above the mean RMS of the tail (measured from
    peak+40 ms onward). If so, split the segment 20 ms after the peak.
    No monotonic-decay requirement -- in TTS audio the aspiration often
    blends smoothly into the vowel, so a sharp RMS cutoff is not reliable.
    The transient-height check is what distinguishes an aspirated stop
    from a plain fricative.
    """
    if len(boundaries) < 2:
        return boundaries

    min_seg_frames = int(round(50.0 / HOP_MS))  # only consider >=50 ms segments
    early_window = int(round(40.0 / HOP_MS))
    tail_gap_frames = int(round(40.0 / HOP_MS))
    burst_duration_frames = int(round(20.0 / HOP_MS))  # split 20 ms after peak
    min_burst_frames = 1  # 10 ms
    min_tail_frames = 3  # 30 ms

    new_boundaries = [boundaries[0]]
    for a, b in zip(boundaries[:-1], boundaries[1:]):
        if b - a < min_seg_frames:
            new_boundaries.append(b)
            continue
        sl = frames[a:b]
        voiced_frac = sum(1 for f in sl if f.voiced) / len(sl)
        if voiced_frac > 0.3:
            new_boundaries.append(b)
            continue

        early_end = min(len(sl), early_window)
        peak_rel = int(np.argmax([f.rms_db for f in sl[:early_end]]))
        peak_db = sl[peak_rel].rms_db

        tail_start = peak_rel + tail_gap_frames
        if len(sl) - tail_start < min_tail_frames:
            new_boundaries.append(b)
            continue
        tail_mean_db = float(np.mean([f.rms_db for f in sl[tail_start:]]))

        if peak_db - tail_mean_db < 7.0:
            new_boundaries.append(b)
            continue

        split_rel = peak_rel + burst_duration_frames
        if split_rel < min_burst_frames or split_rel >= len(sl):
            new_boundaries.append(b)
            continue
        if (b - a) - split_rel < min_tail_frames:
            new_boundaries.append(b)
            continue

        new_boundaries.append(a + split_rel)
        new_boundaries.append(b)

    return new_boundaries


def _segment_stats(frames: List[FrameFeatures], a: int, b: int, quiet_floor_db: float) -> dict:
    """Mean features over frames[a:b]."""
    sl = frames[a:b]
    if not sl:
        return {}
    n = len(sl)
    voiced_frac = sum(1 for f in sl if f.voiced) / n
    voiced_f0s = [f.f0_hz for f in sl if f.voiced and f.f0_hz > 0]
    pre = frames[max(0, a - 3) : a]
    onset = frames[a : min(len(frames), a + 3)]
    tail = frames[max(a, b - 3) : b]
    post = frames[b : min(len(frames), b + 3)]

    pre_rms = float(np.mean([f.rms_db for f in pre])) if pre else float(sl[0].rms_db)
    onset_rms = float(np.mean([f.rms_db for f in onset])) if onset else float(sl[0].rms_db)
    tail_rms = float(np.mean([f.rms_db for f in tail])) if tail else float(sl[-1].rms_db)
    post_rms = float(np.mean([f.rms_db for f in post])) if post else float(sl[-1].rms_db)

    run = 0
    i = a - 1
    while i >= 0 and frames[i].rms_db < quiet_floor_db:
        run += 1
        i -= 1

    voicing_lag = -1.0
    for j in range(a, min(len(frames), a + 20)):
        if frames[j].voiced:
            voicing_lag = (j - a) * HOP_MS
            break

    return {
        "rms_db": float(np.mean([f.rms_db for f in sl])),
        "low_e": float(np.mean([f.low_e for f in sl])),
        "mid_e": float(np.mean([f.mid_e for f in sl])),
        "high_e": float(np.mean([f.high_e for f in sl])),
        "centroid": float(np.mean([f.centroid for f in sl])),
        "flatness": float(np.mean([f.flatness for f in sl])),
        "zcr": float(np.mean([f.zcr for f in sl])),
        "spec_slope": float(np.mean([f.spec_slope for f in sl])),
        "rolloff85": float(np.mean([f.rolloff85 for f in sl])),
        "rolloff95": float(np.mean([f.rolloff95 for f in sl])),
        "spec_skew": float(np.mean([f.spec_skew for f in sl])),
        "spec_kurtosis": float(np.mean([f.spec_kurtosis for f in sl])),
        "e_2_4k": float(np.mean([f.e_2_4k for f in sl])),
        "e_4_8k": float(np.mean([f.e_4_8k for f in sl])),
        "e_8k_plus": float(np.mean([f.e_8k_plus for f in sl])),
        "ratio_24_to_48": float(
            _safe_ratio(
                np.array([np.mean([f.e_2_4k for f in sl])]),
                np.array([np.mean([f.e_4_8k for f in sl])]),
            )[0]
        ),
        "ratio_48_to_8p": float(
            _safe_ratio(
                np.array([np.mean([f.e_4_8k for f in sl])]),
                np.array([np.mean([f.e_8k_plus for f in sl])]),
            )[0]
        ),
        "voiced_frac": float(voiced_frac),
        "f0_hz": float(np.mean(voiced_f0s)) if voiced_f0s else 0.0,
        "duration_ms": float((b - a) * HOP_MS),
        "onset_rise_db": float(onset_rms - pre_rms),
        "onset_decay_db": float(post_rms - tail_rms),
        "burst_impulse_db": float(max([f.rms_db for f in onset], default=sl[0].rms_db) - pre_rms),
        "pre_release_sil_ms": float(run * HOP_MS),
        "post_voicing_lag_ms": float(voicing_lag),
    }


# ---------- step 5: clip-level metadata ----------


def _estimate_syllable_rate(frames: List[FrameFeatures], duration_s: float) -> float:
    """Syllables ~= peaks in a smoothed loudness envelope. Rough proxy."""
    if duration_s <= 0:
        return 0.0
    env = np.array([f.rms_db for f in frames])
    env = env - env.min()
    # Smooth over 100 ms.
    win = max(1, int(100 / HOP_MS))
    kernel = np.ones(win) / win
    smooth = np.convolve(env, kernel, mode="same")
    peaks, _ = find_peaks(
        smooth,
        height=float(np.median(smooth) + 0.5 * np.std(smooth)),
        distance=max(1, int(120 / HOP_MS)),
    )
    return len(peaks) / duration_s


def _artifact_notes(y: np.ndarray, sr: int, frames: List[FrameFeatures]) -> Tuple[float, List[str]]:
    notes = []
    clip_ratio = float(np.mean(np.abs(y) > 0.999))
    if clip_ratio > 0.001:
        notes.append(f"clipping: {clip_ratio*100:.2f}% of samples at full scale")
    # Ignore padding and noise-floor pitch estimates. Only compare
    # consecutive voiced frames, never bridge a closure or a pause.
    active = [i for i, f in enumerate(frames) if f.rms_db >= -22]
    if not active:
        return clip_ratio, notes
    frames = frames[active[0] : active[-1] + 1]
    voiced_f0s = np.array([f.f0_hz if f.voiced and f.rms_db >= -22 else 0.0 for f in frames])
    if np.count_nonzero(voiced_f0s) > 10:
        diffs = np.abs(np.diff(voiced_f0s))
        # Jumps > 40% between adjacent voiced frames are suspicious.
        adjacent = (voiced_f0s[:-1] > 0) & (voiced_f0s[1:] > 0)
        big_jumps = int(np.sum(adjacent & (diffs > 0.4 * voiced_f0s[:-1])))
        if big_jumps > 3:
            notes.append(f"{big_jumps} abrupt F0 jumps (possible pitch glitch)")
    # Long internal silence inside speech.
    sil_runs_ms = []
    run = 0.0
    for f in frames:
        if f.rms_db < -45:
            run += HOP_MS
        else:
            if run > 0:
                sil_runs_ms.append(run)
            run = 0
    internal_sils = [s for s in sil_runs_ms if 150 < s < 800]
    if internal_sils:
        notes.append(f"{len(internal_sils)} internal silences ({max(internal_sils):.0f} ms max)")
    return clip_ratio, notes
