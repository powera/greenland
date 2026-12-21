"""Merge adjacent fragments and suppress spurious word-edge noise."""

from __future__ import annotations

from dataclasses import replace
from typing import List, Optional, Tuple

from audiotools.phonetics.ipa_symbols import NON_PHONEMIC_FRICATIVES
from audiotools.phonetics.segment_types import HOP_MS, Segment
from audiotools.phonetics.vowel_templates import _nearest_vowel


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


def _opening_fragments(segments: List[Segment]) -> List[Segment]:
    """Join a short false attack to a sonorant or sustained voiced hiss."""
    start = next(
        (i for i, s in enumerate(segments) if s.label not in ("SIL", "QUIET")),
        len(segments),
    )
    if start + 1 >= len(segments):
        return segments
    first, following = segments[start : start + 2]
    # Preserve releases anchored by the independent waveform detector.
    if first.cue_values.get("recovered_release"):
        return segments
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
