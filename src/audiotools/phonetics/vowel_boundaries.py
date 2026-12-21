"""Split glides and nasal murmurs from vowel spans before formant sampling."""

from __future__ import annotations

from dataclasses import replace
from typing import List, Optional, Tuple

import numpy as np

from audiotools.phonetics.formants import _formant_track
from audiotools.phonetics.place_detection import place_for_approximant, place_for_nasal
from audiotools.phonetics.segment_classifier import (
    NASAL_MURMUR_MAX_F1_HZ,
    PLACE_RULE_CUE,
    _estimate_consonant_ipa,
    _measured_span,
)
from audiotools.phonetics.segment_merging import _ADJACENT_S, _absorb_vowel_fragments
from audiotools.phonetics.segment_types import FrameFeatures, HOP_MS, Segment

# A vowel segment that opens with glide-like formants (/w/: F1 ~260,
# F2 ~450-600; /ɹ/: F1 ~260, F2 ~650-750, F3 ~1300-1800) and then moves
# to a different vowel has a glide inside it: no voicing or loudness step
# marks the boundary, so the other cues miss it.
GLIDE_MAX_F1_HZ = 350.0
GLIDE_MAX_F2_HZ = 900.0
GLIDE_RISE_RATIO = 1.4  # F1 or F2 must climb this much into the vowel
GLIDE_MIN_FRAMES = 3  # 30 ms of glide, and at least as much vowel after


def _internal_murmur(
    span: List[FrameFeatures], preceding: List[FrameFeatures]
) -> Optional[Tuple[int, int]]:
    """Locate a sustained voiced murmur between two brighter vowel regions.

    RMS may barely change through a nasal. Require a loss of upper harmonics
    and a return on both sides, since high vowels also concentrate energy
    below 500 Hz. Frame indices are relative to the vowel.
    """
    start = 0
    for end, frame in enumerate(span):
        if frame.voiced and frame.low_e >= 0.95 and frame.centroid < 1500:
            continue
        if start >= 2 and start + len(preceding) >= 4 and end - start >= 5 and len(span) - end >= 5:
            left, right = (preceding + span[:start])[-4:], span[end : end + 5]
            if all(sum(f.voiced and f.low_e < 0.93 for f in side) >= 2 for side in (left, right)):
                return start, end
        start = end + 1
    return None


def _split_internal_nasals(
    segments: List[Segment], frames: List[FrameFeatures], y: np.ndarray, sr: int, ceiling_hz: int
) -> List[Segment]:
    """Recover a nasal inside a single vowel before sampling its formants."""
    out: List[Segment] = []
    hop = round(HOP_MS * sr / 1000)
    for seg in segments:
        if seg.label != "VOWEL":
            out.append(seg)
            continue
        index = round(seg.start_s * sr / hop)
        span = frames[index : round(seg.end_s * sr / hop)]
        # A coarse boundary near the murmur may leave only a fragment
        # of the preceding vowel in this span.
        preceding: List[FrameFeatures] = []
        if out and out[-1].label == "VOWEL" and seg.start_s - out[-1].end_s < _ADJACENT_S:
            previous_start = round(out[-1].start_s * sr / hop)
            preceding = frames[max(previous_start, index - 4) : index]
        interval = _internal_murmur(span, preceding)
        if interval is None:
            out.append(seg)
            continue
        start, end = interval
        onset, offset = span[start].t, span[end].t
        track = _formant_track(y[int(onset * sr) : int(offset * sr)], sr, ceiling_hz=ceiling_hz)
        valid = track[np.isfinite(track[:, 1])]
        if not len(valid):
            out.append(seg)
            continue
        f1, f2, f3 = np.median(valid, axis=0)
        if f1 > 400:
            out.append(seg)
            continue
        place = place_for_nasal(0.0, float(f2))
        nasal = _measured_span(seg, span[start:end], "NASAL", place, onset, offset)
        nasal.f1_hz, nasal.f2_hz, nasal.f3_hz = float(f1), float(f2), float(f3)
        left = _measured_span(seg, span[:start], "VOWEL", "", seg.start_s, onset)
        if preceding:
            out[-1:] = _absorb_vowel_fragments([out[-1], left])
        else:
            out.append(left)
        out.append(nasal)
        out.append(_measured_span(seg, span[end:], "VOWEL", "", offset, seg.end_s))
    return out


