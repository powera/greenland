"""Synthetic boundary checks using the same waveform across contexts."""

from dataclasses import replace

import numpy as np
import pytest

from audiotools.phonetics.frame_features import _voiced_valleys
from audiotools.phonetics.medial_recovery import recover_medial_releases
from audiotools.phonetics.segment_types import FrameFeatures, Segment

SR = 16000


def segment(start: float, end: float, label: str, ipa: str | None) -> Segment:
    return Segment(start, end, label, "voiced", "", ipa, 0, 0, 0, 0, -8, 1, 0, 0, {}, [])


def vowel_signal() -> np.ndarray:
    time = np.arange(SR * 3 // 10) / SR
    return np.sin(2 * np.pi * 200 * time) * ((time < 0.10) | (time >= 0.18))


@pytest.mark.parametrize("prior", ["VOWEL", "NASAL", "FRICATIVE"])
def test_weak_release_before_vowel(prior: str) -> None:
    spans = [
        segment(0, 0.10, prior, "a"),
        segment(0.10, 0.18, "QUIET", None),
        segment(0.18, 0.30, "VOWEL", "i"),
    ]
    waveform = vowel_signal()
    assert recover_medial_releases(spans, waveform, SR) == spans
    waveform[2640:2768] = 0.07 * np.sin(2 * np.pi * 4800 * np.arange(128) / SR)
    result = recover_medial_releases(spans, waveform, SR)
    assert [s.label for s in result] == [prior, "QUIET", "STOP-BURST", "VOWEL"]
    assert result[2].start_s == pytest.approx(0.165, abs=0.003)
    assert result[2].cue_values["hf_lead_ms"] > 5
    assert result[2].ipa and result[3].ipa == "i"
    assert all(a.end_s == b.start_s for a, b in zip(result, result[1:]))
    assert spans[1].end_s == 0.18
    assert recover_medial_releases(result, waveform, SR) == result
    assert recover_medial_releases(spans[1:], waveform, SR) == spans[1:]


def test_sustained_hiss_requires_medial_closure_and_following_vowel() -> None:
    stop = replace(segment(0.15, 0.23, "STOP-BURST", "k"), place="velar", voicing="voiceless")
    spans = [
        segment(0, 0.10, "VOWEL", "a"),
        segment(0.10, 0.15, "QUIET", None),
        stop,
        segment(0.23, 0.30, "VOWEL", "i"),
    ]
    waveform = vowel_signal()
    waveform[2400:3680] = 0.25 * np.sin(2 * np.pi * 1600 * np.arange(1280) / SR)
    assert recover_medial_releases(spans, waveform, SR) == spans
    waveform[2720:3680] = 0.25 * np.sin(2 * np.pi * 6500 * np.arange(960) / SR)
    assert recover_medial_releases(spans[:-1], waveform, SR) == spans[:-1]
    assert recover_medial_releases(spans[1:], waveform, SR) == spans[1:]
    result = recover_medial_releases(spans, waveform, SR)
    assert [s.ipa for s in result] == ["a", None, "k", "s", "i"]
    assert result[2].end_s == result[3].start_s == pytest.approx(0.17)
    assert result[2].centroid < result[3].centroid


def test_valley_needs_two_voiced_flanks() -> None:
    frame = FrameFeatures(0, -3, True, 150, *([0.0] * 14))
    frames = [replace(frame, t=i / 100, rms_db=-15 if 9 <= i < 13 else -3) for i in range(22)]
    assert _voiced_valleys(frames, [0, 22], -22) == [0, 9, 13, 22]
    assert _voiced_valleys(frames, [0, 10, 22], -22) == [0, 10, 22]
    quiet = [replace(f, rms_db=f.rms_db - 30) for f in frames]
    assert _voiced_valleys(quiet, [0, 22], -22) == [0, 22]
    frames[10].voiced = False
    assert _voiced_valleys(frames, [0, 22], -22) == [0, 22]
    flat = [replace(f, rms_db=-5, voiced=True) for f in frames]
    assert _voiced_valleys(flat, [0, 22], -22) == [0, 22]
