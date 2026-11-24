"""Annotate running English text with Greenland GUIDs, token by token.

The input is a JSONL file of passages, one object per line::

    {"passage_id": "...", "title": "...", "segments": [{"id": "...", "text": "..."}], ...}

Any other keys are passage metadata and are carried through.  Every token is
classified with the same rules as ``reports.wordlist_annotate`` (known, name,
grammatical, function word, uncurated, missing) and gets its GUID candidates;
multi-word lemmas ("prime minister", "call on") are matched greedily as phrases.

With ``--vocab`` (a word-list TSV like the one ``wordlist_annotate`` reads), the
list's words are attached to the passages that share their ``--scope-columns``
values -- e.g. a unit's vocabulary to that unit's texts -- and each listed word
gets the sentences it is used in.

The output follows the shape of the pow3 annotated-poem reader: a ``lemmas``
table keyed by GUID, and passages -> segments -> tokens of the form
``{text, status, lemmaGuid?, candidates?, vocab?, formNote?, punctuation?}``.
One JSON file per ``--group-columns`` value goes in ``<output-dir>/passages/``,
and ``<output-dir>/index.json`` holds the summary, the missing words by
frequency, and the per-word vocabulary contexts.

Read-only: nothing is written to the database and no LLM is called.

Usage::

    GREENLAND_TEST_MODE=1 PYTHONPATH=src python src/reports/text_annotate.py \\
        "/Volumes/Dorothy Day/data/ckla/passages/ckla_g2_g3_passages.jsonl" \\
        --vocab "/Volumes/Dorothy Day/data/ckla/vocab/ckla_g2_g3_vocab_occurrences.tsv" \\
        --output-dir "/Volumes/Dorothy Day/data/ckla/annotated_texts"
"""

import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Set, Tuple

