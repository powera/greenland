"""Language-specific refinements (English, Italian, German, Dutch, Portuguese)."""

from __future__ import annotations

from dataclasses import replace
from typing import List

import librosa
import numpy as np

from audiotools.phonetics.onset_features import SAMPLE_RATE as ONSET_SR
from audiotools.phonetics.onset_features import initial_stop
from audiotools.phonetics.onset_recovery import _release_segment
from audiotools.phonetics.segment_classifier import (
    CONSONANT_IPA,
    PLACE_RULE_CUE,
    _estimate_consonant_ipa,
)
from audiotools.phonetics.segment_types import FrameFeatures, HOP_MS, Segment


def _opening_fragments(segments: List[Segment]) -> List[Segment]:
    """Join a short false attack to a sonorant or sustained voiced hiss."""
    start = next(
        (i for i, s in enumerate(segments) if s.label not in ("SIL", "QUIET")),
        len(segments),
    )
    if start + 1 >= len(segments):
        return segments
    first, following = segments[start : start + 2]
    if (
        first.duration_ms() < 15
        and first.label == "STOP-BURST"
        and first.centroid < 700
        and following.label in ("NASAL", "APPROXIMANT")
        and following.voiced_frac > 0.7
    ):
        return (
            segments[:start] + [replace(following, start_s=first.start_s)] + segments[start + 2 :]
        )
    if (
        first.label == following.label == "NASAL"
        and first.f2_hz > 1950
        and following.f2_hz > 1950
        and first.duration_ms() < 20
        and following.duration_ms() > 50
    ):
        return (
            segments[:start] + [replace(following, start_s=first.start_s)] + segments[start + 2 :]
        )
    for index in range(start + 1, min(start + 4, len(segments))):
        hiss = segments[index]
        if hiss.start_s - first.start_s > 0.09 or segments[index - 1].label in (
            "SIL",
            "QUIET",
            "FRICATIVE",
            "NASAL",
        ):
            break
        if hiss.label == "FRICATIVE" and hiss.duration_ms() > 110 and hiss.centroid > 5500:
            if first.duration_ms() < 15 and all(
                s.label == "APPROXIMANT" for s in segments[start + 1 : index]
            ):
                return (
                    segments[:start]
                    + [replace(hiss, start_s=first.start_s)]
                    + segments[index + 1 :]
                )
    return segments


def _measured_span(
    seg: Segment,
    span: List[FrameFeatures],
    label: str,
    place: str,
    start_s: float,
    end_s: float,
) -> Segment:
    """Recompute interval statistics instead of copying the unsplit measurements."""
    voicing = "voiceless" if label == "FRICATIVE" else "voiced"
    return replace(
        seg,
        start_s=start_s,
        end_s=end_s,
        label=label,
        place=place,
        voicing=voicing,
        ipa=CONSONANT_IPA.get((label, voicing, place)),
        f0_hz=float(np.mean([f.f0_hz for f in span if f.voiced] or [0.0])),
        f1_hz=0.0,
        f2_hz=0.0,
        f3_hz=0.0,
        rms_db=float(np.mean([f.rms_db for f in span])),
        centroid=float(np.mean([f.centroid for f in span])),
        flatness=float(np.mean([f.flatness for f in span])),
        voiced_frac=sum(f.voiced for f in span) / len(span),
        cue_values={"refined_boundary": 1.0},
        cue_failures=[],
    )


def _italian_laterals(segments: List[Segment], y: np.ndarray, sr: int) -> None:
    """Recover intervocalic /l/ when a low F1 alone suggested a nasal."""
    for left, seg, right in zip(segments, segments[1:], segments[2:]):
        if not (
            left.label == right.label == "VOWEL"
            and seg.ipa == "n"
            and seg.label == "NASAL"
            and seg.duration_ms() >= 40
            and seg.f1_hz >= 230
            and 1300 <= seg.f2_hz <= 2100
        ):
            continue
        # Measure the steady centre to avoid borrowing high harmonics
        # from the neighbouring vowels. In these Italian voices, /n/
        # attenuates the upper formants more strongly than clear /l/.
        centre = round((seg.start_s + seg.end_s) * sr / 2)
        radius = round(0.020 * sr)
        samples = y[centre - radius : centre + radius]
        if len(samples) != 2 * radius:
            continue
        power = np.abs(np.fft.rfft(samples * np.hanning(len(samples)))) ** 2
        freq = np.fft.rfftfreq(len(samples), 1 / sr)
        total = float(power.sum())
        if total <= 0:
            continue
        upper = float(power[(freq >= 3000) & (freq < 4500)].sum()) / total
        if upper > 1e-4:  # above -40 dB relative to total power
            seg.label, seg.place, seg.ipa = "APPROXIMANT", "alveolar", "l"
            seg.cue_values["upper_formant_db"] = float(10 * np.log10(upper))


