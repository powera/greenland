"""Add a single English word to the database, from just the word.

This is the intelligent word-addition pipeline: given a bare English word, it
queries the LLM for the word's senses, decides which senses are worth adding
(sized by the word's corpus frequency and capped for closed-class parts of
speech), collapses senses the LLM over-split, asks for each surviving sense's
subtype in a call of its own, and writes one lemma per surviving sense with a
freshly minted GUID and the translations the definitions call already returned.

It is the single implementation of that pipeline. The HTTP endpoint
``POST /api/v1/words/add`` calls :func:`add_word`; batch scripts should too,
rather than re-deriving sense selection and dedup. DRAMBLYS keeps its own
two-step pending-import flow (staging queue + human review) for a different
workflow, but shares the same ``select_senses_to_add`` / ``query_definitions``
building blocks.

Not every sense is committed. A sense that lands on a catch-all ``*_other``
subtype for an open-class word is diverted to that same pending-import queue
instead of becoming a lemma, on the reasoning that "noun_other" out of 55
available noun subtypes is usually the LLM failing to place the sense rather
than a sense with genuinely no category. A whole tier of senses tied at one
prominence, wider than ``_MAX_TIED_SENSES``, is queued for the same reason: the
model rated too many senses alike to rank them, so a human picks.

The "does the database already have this word?" guard is
``word_exists_in_english`` -- the canonical check that folds in lemmas,
disambiguated lemmas, English derivative forms and alternate spellings
(``variant_forms``), so "grey" resolves to the existing "gray" rather than
splitting one lexeme across two rows.
"""

import functools
import logging
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from clients.types import LLMCall

from langtools.en.utils import (
    generate_3s_present,
    generate_comparative,
    generate_past_tense,
    generate_present_participle,
    generate_regular_plural,
    generate_superlative,
)
from langtools.collation import strip_diacritics
from langtools.en.grammatical_words import ENGLISH_PREPOSITIONS
from storage.backend.config import DataSourceConfig
from storage.crud.operation_log import (
    PENDING_IMPORT_CREATE,
    log_entity_operation,
)
from storage.models.guid_prefixes import SUBTYPE_GUID_PREFIXES
from storage.models.schema import (
    SENSE_PROMINENCE_COMMON,
    ExternalLexemeAnnotation,
    WordToken,
)
from storage.models.imports import WordExclusion
from storage.queries.lemma import get_english_senses, word_exists_in_english
from words.pending_imports.staging import create_pending_import, find_pending_import
from storage.translation_helpers import convert_llm_response_to_lang_codes
from storage.utils.guid import run_lemma_write
from words.linguistic_client import LinguisticClient
from words.linguistic_constants import MAJOR_POS_TYPES
from words.definitions import (
    SENSE_PROMINENCE_ORDER,
    SUBTYPED_POS_TYPES,
    build_subtype_prompt,
    select_senses_to_add,
)
from words.lemma_creation import (
    MAX_EXAMPLES_PER_SENSE,
    TRANSLATION_LANGUAGES,
    UNSET_DIFFICULTY_LEVEL,
    create_sense_lemma,
)

logger = logging.getLogger(__name__)

# Per CLAUDE.md: newly added words default to -1 (unset difficulty). A caller
# that already knows the level -- a curated wordlist import, which picks the
# level before it picks the word -- passes ``difficulty_level`` instead, so the
# lemma is created at its final level. Stamping it here rather than PATCHing
# afterwards is what keeps the two steps atomic: a separate patch call can fail
# after the lemma is committed, stranding it at -1 where the existence guard
# counts it as done and no later run revisits it.
DIFFICULTY_LEVEL = UNSET_DIFFICULTY_LEVEL
# Language whose translation disambiguates a queued sense for the human
# reviewer, matching what DRAMBLYS stages.
REVIEW_DISAMBIGUATION_LANGUAGE = "lt"
# How much extra leading material two translations may differ by and still count
# as the same word when collapsing duplicate senses. Sized for the Lithuanian
# aspect prefix ("saugoti" vs "apsaugoti"); wide enough for a prefix, too narrow
# to merge unrelated words.
_STEM_PREFIX_TOLERANCE = 3

# Frequency-driven sense sizing. A word's overall corpus rank sets only the
# *ceiling* on how many senses to bother with -- it is a signal about the word,
# not about any one meaning. Whether a given sense is worth a lemma is decided
# by that sense's own ``sense_prominence`` inside select_senses_to_add, which
# keeps a sense beyond the first only while it stays "common" or better.
#
# So min_senses is held at 1: a frequent word with a single real sense ("dog")
# gets one lemma, not two padded out with a rare sense just because the word is
# common. Frequency raises the max so a common, genuinely polysemous word
# ("strike", "bank") can contribute its several *prominent* senses, while a rare
# or corpus-absent word is capped low. Ordered most-common first; the first band
# whose ``max_rank`` the word's rank falls at or under wins. ``None`` rank (word
# absent from the corpora) falls through to the last, tightest band.
_SENSE_MIN = 1
_SENSE_BANDS: Tuple[Tuple[Optional[int], int], ...] = (
    (2000, 4),  # rank <= 2000: up to 4 prominent senses
    (10000, 3),  # rank 2001-10000: up to 3
    (None, 2),  # rank > 10000 or unknown: up to 2
)

# How large a single prominence tier may get before the whole tier is sent to
# review instead of imported. ``_extend_for_prominence_ties`` keeps a tier whole
# rather than cutting it at an arbitrary list position, which is right when the
# tier is a genuine tie of two or three. A tier several senses wider than the
# frequency ceiling is not a tie -- it is the model failing to discriminate, and
# no code-side rule can pick the real senses out of it. "further" came back with
# seven senses at "common" against a ceiling of four; the honest answer is that a
# human should look at all seven, not that the first four win on list order.
_MAX_TIED_SENSES = 5

# Sentinel key set on a sense dict to route it to the pending queue for a reason
# other than its POS subtype. Not part of the LLM schema.
_REVIEW_REASON_KEY = "_review_reason"

# Prefix marking a pending row that was queued under a *different* term than the
# word that produced it ("stand-in", queued while adding "double"). The queried
# word is the only record of where the sense came from -- PendingImport has no
# column for it -- so it goes in the note behind a fixed prefix rather than only
# in prose. Relating it to the approved lemma is not built yet; recovering the
# source word is what that step will need, so parse it with
# :func:`source_word_from_note` rather than re-deriving the format.
DIVERGENT_TERM_NOTE = "queued from"

