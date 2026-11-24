"""Annotate an external English word list with Greenland GUID candidates.

The input is a TSV with at least a ``word`` column, one row per occurrence (the
same word may appear on many rows, e.g. once per unit that teaches it).  Rows
are grouped by lowercased word, and each word is looked up the way dialog
coverage looks up a token -- ``lemma_text``, English ``DerivativeForm`` rows,
then regular de-inflection -- except that *every* matching lemma is kept as a
candidate instead of one best guess, so a reviewer can pick the sense.

Optional columns are used when present:

* ``pos`` -- a dictionary-style tag (``n.``, ``v.``, ``adj.``, ...).  Candidates
  whose ``pos_type`` agrees sort first.
* ``variations`` -- comma-separated other forms of the word as the source lists
  them ("hesitate, hesitates, hesitating"), tried as extra lookup keys.  They
  recover lemmas whose English forms have not been generated yet.
* ``list`` -- which sub-list of the source the row came from; see
  ``--secondary-lists``.

Every other column is carried into the output as occurrence context, except the
ones named by ``--drop-columns``.

This direction is deliberate: Greenland is read to annotate the external list.
Nothing is written to the database, and no LLM is called.

Usage::

    GREENLAND_TEST_MODE=1 PYTHONPATH=src python src/reports/wordlist_annotate.py \\
        "/Volumes/Dorothy Day/data/ckla/vocab/ckla_g2_g3_vocab_occurrences.tsv" \\
        --output "/Volumes/Dorothy Day/data/ckla/vocab/ckla_g2_g3_annotated.json" \\
        --missing-output "/Volumes/Dorothy Day/data/ckla/vocab/ckla_g2_g3_missing.json" \\
        --secondary-lists supplemental_chart
"""

import argparse
import csv
import json
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

