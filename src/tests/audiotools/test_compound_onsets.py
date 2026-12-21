"""Compound onset scores without TTS, filenames or language hints."""

import numpy as np
import pytest

from audiotools.phonetics.compound_onsets import (
    HYPOTHESES,
    OnsetModel,
    OnsetTrack,
    VoicingProfile,
    onset_track,
    resolve_stop_voicing,
)


def test_trajectory_preserves_order_and_ignores_gain() -> None:
    time = np.arange(4800) / 16000
    samples = np.sin(2 * np.pi * 180 * time) + 0.3 * np.sin(2 * np.pi * 3100 * time)
    samples[1600:] += np.sin(2 * np.pi * 1800 * time[1600:])
    first = onset_track(np.pad(samples, (800, 0)))
    soft = onset_track(np.pad(samples * 0.1, (1600, 0)))
    assert soft.activity_ms == pytest.approx(first.activity_ms + 50, abs=2)
    assert first.attack_db is not None and soft.attack_db is not None
    assert first.attack_db.shape == (5,)
    np.testing.assert_allclose(first.attack_db, soft.attack_db, atol=1e-5)
    assert first.frames.shape == (36, 12)
    assert np.isfinite(first.frames).all()
    assert first.frames[-5:, 3].mean() > first.frames[:5, 3].mean() + 15
    np.testing.assert_allclose(first.frames[:, :7], soft.frames[:, :7], atol=1)
    for bad in (np.zeros(2000), np.ones((400, 2)), np.ones(100), np.full(2000, np.nan)):
        with pytest.raises(ValueError):
            onset_track(bad)


def test_order_resolves_equal_means_and_penalty_discourages_compounds() -> None:
    rng = np.random.default_rng(31)
    tracks = {name: OnsetTrack(0, rng.normal(size=(36, 12))) for name in HYPOTHESES}
    tracks["l"] = OnsetTrack(0, tracks["bl"].frames[::-1])
    rows = list(tracks.items())
    mean = OnsetModel.fit(rows, mean_only=True, shared=False)
    trajectory = OnsetModel.fit(rows, shared=False)
    assert mean.rank(tracks["bl"])["bl"] < mean.rank(tracks["bl"])["l"]
    assert next(iter(trajectory.rank(tracks["bl"]))) == "bl"
    assert next(iter(trajectory.rank(tracks["l"]))) == "l"
    with pytest.raises(ValueError):
        OnsetModel.fit(rows[1:])


def test_shared_liquid_contrast_and_stop_timing() -> None:
    rng = np.random.default_rng(2)
    rows = [(name, OnsetTrack(0, rng.normal(size=(36, 12)))) for name in HYPOTHESES]
    model = OnsetModel.fit(rows)
    weights = dict(zip(HYPOTHESES, model.weights))
    np.testing.assert_allclose(
        weights["bl"] - weights["br"], weights["pl"] - weights["pr"], atol=1e-10
    )
    assert resolve_stop_voicing("pl", 10) == "bl"
    assert resolve_stop_voicing("br", 70) == "pr"
    assert resolve_stop_voicing("bl", None) == "bl"
    assert resolve_stop_voicing("l", 4) == "l"


def test_contrasts_retain_low_frequency_lead_in_and_ignore_gain() -> None:
    time = np.arange(4800) / 16000
    speech = np.sin(2 * np.pi * 180 * time) + 0.3 * np.sin(2 * np.pi * 3100 * time)
    lead = 0.01 * np.sin(2 * np.pi * 150 * time[:1600])
    quiet = onset_track(np.pad(speech, (1600, 0)))
    voiced = onset_track(np.concatenate((lead, speech)))
    softer = onset_track(np.concatenate((lead, speech)) * 0.1)
    assert quiet.activity_ms == voiced.activity_ms
    assert quiet.contrasts is not None and voiced.contrasts is not None
    assert softer.contrasts is not None
    np.testing.assert_allclose(voiced.contrasts, softer.contrasts, atol=1e-5)
    assert np.max(abs(quiet.contrasts - voiced.contrasts)) > 20


def test_transition_distinguishes_spectral_change_from_volume() -> None:
    frames = np.tile(np.linspace(-30, 0, 36)[:, None], (1, 12))
    track = OnsetTrack(0, frames)
    np.testing.assert_allclose(track.transition_db(), 0)
    frames[20:, 3] += 12
    np.testing.assert_allclose(track.transition_db(), [0, 0, 12, 0])


def test_transition_model_uses_attack_during_fit_and_prediction() -> None:
    rows = [
        (label, OnsetTrack(0, np.zeros((36, 12)), attack_db=vector))
        for label, vector in zip(HYPOTHESES, np.eye(len(HYPOTHESES)))
    ]
    model = OnsetModel.fit(rows, shared=False, transitions=True)
    for label, track in rows:
        assert next(iter(model.rank(track))) == label
    with pytest.raises(ValueError, match="Missing release"):
        model.rank(OnsetTrack(0, np.zeros((36, 12))))
    with pytest.raises(ValueError, match="ordered"):
        OnsetModel.fit(rows, mean_only=True, transitions=True)


def test_prevoicing_requires_a_low_band_above_the_floor() -> None:
    time = np.arange(4800) / 16000
    speech = np.sin(2 * np.pi * 180 * time) + 0.3 * np.sin(2 * np.pi * 3100 * time)
    lead = 0.06 * np.sin(2 * np.pi * 150 * time[:1600])
    assert onset_track(np.pad(speech, (1600, 0))).prevoiced is False
    for gain in (0.1, 1):
        assert onset_track(gain * np.concatenate((lead, speech))).prevoiced is True


def test_voice_specific_cue_preserves_liquids_and_handles_missing_evidence() -> None:
    frames = np.zeros((36, 12))
    voiced = OnsetTrack(0, frames, 8, prevoiced=True)
    plain = OnsetTrack(0, frames, 8, prevoiced=False)
    unknown = OnsetTrack(0, frames)
    profile = VoicingProfile.fit([voiced, plain, voiced, unknown])
    assert profile.uses_prevoicing
    assert profile.resolve("pr", voiced) == "br"
    assert profile.resolve("bl", plain) == "pl"
    assert profile.resolve("l", voiced) == "l"
    assert profile.resolve("p", voiced) == "b"
    assert profile.resolve("pl", unknown) == "pl"
    assert profile.stop(unknown) is None
    for examples in ([voiced, voiced], [voiced, plain, plain]):
        fallback = VoicingProfile.fit(examples)
        assert not fallback.uses_prevoicing
        assert fallback.resolve("pl", plain) == "bl"
        assert fallback.resolve("br", OnsetTrack(0, frames, 45)) == "pr"
