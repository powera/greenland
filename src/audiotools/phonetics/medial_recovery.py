"""Look for internal releases below the quiet gate and frication after a release."""

from __future__ import annotations

from dataclasses import replace
from typing import List

import numpy as np
from scipy.signal import butter, sosfiltfilt

from audiotools.phonetics.onset_recovery import _envelope_db, _release_segment
from audiotools.phonetics.place_detection import place_for_stop
from audiotools.phonetics.segment_classifier import (
    CONSONANT_IPA,
    PLACE_RULE_CUE,
    _estimate_consonant_ipa,
    _measured_span,
)
from audiotools.phonetics.segment_types import FrameFeatures, HOP_MS, Segment


def _quiet_release(gap: Segment, vowel: Segment, y: np.ndarray, sr: int) -> Segment | None:
    """Find a high-band attack before voicing returns, at 1 ms resolution.

    A gap alone could be a pause or two vowel nuclei. Require a new attack
    above the local noise floor, leading the vowel's low-frequency rise.
    """
    start = max(gap.start_s + 0.005, vowel.start_s - 0.035)
    end = min(vowel.end_s, vowel.start_s + 0.05)
    samples = y[round(start * sr) : round(end * sr)].astype(float)
    if len(samples) < 0.03 * sr:
        return None
    high = _envelope_db(sosfiltfilt(butter(4, 2500, "high", fs=sr, output="sos"), samples), sr)
    low = _envelope_db(sosfiltfilt(butter(4, 1000, "low", fs=sr, output="sos"), samples), sr)
    boundary = round((vowel.start_s - start) * 1000)
    high_peak = float(high[: boundary + 10].max())
    rise = high_peak - float(np.median(high[:8]))
    low_peak = float(low.max())
    if rise < 20 or high_peak < low_peak - 32:
        return None
    attack = int(np.argmax(high >= high_peak - 10))
    voice = int(np.argmax(low >= low_peak - 12))
    if voice - attack < 4 or attack < 5:
        return None
    release = start + attack / 1000
    # The centred STFT window can put the attack just inside the vowel.
    stop_end = max(vowel.start_s, start + voice / 1000)
    if stop_end > vowel.end_s - 0.025 or stop_end - vowel.start_s > 0.015:
        return None
    if release >= vowel.start_s or not 0.004 <= stop_end - release <= 0.035:
        return None
    burst = _release_segment(y, sr, release, stop_end)
    if burst is None:
        return None
    closure_drop = low_peak - float(np.median(low[:attack]))
    burst.voicing = "voiced" if closure_drop < 32 else "voiceless"
    burst.place = place_for_stop(burst, vowel)
    burst.ipa = _estimate_consonant_ipa(burst.label, burst.voicing, burst.place)
    burst.cue_values.update(
        release_ms=1000 * release,
        high_rise_db=rise,
        closure_drop_db=closure_drop,
        hf_lead_ms=float(voice - attack),
    )
    return burst if burst.ipa else None