def _italian_stop_releases(
    segments: List[Segment], frames: List[FrameFeatures], sr: int
) -> List[Segment]:
    """Split a short release that was grouped into the following vowel."""
    hop = round(HOP_MS * sr / 1000)

    def trim_vowel(seg: Segment, a: int, b: int) -> Segment:
        # Retain the original formant estimate and vowel identity.
        trimmed = _measured_span(
            seg,
            frames[a:b],
            "VOWEL",
            "",
            frames[a].t,
            frames[b].t if b < len(frames) else seg.end_s,
        )
        return replace(trimmed, ipa=seg.ipa, f1_hz=seg.f1_hz, f2_hz=seg.f2_hz, f3_hz=seg.f3_hz)

    out: List[Segment] = []
    for vowel in segments:
        out.append(vowel)
        if vowel.label != "VOWEL" or len(out) < 3 or vowel.duration_ms() < 19:
            continue
        before, prev = out[-3:-1]
        j = round(vowel.start_s * sr / hop)
        if j < 6 or j + 1 >= len(frames):
            continue
        release, onset = frames[j : j + 2]
        if release.rms_db > -10 or onset.rms_db - release.rms_db < 6:
            continue
        start = j
        if (
            before.ipa == "s"
            and prev.label in ("QUIET", "SIL")
            and 35 <= prev.duration_ms() <= 125
            and release.flatness >= 0.008
        ):
            # A diffuse, lower-frequency release after /s/ favours /p/.
            # A stronger high-frequency transient favours /t/.
            if release.centroid < 3200 and release.e_4_8k < 0.05:
                place = "bilabial"
            elif release.centroid > 3200 and release.e_4_8k > 0.06:
                place = "alveolar"
            else:
                continue
            voice = "voiceless"
        elif (
            prev.label in ("VOWEL", "NASAL")
            and release.centroid > 2000
            and release.flatness > 0.015
            and release.e_4_8k > 0.01
            and onset.voiced
        ):
            # Intervocalic /d/ can retain a voice bar through closure,
            # sometimes segmented as an independent short nasal.
            while start > j - 8 and frames[start - 1].t >= prev.start_s - 0.001:
                f = frames[start - 1]
                # The analysis window just before release can already
                # contain some broadband energy from the burst.
                if not f.voiced or f.rms_db > -10 or (f.centroid > 1500 and start != j):
                    break
                start -= 1
            if sum(f.centroid < 800 for f in frames[start:j]) < 3:
                continue
            if prev.label == "NASAL":
                if before.label != "VOWEL" or prev.duration_ms() > 90:
                    continue
                start = round(prev.start_s * sr / hop)
                del out[-2]
            else:
                if frames[start].t - prev.start_s < 0.04:
                    continue
                out[-2] = trim_vowel(prev, round(prev.start_s * sr / hop), start)
            place, voice = "alveolar", "voiced"
        else:
            continue
        stop = _measured_span(
            vowel, frames[start : j + 1], "STOP-BURST", place, frames[start].t, onset.t
        )
        stop.voicing = voice
        stop.ipa = CONSONANT_IPA[(stop.label, voice, place)]
        stop.cue_values["release_centroid_hz"] = release.centroid
        stop.cue_values[PLACE_RULE_CUE] = 1.0
        out[-1:] = [stop, trim_vowel(vowel, j + 1, round(vowel.end_s * sr / hop))]
    return out


def _german_transitions(
    segments: List[Segment], frames: List[FrameFeatures], sr: int
) -> List[Segment]:
    """Separate sustained nasal murmur and the following breath from a vowel."""
    hop = round(HOP_MS * sr / 1000)
    out: List[Segment] = []
    for i, seg in enumerate(segments):
        previous = out[-1] if out else None
        out.append(seg)
        if not previous:
            continue
        start = round(seg.start_s * sr / hop)
        end = min(len(frames), round(seg.end_s * sr / hop))
        if (
            previous.label == "STOP-BURST"
            and seg.ipa == "w"
            and i + 1 < len(segments)
            and segments[i + 1].label == "FRICATIVE"
            and seg.cue_values.get("antiformant_hz", 0) > 0
            and sum(f.voiced and f.low_e > 0.99 and f.centroid < 600 for f in frames[start:end])
            >= 5
        ):
            seg.label, seg.place, seg.ipa = "NASAL", "alveolar", "n"
            seg.cue_values["syllabic_murmur"] = 1.0
        if previous.label != "NASAL" or seg.label != "VOWEL" or end - start < 14:
            continue
        # A short broadband interval can stay marked voiced by the pitch
        # tracker when it sits between a nasal and a strongly voiced vowel.
        noise = [
            j
            for j in range(start, min(start + 11, end - 6))
            if frames[j].low_e < 0.35 and frames[j].centroid > 2400
        ]
        if len(noise) < 4 or noise[-1] - noise[0] + 1 != len(noise):
            continue
        cut = noise[-1] + 1
        if np.mean([f.centroid for f in frames[cut : cut + 6]]) > 1600:
            continue
        out[-1:] = [
            _measured_span(
                seg,
                frames[start:cut],
                "FRICATIVE",
                "glottal",
                seg.start_s,
                frames[cut].t,
            ),
            _measured_span(seg, frames[cut:end], "VOWEL", "", frames[cut].t, seg.end_s),
        ]
    return out


