"""Rule classifier for segments, plus the relabel and merge passes."""

from __future__ import annotations

from dataclasses import replace
from typing import List, Optional, Tuple

import numpy as np

from audiotools.phonetics.consonant_profiles import (
    BURST_MS,
    BURST_EDGES,
    MURMUR_EDGES,
    ConsonantProfiles,
    band_levels,
)
from audiotools.phonetics.formants import (
    _acf_periodicity,
    _formant_track,
    _lpc_formants,
)
from audiotools.phonetics.ipa_symbols import (
    CLASS_DESCRIPTIONS,
    LANGUAGE_RHOTIC,
    NON_PHONEMIC_FRICATIVES,
    has_low_f3,
    SOUND_CLASSES,
    VOICED_STOP_SYMBOL,
)
from audiotools.phonetics.place_detection import (
    detect_nasal_antiformant,
    place_for_approximant,
    place_for_fricative,
    place_for_nasal,
    place_for_stop,
)
from audiotools.phonetics.segment_types import HOP_MS, Segment
from audiotools.phonetics.vowel_templates import _nearest_vowel

# A vowel segment that opens with glide-like formants (/w/: F1 ~260,
# F2 ~450-600; /ɹ/: F1 ~260, F2 ~650-750, F3 ~1300-1800) and then moves
# to a different vowel has a glide inside it: no voicing or loudness step
# marks the boundary, so the other cues miss it.
GLIDE_MAX_F1_HZ = 350.0
GLIDE_MAX_F2_HZ = 900.0
GLIDE_RISE_RATIO = 1.4  # F1 or F2 must climb this much into the vowel
GLIDE_MIN_FRAMES = 3  # 30 ms of glide, and at least as much vowel after
# Nasal murmur has a lower F1 than a liquid: 180-245 Hz for /m n/ on the
# calibration voice against 250-310 Hz for /l ɹ/ (one /ɹ/ at 221). F2 does
# not separate them (/m/ in "my" sits at ~950 Hz). A thin margin; the
# Spanish set is the check on it.
NASAL_MURMUR_MAX_F1_HZ = 245.0
LIQUID_MAX_F2_HZ = 1100.0


def _split_glide_onsets(
    segments: List[Segment], y: np.ndarray, sr: int, ceiling_hz: int
) -> List[Segment]:
    """Split a leading consonant out of a VOWEL segment.

    The onset (first GLIDE_MIN_FRAMES frames) must have F1 below
    GLIDE_MAX_F1_HZ. With F2 below GLIDE_MAX_F2_HZ it is a /w/ or /ɹ/
    (APPROXIMANT); with a higher F2 and F1 below NASAL_MURMUR_MAX_F1_HZ it
    is nasal murmur (/m/ in "mat"). The boundary is the first frame where
    F1 or F2 (3-frame median) has risen GLIDE_RISE_RATIO above the onset.
    A plain /u/ or /i/ also starts with a low F1 but stays there, so it is
    not split.
    """
    out: List[Segment] = []
    hop_s = HOP_MS / 1000.0
    k = GLIDE_MIN_FRAMES
    for s in segments:
        if s.label != "VOWEL":
            out.append(s)
            continue
        a = max(0, int(s.start_s * sr))
        b = min(len(y), int(s.end_s * sr))
        track = _formant_track(y[a:b], sr, ceiling_hz=ceiling_hz)
        if len(track) < 2 * k or np.isnan(track[:k, :2]).any():
            out.append(s)
            continue
        f1_on = float(np.median(track[:k, 0]))
        f2_on = float(np.median(track[:k, 1]))
        if f1_on >= GLIDE_MAX_F1_HZ:
            out.append(s)
            continue
        if f2_on < GLIDE_MAX_F2_HZ:
            kind = "APPROXIMANT"
        elif f1_on < NASAL_MURMUR_MAX_F1_HZ:
            kind = "NASAL"
        else:
            out.append(s)
            continue
        split = None
        for i in range(k, len(track) - k + 1):
            win = track[i - 1 : i + 2, :2]
            if np.isnan(win).any():
                continue
            f1_now, f2_now = np.median(win[:, 0]), np.median(win[:, 1])
            if f1_now >= GLIDE_RISE_RATIO * f1_on or f2_now >= GLIDE_RISE_RATIO * f2_on:
                split = i
                break
        if split is None:
            out.append(s)
            continue
        glide = track[:split]
        f2_g = float(np.nanmedian(glide[:, 1]))
        f3_vals = glide[:, 2][glide[:, 2] > 0]
        f3_g = float(np.median(f3_vals)) if len(f3_vals) else 0.0
        t_split = s.start_s + split * hop_s
        if kind == "APPROXIMANT":
            place = place_for_approximant(f2_g, f3_g)
        else:
            place = place_for_nasal(0.0, f2_g)
        out.append(
            replace(
                s,
                end_s=t_split,
                label=kind,
                voicing="voiced",
                place=place,
                ipa=_estimate_consonant_ipa(kind, "voiced", place) or None,
                f1_hz=f1_on,
                f2_hz=f2_g,
                f3_hz=f3_g,
                cue_values={},
                cue_failures=[],
            )
        )
        out.append(replace(s, start_s=t_split, cue_values={}, cue_failures=[]))
    return out


