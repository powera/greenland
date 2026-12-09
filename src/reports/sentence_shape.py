#!/usr/bin/env python3
"""Flag English sentences that do not seem to have a subject and a verb.

Each word gets the parts of speech it *could* be, from what Greenland holds:
the grammatical-word lists (pronouns, articles, auxiliaries, which are not
lemmas), the English lemma texts, inflections and variants, and -- for
inflections the database has not stored -- a regular de-inflection guess that
must land on a lemma of a fitting part of speech.

A sentence passes when some reading of it has

* a **finite verb**: an auxiliary, or a verb form that can head a clause
  ("likes", "manned", "eat") -- not a participle ("eating") and not a word
  right after an article or preposition ("the boat"), and
* a **subject** before that verb: a subject pronoun, a noun or a name.

Imperatives ("Open the door.") need no subject, and questions ("Do you like
tea?") may put it after a leading auxiliary or wh-word.

This is a coarse sanity check, not a parser.  It finds sentences whose verb
Greenland only knows as a noun ("He mans the boat": "man" is only a noun
lemma) or that are fragments ("Eating cereal."), and it will both miss real
errors and flag some odd-but-fine sentences.  There is no word-order model
beyond "subject before verb".

Read-only: nothing is written and no LLM is called.

Usage::

    GREENLAND_TEST_MODE=1 PYTHONPATH=src python src/reports/sentence_shape.py \\
        "He mans the boat." "My mom likes eating cereal."
    GREENLAND_TEST_MODE=1 PYTHONPATH=src python src/reports/sentence_shape.py --db \\
        --output /tmp/sentence_shape.json
"""

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

