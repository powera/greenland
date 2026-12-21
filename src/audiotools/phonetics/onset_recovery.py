"""Recover word-initial consonants that coarse segmentation folded into a vowel."""

from __future__ import annotations

from dataclasses import replace
from typing import Dict, List, Optional

import librosa
import numpy as np
from scipy.signal import butter, sosfiltfilt

from audiotools.phonetics.formants import _formant_track
from audiotools.phonetics.segment_classifier import MEASURED_LANGUAGES
from audiotools.phonetics.segment_merging import _absorb_vowel_fragments
from audiotools.phonetics.segment_types import FRAME_MS, HOP_MS, Segment

# Word-initial consonant lost before the first vowel (outside English).
# After digital silence, an unaspirated /p t k/ starts with a click whose
# high band (> 2.5 kHz) leads the low band (< 1 kHz), and /b d g m n l r v/
# start with low-frequency murmur; either way full voicing arrives well
# after the first sound, while a vowel onset brings both bands up within
# ~13 ms. Measured at 1 ms on the eval development split; the inserted
# segment is then labelled by the usual voice-bar, manner and place steps.
ONSET_LEVEL_DB = -35.0  # first sound: within 35 dB of the clip's peak
# Looser voiceless thresholds (3 ms, 15 ms, -20 dB) recovered more stops but
# also read the glottal attack of vowel-initial words as /k/ (9% of them).
ONSET_HF_LEAD_MIN_MS = 5.0
ONSET_VOICELESS_RISE_MIN_MS = 20.0
ONSET_VOICELESS_HF_MIN_DB = -15.0
ONSET_VOICED_HF_MAX_DB = -25.0
ONSET_VOICED_RISE_MIN_MS = 30.0
ONSET_BURST_MAX_MS = 40.0
ONSET_VOWEL_MIN_MS = 40.0  # vowel left after the lead-in is carved off