def _split_glide_onsets(
    segments: List[Segment], y: np.ndarray, sr: int, ceiling_hz: int
) -> List[Segment]:
    """Split a leading consonant out of a VOWEL segment.

    The onset (first GLIDE_MIN_FRAMES frames) must have F1 below
    GLIDE_MAX_F1_HZ. With F2 below GLIDE_MAX_F2_HZ it is a /w/ or /ɹ/
    (APPROXIMANT); with a higher F2 and F1 below NASAL_MURMUR_MAX_F1_HZ it
    is nasal murmur (/m/ in "mat"). The boundary is the first frame where
    F1 or F2 (3-frame median) has risen GLIDE_RISE_RATIO above the onset.
    A plain /u/ or /i/ also starts with a low F1 but stays there, so it is
    not split.
    """
    out: List[Segment] = []
    hop_s = HOP_MS / 1000.0
    k = GLIDE_MIN_FRAMES
    for s in segments:
        if s.label != "VOWEL":
            out.append(s)
            continue
        a = max(0, int(s.start_s * sr))
        b = min(len(y), int(s.end_s * sr))
        track = _formant_track(y[a:b], sr, ceiling_hz=ceiling_hz)
        if len(track) < 2 * k or np.isnan(track[:k, :2]).any():
            out.append(s)
            continue
        f1_on = float(np.median(track[:k, 0]))
        f2_on = float(np.median(track[:k, 1]))
        if f1_on >= GLIDE_MAX_F1_HZ:
            out.append(s)
            continue
        if f2_on < GLIDE_MAX_F2_HZ:
            kind = "APPROXIMANT"
        elif f1_on < NASAL_MURMUR_MAX_F1_HZ:
            kind = "NASAL"
        else:
            out.append(s)
            continue
        split = None
        for i in range(k, len(track) - k + 1):
            win = track[i - 1 : i + 2, :2]
            if np.isnan(win).any():
                continue
            f1_now, f2_now = np.median(win[:, 0]), np.median(win[:, 1])
            if f1_now >= GLIDE_RISE_RATIO * f1_on or f2_now >= GLIDE_RISE_RATIO * f2_on:
                split = i
                break
        if split is None:
            out.append(s)
            continue
        glide = track[:split]
        f2_g = float(np.nanmedian(glide[:, 1]))
        f3_vals = glide[:, 2][glide[:, 2] > 0]
        f3_g = float(np.median(f3_vals)) if len(f3_vals) else 0.0
        t_split = s.start_s + split * hop_s
        if kind == "APPROXIMANT":
            place = place_for_approximant(f2_g, f3_g)
        else:
            place = place_for_nasal(0.0, f2_g)
        out.append(
            replace(
                s,
                end_s=t_split,
                label=kind,
                voicing="voiced",
                place=place,
                ipa=_estimate_consonant_ipa(kind, "voiced", place) or None,
                f1_hz=f1_on,
                f2_hz=f2_g,
                f3_hz=f3_g,
                cue_values={},
                cue_failures=[],
            )
        )
        out.append(replace(s, start_s=t_split, cue_values={}, cue_failures=[]))
    return out


def _split_pre_stop_nasals(
    segments: List[Segment], frames: List[FrameFeatures], sr: int
) -> List[Segment]:
    """Find a nasal murmur inside a voiced span before a stop closure."""
    result: List[Segment] = []
    hop = round(HOP_MS * sr / 1000)
    for i, seg in enumerate(segments):
        result.append(seg)
        if seg.label not in ("VOWEL", "APPROXIMANT") or seg.duration_ms() < 140:
            continue
        # The vowel and nasal can have nearly identical RMS. Look for
        # a sustained loss of upper harmonics before a separate release.
        if i + 2 >= len(segments) or segments[i + 1].label not in ("QUIET", "SIL"):
            continue
        stop = segments[i + 2]
        if stop.label != "STOP-BURST" or stop.start_s - seg.end_s > 0.12:
            continue
        start = round(seg.start_s * sr / hop)
        end = min(len(frames), round(seg.end_s * sr / hop))
        split = end
        while split > start:
            f = frames[split - 1]
            if f.low_e < 0.93 or f.centroid > 1250 or not f.voiced:
                break
            split -= 1
        if end - split < 5 or split - start < 6:
            continue
        if sum(f.low_e < 0.55 and f.voiced for f in frames[start:split]) < 4:
            continue
        # A compact mid-frequency release favors a velar over a dental.
        if stop.ipa == "t" and stop.cue_values.get("ratio_2_4_vs_4_8", 0) > 2:
            stop.place, stop.ipa = "velar", "k"
            stop.cue_values[PLACE_RULE_CUE] = 1.0
        if stop.place not in ("velar", "alveolar", "bilabial"):
            continue
        for a, b, label in ((start, split, "VOWEL"), (split, end, "NASAL")):
            span = frames[a:b]
            place = stop.place if label == "NASAL" else ""
            part = _measured_span(
                seg,
                span,
                label,
                place,
                seg.start_s if a == start else frames[a].t,
                seg.end_s if b == end else frames[b].t,
            )
            if a == start:
                result[-1] = part
            else:
                result.append(part)
    return result