def classify_segment(
    stats: dict,
    y: np.ndarray,
    sr: int,
    start_sample: int,
    end_sample: int,
    silence_floor_db: float,
    quiet_floor_db: float,
) -> Tuple[str, Optional[str], float, float, float, List[str]]:
    """Return (category, ipa_or_None, f1, f2, f3, cue_failures).

    Decision cascade:

    - SIL if RMS is at the noise floor.
    - QUIET if RMS is below the "speech floor" but above the noise floor
      (inter-word gap, soft tail of a preceding sound).
    - Unvoiced -> STOP-BURST vs FRICATIVE (duration pass refines later).
    - Voiced -> run LPC:
        * VOWEL if F1/F2 are in plausible ranges with narrow bandwidth
          AND F2 has real amplitude (no antiformant).
        * NASAL if F1 is low (200-450 Hz) with narrow bandwidth AND F2's
          LPC-envelope amplitude is much lower than F1's (antiformant
          signature -- the defining acoustic property of nasals).
        * APPROXIMANT otherwise (voiced, ambiguous formant structure).

    For NASAL segments we also stash the antiformant frequency into
    stats["antiformant_hz"] so the place-of-articulation pass can use it.
    """
    if stats["rms_db"] < silence_floor_db:
        return "SIL", None, 0.0, 0.0, 0.0, []
    if stats["rms_db"] < quiet_floor_db:
        return "QUIET", None, 0.0, 0.0, 0.0, []

    voiced = stats["voiced_frac"] > 0.5
    flat = stats["flatness"]
    high = stats["high_e"]
    low = stats["low_e"]

    if not voiced:
        stop_score = 0.0
        fric_score = 0.0
        failures: List[str] = []

        impulse_db = stats["burst_impulse_db"]
        if impulse_db < 5.0:
            fric_score += 0.6
            failures.append("weak_energy_impulse")
        elif impulse_db < 15.0:
            stop_score += 1.2
        elif impulse_db < 25.0:
            stop_score += 2.0
        else:
            stop_score += 3.0
        if stats["pre_release_sil_ms"] > 15.0:
            stop_score += 1.0
        else:
            fric_score += 0.4
            failures.append("no_pre_release_silence")
        if 0.0 <= stats["post_voicing_lag_ms"] <= 70.0:
            stop_score += 1.1
        else:
            fric_score += 0.7
            failures.append("late_or_missing_post_voicing")
        if stats["duration_ms"] > 80.0:
            fric_score += 1.0
            failures.append("too_long_for_burst")
        elif stats["duration_ms"] < 45.0:
            stop_score += 0.8
        if stats["ratio_24_to_48"] > 1.25:
            fric_score += 0.5
        else:
            stop_score += 0.3
        if stats["rolloff95"] > 5000:
            fric_score += 0.4
        else:
            stop_score += 0.3
        if stats["onset_rise_db"] > 4.0:
            stop_score += 0.5
        else:
            failures.append("slow_onset_rise")
        if stats["onset_decay_db"] < -2.0:
            stop_score += 0.4

        if stop_score >= fric_score:
            return "STOP-BURST", None, 0.0, 0.0, 0.0, failures
        return "FRICATIVE", None, 0.0, 0.0, 0.0, failures

    # Voiced: run LPC on the stable center 50% of the segment.
    seg = y[start_sample:end_sample]
    if len(seg) > sr // 50:
        mid_start = len(seg) // 4
        mid_end = 3 * len(seg) // 4
        center = seg[mid_start:mid_end]
    else:
        center = seg
    fe = _lpc_formants(center, sr)
    f1, f2, f3 = fe.f1, fe.f2, fe.f3

    # ACF-based periodicity cue. Nasal murmur concentrates energy in 1-2
    # low harmonics — the closed oral cavity damps everything above F1, and
    # the nasal cavity contributes only a low-frequency pole — so the
    # waveform is nearly sinusoidal and autocorrelates very strongly
    # (h >= 0.6). Vowels carry energy across multiple formants and produce
    # a richer waveform with weaker self-similarity (h ~ 0.25-0.50). This
    # cue is independent of pitch range and LPC envelope quality, so it
    # catches the leading /m/ → /u/ confusion that the formant-only test
    # misses (low F1, low F2 of /m/ murmur both fall inside /u/ territory).
    acf_h, _ = _acf_periodicity(center, sr)
    duration_ms = stats["duration_ms"]
    nasal_periodicity = acf_h >= 0.6 and duration_ms < 200.0 and f1 < 350

    # Vowel: clear F1/F2 in typical vowel ranges, both with decent amplitude.
    # Back vowels like /u/ have low F1 *and* low F2, so don't require F2 > 600.
    # Amplitude gates are generous: when F2 and F3 are close (as in /i/, /ɪ/)
    # the LPC envelope peaks sit off-F1 and amp1 comes in modest even when
    # the vowel is perfectly clear.
    f1_ok = 180 < f1 < 1100 and fe.bw1 < 500 and fe.amp1 > 0.15
    f2_ok = 500 < f2 < 3200 and fe.bw2 < 700 and fe.amp2 > 0.08
    if f1_ok and f2_ok and not nasal_periodicity:
        return "VOWEL", _nearest_vowel(f1, f2), f1, f2, f3, []
    if nasal_periodicity:
        stats["antiformant_hz"] = detect_nasal_antiformant(center, sr, f1_hint=f1)
        return "NASAL", None, f1, f2, f3, []

    # Long, fully-voiced segment with a plausible F1/F2 pair is a vowel even
    # when the envelope-amplitude gates fail. Real nasals in English are
    # short (<=120 ms between vowels); sustained /u/, /i/, /ɪ/ run 150 ms+
    # and have narrow F1 bandwidth. This escape clause catches back/high
    # vowels whose F2 reads low-amplitude against a close F3.
    if (
        duration_ms >= 150.0
        and stats["voiced_frac"] >= 0.9
        and 180 < f1 < 1100
        and fe.bw1 < 250
        and 500 < f2 < 3200
    ):
        return "VOWEL", _nearest_vowel(f1, f2), f1, f2, f3, []

    # Nasal: the defining signature is an antiformant (spectral zero) that
    # damps F2. In LPC terms: F1's envelope amplitude is strong but F2's is
    # weak (<~40% of F1). F1 itself is low (~250-400 Hz) and narrow. We also
    # require the segment not to look like a sustained back vowel (duration
    # gate above already claimed those for VOWEL).
    if 200 < f1 < 450 and fe.bw1 < 350 and fe.amp1 > 0.4 and (fe.amp2 < 0.4 * fe.amp1 or f2 == 0):
        stats["antiformant_hz"] = detect_nasal_antiformant(center, sr, f1_hint=f1)
        return "NASAL", None, f1, f2, f3, []

    # Otherwise treat as approximant/glide.
    return "APPROXIMANT", None, f1, f2, f3, []


def _voicing_label(voiced_frac: float, label: str) -> str:
    """Map voiced_frac to a voicing axis label. Empty string for SIL/QUIET."""
    if label in ("SIL", "QUIET"):
        return ""
    if voiced_frac >= 0.7:
        return "voiced"
    if voiced_frac <= 0.2:
        return "voiceless"
    return "mixed"