if str(Path(__file__).parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy.orm import Session

from agents.common.common_args import add_backend_args, add_common_args, get_data_source_config
from langtools.en.utils import candidate_base_forms
from langtools.grammatical_words import is_function_word, is_grammatical_word
from storage.backend import create_session
from storage.crud.name_entity import find_name_by_form
from storage.models.name_entity import normalize_name_text
from storage.models.schema import DerivativeForm, Lemma, LemmaTranslation
from storage.models.variant_form import VariantForm

# Same edge-punctuation set sentences.candidate_lookup strips before matching.
_LOOKUP_PUNCTUATION: str = ".,!?;:\"'()[]{}—-…"

STATUS_KNOWN: str = "known"
STATUS_POS_MISMATCH: str = "pos_mismatch"
STATUS_UNCURATED: str = "uncurated"
STATUS_NAME: str = "name"
STATUS_GRAMMATICAL: str = "grammatical"
STATUS_FUNCTION_WORD: str = "function_word"
STATUS_MISSING: str = "missing"

# How a candidate was reached, strongest first; also the candidate sort order.
VIA_LEMMA_TEXT: str = "lemma_text"
VIA_DERIVATIVE_FORM: str = "derivative_form"
VIA_VARIANT_FORM: str = "variant_form"
VIA_SOURCE_VARIATION: str = "source_variation"
VIA_BASE_FORM_GUESS: str = "base_form_guess"
# A synonym slot on another lemma ("little" under small, "shop" under store).  These
# are deliberate -- other languages do not split big/large or small/little the same
# way -- so they count as coverage, but rank last and stay labelled.
VIA_SYNONYM: str = "synonym"
VIA_RANK: Dict[str, int] = {
    VIA_LEMMA_TEXT: 0,
    VIA_DERIVATIVE_FORM: 1,
    VIA_VARIANT_FORM: 2,
    VIA_SOURCE_VARIATION: 3,
    VIA_BASE_FORM_GUESS: 4,
    VIA_SYNONYM: 5,
}

# Dictionary POS abbreviations -> Lemma.pos_type.
POS_TAG_TO_TYPE: Dict[str, str] = {
    "n": "noun",
    "v": "verb",
    "adj": "adjective",
    "adv": "adverb",
    "prep": "preposition",
    "conj": "conjunction",
    "interj": "interjection",
    "pron": "pronoun",
    "det": "determiner",
    "num": "numeral",
}

RESERVED_COLUMNS: Tuple[str, ...] = ("word", "pos", "variations")


@dataclass
class WordEntry:
    """All occurrences of one lowercased word in the input list."""

    word: str
    forms: Set[str] = field(default_factory=set)
    pos_tags: Set[str] = field(default_factory=set)
    variations: List[str] = field(default_factory=list)
    lists: Set[str] = field(default_factory=set)
    occurrences: List[Dict[str, str]] = field(default_factory=list)


@dataclass
class Candidate:
    """One lemma a word could refer to."""

    lemma: Lemma
    matched_via: str
    matched_key: str

    def pos_agrees(self, pos_types: Set[str]) -> Optional[bool]:
        """True/False when the source gave a POS; None when it did not."""
        if not pos_types:
            return None
        return self.lemma.pos_type in pos_types

    def to_json(self, pos_types: Set[str]) -> Dict[str, Any]:
        """Serialize for the annotated output."""
        return {
            "guid": self.lemma.guid,
            "lemma_text": self.lemma.lemma_text,
            "pos_type": self.lemma.pos_type,
            "pos_subtype": self.lemma.pos_subtype,
            "difficulty_level": self.lemma.difficulty_level,
            "disambiguation": self.lemma.disambiguation,
            "matched_via": self.matched_via,
            "matched_key": self.matched_key,
            "pos_agrees": self.pos_agrees(pos_types),
        }


def pos_tag_to_type(tag: str) -> Optional[str]:
    """Map a dictionary POS tag such as ``adj.`` to a ``Lemma.pos_type``."""
    cleaned = tag.strip().lower().rstrip(".")
    return POS_TAG_TO_TYPE.get(cleaned)


def split_variations(value: str) -> List[str]:
    """Split a comma/semicolon list of forms, dropping the source's "none"."""
    parts = [part.strip() for part in value.replace(";", ",").split(",")]
    return [part for part in parts if part and part.lower() != "none"]


def load_entries(path: Path, drop_columns: Sequence[str]) -> List[WordEntry]:
    """Group the TSV's rows by lowercased word, keeping first-seen order."""
    entries: Dict[str, WordEntry] = {}
    dropped = set(drop_columns)
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if reader.fieldnames is None or "word" not in reader.fieldnames:
            raise ValueError(f"{path} has no 'word' column")
        for row in reader:
            surface = (row.get("word") or "").strip()
            if not surface:
                continue
            entry_key = surface.lower()
            entry = entries.get(entry_key)
            if entry is None:
                entry = WordEntry(word=surface)
                entries[entry_key] = entry
            entry.forms.add(surface)
            pos_tag = (row.get("pos") or "").strip()
            if pos_tag:
                entry.pos_tags.add(pos_tag)
            for variation in split_variations(row.get("variations") or ""):
                if variation.lower() not in {v.lower() for v in entry.variations}:
                    entry.variations.append(variation)
            list_name = (row.get("list") or "").strip()
            if list_name:
                entry.lists.add(list_name)
            entry.occurrences.append(
                {
                    column: value
                    for column, value in row.items()
                    if column not in RESERVED_COLUMNS and column not in dropped and value
                }
            )
    for entry in entries.values():
        # Prefer the lowercase spelling when the list has both ("Common", "common").
        entry.word = sorted(entry.forms, key=lambda form: (form != form.lower(), form))[0]
    return list(entries.values())


def normalize_lookup_key(token: str) -> str:
    """The key ``find_lemmas_for_token`` matches on: edge punctuation off, NFC, lowercase."""
    return unicodedata.normalize("NFC", token.strip(_LOOKUP_PUNCTUATION).strip()).lower()


class LookupIndex:
    """English lemma texts, forms and variants, loaded once and matched in memory.

    The SQL lookups match ``lower(column) = ?``, which keeps SQLite off the text
    indexes: every lookup scans all English form rows (~4 ms each).  A report
    asks ~9 of them per distinct word, so 18k words took over ten minutes.  This
    reproduces the same matches -- ``find_lemmas_for_token``'s English base text
    and DerivativeForm rows, plus ``find_lemmas_by_variant_text`` -- from
    dictionaries built in a few seconds.  It is a read-only snapshot: build it
    after any writes the run depends on.
    """

    def __init__(self, session: Session) -> None:
        self.lemmas: Dict[int, Lemma] = {lemma.id: lemma for lemma in session.query(Lemma)}
        # Order matters for parity: translation matches first, then lemma_text, then forms.
        self.base: Dict[str, List[int]] = defaultdict(list)
        for lemma_id, text in session.query(
            LemmaTranslation.lemma_id, LemmaTranslation.translation
        ).filter(LemmaTranslation.language_code == "en"):
            if text:
                self._push(self.base, text.lower(), lemma_id)
        for lemma in self.lemmas.values():
            if lemma.lemma_text:
                self._push(self.base, lemma.lemma_text.lower(), lemma.id)
        # form text -> lemma id -> grammatical slots (the slots tell synonyms apart)
        self.forms: Dict[str, Dict[int, Set[str]]] = defaultdict(lambda: defaultdict(set))
        for lemma_id, text, slot in session.query(
            DerivativeForm.lemma_id,
            DerivativeForm.derivative_form_text,
            DerivativeForm.grammatical_form,
        ).filter(DerivativeForm.language_code == "en"):
            self.forms[text.lower()][lemma_id].add(slot)
        self.variants: Dict[str, List[int]] = defaultdict(list)
        for lemma_id, text in session.query(
            VariantForm.lemma_id, VariantForm.variant_form_text
        ).filter(VariantForm.language_code == "en"):
            self._push(self.variants, text.strip().lower(), lemma_id)

    @staticmethod
    def _push(table: Dict[str, List[int]], text_key: str, lemma_id: int) -> None:
        if lemma_id not in table[text_key]:
            table[text_key].append(lemma_id)

    def lookup(self, key: str) -> List[Tuple[Lemma, str]]:
        """Lemmas matching one key: base text, inflected form, variant form, or synonym slot.

        Variants ("dad" under father, "thousand" under one thousand) live in
        VariantForm, which ``find_lemmas_for_token`` does not search.  A form row
        whose slots are all synonym slots ("little" under small) is labelled as
        such; where the same lemma also has the text as a variant (big has "large"
        both ways), the variant wins.
        """
        lowered = normalize_lookup_key(key)
        if not lowered:
            return []
        variant_ids = self.variants.get(key.strip().lower(), [])
        ordered = list(self.base.get(lowered, []))
        form_hits = self.forms.get(lowered, {})
        ordered += [lemma_id for lemma_id in form_hits if lemma_id not in ordered]
        out: List[Tuple[Lemma, str]] = []
        for lemma_id in ordered:
            lemma = self.lemmas[lemma_id]
            slots = form_hits.get(lemma_id, set())
            if (lemma.lemma_text or "").lower() == lowered:
                via = VIA_LEMMA_TEXT
            elif slots and all(slot.startswith("synonym") for slot in slots):
                via = VIA_VARIANT_FORM if lemma_id in variant_ids else VIA_SYNONYM
            else:
                via = VIA_DERIVATIVE_FORM
            out.append((lemma, via))
        out += [
            (self.lemmas[lemma_id], VIA_VARIANT_FORM)
            for lemma_id in variant_ids
            if lemma_id not in ordered and lemma_id in self.lemmas
        ]
        return out


def guess_fits_pos(surface: str, pos_type: Optional[str]) -> bool:
    """Whether undoing the surface's suffix could plausibly land on this POS.

    ``candidate_base_forms`` strips -er/-est as if every word were a comparative,
    which turns agent nouns into false hits ("weaver" -> weave, "foreigner" ->
    foreign).  A guessed -er/-est is never trusted: real comparatives of gradable
    adjectives are stored as DerivativeForm rows and match without guessing.
    Only verbs inflect with -ed/-ing; a plural or third-person -s fits nouns and verbs.
    """
    lowered = surface.lower()
    if lowered.endswith(("er", "est")):
        return False
    if lowered.endswith(("ed", "ing")):
        return pos_type == "verb"
    if lowered.endswith("s"):
        return pos_type in ("noun", "verb")
    return True


def find_candidates(index: LookupIndex, entry: WordEntry) -> List[Candidate]:
    """Every lemma the word could be: direct, via source variations, via de-inflection."""
    found: Dict[int, Candidate] = {}

    def _add(lemma: Lemma, via: str, lookup_key: str) -> None:
        existing = found.get(lemma.id)
        if existing is None or VIA_RANK[via] < VIA_RANK[existing.matched_via]:
            found[lemma.id] = Candidate(lemma=lemma, matched_via=via, matched_key=lookup_key)

    for lemma, via in index.lookup(entry.word):
        _add(lemma, via, entry.word)
    for variation in entry.variations:
        for lemma, via in index.lookup(variation):
            _add(lemma, VIA_SYNONYM if via == VIA_SYNONYM else VIA_SOURCE_VARIATION, variation)
    for base_form in candidate_base_forms(entry.word):
        for lemma, via in index.lookup(base_form):
            # A guessed base must be the lemma itself: chaining a guess into some
            # other lemma's stored form ("flattered" -> flatter -> flat) is noise.
            if via == VIA_LEMMA_TEXT and guess_fits_pos(entry.word, lemma.pos_type):
                _add(lemma, VIA_BASE_FORM_GUESS, base_form)
    return list(found.values())


def _candidate_sort_key(
    candidate: Candidate, pos_types: Set[str]
) -> Tuple[int, int, int, int, int]:
    agrees = candidate.pos_agrees(pos_types)
    level = candidate.lemma.difficulty_level
    return (
        0 if candidate.lemma.guid else 1,
        0 if agrees in (True, None) else 1,
        VIA_RANK[candidate.matched_via],
        level if level is not None else 10_000,
        candidate.lemma.id,
    )


@dataclass
class Classification:
    """Status of one word plus every lemma/name it could be."""

    status: str
    candidates: List[Candidate]
    pos_types: Set[str]
    name_match: Optional[Dict[str, Any]]


def classify_word(session: Session, index: LookupIndex, entry: WordEntry) -> Classification:
    """Classify one word: grammatical, known, POS mismatch, name, uncurated, function word, missing.

    Shared by the word-list and running-text annotators so both apply the same rules.
    """
    pos_types = {pos for pos in (pos_tag_to_type(tag) for tag in entry.pos_tags) if pos}
    candidates = sorted(
        find_candidates(index, entry), key=lambda c: _candidate_sort_key(c, pos_types)
    )
    curated = [candidate for candidate in candidates if candidate.lemma.guid]

    name_match: Optional[Dict[str, Any]] = None
    if entry.word[:1].isupper():
        name = find_name_by_form(session, normalize_name_text(entry.word), "en")
        if name is not None:
            name_match = {"guid": name.guid, "name_text": name.name_text, "kind": name.kind}

    if is_grammatical_word(entry.word, "en"):
        status = STATUS_GRAMMATICAL
    elif curated and pos_types and not any(c.pos_agrees(pos_types) for c in curated):
        # "bolted, v." only matches bolt the noun: the sense the list teaches is absent.
        status = STATUS_POS_MISMATCH
    elif curated:
        status = STATUS_KNOWN
    elif name_match is not None:
        status = STATUS_NAME
    elif candidates:
        status = STATUS_UNCURATED
    elif is_function_word(entry.word, "en"):
        status = STATUS_FUNCTION_WORD
    else:
        status = STATUS_MISSING
    return Classification(
        status=status, candidates=candidates, pos_types=pos_types, name_match=name_match
    )


def annotate_entry(session: Session, index: LookupIndex, entry: WordEntry) -> Dict[str, Any]:
    """Classify one word and list its candidates."""
    result = classify_word(session, index, entry)
    status = result.status
    candidates = result.candidates
    pos_types = result.pos_types
    name_match = result.name_match
    capitalized = entry.word[:1].isupper()

    lookup_keys = [entry.word] + entry.variations + candidate_base_forms(entry.word)
    return {
        "word": entry.word,
        "status": status,
        "capitalized": capitalized,
        "multi_word": " " in entry.word,
        "source_pos": sorted(entry.pos_tags),
        "variations": entry.variations,
        "lists": sorted(entry.lists),
        "lookup_keys": list(dict.fromkeys(key.lower() for key in lookup_keys)),
        "candidates": [candidate.to_json(pos_types) for candidate in candidates],
        "name": name_match,
        "occurrences": entry.occurrences,
    }


def annotate(
    session: Session, entries: Sequence[WordEntry], secondary_lists: Set[str]
) -> List[Dict[str, Any]]:
    """Annotate every entry; ``secondary`` marks words found only in weaker lists."""
    annotated: List[Dict[str, Any]] = []
    index = LookupIndex(session)
    for entry in entries:
        record = annotate_entry(session, index, entry)
        record["secondary"] = bool(entry.lists) and entry.lists <= secondary_lists
        annotated.append(record)
    return annotated


def summarize(annotated: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Status counts overall and for the primary (non-secondary) words."""
    overall = Counter(record["status"] for record in annotated)
    primary = Counter(record["status"] for record in annotated if not record["secondary"])
    return {
        "total_words": len(annotated),
        "by_status": dict(sorted(overall.items())),
        "primary_words": sum(primary.values()),
        "primary_by_status": dict(sorted(primary.items())),
    }


def build_missing_report(annotated: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """The words with no lemma, split into review buckets, candidates omitted."""
    buckets: Dict[str, List[Dict[str, Any]]] = {
        "missing": [],
        "missing_secondary": [],
        "possible_names": [],
        "pos_mismatch": [],
        "uncurated": [],
    }
    for record in annotated:
        if record["status"] == STATUS_UNCURATED:
            buckets["uncurated"].append(record)
            continue
        if record["status"] == STATUS_POS_MISMATCH:
            # Keep the candidates: the reviewer needs to see which sense is there.
            buckets["pos_mismatch"].append(record)
            continue
        if record["status"] != STATUS_MISSING:
            continue
        slim = {
            key: record[key]
            for key in ("word", "source_pos", "variations", "lists", "multi_word", "occurrences")
        }
        if record["capitalized"]:
            buckets["possible_names"].append(slim)
        elif record["secondary"]:
            buckets["missing_secondary"].append(slim)
        else:
            buckets["missing"].append(slim)
    return {"counts": {name: len(rows) for name, rows in buckets.items()}, **buckets}


def print_summary(summary: Dict[str, Any], missing: Dict[str, Any]) -> None:
    """Human-readable totals."""
    print(f"Words: {summary['total_words']} ({summary['primary_words']} primary)")
    for status, count in summary["by_status"].items():
        primary_count = summary["primary_by_status"].get(status, 0)
        print(f"  {status:14} {count:6}  primary {primary_count:6}")
    print("Missing report:")
    for bucket, count in missing["counts"].items():
        print(f"  {bucket:18} {count:6}")


def main() -> None:
    """Run the annotation from the command line."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    add_common_args(parser)
    add_backend_args(parser)
    parser.add_argument(
        "wordlist", type=Path, help="TSV with a 'word' column, one row per occurrence"
    )
    parser.add_argument("--output", type=Path, required=True, help="Annotated JSON (every word)")
    parser.add_argument("--missing-output", type=Path, help="JSON of words with no curated lemma")
    parser.add_argument(
        "--secondary-lists",
        nargs="*",
        default=[],
        help="Values of the 'list' column that are weaker evidence; a word seen only in these "
        "is reported under missing_secondary",
    )
    parser.add_argument(
        "--drop-columns",
        nargs="*",
        default=["definition"],
        help="Input columns to leave out of the occurrence context (default: definition)",
    )
    args = parser.parse_args()

    entries = load_entries(args.wordlist, args.drop_columns)
    config = get_data_source_config(args)
    session = create_session(config)
    try:
        annotated = annotate(session, entries, set(args.secondary_lists))
    finally:
        session.close()

    summary = summarize(annotated)
    missing = build_missing_report(annotated)
    header = {
        "source": str(args.wordlist),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "secondary_lists": sorted(args.secondary_lists),
    }
    args.output.write_text(
        json.dumps(
            {**header, "summary": summary, "words": annotated}, indent=2, ensure_ascii=False
        ),
        encoding="utf-8",
    )
    if args.missing_output is not None:
        args.missing_output.write_text(
            json.dumps({**header, "summary": summary, **missing}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    print_summary(summary, missing)


if __name__ == "__main__":
    main()