if str(Path(__file__).parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy.orm import Session

from agents.common.common_args import add_backend_args, add_common_args, get_data_source_config
from langtools.en.grammatical_words import (
    ENGLISH_ARTICLES,
    ENGLISH_AUXILIARY_VERBS,
    ENGLISH_CONJUNCTIONS,
    ENGLISH_CONTRACTION_ANNOTATIONS,
    ENGLISH_DETERMINERS,
    ENGLISH_INTERROGATIVE_PRONOUNS,
    ENGLISH_PARTICLES,
    ENGLISH_PREPOSITIONS,
)
from langtools.en.utils import candidate_base_forms
from reports.wordlist_annotate import (
    VIA_LEMMA_TEXT,
    LookupIndex,
    guess_fits_pos,
    normalize_lookup_key,
)
from storage.backend import create_session
from storage.crud.name_entity import find_name_by_form
from storage.models.name_entity import normalize_name_text
from storage.models.schema import SentenceTranslation

# ---------------------------------------------------------------------------
# Tags: the coarse parts of speech a word can take in this check
# ---------------------------------------------------------------------------

TAG_PRON_SUBJ = "pron_subj"  # I, he, they: can be a subject
TAG_PRON = "pron"  # this, mine, who: can be a subject or an object
TAG_PRON_OBJ = "pron_obj"  # me, him, them: never a subject
TAG_NOUN = "noun"
TAG_NAME = "name"
TAG_AUX = "aux"  # finite auxiliary: is, does, can
TAG_VERB_FINITE = "verb_finite"  # likes, manned, eat
TAG_VERB_BASE = "verb_base"  # eat: the bare form, which also starts imperatives
TAG_VERB_NONFINITE = "verb_nonfinite"  # eating, eaten, been
TAG_DET = "det"
TAG_ADJ = "adj"
TAG_ADV = "adv"
TAG_PREP = "prep"
TAG_CONJ = "conj"
TAG_PARTICLE = "particle"
TAG_NUM = "num"
TAG_OTHER = "other"  # a lemma whose POS this check does not model
TAG_UNKNOWN = "unknown"

SUBJECT_TAGS: FrozenSet[str] = frozenset({TAG_PRON_SUBJ, TAG_PRON, TAG_NOUN, TAG_NAME})
FINITE_TAGS: FrozenSet[str] = frozenset({TAG_AUX, TAG_VERB_FINITE})
# A word right after one of these (and nothing else) is inside a noun or
# prepositional phrase, so it is not the clause's verb: "the boat", "to school".
NOUN_PHRASE_OPENERS: FrozenSet[str] = frozenset({TAG_DET, TAG_ADJ, TAG_NUM, TAG_PREP})

FLAG_NO_VERB = "no_finite_verb"
FLAG_NO_SUBJECT = "no_subject_before_verb"
# The only verb reading uses a word the database does not have: a coverage gap
# ("He manned the boat" with no stored "manned"), not a malformed sentence.
FLAG_VERB_UNKNOWN = "verb_not_in_db"

# Finiteness of each English verb slot.  Finiteness belongs to the slot, not to
# the lemma -- "likes" is finite and "eating" is not, whatever the verb -- so it
# is not a grammar fact.  The person/number slots are all finite.
_NONFINITE_VERB_SLOTS: FrozenSet[str] = frozenset(
    {"verb/en_present_participle", "verb/en_past_participle"}
)
_BASE_VERB_SLOTS: FrozenSet[str] = frozenset({"verb/en_infinitive"})

_POS_TYPE_TO_TAG: Dict[str, str] = {
    "noun": TAG_NOUN,
    "adjective": TAG_ADJ,
    "adverb": TAG_ADV,
    "preposition": TAG_PREP,
    "conjunction": TAG_CONJ,
    "numeral": TAG_NUM,
    "determiner": TAG_DET,
    "pronoun": TAG_PRON,
}

# Personal pronouns by role.  The grammatical-word lists keep them as one set,
# but the subject check needs "he" apart from "him" and "his".
_SUBJECT_PRONOUNS: FrozenSet[str] = frozenset(
    {"i", "we", "you", "he", "she", "it", "they", "thou", "ye"}
)
_OBJECT_PRONOUNS: FrozenSet[str] = frozenset(
    {
        "me",
        "us",
        "him",
        "them",
        "thee",
        "myself",
        "ourselves",
        "yourself",
        "yourselves",
        "himself",
        "herself",
        "itself",
        "themselves",
    }
)
_POSSESSIVE_DETERMINERS: FrozenSet[str] = frozenset(
    {"my", "our", "your", "his", "its", "their", "thy", "thine"}
)
_INDEPENDENT_POSSESSIVES: FrozenSet[str] = frozenset({"mine", "ours", "yours", "hers", "theirs"})
_NONFINITE_AUXILIARIES: FrozenSet[str] = frozenset({"be", "been", "being"})
_WH_WORDS: FrozenSet[str] = frozenset(
    {"what", "who", "whom", "whose", "which", "where", "when", "why", "how"}
)

_TOKEN_RE = re.compile(r"[^\W_][\w'’\-]*")

# Existential "there" fills the subject slot: "There is a cat."
_DUMMY_SUBJECTS: FrozenSet[str] = frozenset({"there"})


def _grammatical_tags(lowered: str) -> Set[str]:
    """Tags from the closed-class word lists, which hold no lemmas."""
    tags: Set[str] = set()
    if lowered in _SUBJECT_PRONOUNS or lowered in _DUMMY_SUBJECTS:
        tags.add(TAG_PRON_SUBJ)
    if lowered in _OBJECT_PRONOUNS:
        tags.add(TAG_PRON_OBJ)
    if lowered == "her":
        tags.update({TAG_PRON_OBJ, TAG_DET})
    if lowered in _POSSESSIVE_DETERMINERS:
        tags.add(TAG_DET)
    if lowered in _INDEPENDENT_POSSESSIVES:
        tags.add(TAG_PRON)
    contraction = ENGLISH_CONTRACTION_ANNOTATIONS.get(lowered)
    if contraction is not None:
        # "I'm" is a subject and a verb at once; "don't" is an auxiliary.
        tags.add(TAG_AUX)
        if contraction.pos == "pronoun":
            tags.add(TAG_PRON_SUBJ)
    if lowered in ENGLISH_ARTICLES:
        tags.add(TAG_DET)
    if lowered in ENGLISH_AUXILIARY_VERBS:
        tags.add(TAG_VERB_NONFINITE if lowered in _NONFINITE_AUXILIARIES else TAG_AUX)
    if lowered in ENGLISH_DETERMINERS:
        # "this", "some", "each": a determiner, or a pronoun on its own.
        tags.update({TAG_DET, TAG_PRON})
    if lowered in ENGLISH_INTERROGATIVE_PRONOUNS:
        tags.add(TAG_PRON)
    if lowered in ENGLISH_PREPOSITIONS:
        tags.add(TAG_PREP)
    if lowered in ENGLISH_CONJUNCTIONS:
        tags.add(TAG_CONJ)
    if lowered in ENGLISH_PARTICLES:
        tags.add(TAG_PARTICLE)
    return tags


def _verb_tags_for_slots(slots: Set[str]) -> Set[str]:
    """Verb tags for the stored slots a surface form fills."""
    tags: Set[str] = set()
    for slot in slots:
        if not slot.startswith("verb/"):
            continue
        if slot in _NONFINITE_VERB_SLOTS:
            tags.add(TAG_VERB_NONFINITE)
        else:
            tags.add(TAG_VERB_FINITE)
        if slot in _BASE_VERB_SLOTS:
            tags.add(TAG_VERB_BASE)
    return tags


def _verb_tags_for_guess(surface: str) -> Set[str]:
    """Verb tags for a regular inflection the database has not stored."""
    lowered = surface.lower()
    if lowered.endswith("ing"):
        return {TAG_VERB_NONFINITE}
    if lowered.endswith("ed"):
        # Past tense or past participle: "manned the boat" / "has manned".
        return {TAG_VERB_FINITE, TAG_VERB_NONFINITE}
    return {TAG_VERB_FINITE}


class EnglishTagger:
    """Candidate tags for English words, from the database and the word lists."""

    def __init__(
        self,
        index: LookupIndex,
        is_name: Optional[Callable[[str], bool]] = None,
    ) -> None:
        self.index = index
        self.is_name = is_name or (lambda word: False)

    def tags_for(self, word: str) -> Set[str]:
        """Every tag *word* could take; ``{"unknown"}`` when nothing matches."""
        lowered = normalize_lookup_key(word).replace("’", "'")
        if not lowered:
            return {TAG_UNKNOWN}
        if lowered.isdigit():
            return {TAG_NUM}
        tags = _grammatical_tags(lowered)
        tags |= self._lemma_tags(lowered)
        if word[:1].isupper() and self.is_name(word):
            tags.add(TAG_NAME)
        return tags or {TAG_UNKNOWN}

    def _lemma_tags(self, lowered: str) -> Set[str]:
        tags: Set[str] = set()
        form_hits = self.index.forms.get(lowered, {})
        for lemma, via in self.index.lookup(lowered):
            if lemma.pos_type == "verb":
                slots = set(form_hits.get(lemma.id, set()))
                if via == VIA_LEMMA_TEXT:
                    slots |= _BASE_VERB_SLOTS
                tags |= _verb_tags_for_slots(slots) or {TAG_VERB_FINITE, TAG_VERB_BASE}
            else:
                tags.add(_POS_TYPE_TO_TAG.get(lemma.pos_type or "", TAG_OTHER))
        for base_form in candidate_base_forms(lowered):
            for lemma, via in self.index.lookup(base_form):
                if via != VIA_LEMMA_TEXT or not guess_fits_pos(lowered, lemma.pos_type):
                    continue
                if lemma.pos_type == "verb":
                    tags |= _verb_tags_for_guess(lowered)
                else:
                    tags.add(_POS_TYPE_TO_TAG.get(lemma.pos_type or "", TAG_OTHER))
        return tags


# ---------------------------------------------------------------------------
# The shape check itself: pure, over tag sets
# ---------------------------------------------------------------------------


@dataclass
class ShapeResult:
    """Outcome of checking one sentence."""

    text: str
    tokens: List[str]
    tags: List[Set[str]]
    flags: List[str] = field(default_factory=list)
    verb_index: Optional[int] = None
    subject_index: Optional[int] = None
    reading: str = ""
    suspects: List[str] = field(default_factory=list)

    @property
    def flagged(self) -> bool:
        return bool(self.flags)

    def unknown_tokens(self) -> List[str]:
        return [token for token, tags in zip(self.tokens, self.tags) if tags == {TAG_UNKNOWN}]

    def to_json(self) -> Dict[str, object]:
        return {
            "text": self.text,
            "flags": self.flags,
            "reading": self.reading,
            "verb": None if self.verb_index is None else self.tokens[self.verb_index],
            "subject": None if self.subject_index is None else self.tokens[self.subject_index],
            "unknown": self.unknown_tokens(),
            "suspects": self.suspects,
            "tokens": [
                {"text": token, "tags": sorted(tags)} for token, tags in zip(self.tokens, self.tags)
            ],
        }


def tokenize(text: str) -> List[str]:
    """Words of *text*, keeping internal apostrophes and hyphens ("don't", "ice-cream")."""
    return [match.group(0).rstrip("'’-") for match in _TOKEN_RE.finditer(text)]


def _is_unknown(tags: Set[str]) -> bool:
    return tags == {TAG_UNKNOWN}


def _can_be_subject(tokens: Sequence[str], tags: Sequence[Set[str]], position: int) -> bool:
    """A subject pronoun, noun, name, an unknown word, or an opening gerund."""
    if tags[position] & SUBJECT_TAGS or _is_unknown(tags[position]):
        return True
    # "Receiving the award was an honour": only sentence-initially, so that
    # "I eating cereal" still has no verb rather than a gerund subject.
    return (
        position == 0
        and TAG_VERB_NONFINITE in tags[position]
        and tokens[position].lower().endswith("ing")
    )


def _can_be_finite_verb(tags: Sequence[Set[str]], position: int, allow_unknown: bool) -> bool:
    here = tags[position]
    if not here & FINITE_TAGS and not (allow_unknown and _is_unknown(here)):
        return False
    if TAG_AUX in here:
        # "red is an adjective": an auxiliary may follow any word.
        return True
    previous = tags[position - 1] if position > 0 else set()
    # "the boat", "to school": a word right after these is inside a phrase.
    return not (previous and previous <= NOUN_PHRASE_OPENERS)


def _find_reading(
    tokens: Sequence[str], tags: Sequence[Set[str]], allow_unknown_verb: bool
) -> Tuple[Optional[str], Optional[int], Optional[int], List[int]]:
    """(reading, verb index, subject index, verb positions) for the first reading found."""
    verb_positions = [
        i for i in range(len(tags)) if _can_be_finite_verb(tags, i, allow_unknown_verb)
    ]
    if not verb_positions:
        return None, None, None, verb_positions

    # Declarative: a subject somewhere before the verb.
    for verb_position in verb_positions:
        for subject_position in range(verb_position):
            if _can_be_subject(tokens, tags, subject_position):
                return "declarative", verb_position, subject_position, verb_positions

    # Imperative: the sentence opens with a bare verb ("Open the door").
    if TAG_VERB_BASE in tags[0]:
        return "imperative", 0, None, verb_positions
    if len(tags) > 1 and tokens[0].lower() == "please" and TAG_VERB_BASE in tags[1]:
        return "imperative", 1, None, verb_positions

    # Question: a leading auxiliary or wh-word, then the subject ("Do you like tea?").
    if TAG_AUX in tags[0] or tokens[0].lower() in _WH_WORDS:
        for subject_position in range(1, len(tags)):
            if _can_be_subject(tokens, tags, subject_position):
                verb_index = 0 if TAG_AUX in tags[0] else verb_positions[0]
                return "question", verb_index, subject_position, verb_positions

    return None, None, None, verb_positions


def check_shape(text: str, tokens: Sequence[str], tags: Sequence[Set[str]]) -> ShapeResult:
    """Whether some reading of the tagged sentence has a subject and a finite verb.

    Unknown words may be the subject -- a missing noun is a gap for the coverage
    reports, not a malformed sentence -- but a reading whose verb is an unknown
    word is only used when nothing else works, and is flagged as
    ``verb_not_in_db``.
    """
    result = ShapeResult(text=text, tokens=list(tokens), tags=[set(t) for t in tags])
    reading, verb_index, subject_index, known_verbs = _find_reading(tokens, tags, False)
    if reading is None:
        reading, verb_index, subject_index, _ = _find_reading(tokens, tags, True)
        if reading is not None:
            result.flags.append(FLAG_VERB_UNKNOWN)
        elif not known_verbs:
            result.flags.append(FLAG_NO_VERB)
        else:
            result.flags.append(FLAG_NO_SUBJECT)
            verb_index = known_verbs[0]
    result.reading = reading or ""
    result.verb_index = verb_index
    result.subject_index = subject_index
    result.suspects = _suspects(tokens, tags, result.flags)
    if FLAG_VERB_UNKNOWN in result.flags and verb_index is not None:
        result.suspects.append(f"verb? {tokens[verb_index]}")
    return result


def _suspects(tokens: Sequence[str], tags: Sequence[Set[str]], flags: Sequence[str]) -> List[str]:
    """Words whose missing part of speech most likely caused the flag.

    For no verb: a known word right after a possible subject with no verb
    reading ("He *mans* the boat" -- "man" is only a noun).  For no subject: a
    known word right after a determiner with no noun reading ("The *study*
    examined" -- "study" is only a verb).
    """
    found: List[str] = []
    if FLAG_NO_VERB in flags:
        found += [f"verb? {tokens[position]}" for position in _verb_suspects(tokens, tags)]
    for position in range(1, len(tags)):
        if FLAG_NO_SUBJECT in flags and TAG_DET in tags[position - 1]:
            # Past any adjectives: "The long *wait* tortured her".
            head = position
            while head < len(tags) - 1 and tags[head] == {TAG_ADJ}:
                head += 1
            if tags[head] <= _NOUN_SUSPECT_TAGS:
                found.append(f"noun? {tokens[head]}")
    return found


def _verb_suspects(tokens: Sequence[str], tags: Sequence[Set[str]]) -> List[int]:
    """One position per run of noun/adjective-only words that should hold the verb.

    In "The placenta supplies oxygen" every word after "The" is only a noun,
    so each one follows a possible subject; naming them all would accuse
    "oxygen" too.  A run gets one suspect: the first word after a possible
    subject that looks inflected (-s, -ed: "supplies", "forged"), else the
    first word after a possible subject ("He *mans*", "The gnat *bit*").
    """
    suspects: List[int] = []
    position = 0
    while position < len(tags):
        # Content words only: "and" or "her" after a noun is not a lost verb.
        if not tags[position] <= _VERB_SUSPECT_TAGS:
            position += 1
            continue
        run_end = position
        while run_end < len(tags) and tags[run_end] <= _VERB_SUSPECT_TAGS:
            run_end += 1
        candidates = [
            i for i in range(max(position, 1), run_end) if _can_be_subject(tokens, tags, i - 1)
        ]
        inflected = [i for i in candidates if tokens[i].lower().endswith(("s", "ed"))]
        if inflected or candidates:
            suspects.append((inflected or candidates)[0])
        position = run_end
    return suspects


# Readings a word may have and still be suspected of a missing verb or noun.
_VERB_SUSPECT_TAGS: FrozenSet[str] = frozenset({TAG_NOUN, TAG_ADJ, TAG_OTHER, TAG_NAME})
_NOUN_SUSPECT_TAGS: FrozenSet[str] = frozenset(
    {TAG_VERB_FINITE, TAG_VERB_BASE, TAG_VERB_NONFINITE, TAG_ADJ, TAG_ADV, TAG_OTHER}
)


def check_sentence(tagger: EnglishTagger, text: str) -> ShapeResult:
    """Tokenize, tag and check one English sentence."""
    tokens = tokenize(text)
    if not tokens:
        return ShapeResult(text=text, tokens=[], tags=[], flags=[FLAG_NO_VERB])
    return check_shape(text, tokens, [tagger.tags_for(token) for token in tokens])


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_tagger(session: Session) -> EnglishTagger:
    """A tagger over the session's database, with name lookup."""

    def _is_name(word: str) -> bool:
        return find_name_by_form(session, normalize_name_text(word), "en") is not None

    return EnglishTagger(LookupIndex(session), is_name=_is_name)


def load_db_sentences(session: Session) -> List[Tuple[int, str]]:
    """(sentence_id, English text) for every sentence with an English version."""
    rows = (
        session.query(SentenceTranslation.sentence_id, SentenceTranslation.translation_text)
        .filter(SentenceTranslation.language_code == "en")
        .order_by(SentenceTranslation.sentence_id)
    )
    return [(sentence_id, text) for sentence_id, text in rows if text]


def _format(result: ShapeResult) -> str:
    status = ", ".join(result.flags + result.suspects) if result.flags else f"ok ({result.reading})"
    tagged = " ".join(
        f"{token}/{'|'.join(sorted(tags))}" for token, tags in zip(result.tokens, result.tags)
    )
    return f"{status}: {result.text}\n    {tagged}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    add_common_args(parser)
    add_backend_args(parser)
    parser.add_argument("sentences", nargs="*", help="English sentences to check")
    parser.add_argument("--file", type=Path, help="File of English sentences, one per line")
    parser.add_argument("--db", action="store_true", help="Check every English sentence in the DB")
    parser.add_argument("--output", type=Path, help="Write all results as JSON here")
    parser.add_argument(
        "--show-ok",
        action="store_true",
        help="Also print sentences that pass (default: flagged only)",
    )
    args = parser.parse_args()

    inputs: List[Tuple[Optional[int], str]] = [(None, text) for text in args.sentences]
    if args.file:
        lines = args.file.read_text(encoding="utf-8").splitlines()
        inputs += [(None, line.strip()) for line in lines if line.strip()]

    session = create_session(get_data_source_config(args))
    if args.db:
        inputs += [(sentence_id, text) for sentence_id, text in load_db_sentences(session)]
    if not inputs:
        parser.error("give sentences, --file or --db")

    tagger = build_tagger(session)
    records: List[Dict[str, object]] = []
    flagged = 0
    for sentence_id, text in inputs:
        result = check_sentence(tagger, text)
        record = result.to_json()
        record["sentence_id"] = sentence_id
        records.append(record)
        if result.flagged:
            flagged += 1
        if result.flagged or args.show_ok or not args.db:
            prefix = f"[{sentence_id}] " if sentence_id is not None else ""
            print(prefix + _format(result))
    print(f"\n{flagged} of {len(inputs)} sentences flagged")
    if args.output:
        args.output.write_text(json.dumps(records, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
