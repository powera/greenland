"""Experimental word-onset hypotheses, independent of hard segment boundaries."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from audiotools.phonetics.formants import _formant_track
from audiotools.phonetics.onset_features import (
    SAMPLE_RATE,
    SAMPLES_PER_MS,
    _frames,
    _periodicity,
    _stop_burst,
    locate_samples,
)
from audiotools.phonetics.spectral import power_spectra

# 5 ms sampling preserves short release transients. The longer channels
# describe the subsequent murmur, liquid and transition into the vowel.
STEP_MS = 5
SPAN_MS = 180
BANDS = (60, 400, 1000, 1600, 2400, 3500, 5000, 8000)


@dataclass(frozen=True)
class OnsetTrack:
    activity_ms: int
    frames: np.ndarray
    vot_ms: int | None = None
    contrasts: np.ndarray | None = None
    attack_db: np.ndarray | None = None
    prevoiced: bool | None = None

    def transition_db(self) -> np.ndarray:
        """Change in 400–3500 Hz energy relative to the lowest band.

        Compare 15–65 ms to 120–175 ms. Subtracting the bass level in each
        frame suppresses a uniform volume ramp across all frequencies.
        """
        relative = self.frames[:, 1:5] - self.frames[:, :1]
        return np.asarray(relative[24:35].mean(axis=0) - relative[3:13].mean(axis=0))


def _attack_db(samples: np.ndarray, left: int) -> np.ndarray:
    """Compare peak release energy (-4 to +12 ms) to the preceding 20 ms.

    Use five bands with edges at 125, 625, 1250, 2500, 4000 and 8000 Hz.
    Retain a short margin for releases before the sustained activity trigger.
    """
    before = 30 * SAMPLES_PER_MS
    signal = np.pad(
        samples[max(0, left - before) : left + 90 * SAMPLES_PER_MS], (max(0, before - left), 0)
    )
    power = power_spectra(_frames(signal, 5)[:120], 128)
    bands = np.add.reduceat(power, [1, 5, 10, 20, 32], axis=1)
    levels = 10 * np.log10(bands / max(bands.sum(axis=1).max(), 1e-16) + 1e-7)
    return np.asarray(levels[26:42].max(axis=0) - levels[:20].mean(axis=0))


def _band_levels(signal: np.ndarray, window_ms: int) -> np.ndarray:
    """Power in eight bands at 2 ms intervals, relative to the local peak."""
    spectrum = power_spectra(_frames(signal, window_ms)[::2], 256)
    # 62.5 Hz bins. Split the low harmonics more finely than the upper bands.
    bands = np.add.reduceat(spectrum, [1, 7, 12, 18, 26, 38, 56, 80], axis=1)
    return np.asarray(10 * np.log10(bands / max(bands.sum(axis=1).max(), 1e-16) + 1e-7))


def _contrasts(
    samples: np.ndarray, left: int, release: int, voiced: int | None
) -> tuple[np.ndarray, bool]:
    """Retain the lead-in and measure two time scales around first activity.

    Times are relative to activity. A burst can precede the sustained signal.
    The later windows measure movement without assuming a liquid/vowel cut.
    """
    before = 100 * SAMPLES_PER_MS
    after = 250 * SAMPLES_PER_MS
    signal = np.pad(
        samples[max(0, left - before) : left + after],
        (max(0, before - left), max(0, left + after - len(samples))),
    )
    slow = _band_levels(signal, 15)
    fast = _band_levels(signal, 5)

    def region(levels: np.ndarray, start: int, end: int) -> np.ndarray:
        return levels[(100 + start) // 2 : (100 + end) // 2]

    peak = region(fast, -6, 14).max(axis=0)
    following = region(fast, 18, 50).mean(axis=0)
    prior = region(fast, -44, -10).mean(axis=0)
    lead, attack, early, middle, late = [
        region(slow, lo, hi).mean(axis=0)
        for lo, hi in ((-60, -12), (-2, 10), (14, 48), (50, 90), (110, 170))
    ]
    # Cap long delays so missing voicing cannot dominate spectral evidence.
    delay = voiced if voiced is not None else 250
    contrasts = np.concatenate(
        (
            peak,
            peak - following,
            peak - prior,
            following[1:] - following[0],
            region(fast, -4, 16).std(axis=0),
            lead,
            attack,
            early,
            middle,
            late,
            attack - lead,
            attack - early,
            early - late,
            middle - late,
            early[1:] - early[0],
            [np.clip(delay - release, -20, 70), min(delay, 70)],
        )
    )
    # A low-frequency voicing bar precedes many releases. Require both
    # energy above the floor and concentration below 437.5 Hz so silence
    # and broadband lead-in noise cannot qualify on level alone.
    prevoiced = bool(lead[0] > -45 and lead[0] - lead[1] > 15)
    return contrasts, prevoiced


def onset_track(samples: np.ndarray) -> OnsetTrack:
    """Measure mono 16 kHz samples from first activity, independent of gain."""
    if samples.ndim != 1 or not np.isfinite(samples).all():
        raise ValueError("Expected a finite mono signal")
    opening = locate_samples(samples)
    start = opening.offset_ms + opening.activity
    left = start * SAMPLES_PER_MS
    if len(samples) - left < 60 * SAMPLES_PER_MS:
        raise ValueError("Too little speech for an onset trajectory")
    # Edge extension avoids treating a missing tail as a measured closure.
    signal = samples[left : left + SPAN_MS * SAMPLES_PER_MS]
    take = slice(0, len(signal) // SAMPLES_PER_MS, STEP_MS)
    power = power_spectra(_frames(signal, 15)[take], 256)
    frequencies = np.fft.rfftfreq(256, 1 / SAMPLE_RATE)
    bands = np.column_stack(
        [
            power[:, (frequencies >= lo) & (frequencies < hi)].sum(axis=1)
            for lo, hi in zip(BANDS, BANDS[1:])
        ]
    )
    reference = max(float(bands.sum(axis=1).max()), 1e-16)
    levels = 10 * np.log10(bands / reference + 1e-6)
    periodicity = _periodicity(_frames(signal, 26)[take])
    fast = power_spectra(_frames(signal, 5)[take], 128)[:, 20:].sum(axis=1)
    transient = 10 * np.log10(fast / reference + 1e-6)
    formants = _formant_track(signal, SAMPLE_RATE)
    # Missing resonances are neutral rather than evidence of low F3.
    formants = np.where(formants > 0, formants, [500, 1500, 2500])
    times = np.arange(len(levels)) * STEP_MS
    tracks = [np.interp(times, 12.5 + 10 * np.arange(len(col)), col) for col in formants.T]
    values = np.column_stack((levels, periodicity, transient, *tracks))
    release, _, _ = _stop_burst(opening)
    vot = opening.voicing - release if opening.voicing is not None else None
    contrasts, prevoiced = _contrasts(
        samples,
        left,
        release - opening.activity,
        opening.voicing - opening.activity if opening.voicing is not None else None,
    )
    return OnsetTrack(
        start,
        np.pad(values, ((0, SPAN_MS // STEP_MS - len(values)), (0, 0)), mode="edge"),
        vot,
        contrasts,
        _attack_db(samples, left),
        prevoiced,
    )


# A compound is a sequence hypothesis over the same samples as a single
# consonant. No frame is required to be exclusively stop or liquid.
COMPOUNDS = ("bl", "br", "pl", "pr")
SINGLES = ("b", "p", "l", "r", "m")
HYPOTHESES = (*SINGLES, *COMPOUNDS, "other")


@dataclass(frozen=True)
class OnsetModel:
    """Regularized linear discriminants for alternative onset trajectories.

    Each of twelve 15 ms bins pools three observations. The mean-only
    comparison collapses those bins to remove their temporal ordering.
    Scores are relative evidence, not calibrated probabilities.
    """

    weights: np.ndarray
    intercepts: np.ndarray
    bins: int
    transitions: bool = False

    @staticmethod
    def _vector(track: OnsetTrack, bins: int, transitions: bool = False) -> np.ndarray:
        vector = np.asarray(
            track.frames.reshape(bins, -1, track.frames.shape[1]).mean(axis=1)
        ).ravel()
        if not transitions:
            return vector
        if track.attack_db is None:
            raise ValueError("Missing release measurements")
        return np.concatenate((vector, track.transition_db(), track.attack_db))

    @classmethod
    def fit(
        cls,
        examples: list[tuple[str, OnsetTrack]],
        *,
        shared: bool = True,
        mean_only: bool = False,
        transitions: bool = False,
        compound_penalty: float = 1.0,
    ) -> OnsetModel:
        """Fit from labelled audio. Keep all test voices out of examples."""
        labels = np.array([name for name, _ in examples])
        if set(labels) != set(HYPOTHESES):
            raise ValueError("Need examples for every onset hypothesis and no unknown labels")
        if mean_only and transitions:
            raise ValueError("Temporal contrasts require ordered frames")
        bins = 1 if mean_only else 12
        values = np.stack([cls._vector(track, bins, transitions) for _, track in examples])
        means = {name: values[labels == name].mean(axis=0) for name in HYPOTHESES}
        if shared:
            # Balanced two-factor model: stop effect + liquid effect. Pool
            # the voicing contrast across liquids and vice versa. In
            # particular BL = mean(BL, BR) + mean(BL, PL) - grand mean.
            grand = np.mean([means[name] for name in COMPOUNDS], axis=0)
            pooled = {}
            for pair in COMPOUNDS:
                stop, liquid = pair[0], pair[1]
                row = (means[stop + "l"] + means[stop + "r"]) / 2
                col = (means["b" + liquid] + means["p" + liquid]) / 2
                pooled[stop + liquid] = row + col - grand
            means.update(pooled)

        # Shrink the common covariance toward a diagonal matrix so that
        # correlated neighboring bins don't count as independent evidence.
        scale = values.std(axis=0) + 1e-6
        covariance = np.cov(values / scale, rowvar=False)
        covariance = (covariance + 0.5 * np.eye(len(scale))) / 1.5
        templates = np.stack([means[name] for name in HYPOTHESES])
        weights = np.linalg.solve(covariance, (templates / scale).T).T / scale
        penalties = np.array(
            [compound_penalty if name in COMPOUNDS else 0.0 for name in HYPOTHESES]
        )
        offsets = -0.5 * (templates * weights).sum(axis=1) - penalties
        return cls(weights, offsets, bins, transitions)

    def rank(self, track: OnsetTrack) -> dict[str, float]:
        """Return all candidates, best first, as score differences from the winner."""
        scores = self.weights @ self._vector(track, self.bins, self.transitions) + self.intercepts
        return {HYPOTHESES[i]: float(scores[i] - scores.max()) for i in np.argsort(-scores)}


ASPIRATION_MS = 45


def resolve_stop_voicing(winner: str, vot_ms: int | None) -> str:
    """Experimental short-lag vs aspirated contrast after choosing a compound.

    Reuse the segmenter's 45 ms aspiration threshold. The release and
    onset of periodicity are estimates. This distinction need not transfer
    to languages with unaspirated voiceless stops. Never invent a liquid.
    """
    if winner not in COMPOUNDS or vot_ms is None:
        return winner
    return ("p" if vot_ms >= ASPIRATION_MS else "b") + winner[1]


@dataclass(frozen=True)
class VoicingProfile:
    """Estimate how consistently a voice prevoices known single /b/ onsets.

    Use other words by the same voice. With sparse or inconsistent
    evidence, retain the timing baseline for aspirated stops.
    """

    observed: int
    prevoiced: int

    @classmethod
    def fit(cls, b_examples: list[OnsetTrack]) -> VoicingProfile:
        flags = [track.prevoiced for track in b_examples if track.prevoiced is not None]
        return cls(len(flags), sum(flags))

    @property
    def uses_prevoicing(self) -> bool:
        return self.observed >= 3 and self.prevoiced * 3 >= self.observed * 2

    def stop(self, track: OnsetTrack) -> str | None:
        """Forced B/P decision, independent of the onset recognizer."""
        if self.uses_prevoicing and track.prevoiced is not None:
            return "b" if track.prevoiced else "p"
        if track.vot_ms is None:
            return None
        return "p" if track.vot_ms >= ASPIRATION_MS else "b"

    def resolve(self, winner: str, track: OnsetTrack) -> str:
        """Change only the voicing of an already detected labial stop."""
        if winner not in ("b", "p", *COMPOUNDS):
            return winner
        stop = self.stop(track)
        return stop + winner[1:] if stop else winner