# Words that may follow the verb in a phrasal verb.  The preposition list lacks
# the adverbial particles ("down", "away", "back"), so they are added here.
_VERB_PARTICLES: frozenset[str] = frozenset(ENGLISH_PREPOSITIONS) | frozenset(
    {
        "across",
        "against",
        "ahead",
        "along",
        "apart",
        "around",
        "aside",
        "away",
        "back",
        "behind",
        "down",
        "forth",
        "forward",
        "together",
    }
)

# POS types with no "<pos>_other" catch-all subtype to fall back on. Only
# numeral qualifies: its subtypes are "cardinal" and "ordinal" and nothing else,
# so the prompt's blanket "return the part-of-speech as the subtype" yields an
# unusable "numeral" with no catch-all to absorb it. Numerals go to review
# rather than being guessed: cardinal and ordinal are a real distinction, and
# they are rare enough in a word list that a human look costs nothing.
_NO_CATCH_ALL_POS_TYPES: Tuple[str, ...] = ("numeral",)


@dataclass
class SenseResult:
    """One lemma created (or that would be created) for a sense of the word."""

    guid: str
    pos_type: str
    pos_subtype: str
    definition_text: str
    sense_prominence: str
    translations: Dict[str, str] = field(default_factory=dict)


@dataclass
class AddWordResult:
    """Outcome of an :func:`add_word` call.

    ``status`` is one of:
      * ``"created"`` -- one or more lemmas were created (see ``senses``)
      * ``"pending_review"`` -- every surviving sense went to the pending queue
        instead of the database (see ``pending_senses``); no lemma was created
      * ``"already_exists"`` -- the word is already accounted for; nothing done
      * ``"no_definitions"`` -- the LLM returned no usable senses
      * ``"error"`` -- a sense failed validation/GUID minting; see ``error``

    ``created`` and ``pending_review`` are not exclusive in effect: a word can
    create some lemmas and queue others, in which case the status is
    ``"created"`` and both lists are populated.
    """

    word: str
    status: str
    frequency_rank: Optional[int] = None
    # Surface form the rank came from. Differs from ``word`` when the corpus
    # holds only an inflection ("exclaimed" for "exclaim"); None when no rank
    # was found at all.
    frequency_rank_source: Optional[str] = None
    senses: List[SenseResult] = field(default_factory=list)
    # Senses routed to the pending-import queue for human subtype review rather
    # than written as lemmas. Their ``guid`` is empty: none was minted.
    pending_senses: List[SenseResult] = field(default_factory=list)
    dropped_senses: List[str] = field(default_factory=list)
    error: Optional[str] = None


def _inflected_candidates(word: str, pos_type: str) -> List[str]:
    """Return mechanically generated surface forms of ``word`` for this POS.

    Used only to find a corpus rank when the base form itself is absent: the
    19th/20th-century book corpora hold "exclaimed" but not "exclaim".

    Strictly POS-directed, and that is the whole point. Generating every
    inflection blind would be actively harmful, because the corpora are large
    enough that wrong-POS candidates hit real tokens -- "exclaim" yields
    "exclaimer", "further" yields "furtherer", and the noun plural collides with
    the 3s present outright ("guards" is both). A spurious match returns a
    *lower* rank, and ``_SENSE_BANDS`` reads lower as more frequent, so guessing
    wrong silently buys a word extra senses. Closed-class POS types get no
    candidates at all: they do not inflect, and anything generated for them
    would be noise.

    All generators here are rule-based, no LLM -- which also bounds what this
    can recover: irregular forms are out of reach ("strike" yields "striked",
    never "struck"), so a word whose corpus evidence is entirely irregular still
    comes back unranked. That is the pre-existing behavior, not a regression;
    closing it would mean consulting the conjugation tables.
    """
    if pos_type == "verb":
        return [
            generate_3s_present(word),
            generate_past_tense(word),
            generate_present_participle(word),
        ]
    if pos_type == "noun":
        return [generate_regular_plural(word)]
    if pos_type in ("adjective", "adverb"):
        return [generate_comparative(word), generate_superlative(word)]
    return []


def _lookup_frequency(
    session: Session, word: str, pos_type: str
) -> Tuple[Optional[int], Optional[str], List[Dict[str, Any]]]:
    """Return the word's corpus rank, the form it came from, and its breakdown.

    ``frequency_rank`` is the combined harmonic-mean rank on the ``WordToken``;
    the per-corpus list mirrors what DRAMBLYS records so the operation log
    carries the same provenance. All three are ``None``/empty when neither the
    word nor any of its inflections is in the frequency corpora -- which is not
    an error here: the word is added anyway, the rank just informs sense sizing.

    The exact form always wins when present. Only when it is absent does the
    best (numerically lowest) rank among ``_inflected_candidates`` stand in, so
    a word whose corpus evidence is entirely inflected still gets sized against
    real usage rather than falling to the tightest band by default.
    """
    candidates = [word] + [
        candidate for candidate in _inflected_candidates(word, pos_type) if candidate != word
    ]
    tokens = (
        session.query(WordToken)
        .filter(WordToken.language_code == "en", WordToken.token.in_(candidates))
        .all()
    )
    if not tokens:
        return None, None, []

    by_token = {token.token: token for token in tokens}
    chosen = by_token.get(word)
    if chosen is None:
        ranked: List[Tuple[int, WordToken]] = [
            (token.frequency_rank, token) for token in tokens if token.frequency_rank is not None
        ]
        if not ranked:
            return None, None, []
        chosen = min(ranked, key=lambda pair: pair[0])[1]

    corpus_info: List[Dict[str, Any]] = []
    annotations = (
        session.query(ExternalLexemeAnnotation)
        .filter(
            ExternalLexemeAnnotation.word_token_id == chosen.id,
            ExternalLexemeAnnotation.source.like("wordfreq_%"),
        )
        .all()
    )
    for annotation in annotations:
        corpus_info.append(
            {
                "corpus": annotation.source.removeprefix("wordfreq_"),
                "rank": annotation.ordinal_rank,
                "frequency": annotation.frequency,
            }
        )
    return chosen.frequency_rank, chosen.token, corpus_info