def _voicing_for_stop(seg: Segment, prev_vowel: Optional[Segment]) -> str:
    """Voicing axis for a STOP-BURST.

    The burst itself is unvoiced for both /p t k/ and /b d g/ -- voiced_frac
    is uninformative. We discriminate using cues that survive devoicing of
    the release:

      * Burst sharpness: voiceless stops have a louder, brighter release.
        roll95 >= 5000 Hz with burst_impulse_db >= 15 dB is a strong /k t p/
        signal (the "sharp" perceptual quality).
      * Pre-fortis clipping: in English, vowels before voiceless codas are
        ~50% shorter than before voiced codas. A long preceding vowel
        (>=200 ms) argues for /b d g/; a short one (<180 ms) for /p t k/.
      * Long silent closure with no closure voicing: pre_sil_ms >= 60 ms
        and a short preceding vowel argues voiceless.
      * Weak/absent burst with a long preceding vowel argues voiced --
        unreleased /g d b/ in word-final position.

    Falls back to voiced_frac (which catches voiced stops with closure
    voicing that bled into the burst frames).
    """
    cv = seg.cue_values or {}
    impulse = float(cv.get("burst_impulse_db", 0.0))
    roll95 = float(cv.get("roll95", 0.0))
    pre_sil = float(cv.get("pre_sil_ms", 0.0))
    prev_vowel_ms = prev_vowel.duration_ms() if prev_vowel else 0.0

    score_voiceless = 0.0
    score_voiced = 0.0

    # Sharp, bright burst -> voiceless.
    if roll95 >= 5000 and impulse >= 15:
        score_voiceless += 2.0
    elif roll95 >= 5000:
        score_voiceless += 0.8
    elif impulse >= 20:
        score_voiceless += 1.0

    # Long silent closure with a short preceding vowel -> voiceless.
    if pre_sil >= 60 and 0 < prev_vowel_ms < 180:
        score_voiceless += 1.2

    # Pre-fortis clipping. Long preceding vowel -> voiced coda.
    if prev_vowel_ms >= 220:
        score_voiced += 1.0
    elif prev_vowel_ms >= 180:
        score_voiced += 0.4
    elif 0 < prev_vowel_ms < 140:
        score_voiceless += 0.6

    # Weak/absent burst after a long vowel -> unreleased voiced coda.
    if impulse < 5 and prev_vowel_ms >= 200:
        score_voiced += 1.0

    # Closure voicing leaking into the burst frames -> voiced.
    if seg.voiced_frac >= 0.4:
        score_voiced += 1.0
    elif seg.voiced_frac >= 0.2:
        score_voiced += 0.3

    # Need a meaningful margin to override; otherwise fall back.
    if score_voiceless - score_voiced >= 0.6:
        return "voiceless"
    if score_voiced - score_voiceless >= 0.6:
        return "voiced"
    return _voicing_label(seg.voiced_frac, seg.label)


# Place-of-articulation classifiers live in qualityreview.place_detection;
# this module imports them at the top.


# Consonant IPA lookup: (manner, voicing, place) -> IPA symbol.
# Covers the sounds we can realistically distinguish; unlisted combinations
# fall back to "" (not estimated).
CONSONANT_IPA: dict[tuple[str, str, str], str] = {
    # Stops
    ("STOP-BURST", "voiceless", "bilabial"): "p",
    ("STOP-BURST", "voiced", "bilabial"): "b",
    ("STOP-BURST", "voiceless", "alveolar"): "t",
    ("STOP-BURST", "voiced", "alveolar"): "d",
    ("STOP-BURST", "voiceless", "velar"): "k",
    ("STOP-BURST", "voiced", "velar"): "g",
    # Nasals (always voiced in English; accept mixed too since onsets often
    # come out with partial voicing from pyin)
    ("NASAL", "voiced", "bilabial"): "m",
    ("NASAL", "mixed", "bilabial"): "m",
    ("NASAL", "voiced", "alveolar"): "n",
    ("NASAL", "mixed", "alveolar"): "n",
    ("NASAL", "voiced", "velar"): "ŋ",
    ("NASAL", "mixed", "velar"): "ŋ",
    # Fricatives
    ("FRICATIVE", "voiceless", "palatal"): "ç",
    ("FRICATIVE", "voiceless", "velar"): "x",
    ("FRICATIVE", "voiced", "velar"): "ɣ",
    ("FRICATIVE", "voiceless", "labiodental"): "f",
    ("FRICATIVE", "voiced", "labiodental"): "v",
    ("FRICATIVE", "voiceless", "dental"): "θ",
    ("FRICATIVE", "voiced", "dental"): "ð",
    ("FRICATIVE", "voiceless", "alveolar"): "s",
    ("FRICATIVE", "voiced", "alveolar"): "z",
    ("FRICATIVE", "voiceless", "post-alveolar"): "ʃ",
    ("FRICATIVE", "voiced", "post-alveolar"): "ʒ",
    ("FRICATIVE", "voiceless", "glottal"): "h",
    # Approximants (always voiced in English)
    ("APPROXIMANT", "voiced", "bilabial"): "w",
    ("APPROXIMANT", "mixed", "bilabial"): "w",
    ("APPROXIMANT", "voiced", "alveolar"): "l",
    ("APPROXIMANT", "mixed", "alveolar"): "l",
    ("APPROXIMANT", "voiced", "post-alveolar"): "ɹ",  # English /r/
    ("APPROXIMANT", "mixed", "post-alveolar"): "ɹ",
    ("APPROXIMANT", "voiced", "palatal"): "j",
    ("APPROXIMANT", "mixed", "palatal"): "j",
}


def _estimate_consonant_ipa(label: str, voicing: str, place: str) -> str:
    """Return the best-guess IPA symbol for a consonant from the three axes."""
    return CONSONANT_IPA.get((label, voicing, place), "")


