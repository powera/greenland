"""Language-specific refinements (German, Dutch, Portuguese)."""

from __future__ import annotations

from typing import List

import numpy as np

from audiotools.phonetics.segment_classifier import _estimate_consonant_ipa, _measured_span
from audiotools.phonetics.segment_types import FrameFeatures, HOP_MS, Segment


def _german_transitions(
    segments: List[Segment], frames: List[FrameFeatures], sr: int
) -> List[Segment]:
    """Separate sustained nasal murmur and the following breath from a vowel."""
    hop = round(HOP_MS * sr / 1000)
    out: List[Segment] = []
    for i, seg in enumerate(segments):
        previous = out[-1] if out else None
        out.append(seg)
        if not previous:
            continue
        start = round(seg.start_s * sr / hop)
        end = min(len(frames), round(seg.end_s * sr / hop))
        if (
            previous.label == "STOP-BURST"
            and seg.ipa == "w"
            and i + 1 < len(segments)
            and segments[i + 1].label == "FRICATIVE"
            and seg.cue_values.get("antiformant_hz", 0) > 0
            and sum(f.voiced and f.low_e > 0.99 and f.centroid < 600 for f in frames[start:end])
            >= 5
        ):
            seg.label, seg.place, seg.ipa = "NASAL", "alveolar", "n"
            seg.cue_values["syllabic_murmur"] = 1.0
        if previous.label != "NASAL" or seg.label != "VOWEL" or end - start < 14:
            continue
        # A short broadband interval can stay marked voiced by the pitch
        # tracker when it sits between a nasal and a strongly voiced vowel.
        noise = [
            j
            for j in range(start, min(start + 11, end - 6))
            if frames[j].low_e < 0.35 and frames[j].centroid > 2400
        ]
        if len(noise) < 4 or noise[-1] - noise[0] + 1 != len(noise):
            continue
        cut = noise[-1] + 1
        if np.mean([f.centroid for f in frames[cut : cut + 6]]) > 1600:
            continue
        out[-1:] = [
            _measured_span(
                seg,
                frames[start:cut],
                "FRICATIVE",
                "glottal",
                seg.start_s,
                frames[cut].t,
            ),
            _measured_span(seg, frames[cut:end], "VOWEL", "", frames[cut].t, seg.end_s),
        ]
    return out


def _refine_word_edges(segments: List[Segment], language: str) -> None:
    """Recheck edge phones for the provisional European inventories.

    Retain the original intervals for inspection, including release noise
    that should not contribute a second IPA symbol to the transcription.
    """
    speech = [s for s in segments if s.label not in ("SIL", "QUIET")]
    if len(speech) < 2:
        return
    _refine_initial(speech[0], speech[1], language)
    _refine_final(speech[-2], speech[-1], language)


def _refine_initial(first: Segment, following: Segment, language: str) -> None:
    cues = first.cue_values
    if (
        first.label == "NASAL"
        and following.label == "VOWEL"
        and first.voiced_frac >= 0.7
        and first.centroid > 2000
        and first.rms_db < -11
        and 0 < first.f2_hz < 2000
    ):
        # The nasal/fricative distinction is still uncertain. Flag this
        # for review without replacing the phone in the transcription.
        first.cue_failures.append("possible_labiodental_fricative")
        return
    if (
        language == "nl"
        and first.ipa == "h"
        and first.duration_ms() >= 75
        and first.flatness > 0.1
        and cues.get("noise_peak_hz", 0) >= 1600
    ):
        # Broad Dutch onset transcription; the surface realization may devoice.
        first.place, first.voicing = "velar", "voiced"
        first.ipa = _estimate_consonant_ipa(first.label, first.voicing, first.place)


def _refine_final(previous: Segment, last: Segment, language: str) -> None:
    if last.label != "FRICATIVE":
        return
    if (last.ipa == "h" and last.duration_ms() <= 30) or (
        last.ipa == "θ"
        and previous.ipa == "t"
        and last.start_s - previous.end_s < 0.015
        and last.duration_ms() <= 70
    ):
        last.ipa = None
        last.cue_failures.append("short_final_noise")
        return
    if (
        language in ("de", "nl")
        and last.ipa == "h"
        and last.duration_ms() >= 75
        and last.flatness > 0.1
    ):
        last.place, last.voicing = "velar", "voiceless"
    elif (
        last.ipa in ("z", "ʒ")
        and last.duration_ms() >= 120
        and last.voiced_frac < 0.2
        # Weak high-frequency noise may instead be a diffuse /f/.
        and (last.ipa != "z" or last.rms_db > -13)
    ):
        # A brief voice bar at the vowel boundary shouldn't voice a
        # sustained, otherwise unvoiced sibilant.
        last.voicing = "voiceless"
        if language == "pt":
            last.place = "post-alveolar"
        elif language == "de" and last.ipa == "ʒ" and last.rms_db < -14 and last.flatness > 0.07:
            last.place = "palatal"
    else:
        return
    last.ipa = _estimate_consonant_ipa(last.label, last.voicing, last.place)


def _german_secondary_release(segments: List[Segment]) -> None:
    """Drop the IPA of a second release spike inside one aspiration interval.

    Multiple release spikes inside one aspiration interval do not imply a
    second stop. Keep the spike visible in the timeline.
    """
    active = [s for s in segments if s.label not in ("SIL", "QUIET")]
    if len(active) < 3:
        return
    initial, echo, breath = active[:3]
    if (
        initial.ipa == "k"
        and echo.ipa == "t"
        and breath.ipa == "h"
        and echo.duration_ms() < 15
        and echo.end_s - initial.start_s < 0.04
        and breath.start_s - echo.end_s < 0.03
        and initial.cue_values.get("vot_ms", 0) > 90
    ):
        echo.ipa = None
        echo.cue_failures.append("secondary_release")
