#!/usr/bin/env python3
"""Build or extend the IPA evaluation manifests in the audio submodule.

The manifests live in audio/qualityreview/eval/<language>/:

* clips.tsv  - one row per recording: split, review_id, guid, word, voice,
  md5, url.  The md5 pins the exact audio; a regenerated clip is a new row.
* words.tsv  - one row per word: word, espeak_ipa, reference_ipa, notes.
  reference_ipa is written by a person.  espeak_ipa is a seed and a fallback;
  the evaluation reports which source it scored against.

Rerunning merges: existing clips keep their split, and existing words keep
their reference_ipa and notes.  Only espeak_ipa is refreshed.

Seed from an earlier audit TSV (columns review_id and optionally split):

  PYTHONPATH=src python src/audiotools/build_ipa_eval_manifest.py \\
      --seed audio/qualityreview/eval_out/consonant-audit.tsv

Or sample single words (every voice) for a new language; each word is
assigned to development or held_out by a stable hash:

  PYTHONPATH=src python src/audiotools/build_ipa_eval_manifest.py \\
      --language es --sample 300

The database is opened read-only in practice: this script only queries it.
"""

import argparse
import csv
import random
import subprocess
import zlib
import sys
from pathlib import Path
from typing import Iterable

if str(Path(__file__).parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy.orm import Session

from storage.backend.config import DataSourceConfig
from storage.models.schema import AudioQualityReview
from storage.utils.session import create_database_session

EVAL_DIR = Path(__file__).resolve().parents[2] / "audio" / "qualityreview" / "eval"
CLIP_FIELDS = ["split", "review_id", "guid", "word", "voice", "md5", "url"]
WORD_FIELDS = ["word", "espeak_ipa", "reference_ipa", "notes"]
SPLITS = ("development", "held_out")
# Older audit files call the held-out split "final audit".
SPLIT_ALIASES = {"final audit": "held_out", "final_audit": "held_out"}


def espeak_ipa(word: str, language: str) -> str:
    """eSpeak's estimate with stress marks kept, or "" when unavailable."""
    voice = "en-us" if language == "en" else language
    try:
        result = subprocess.run(
            ["espeak-ng", "-q", "--ipa", "-v", voice],
            input=word + "\n",
            text=True,
            capture_output=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return " ".join(result.stdout.split())


def read_tsv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def write_tsv(path: Path, fields: list[str], rows: Iterable[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def clip_url(review: AudioQualityReview) -> str | None:
    """The URL holding this review's exact audio.

    A prod URL can name a later recording of the same word, so only a URL
    containing the review's md5 is used.
    """
    for url in (review.s3_prod_url, review.s3_staging_url):
        if url and review.manifest_md5 in url:
            return url
    return None


def clip_row(review: AudioQualityReview, split: str) -> dict[str, str] | None:
    url = clip_url(review)
    if not url or review.sentence_id:
        return None
    return {
        "split": split,
        "review_id": str(review.id),
        "guid": review.guid or "",
        "word": review.expected_text.strip(),
        "voice": review.voice_name,
        "md5": review.manifest_md5,
        "url": url,
    }


def seeded_reviews(session: Session, seed: Path) -> list[tuple[AudioQualityReview, str]]:
    wanted: dict[int, str] = {}
    for row in read_tsv(seed):
        split = row.get("split", "development") or "development"
        wanted[int(row["review_id"])] = SPLIT_ALIASES.get(split, split)
    reviews = (
        session.query(AudioQualityReview).filter(AudioQualityReview.id.in_(list(wanted))).all()
    )
    return [(review, wanted[review.id]) for review in reviews]


def word_split(word: str, held_out_share: int = 4) -> str:
    """Stable split by word, so no word is in both splits.

    One word in held_out_share (by CRC32, not Python's salted hash) is
    held out; reruns and new samples keep the same assignment.
    """
    return "held_out" if zlib.crc32(word.encode("utf-8")) % held_out_share == 0 else "development"


def sampled_reviews(
    session: Session, language: str, count: int, rng_seed: int
) -> list[tuple[AudioQualityReview, str]]:
    """Every voice's recording of `count` randomly chosen single words."""
    candidates = (
        session.query(AudioQualityReview)
        .filter(
            AudioQualityReview.language_code == language,
            AudioQualityReview.sentence_id.is_(None),
            AudioQualityReview.grammatical_form.is_(None),
        )
        .order_by(AudioQualityReview.id)
        .all()
    )
    single = [r for r in candidates if " " not in r.expected_text.strip()]
    words = sorted({r.expected_text.strip() for r in single})
    random.Random(rng_seed).shuffle(words)
    chosen = set(words[:count])
    return [
        (review, word_split(review.expected_text.strip()))
        for review in single
        if review.expected_text.strip() in chosen
    ]


def merge(language: str, picked: list[tuple[AudioQualityReview, str]]) -> None:
    folder = EVAL_DIR / language
    # Regenerating audio updates the review row in place, so review_id alone
    # does not identify a recording.
    clips = {(row["review_id"], row["md5"]): row for row in read_tsv(folder / "clips.tsv")}
    # New recordings of a known word stay in its split, so no word is in both.
    word_splits = {row["word"]: row["split"] for row in clips.values()}
    added = 0
    for review, split in picked:
        row = clip_row(review, split)
        if row is None:
            continue
        key = (row["review_id"], row["md5"])
        if key in clips:
            clips[key]["url"] = row["url"]
            continue
        row["split"] = word_splits.setdefault(row["word"], row["split"])
        clips[key] = row
        added += 1
    words = {row["word"]: row for row in read_tsv(folder / "words.tsv")}
    for clip in clips.values():
        entry = words.setdefault(
            clip["word"],
            {"word": clip["word"], "espeak_ipa": "", "reference_ipa": "", "notes": ""},
        )
        entry["espeak_ipa"] = espeak_ipa(clip["word"], language)
    ordered_clips = sorted(
        clips.values(),
        key=lambda r: (
            SPLITS.index(r["split"]) if r["split"] in SPLITS else 9,
            r["guid"],
            r["word"],
            r["voice"],
            r["md5"],
        ),
    )
    write_tsv(folder / "clips.tsv", CLIP_FIELDS, ordered_clips)
    write_tsv(folder / "words.tsv", WORD_FIELDS, sorted(words.values(), key=lambda r: r["word"]))
    reviewed = sum(1 for w in words.values() if w["reference_ipa"].strip())
    print(
        f"{language}: {len(clips)} clips (+{added}), {len(words)} words, "
        f"{reviewed} with reference_ipa"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--seed", type=Path, help="TSV with review_id [and split]")
    parser.add_argument("--language", help="Sample reviews for this language")
    parser.add_argument("--sample", type=int, default=100, help="Number of words")
    parser.add_argument("--rng-seed", type=int, default=1)
    args = parser.parse_args()
    if not args.seed and not args.language:
        parser.error("pass --seed or --language")

    db_path = DataSourceConfig().sqlite_path
    if db_path is None:
        parser.error("this script needs the SQLite backend")
    session = create_database_session(db_path)
    picked: list[tuple[AudioQualityReview, str]] = []
    if args.seed:
        picked += seeded_reviews(session, args.seed)
    if args.language:
        picked += sampled_reviews(session, args.language, args.sample, args.rng_seed)
    by_language: dict[str, list[tuple[AudioQualityReview, str]]] = {}
    for review, split in picked:
        by_language.setdefault(review.language_code, []).append((review, split))
    for language in sorted(by_language):
        merge(language, by_language[language])


if __name__ == "__main__":
    main()
