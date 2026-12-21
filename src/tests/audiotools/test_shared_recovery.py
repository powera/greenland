"""Shared acoustic recovery, independent of the word and the speaker."""

from dataclasses import replace
from unittest.mock import patch

import numpy as np
import pytest

from audiotools.phonetics import medial_recovery, onset_recovery, segment_merging, vowel_boundaries
from audiotools.phonetics.segment_types import FrameFeatures, Segment

SR = 16000


def vowel(start: float, end: float) -> Segment:
    return Segment(
        start, end, "VOWEL", "voiced", "", "a", 150, 500, 1500, 2500, -6, 1, 0, 0, {}, []
    )


@pytest.mark.parametrize("language", ["es", "fr", "lt"])
def test_recover_stop_across_vowel_fragment(language: str) -> None:
    waveform = np.sin(2 * np.pi * 3500 * np.arange(SR // 5) / SR)
    spans = [vowel(0, 0.04), vowel(0.04, 0.2)]
    cues = dict(
        onset_ms=0.0, hf_lead_ms=4.0, hf_attack_lead_ms=20.0, lf_rise_ms=25.0, hf_minus_lf_db=-10.0
    )

    def recover(parts: list[Segment]) -> list[Segment]:
        with patch.object(onset_recovery, "onset_cues", return_value=cues):
            return onset_recovery._recover_initial_onset(parts, waveform, SR, language)

    result = recover(spans)
    assert [s.label for s in result] == ["STOP-BURST", "VOWEL"]
    assert result[0].end_s == result[1].start_s == 0.025
    assert result[1].end_s == 0.2
    assert spans[0].end_s == 0.04
    assert recover(spans[:1]) == spans[:1]
    separated = [spans[0], vowel(0.08, 0.2)]
    assert recover(separated) == separated
    consonant = [spans[0], replace(spans[1], label="NASAL")]
    assert recover(consonant) == consonant
    cues["hf_attack_lead_ms"] = 3.0
    assert recover(spans) == spans
    cues["hf_lead_ms"] = 10.0
    assert recover(spans)[0].label == "STOP-BURST"


def frames_with_murmur() -> list[FrameFeatures]:
    base = FrameFeatures(0, -6, True, 150, *([0.0] * 14))
    return [
        (
            replace(base, t=i / 100, low_e=0.99, centroid=800)
            if 10 <= i < 17
            else replace(base, t=i / 100, low_e=0.6, centroid=2000)
        )
        for i in range(30)
    ]


@pytest.mark.parametrize("f2, symbol", [(1100, "m"), (1750, "n")])
@pytest.mark.parametrize("fragment", [True, False])
def test_murmur_at_constant_rms(f2: int, symbol: str, fragment: bool) -> None:
    frames = frames_with_murmur()
    spans = [vowel(0, 0.07), vowel(0.07, 0.3)] if fragment else [vowel(0, 0.3)]
    track = np.array([[280, f2, 2600]], dtype=float)
    with patch.object(vowel_boundaries, "_formant_track", return_value=track):
        result = vowel_boundaries._split_internal_nasals(spans, frames, np.zeros(4800), SR, 5000)
    assert [s.label for s in result] == ["VOWEL", "NASAL", "VOWEL"]
    assert result[1].ipa == symbol
    assert result[0].end_s == result[1].start_s == 0.1
    assert result[1].end_s == result[2].start_s == 0.17
    assert result[1].centroid == 800
    assert result[2].centroid == 2000
    assert spans[-1].end_s == 0.3


def test_murmur_requires_voicing_duration_and_spectral_contrast() -> None:
    frames = frames_with_murmur()
    detect = vowel_boundaries._internal_murmur
    assert detect(frames, []) == (10, 17)
    assert detect(frames[:14] + frames[17:], []) is None
    assert detect(frames[:17], []) is None
    assert detect(frames[10:], []) is None
    assert detect([replace(f, low_e=0.98, centroid=700) for f in frames], []) is None
    frames[13].voiced = False
    assert detect(frames, []) is None


def test_initial_fragment_preserves_independently_measured_burst() -> None:
    attack = replace(vowel(0, 0.01), label="STOP-BURST", ipa="b", centroid=450)
    nasal = replace(vowel(0.01, 0.10), label="NASAL", ipa="n")
    merged = segment_merging._opening_fragments([attack, nasal])
    assert merged == [replace(nasal, start_s=0)]
    measured = replace(attack, cue_values={"recovered_release": 1.0})
    assert segment_merging._opening_fragments([measured, nasal]) == [measured, nasal]


@pytest.mark.parametrize("place, symbol", [("bilabial", "m"), ("alveolar", "n"), ("velar", "ŋ")])
def test_pre_stop_nasal_requires_a_closure_and_murmur(place: str, symbol: str) -> None:
    frames = [replace(f, low_e=0.3) if i < 10 else f for i, f in enumerate(frames_with_murmur())]
    nucleus = vowel(0, 0.17)
    gap = replace(vowel(0.17, 0.22), label="QUIET", ipa=None)
    release = replace(vowel(0.22, 0.24), label="STOP-BURST", ipa=None, place=place)
    spans = [nucleus, gap, release]
    split = vowel_boundaries._split_pre_stop_nasals
    result = split(spans, frames, SR)
    assert [s.label for s in result] == ["VOWEL", "NASAL", "QUIET", "STOP-BURST"]
    assert result[1].ipa == symbol
    assert result[1].start_s == result[0].end_s == 0.1
    assert result[1].end_s == gap.start_s
    assert split([nucleus, release], frames, SR) == [nucleus, release]
    assert split(spans, [replace(f, low_e=0.3) for f in frames], SR) == spans


@pytest.mark.parametrize(
    "centroid, high, expected", [(2600, 0.03, "p"), (4000, 0.08, "t"), (2600, 0.08, None)]
)
def test_release_after_s_requires_consistent_bands(
    centroid: float, high: float, expected: str | None
) -> None:
    frames = frames_with_murmur()
    frames[15] = replace(frames[15], rms_db=-19, flatness=0.02, centroid=centroid, e_4_8k=high)
    spans = [
        replace(vowel(0, 0.09), label="FRICATIVE", ipa="s"),
        replace(vowel(0.09, 0.15), label="QUIET", ipa=None),
        vowel(0.15, 0.30),
    ]
    result = medial_recovery._split_vowel_releases(spans, frames, SR)
    if expected is None:
        assert result == spans
    else:
        assert [s.ipa for s in result] == ["s", None, expected, "a"]
        assert result[2].end_s == result[3].start_s == 0.16


def test_voiced_closure_needs_an_independent_release() -> None:
    spans = [vowel(0, 0.10), replace(vowel(0.10, 0.15), label="NASAL", ipa="m"), vowel(0.15, 0.30)]
    frames = frames_with_murmur()
    for i in range(10, 15):
        frames[i] = replace(frames[i], rms_db=-16, centroid=500)
    split = medial_recovery._split_vowel_releases
    assert split(spans, frames, SR) == spans
    frames[15] = replace(frames[15], rms_db=-16, centroid=2600, flatness=0.03, e_4_8k=0.06)
    result = split(spans, frames, SR)
    assert [s.ipa for s in result] == ["a", "d", "a"]
    assert result[1].start_s == 0.1
    assert result[1].end_s == result[2].start_s == 0.16