def _envelope_db(x: np.ndarray, sr: int) -> np.ndarray:
    """Energy in 3 ms windows every 1 ms, in dB."""
    hop, win = max(1, sr // 1000), max(1, 3 * sr // 1000)
    if len(x) <= win:
        return np.zeros(0)
    energy = np.convolve(x**2, np.ones(win) / win, mode="valid")[::hop]
    levels: np.ndarray = 10 * np.log10(energy + 1e-14)
    return levels


def onset_cues(y: np.ndarray, sr: int) -> Optional[Dict[str, float]]:
    """Timing and band balance of the clip's first sound, in ms and dB.

    onset_ms: first 1 ms frame within ONSET_LEVEL_DB of the peak.
    hf_lead_ms: how far the high band reaches 20 dB below its local max
      before the low band does.
    hf_attack_lead_ms: the same lead at 10 dB below each peak.
    hf_minus_lf_db: high band minus low band, peak to peak, first 15 ms.
    lf_rise_ms: time from the onset until the low band is within 6 dB of
      its maximum over the next 150 ms.
    """
    x = y.astype(np.float64)
    full = _envelope_db(x, sr)
    if not len(full):
        return None
    above = np.where(full > full.max() + ONSET_LEVEL_DB)[0]
    if not len(above):
        return None
    onset = int(above[0])
    high_pass = butter(4, 2500, "high", fs=sr, output="sos")
    low_pass = butter(4, 1000, "low", fs=sr, output="sos")
    high = _envelope_db(sosfiltfilt(high_pass, x), sr)
    low = _envelope_db(sosfiltfilt(low_pass, x), sr)
    lo, hi = max(0, onset - 30), onset + 150
    high_w, low_w = high[lo:hi], low[lo:hi]
    if len(high_w) < 120:
        return None

    def first_above(env: np.ndarray, within_db: float) -> int:
        idx = np.where(env > env.max() - within_db)[0]
        return int(idx[0]) if len(idx) else len(env)

    early_high = high[onset : onset + 15].max()
    early_low = low[onset : onset + 15].max()
    return {
        "onset_ms": float(onset),
        "hf_lead_ms": float(first_above(low_w, 20) - first_above(high_w, 20)),
        "hf_attack_lead_ms": float(first_above(low_w, 10) - first_above(high_w, 10)),
        "hf_minus_lf_db": float(early_high - early_low),
        "lf_rise_ms": float(first_above(low_w[onset - lo :], 6)),
    }


def _recover_initial_onset(
    segments: List[Segment], y: np.ndarray, sr: int, language: str
) -> List[Segment]:
    """Insert the consonant before a word-initial VOWEL when the onset shows one.

    A voiceless lead-in becomes a STOP-BURST (or a FRICATIVE when longer
    than ONSET_BURST_MAX_MS) marked voiceless. A voiced lead-in becomes a
    NASAL-like murmur for _relabel_prevoicing and the manner profile to
    label (D, m/n, l or another approximant).
    """
    if language not in MEASURED_LANGUAGES:
        return segments
    first = next((i for i, s in enumerate(segments) if s.label not in ("SIL", "QUIET")), None)
    if first is None or segments[first].label != "VOWEL":
        return segments
    cues = onset_cues(y, sr)
    if cues is None:
        return segments
    # A weak low-frequency precursor can shorten the measured lead by
    # one envelope hop. For a stop-sized attack, accept that borderline
    # case only if the stronger high band leads by a full attack window.
    short_release = (
        cues["hf_lead_ms"] >= ONSET_HF_LEAD_MIN_MS - 1
        and cues["hf_attack_lead_ms"] >= 15
        and cues["lf_rise_ms"] <= ONSET_BURST_MAX_MS
    )
    voiceless = (
        (cues["hf_lead_ms"] >= ONSET_HF_LEAD_MIN_MS or short_release)
        and cues["lf_rise_ms"] >= ONSET_VOICELESS_RISE_MIN_MS
        and cues["hf_minus_lf_db"] >= ONSET_VOICELESS_HF_MIN_DB
    )
    voiced = (
        cues["hf_minus_lf_db"] <= ONSET_VOICED_HF_MAX_DB
        and cues["lf_rise_ms"] >= ONSET_VOICED_RISE_MIN_MS
    )
    if not (voiceless or voiced):
        return segments
    vowel = segments[first]
    start = min(cues["onset_ms"] / 1000, vowel.start_s)
    end = cues["onset_ms"] / 1000 + cues["lf_rise_ms"] / 1000
    minimum_end = end + ONSET_VOWEL_MIN_MS / 1000
    after = first + 1
    # A burst and the beginning of voicing can occupy a short fragment
    # of the same vowel. Count its neighbour only if the ordinary vowel
    # merge would join them. Leave all other boundaries alone.
    if voiceless and vowel.end_s < minimum_end and after < len(segments):
        pair = _absorb_vowel_fragments(segments[first : after + 1])
        if len(pair) == 1:
            vowel = pair[0]
            after += 1
    if end <= vowel.start_s or vowel.end_s < minimum_end:
        return segments
    lead = _release_segment(y, sr, start, end)
    if lead is None:
        return segments
    lead.cue_values.update({f"onset_{k}": v for k, v in cues.items()})
    if voiceless:
        lead.cue_values["onset_voiceless"] = 1.0
        if lead.duration_ms() > ONSET_BURST_MAX_MS:
            lead.label = "FRICATIVE"
    else:
        lead.label, lead.voiced_frac = "NASAL", 1.0
        track = _formant_track(y[int(start * sr) : int(end * sr)], sr)
        valid = track[np.isfinite(track[:, 1])]
        if len(valid):
            lead.f1_hz = float(np.median(valid[:, 0]))
            lead.f2_hz = float(np.median(valid[:, 1]))
            lead.f3_hz = float(np.median(valid[:, 2]))
    # Lead-in silence ends where the consonant starts; the vowel starts after it.
    before = [replace(s, end_s=min(s.end_s, start)) for s in segments[:first] if s.start_s < start]
    return [*before, lead, replace(vowel, start_s=end), *segments[after:]]


def _recover_initial_release(
    segments: List[Segment],
    index: int,
    y: np.ndarray,
    sr: int,
    timing: Dict[str, float],
) -> List[Segment]:
    """Recover a brief transient buried in the quiet interval before a vowel.

    Require a decaying, high-frequency attack independent of the vowel rise.
    Keep the measured vowel intact and split only the preceding quiet span.
    """
    if index < 1 or not (
        5 <= timing.get("vot_ms", 0) <= 45
        and timing.get("attack_tilt_db", -100) > -6
        and timing.get("attack_decay_db", 0) > 8
        and timing.get("attack_tail_db", 0) > 0
    ):
        return segments
    quiet = segments[index - 1]
    end = segments[index].start_s
    start = (timing["release_ms"] - 3) / 1000
    if not (quiet.start_s < start and 0.005 <= end - start <= 0.035):
        return segments
    burst = _release_segment(y, sr, start, end)
    if burst is None:
        return segments
    return segments[: index - 1] + [replace(quiet, end_s=start), burst] + segments[index:]


def _release_segment(y: np.ndarray, sr: int, start: float, end: float) -> Optional[Segment]:
    """Represent the measured release interval without rounding to STFT frames."""
    samples = y[int(start * sr) : int(end * sr)]
    spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples))))
    freqs = np.fft.rfftfreq(len(samples), 1 / sr)
    if not spectrum.sum():
        return None
    power = spectrum**2 + 1e-18
    window = int(round(FRAME_MS * sr / 1000))
    reference_power = max(
        1e-16,
        float(
            np.max(
                librosa.feature.rms(
                    y=y, frame_length=window, hop_length=int(round(HOP_MS * sr / 1000))
                )
                ** 2
            )
        ),
    )
    return Segment(
        start_s=start,
        end_s=end,
        label="STOP-BURST",
        voicing="",
        place="",
        ipa=None,
        f0_hz=0,
        f1_hz=0,
        f2_hz=0,
        f3_hz=0,
        voiced_frac=0,
        centroid=float(freqs @ spectrum / spectrum.sum()),
        rms_db=float(10 * np.log10(max(1e-16, np.mean(samples**2)) / reference_power)),
        flatness=float(np.exp(np.mean(np.log(power))) / np.mean(power)),
        cue_values={"recovered_release": 1.0},
        cue_failures=[],
    )


