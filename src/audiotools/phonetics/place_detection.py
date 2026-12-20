#!/usr/bin/env python3
"""
Place-of-articulation detection.

Manner of articulation (STOP-BURST, FRICATIVE, NASAL, APPROXIMANT, VOWEL)
is decided upstream in phonetic_segmenter.classify_segment. This module
takes already-classified segments and decides *where* in the vocal tract
each consonant is produced -- the third axis of the IPA consonant chart:

    bilabial, labiodental, dental, alveolar, post-alveolar,
    palatal, velar, glottal

Acoustic cues used here, by manner:

STOPS (/p t k b d g/)
    Three cues combined by score:

    1. Velar pinch -- F2 and F3 of the following vowel within ~500 Hz.
       This is the single most robust velar cue and works regardless of
       vowel backness. /ki/ has high F2 ~2300 Hz and F3 ~2700 Hz; /ka/
       has low F2 ~1500 Hz and F3 ~2100 Hz; in both, F3-F2 < 600 Hz.
       (Compare /ti/: F2 ~2200, F3 ~3000; /ta/: F2 ~1700, F3 ~2700.)
    2. Burst spectral shape (Stevens "compact vs diffuse"):
         - bilabial: low centroid, falling slope, low kurtosis
         - velar:    compact -- single mid-frequency peak, high kurtosis,
                     centroid 1500-3500 Hz
         - alveolar: diffuse-rising -- high centroid > 3500 Hz, broad,
                     low kurtosis (no single dominant peak)
    3. F2 onset of the following vowel as a tiebreaker only -- absolute
       F2 thresholds confound place with vowel backness, so we use this
       only if cues 1 and 2 are weak.

NASALS (/m n ŋ/)
    Antiformant (spectral notch) location is the textbook cue:
        /m/  ~750-1250 Hz   long oral side-branch (closed lips)
        /n/  ~1450-2200 Hz  shorter side-branch (closure at alveolar ridge)
        /ŋ/  >=2800 Hz      very short oral cavity (closure at velum)
    We detect the antiformant by re-running LPC on the murmur and finding
    the deepest valley in the LPC envelope above F1. F2 from a single LPC
    pass is unreliable for nasals because the antiformant cancels the
    nearby pole; the envelope-valley search is more direct.

FRICATIVES (/f v θ ð s z ʃ ʒ h/)
    Spectral centroid bins. /h/ low and diffuse, /ʃ/ broad mid, /s/
    high and sharp, /f/ /θ/ very high and broadband. Without amplitude
    /s/ and /f/ are hard to separate; we don't try.

APPROXIMANTS (/w l ɹ j/)
    F2 and F3 in combination:
        /w/  very low F2 (<1000 Hz)
        /l/  mid F2 (1000-1500 Hz)
        /ɹ/  low F3 (<1900 Hz) -- the defining cue, robust across vowel
             contexts; F3 is depressed by the retroflex tongue posture.
        /j/  high F2 (>2000 Hz)
"""
from __future__ import annotations

from typing import Optional, Tuple

import numpy as np

from audiotools.phonetics.ipa_symbols import has_low_f3
from audiotools.phonetics.segment_types import Segment


# ---------- stops ----------


def _stop_velar_pinch_score(f2_next: float, f3_next: float) -> float:
    """Score how "velar-like" the following vowel's F2/F3 spacing is.

    Returns a score in [0, 1]. Velar consonants pull F2 up and F3 down at
    release so the two formants converge ("velar pinch"). Anything within
    ~500 Hz is a strong signal; >800 Hz means clearly not velar.
    """
    if f2_next <= 0 or f3_next <= 0:
        return 0.0
    gap = abs(f3_next - f2_next)
    if gap < 350:
        return 1.0
    if gap < 500:
        return 0.7
    if gap < 700:
        return 0.3
    return 0.0


