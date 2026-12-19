"""Conservative, read-only review hints for isolated words."""

from __future__ import annotations

import subprocess
from functools import lru_cache

from audiotools.phonetics.segment_types import Segment

_VOWELS = set("aeiouyɑɐʊʌɛæɪɨəɤʉʏøœɔɒɜɵɯɶɞɚɝɘᵻ")
_VOICES = {"fr", "de", "es", "it", "pt", "sv", "nl", "lt", "en-us"}


@lru_cache(maxsize=4096)
def _phones(word: str, voice: str) -> tuple[str, ...]:
    """Keep eSpeak phone boundaries so diphthongs count once."""
    try:
        result = subprocess.run(
            ["espeak-ng", "-q", "--ipa=1", "-v", voice],
            input=word + "\n",
            text=True,
            capture_output=True,
            timeout=2,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return ()
    ipa = result.stdout.strip().replace("ˈ", "").replace("ˌ", "")
    # Skip alternative readings and eSpeak's embedded language switches.
    if "(" in ipa or any(c.isspace() for c in ipa):
        return ()
    return tuple(p for p in ipa.split("_") if p)


def word_flags(segments: list[Segment], language: str, word: str) -> dict[str, str]:
    """Return independent reason codes and evidence, never a disposition."""
    voice = "en-us" if language == "en" else language
    if voice not in _VOICES or not word.isalpha() or len(word) > 64:
        return {}
    sounds = [s for s in segments if s.label not in ("QUIET", "SIL")]
    target = _phones(word, voice)
    if not sounds or not target:
        return {}
    flags = {}
    last = sounds[-1]
    ends_in_vowel = target[-1][0] in _VOWELS
    # A stop release at the end naturally lacks subsequent voicing.
    # Require a closure and a distinct impulse to exclude weak noise tails.
    if (
        ends_in_vowel
        # Reduction of a weak final vowel can expose a legitimate stop.
        and not (len(target) > 1 and target[-2] == last.ipa)
        and last.label == "STOP-BURST"
        and last.ipa in ("p", "t", "k", "b", "d", "g", "ɡ")
        and 0.01 <= last.end_s - last.start_s <= 0.085
        # Detached clicks after a long pause can look like releases.
        and 20 <= last.cue_values.get("pre_sil_ms", 0) <= 140
        and last.cue_values.get("burst_impulse_db", 0) >= 20
        and last.rms_db >= -24
    ):
        flags["unexpected_final"] = (
            f"Unexpected final consonant — /{last.ipa}/ at {last.start_s:.2f} s. "
            f"Estimated {language} pronunciation /{''.join(target)}/ ends in a vowel."
        )
        english = _phones(word, "en-us") if voice != "en-us" else ()
        if english and english[-1] == last.ipa:
            flags["possible_english"] = (
                f"Possible wrong language — the ending matches English /{''.join(english)}/. "
                "Listen for an English reading of the same spelling."
            )

    # Compare active speech with the expected nucleus count. A missing
    # vowel alone is common when the segmenter merges neighbouring vowels.
    expected = sum(p[0] in _VOWELS for p in target)
    observed = sum(s.label == "VOWEL" for s in sounds)
    span = last.end_s - sounds[0].start_s
    if (
        expected >= 4
        and 0 < observed <= expected / 2
        and span < 0.20 * expected
        and ends_in_vowel
        and last.label not in ("VOWEL", "APPROXIMANT")
        # A short unclassified tail can follow a fully articulated vowel.
        and not any(s.label == "VOWEL" and last.end_s - s.end_s < 0.07 for s in sounds)
        and "unexpected_final" not in flags
    ):
        flags["possible_truncation"] = (
            f"Possible truncation — {observed} vowel segments in {span:.2f} s of speech, "
            f"about {expected} expected. Listen for the expected ending /{''.join(target[-2:])}/."
        )
    return flags


def main() -> None:
    """Scan a TSV of local files, emitting one row per matching filter."""
    import argparse
    import csv
    import shutil
    import sys

    from audiotools.phonetics.phonetic_segmenter import analyze

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", help="TSV with path, language and word columns")
    parser.add_argument(
        "--only", choices=["unexpected_final", "possible_english", "possible_truncation"]
    )
    args = parser.parse_args()
    if not shutil.which("espeak-ng"):
        parser.error("Install espeak-ng to estimate word pronunciations")
    writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    writer.writerow(["path", "language", "word", "filter", "evidence"])
    with open(args.manifest, encoding="utf-8", newline="") as source:
        rows = csv.DictReader(source, delimiter="\t")
        if not {"path", "language", "word"}.issubset(rows.fieldnames or []):
            parser.error("Expected path, language and word columns")
        for row in rows:
            language = row["language"].lower().split("-")[0]
            word = row["word"].strip()
            result = analyze(row["path"], language=language, recover_b=language == "de")
            for code, detail in word_flags(result.segments, language, word).items():
                if not args.only or args.only == code:
                    writer.writerow([row["path"], row["language"], word, code, detail])


if __name__ == "__main__":
    main()