def _anchor_mandarin_stop(
    segments: List[Segment], y: np.ndarray, sr: int, timing: Dict[str, float]
) -> List[Segment]:
    """Apply sub-frame boundaries after coarse merging, before vowel tracking."""
    if not timing.get("release_candidate"):
        return segments
    first = next((seg for seg in segments if seg.label not in ("SIL", "QUIET")), None)
    release = timing["release_ms"]
    if (
        first is None
        or first.label == "STOP-BURST"
        or not -40 <= first.start_s * 1000 - release <= 100
    ):
        return segments
    start = max(0.0, (release - 2) / 1000)
    end = (release + max(4.0, timing["vot_ms"])) / 1000
    if end >= len(y) / sr or (first.label == "VOWEL" and end > first.end_s - 0.025):
        return segments
    burst = _release_segment(y, sr, start, end)
    if burst is None:
        return segments
    # A leading frame overlapping the burst is often the start of a vowel.
    # Keep the rest of that vowel and all following segments intact.
    prefix = [
        replace(seg, end_s=min(start, seg.end_s))
        for seg in segments
        if seg.start_s < start and seg.label in ("SIL", "QUIET") and seg.start_s < first.start_s
    ]
    if prefix:
        prefix[-1].end_s = start
    elif first.start_s < start:
        burst.start_s = first.start_s
    suffix = [replace(seg, start_s=max(seg.start_s, end)) for seg in segments if seg.end_s > end]
    return prefix + [burst] + suffix
