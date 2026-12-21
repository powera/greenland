#!/usr/bin/env python3
"""
Phonetic segmenter and classifier.

Takes a WAV file, produces a timeline of phone-like segments:

    0.000s - 0.082s   SIL
    0.082s - 0.151s   STOP-BURST  (unvoiced, broadband burst)
    0.151s - 0.288s   VOWEL  /u/   (F1=340Hz F2=880Hz, F0=210Hz)
    0.288s - 0.402s   APPROXIMANT  (voiced, formant transition)
    ...

Method (signal processing, rules and fitted acoustic profiles):

1. STFT with 25 ms window, 10 ms hop.
2. Per-frame features derived from the magnitude spectrum:
   - rms_db                  : loudness
   - voiced                  : bool from autocorrelation peak strength
   - f0_hz                   : pitch estimate when voiced
   - low_band_energy         : 0-500 Hz relative energy (nasal murmur / F1)
   - mid_band_energy         : 500-2500 Hz (vowel formants)
   - high_band_energy        : 4-8 kHz (fricative / burst noise)
   - spectral_centroid       : brightness
   - spectral_flatness       : tonality (0 tonal, 1 noise)
   - zcr                     : zero-crossing rate
3. Segmentation via spectral novelty: smoothed cosine distance between
   adjacent frame feature vectors; local maxima above a threshold are
   boundaries.
4. Classify each segment from its mean features using a rule cascade
   (SIL -> STOP-BURST -> FRICATIVE -> NASAL -> APPROXIMANT -> VOWEL).
   For vowels, estimate F1/F2 via LPC and look up the nearest cardinal
   vowel on a standard chart to get an IPA label.
5. Report overall pitch, tempo (syllable rate), and artifact hints
   (clipping, silence gaps, abrupt pitch jumps).

This module holds the pipeline order (analyze) and the CLI. The steps live in:

    segment_types       Segment, FrameFeatures, ClipAnalysis, frame constants
    frame_features      steps 1-3 and 5: STFT features, boundaries, clip stats
    formants            LPC formants, formant tracks, periodicity
    segment_classifier  step 4: rule classifier, voicing and place
    segment_merging     fragment merging and word-edge cleanup
    vowel_boundaries    glides and nasal murmurs inside vowels
    vowel_templates     vowel formant templates and the vowel classifier
    onset_recovery      word-initial consonants folded into the first vowel
    medial_recovery     weak releases and sustained frication after internal closures
    language_rules      German, Dutch, Portuguese refinements
    segmenter_report    HTML and text output

CLI:
    PYTHONPATH=src python -m audiotools.phonetics.phonetic_segmenter clip.wav
    PYTHONPATH=src python -m audiotools.phonetics.phonetic_segmenter --batch data/
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import librosa
import numpy as np

from audiotools.phonetics.consonant_profiles import load_profiles
from audiotools.phonetics.formants import (
    TRACK_CEILING_HZ,
    TRACK_LPC_ORDER,
    _formant_track,
    _track_point,
)
from audiotools.phonetics.frame_features import (
    _artifact_notes,
    _estimate_syllable_rate,
    _f1_jump_boundaries,
    _recover_creaky_voicing,
    _segment_stats,
    _split_aspirated_bursts,
    _voiced_valleys,
    compute_frame_features,
    find_boundaries,
)
from audiotools.phonetics.language_rules import (
    _german_secondary_release,
    _german_transitions,
    _recover_prevoiced_b,
    _refine_word_edges,
)
from audiotools.phonetics.medial_recovery import _split_vowel_releases, recover_medial_releases
from audiotools.phonetics.onset_features import SAMPLE_RATE as ONSET_SR
from audiotools.phonetics.onset_features import (
    StopPlace,
    frication_cues,
    initial_stop,
    transition_cues,
)
from audiotools.phonetics.onset_recovery import (
    _anchor_mandarin_stop,
    _recover_initial_onset,
    _recover_initial_release,
)
from audiotools.phonetics.place_detection import (
    english_sonorant,
    fricative_place_from_noise,
)
from audiotools.phonetics.segment_classifier import (
    MEASURED_LANGUAGES,
    _apply_manner_profile,
    _sonorant_cues,
    _apply_stop_place_profile,
    _demote_noise_floor_bursts,
    _estimate_consonant_ipa,
    _language_symbols,
    _populate_voicing_and_place,
    _refine_stop_vs_fricative,
    _refine_voiced_releases,
    _relabel_liquids,
    _relabel_prevoicing,
    _relabel_voice_bars,
    _sibilant_voicing,
    burst_features,
    classify_segment,
    murmur_features,
)
from audiotools.phonetics.segment_merging import (
    _absorb_frame_fragments,
    _absorb_vowel_fragments,
    _coalesce_nonspeech,
    _drop_misplaced_h,
    _merge_adjacent_sil,
    _merge_micro_segments,
    _opening_fragments,
)
from audiotools.phonetics.segment_types import (
    HOP_MS,
    SAMPLE_RATE,
    ClipAnalysis,
    FrameFeatures,
    Segment,
)
from audiotools.phonetics.segmenter_report import (
    _write_index,
    format_html,
    format_text,
)
from audiotools.phonetics.ipa_symbols import VOICED_STOP_SYMBOL
from audiotools.phonetics.vowel_boundaries import (
    _split_glide_onsets,
    _split_internal_nasals,
    _split_pre_stop_nasals,
)
from audiotools.phonetics.vowel_templates import (
    _PROVISIONAL_VOWELS,
    AFTER_SIBILANT_ONLY,
    MALE_F0_CEILING_HZ,
    VOWEL_OFFSET_FRAC,
    VOWEL_ONSET_FRAC,
    VOWEL_TEMPLATES,
    VowelProfile,
    VowelTemplate,
    _classify_vowel_trajectory,
    load_vowel_profile,
)

# Re-exported for callers of the former single-file module.
__all__ = [
    "ClipAnalysis",
    "SAMPLE_RATE",
    "Segment",
    "VOWEL_TEMPLATES",
    "VowelProfile",
    "VowelTemplate",
    "analyze",
    "burst_features",
    "compute_frame_features",
    "format_html",
    "format_text",
    "load_vowel_profile",
    "murmur_features",
]


def _label_vowels(
    segments: List[Segment],
    y: np.ndarray,
    sr: int,
    language: str,
    mean_f0: float,
    vowel_profile: Optional[VowelProfile] = None,
    frames: Optional[List[FrameFeatures]] = None,
) -> List[Segment]:
    """Final vowel labeling, after every merge pass.

    Tracks formants across each VOWEL segment, samples them at 20% and 80%,
    and picks the nearest template for the language and voice type (male
    or female set, chosen by F0). F1/F2 on the segment become the 50% point.

    Lobanov speaker normalization was tried (z-score templates derived from
    the Hillenbrand per-talker data) and scored worse on the calibration
    set, whose 65 clips cover only 8 vowel categories and so give a skewed
    voice mean and spread. Revisit with a balanced sample per voice.
    """
    if vowel_profile is not None and (language != "en" or not vowel_profile):
        raise ValueError("Expected a nonempty English vowel profile for English analysis")
    sex = "male" if 0 < mean_f0 < MALE_F0_CEILING_HZ else "female"
    templates = VOWEL_TEMPLATES.get((language, sex)) or VOWEL_TEMPLATES.get((language, "male"))
    if templates is None:
        raise ValueError(f"No vowel templates for language {language!r}")
    segments = _split_glide_onsets(segments, y, sr, TRACK_CEILING_HZ[sex])
    if frames is not None:
        segments = _split_internal_nasals(segments, frames, y, sr, TRACK_CEILING_HZ[sex])
    if language == "de" and frames is not None:
        segments = _german_transitions(segments, frames, sr)
    restricted = AFTER_SIBILANT_ONLY.get(language, set())
    for idx, s in enumerate(segments):
        if s.label != "VOWEL":
            continue
        prev = segments[idx - 1] if idx > 0 else None
        allowed = templates
        if restricted and (prev is None or prev.label not in ("FRICATIVE", "STOP-BURST")):
            allowed = {k: v for k, v in templates.items() if k not in restricted}
        a = max(0, int(s.start_s * sr))
        b = min(len(y), int(s.end_s * sr))
        track = _formant_track(y[a:b], sr, ceiling_hz=TRACK_CEILING_HZ[sex], order=TRACK_LPC_ORDER)
        p20 = _track_point(track, VOWEL_ONSET_FRAC)
        p50 = _track_point(track, 0.5)
        p80 = _track_point(track, VOWEL_OFFSET_FRAC)
        if min(p20 + p80) <= 0:
            continue
        s.ipa = _classify_vowel_trajectory(p20, p80, vowel_profile or allowed.items())
        s.f1_hz, s.f2_hz = p50
        s.cue_values = dict(s.cue_values or {})
        s.cue_values.update({"f1_20": p20[0], "f2_20": p20[1], "f1_80": p80[0], "f2_80": p80[1]})
    return segments


def _refine_consonants(
    segments: List[Segment],
    y: np.ndarray,
    sr: int,
    language: str,
    stop: Optional[Tuple[StopPlace, Dict[str, float]]] = None,
) -> List[Segment]:
    """Use waveform evidence after glide splitting and final vowel boundaries."""
    segments = _opening_fragments(segments)
    first = next((i for i, s in enumerate(segments) if s.label not in ("SIL", "QUIET")), -1)
    if (
        language != "zh"
        and first >= 0
        and (
            segments[first].label == "STOP-BURST"
            or (language == "en" and first > 0 and segments[first].label == "VOWEL")
        )
    ):
        opening = librosa.resample(y.astype(np.float64), orig_sr=sr, target_sr=ONSET_SR)
        try:
            stop = initial_stop(opening)
        except ValueError:
            if segments[first].label == "STOP-BURST":
                segments[first].cue_failures.append("missing_release")
        if stop and segments[first].label == "VOWEL":
            segments = _recover_initial_release(segments, first, y, sr, stop[1])
    for index, seg in enumerate(segments):
        if seg.label not in ("FRICATIVE", "NASAL", "APPROXIMANT", "STOP-BURST"):
            continue
        initial = index == first
        # Only bridge a short aspiration or transition, never a silent gap.
        vowel: Optional[Segment] = None
        for candidate in segments[index + 1 : index + 4]:
            if candidate.start_s - seg.end_s > 0.12 or candidate.label in (
                "SIL",
                "QUIET",
                "STOP-BURST",
            ):
                break
            if candidate.label == "VOWEL":
                vowel = candidate
                break
        nucleus = y[0:0]
        if vowel is not None:
            nucleus = y[int(vowel.start_s * sr) : int(min(vowel.end_s, vowel.start_s + 0.10) * sr)]
        cues = seg.cue_values
        if len(nucleus) >= 0.065 * sr and seg.label != "FRICATIVE":
            cues.update(transition_cues(_formant_track(nucleus, sr, order=TRACK_LPC_ORDER)))
        if seg.label == "STOP-BURST" and initial:
            if stop is None:
                continue
            place, timing = stop
            if not seg.start_s * 1000 - 40 <= timing["release_ms"] <= seg.end_s * 1000 + 60:
                seg.cue_failures.append("release_outside_onset")
                continue
            cues.update(timing)
            seg.place = place
            if (
                cues.get("gap_onset", float("inf")) < 500
                and cues.get("gap_change", 0) > 350
                and cues.get("f2_onset", 0) > 1400
            ):
                seg.place = "velar"
            if "vot_ms" in cues:
                aspirated = cues["vot_ms"] >= 45 and (
                    language == "zh" or cues.get("aspiration_db", 0) > -20
                )
                cues["aspirated"] = float(aspirated)
                if language == "en":
                    seg.voicing = "voiceless" if aspirated else "voiced"
                elif language == "zh":
                    seg.voicing = "voiceless"
            else:
                seg.cue_failures.append("missing_vot")
        elif seg.label == "FRICATIVE":
            noise = y[int(seg.start_s * sr) : int(seg.end_s * sr)].astype(float)
            cues.update(frication_cues(noise, nucleus, sr))
            if "noise_peak_hz" not in cues:
                continue
            seg.place = fricative_place_from_noise(cues, seg.duration_ms())
            if seg.place in ("alveolar", "post-alveolar"):
                if language in MEASURED_LANGUAGES:
                    seg.voicing = _sibilant_voicing(seg, noise, sr)
                else:
                    seg.voicing = (
                        "voiced"
                        if cues["voice_bar_db"] > -27 or seg.voiced_frac >= 0.5
                        else "voiceless"
                    )
        elif initial and language == "en" and seg.label in ("NASAL", "APPROXIMANT"):
            seg.label, seg.place = english_sonorant(seg)
        else:
            continue
        seg.ipa = _estimate_consonant_ipa(seg.label, seg.voicing, seg.place) or None
        if seg.sound_class == "voiced_stop":
            # The onset detector measured a place for this voice bar.
            if seg.ipa:
                seg.sound_class = ""
            else:
                seg.ipa = VOICED_STOP_SYMBOL
        if language == "zh" and seg.label == "STOP-BURST" and seg.ipa and cues.get("aspirated"):
            seg.ipa += "ʰ"
    return segments


def analyze(
    path: str,
    language: str = "en",
    *,
    vowel_profile: Optional[VowelProfile] = None,
    recover_b: bool = False,
    use_consonant_profiles: bool = True,
) -> ClipAnalysis:
    """Segment and label a clip.

    use_consonant_profiles=False skips the fitted stop-place and sonorant-
    manner profiles; profile_calibration.py uses it to measure the rule-
    based labels the profiles are fitted against.
    """
    language = language.lower().replace("_", "-")
    sr = SAMPLE_RATE
    profiles = load_profiles() if use_consonant_profiles else None
    y, _ = librosa.load(path, sr=sr)
    duration_s = len(y) / sr
    # Search the waveform even when the coarse segmenter would see only a vowel.
    stop = None
    if language == "zh":
        samples = librosa.resample(y.astype(np.float64), orig_sr=sr, target_sr=ONSET_SR)
        try:
            stop = initial_stop(samples, mandarin=True)
        except ValueError:
            pass  # No sustained activity. Leave the silence classifier in control.
    frames = compute_frame_features(y, sr)

    # Two thresholds:
    #   silence_floor  = deep noise floor (SIL below this)
    #   quiet_floor    = "below active speech" (QUIET between the two)
    # The 5th-percentile RMS is essentially the noise floor for clips like
    # these that contain silence; librosa.amplitude_to_db uses ref=max, so
    # speech peaks sit near 0 dB.
    rms_vec = np.array([f.rms_db for f in frames])
    noise_floor = float(np.percentile(rms_vec, 5))
    silence_floor = noise_floor + 6.0
    # Quiet floor: 20 dB below peak, but always above silence_floor.
    quiet_floor = max(silence_floor + 3.0, -22.0)
    _recover_creaky_voicing(frames, quiet_floor)

    boundaries = find_boundaries(frames, quiet_floor_db=quiet_floor)
    boundaries = _split_aspirated_bursts(frames, boundaries)
    boundaries = _f1_jump_boundaries(y, sr, frames, boundaries)
    boundaries = _voiced_valleys(frames, boundaries, quiet_floor)

    segments: List[Segment] = []
    hop_samples = int(round(HOP_MS * sr / 1000))
    for a, b in zip(boundaries[:-1], boundaries[1:]):
        stats = _segment_stats(frames, a, b, quiet_floor)
        start_s = frames[a].t
        end_s = frames[b - 1].t + HOP_MS / 1000 if b - 1 < len(frames) else duration_s
        start_sample = max(0, int(start_s * sr))
        end_sample = min(len(y), int(end_s * sr))
        label, ipa, f1, f2, f3, cue_failures = classify_segment(
            stats,
            y,
            sr,
            start_sample,
            end_sample,
            silence_floor,
            quiet_floor,
        )
        segments.append(
            Segment(
                start_s=float(start_s),
                end_s=float(end_s),
                label=label,
                voicing="",
                place="",
                ipa=ipa,
                f0_hz=stats["f0_hz"],
                f1_hz=float(f1),
                f2_hz=float(f2),
                f3_hz=float(f3),
                rms_db=stats["rms_db"],
                voiced_frac=stats["voiced_frac"],
                flatness=stats["flatness"],
                centroid=stats["centroid"],
                cue_values={
                    "slope": stats["spec_slope"],
                    "roll85": stats["rolloff85"],
                    "roll95": stats["rolloff95"],
                    "skew": stats["spec_skew"],
                    "kurt": stats["spec_kurtosis"],
                    "ratio_2_4_vs_4_8": stats["ratio_24_to_48"],
                    "ratio_4_8_vs_8p": stats["ratio_48_to_8p"],
                    "rise_db": stats["onset_rise_db"],
                    "decay_db": stats["onset_decay_db"],
                    "burst_impulse_db": stats["burst_impulse_db"],
                    "pre_sil_ms": stats["pre_release_sil_ms"],
                    "post_voice_lag_ms": stats["post_voicing_lag_ms"],
                    "antiformant_hz": stats.get("antiformant_hz", 0.0),
                },
                cue_failures=cue_failures,
            )
        )

    segments = _refine_stop_vs_fricative(segments)
    segments = _refine_voiced_releases(segments)
    segments = _demote_noise_floor_bursts(segments, quiet_floor)
    segments = _merge_adjacent_sil(segments)
    segments = _merge_micro_segments(segments)
    segments = _coalesce_nonspeech(segments)
    segments = _relabel_voice_bars(segments)
    segments = _relabel_liquids(segments)
    segments = _recover_initial_onset(segments, y, sr, language)
    segments = _relabel_prevoicing(segments, y, sr, language)
    segments = _apply_manner_profile(segments, y, sr, profiles, language)
    if stop is not None:
        segments = _anchor_mandarin_stop(segments, y, sr, stop[1])
    segments = _absorb_frame_fragments(segments)
    segments = _populate_voicing_and_place(segments)
    segments = _split_pre_stop_nasals(segments, frames, sr)
    segments = _absorb_vowel_fragments(segments)

    voiced_f0s = [f.f0_hz for f in frames if f.voiced and f.f0_hz > 0]
    mean_f0 = float(np.mean(voiced_f0s)) if voiced_f0s else 0.0
    vowel_spans = [(s.start_s, s.end_s) for s in segments if s.label == "VOWEL"]
    vowel_f0s = [
        f.f0_hz
        for f in frames
        if f.voiced and f.f0_hz > 0 and any(a <= f.t < b for a, b in vowel_spans)
    ]
    base_f0 = float(np.median(vowel_f0s)) if vowel_f0s else 0.0
    segments = _label_vowels(segments, y, sr, language, base_f0, vowel_profile, frames)
    segments = _refine_consonants(segments, y, sr, language, stop)
    if language == "de":
        _german_secondary_release(segments)
    if recover_b and language == "de":
        segments = _recover_prevoiced_b(segments, y, sr)
    if language in _PROVISIONAL_VOWELS:
        _refine_word_edges(segments, language)
    segments = _split_vowel_releases(segments, frames, sr)
    segments = recover_medial_releases(segments, y, sr)
    segments = _drop_misplaced_h(segments, language)
    segments = _coalesce_nonspeech(segments)
    _apply_stop_place_profile(segments, y, sr, profiles, language)
    _sonorant_cues(segments)
    _language_symbols(segments, language)
    f0_std = float(np.std(voiced_f0s)) if voiced_f0s else 0.0
    syll_rate = _estimate_syllable_rate(frames, duration_s)
    clip_ratio, notes = _artifact_notes(y, sr, frames)

    return ClipAnalysis(
        path=path,
        duration_s=float(duration_s),
        segments=segments,
        mean_f0_hz=mean_f0,
        f0_std_hz=f0_std,
        base_f0_hz=base_f0,
        syllable_rate_hz=syll_rate,
        clipping_ratio=clip_ratio,
        artifact_notes=notes,
        language=language,
    )


def _write_html_for(
    path: Path,
    out_dir: Path,
    vowel_profile: Optional[VowelProfile] = None,
    language: str = "en",
    recover_b: bool = False,
) -> Tuple[Path, ClipAnalysis]:
    res = analyze(str(path), language=language, vowel_profile=vowel_profile, recover_b=recover_b)
    sr = SAMPLE_RATE
    y, _ = librosa.load(str(path), sr=sr)
    html_text = format_html(res, y, sr)
    out_path = out_dir / (path.stem + ".html")
    out_path.write_text(html_text, encoding="utf-8")
    return out_path, res


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("path", help="WAV file, or directory if --batch")
    p.add_argument(
        "--language",
        type=str.lower,
        choices=sorted({lang for lang, _ in VOWEL_TEMPLATES}),
        default="en",
    )
    p.add_argument("--batch", action="store_true", help="process every .wav in path")
    p.add_argument("--format", choices=["text", "json", "html"], default="text")
    p.add_argument("--json", action="store_true", help="(deprecated) same as --format json")
    p.add_argument("--out", help="output directory for HTML (default: ./segmenter_html)")
    p.add_argument(
        "--vowel-profile",
        type=Path,
        help="English vowel exemplar JSON (restricts output to the supplied inventory)",
    )
    p.add_argument(
        "--recover-b",
        action="store_true",
        help="Experimental German prevoiced /b/ recovery",
    )
    args = p.parse_args()
    if args.recover_b and args.language != "de":
        p.error("--recover-b requires --language de")
    if args.vowel_profile and args.language != "en":
        p.error("--vowel-profile requires English")
    profile = load_vowel_profile(args.vowel_profile) if args.vowel_profile else None

    if args.json:
        args.format = "json"

    root = Path(args.path)
    paths = sorted(root.glob("*.wav")) if args.batch else [root]

    if args.format == "html":
        out_dir = Path(args.out) if args.out else Path("segmenter_html")
        out_dir.mkdir(parents=True, exist_ok=True)
        entries = []
        for pp in paths:
            out_path, res = _write_html_for(pp, out_dir, profile, args.language, args.recover_b)
            print(f"wrote {out_path}", file=sys.stderr)
            entries.append((out_path, res))
        if args.batch or len(entries) > 1:
            idx = _write_index(out_dir, entries)
            print(f"wrote {idx}", file=sys.stderr)
        return

    results = [
        analyze(
            str(pp),
            language=args.language,
            vowel_profile=profile,
            recover_b=args.recover_b,
        )
        for pp in paths
    ]
    if args.format == "json":
        print(
            json.dumps(
                [
                    {
                        **{k: v for k, v in asdict(r).items() if k != "segments"},
                        "segments": [asdict(s) for s in r.segments],
                    }
                    for r in results
                ],
                indent=2,
            )
        )
    else:
        for r in results:
            print(format_text(r))
            print()


if __name__ == "__main__":
    main()