def _stop_burst_shape_scores(
    centroid: float, kurtosis: float, slope: float, rolloff85: float
) -> Tuple[float, float, float]:
    """Stevens compact-vs-diffuse scoring of the burst spectrum.

    Returns (bilabial_score, alveolar_score, velar_score), each in [0, 1].

    bilabial:  low centroid, falling slope, no high-frequency peak
    velar:     compact -- single mid peak, high kurtosis, centroid in mid band
    alveolar:  diffuse-rising -- broad, high centroid, no single peak
    """
    if centroid <= 0:
        return 0.0, 0.0, 0.0

    bilabial = 0.0
    alveolar = 0.0
    velar = 0.0

    # Centroid bands. The boundaries are deliberately overlapping so an
    # ambiguous burst contributes to two places rather than flipping hard.
    if centroid < 1500:
        bilabial += 0.6
    elif centroid < 2500:
        bilabial += 0.2
        velar += 0.5
    elif centroid < 3800:
        velar += 0.6
        alveolar += 0.2
    else:
        alveolar += 0.7

    # Kurtosis -- "peakiness". Velar bursts have one dominant peak so
    # kurtosis is high; alveolar bursts are diffuse so kurtosis is low.
    if kurtosis >= 3.0:
        velar += 0.4
    elif kurtosis >= 1.0:
        velar += 0.15
    else:
        alveolar += 0.25

    # Spectral slope. Bilabial bursts have a falling spectrum (slope < 0
    # in log-power-vs-frequency); alveolar bursts rise; velar is roughly
    # flat with a peak.
    if slope < -1e-3:
        bilabial += 0.3
    elif slope > 1e-3:
        alveolar += 0.3

    # 85% rolloff. Alveolar /t d/ bursts dump most of their energy above
    # 4 kHz; bilabial /p b/ bursts are mostly below 3 kHz.
    if rolloff85 < 2500:
        bilabial += 0.3
    elif rolloff85 > 4500:
        alveolar += 0.3

    # Clamp to [0, 1].
    return (
        min(1.0, bilabial),
        min(1.0, alveolar),
        min(1.0, velar),
    )


def _stop_f2_locus_scores(f2_next: float) -> Tuple[float, float, float]:
    """Weak tiebreaker from the following vowel's F2.

    Absolute F2 confounds place with vowel backness, so this is only a
    *tiebreaker* -- it nudges, it doesn't decide. Returns
    (bilabial, alveolar, velar) in [0, 0.4].
    """
    if f2_next <= 0:
        return 0.0, 0.0, 0.0
    if f2_next < 1100:
        return 0.4, 0.0, 0.2  # low F2 -> labial or velar-before-back-vowel
    if f2_next < 1700:
        return 0.2, 0.2, 0.2  # genuinely ambiguous
    if f2_next < 2200:
        return 0.0, 0.4, 0.1
    return 0.0, 0.3, 0.3  # high F2 -> alveolar or velar-before-front-vowel


def place_for_stop(seg: "Segment", next_seg: Optional["Segment"]) -> str:
    """Place of articulation for a stop burst.

    Combines three cues:
      1. Velar pinch on the following vowel (strongest cue).
      2. Burst spectral shape (Stevens compact vs diffuse).
      3. F2 of the following vowel as a tiebreaker.
    """
    f2_next = next_seg.f2_hz if next_seg and next_seg.f2_hz > 0 else 0.0
    f3_next = (
        getattr(next_seg, "f3_hz", 0.0) if next_seg and getattr(next_seg, "f3_hz", 0.0) > 0 else 0.0
    )

    centroid = seg.centroid
    cues = seg.cue_values or {}
    kurtosis = float(cues.get("kurt", 0.0))
    slope = float(cues.get("slope", 0.0))
    roll85 = float(cues.get("roll85", 0.0))

    # Burst-shape scores (always available).
    b_burst, a_burst, v_burst = _stop_burst_shape_scores(centroid, kurtosis, slope, roll85)

    # Velar-pinch is a velar-only positive signal -- never argues for the
    # other places, only for velar.
    pinch = _stop_velar_pinch_score(f2_next, f3_next)

    # F2-locus tiebreaker is intentionally low-weight.
    b_f2, a_f2, v_f2 = _stop_f2_locus_scores(f2_next)

    bilabial_score = 1.0 * b_burst + 0.3 * b_f2
    alveolar_score = 1.0 * a_burst + 0.3 * a_f2
    velar_score = 1.0 * v_burst + 0.3 * v_f2 + 1.2 * pinch

    # If we have no signal at all, return empty.
    best = max(bilabial_score, alveolar_score, velar_score)
    if best < 0.2:
        return ""
    if velar_score == best:
        return "velar"
    if alveolar_score == best:
        return "alveolar"
    return "bilabial"