def _language_symbols(segments: List[Segment], language: str) -> None:
    """Write the language's member of a sound class the cues cannot split.

    An approximant labelled /ɹ/ without a depressed F3 is only "a rhotic":
    in German it is written /ʁ/, in Italian /r/, and sound_class records
    that the trill/tap/uvular distinction was not measured. With the F3
    cue, /ɹ/ stays, since English /ɹ/ in a German word is worth a look.
    Voiced back fricatives that are not phonemes of the language (/ɣ/ in
    German, French and Portuguese; /x/ and /h/ in French and Portuguese)
    are taken as the uvular rhotic.
    """
    rhotic = LANGUAGE_RHOTIC.get(language)
    if rhotic is None:
        return
    fricatives = NON_PHONEMIC_FRICATIVES.get(language, {})
    for s in segments:
        if s.ipa == "ɹ" and s.label == "APPROXIMANT":
            if has_low_f3(s.f2_hz, s.f3_hz):
                s.sound_class = ""
                continue
            s.ipa, s.sound_class = rhotic, "rhotic"
        elif s.label == "FRICATIVE" and s.ipa in fricatives:
            s.ipa, s.sound_class = fricatives[s.ipa], "rhotic"


def _sound_class_text(seg: Segment) -> str:
    if not seg.sound_class:
        return ""
    members = " ".join(SOUND_CLASSES[seg.sound_class])
    return f"{CLASS_DESCRIPTIONS[seg.sound_class]} ({members})"


def _populate_voicing_and_place(segments: List[Segment]) -> List[Segment]:
    """Second-pass enrichment: set voicing, place, and IPA on every segment."""
    for i, s in enumerate(segments):
        next_seg = segments[i + 1] if i + 1 < len(segments) else None
        if s.sound_class == "voiced_stop":
            # A closure voice bar: voiced by definition, place unmeasured.
            s.voicing, s.place, s.ipa = "voiced", "", VOICED_STOP_SYMBOL
            continue
        if s.label == "STOP-BURST":
            # Walk back past SIL/QUIET (the closure interval) to find the
            # vowel whose duration carries the pre-fortis-clipping cue.
            prev_vowel: Optional[Segment] = None
            for j in range(i - 1, -1, -1):
                if segments[j].label == "VOWEL":
                    prev_vowel = segments[j]
                    break
                if segments[j].label not in ("SIL", "QUIET"):
                    break
            s.voicing = _voicing_for_stop(s, prev_vowel)
        else:
            s.voicing = _voicing_label(s.voiced_frac, s.label)
        if s.cue_values.get("onset_voiceless"):
            s.voicing = "voiceless"  # measured by _recover_initial_onset
        if s.label == "FRICATIVE":
            s.place = place_for_fricative(s.centroid)
        elif s.label == "NASAL":
            antif = float(s.cue_values.get("antiformant_hz", 0.0)) if s.cue_values else 0.0
            s.place = place_for_nasal(antif, s.f2_hz)
        elif s.label == "STOP-BURST":
            s.place = place_for_stop(s, next_seg)
        elif s.label == "APPROXIMANT":
            if s.cue_values.get("lateral"):
                s.place = "alveolar"  # /l/, chosen by the manner profile
            else:
                s.place = place_for_approximant(s.f2_hz, s.f3_hz)
        else:
            s.place = ""
        # Fill consonant IPA; vowels already have s.ipa set by classifier.
        if s.label in ("NASAL", "STOP-BURST", "FRICATIVE", "APPROXIMANT"):
            ipa = _estimate_consonant_ipa(s.label, s.voicing, s.place)
            if ipa:
                s.ipa = ipa
    return segments


def _demote_noise_floor_bursts(segments: List[Segment], quiet_floor_db: float) -> List[Segment]:
    """Reclassify post-vowel "stop bursts" that are really noise-floor decay.

    On open-syllable words ("see", "boo", "he"), the system was firing
    spurious final /g/ /k/ /p/ on tiny low-RMS blips just above the quiet
    floor. Real word-final stops (even unreleased /g/) carry a measurable
    burst impulse and pre-closure silence; noise-floor jitter does not.

    Why: a low-RMS unvoiced segment that follows a vowel and lacks any
    burst signature (impulse_db < 5) is almost always trailing breath or
    room tone, not a phoneme.
    """
    out: List[Segment] = []
    for i, s in enumerate(segments):
        if s.label != "STOP-BURST":
            out.append(s)
            continue
        cv = s.cue_values or {}
        impulse = float(cv.get("burst_impulse_db", 0.0))
        prev_speech = None
        for j in range(i - 1, -1, -1):
            if segments[j].label not in ("SIL", "QUIET"):
                prev_speech = segments[j]
                break
        post_vowel = prev_speech is not None and prev_speech.label in (
            "VOWEL",
            "APPROXIMANT",
        )
        near_floor = s.rms_db < quiet_floor_db + 4.0
        weak_burst = impulse < 5.0
        short = s.duration_ms() < 40.0
        if post_vowel and near_floor and weak_burst and short:
            s.label = "QUIET"
            s.ipa = None
            s.voicing = ""
            s.place = ""
        out.append(s)
    return out


# Onset cues for consonant class. A stop release is abrupt (energy rise
# rate); /h/ and /f/ fade in. On the English calibration words every
# word-initial stop rose 17.7-52 dB and /h/ 4.6-10.4 dB.
STOP_MIN_RISE_DB = 12.0
# Unvoiced noise longer than this is a fricative (/s/ /ʃ/ ran 190-250 ms).
FRICATIVE_MIN_MS = 120.0
# Shorter, quiet noise with an abrupt onset is a stop plus its aspiration
# (/k/ in "key", "cot": 90-110 ms at -12 to -15 dB re the clip peak).
ASPIRATION_MAX_DB = -11.0
# A voice bar (closure voicing before a /b d g/ release) is far weaker than
# nasal murmur and has almost no energy above F1: -19 to -21 dB with a
# 166-222 Hz centroid, against -6 to -11 dB and >= 629 Hz for /m n/.
VOICE_BAR_MAX_DB = -16.0
VOICE_BAR_MAX_CENTROID_HZ = 400.0
VOICE_BAR_MAX_GAP_MS = 100.0
# A short voiced segment that starts abruptly is a release, not a glide.
VOICED_RELEASE_MAX_MS = 50.0
VOICED_RELEASE_MIN_RISE_DB = 25.0