if str(Path(__file__).parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy.orm import Session

from agents.common.common_args import add_backend_args, add_common_args, get_data_source_config
from langtools.en.utils import candidate_base_forms
from reports.wordlist_annotate import (
    STATUS_MISSING,
    STATUS_NAME,
    VIA_LEMMA_TEXT,
    Candidate,
    Classification,
    LookupIndex,
    WordEntry,
    classify_word,
    split_variations,
)
from storage.backend import create_session
from storage.models.schema import DerivativeForm, Lemma

STATUS_NUMBER: str = "number"
GAP_STATUSES: Tuple[str, ...] = (STATUS_MISSING,)
MAX_PHRASE_TOKENS: int = 4
DEFAULT_MAX_CONTEXTS: int = 5

# Edge punctuation split off a whitespace chunk; apostrophes inside a word stay.
_LEADING_RE = re.compile(r"^[\"“‘'(\[{¿¡—–-]+")
_TRAILING_RE = re.compile(r"[\"”’'.,;:!?)\]}…—–-]+$")
_INNER_DASH_RE = re.compile(r"(—|–|…)")
_POSSESSIVE_RE = re.compile(r"^(.+?)(['’]s|s['’])$")
_SENTENCE_END_RE = re.compile(r"[.!?]")
_ACRONYM_RE = re.compile(r"(?:[A-Za-z]\.){2,}")
# Titles keep their period so "Mr." does not end a sentence.
_ABBREVIATIONS: Set[str] = {
    "Mr",
    "Mrs",
    "Ms",
    "Dr",
    "St",
    "Mt",
    "Jr",
    "Sr",
    "Capt",
    "Gen",
    "Gov",
    "Lt",
    "Col",
    "Sgt",
    "Rev",
}


@dataclass
class Token:
    """One token of a segment."""

    text: str
    punctuation: bool = False
    space_after: bool = True
    status: Optional[str] = None
    lemma_guid: Optional[str] = None
    candidates: List[str] = field(default_factory=list)
    name_guid: Optional[str] = None
    form_note: Optional[str] = None
    vocab: List[str] = field(default_factory=list)
    phrase: Optional[int] = None

    def to_json(self) -> Dict[str, Any]:
        """Serialize, omitting empty fields to keep the per-unit files small."""
        out: Dict[str, Any] = {"text": self.text}
        if self.punctuation:
            out["punctuation"] = True
        if not self.space_after:
            out["spaceAfter"] = False
        if self.status is not None:
            out["status"] = self.status
        if self.lemma_guid:
            out["lemmaGuid"] = self.lemma_guid
        if len(self.candidates) > 1:
            out["candidates"] = self.candidates
        if self.name_guid:
            out["nameGuid"] = self.name_guid
        if self.status in GAP_STATUSES:
            out["unresolved"] = True
        if self.form_note:
            out["formNote"] = self.form_note
        if self.vocab:
            out["vocab"] = self.vocab
        if self.phrase is not None:
            out["phrase"] = self.phrase
        return out


def tokenize_text(text: str) -> List[Token]:
    """Split on whitespace, then peel edge punctuation and inner dashes into their own tokens."""
    tokens: List[Token] = []
    for chunk in text.split():
        pieces: List[Tuple[str, bool]] = []
        for part in _INNER_DASH_RE.split(chunk):
            if not part:
                continue
            if _INNER_DASH_RE.fullmatch(part):
                pieces.append((part, True))
                continue
            lead = _LEADING_RE.match(part)
            trail = _TRAILING_RE.search(part)
            start = lead.end() if lead else 0
            end = trail.start() if trail and trail.start() >= start else len(part)
            acronym = _ACRONYM_RE.match(part, start)
            if acronym and acronym.end() > end:
                end = acronym.end()  # "U.S.", "J.P." keep their dots
            core = part[start:end]
            if core in _ABBREVIATIONS and part[end : end + 1] == ".":
                core, end = core + ".", end + 1
            if start:
                pieces.append((part[:start], True))
            if core:
                pieces.append((core, False))
            if end < len(part):
                pieces.append((part[end:], True))
        for index, (piece, is_punct) in enumerate(pieces):
            tokens.append(
                Token(text=piece, punctuation=is_punct, space_after=index == len(pieces) - 1)
            )
    return tokens


def load_multiword_surfaces(session: Session) -> Set[str]:
    """Lowercased multi-word English surfaces of curated lemmas (base text and forms)."""
    surfaces: Set[str] = set()
    for (text,) in session.query(Lemma.lemma_text).filter(
        Lemma.guid.isnot(None), Lemma.lemma_text.like("% %")
    ):
        surfaces.add(text.lower())
    for (text,) in (
        session.query(DerivativeForm.derivative_form_text)
        .join(Lemma, Lemma.id == DerivativeForm.lemma_id)
        .filter(
            Lemma.guid.isnot(None),
            DerivativeForm.language_code == "en",
            DerivativeForm.derivative_form_text.like("% %"),
        )
    ):
        surfaces.add(text.lower())
    return surfaces


class Annotator:
    """Classifies surfaces with caching and collects the GUID table."""

    def __init__(self, session: Session, multiword: Set[str]) -> None:
        self.session = session
        self.index = LookupIndex(session)
        self.multiword = multiword
        self.cache: Dict[str, Classification] = {}
        self.lemmas: Dict[str, Dict[str, Any]] = {}

    def classify(self, surface: str) -> Classification:
        """Classify one surface (cached on the exact spelling: case matters for names)."""
        # The grammatical-word lists and the DB use straight apostrophes ("don't");
        # running text uses typographic ones ("don’t").
        surface = surface.replace("’", "'")
        cached = self.cache.get(surface)
        if cached is None:
            cached = classify_word(self.session, self.index, WordEntry(word=surface))
            if cached.status == STATUS_MISSING:
                possessive = _POSSESSIVE_RE.match(surface)
                if possessive:
                    base = classify_word(
                        self.session, self.index, WordEntry(word=possessive.group(1))
                    )
                    if base.status != STATUS_MISSING:
                        cached = base
            self.cache[surface] = cached
        return cached

    def remember(self, candidate: Candidate) -> None:
        """Add a lemma to the GUID table the viewer looks tokens up in."""
        lemma = candidate.lemma
        if lemma.guid is None or lemma.guid in self.lemmas:
            return
        entry: Dict[str, Any] = {
            "guid": lemma.guid,
            "lemma": lemma.lemma_text,
            "partOfSpeech": lemma.pos_type,
            "subtype": lemma.pos_subtype,
            "difficulty": lemma.difficulty_level,
            "definition": lemma.definition_text,
        }
        if lemma.disambiguation:
            entry["disambiguation"] = lemma.disambiguation
        self.lemmas[lemma.guid] = entry

    def apply(self, token: Token) -> None:
        """Fill a word token's status, GUIDs and form note."""
        if not any(ch.isalpha() for ch in token.text):
            token.status = STATUS_NUMBER
            return
        result = self.classify(token.text)
        token.status = result.status
        curated = [c for c in result.candidates if c.lemma.guid]
        for candidate in curated:
            self.remember(candidate)
        if curated:
            token.lemma_guid = curated[0].lemma.guid
            token.candidates = [c.lemma.guid for c in curated if c.lemma.guid]
            if curated[0].matched_via != VIA_LEMMA_TEXT:
                token.form_note = f"{curated[0].matched_via}: {curated[0].lemma.lemma_text}"
        if result.name_match is not None and result.status == STATUS_NAME:
            token.name_guid = result.name_match.get("guid")

    def phrase_candidates(self, text: str) -> List[Lemma]:
        """Curated lemmas for a multi-word surface already known to be in the DB."""
        return [lemma for lemma, _via in self.index.lookup(text) if lemma.guid]


def _word_runs(tokens: Sequence[Token]) -> Iterator[Tuple[int, List[int]]]:
    """Yield (start, word-token indices) runs not broken by punctuation."""
    run: List[int] = []
    for index, token in enumerate(tokens):
        if token.punctuation:
            if run:
                yield run[0], run
            run = []
        else:
            run.append(index)
    if run:
        yield run[0], run


def annotate_segment(annotator: Annotator, text: str) -> Tuple[List[Token], List[Dict[str, Any]]]:
    """Tokenize and annotate one segment; return its tokens and multi-word phrases."""
    tokens = tokenize_text(text)
    for token in tokens:
        if not token.punctuation:
            annotator.apply(token)

    phrases: List[Dict[str, Any]] = []
    for _start, run in _word_runs(tokens):
        position = 0
        while position < len(run):
            matched = False
            for size in range(min(MAX_PHRASE_TOKENS, len(run) - position), 1, -1):
                members = run[position : position + size]
                surface = " ".join(tokens[i].text for i in members)
                if surface.lower() not in annotator.multiword:
                    continue
                lemmas = annotator.phrase_candidates(surface)
                if not lemmas:
                    continue
                for lemma in lemmas:
                    annotator.remember(
                        Candidate(lemma=lemma, matched_via=VIA_LEMMA_TEXT, matched_key=surface)
                    )
                phrase_index = len(phrases)
                phrases.append(
                    {
                        "tokenStart": members[0],
                        "tokenEnd": members[-1],
                        "text": surface,
                        "lemmaGuid": lemmas[0].guid,
                        "candidates": [lemma.guid for lemma in lemmas],
                    }
                )
                for i in members:
                    tokens[i].phrase = phrase_index
                position += size
                matched = True
                break
            if not matched:
                position += 1
    return tokens, phrases


def sentences_of(tokens: Sequence[Token]) -> List[Tuple[int, int]]:
    """Token index ranges of the sentences in a segment (end exclusive)."""
    ranges: List[Tuple[int, int]] = []
    start = 0
    for index, token in enumerate(tokens):
        if token.punctuation and _SENTENCE_END_RE.search(token.text):
            # Closing quotes after the stop belong to the same sentence.
            end = index + 1
            while (
                end < len(tokens)
                and tokens[end].punctuation
                and not _SENTENCE_END_RE.search(tokens[end].text)
            ):
                end += 1
            ranges.append((start, end))
            start = end
    if start < len(tokens):
        ranges.append((start, len(tokens)))
    return ranges


def render(tokens: Sequence[Token]) -> str:
    """Rebuild text from tokens using their spacing flags."""
    return "".join(t.text + (" " if t.space_after else "") for t in tokens).strip()


@dataclass
class VocabWord:
    """A listed word within one scope (e.g. a unit)."""

    word: str
    surfaces: Set[str]
    lists: Set[str]
    base_keys: Set[str] = field(default_factory=set)
    contexts: List[Dict[str, str]] = field(default_factory=list)
    uses: int = 0


def load_vocab(
    path: Path, scope_columns: Sequence[str]
) -> Dict[Tuple[str, ...], Dict[str, VocabWord]]:
    """Vocabulary words per scope key, with their listed variations as extra surfaces."""
    by_scope: Dict[Tuple[str, ...], Dict[str, VocabWord]] = defaultdict(dict)
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            word = (row.get("word") or "").strip()
            if not word:
                continue
            scope = tuple((row.get(column) or "").strip() for column in scope_columns)
            entry = by_scope[scope].get(word.lower())
            if entry is None:
                entry = VocabWord(word=word, surfaces={word.lower()}, lists=set())
                by_scope[scope][word.lower()] = entry
            entry.surfaces.update(v.lower() for v in split_variations(row.get("variations") or ""))
            if " " not in word and word.lower().endswith(("s", "ed", "ing")):
                # A list in inflected form ("lenses", "displeased") should still find "lens".
                entry.base_keys.update(candidate_base_forms(word))
            if row.get("list"):
                entry.lists.add(row["list"])
    return by_scope


def attach_vocab(
    tokens: Sequence[Token],
    vocab: Dict[str, VocabWord],
    passage_id: str,
    segment_id: str,
    max_contexts: int,
) -> None:
    """Mark tokens that are this scope's listed words and record the sentence."""
    if not vocab:
        return
    surface_to_word: Dict[str, VocabWord] = {}
    longest = 1
    for entry in vocab.values():
        for surface in entry.surfaces:
            surface_to_word.setdefault(surface, entry)
            longest = max(longest, len(surface.split()))
    # Weaker keys, consulted only after exact surfaces: the de-inflected list word, and
    # (below) the de-inflected text token -- "weavers" in the text finds listed "weaver".
    base_to_word: Dict[str, VocabWord] = {}
    for entry in vocab.values():
        for base in entry.base_keys:
            base_to_word.setdefault(base, entry)
    sentence_ranges = sentences_of(tokens)
    for _start, run in _word_runs(tokens):
        position = 0
        while position < len(run):
            hit: Optional[Tuple[VocabWord, List[int]]] = None
            for size in range(min(longest, len(run) - position), 0, -1):
                members = run[position : position + size]
                surface = " ".join(tokens[i].text for i in members).lower()
                if surface in surface_to_word:
                    hit = (surface_to_word[surface], members)
                    break
            if hit is None:
                single = tokens[run[position]].text.lower()
                for key in [single] + candidate_base_forms(single):
                    found = surface_to_word.get(key) or base_to_word.get(key)
                    if found is not None:
                        hit = (found, [run[position]])
                        break
            if hit is None:
                position += 1
                continue
            entry, members = hit
            for i in members:
                tokens[i].vocab = sorted(entry.lists) or ["listed"]
            entry.uses += 1
            if len(entry.contexts) < max_contexts:
                for start, end in sentence_ranges:
                    if start <= members[0] < end:
                        entry.contexts.append(
                            {
                                "passageId": passage_id,
                                "segmentId": segment_id,
                                "sentence": render(tokens[start:end]),
                            }
                        )
                        break
            position += len(members)


def main() -> None:
    """Run the text annotation from the command line."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    add_common_args(parser)
    add_backend_args(parser)
    parser.add_argument("passages", type=Path, help="JSONL of passages with segments")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--vocab", type=Path, help="Word-list TSV to attach (word, variations, list, scope columns)"
    )
    parser.add_argument("--scope-columns", nargs="+", default=["grade", "strand", "unit"])
    parser.add_argument(
        "--group-columns",
        nargs="+",
        default=["grade", "strand", "unit", "unit_slug"],
        help="Passage keys that name the per-group output files",
    )
    parser.add_argument("--max-contexts", type=int, default=DEFAULT_MAX_CONTEXTS)
    args = parser.parse_args()

    passages = [
        json.loads(line)
        for line in args.passages.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    vocab = load_vocab(args.vocab, args.scope_columns) if args.vocab else {}

    config = get_data_source_config(args)
    session = create_session(config)
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    token_status: Counter[str] = Counter()
    missing_counts: Counter[str] = Counter()
    missing_passages: Dict[str, List[str]] = defaultdict(list)
    missing_capitalized: Counter[str] = Counter()
    try:
        annotator = Annotator(session, load_multiword_surfaces(session))
        for passage in passages:
            scope = tuple(str(passage.get(column, "")) for column in args.scope_columns)
            scope_vocab = vocab.get(scope, {})
            out_segments = []
            for segment in passage.get("segments", []):
                tokens, phrases = annotate_segment(annotator, segment["text"])
                attach_vocab(
                    tokens, scope_vocab, passage["passage_id"], segment["id"], args.max_contexts
                )
                for token in tokens:
                    if token.punctuation:
                        continue
                    token_status[token.status or ""] += 1
                    if token.status in GAP_STATUSES and token.phrase is None:
                        missing_key = token.text.lower()
                        missing_counts[missing_key] += 1
                        if token.text[:1].isupper():
                            missing_capitalized[missing_key] += 1
                        if passage["passage_id"] not in missing_passages[missing_key][-1:]:
                            missing_passages[missing_key].append(passage["passage_id"])
                out_segments.append(
                    {
                        "id": segment["id"],
                        "tokens": [t.to_json() for t in tokens],
                        "phrases": phrases,
                    }
                )
            meta = {key: value for key, value in passage.items() if key != "segments"}
            group = "_".join(str(passage.get(column, "")) for column in args.group_columns)
            groups[group].append({**meta, "segments": out_segments})
    finally:
        session.close()

    header = {
        "schemaVersion": 1,
        "source": {
            "name": "Greenland",
            "kind": "local-snapshot",
            "captured": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "passages": str(args.passages),
            "vocab": str(args.vocab) if args.vocab else None,
        },
    }
    passage_dir = args.output_dir / "passages"
    passage_dir.mkdir(parents=True, exist_ok=True)
    files = []
    for group, group_passages in sorted(groups.items()):
        guids = {
            guid
            for p in group_passages
            for s in p["segments"]
            for t in s["tokens"]
            for guid in ([t["lemmaGuid"]] if "lemmaGuid" in t else []) + t.get("candidates", [])
        } | {
            g
            for p in group_passages
            for s in p["segments"]
            for ph in s["phrases"]
            for g in ph["candidates"]
        }
        filename = re.sub(r"[^A-Za-z0-9_.-]+", "-", group) + ".json"
        (passage_dir / filename).write_text(
            json.dumps(
                {
                    **header,
                    "lemmas": {
                        g: annotator.lemmas[g] for g in sorted(guids) if g in annotator.lemmas
                    },
                    "passages": group_passages,
                },
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            encoding="utf-8",
        )
        files.append(
            {"group": group, "file": f"passages/{filename}", "passages": len(group_passages)}
        )

    word_tokens = sum(token_status.values())
    missing = [
        {
            "word": word,
            "count": count,
            "capitalizedShare": round(missing_capitalized[word] / count, 2),
            "passages": missing_passages[word][:5],
            "passageCount": len(missing_passages[word]),
        }
        for word, count in missing_counts.most_common()
    ]
    vocab_out = []
    for scope, words in sorted(vocab.items()):
        for entry in sorted(words.values(), key=lambda e: e.word.lower()):
            vocab_out.append(
                {
                    "scope": dict(zip(args.scope_columns, scope)),
                    "word": entry.word,
                    "lists": sorted(entry.lists),
                    "uses": entry.uses,
                    "contexts": entry.contexts,
                }
            )
    index = {
        **header,
        "summary": {
            "passages": len(passages),
            "wordTokens": word_tokens,
            "tokensByStatus": dict(sorted(token_status.items())),
            "distinctMissing": len(missing),
            "vocabWords": len(vocab_out),
            "vocabWordsNeverUsed": sum(1 for v in vocab_out if v["uses"] == 0),
        },
        "files": files,
        "missing": missing,
        "vocab": vocab_out,
    }
    (args.output_dir / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    print(f"Passages: {len(passages)}  word tokens: {word_tokens}")
    for status, count in sorted(token_status.items()):
        print(f"  {status:14} {count:8}  {100 * count / max(word_tokens, 1):5.1f}%")
    print(f"Distinct missing words: {len(missing)}")
    never_used = sum(1 for v in vocab_out if v["uses"] == 0)
    print(f"Vocab words: {len(vocab_out)} ({never_used} not found in their unit's texts)")


if __name__ == "__main__":
    main()