def _fricated_release(stop: Segment, y: np.ndarray, sr: int) -> tuple[Segment, Segment] | None:
    """Separate sustained, high-frequency frication from a brief stop burst."""
    if stop.duration_ms() < 65 or stop.voicing != "voiceless" or not stop.ipa:
        return None
    step = round(0.01 * sr)
    samples = y[round(stop.start_s * sr) : round(stop.end_s * sr)]
    if len(samples) < 6 * step:
        return None
    windows = samples[: len(samples) // step * step].reshape(-1, step)
    power = np.abs(np.fft.rfft(windows * np.hanning(step), axis=1)) ** 2
    high = np.fft.rfftfreq(step, 1 / sr) >= 3500
    balance = 10 * np.log10(
        (power[:, high].sum(axis=1) + 1e-15) / (power[:, ~high].sum(axis=1) + 1e-15)
    )
    # Require at least 40 ms of consecutive hiss after the initial burst.
    for idx in range(2, min(5, len(balance) - 3)):
        if np.min(balance[idx : idx + 4]) < 5:
            continue
        split = stop.start_s + idx * step / sr
        head = _release_segment(y, sr, stop.start_s, split)
        tail = _release_segment(y, sr, split, stop.end_s)
        if not head or not tail or tail.rms_db < -22:
            return None
        head.place, head.voicing, head.ipa = stop.place, stop.voicing, stop.ipa
        head.cue_values = {**stop.cue_values, "frication_start_ms": split * 1000}
        tail.label, tail.voicing = "FRICATIVE", "voiceless"
        tail.place = "alveolar" if tail.centroid >= 5500 else "post-alveolar"
        tail.ipa = _estimate_consonant_ipa(tail.label, tail.voicing, tail.place)
        tail.cue_values = {"frication_balance_db": float(np.median(balance[idx:]))}
        return head, tail
    return None


def recover_medial_releases(segments: list[Segment], y: np.ndarray, sr: int) -> list[Segment]:
    """Refine a quiet closure followed by a vowel or by a long noisy release."""
    out: list[Segment] = []
    for i, current in enumerate(segments):
        if i < 2 or segments[i - 1].label not in ("SIL", "QUIET"):
            out.append(current)
            continue
        prior, gap = segments[i - 2 : i]
        # Avoid double counting a stop already assigned to this closure.
        if prior.label == "STOP-BURST" or not 19 <= gap.duration_ms() <= 160:
            out.append(current)
            continue
        if current.label == "VOWEL" and prior.label in ("VOWEL", "FRICATIVE", "NASAL"):
            burst = _quiet_release(gap, current, y, sr)
            if burst:
                out[-1] = replace(gap, end_s=burst.start_s)
                out.append(burst)
                current = replace(current, start_s=burst.end_s)
        elif (
            current.label == "STOP-BURST"
            and prior.label not in ("SIL", "QUIET")
            and i + 1 < len(segments)
            and segments[i + 1].label == "VOWEL"
        ):
            split = _fricated_release(current, y, sr)
            if split:
                out.extend(split)
                continue
        out.append(current)
    return out


def _split_vowel_releases(
    segments: List[Segment], frames: List[FrameFeatures], sr: int
) -> List[Segment]:
    """Split a short release that was grouped into the following vowel."""
    hop = round(HOP_MS * sr / 1000)

    def trim_vowel(seg: Segment, a: int, b: int) -> Segment:
        # Retain the original formant estimate and vowel identity.
        trimmed = _measured_span(
            seg,
            frames[a:b],
            "VOWEL",
            "",
            frames[a].t,
            frames[b].t if b < len(frames) else seg.end_s,
        )
        return replace(trimmed, ipa=seg.ipa, f1_hz=seg.f1_hz, f2_hz=seg.f2_hz, f3_hz=seg.f3_hz)

    out: List[Segment] = []
    for vowel in segments:
        out.append(vowel)
        if vowel.label != "VOWEL" or len(out) < 3 or vowel.duration_ms() < 19:
            continue
        before, prev = out[-3:-1]
        j = round(vowel.start_s * sr / hop)
        if j < 6 or j + 1 >= len(frames):
            continue
        release, onset = frames[j : j + 2]
        if release.rms_db > -10 or onset.rms_db - release.rms_db < 6:
            continue
        start = j
        if (
            before.ipa == "s"
            and prev.label in ("QUIET", "SIL")
            and 35 <= prev.duration_ms() <= 125
            and release.flatness >= 0.008
        ):
            # A diffuse, lower-frequency release after /s/ favours /p/.
            # A stronger high-frequency transient favours /t/.
            if release.centroid < 3200 and release.e_4_8k < 0.05:
                place = "bilabial"
            elif release.centroid > 3200 and release.e_4_8k > 0.06:
                place = "alveolar"
            else:
                continue
            voice = "voiceless"
        elif (
            prev.label in ("VOWEL", "NASAL")
            and release.centroid > 2000
            and release.flatness > 0.015
            and release.e_4_8k > 0.01
            and onset.voiced
        ):
            # Intervocalic /d/ can retain a voice bar through closure,
            # sometimes segmented as an independent short nasal.
            while start > max(0, j - 8) and frames[start - 1].t >= prev.start_s - 0.001:
                f = frames[start - 1]
                # The analysis window just before release can already
                # contain some broadband energy from the burst.
                if not f.voiced or f.rms_db > -10 or (f.centroid > 1500 and start != j):
                    break
                start -= 1
            if sum(f.centroid < 800 for f in frames[start:j]) < 3:
                continue
            if prev.label == "NASAL":
                if before.label != "VOWEL" or prev.duration_ms() > 90:
                    continue
                start = round(prev.start_s * sr / hop)
                del out[-2]
            else:
                if frames[start].t - prev.start_s < 0.04:
                    continue
                out[-2] = trim_vowel(prev, round(prev.start_s * sr / hop), start)
            place, voice = "alveolar", "voiced"
        else:
            continue
        stop = _measured_span(
            vowel, frames[start : j + 1], "STOP-BURST", place, frames[start].t, onset.t
        )
        stop.voicing = voice
        stop.ipa = CONSONANT_IPA[(stop.label, voice, place)]
        stop.cue_values["release_centroid_hz"] = release.centroid
        stop.cue_values[PLACE_RULE_CUE] = 1.0
        out[-1:] = [stop, trim_vowel(vowel, j + 1, round(vowel.end_s * sr / hop))]
    return out