def _german_nasal_boundaries(
    segments: List[Segment], frames: List[FrameFeatures], sr: int
) -> List[Segment]:
    """Find a nasal murmur inside a voiced span before a stop closure."""
    result: List[Segment] = []
    hop = round(HOP_MS * sr / 1000)
    for i, seg in enumerate(segments):
        result.append(seg)
        if seg.label not in ("VOWEL", "APPROXIMANT") or seg.duration_ms() < 140:
            continue
        # The vowel and nasal can have nearly identical RMS. Look for
        # a sustained loss of upper harmonics before a separate release.
        if i + 2 >= len(segments) or segments[i + 1].label not in ("QUIET", "SIL"):
            continue
        stop = segments[i + 2]
        if stop.label != "STOP-BURST" or stop.start_s - seg.end_s > 0.12:
            continue
        start = round(seg.start_s * sr / hop)
        end = min(len(frames), round(seg.end_s * sr / hop))
        split = end
        while split > start:
            f = frames[split - 1]
            if f.low_e < 0.93 or f.centroid > 1250 or not f.voiced:
                break
            split -= 1
        if end - split < 5 or split - start < 6:
            continue
        if sum(f.low_e < 0.55 and f.voiced for f in frames[start:split]) < 4:
            continue
        # A compact mid-frequency release favors a velar over a dental.
        if stop.ipa == "t" and stop.cue_values.get("ratio_2_4_vs_4_8", 0) > 2:
            stop.place, stop.ipa = "velar", "k"
            stop.cue_values[PLACE_RULE_CUE] = 1.0
        if stop.place not in ("velar", "alveolar", "bilabial"):
            continue
        for a, b, label in ((start, split, "VOWEL"), (split, end, "NASAL")):
            span = frames[a:b]
            place = stop.place if label == "NASAL" else ""
            part = _measured_span(
                seg,
                span,
                label,
                place,
                seg.start_s if a == start else frames[a].t,
                seg.end_s if b == end else frames[b].t,
            )
            if a == start:
                result[-1] = part
            else:
                result.append(part)
    return result


def _recover_prevoiced_b(segments: List[Segment], y: np.ndarray, sr: int) -> List[Segment]:
    """Recover a German word-initial bilabial release after a low voice bar.

    The 25 ms frames can absorb a short release into the first vowel.
    The preceding closure may be quiet or look like a separate sonorant.
    Require corroborating evidence from *both* the closure and the attack.
    """
    first = next((i for i, s in enumerate(segments) if s.label not in ("SIL", "QUIET")), None)
    if (
        first is None
        or first == 0
        or segments[first].label not in ("VOWEL", "NASAL", "APPROXIMANT")
    ):
        return segments
    samples = librosa.resample(y.astype(np.float64), orig_sr=sr, target_sr=ONSET_SR)
    try:
        place, cues = initial_stop(samples)
    except ValueError:
        return segments
    release = cues["release_ms"] / 1000
    if not (
        place == "bilabial"
        and release >= 0.085
        and 0 <= cues.get("vot_ms", -1) < 55
        and -25 <= cues.get("attack_tilt_db", 0) <= -4
        and cues.get("aspiration_db", 0) < -16
    ):
        return segments

    # Inspect the closure away from the release and its spectral leakage.
    stop_sample = round(release * ONSET_SR)
    bar = samples[stop_sample - round(0.085 * ONSET_SR) : stop_sample - round(0.015 * ONSET_SR)]
    if np.mean(bar**2) < np.max(samples**2) * 10 ** (-42 / 10):
        return segments
    power = np.abs(np.fft.rfft(bar * np.hanning(len(bar)))) ** 2
    frequencies = np.fft.rfftfreq(len(bar), 1 / ONSET_SR)
    peak = float(frequencies[np.argmax(power)])
    if not 70 <= peak <= 300:
        return segments
    # A voice bar should put at least 99% of its energy below 400 Hz.
    for cutoff, limit in ((400, -20), (1000, -42), (2000, -45)):
        if power[frequencies > cutoff].sum() > power.sum() * 10 ** (limit / 10):
            return segments

    # Only replace the lead-in. Never overwrite a detected fricative,
    # a stop or a preceding vowel, or invent a boundary mid-vowel.
    following = first
    while following < len(segments) and segments[following].end_s < release + 0.005:
        if segments[following].label not in ("QUIET", "SIL", "NASAL", "APPROXIMANT"):
            return segments
        following += 1
    if following < len(segments) and segments[following].label in ("QUIET", "SIL"):
        following += 1
    if following >= len(segments):
        return segments
    target = segments[following]
    if (
        target.label not in ("VOWEL", "APPROXIMANT", "NASAL")
        or abs(target.start_s - release) > 0.015
    ):
        return segments
    end = max(target.start_s, release + 0.005)
    start = min(segments[first].start_s, release - 0.005)
    if end >= target.end_s or start <= segments[first - 1].start_s:
        return segments
    burst = _release_segment(y, sr, start, end)
    if burst is None:
        return segments
    burst.place, burst.voicing, burst.ipa = place, "voiced", "b"
    burst.cue_values.update(cues, prevoice_peak_hz=peak)
    burst.cue_values[PLACE_RULE_CUE] = 1.0
    return [
        *segments[: first - 1],
        replace(segments[first - 1], end_s=start),
        burst,
        replace(target, start_s=end),
        *segments[following + 1 :],
    ]


