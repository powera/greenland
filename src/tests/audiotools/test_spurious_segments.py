"""Creak voicing recovery, one-frame fragments and misplaced /h/."""

from dataclasses import replace

from audiotools.phonetics.frame_features import _recover_creaky_voicing
from audiotools.phonetics.segment_classifier import (
    _absorb_frame_fragments,
    _drop_misplaced_h,
)
from audiotools.phonetics.segment_types import FrameFeatures, Segment

QUIET_FLOOR = -22.0


def frame(t: float, rms_db: float, voiced: bool, flatness: float) -> FrameFeatures:
    return FrameFeatures(
        t, rms_db, voiced, 100.0 if voiced else 0.0, 0.5, 0.5, 0.0, 1200.0, flatness,
        0.05, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
    )  # fmt: skip


def segment(start: float, end: float, label: str, ipa: str | None = None) -> Segment:
    return Segment(start, end, label, "", "", ipa, 0, 500, 1500, 2500, -8, 1, 0.003, 1200, {}, [])


def test_creak_after_vowel_is_voiced() -> None:
    frames = [
        frame(0.00, -2, True, 0.002),
        frame(0.01, -3, False, 0.003),
        frame(0.02, -9, False, 0.004),
    ]
    assert _recover_creaky_voicing(frames, QUIET_FLOOR) == 2
    assert all(f.voiced for f in frames)
    assert frames[1].f0_hz == 0.0


def test_noise_and_quiet_frames_stay_unvoiced() -> None:
    frames = [
        frame(0.00, -2, True, 0.002),
        frame(0.01, -10, False, 0.05),  # /s/-like noise breaks the chain
        frame(0.02, -10, False, 0.003),  # tonal, but no longer connected
        frame(0.03, -30, False, 0.001),  # below the quiet floor
    ]
    assert _recover_creaky_voicing(frames, QUIET_FLOOR) == 0
    assert [f.voiced for f in frames] == [True, False, False, False]


def test_tonal_run_before_voicing_is_recovered() -> None:
    frames = [
        frame(0.00, -15, False, 0.004),
        frame(0.01, -5, False, 0.003),
        frame(0.02, -1, True, 0.002),
    ]
    assert _recover_creaky_voicing(frames, QUIET_FLOOR) == 2


def test_fragment_joins_nearest_neighbour() -> None:
    vowel = segment(0.10, 0.20, "VOWEL", "æ")
    piece = replace(segment(0.20, 0.21, "FRICATIVE", "h"), rms_db=-9, flatness=0.004)
    burst = replace(segment(0.21, 0.24, "STOP-BURST", "t"), rms_db=-20, flatness=0.1, centroid=4000)
    result = _absorb_frame_fragments([vowel, piece, burst])
    assert [(s.label, s.ipa) for s in result] == [("VOWEL", "æ"), ("STOP-BURST", "t")]
    assert result[0].end_s == 0.21 and result[0].f1_hz == 500


def test_isolated_fragment_becomes_quiet() -> None:
    spans = [
        segment(0.0, 0.1, "SIL"),
        segment(0.1, 0.11, "VOWEL", "u"),
        segment(0.11, 0.2, "QUIET"),
    ]
    assert [s.label for s in _absorb_frame_fragments(spans)] == ["SIL", "QUIET", "QUIET"]


def test_bursts_and_longer_segments_are_kept() -> None:
    spans = [
        segment(0.0, 0.1, "VOWEL", "a"),
        segment(0.1, 0.11, "STOP-BURST", "t"),
        segment(0.11, 0.14, "NASAL", "n"),
    ]
    assert _absorb_frame_fragments(spans) == spans


def test_initial_h_before_vowel_is_kept() -> None:
    spans = [
        segment(0.0, 0.09, "QUIET"),
        segment(0.09, 0.14, "FRICATIVE", "h"),
        segment(0.14, 0.3, "VOWEL", "ʌ"),
    ]
    assert _drop_misplaced_h(spans, "en") == spans


def test_h_before_closure_is_quiet() -> None:
    spans = [
        segment(0.1, 0.2, "VOWEL", "æ"),
        segment(0.2, 0.25, "FRICATIVE", "h"),
        segment(0.25, 0.34, "SIL"),
        segment(0.34, 0.38, "STOP-BURST", "k"),
    ]
    result = _drop_misplaced_h(spans, "en")
    assert [(s.label, s.ipa) for s in result] == [
        ("VOWEL", "æ"),
        ("QUIET", None),
        ("SIL", None),
        ("STOP-BURST", "k"),
    ]


def test_release_tail_and_aspiration_join_the_stop() -> None:
    final = [segment(0.3, 0.32, "STOP-BURST", "k"), segment(0.32, 0.37, "FRICATIVE", "h")]
    assert [(s.ipa, s.end_s) for s in _drop_misplaced_h(final, "en")] == [("k", 0.37)]
    initial = [
        segment(0.0, 0.03, "STOP-BURST", "t"),
        segment(0.03, 0.08, "FRICATIVE", "h"),
        segment(0.08, 0.2, "VOWEL", "æ"),
    ]
    assert [(s.ipa, s.end_s) for s in _drop_misplaced_h(initial, "en")] == [("t", 0.08), ("æ", 0.2)]


def test_languages_that_rename_h_are_untouched() -> None:
    spans = [segment(0.1, 0.2, "VOWEL", "ɛ"), segment(0.2, 0.28, "FRICATIVE", "h")]
    assert _drop_misplaced_h(spans, "fr") == spans