def _refine_stop_vs_fricative(segments: List[Segment]) -> List[Segment]:
    """Decide STOP-BURST vs FRICATIVE for unvoiced noise by onset and length.

    Gradual onset -> FRICATIVE (/h/, /f/). Abrupt onset: long -> FRICATIVE,
    very short -> STOP-BURST, short and quiet -> STOP-BURST (aspirated
    release). Segments without a measured rise keep the old duration rule
    (< 40 ms stop, > 80 ms fricative).
    """
    for s in segments:
        if s.label not in ("STOP-BURST", "FRICATIVE"):
            continue
        dur = s.duration_ms()
        rise = (s.cue_values or {}).get("rise_db")
        if rise is None:
            if dur < 40:
                s.label = "STOP-BURST"
            elif dur > 80:
                s.label = "FRICATIVE"
            continue
        if rise < STOP_MIN_RISE_DB or dur > FRICATIVE_MIN_MS:
            s.label = "FRICATIVE"
        elif dur < 40 or s.rms_db < ASPIRATION_MAX_DB:
            s.label = "STOP-BURST"
    return segments


def _refine_voiced_releases(segments: List[Segment]) -> List[Segment]:
    """A short APPROXIMANT with an abrupt rise is a voiced release.

    (/d/ in "do", /g/ in "go".) Runs before the merge passes, which drop
    the onset cues.
    """
    for s in segments:
        if (
            s.label == "APPROXIMANT"
            and s.duration_ms() <= VOICED_RELEASE_MAX_MS
            and (s.cue_values or {}).get("rise_db", 0.0) >= VOICED_RELEASE_MIN_RISE_DB
        ):
            s.label = "STOP-BURST"
            s.ipa = None
    return segments


def _relabel_liquids(segments: List[Segment]) -> List[Segment]:
    """A NASAL with a liquid's F1 and a low F2 is /l/ or /ɹ/.

    See NASAL_MURMUR_MAX_F1_HZ for the measured ranges.
    """
    for s in segments:
        if (
            s.label == "NASAL"
            and s.f1_hz >= NASAL_MURMUR_MAX_F1_HZ
            and 0 < s.f2_hz < LIQUID_MAX_F2_HZ
        ):
            s.label = "APPROXIMANT"
            s.ipa = None
    return segments


def _relabel_voice_bars(segments: List[Segment]) -> List[Segment]:
    """A quiet NASAL with energy only below F1, before speech, is a voice bar.

    That is the closure voicing of /b d g/, so it becomes STOP-BURST. Runs
    on the final, merged segments, whose level and centroid cover the whole
    murmur. The voicing often fades to QUIET just before the release ("bee":
    40 ms bar, 60 ms QUIET still at F0 97 Hz, then the vowel), so up to
    VOICE_BAR_MAX_GAP_MS of QUIET may sit between the bar and the speech
    after it. Not before another nasal ("knee" starts with a quiet sliver).
    """
    for i, s in enumerate(segments):
        if not (
            s.label == "NASAL"
            and s.rms_db < VOICE_BAR_MAX_DB
            and s.centroid < VOICE_BAR_MAX_CENTROID_HZ
        ):
            continue
        gap_ms = 0.0
        j = i + 1
        while j < len(segments) and segments[j].label == "QUIET":
            gap_ms += segments[j].duration_ms()
            j += 1
        if (
            j < len(segments)
            and gap_ms <= VOICE_BAR_MAX_GAP_MS
            and segments[j].label not in ("SIL", "QUIET", "NASAL")
        ):
            s.label = "STOP-BURST"
            s.ipa = None
    return segments


# Prevoicing in languages with voiced stops is louder than the English
# voice bars above (median -13.5 dB, centroid 524 Hz) and was classified as
# NASAL. What separates it from nasal murmur is the near absence of energy
# above 2.5 kHz relative to the band under 400 Hz, plus a shorter, weaker
# segment. Thresholds come from NASAL segments aligned to reference
# b/d/g vs m/n/ŋ on the development split of qualityreview/eval (7
# languages, 14 voices): 75 of 144 voice bars, 7 of 387 nasals.
PREVOICE_MAX_HIGH_LOW_DB = -42.0
PREVOICE_MAX_MS = 100.0
PREVOICE_MAX_DB = -8.0
# Languages where the rule was measured. English and Mandarin are out:
# English has its own voice-bar rule, Mandarin has no voiced stops.
# Languages in qualityreview/eval/, where the rules below were measured.
MEASURED_LANGUAGES = {"de", "es", "fr", "it", "lt", "nl", "pt", "sv"}
PREVOICE_LANGUAGES = MEASURED_LANGUAGES

# Sibilant voicing (/s z ʃ ʒ/). Pitch tracking in the outer quarters picks
# up the neighbouring vowels, so voicing is read from the middle half: a
# voiced sibilant keeps energy under 500 Hz there. Voiced sibilants are
# also much shorter (median 80 ms against 180 ms). All three cues must
# agree. On the eval development split this is 94% correct against 88%
# for the voice-bar-or-pitch rule still used for other languages.
SIBILANT_VOICE_BAR_MIN_DB = -31.0
SIBILANT_CORE_LOW_MIN_DB = -30.0
SIBILANT_VOICED_MAX_MS = 170.0


def _sibilant_voicing(seg: Segment, noise: np.ndarray, sr: int) -> str:
    quarter = len(noise) // 4
    levels = band_levels(noise[quarter : len(noise) - quarter], sr, (60, 500, 11000))
    if not levels:
        return seg.voicing
    core_low = levels[0] - levels[1]
    seg.cue_values["core_low_db"] = core_low
    voiced = (
        seg.cue_values.get("voice_bar_db", -99.0) > SIBILANT_VOICE_BAR_MIN_DB
        and core_low > SIBILANT_CORE_LOW_MIN_DB
        and seg.duration_ms() < SIBILANT_VOICED_MAX_MS
    )
    return "voiced" if voiced else "voiceless"


def _band_db(samples: np.ndarray, sr: int, low: float, high: float) -> float:
    spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples)))) ** 2
    freqs = np.fft.rfftfreq(len(samples), 1 / sr)
    power = spectrum[(freqs >= low) & (freqs < high)].sum() / len(samples)
    return float(10 * np.log10(power + 1e-20))


