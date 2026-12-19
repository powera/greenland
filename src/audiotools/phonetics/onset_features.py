"""Millisecond acoustic landmarks and spectra shared by analysis and calibration."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal, cast

import librosa
import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import gaussian_filter1d  # type: ignore[import-untyped]

SAMPLE_RATE = 16000
SAMPLES_PER_MS = SAMPLE_RATE // 1000
CONTEXT_BOUNDARIES_MS = (-20, -10, 0, 10, 20, 30, 40, 60, 80, 110, 140)
FloatArray = NDArray[np.float64]
FeatureMode = Literal["context", "landmarks", "combined"]
StopPlace = Literal["bilabial", "alveolar", "velar"]


@dataclass(frozen=True)
class OnsetFeatures:
    activity_ms: int
    release_ms: int
    voicing_ms: int | None
    context: FloatArray
    landmarks: FloatArray

    def vector(self, mode: FeatureMode) -> FloatArray:
        if mode == "context":
            return self.context
        if mode == "landmarks":
            return self.landmarks
        return np.concatenate((self.context, self.landmarks))


@dataclass(frozen=True)
class _Opening:
    samples: FloatArray
    offset_ms: int
    activity: int
    release: int
    voicing: int | None
    mean_periodicity: float


def _frames(samples: FloatArray, window_ms: int) -> FloatArray:
    """Return centered frames at 1 ms intervals."""
    window = window_ms * SAMPLES_PER_MS
    padded = np.pad(samples, (window // 2, window // 2))
    return np.lib.stride_tricks.sliding_window_view(padded, window)[::SAMPLES_PER_MS]


def _power(frames: FloatArray, fft_size: int) -> FloatArray:
    tapered = frames * np.hanning(frames.shape[1])
    return cast(FloatArray, np.abs(np.fft.rfft(tapered, n=fft_size)) ** 2)


def _first_sustained(mask: NDArray[np.bool_], length: int) -> int | None:
    if len(mask) < length:
        return None
    runs = np.lib.stride_tricks.sliding_window_view(mask, length).all(axis=1)
    positions = np.flatnonzero(runs)
    return int(positions[0]) if positions.size else None


def _periodicity(frames: FloatArray) -> FloatArray:
    centered = frames - frames.mean(axis=1, keepdims=True)
    spectrum = np.fft.rfft(centered, n=1024)
    correlation = np.fft.irfft(np.abs(spectrum) ** 2, axis=1)
    # Search lags corresponding to 60-450 Hz. Normalize by the energy of
    # the overlapping samples so that low voices can use the longer lags.
    min_lag, max_lag = SAMPLE_RATE // 450, SAMPLE_RATE // 60
    lags = np.arange(min_lag, max_lag + 1)
    squared = np.pad(np.cumsum(centered**2, axis=1), ((0, 0), (1, 0)))
    energy = np.sqrt(squared[:, -lags - 1] * (squared[:, -1:] - squared[:, lags]))
    return cast(FloatArray, np.max(correlation[:, lags] / np.maximum(energy, 1e-12), axis=1))


@lru_cache(maxsize=None)
def _mel_filters(fft_size: int) -> FloatArray:
    return cast(
        FloatArray,
        librosa.filters.mel(sr=SAMPLE_RATE, n_fft=fft_size, n_mels=18, fmin=100, dtype=np.float64),
    )


def _spectral_track(samples: FloatArray, window_ms: int, fft_size: int) -> FloatArray:
    power = _power(_frames(samples, window_ms), fft_size)
    bands = power @ _mel_filters(fft_size).T
    reference = np.max(np.sum(bands, axis=1))
    return cast(FloatArray, 10 * np.log10(np.maximum(bands / max(reference, 1e-12), 1e-6)))


def _profile(track: FloatArray, start: int, end: int) -> FloatArray:
    start = int(np.clip(start, 0, len(track) - 1))
    end = int(np.clip(end, start + 1, len(track)))
    return cast(FloatArray, np.mean(track[start:end], axis=0))


def _confirm_activity(activity_ms: int, power: FloatArray, high_power: FloatArray) -> int:
    """Check the full clip for speech when soft lead-in noise triggers RMS."""
    high_peak = float(np.max(high_power))
    if high_peak <= 0:
        return activity_ms

    # A release can be brief. Look for a high-band attack followed by
    # broadband speech or aspiration. A click over continuing quiet rumble
    # cannot use that rumble as evidence of speech.
    high_active = high_power >= high_peak * 10 ** (-30 / 10)
    strong_activity = high_active | (power >= np.max(power) * 10 ** (-30 / 10))
    nearby_activity = np.convolve(np.pad(strong_activity, (0, 23)), np.ones(24), mode="valid")
    supported_attack = high_active & (nearby_activity >= 10)
    attack_ms = _first_sustained(supported_attack, 3)
    if attack_ms is not None and attack_ms > activity_ms + 35:
        return attack_ms
    return activity_ms


def _locate_opening(path: Path) -> _Opening:
    """Locate the onset and keep just the audio around it."""
    samples, _ = librosa.load(path, sr=SAMPLE_RATE, dtype=np.float64)
    return locate_samples(samples)


def locate_samples(samples: FloatArray) -> _Opening:
    if not len(samples) or np.max(np.abs(samples)) < 1e-6:
        raise ValueError("No measurable signal in waveform")

    fast_frames = _frames(samples, window_ms=5)
    power = np.mean(fast_frames**2, axis=1)
    activity = _first_sustained(power >= np.max(power) * 10 ** (-36 / 10), 4)
    if activity is None:
        raise ValueError("No sustained activity in waveform")

    high_power = np.sum(_power(fast_frames, 128)[:, 10:], axis=1)
    activity = _confirm_activity(activity, power, high_power)
    # Crop once the opening is confirmed. A soft lead-in can be hundreds of
    # milliseconds long, so the first RMS crossing alone cannot set the crop.
    start_ms = max(0, activity - 25)
    samples = samples[start_ms * SAMPLES_PER_MS : (activity + 320) * SAMPLES_PER_MS]
    onset = activity - start_ms
    pitch_frames = _frames(samples, window_ms=26)
    periodicity = _periodicity(pitch_frames)
    onset_power = power[start_ms : start_ms + len(periodicity)]
    near_onset_peak = np.max(onset_power)
    voiced = (periodicity >= 0.65) & (onset_power >= near_onset_peak * 10 ** (-24 / 10))
    voiced_offset = _first_sustained(voiced[onset : onset + 250], 12)
    voicing = onset + voiced_offset if voiced_offset is not None else None

    # A release raises high-frequency energy quickly. Search before stable
    # voicing and keep the pre-onset margin so quiet bursts can be picked up.
    high_power = high_power[start_ms : start_ms + len(periodicity)]
    high_db = 10 * np.log10(np.maximum(high_power, np.max(high_power) * 1e-6 + 1e-12))
    release_start = max(3, onset - 12)
    release_end = min(
        len(high_db) - 1, onset + 35, voicing + 4 if voicing is not None else onset + 35
    )
    rise = high_db[release_start : release_end + 1] - high_db[release_start - 3 : release_end - 2]
    release = release_start + int(np.argmax(rise))
    return _Opening(
        samples=samples,
        offset_ms=start_ms,
        activity=onset,
        release=release,
        voicing=voicing,
        mean_periodicity=float(np.mean(periodicity[onset : onset + 35])),
    )


def extract_onset(path: Path) -> OnsetFeatures:
    """Find activity, a candidate release, and the first sustained voicing."""
    opening = _locate_opening(path)
    samples = opening.samples
    onset, release, voicing = opening.activity, opening.release, opening.voicing

    burst_track = _spectral_track(samples, window_ms=5, fft_size=128)
    vowel_track = _spectral_track(samples, window_ms=20, fft_size=512)
    vowel_anchor = voicing if voicing is not None else onset + 70
    burst = _profile(burst_track, release - 2, release + 4)
    early = _profile(vowel_track, vowel_anchor + 3, vowel_anchor + 13)
    middle = _profile(vowel_track, vowel_anchor + 15, vowel_anchor + 30)
    late = _profile(vowel_track, vowel_anchor + 40, vowel_anchor + 65)
    landmarks = np.concatenate(
        (
            burst - np.max(burst),
            burst - _profile(burst_track, release + 8, release + 18),
            early - late,
            middle - late,
            early - np.max(early),
            late - np.max(late),
            np.array(
                [
                    voicing - release if voicing is not None else 250,
                    opening.mean_periodicity,
                    float(voicing is not None),
                ]
            ),
        )
    )
    context_offset = max(0, onset - 20)
    context_samples = samples[context_offset * SAMPLES_PER_MS : (onset + 180) * SAMPLES_PER_MS]
    context_track = _spectral_track(context_samples, window_ms=25, fft_size=512)
    context_anchor = onset - context_offset
    context = np.concatenate(
        [
            _profile(context_track, context_anchor + left, context_anchor + right)
            for left, right in zip(CONTEXT_BOUNDARIES_MS, CONTEXT_BOUNDARIES_MS[1:])
        ]
    )
    return OnsetFeatures(
        activity_ms=opening.offset_ms + onset,
        release_ms=opening.offset_ms + release,
        voicing_ms=opening.offset_ms + voicing if voicing is not None else None,
        context=context,
        landmarks=landmarks,
    )


def _stop_burst(opening: _Opening) -> tuple[int, FloatArray, FloatArray]:
    """Return the release frame and its short-time spectrum for stop place."""
    fft_size = 512
    frequencies = np.fft.rfftfreq(fft_size, 1 / SAMPLE_RATE)
    # The broad-band activity landmark can fall on prevoicing or on weak
    # noise. Check for the first sustained high-band attack separately.
    frames = _frames(opening.samples, window_ms=6)
    powers = _power(frames[: opening.activity + 215], fft_size)
    release = _check_stop_release(powers, frequencies, opening.activity, opening.release)
    centers = np.minimum(release + np.arange(0, 9, 2), len(powers) - 1)
    # Smooth fine resonances before comparing the gross shape of the burst.
    smooth_bins = 187.5 * fft_size / SAMPLE_RATE
    spectrum = gaussian_filter1d(powers[centers].mean(axis=0), sigma=smooth_bins)
    spectrum /= max(float(np.max(spectrum)), np.finfo(np.float64).tiny)
    return release, frequencies, spectrum


def estimate_stop_place(path: Path) -> StopPlace:
    """Estimate place for a known initial stop from fixed spectral rules."""
    return burst_place(*_stop_burst(_locate_opening(path))[1:])


def burst_place(frequencies: FloatArray, spectrum: FloatArray) -> StopPlace:

    def band_db(low_hz: float, high_hz: float) -> float:
        bins = (frequencies >= low_hz) & (frequencies < high_hz)
        return float(10 * np.log10(max(1e-12, np.mean(spectrum[bins]))))

    low, high = band_db(1200, 2400), band_db(3500, 6500)
    # A compact velar peak needs to stand out from both flanks. Otherwise
    # distinguish the two diffuse shapes by the low-to-high spectral tilt.
    midrange = (frequencies >= 1400) & (frequencies < 3500)
    peak = float(frequencies[midrange][np.argmax(spectrum[midrange])])
    peak_db = band_db(peak - 220, peak + 220)
    left_db = band_db(max(700, peak - 1100), peak - 500)
    right_db = band_db(peak + 500, peak + 1100)
    if peak_db - max(left_db, right_db) >= 5 and peak_db - high >= 3:
        return "velar"
    return "alveolar" if high >= low else "bilabial"


def _check_stop_release(
    powers: FloatArray, frequencies: FloatArray, activity_ms: int, candidate_ms: int
) -> int:
    """Relocate an early release candidate that fell in the quiet lead-in."""
    high_band = (frequencies >= 1500) & (frequencies < 7200)
    energy = powers[: activity_ms + 205, high_band].mean(axis=1)
    peak = float(np.max(energy))
    if peak <= 0:
        return candidate_ms
    first = _first_sustained(energy >= peak * 10 ** (-32 / 10), 3)
    if first is not None and first > candidate_ms + 12:
        return first
    return candidate_ms


def _mandarin_release(
    opening: _Opening,
    release: int,
    frequencies: FloatArray,
    cues: dict[str, float],
    fallback: StopPlace,
) -> StopPlace:
    """Measure a Mandarin attack before a 25 ms frame can mix it with the vowel."""
    start = max(0, release - 9)
    frames = _frames(opening.samples, 5)[start : release + 50]
    pos = release - start
    if pos < 3 or len(frames) < pos + 50 or "vot_ms" not in cues:
        return fallback
    power = _power(frames, 512)
    high = power[:, frequencies >= 1800].sum(axis=1)
    low = power[:, frequencies < 1000].sum(axis=1)

    def ratio_db(num: float, den: float) -> float:
        return float(10 * np.log10((num + 1e-14) / (den + 1e-14)))

    peak = high[pos : pos + 7].max()
    rise = ratio_db(peak, high[: pos - 2].mean())
    tilt = ratio_db(peak, low[pos : pos + 7].max())
    balance = ratio_db(high[pos:].sum(), low[pos:].sum())
    lag = cues["vot_ms"]
    # Reject gradual vowel onsets and sustained strident noise (affricates).
    # Short-lag releases need a transient, or a weak low band before
    # voicing. A smooth onset can also rise rapidly out of digital silence.
    initial_low = ratio_db(low[pos : pos + 7].max(), low.max())
    impulsive = cues.get("attack_decay_db", 0) > 6 or tilt > -8
    short = (
        -2 <= lag < 35
        and -26 < tilt < 12
        and (impulsive or (initial_low < -15 and release > opening.activity))
    )
    long = 45 <= lag < 220 and balance < 16
    candidate = rise >= 26 and -6 <= release - opening.activity <= 12 and (short or long)
    cues.update(
        release_rise_db=rise,
        initial_low_db=initial_low,
        release_balance_db=balance,
        release_candidate=float(candidate),
    )

    # Compare the first 4 ms of release and the following 6 ms with the
    # low band. Later windows often measure the vowel in unaspirated stops.
    def relative_band(spectrum: FloatArray, left: int, right: int) -> float:
        band = spectrum[(frequencies >= left) & (frequencies < right)]
        reference = spectrum[(frequencies >= 100) & (frequencies < 800)]
        return ratio_db(band.mean(), reference.mean())

    attack = power[pos : pos + 4].mean(axis=0)
    tail = power[pos + 4 : pos + 10].mean(axis=0)
    mid = relative_band(attack, 800, 1800)
    upper = relative_band(attack, 1800, 3500)
    bright = relative_band(attack, 3500, 7000)
    sustained = relative_band(tail, 3500, 7000)
    cues.update(
        burst_mid_db=mid,
        burst_upper_db=upper,
        burst_high_db=bright,
        tail_high_db=sustained,
    )
    if lag >= 45:
        if mid > 2 and mid - upper > 5:
            return "velar"
        if bright > -8 or sustained > -6 or (mid > -4 and lag > 120):
            return "alveolar"
        return "bilabial"
    # A compact burst with a longer delay supports a velar even if its
    # upper harmonics briefly look alveolar. Weak diffuse releases favor /p/.
    if lag >= 14 and (fallback == "velar" or mid - upper > 6):
        return "velar"
    if balance < -27:
        return "bilabial"
    if bright > -14 or (bright > -20 and sustained > -19):
        return "alveolar"
    if mid > -10 and mid - upper > 6 and lag > 9:
        return "velar"
    return "bilabial"


def initial_stop(
    samples: FloatArray, *, mandarin: bool = False
) -> tuple[StopPlace, dict[str, float]]:
    """Locate a release on 16 kHz audio. Keep signed VOT for prevoiced stops."""
    opening = locate_samples(samples)
    release, frequencies, spectrum = _stop_burst(opening)
    cues = {"release_ms": float(opening.offset_ms + release)}
    if opening.voicing is not None:
        cues["vot_ms"] = float(opening.voicing - release)
    # A release hidden at the edge of a vowel needs independent evidence:
    # a high-frequency transient that decays before periodic energy takes over.
    attack = _frames(opening.samples, 5)[release : release + 15]
    if len(attack) == 15:
        bands = _power(attack, 512)
        high = bands[:, frequencies >= 1800].sum(axis=1)
        low = bands[:, frequencies < 1000].sum(axis=1)
        peak = float(high[:5].max())
        cues["attack_tilt_db"] = float(10 * np.log10((peak + 1e-15) / (low[:5].max() + 1e-15)))
        cues["attack_decay_db"] = float(10 * np.log10((peak + 1e-15) / (high[5:].min() + 1e-15)))
        cues["attack_tail_db"] = float(10 * np.log10((peak + 1e-15) / (high[5:].max() + 1e-15)))
    # Aspiration has more upper-band energy than the voiced portion of
    # a short-lag stop. Ignore the transient itself.
    frames = _frames(opening.samples, 12)[release + 12 : release + 52 : 4]
    if len(frames):
        power = _power(frames, 512).mean(axis=0)
        cues["aspiration_db"] = float(
            10 * np.log10((power[frequencies >= 3500].sum() + 1e-15) / (power.sum() + 1e-15))
        )
    place = burst_place(frequencies, spectrum)
    if mandarin:
        place = _mandarin_release(opening, release, frequencies, cues, place)
    return place, cues


def frication_cues(noise: FloatArray, vowel: FloatArray, sr: int) -> dict[str, float]:
    """Measure the noise spectrum separately from the low-frequency voice bar."""
    width = min(len(noise), int(sr * 0.02))
    if width < int(sr * 0.008):
        return {}
    frames = np.lib.stride_tricks.sliding_window_view(noise, width)[:: max(1, width // 4)]
    size = max(1024, 1 << (width - 1).bit_length())
    power = _power(frames, size).mean(axis=0)
    frequency = np.fft.rfftfreq(size, 1 / sr)
    mask = (frequency >= 1000) & (frequency <= 10000)
    energy = power[mask].sum()
    if energy <= 1e-14:
        return {}
    weights = power[mask] / energy
    bands = frequency[mask]
    center = float(weights @ bands)
    spread = float(np.sqrt(weights @ (bands - center) ** 2))
    standardized = (bands - center) / max(spread, 1.0)
    smoothed = gaussian_filter1d(weights, sigma=180 * size / sr)
    cues = {
        "noise_peak_hz": float(bands[np.argmax(smoothed)]),
        "noise_centroid_hz": center,
        "noise_spread_hz": spread,
        "noise_skew": float(weights @ standardized**3),
        "noise_kurtosis": float(weights @ standardized**4),
        "voice_bar_db": float(10 * np.log10((power[frequency < 400].sum() + 1e-15) / energy)),
    }
    if len(vowel) and np.mean(vowel**2) > 1e-12:
        cues["relative_db"] = float(10 * np.log10(np.mean(noise**2) / np.mean(vowel**2)))
    return cues


def transition_cues(track: FloatArray) -> dict[str, float]:
    """Compare first two LPC frames to the later vowel, without filling gaps."""
    if len(track) < 5:
        return {}
    result: dict[str, float] = {}
    for name, window in (("onset", track[:2]), ("steady", track[4:8])):
        valid = window[np.isfinite(window).all(axis=1) & (window[:, 1] > 0)]
        if not len(valid):
            return {}
        result[f"f2_{name}"] = float(np.median(valid[:, 1]))
        pairs = valid[valid[:, 2] > valid[:, 1]]
        if len(pairs):
            result[f"gap_{name}"] = float(np.median(pairs[:, 2] - pairs[:, 1]))
    result["f2_change"] = result["f2_steady"] - result["f2_onset"]
    if "gap_onset" in result and "gap_steady" in result:
        result["gap_change"] = result["gap_steady"] - result["gap_onset"]
    return result