# ---------- nasals ----------


def detect_nasal_antiformant(frame: np.ndarray, sr: int, f1_hint: float = 300.0) -> float:
    """Find the antiformant (spectral notch) frequency of a nasal murmur.

    Strategy: take the LPC envelope at high resolution, then find the
    *deepest* local minimum in the band [max(F1+200, 600), 4000] Hz. The
    LPC pole spectrum approximates the magnitude envelope; the antiformant
    appears as a clear valley because the zero in the true vocal-tract
    transfer function is invisible to all-pole LPC and shows up as a
    relative gap between adjacent poles.

    Returns 0.0 if estimation fails. Returns the notch frequency in Hz
    otherwise. f1_hint is used to set the lower search bound so we don't
    pick up the post-F1 dip that every voiced sound has.
    """
    if len(frame) < 64:
        return 0.0

    # Downsample to 10 kHz to match _lpc_formants conventions.
    target_sr = 10000
    if sr > target_sr:
        try:
            import librosa

            x = librosa.resample(frame.astype(np.float64), orig_sr=sr, target_sr=target_sr)
        except Exception:
            return 0.0
        work_sr = target_sr
    else:
        x = frame.astype(np.float64)
        work_sr = sr

    if len(x) < 64:
        return 0.0

    order = 2 + work_sr // 1000  # ~12
    if len(x) < order + 2:
        return 0.0

    x = x - x.mean()
    x = x * np.hanning(len(x))
    # Pre-emphasis to flatten tilt so notches in the mid band are visible.
    from scipy.signal import lfilter

    x = lfilter([1.0, -0.97], [1.0], x)

    try:
        import librosa

        a = librosa.lpc(x, order=order)
    except Exception:
        return 0.0

    # Evaluate envelope on a fine grid.
    n_grid = 1024
    w = np.linspace(0, np.pi, n_grid, endpoint=False)
    denom = np.polyval(a, np.exp(-1j * w))
    env_db = 20.0 * np.log10(1.0 / (np.abs(denom) + 1e-12))

    nyq = work_sr / 2.0
    freqs = w * (nyq / np.pi)

    lo = max(f1_hint + 200.0, 600.0)
    hi = 4000.0
    band = (freqs >= lo) & (freqs <= hi)
    if not np.any(band):
        return 0.0

    sub = env_db[band]
    sub_freqs = freqs[band]

    # Find the deepest local minimum in the band. We require the minimum
    # to be at least 4 dB below the local maxima on both sides, otherwise
    # there's no real notch -- some nasal-adjacent voiced sounds (vowels)
    # have a smooth envelope and would otherwise produce a spurious "notch".
    best_freq = 0.0
    best_depth = 0.0
    n = len(sub)
    for i in range(2, n - 2):
        if sub[i] < sub[i - 1] and sub[i] < sub[i + 1]:
            left_max = float(np.max(sub[:i]))
            right_max = float(np.max(sub[i + 1 :]))
            depth = min(left_max, right_max) - float(sub[i])
            if depth > best_depth and depth >= 4.0:
                best_depth = depth
                best_freq = float(sub_freqs[i])

    return best_freq