def _sense_bounds(frequency_rank: Optional[int]) -> Tuple[int, int]:
    """Return ``(min_senses, max_senses)`` for a word at this corpus rank.

    ``min_senses`` is always ``_SENSE_MIN`` (1): whether a word deserves a
    second sense is a question about that sense's ``sense_prominence``, not about
    how frequent the word is, and select_senses_to_add already keeps prominent
    senses beyond the first on its own. Frequency sets only ``max_senses`` -- the
    ceiling -- so a common polysemous word can contribute several prominent
    senses while a rare word is capped low. The closed-class cap in
    :func:`_apply_pos_sense_cap` tightens this further, per-POS.
    """
    for max_rank, max_senses in _SENSE_BANDS:
        if max_rank is None or (frequency_rank is not None and frequency_rank <= max_rank):
            return _SENSE_MIN, max_senses
    # _SENSE_BANDS ends with a None band, so this is unreachable; satisfy mypy.
    return _SENSE_MIN, 2


def _apply_pos_sense_cap(senses: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Cap closed-class words to a single sense.

    Only the four major (open-class) POS types -- noun, verb, adjective, adverb
    -- carry several genuinely distinct senses worth separate lemmas. The LLM
    reliably over-splits closed-class words into overlapping senses ("unless"
    comes back with two near-identical conjunction senses), so once the word's
    POS is known to be closed-class, keep only the most prominent sense.

    ``select_senses_to_add`` has already ordered senses by prominence, so the
    first surviving sense is the one to keep. POS is read from the first sense:
    a word is one part of speech here, and mixed-POS answers are the LLM
    guessing.

    Returns:
        (kept senses, human-readable descriptions of the senses dropped)
    """
    if not senses:
        return senses, []
    pos_type = (senses[0].get("pos") or "").lower()
    if pos_type in MAJOR_POS_TYPES or len(senses) <= 1:
        return senses, []

    dropped = [
        f"{(sense.get('definition') or '')[:40]} (closed-class {pos_type}: 1 sense only)"
        for sense in senses[1:]
    ]
    return senses[:1], dropped


def _normalize_translation(text: Optional[str]) -> str:
    """Accent-fold and case-fold one translation for duplicate comparison."""
    return str(strip_diacritics((text or "").strip())).lower()


def _same_stem(first: str, second: str) -> bool:
    """Whether two normalized translations are one word with a prefix apart.

    Lithuanian marks aspect with a prefix, so the LLM's two "guard" senses came
    back as ``saugoti`` and ``apsaugoti`` -- the same verb, described twice.
    Matching a bare suffix relation with a short tolerance catches that without
    doing real stemming: ``proteger``/``protéger`` is already handled by the
    accent fold, and unrelated words rarely differ by only a two-letter prefix.

    Order-independent: the longer string is chosen before testing the suffix
    relation, so the caller need not normalize argument order.
    """
    if not first or not second:
        return False
    if first == second:
        return True
    longer, shorter = (first, second) if len(first) >= len(second) else (second, first)
    extra = len(longer) - len(shorter)
    return 0 < extra <= _STEM_PREFIX_TOLERANCE and longer.endswith(shorter)


def _translations_match(first: Tuple[str, ...], second: Tuple[str, ...]) -> bool:
    """Whether two whole translation tuples describe the same sense.

    Every language must agree. A real distinction shows up as different words in
    several languages at once -- "further"'s distance and intensity senses differ
    in lt/es/fr together -- so requiring unanimity keeps those apart while still
    collapsing the accent/prefix noise.
    """
    return all(
        _same_stem(left, right) if (left and right) else left == right
        for left, right in zip(first, second)
    )


def _drop_translation_duplicates(
    senses: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Collapse senses that share a pos_type and every translation.

    The LLM over-splits grammatical words: "continue" comes back as a separate
    intransitive "keep happening" and transitive "make something keep happening"
    whose definitions differ but whose lt/es/fr/zh translations are identical --
    the signal that these are one sense described twice. Storing both would mint
    two GUIDs no downstream consumer can tell apart.

    Keyed on pos_type plus the translation tuple, ignoring pos_subtype and
    definition text: a differing subtype on identical translations is the LLM
    guessing, not a real distinction. Senses arrive prominence-ordered, so the
    first one wins.

    Comparison is not literal. Exact matching let "guard" through as two
    ``verb_other`` senses that were the same sense twice, because the two rows
    read lt ``saugoti``/``apsaugoti``, es ``proteger``/``protéger`` -- an accent
    and a prefix apart. Each translation is accent-folded, and two are treated
    as the same when one is a suffix of the other with at most
    ``_STEM_PREFIX_TOLERANCE`` characters of extra leading material.

    Returns:
        (kept senses, human-readable descriptions of the senses collapsed)
    """
    kept: List[Dict[str, Any]] = []
    kept_keys: List[Tuple[str, Tuple[str, ...], str]] = []
    collapsed: List[str] = []

    for sense in senses:
        by_lang_code = convert_llm_response_to_lang_codes(sense)
        translations = tuple(
            _normalize_translation(by_lang_code.get(lang_code))
            for lang_code in TRANSLATION_LANGUAGES
        )
        if not any(translations):
            kept.append(sense)
            continue

        pos_type = sense.get("pos") or ""
        definition = (sense.get("definition") or "")[:40]

        duplicate_of = next(
            (
                seen_definition
                for seen_pos, seen_translations, seen_definition in kept_keys
                if seen_pos == pos_type and _translations_match(seen_translations, translations)
            ),
            None,
        )
        if duplicate_of is not None:
            collapsed.append(f"{definition} (same pos+translations as {duplicate_of!r})")
            continue

        kept_keys.append((pos_type, translations, definition))
        kept.append(sense)

    return kept, collapsed


def _normalize_subtype(pos_type: str, pos_subtype: Optional[str]) -> Optional[str]:
    """Map an LLM-supplied subtype onto the spelling ``guid_prefixes`` expects.

    For the closed-class POS types the only subtype is "<pos>_other", but the
    LLM tends to answer with the bare pos name ("preposition") or "other".
    ``storage/utils/guid.py`` already special-cases exactly this for
    interjection; the same mismatch exists for preposition, conjunction,
    pronoun, article and determiner, so normalize them all here.

    The single-call definitions schema (``ask_subtype=True``, which add_word no
    longer uses) constrains ``pos`` and ``pos_subtype`` independently:
    its subtype enum is the union of every POS's values. A small model can
    therefore return a schema-valid but incompatible pair, such as adjective +
    ``completeness`` (an adverb subtype). Fall back to the selected POS's
    catch-all in that case. Open-class ``*_other`` senses are subsequently sent
    to pending review; closed classes use ``*_other`` as their ordinary and only
    subtype.

    ``numeral`` is the exception with no catch-all at all -- its only subtypes
    are "cardinal" and "ordinal" -- so the prompt's blanket instruction to
    "return the part-of-speech as the subtype" yields the unusable "numeral"
    and there is no ``numeral_other`` to fall back to. The value is left as-is
    here; :func:`_review_reason` routes it to the pending queue rather than
    guessing between cardinal and ordinal.
    """
    if pos_subtype is None:
        return None
    canonical = f"{pos_type}_other"
    subtypes = SUBTYPE_GUID_PREFIXES.get(pos_type, {})
    if canonical in subtypes and pos_subtype in (pos_type, "other", canonical):
        return canonical
    # Verbs/nouns/adjectives/adverbs spell their catch-all "<pos>_other" too,
    # while storage.utils.enums spells it plain "other".
    if pos_subtype == "other" and canonical in subtypes:
        return canonical
    if pos_subtype not in subtypes and canonical in subtypes:
        return canonical
    return pos_subtype


def _needs_subtype_review(pos_type: str, pos_subtype: str) -> bool:
    """Whether this sense should go to the pending queue instead of the database.

    ``*_other`` is the catch-all subtype, and on an open-class word it usually
    means the LLM could not place the sense rather than that the sense genuinely
    has no category -- noun has 55 subtypes and verb 14, so "noun_other" is a
    near-miss worth a human look before it becomes a lemma.

    Restricted to the open-class POS types on purpose. Every closed-class type
    (preposition, conjunction, article, determiner, pronoun, interjection) has
    ``<pos>_other`` as its *only* subtype, so treating "_other" as suspicious
    there would divert every preposition in the language to review.
    """
    return pos_type in MAJOR_POS_TYPES and pos_subtype.endswith("_other")


def divergent_english_term(sense: Dict[str, Any], word: str) -> Optional[str]:
    """The sense's English term when it is not the queried word, else None.

    ``english_translation`` names the sense; the queried word is only the token
    that led here. They differ when the token is a clipping ("gas" for
    "gasoline"), when the sense's real headword is another word entirely
    ("double" for a film "stand-in"), and also when the LLM simply glossed the
    sense with a synonym ("double" -> "twice"). Those cases are not separable
    here, so divergence routes to review rather than being applied: a wrong
    rename would mint a lemma under the wrong word and drag its translations
    along with it.
    """
    english = str(sense.get("english_translation") or "").strip()
    if not english:
        return None
    if english.casefold() == word.strip().casefold():
        return None
    # A verb + object gloss is not a headword at all, so there is no other
    # term to queue the sense under; it stays with the queried word.
    if verb_object_phrase(sense, word) is not None:
        return None
    return english


def is_verb_object_phrase(term: str) -> bool:
    """Whether a multi-word verb term carries an object rather than particles.

    A phrasal verb is a verb followed only by particles and prepositions ("give
    up", "put up with", "log in").  Anything else after the verb -- an article,
    a noun -- makes it a verb with its object ("fly a kite", "ride a bicycle",
    "cease fire"), which is a collocation of two lemmas and not one.  This also
    catches verb + verb idioms ("let go"); those are rare enough to leave to
    the reviewer.  A single word is never a phrase.
    """
    words = term.casefold().split()
    if len(words) < 2:
        return False
    return any(rest not in _VERB_PARTICLES for rest in words[1:])


def verb_object_phrase(sense: Dict[str, Any], word: str) -> Optional[str]:
    """The sense's English term when it is a verb + object gloss, else None.

    add_word asked "cycle" and got back a verb sense named "ride a bicycle";
    queued under that name, it was approved as a lemma.  The sense is real --
    it is the verb "cycle" -- but the phrase is only the LLM's description of
    it.  Only a verb sense whose term differs from the queried word counts.
    """
    if str(sense.get("pos") or "").lower() != "verb":
        return None
    english = str(sense.get("english_translation") or "").strip()
    if not english or english.casefold() == word.strip().casefold():
        return None
    return english if is_verb_object_phrase(english) else None


def source_word_from_note(notes: Optional[str]) -> Optional[str]:
    """The word a divergent pending row was queued from, or None.

    The inverse of the note :func:`_review_reason` writes. A row queued as
    "stand-in" while adding "double" returns "double" -- the word whose relation
    to the term a reviewer settles. Returns None for every other pending row,
    including those queued for a subtype or tie reason.
    """
    if not notes:
        return None
    _, marker, rest = notes.partition(DIVERGENT_TERM_NOTE)
    if not marker:
        return None
    source = rest.split(":", 1)[0].strip()
    return source or None


def _review_reason(
    sense: Dict[str, Any], pos_type: str, pos_subtype: str, word: str
) -> Optional[str]:
    """Why this sense should be queued rather than imported, or None to import.

    Three independent triggers: a catch-all subtype on an open-class word (the
    LLM could not place the sense), an oversized prominence tie marked upstream
    by :func:`_extend_for_prominence_ties` (the LLM could not rank the senses),
    and an English term that is not the queried word (see
    :func:`divergent_english_term`).
    """
    tie_reason = sense.get(_REVIEW_REASON_KEY)
    if isinstance(tie_reason, str) and tie_reason:
        return tie_reason
    phrase = verb_object_phrase(sense, word)
    if phrase is not None:
        # Queued under the queried word (divergent_english_term returns None
        # for these), and deliberately without the "queued from" marker: there
        # is no second term for a reviewer to weigh, only whether the sense
        # belongs to this word at all.
        return (
            f"verb sense glossed as the phrase {phrase!r} (verb + object, not a "
            f"headword): is it a sense of {word!r}?"
        )
    divergent = divergent_english_term(sense, word)
    if divergent is not None:
        # Three different relationships reach this note and the LLM cannot tell
        # them apart: a wrong headword ("double" for a film "stand-in"), a
        # clipping of the right one ("gas" for "gasoline"), and a sense two
        # lemmas genuinely share ("done" and "cooked" of a steak, where both are
        # real headwords). Ask rather than presume which.
        return (
            f"{DIVERGENT_TERM_NOTE} {word}: is {divergent!r} the headword for this sense, "
            f"is {word!r} a variant of it, or are both separate lemmas?"
        )
    if pos_type in _NO_CATCH_ALL_POS_TYPES and pos_subtype not in SUBTYPE_GUID_PREFIXES.get(
        pos_type, {}
    ):
        return f"{pos_type} needs a cardinal/ordinal decision before import"
    if _needs_subtype_review(pos_type, pos_subtype):
        return f"{pos_subtype} needs subtype review before import"
    return None


def _stage_for_review(
    session: Session,
    word: str,
    sense: Dict[str, Any],
    *,
    pos_type: str,
    pos_subtype: str,
    definition_text: str,
    frequency_rank: Optional[int],
    source: str,
    reason: str,
    queried_word: Optional[str] = None,
) -> bool:
    """Write one sense to the pending-import queue. Returns False if already there.

    ``disambiguation_translation`` is NOT NULL on ``PendingImport``, so it falls
    back to the definition when the LLM returned no Lithuanian -- the same
    fallback ``stage_missing_words_for_import`` uses.
    """
    if find_pending_import(session, word, definition=definition_text) is not None:
        return False

    by_lang_code = convert_llm_response_to_lang_codes(sense)
    disambiguation = (by_lang_code.get(REVIEW_DISAMBIGUATION_LANGUAGE) or "").strip()
    # The definitions call returned a full translation set and example
    # sentences for this sense, exactly as it does for a sense that becomes a
    # lemma. The created-lemma branch keeps both; this one used to keep only
    # the single disambiguation language, so approval re-queried the LLM for
    # translations already paid for -- and could get a different answer than
    # the reviewer approved.
    staged_translations = {
        lang_code: value
        for lang_code, value in by_lang_code.items()
        if lang_code in TRANSLATION_LANGUAGES and value
    }
    raw_examples = sense.get("examples")
    staged_examples = (
        raw_examples[:MAX_EXAMPLES_PER_SENSE] if isinstance(raw_examples, list) else []
    )

    pending = create_pending_import(
        session,
        english_word=word,
        definition=definition_text,
        disambiguation_translation=disambiguation or definition_text,
        disambiguation_language=REVIEW_DISAMBIGUATION_LANGUAGE,
        pos_type=pos_type,
        # Only a real subtype is worth recording. A POS with no catch-all (see
        # _NO_CATCH_ALL_POS_TYPES) reaches here holding the LLM's unusable
        # answer, and storing it would put a value in the queue that no GUID
        # prefix accepts; None correctly says "the reviewer picks".
        pos_subtype=(
            pos_subtype if pos_subtype in SUBTYPE_GUID_PREFIXES.get(pos_type, {}) else None
        ),
        source=source,
        frequency_rank=frequency_rank,
        sense_prominence=sense.get("sense_prominence"),
        # Only set when it differs: NULL says english_word is already the word
        # that was asked about, which is true of every non-divergent row.
        queried_word=(
            queried_word if queried_word and queried_word.casefold() != word.casefold() else None
        ),
        notes=f"add_word: {reason}",
        translations=staged_translations,
        example_sentences=staged_examples,
    )
    # Logged in the same transaction as the staging write, so a rollback cannot
    # leave an entry claiming a term was queued when it was not. Without this a
    # staged sense was invisible in the log: only the lemma an approval later
    # minted showed up, with no record of when the term was queued or by which
    # run, and a sense that was queued and never approved left no trace at all.
    log_entity_operation(
        session,
        source=source,
        operation_type=PENDING_IMPORT_CREATE,
        fact={
            "pending_import_id": pending.id,
            "english_word": word,
            "definition": definition_text,
            "pos_type": pos_type,
            "pos_subtype": pending.pos_subtype,
            "target_kind": pending.target_kind,
            "reason": reason,
            "frequency_rank": frequency_rank,
        },
    )
    session.commit()
    return True


def _validate_pos(pos_type: str, pos_subtype: Optional[str]) -> Optional[str]:
    """Return an error string if pos_type/pos_subtype are not a valid GUID pair.

    ``guid_prefixes`` is the binding constraint: a lemma needs a GUID, and
    ``storage.utils.enums`` lists pos_types ("modal", "auxiliary") that have no
    GUID prefix at all, and spells the catch-all subtype differently.
    """
    if pos_type not in SUBTYPE_GUID_PREFIXES:
        return f"pos_type {pos_type!r} has no GUID prefix; not a lemma pos_type"
    if pos_subtype is None:
        return f"pos_type {pos_type!r} requires a subtype"
    if pos_subtype not in SUBTYPE_GUID_PREFIXES[pos_type]:
        return f"invalid pos_subtype {pos_subtype!r} for {pos_type!r}"
    return None


def _prominence_rank(sense: Dict[str, Any]) -> int:
    """Ordinal of a sense's prominence (0 = very_common); unrated counts as common."""
    order = {value: index for index, value in enumerate(SENSE_PROMINENCE_ORDER)}
    default = order[SENSE_PROMINENCE_COMMON]
    return order.get(sense.get("sense_prominence", ""), default)


def _extend_for_prominence_ties(
    selected: List[Dict[str, Any]], definitions_list: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Re-include senses the ``max_senses`` ceiling split off mid-prominence-tier.

    ``max_senses`` is a soft target, not a hard cut. When the ceiling lands
    *between* prominence tiers -- two very_common senses with a max of two, the
    rest merely common -- that cut is right: keep the two, drop the commons.
    But when it lands *inside* a tier -- one very_common plus four common with a
    max of three -- cutting arbitrarily keeps three of the four equally-common
    senses and drops one for no reason but list position. In that case keep the
    whole tied tier.

    Only same-prominence senses are pulled back in, and only at the boundary
    tier of what ``select_senses_to_add`` already kept, so this never reaches
    down into ``uncommon``/``rare``: those stay dropped.

    A tier wider than ``_MAX_TIED_SENSES`` is not a tie but a failure to
    discriminate, so every sense in it is marked for review instead: keeping the
    tier whole would import the lot, and cutting it would pick by list position.
    Senses above the boundary tier are unaffected and still import normally.

    Returns the (possibly extended) selection, most-prominent first.
    """
    if not selected:
        return selected

    boundary_rank = _prominence_rank(selected[-1])
    # Only extend within common-or-better tiers. If the boundary sense is only
    # there because min_senses forced an uncommon/rare one in, do not drag its
    # equally-marginal siblings along.
    if boundary_rank > _prominence_rank({"sense_prominence": SENSE_PROMINENCE_COMMON}):
        return selected

    kept_ids = {id(sense) for sense in selected}
    extras = [
        sense
        for sense in definitions_list
        if id(sense) not in kept_ids and _prominence_rank(sense) == boundary_rank
    ]
    extended = selected + extras

    tied = [sense for sense in extended if _prominence_rank(sense) == boundary_rank]
    if len(tied) > _MAX_TIED_SENSES:
        prominence = tied[0].get("sense_prominence") or SENSE_PROMINENCE_COMMON
        for sense in tied:
            sense[_REVIEW_REASON_KEY] = (
                f"{len(tied)} senses tied at {prominence}; needs review before import"
            )
    return extended


def _query_senses(
    client: LinguisticClient, word: str, pos_type: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Ask the LLM for every sense of the word. One LLM call.

    Split from :func:`_select_senses` because selection is frequency-sized and
    the frequency lookup is POS-directed -- so the POS has to come back from
    this call before the rank can be looked up. Nothing about the call itself
    depends on the rank.

    With ``pos_type`` the prompt asks for that part of speech only, and any
    sense of another part of speech that comes back anyway is dropped: the
    model treats the request as a preference, and a stray noun sense of "place"
    would otherwise be written beside the noun already stored.

    The senses come back without a subtype; :func:`_query_subtypes` asks for
    it once selection has settled which senses survive.
    """
    definitions_list, success = client.query_definitions(word, pos_type=pos_type, ask_subtype=False)
    if not success or not definitions_list:
        return []
    return keep_pos(definitions_list, pos_type)


def _query_subtypes(client: LinguisticClient, plan: "SensePlan") -> Optional[str]:
    """Fill in each selected sense's ``pos_subtype``, one LLM call per sense.

    The senses call can only list every part of speech's subtypes as bare
    names, and from the names alone the model often filed a sense under the
    wrong subtype or the catch-all. This call shows the one part of speech's
    subtypes with their descriptions and examples. The catch-all stays on
    offer: a sense that takes it goes to the pending queue as before.

    Only selected senses pay for it, and only those with a real choice; see
    :func:`subtype_sense_indexes`.

    Returns:
        An error message if a call failed, else None. Every call is made before
        anything is written, so a failure leaves nothing half-added.
    """
    for index in subtype_sense_indexes(plan):
        sense = plan.senses[index]
        pos_type = (sense.get("pos") or "").lower()
        definition_text = str(sense.get("definition") or "").strip()
        subtype, success = client.query_sense_subtype(plan.word, definition_text, pos_type)
        if not success:
            return f"subtype call failed for sense {definition_text[:60]!r}"
        sense["pos_subtype"] = subtype
    return None


def _pos_already_present(session: Session, word: str, pos_type: str) -> bool:
    """The existence guard for an add restricted to one part of speech.

    ``word_exists_in_english`` cannot serve here: it answers whether the word
    is present in *any* form, and that is exactly what blocks the verb "place"
    behind the noun, and the verb "found" behind the past tense of "find".
    Only a sense of the same part of speech, or an exclusion, means there is
    nothing to add.
    """
    if any(lemma.pos_type == pos_type for lemma in get_english_senses(session, word)):
        return True
    excluded = (
        session.query(WordExclusion.id)
        .filter(
            WordExclusion.language_code == "en",
            func.lower(WordExclusion.excluded_word) == word.strip().lower(),
        )
        .first()
    )
    return excluded is not None


def _leading_pos_type(definitions_list: List[Dict[str, Any]]) -> str:
    """POS of the most prominent sense, used to direct the frequency lookup.

    ``query_definitions`` returns senses prominence-ordered, and
    ``_apply_pos_sense_cap`` already treats the first sense's POS as the word's
    POS -- mixed-POS answers are the LLM guessing. Same assumption here.
    """
    if not definitions_list:
        return ""
    return (definitions_list[0].get("pos") or "").lower()


def _select_senses(
    definitions_list: List[Dict[str, Any]], frequency_rank: Optional[int]
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Keep the senses worth adding from an already-fetched definitions list.

    Selection is frequency-sized (``_sense_bounds``), extended to include senses
    tied in prominence at the ceiling (``_extend_for_prominence_ties``), then
    capped for closed-class parts of speech (``_apply_pos_sense_cap``), then
    collapsed where the LLM over-split into translation-identical senses
    (``_drop_translation_duplicates``).

    Returns:
        (selected senses, human-readable descriptions of the senses dropped)
    """
    if not definitions_list:
        return [], []

    min_senses, max_senses = _sense_bounds(frequency_rank)
    selected = select_senses_to_add(definitions_list, max_senses=max_senses, min_senses=min_senses)
    selected = _extend_for_prominence_ties(selected, definitions_list)
    kept_ids = {id(sense) for sense in selected}
    dropped = [
        f"{(sense.get('definition') or '')[:40]} ({sense.get('sense_prominence', 'unrated')})"
        for sense in definitions_list
        if id(sense) not in kept_ids
    ]

    capped, cap_dropped = _apply_pos_sense_cap(selected)
    deduped, collapsed = _drop_translation_duplicates(capped)
    return [dict(sense) for sense in deduped], dropped + cap_dropped + collapsed


def _missing_sense_translations(sense: Dict[str, Any]) -> List[str]:
    """Return required target languages with no non-empty translation."""
    by_lang_code = convert_llm_response_to_lang_codes(sense)
    return [
        lang_code
        for lang_code in TRANSLATION_LANGUAGES
        if not (by_lang_code.get(lang_code) or "").strip()
    ]


@dataclass
class SensePlan:
    """The senses add_word chose for one word, before subtypes and writes.

    The pipeline's state between its LLM calls.  :func:`add_word` builds it in
    one process; the batch job (``workqueue.handlers.words.add_word``) carries
    it between stages through :meth:`to_state` / :meth:`from_state`, which is
    why every field is plain JSON.
    """

    word: str
    senses: List[Dict[str, Any]]
    dropped: List[str]
    frequency_rank: Optional[int]
    frequency_rank_source: Optional[str]
    best_corpus_rank: Optional[int]

    def to_state(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_state(cls, data: Dict[str, Any]) -> "SensePlan":
        return cls(**data)


def check_word_absent(session: Session, word: str, pos_type: Optional[str]) -> Optional[str]:
    """The existence guard: why the word should not be added, or None.

    Returns an :class:`AddWordResult` status (``error`` or ``already_exists``)
    when the add should stop before any LLM call.
    """
    if not word:
        return "error"
    if pos_type is not None:
        if pos_type not in MAJOR_POS_TYPES:
            return "error"
        if _pos_already_present(session, word, pos_type):
            return "already_exists"
    elif word_exists_in_english(session, word, include_exclusions=True):
        # include_exclusions=True because this gates an import -- a word
        # rejected once should not be re-added.
        return "already_exists"
    return None


def keep_pos(
    definitions_list: List[Dict[str, Any]], pos_type: Optional[str]
) -> List[Dict[str, Any]]:
    """Drop senses of another part of speech when the add asked for one.

    The model treats ``pos_type`` as a preference; see :func:`_query_senses`.
    """
    if pos_type is None:
        return list(definitions_list)
    return [sense for sense in definitions_list if (sense.get("pos") or "").lower() == pos_type]


def plan_senses(
    session: Session,
    word: str,
    definitions_list: List[Dict[str, Any]],
    pos_type: Optional[str] = None,
) -> SensePlan:
    """Look up the word's frequency and select the senses to add.

    The step between the senses call and the subtype calls: the lookup needs
    the POS the senses call returned, and selection is sized by the rank.
    """
    frequency_rank, rank_source, corpus_info = _lookup_frequency(
        session, word, pos_type or _leading_pos_type(definitions_list)
    )
    best_corpus_rank = min((c["rank"] for c in corpus_info if c["rank"] is not None), default=None)
    senses, dropped = _select_senses(definitions_list, frequency_rank)
    return SensePlan(
        word=word,
        senses=senses,
        dropped=dropped,
        frequency_rank=frequency_rank,
        frequency_rank_source=rank_source,
        best_corpus_rank=best_corpus_rank,
    )


def subtype_sense_indexes(plan: SensePlan) -> List[int]:
    """The senses that need a subtype call; every other sense gets its POS now.

    A closed class gets its part of speech, which :func:`_normalize_subtype`
    turns into its only subtype, ``<pos>_other``.  Only a sense of a
    :data:`SUBTYPED_POS_TYPES` part of speech with a definition has a choice
    worth a call.
    """
    indexes: List[int] = []
    for index, sense in enumerate(plan.senses):
        pos_type = (sense.get("pos") or "").lower()
        definition_text = str(sense.get("definition") or "").strip()
        if pos_type in SUBTYPED_POS_TYPES and definition_text:
            indexes.append(index)
        else:
            sense["pos_subtype"] = pos_type
    return indexes


def subtype_call(word: str, sense: Dict[str, Any]) -> LLMCall:
    """The subtype call for one sense, as :func:`_query_subtypes` makes it live."""
    context, prompt, schema = build_subtype_prompt(
        word, str(sense.get("definition") or "").strip(), (sense.get("pos") or "").lower()
    )
    return LLMCall(prompt=prompt, schema=schema, context=context)


def add_word(
    session: Session,
    word: str,
    *,
    config: DataSourceConfig,
    model: Optional[str] = None,
    source: str = "add_word",
    difficulty_level: int = DIFFICULTY_LEVEL,
    pos_type: Optional[str] = None,
) -> AddWordResult:
    """Add a single English word to the database, from just the word.

    Runs the full pipeline: existence guard, one LLM call for the word's senses,
    a POS-directed frequency lookup, frequency-sized and closed-class-capped
    sense selection, translation-duplicate collapse, one subtype call per
    surviving open-class sense, then one lemma per surviving sense with a
    minted GUID and the translations the definitions call returned.

    Note the order: the frequency lookup follows the LLM call rather than
    preceding it, because knowing which inflections to search the corpora for
    requires knowing the word's POS. A word the LLM cannot define therefore
    returns with ``frequency_rank`` unset -- there was no POS to look it up
    with, and nothing left to size.

    The word is committed per sense on success (a multi-sense word is a series
    of small writes, not one all-or-nothing transaction), matching how the
    batch importer behaves.

    There is deliberately no preview mode. Showing what would be written
    requires the LLM call, and that call is non-deterministic, so a preview does
    not predict what a subsequent committing run produces -- it costs money to
    show a result that will not reproduce.

    Args:
        session: Database session.
        word: English word to add.
        config: Data source configuration for the ``LinguisticClient``.
        model: LLM model override; falls back to ``config.model``.
        source: Operation-log source tag.
        difficulty_level: Level to create every lemma at. Defaults to
            :data:`DIFFICULTY_LEVEL` (-1, unset), which is what the Barsukas UI
            wants: a human adding a word has not decided its level yet. A
            curated import that already knows the level passes it here so the
            lemma is never written at -1.
        pos_type: Add only this part of speech's senses (one of
            ``MAJOR_POS_TYPES``). For a word whose other part of speech is
            already stored: the verb "place" beside the noun. The existence
            guard then asks only whether a sense of this POS is present, so the
            noun no longer stops the add.

    Returns:
        An :class:`AddWordResult` describing what was created.
    """
    normalized = word.strip()
    if not normalized:
        return AddWordResult(word=word, status="error", error="word must be non-empty")

    if pos_type is not None and pos_type not in MAJOR_POS_TYPES:
        return AddWordResult(
            word=normalized,
            status="error",
            error=f"pos_type must be one of {sorted(MAJOR_POS_TYPES)!r}, not {pos_type!r}",
        )

    # Existence guard: lemmas, disambiguated lemmas, en derivative forms and
    # alternate spellings.
    if check_word_absent(session, normalized, pos_type) is not None:
        return AddWordResult(word=normalized, status="already_exists")

    client_config = config.with_model(model) if model else config
    client = LinguisticClient(config=client_config)

    # The definitions call comes first because the frequency lookup needs the
    # word's POS to know which inflections to look for, and only the LLM knows
    # the POS. Sense *selection* then consumes the rank, so the order is
    # definitions -> POS -> rank -> selection.
    definitions_list = _query_senses(client, normalized, pos_type)
    if not definitions_list:
        return AddWordResult(word=normalized, status="no_definitions")

    plan = plan_senses(session, normalized, definitions_list, pos_type)
    if not plan.senses:
        return plan_result(plan, "no_definitions")

    # Before validation, which routes catch-all senses to review by subtype.
    subtype_error = _query_subtypes(client, plan)
    if subtype_error is not None:
        return plan_result(plan, "error", error=subtype_error)

    return write_senses(
        session,
        plan,
        source=source,
        model=client_config.model,
        difficulty_level=difficulty_level,
    )


def _run_lemma_write_retrying(session: Session, write: Any) -> Any:
    """:func:`run_lemma_write`, retried once if another process took the GUID.

    The GUID mutex covers every thread of one process (Barsukas's requests,
    task worker and batch poller), not a second process -- a CLI completing a
    batch while Barsukas adds a word.  There the UNIQUE guid column turns the
    race into an IntegrityError; ``run_lemma_write`` has rolled back, so the
    retry reads the highest GUID afresh and mints the next one.
    """
    try:
        return run_lemma_write(session, write)
    except IntegrityError as exc:
        if "guid" not in str(exc.orig).lower():
            raise
        logger.warning("Lemma GUID taken by another process; retrying once: %s", exc.orig)
        return run_lemma_write(session, write)


def plan_result(plan: SensePlan, status: str, error: Optional[str] = None) -> AddWordResult:
    """An :class:`AddWordResult` for a plan that stopped before any write."""
    return AddWordResult(
        word=plan.word,
        status=status,
        frequency_rank=plan.frequency_rank,
        frequency_rank_source=plan.frequency_rank_source,
        dropped_senses=list(plan.dropped),
        error=error,
    )


def write_senses(
    session: Session,
    plan: SensePlan,
    *,
    source: str,
    model: Optional[str],
    difficulty_level: int = DIFFICULTY_LEVEL,
) -> AddWordResult:
    """Validate a plan whose senses all have a subtype, then write it.

    The last step of :func:`add_word`, and the whole of the batch job's final
    apply: one lemma per sense, committed per sense through
    :func:`run_lemma_write`, or a pending-import row for a sense bound for
    review.  No LLM call.

    Args:
        session: Database session.
        plan: Every sense must carry ``pos_subtype`` by now.
        source: Operation-log source tag.
        model: The model that answered, for attribution.
        difficulty_level: Level to create every lemma at.
    """
    normalized = plan.word
    senses = plan.senses
    dropped = list(plan.dropped)
    frequency_rank = plan.frequency_rank
    rank_source = plan.frequency_rank_source
    best_corpus_rank = plan.best_corpus_rank
    client_model = model

    # Validate the whole selected batch before committing its first sense. The
    # structured schema requires these fields, but an LLM can still satisfy a
    # string field with an empty string. Partial translations would make the
    # word look imported while leaving a storage dialect silently blank.
    for sense in senses:
        pos_type = (sense.get("pos") or "").lower()
        pos_subtype = _normalize_subtype(pos_type, sense.get("pos_subtype"))
        if (
            pos_subtype is not None
            and _review_reason(sense, pos_type, pos_subtype, normalized) is not None
        ):
            continue
        missing_languages = _missing_sense_translations(sense)
        if missing_languages:
            definition_text = str(sense.get("definition") or "")
            return AddWordResult(
                word=normalized,
                status="error",
                frequency_rank=frequency_rank,
                frequency_rank_source=rank_source,
                dropped_senses=dropped,
                error=(
                    f"LLM omitted required translations {missing_languages!r} "
                    f"for sense {definition_text[:60]!r}"
                ),
            )

    result = AddWordResult(
        word=normalized,
        status="created",
        frequency_rank=frequency_rank,
        frequency_rank_source=rank_source,
        dropped_senses=dropped,
    )

    try:
        for sense in senses:
            pos_type = (sense.get("pos") or "").lower()
            pos_subtype = _normalize_subtype(pos_type, sense.get("pos_subtype"))
            definition_text = sense.get("definition") or ""
            prominence = sense.get("sense_prominence") or SENSE_PROMINENCE_COMMON

            if not definition_text:
                logger.warning("Skipping empty definition for %r", normalized)
                continue

            # Review routing comes before validation: a sense bound for the
            # queue does not need a GUID-able subtype, and a POS with no
            # catch-all (numeral) reaches here holding a subtype _validate_pos
            # would reject. Erroring there would fail the whole word over a
            # sense we were going to hand to a human anyway.
            review_reason = (
                _review_reason(sense, pos_type, pos_subtype, normalized)
                if pos_subtype is not None
                else None
            )

            if review_reason is None:
                pos_error = _validate_pos(pos_type, pos_subtype)
                if pos_error is not None:
                    session.rollback()
                    return AddWordResult(
                        word=normalized,
                        status="error",
                        frequency_rank=frequency_rank,
                        frequency_rank_source=rank_source,
                        senses=result.senses,
                        dropped_senses=dropped,
                        error=f"LLM gave {pos_error}",
                    )
                assert pos_subtype is not None  # _validate_pos rejects None
            else:
                # Bound for the queue, so the subtype was never validated; only
                # a real one is worth recording on the pending row.
                assert pos_subtype is not None  # _review_reason is None when it is

            # A catch-all subtype on an open-class word is usually the LLM
            # failing to place the sense. Queue it for review rather than
            # minting a GUID that a human would have to undo.
            if review_reason is not None:
                # Queue a divergent sense under the term that names it, so the
                # entry reads "add stand-in" and dedups against an existing
                # stand-in lemma. Queuing it under the queried word would file a
                # second "double" behind the one already there.
                staged = _stage_for_review(
                    session,
                    divergent_english_term(sense, normalized) or normalized,
                    sense,
                    pos_type=pos_type,
                    pos_subtype=pos_subtype,
                    definition_text=definition_text,
                    frequency_rank=frequency_rank,
                    source=source,
                    reason=review_reason,
                    queried_word=normalized,
                )
                if staged:
                    result.pending_senses.append(
                        SenseResult(
                            guid="",
                            pos_type=pos_type,
                            pos_subtype=pos_subtype,
                            definition_text=definition_text,
                            sense_prominence=prominence,
                            translations={
                                code: value
                                for code, value in convert_llm_response_to_lang_codes(sense).items()
                                if code in TRANSLATION_LANGUAGES and value
                            },
                        )
                    )
                else:
                    dropped.append(f"{definition_text[:40]} (already in the pending queue)")
                continue

            # Commit per sense: a multi-sense word is a series of small writes,
            # so a failure on a later sense does not discard the earlier ones.
            try:
                new_lemma, stored_translations = _run_lemma_write_retrying(
                    session,
                    functools.partial(
                        create_sense_lemma,
                        session,
                        normalized,
                        sense,
                        pos_type=pos_type,
                        pos_subtype=pos_subtype,
                        definition_text=definition_text,
                        sense_prominence=prominence,
                        difficulty_level=difficulty_level,
                        source=source,
                        model=client_model,
                        # _lookup_frequency already resolved the POS-directed
                        # lookup, so this is a store, not a second search.
                        frequency_rank=frequency_rank,
                        best_corpus_rank=best_corpus_rank,
                    ),
                )
            except ValueError as exc:
                session.rollback()
                return AddWordResult(
                    word=normalized,
                    status="error",
                    frequency_rank=frequency_rank,
                    frequency_rank_source=rank_source,
                    senses=result.senses,
                    dropped_senses=dropped,
                    error=f"GUID generation: {exc}",
                )

            sense_result = SenseResult(
                guid=new_lemma.guid or "",
                pos_type=pos_type,
                pos_subtype=pos_subtype,
                definition_text=definition_text,
                sense_prominence=prominence,
                translations=stored_translations,
            )
            result.senses.append(sense_result)
    except Exception:
        session.rollback()
        raise

    if not result.senses:
        # Distinguish "the LLM gave us nothing usable" from "everything it gave
        # us is waiting on a human": the second is a queue to work through, not
        # a dead end.
        result.status = "pending_review" if result.pending_senses else "no_definitions"
    return result