def _relabel_prevoicing(
    segments: List[Segment], y: np.ndarray, sr: int, language: str
) -> List[Segment]:
    """A short, weak NASAL with no energy above 2.5 kHz is a voice bar.

    It becomes a voiced STOP-BURST with sound_class "voiced_stop". The
    closure carries no reliable place cue (place from the nasal estimate
    matched the reference stop at chance), so the segment is written with
    the placeholder D unless the word-initial onset detector measures one.
    """
    if language not in PREVOICE_LANGUAGES:
        return segments
    for s in segments:
        if s.label != "NASAL" or s.duration_ms() >= PREVOICE_MAX_MS or s.rms_db >= PREVOICE_MAX_DB:
            continue
        body = y[int(s.start_s * sr) : int(s.end_s * sr)].astype(np.float64)
        if len(body) < 32:
            continue
        high_low = _band_db(body, sr, 2500, 8000) - _band_db(body, sr, 60, 400)
        if high_low >= PREVOICE_MAX_HIGH_LOW_DB:
            continue
        s.label, s.ipa, s.sound_class = "STOP-BURST", None, "voiced_stop"
        s.cue_values["prevoice_high_low_db"] = high_low
    return segments


def burst_features(seg: Segment, y: np.ndarray, sr: int) -> List[float]:
    """Band levels over the first BURST_MS after a stop's release."""
    release = seg.cue_values.get("release_ms", seg.start_s * 1000.0) / 1000.0
    start = max(0, int(release * sr))
    window = y[start : start + int(BURST_MS / 1000.0 * sr)].astype(np.float64)
    return band_levels(window, sr, BURST_EDGES)


def murmur_features(seg: Segment, y: np.ndarray, sr: int) -> List[float]:
    """Band levels over a sonorant segment, then its duration and level."""
    body = y[int(seg.start_s * sr) : int(seg.end_s * sr)].astype(np.float64)
    levels = band_levels(body, sr, MURMUR_EDGES)
    return [*levels, seg.duration_ms(), seg.rms_db] if levels else []


def _sonorant_cues(segments: List[Segment]) -> None:
    """Measure F3 lowering relative to the vowels in this recording.

    Reduced F3 and a narrow F3-F2 gap can support an approximant rhotic.
    Neither identifies a trill or tap. Omit unavailable measurements.
    """
    vowels = [s.f3_hz for s in segments if s.label == "VOWEL" and 0 < s.f2_hz < s.f3_hz]
    baseline = float(np.median(vowels)) if vowels else None
    for seg in segments:
        if seg.label not in ("NASAL", "APPROXIMANT") or not 0 < seg.f2_hz < seg.f3_hz:
            continue
        seg.cue_values["f3_f2_gap_hz"] = seg.f3_hz - seg.f2_hz
        if baseline is not None:
            seg.cue_values["f3_drop_hz"] = baseline - seg.f3_hz


def _apply_manner_profile(
    segments: List[Segment],
    y: np.ndarray,
    sr: int,
    profiles: Optional[ConsonantProfiles],
    language: str,
) -> List[Segment]:
    """Nasal, lateral or other approximant for each sonorant segment.

    Runs before voicing and place are filled in. A lateral is marked so
    that _populate_voicing_and_place writes /l/ whatever its F2.
    """
    if profiles is None or language not in profiles.languages:
        return segments
    for s in segments:
        if s.label not in ("NASAL", "APPROXIMANT"):
            continue
        values = murmur_features(s, y, sr)
        if not values:
            continue
        scores = profiles.sonorant_manner.scores(values)
        manner = max(scores, key=scores.__getitem__)
        # Retain the signed evidence for nasal murmur even on close calls.
        s.cue_values["nasal_log_margin"] = scores["nasal"] - max(scores["lateral"], scores["other"])
        s.cue_values["manner_profile"] = float(profiles.sonorant_manner.classes.index(manner))
        if manner == "nasal":
            s.label = "NASAL"
        else:
            s.label = "APPROXIMANT"
            if manner == "lateral":
                s.cue_values["lateral"] = 1.0
        s.ipa = None
    return segments


_STOP_PAIRS = {"bilabial": ("p", "b"), "alveolar": ("t", "d"), "velar": ("k", "g")}

# Set (to 1.0) in a stop's cue_values by a language rule that decided its
# place: the Italian /p/-/t/ release after /s/, the German t -> k before a
# nasal, the German prevoiced /b/ recovery. _apply_stop_place_profile keeps
# those places instead of re-deciding them.
PLACE_RULE_CUE = "place_rule"


def _apply_stop_place_profile(
    segments: List[Segment],
    y: np.ndarray,
    sr: int,
    profiles: Optional[ConsonantProfiles],
    language: str,
) -> None:
    """Replace each released stop's place with the burst profile's choice.

    Voicing is kept. Voice bars written D have no release to measure. A stop
    whose place a language rule decided (PLACE_RULE_CUE) keeps it: this pass
    runs last, and before the cue existed it silently undid those rules.
    """
    if profiles is None or language not in profiles.languages:
        return
    for s in segments:
        if s.label != "STOP-BURST" or s.ipa not in ("p", "t", "k", "b", "d", "g"):
            continue
        if s.cue_values.get(PLACE_RULE_CUE):
            continue
        values = burst_features(s, y, sr)
        if not values:
            continue
        s.place = profiles.stop_place.classify(values)
        s.ipa = _STOP_PAIRS[s.place][s.ipa in ("b", "d", "g")]


def _merge_adjacent_sil(segments: List[Segment]) -> List[Segment]:
    """Merge back-to-back SIL/QUIET runs of the same label."""
    if not segments:
        return segments
    merged = [segments[0]]
    for s in segments[1:]:
        last = merged[-1]
        if s.label == last.label and s.label in ("SIL", "QUIET"):
            last.end_s = s.end_s
        else:
            merged.append(s)
    return merged


