"""Data types and frame constants shared by the phonetic segmenter modules."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

# ---------- configuration ----------

SAMPLE_RATE = 22050
FRAME_MS = 25.0
HOP_MS = 10.0
N_FFT = 1024  # 46 ms at 22050 Hz; enough freq resolution for F1/F2

# Frequency band edges in Hz
LOW_BAND = (0, 500)  # nasal murmur, F1 of low vowels
MID_BAND = (500, 2500)  # F2 region (vowel quality)
HIGH_BAND = (4000, 8000)  # fricatives, stop bursts


# ---------- data classes ----------


@dataclass
class FrameFeatures:
    t: float
    rms_db: float
    voiced: bool
    f0_hz: float
    low_e: float  # fraction of total energy in LOW_BAND
    mid_e: float
    high_e: float
    centroid: float
    flatness: float
    zcr: float
    spec_slope: float
    rolloff85: float
    rolloff95: float
    spec_skew: float
    spec_kurtosis: float
    e_2_4k: float
    e_4_8k: float
    e_8k_plus: float


@dataclass
class Segment:
    start_s: float
    end_s: float
    # Manner of articulation, our first-axis category:
    #   SIL, QUIET, VOWEL, NASAL, STOP-BURST, FRICATIVE, APPROXIMANT
    label: str
    # Voicing axis:
    #   "voiced"    - voiced_frac >= 0.7
    #   "voiceless" - voiced_frac <= 0.2
    #   "mixed"     - anything in between (common at transitions)
    #   ""          - not applicable (SIL/QUIET)
    voicing: str
    # Place of articulation, third axis. Only populated for consonants
    # (NASAL, STOP-BURST, FRICATIVE, APPROXIMANT). Possible values:
    #   bilabial, labiodental, dental, alveolar, post-alveolar,
    #   palatal, velar, glottal, or "" if unknown.
    place: str
    ipa: Optional[str]  # for vowels: nearest cardinal vowel symbol
    f0_hz: float  # mean F0 during segment (0 if unvoiced)
    f1_hz: float  # estimated F1 (vowels/nasals/approximants)
    f2_hz: float
    f3_hz: float  # estimated F3; needed for velar pinch + /ɹ/ detection
    rms_db: float
    voiced_frac: float  # fraction of frames classified voiced
    flatness: float
    centroid: float
    cue_values: Dict[str, float]
    cue_failures: List[str]
    # Sound class when ipa is one member of a set the measurements cannot
    # separate (see ipa_symbols.SOUND_CLASSES), e.g. "rhotic"; else "".
    sound_class: str = ""

    def duration_ms(self) -> float:
        return (self.end_s - self.start_s) * 1000.0


@dataclass
class ClipAnalysis:
    path: str
    duration_s: float
    segments: List[Segment]
    # overall metadata
    mean_f0_hz: float
    f0_std_hz: float
    # Median F0 inside VOWEL segments: the speaker's base pitch. Clip-wide
    # F0 is unusable for this; low-level tails and pauses carry stray
    # "voiced" frames at 55 or 400 Hz.
    base_f0_hz: float
    syllable_rate_hz: float  # estimated vowel-nucleus onsets per second
    clipping_ratio: float  # fraction of samples at +/-1.0
    artifact_notes: List[str]
    language: str = "en"


@dataclass
class BoundaryCandidate:
    idx: int
    novelty: float
    rms_transition: float
    voicing_change: float
    strength: float
