"""Shared evidence for approximants and nasals."""

from dataclasses import replace

from audiotools.phonetics.ipa_symbols import has_low_f3
from audiotools.phonetics.segment_classifier import _sonorant_cues
from audiotools.phonetics.segment_types import Segment


def test_relative_f3_requires_valid_formants() -> None:
    nasal = Segment(
        0, 0.1, "NASAL", "voiced", "alveolar", "n", 110, 250, 1400, 2100, -10, 1, 0, 500, {}, []
    )
    missing = replace(nasal, f3_hz=0, cue_values={})
    _sonorant_cues([nasal, missing])
    assert nasal.cue_values == {"f3_f2_gap_hz": 700}
    assert not missing.cue_values
    vowels = [replace(nasal, label="VOWEL", f3_hz=f3, cue_values={}) for f3 in (0, 2400, 2600)]
    liquid = replace(nasal, label="APPROXIMANT", cue_values={})
    _sonorant_cues([*vowels, liquid])
    assert liquid.cue_values == {"f3_f2_gap_hz": 700, "f3_drop_hz": 400}


def test_low_f3_requires_ordered_formants() -> None:
    assert has_low_f3(1200, 1800)
    assert not has_low_f3(0, 1800)
    assert not has_low_f3(1850, 1800)
    assert not has_low_f3(1200, 2700)
