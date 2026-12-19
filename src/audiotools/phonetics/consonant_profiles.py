"""Gaussian consonant profiles fitted on the IPA evaluation set.

Two decisions are made with one Gaussian per class (quadratic
discriminant: class mean, regularized covariance and prior):

* stop_place: bilabial / alveolar / velar for a stop release, from the
  energy in five bands over the first 15 ms after the release.  Labial
  bursts are weak and low, alveolar bursts rise toward 5-9 kHz, velar
  bursts have a compact 1.2-3 kHz peak; the classes overlap enough that a
  per-class spread beats fixed thresholds (83% against 79% for the earlier
  rules, holding out each voice in turn).
* sonorant_manner: nasal / lateral / other approximant for a NASAL or
  APPROXIMANT segment, from the energy in five bands over the segment, its
  duration and level.

The profile file is written by qualityreview/profile_calibration.py from
the development split of qualityreview/eval/.  It covers only the
languages it was fitted on; other languages keep the rule-based labels.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional, Sequence

import numpy as np

PROFILE_PATH = Path(__file__).resolve().parent / "consonant_profiles.json"

# Band edges (Hz).  Each band is reported as dB relative to the window's
# total energy, so the profiles do not depend on recording level.
BURST_EDGES = (300, 1200, 2000, 3000, 5000, 9000)
BURST_MS = 15.0
MURMUR_EDGES = (60, 400, 1000, 2000, 3500, 8000)


def band_levels(samples: np.ndarray, sr: int, edges: Sequence[float]) -> list[float]:
    """Energy per band in dB relative to the window's total energy."""
    if len(samples) < 32:
        return []
    spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples)))) ** 2
    freqs = np.fft.rfftfreq(len(samples), 1 / sr)
    total = spectrum.sum() + 1e-20
    return [
        float(10 * np.log10(spectrum[(freqs >= lo) & (freqs < hi)].sum() / total + 1e-20))
        for lo, hi in zip(edges[:-1], edges[1:])
    ]


@dataclass
class GaussianProfile:
    """Quadratic discriminant over named features."""

    features: list[str]
    classes: list[str]
    priors: np.ndarray
    means: np.ndarray  # (classes, features)
    covariances: np.ndarray  # (classes, features, features), regularized

    @classmethod
    def fit(
        cls,
        features: list[str],
        rows: np.ndarray,
        labels: Sequence[str],
        classes: list[str],
        *,
        reg: float = 0.1,
        priors: Optional[Sequence[float]] = None,
    ) -> "GaussianProfile":
        """Fit one Gaussian per class; covariance shrunk toward the identity."""
        label_array = np.asarray(labels)
        means, covs, counts = [], [], []
        for name in classes:
            group = rows[label_array == name]
            means.append(group.mean(axis=0))
            cov = np.cov(group, rowvar=False)
            covs.append((1 - reg) * cov + reg * np.eye(len(features)))
            counts.append(len(group))
        prior = (
            np.asarray(priors, dtype=float)
            if priors is not None
            else np.asarray(counts, dtype=float) / sum(counts)
        )
        return cls(features, classes, prior, np.array(means), np.array(covs))

    def scores(self, values: Sequence[float]) -> dict[str, float]:
        """Log posterior (up to a shared constant) for each class."""
        x = np.asarray(values, dtype=float)
        result: dict[str, float] = {}
        for name, prior, mean, cov in zip(self.classes, self.priors, self.means, self.covariances):
            diff = x - mean
            _, logdet = np.linalg.slogdet(cov)
            result[name] = float(
                np.log(prior) - 0.5 * logdet - 0.5 * diff @ np.linalg.solve(cov, diff)
            )
        return result

    def classify(self, values: Sequence[float]) -> str:
        scores = self.scores(values)
        return max(self.classes, key=scores.__getitem__)

    def to_json(self) -> dict:
        return {
            "features": self.features,
            "classes": self.classes,
            "priors": self.priors.round(6).tolist(),
            "means": self.means.round(4).tolist(),
            "covariances": self.covariances.round(4).tolist(),
        }

    @classmethod
    def from_json(cls, data: dict) -> "GaussianProfile":
        return cls(
            list(data["features"]),
            list(data["classes"]),
            np.asarray(data["priors"], dtype=float),
            np.asarray(data["means"], dtype=float),
            np.asarray(data["covariances"], dtype=float),
        )


@dataclass
class ConsonantProfiles:
    languages: set[str]
    stop_place: GaussianProfile
    sonorant_manner: GaussianProfile


@lru_cache(maxsize=4)
def load_profiles(path: Path = PROFILE_PATH) -> Optional[ConsonantProfiles]:
    """The committed profiles, or None when the file is absent."""
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return ConsonantProfiles(
        set(data["languages"]),
        GaussianProfile.from_json(data["stop_place"]),
        GaussianProfile.from_json(data["sonorant_manner"]),
    )