def _coalesce_nonspeech(segments: List[Segment]) -> List[Segment]:
    """Collapse any run of adjacent SIL/QUIET into one block, regardless of length.

    QUIET wins over SIL when the run is mixed: if any frame in the run had
    audible noise floor we shouldn't downgrade the whole span to SIL.
    """
    if not segments:
        return segments
    out: List[Segment] = []
    i = 0
    n = len(segments)
    while i < n:
        seg = segments[i]
        if seg.label not in ("SIL", "QUIET"):
            out.append(seg)
            i += 1
            continue
        j = i
        while j + 1 < n and segments[j + 1].label in ("SIL", "QUIET"):
            j += 1
        if j == i:
            out.append(seg)
            i += 1
            continue
        acc = segments[i]
        for k in range(i + 1, j + 1):
            acc = _merge_pair(acc, segments[k])
        acc.label = "QUIET" if any(s.label == "QUIET" for s in segments[i : j + 1]) else "SIL"
        out.append(acc)
        i = j + 1
    return out


def _acoustic_distance(a: Segment, b: Segment) -> float:
    """Small distance means adjacent segments are acoustically similar."""
    drms = abs(a.rms_db - b.rms_db) / 12.0
    dflat = abs(a.flatness - b.flatness) / 0.35
    dcent = abs(a.centroid - b.centroid) / 1800.0
    dvoice = abs(a.voiced_frac - b.voiced_frac) / 0.45
    return float(0.35 * drms + 0.25 * dflat + 0.25 * dcent + 0.15 * dvoice)


def _merge_pair(left: Segment, right: Segment) -> Segment:
    """Merge two adjacent segments with duration-weighted acoustic stats."""
    d1 = max(1e-6, left.end_s - left.start_s)
    d2 = max(1e-6, right.end_s - right.start_s)
    total = d1 + d2

    # Formants: average only over the sides that measured them. A side with
    # no formant estimate (F1 = 0, e.g. a consonant piece) would otherwise
    # pull the merged values toward zero.
    w1 = d1 if left.f1_hz > 0 else 0.0
    w2 = d2 if right.f1_hz > 0 else 0.0
    wf = w1 + w2

    def formant(a: float, b: float) -> float:
        return (a * w1 + b * w2) / wf if wf > 0 else 0.0

    f1 = formant(left.f1_hz, right.f1_hz)
    f2 = formant(left.f2_hz, right.f2_hz)
    f3 = formant(left.f3_hz, right.f3_hz)
    # A vowel label must describe the merged formants, not just the left
    # half's. Other labels keep a non-empty IPA from either side; consonant
    # IPA is re-estimated later from voicing and place.
    if left.label == "VOWEL" and f1 > 0 and f2 > 0:
        ipa: Optional[str] = _nearest_vowel(f1, f2)
    else:
        ipa = left.ipa or right.ipa
    return Segment(
        start_s=left.start_s,
        end_s=right.end_s,
        label=left.label,
        voicing="",
        place="",
        ipa=ipa,
        f0_hz=(left.f0_hz * d1 + right.f0_hz * d2) / total,
        f1_hz=f1,
        f2_hz=f2,
        f3_hz=f3,
        rms_db=(left.rms_db * d1 + right.rms_db * d2) / total,
        voiced_frac=(left.voiced_frac * d1 + right.voiced_frac * d2) / total,
        flatness=(left.flatness * d1 + right.flatness * d2) / total,
        centroid=(left.centroid * d1 + right.centroid * d2) / total,
        cue_values={},
        cue_failures=[],
    )


def _merge_micro_segments(segments: List[Segment]) -> List[Segment]:
    """Merge over-segmented micro-runs, especially SIL/QUIET alternations."""
    if len(segments) < 2:
        return segments
    merged = list(segments)
    changed = True
    while changed and len(merged) > 1:
        changed = False
        i = 0
        while i < len(merged):
            seg = merged[i]
            dur_ms = seg.duration_ms()
            target_ms = 30.0 if seg.label in ("SIL", "QUIET") else 24.0

            prev_seg = merged[i - 1] if i > 0 else None
            next_seg = merged[i + 1] if i + 1 < len(merged) else None
            run_len = 1
            if seg.label in ("SIL", "QUIET"):
                k = i
                while (
                    k + 1 < len(merged)
                    and merged[k + 1].label in ("SIL", "QUIET")
                    and merged[k + 1].label != merged[k].label
                ):
                    run_len += 1
                    k += 1

            can_merge = dur_ms < target_ms
            if not can_merge:
                i += 1
                continue

            # Quiet/silent adjacency: merge aggressively (especially tiny or alternating runs).
            if seg.label in ("SIL", "QUIET"):
                if prev_seg and prev_seg.label in ("SIL", "QUIET"):
                    merged[i - 1] = _merge_pair(prev_seg, seg)
                    del merged[i]
                    changed = True
                    i = max(0, i - 1)
                    continue
                if next_seg and next_seg.label in ("SIL", "QUIET"):
                    merged[i] = _merge_pair(seg, next_seg)
                    del merged[i + 1]
                    changed = True
                    continue
                if run_len >= 4 and next_seg is not None:
                    merged[i] = _merge_pair(seg, next_seg)
                    del merged[i + 1]
                    changed = True
                    continue

            # General micro-segment merge when neighboring labels/profiles are similar.
            options: List[Tuple[float, str]] = []
            if prev_seg and prev_seg.label == seg.label:
                options.append((_acoustic_distance(prev_seg, seg), "prev"))
            if next_seg and next_seg.label == seg.label:
                options.append((_acoustic_distance(seg, next_seg), "next"))
            if options:
                best_dist, direction = min(options, key=lambda x: x[0])
                if best_dist < 1.0:
                    if direction == "prev":
                        assert prev_seg is not None
                        merged[i - 1] = _merge_pair(prev_seg, seg)
                        del merged[i]
                        i = max(0, i - 1)
                    else:
                        assert next_seg is not None
                        merged[i] = _merge_pair(seg, next_seg)
                        del merged[i + 1]
                    changed = True
                    continue
            i += 1
    return merged


# A VOWEL segment this short next to another VOWEL is a fragment of the same
# vowel: boundary detection split it, and it would print a second symbol
# ("oo", "ae"). On the Dec 2026 eval set (all languages, both splits) about
# 450 such fragments aligned to no reference symbol. Merging fragments up to
# 50 ms on either side cut broad error from ~0.71 to ~0.69 on held-out words
# in every language; 40 and 60 ms scored about the same.
VOWEL_FRAGMENT_MAX_MS = 50.0
_ADJACENT_S = 0.011  # one hop of slack between neighbouring segments