def place_for_nasal(antiformant_hz: float, f2_hz: float = 0.0) -> str:
    """Place of articulation for a nasal, from the antiformant frequency.

    If antiformant detection failed (returned 0.0), fall back to F2 -- it's
    a noisier cue but better than nothing.
    """
    if antiformant_hz > 0:
        if antiformant_hz < 1300:
            return "bilabial"  # /m/
        if antiformant_hz < 2500:
            return "alveolar"  # /n/
        return "velar"  # /ŋ/

    # F2 fallback.
    if f2_hz <= 0:
        return ""
    if f2_hz < 1400:
        return "bilabial"
    if f2_hz < 2000:
        return "alveolar"
    return "velar"


# ---------- fricatives ----------


def place_for_fricative(centroid: float) -> str:
    """Place of articulation for a fricative, from spectral centroid.

    Rough bins for adult voices (Hz). /h/ is diffuse and sits lowest;
    /ʃ/ is "sh", a broad mid-frequency peak; /s/ and /f/ both sit high
    but /s/ is much sharper amplitude-wise. Without amplitude we'll often
    confuse /s/ with /f/.
    """
    if centroid <= 0:
        return ""
    if centroid < 2800:
        return "glottal"  # /h/
    if centroid < 4200:
        return "post-alveolar"  # /ʃ/, /ʒ/
    if centroid < 6500:
        return "alveolar"  # /s/, /z/
    return "labiodental"  # /f/, /v/ (or maybe dental /θ/ /ð/)


# ---------- approximants ----------


def place_for_approximant(f2: float, f3: float = 0.0) -> str:
    """Place of articulation for an approximant.

    English approximants:
      /w/  very low F2 (<1000 Hz), bilabial+velar
      /l/  mid F2 (1000-1500 Hz), alveolar
      /ɹ/  low F3 (<1900 Hz) -- defining cue across vowel contexts
      /j/  high F2 (>2000 Hz), palatal
    """
    if f2 <= 0:
        return ""

    # /ɹ/ is the only approximant with a depressed F3, so check that first
    # whenever F3 is available and convincingly low.
    if has_low_f3(f2, f3):
        return "post-alveolar"

    if f2 < 1000:
        return "bilabial"  # /w/ (technically labial-velar)
    if f2 < 1500:
        return "alveolar"  # /l/
    if f2 < 2200:
        return "post-alveolar"  # /ɹ/ fallback when F3 unavailable
    return "palatal"  # /j/


def fricative_place_from_noise(cues: dict[str, float], duration_ms: float) -> str:
    """Distinguish a strong concentrated sibilant from diffuse weak noise."""
    peak = cues["noise_peak_hz"]
    center = cues["noise_centroid_hz"]
    relative = cues.get("relative_db")
    strong = relative > -10 if relative is not None else duration_ms >= 80
    if strong and peak >= 2000 and cues["noise_spread_hz"] < 2400:
        return "alveolar" if center > 5500 else "post-alveolar"
    if peak < 2000 or center < 4000 or cues["noise_skew"] > 0.8:
        return "glottal"
    return "labiodental" if center >= 6000 else "dental"


def english_sonorant(seg: "Segment") -> tuple[str, str]:
    """Combine murmur and vowel transition evidence for English onsets."""
    f2 = seg.f2_hz
    if f2 <= 0:
        return seg.label, seg.place
    if 0 < seg.f3_hz < 2050 and f2 < 1200:
        return "APPROXIMANT", "post-alveolar"
    if f2 >= 2000 and seg.cue_values.get("f2_change", 0) < -250:
        return "APPROXIMANT", "palatal"
    if seg.label == "NASAL" or (0 < seg.f1_hz < 220 and 1000 < f2 < 1800):
        # Word-initial /ŋ/ is outside the ordinary English inventory.
        # A high onset falling into a back vowel supports alveolar place.
        score = float(f2 >= 1450)
        score += float(seg.cue_values.get("f2_change", 0) < -150)
        score += 0.5 * float(seg.place == "alveolar")
        return "NASAL", "alveolar" if score >= 1 else "bilabial"
    if 700 <= f2 < 1000 and seg.f3_hz >= 2300:
        return "APPROXIMANT", "alveolar"
    return seg.label, seg.place