def _refine_word_edges(segments: List[Segment], language: str) -> None:
    """Recheck edge phones for the provisional European inventories.

    Retain the original intervals for inspection, including release noise
    that should not contribute a second IPA symbol to the transcription.
    """
    speech = [s for s in segments if s.label not in ("SIL", "QUIET")]
    if len(speech) < 2:
        return
    _refine_initial(speech[0], speech[1], language)
    _refine_final(speech[-2], speech[-1], language)


def _refine_initial(first: Segment, following: Segment, language: str) -> None:
    cues = first.cue_values
    if (
        first.label == "NASAL"
        and following.label == "VOWEL"
        and first.voiced_frac >= 0.7
        and first.centroid > 2000
        and first.rms_db < -11
        and 0 < first.f2_hz < 2000
    ):
        # The nasal/fricative distinction is still uncertain. Flag this
        # for review without replacing the phone in the transcription.
        first.cue_failures.append("possible_labiodental_fricative")
        return
    if (
        language == "nl"
        and first.ipa == "h"
        and first.duration_ms() >= 75
        and first.flatness > 0.1
        and cues.get("noise_peak_hz", 0) >= 1600
    ):
        # Broad Dutch onset transcription; the surface realization may devoice.
        first.place, first.voicing = "velar", "voiced"
        first.ipa = _estimate_consonant_ipa(first.label, first.voicing, first.place)


def _refine_final(previous: Segment, last: Segment, language: str) -> None:
    if last.label != "FRICATIVE":
        return
    if (last.ipa == "h" and last.duration_ms() <= 30) or (
        last.ipa == "θ"
        and previous.ipa == "t"
        and last.start_s - previous.end_s < 0.015
        and last.duration_ms() <= 70
    ):
        last.ipa = None
        last.cue_failures.append("short_final_noise")
        return
    if (
        language in ("de", "nl")
        and last.ipa == "h"
        and last.duration_ms() >= 75
        and last.flatness > 0.1
    ):
        last.place, last.voicing = "velar", "voiceless"
    elif (
        last.ipa in ("z", "ʒ")
        and last.duration_ms() >= 120
        and last.voiced_frac < 0.2
        # Weak high-frequency noise may instead be a diffuse /f/.
        and (last.ipa != "z" or last.rms_db > -13)
    ):
        # A brief voice bar at the vowel boundary shouldn't voice a
        # sustained, otherwise unvoiced sibilant.
        last.voicing = "voiceless"
        if language == "pt":
            last.place = "post-alveolar"
        elif language == "de" and last.ipa == "ʒ" and last.rms_db < -14 and last.flatness > 0.07:
            last.place = "palatal"
    else:
        return
    last.ipa = _estimate_consonant_ipa(last.label, last.voicing, last.place)


def _german_secondary_release(segments: List[Segment]) -> None:
    """Drop the IPA of a second release spike inside one aspiration interval.

    Multiple release spikes inside one aspiration interval do not imply a
    second stop. Keep the spike visible in the timeline.
    """
    active = [s for s in segments if s.label not in ("SIL", "QUIET")]
    if len(active) < 3:
        return
    initial, echo, breath = active[:3]
    if (
        initial.ipa == "k"
        and echo.ipa == "t"
        and breath.ipa == "h"
        and echo.duration_ms() < 15
        and echo.end_s - initial.start_s < 0.04
        and breath.start_s - echo.end_s < 0.03
        and initial.cue_values.get("vot_ms", 0) > 90
    ):
        echo.ipa = None
        echo.cue_failures.append("secondary_release")