def _absorb_vowel_fragments(segments: List[Segment]) -> List[Segment]:
    """Merge a short VOWEL fragment into the VOWEL segment beside it.

    Runs before vowel labelling, so the merged span is labelled from its
    whole formant track. Voicing follows the longer side.
    """
    out = list(segments)
    i = 0
    while i < len(out) - 1:
        left, right = out[i], out[i + 1]
        if (
            left.label == right.label == "VOWEL"
            and right.start_s - left.end_s < _ADJACENT_S
            and min(left.duration_ms(), right.duration_ms()) <= VOWEL_FRAGMENT_MAX_MS
        ):
            longer = left if left.duration_ms() >= right.duration_ms() else right
            merged = _merge_pair(left, right)
            merged.voicing = longer.voicing
            out[i : i + 2] = [merged]
            continue
        i += 1
    return out


# One analysis hop. Nothing but a stop release is this short: a lone frame
# between two other segments is a piece of one of them that a flickering
# cue (voicing, level) split off, and it would print a symbol of its own.
FRAGMENT_MAX_MS = HOP_MS + 1.0
_SPEECH_NEIGHBOURS = ("VOWEL", "NASAL", "APPROXIMANT", "FRICATIVE", "STOP-BURST")


def _absorb_frame_fragments(segments: List[Segment]) -> List[Segment]:
    """Fold one-frame sonorant or fricative pieces into a neighbouring segment.

    A fragment joins the adjacent speech segment it is acoustically closest
    to; the neighbour keeps its own label and measurements, and only its span
    grows. A fragment with no adjacent speech neighbour is not a sound at
    all and becomes QUIET. Stop releases are left alone: a real burst can
    last a single frame.
    """
    out = list(segments)
    i = 0
    while i < len(out):
        seg = out[i]
        if seg.label in ("SIL", "QUIET", "STOP-BURST") or seg.duration_ms() > FRAGMENT_MAX_MS:
            i += 1
            continue
        prev = out[i - 1] if i > 0 else None
        nxt = out[i + 1] if i + 1 < len(out) else None
        if seg.label == "FRICATIVE" and _sonorant_follows(out, i):
            # A weak onset (/h/ mostly under the quiet floor): keep it.
            i += 1
            continue
        options: List[Tuple[float, int]] = []
        if (
            prev is not None
            and prev.label in _SPEECH_NEIGHBOURS
            and seg.start_s - prev.end_s < _ADJACENT_S
        ):
            options.append((_acoustic_distance(prev, seg), i - 1))
        if (
            nxt is not None
            and nxt.label in _SPEECH_NEIGHBOURS
            and nxt.start_s - seg.end_s < _ADJACENT_S
        ):
            options.append((_acoustic_distance(seg, nxt), i + 1))
        if not options:
            out[i] = replace(seg, label="QUIET", ipa=None, voicing="", place="")
            i += 1
            continue
        _, target = min(options)
        host = out[target]
        if target < i:
            out[target] = replace(host, end_s=seg.end_s)
        else:
            out[target] = replace(host, start_s=seg.start_s)
        del out[i]
        i = max(0, i - 1)
    return out


_SONORANTS = ("VOWEL", "APPROXIMANT", "NASAL")


def _sonorant_follows(segments: List[Segment], index: int) -> bool:
    """True when a sonorant starts right after segments[index].

    A QUIET piece of at most one frame in between does not count as a gap:
    the level of a weak onset can dip under the quiet floor for a frame.
    """
    end = segments[index].end_s
    for nxt in segments[index + 1 : index + 3]:
        if nxt.start_s - end >= _ADJACENT_S:
            return False
        if nxt.label in _SONORANTS:
            return True
        if nxt.label != "QUIET" or nxt.duration_ms() > FRAGMENT_MAX_MS:
            return False
        end = nxt.end_s
    return False


def _drop_misplaced_h(segments: List[Segment], language: str) -> List[Segment]:
    """Keep /h/ only where it can occur: straight before a sonorant.

    Breath noise at a vowel's offset before a closure, and the noise tail of
    a final stop release, read as glottal frication and printed as /h/ ("hut"
    as ɔht, "yak" as jæth). In every measured language with /h/ it is a
    syllable onset, so an /h/ with no sonorant right after it is a release
    tail (joined to the stop or fricative before it) or offset breath (QUIET).
    An /h/ right after a stop release and before a sonorant is that stop's
    aspiration and joins the release. Languages that rename the glottal
    fricative to another sound (French, Portuguese: /ʁ/) are left alone,
    since that sound may end a word.
    """
    if "h" in NON_PHONEMIC_FRICATIVES.get(language, {}):
        return segments
    out = list(segments)
    i = 0
    while i < len(out):
        seg = out[i]
        if seg.label != "FRICATIVE" or seg.ipa != "h":
            i += 1
            continue
        prev = out[i - 1] if i > 0 else None
        nxt = out[i + 1] if i + 1 < len(out) else None
        if (
            nxt is not None
            and nxt.label == "FRICATIVE"
            and not nxt.ipa
            and nxt.start_s - seg.end_s < _ADJACENT_S
        ):
            # One /h/ split by a stray voiced frame: the second piece has
            # mixed voicing and so no symbol. Join it and look again.
            out[i] = replace(seg, end_s=nxt.end_s)
            del out[i + 1]
            continue
        prev_adjacent = prev is not None and seg.start_s - prev.end_s < _ADJACENT_S
        before_sonorant = _sonorant_follows(out, i)
        if prev is not None and prev_adjacent and prev.label == "STOP-BURST":
            out[i - 1] = replace(prev, end_s=seg.end_s)
            del out[i]
            continue
        if before_sonorant:
            i += 1
            continue
        if prev is not None and prev_adjacent and prev.label == "FRICATIVE":
            out[i - 1] = replace(prev, end_s=seg.end_s)
            del out[i]
            continue
        out[i] = replace(seg, label="QUIET", ipa=None, voicing="", place="", sound_class="")
        i += 1
    return out
