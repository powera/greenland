#!/usr/bin/env python3
"""Jonvabalis agent: review pending imports whose proposed head word is new.

``api.lemmas.add_word`` answers "what does this word mean" by creating the senses
it is confident about and queueing the rest.  A queued row names a *different*
English head word than the one that was asked about -- the word "world" was
queried and the row proposes "realm" -- and its ``notes`` field states the
question a reviewer has to answer: is that head word the right lemma for this
sense, is the queried word a variant of it, or are both separate lemmas?

Nothing answers that today, and the queue holds a few thousand rows.  This agent
reviews the tractable slice of it: rows whose proposed ``english_word`` does not
yet exist as a lemma of the row's part of speech (the verb "pack" while only the
noun exists), so the decision is "add this sense or don't" rather than a merge
into an existing paradigm.

The queried word usually *does* exist, and that is the trap.  A row proposing a
new head word can still duplicate a sense the queried word already carries --
"world" was queried, two ``world`` lemmas were created in the same operation,
and one queued row restates one of them under a new name.  So every existing
lemma for the queried word is put in front of the model, with its subtype and
definition, and the first thing it is asked is whether this row is already
covered.

What the model decides, in order (an early answer ends the row):

1. ``duplicate`` -- an existing sense of the queried word, or of the proposed
   word when it was asked about by id, already covers this.
2. ``distinct`` -- a real sense the database lacks, which then needs a head
   word, a subtype and, where the head word has other senses, a disambiguation.
3. ``unsure`` -- anything it cannot place, including rows whose answer depends
   on the unsettled question of when two everyday words for one concept are
   variants rather than separate lemmas (grandpa/grandfather, couch/sofa; see
   ``storage.models.variant_form``).

Choosing the head word is the heart of a ``distinct`` verdict, and it is two
separate questions.  Which word does a learner learn for this meaning -- the
queried word ("the world of finance"), the proposed word ("realm"), or a set
phrase containing one of them ("bail bond", which is never just "bond")?  And
if that word has other senses, what short tag tells them apart?  The tag is
often a synonym ("world" / "realm", as "fat" / "overweight" already is), but it
is only a label and says nothing about whether the synonym is a lemma.  To keep
the first question honest the model writes a definition and one natural sample
sentence first, and must choose the head word that sentence actually uses.
That sentence becomes the lemma's example; the queued examples are kept only
where they contain the chosen head word.  The proposed word is often only a
near-synonym ("representative" for a brand ambassador), so the model is asked
whether the queried word itself carries the meaning before moving it.

A row whose queried word is not a lemma at all is reviewed like any other.
add_word has already run for that word and queued every sense it found --
"gather" glossed as "accumulate", "draw together", ... -- so nothing else will
add it.  Each sense is filed under the queried word or the proposed one by the
same head-word questions, and the first one filed under the queried word
becomes its first lemma.

The review prompt does not ask for a level.  Placing one sense among
thousands of lemmas needs the whole level band in view, which a single-row
prompt cannot show, and every row in a queued group inherits the *word's*
frequency rank, which is wrong for a minor sense.  The lemma is stored at
``PARKING_LEVEL``, an otherwise empty level above the topic band; a sequential
run then makes a second call, ``quality.level_placement``, which shows the model
every level title and a data-driven shortlist and moves the lemma there.  An
answer of "none fit", or a failed call, leaves it parked.  ``--park-levels``
skips that call, and batched runs (below) always park, since their verdicts
are applied by the poller, which should not make model calls of its own.

Acting on a decision goes through the same approval path the Barsukas review
page uses -- ``words.pending_imports.approve_pending_import`` creates the lemma
and clears the row, ``reject_pending_import`` clears it -- so an agent-cleared
row settles exactly as a hand-cleared one does.  A rejection records no word
exclusion, since only the sense was a duplicate, not the word.
A duplicate's proposed word is still a token that should belong somewhere, so
the model also says how it relates to the sense: an ``equivalent`` ("allocate"
queued from "distribute") is recorded on that lemma as an ``equivalent``
variant, while a word whose main meaning is elsewhere ("humanity" from
"world") or a mere paraphrase ("protective measure") is not -- a variant would
make add_word treat the word as known.  The same holds for a ``distinct``
verdict filed under another head word: the queried word, when it is still a
name for the sense ("exponent" for "advocate"), is recorded as an equivalent of
the new lemma.  The head word may also be a third word ("place value" for a
digit's position, queued as "numerical place"); if that word is already a
lemma the model was never shown its senses, so the row stays queued.
A sense that shares its head word, POS and subtype with an existing lemma is
created beside it: approval's own duplicate check compares only those three,
and the model has just compared the meanings.
A ``distinct`` verdict approves, a ``duplicate`` verdict rejects, and ``unsure``
is left in the queue for a human, as is any verdict below ``MIN_CONFIDENCE``.

An approval carries the model's answer through: its head word, definition,
subtype, translations and sample sentence are written onto the pending row
before approval reads it, and its disambiguation is passed to approval for the
new lemma.  The subtype is chosen from the POS's full subtype list, and a row
whose subtype is still an open-class catch-all (``noun_other``) is left queued,
as ``add_word`` does.  Translations are asked for on every row, since a changed
head word needs new ones and older rows were staged with none; a row missing
any of them is left queued.

Two kinds of row are not headword questions and are handled apart:

* A *spacing variant* -- the queried and proposed words differ only by hyphens
  or spaces ("high-school" -> "high school") -- is one word written two ways.
  The model reviews it as usual, told to choose the standard spelling, and the
  other spelling is recorded as a ``spelling`` variant of the lemma the verdict
  lands on -- the new lemma, or the existing one it duplicates.  There is no
  shortcut past the model even when one spelling is already a lemma: add_word
  queues one row per sense, so "non-linear" arrives as a mathematical and a
  sequence sense, and only the model can tell whether the second is the
  first.  These rows are reviewed even when neither spelling is a
  lemma yet, since the word itself is what was asked about.
* A *subtype-review* row was queued by add_word only because its subtype was a
  catch-all ("noun_other needs subtype review").  Its head word is not in
  question; the model checks it against the word's existing senses and picks a
  subtype.  These are reviewed even when the word is already a lemma, and
  ``--only subtype-review`` runs them as their own pass.

``--only spacing-variants`` likewise runs just the spacing variants.

``--dry-run`` prints the rows a run would review and makes no LLM calls.
``--pos`` narrows any run to one part of speech.

``--batch`` sends the reviews as OpenAI batches instead (``JONVABALIS_JOB`` in
``workqueue.handlers.jonvabalis``); the Barsukas batch poller applies each
verdict through the same :meth:`JonvabalisAgent.apply_decision` when its batch
completes.  Every prompt of a batch is built before any verdict is applied, so
two rows can each judge a head word new -- "ancestry" queued from both
"heritage" and "descent" -- where a sequential run would have shown the second
row the lemma the first created.  The lemma ids a prompt showed travel with
the row, and a ``distinct`` verdict whose head word has since gained a lemma
of the row's POS is left queued for the next run to review with it in view.

Usage::

    GREENLAND_TEST_MODE=1 PYTHONPATH=src python src/agents/jonvabalis.py --dry-run
    PYTHONPATH=src python src/agents/jonvabalis.py --limit 10 --output review.json
    PYTHONPATH=src python src/agents/jonvabalis.py --pending-id 2924 --pending-id 2925
"""

import argparse
import functools
import json
import logging
import re
import sys
from pathlib import Path
from typing import Any, Collection, Dict, List, Optional, Sequence, Set, Tuple

if str(Path(__file__).parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import func
from sqlalchemy.orm import Session

from agents.common.common_args import (
    add_backend_args,
    add_common_args,
    get_data_source_config,
)
import constants
from clients.unified_client import UnifiedLLMClient
from storage.backend.config import DataSourceConfig
from storage.crud.pending_import_senses import (
    read_pending_import_example_sentences,
    read_pending_import_translations,
    serialize_example_sentences,
    serialize_translations,
)
from storage.crud.lemma import update_lemma
from storage.crud.operation_log import log_entity_operation
from storage.backend import create_session as create_backend_session
from storage.models.guid_prefixes import classifiable_subtypes, render_subtype_list
from storage.models.imports import PendingImport
from storage.models.schema import Lemma
from langtools.en.conjugation import IRREGULAR_CONJUGATIONS, expand_verb_forms
from langtools.en.utils import candidate_base_forms
from storage.models.variant_form import VARIANT_KIND_EQUIVALENT, VARIANT_KIND_SPELLING
from storage.translation_helpers import LANG_CODE_TO_LLM_FIELD, convert_llm_response_to_lang_codes
from words.linguistic_constants import MAJOR_POS_TYPES
from words.lemma_creation import TRANSLATION_LANGUAGES
from quality.level_placement import LevelPlacer, PlacementSuggestion, load_profiles
from words.pending_imports.approval import approve_pending_import, reject_pending_import
from words.synonyms import store_spelling_variants

LOGGER = logging.getLogger(__name__)

# Ten rows is the default batch: enough to see whether the judgements are sound,
# small enough to read every one by hand before trusting the next run.
DEFAULT_LIMIT = 10

# Below this the verdict is reported but not acted on; the row stays queued.
MIN_CONFIDENCE = 0.8

VERDICT_DUPLICATE = "duplicate"
VERDICT_DISTINCT = "distinct"
VERDICT_UNSURE = "unsure"

# How a duplicate row's proposed word relates to the sense it duplicates, or a
# distinct row's queried word to the new sense when the head word is another
# word.  Only an equivalent is recorded on the lemma: a variant also makes
# add_word treat the word as known, which is right for "allocate" (distribute)
# and "exponent" (advocate), and wrong for "humanity" (world), whose main
# meaning needs a lemma of its own.
RELATION_EQUIVALENT = "equivalent"
RELATION_OWN_WORD = "own_word"
RELATION_PARAPHRASE = "paraphrase"

# add_word's note on a row queued only for its catch-all subtype reads
# "add_word: noun_other needs subtype review before import".
SUBTYPE_REVIEW_NOTE = "needs subtype review"

SOURCE = "jonvabalis"
# Operation-log source of the level move made after approval.
PLACEMENT_SOURCE = "jonvabalis/level-placement"

# Where a new sense is stored until its level is assessed: nothing else sits
# above the 1000-1299 topic band, so the senses parked here are easy to find
# and rebalance lower later.
PARKING_LEVEL = constants.STAGING_DIFFICULTY_LEVEL

# Operation-log type of the entry recording where a lemma's queued row came
# from; see review_fact.
REVIEW_OPERATION = "pending_import_review"

# Values of --only, each narrowing the scan to one kind of row.
ONLY_SUBTYPE_REVIEW = "subtype-review"
ONLY_SPACING_VARIANTS = "spacing-variants"
ONLY_KINDS = (ONLY_SUBTYPE_REVIEW, ONLY_SPACING_VARIANTS)

RESPONSE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "verdict": {
            "type": "string",
            "enum": [VERDICT_DUPLICATE, VERDICT_DISTINCT, VERDICT_UNSURE],
        },
        "reasoning": {
            "type": "string",
            "description": "One or two sentences justifying the verdict.",
        },
        "duplicate_of_lemma_id": {
            "type": ["integer", "null"],
            "description": (
                "When the verdict is duplicate, the id of the existing lemma that "
                "already covers this sense. Null otherwise."
            ),
        },
        "proposed_word_relation": {
            "type": ["string", "null"],
            "enum": [RELATION_EQUIVALENT, RELATION_OWN_WORD, RELATION_PARAPHRASE, None],
            "description": (
                "When the verdict is duplicate, how the proposed head word relates to "
                "the sense it duplicates. Null otherwise."
            ),
        },
        "queried_word_relation": {
            "type": ["string", "null"],
            "enum": [RELATION_EQUIVALENT, RELATION_OWN_WORD, None],
            "description": (
                "When the verdict is distinct and head_word is not the queried word or a "
                "form of it, whether the queried word is another name for this sense. "
                "Null otherwise."
            ),
        },
        "definition": {
            "type": ["string", "null"],
            "description": (
                "When the verdict is distinct, a one-sentence definition of this "
                "sense. Null otherwise."
            ),
        },
        "sample_sentence": {
            "type": ["string", "null"],
            "description": (
                "When the verdict is distinct, one natural English sentence using "
                "this sense. It must contain head_word. Null otherwise."
            ),
        },
        "head_word": {
            "type": ["string", "null"],
            "description": (
                "When the verdict is distinct, the word or set phrase sample_sentence "
                "uses for this sense: usually the queried word, the proposed word, or a "
                "set phrase containing one of them. Never parenthesised. Null otherwise."
            ),
        },
        "disambiguation": {
            "type": ["string", "null"],
            "description": (
                "Short tag telling this sense apart from others with the same head "
                "word, e.g. 'area of activity' or a synonym such as 'realm'. "
                "Required when the head word already has a sense of the same part of "
                "speech; null otherwise."
            ),
        },
        "pos_subtype": {
            "type": ["string", "null"],
            "description": (
                "When the verdict is distinct, the subtype for this sense, chosen from "
                "the listed subtypes. Never 'other' when a listed subtype fits."
            ),
        },
        "translations": {
            # Not nullable as a whole: OpenAI's strict mode rejects a nullable
            # object. Each field is nullable instead.
            "type": "object",
            "description": (
                "When the verdict is distinct, the head word in this sense translated "
                "into each language. Every field null otherwise."
            ),
            "properties": {
                LANG_CODE_TO_LLM_FIELD[lang_code]: {"type": ["string", "null"]}
                for lang_code in TRANSLATION_LANGUAGES
            },
            "required": [LANG_CODE_TO_LLM_FIELD[lang_code] for lang_code in TRANSLATION_LANGUAGES],
            "additionalProperties": False,
        },
        "confidence": {
            "type": "number",
            "description": "Confidence in the verdict, from 0 to 1.",
        },
    },
    "required": ["verdict", "reasoning", "confidence"],
    "additionalProperties": False,
}


def uses_head_word(sentence: str, head_word: str) -> bool:
    """Whether ``sentence`` uses ``head_word`` or one of its inflections.

    A prefix match at a word boundary, so "continued" counts for "continue" and
    "worlds" for "world".  A single-word head word also matches a word whose
    regular base form it is ("aging" for "age", "emptied" for "empty") and an
    irregular verb form from the conjugation table ("knelt" for "kneel").  An
    irregular form missing from that table still fails; a miss only leaves a
    row queued.
    """
    lowered_head = head_word.lower()
    lowered_sentence = sentence.lower()
    pattern = rf"\b{re.escape(lowered_head)}\w*\b"
    if re.search(pattern, lowered_sentence) is not None:
        return True
    if " " in lowered_head:
        return False
    irregular_forms = set(IRREGULAR_CONJUGATIONS.get(lowered_head, {}).values())
    for token in re.findall(r"[a-z]+", lowered_sentence):
        if token in irregular_forms or lowered_head in candidate_base_forms(token):
            return True
    return False


def head_word_problem(head_word: Any, sample_sentence: Any) -> Optional[str]:
    """Why a ``distinct`` verdict's head word cannot be used, or None if it can.

    The head word need not share a word with the queried or proposed word: the
    ordinary name of a meaning is sometimes neither -- "place value", not
    "numerical place", for a digit's position.  The sample sentence must use
    it, since that sentence is the evidence the head word was chosen by.  A
    head word whose existing senses the model was not shown is caught later,
    in :meth:`JonvabalisAgent.approve_distinct`.
    """
    if not isinstance(head_word, str) or not head_word.strip():
        return "no head word"
    if "(" in head_word:
        return f"parenthesised head word {head_word!r}"
    if not isinstance(sample_sentence, str) or not sample_sentence.strip():
        return "no sample sentence"
    if not uses_head_word(sample_sentence, head_word):
        return f"sample sentence does not use {head_word!r}"
    return None


def is_catch_all_subtype(pos_type: Optional[str], pos_subtype: Optional[str]) -> bool:
    """Whether ``pos_subtype`` is an open-class catch-all that needs re-choosing.

    Closed classes (preposition, conjunction, ...) have ``<pos>_other`` as their
    only subtype, so it is only a failure to classify on an open-class word.
    """
    return bool(pos_type in MAJOR_POS_TYPES and pos_subtype and pos_subtype.endswith("_other"))


def subtype_problem(pos_type: Optional[str], pos_subtype: Optional[str]) -> Optional[str]:
    """Why ``pos_subtype`` cannot be approved for ``pos_type``, or None if it can."""
    if not pos_type or not pos_subtype:
        return "no POS subtype"
    if pos_subtype not in classifiable_subtypes(pos_type):
        return f"{pos_subtype!r} is not a {pos_type} subtype"
    if is_catch_all_subtype(pos_type, pos_subtype):
        return f"catch-all subtype {pos_subtype!r}"
    return None


def decision_translations(decision: Dict[str, Any]) -> Dict[str, str]:
    """The model's translations by language code, blank entries dropped."""
    raw = decision.get("translations")
    if not isinstance(raw, dict):
        return {}
    by_lang_code = convert_llm_response_to_lang_codes(raw)
    return {
        lang_code: text.strip()
        for lang_code, text in by_lang_code.items()
        if lang_code in TRANSLATION_LANGUAGES and isinstance(text, str) and text.strip()
    }


def spacing_key(text: str) -> str:
    """``text`` lowercased with hyphens and whitespace removed.

    Two spellings with the same key ("break-up", "breakup", "break up") are one
    word written differently.  Plurals are not folded: "ice skates" for "ice
    skate" is an inflection, not a variant.
    """
    return re.sub(r"[-\s]", "", text.lower())


def is_spacing_variant(pending: PendingImport) -> bool:
    """Whether the queried and proposed words differ only by hyphens or spaces."""
    queried = pending.queried_word
    proposed = pending.english_word
    if not queried or not proposed or queried.lower() == proposed.lower():
        return False
    return spacing_key(queried) == spacing_key(proposed)


def is_subtype_review(pending: PendingImport) -> bool:
    """Whether add_word queued the row only because its subtype was a catch-all."""
    return SUBTYPE_REVIEW_NOTE in (pending.notes or "")


def _sql_spacing_key(column: Any) -> Any:
    """SQL counterpart of :func:`spacing_key`, for spaces and hyphens."""
    return func.replace(func.replace(func.lower(column), "-", ""), " ", "")


def _sibling_keys(pending: PendingImport) -> List[Tuple[str, Optional[str]]]:
    """The (word, POS) pairs a row's verdict could file a lemma under."""
    words = {(pending.english_word or "").lower(), (pending.queried_word or "").lower()}
    return [(word, pending.pos_type) for word in sorted(words) if word]


def one_row_per_word(rows: Sequence[PendingImport]) -> List[PendingImport]:
    """Keep the first row (by id) for each word and POS; drop its siblings.

    A batch builds every prompt before any verdict is applied, so sibling rows
    -- "forged" queued three times under "forge" -- are judged without seeing
    one another.  The first one approved is kept and the rest are left queued
    by :meth:`JonvabalisAgent.approve_distinct` as created after the prompt
    was built, wasting their calls.  A row shares a word with a sibling when
    either its proposed or its queried word matches, since the model may file
    the sense under either.  The dropped rows go in the next round.
    """
    taken: Set[Tuple[str, Optional[str]]] = set()
    kept: List[PendingImport] = []
    for pending in sorted(rows, key=lambda row: int(row.id)):
        keys = _sibling_keys(pending)
        if any(key in taken for key in keys):
            continue
        taken.update(keys)
        kept.append(pending)
    return kept


def is_multi_word(pending: PendingImport) -> bool:
    """Whether the proposed head word has more than one word ("sum up", "log in")."""
    return len((pending.english_word or "").split()) > 1


def select_pending_rows(
    session: Session,
    limit: int,
    pending_ids: Optional[Sequence[int]] = None,
    only: Optional[str] = None,
    pos_type: Optional[str] = None,
    skip_multi_word: bool = False,
    one_per_word: bool = False,
) -> List[PendingImport]:
    """Return the queued lemma rows this agent can review.

    That is rows whose proposed head word is not yet a lemma of the row's part
    of speech, whether or not the queried word is; plus subtype-review rows and
    spacing variants, whatever either word.  The verb "pack" is reviewable
    while only the noun exists.  ``only`` (one of ``ONLY_KINDS``) narrows it to
    one of the latter two kinds, and ``pos_type`` to one part of speech.

    ``skip_multi_word`` leaves out phrasal head words ("sum up"), which need the
    lemma-or-variant test in docs/phrasal_verbs_plan.md rather than this review.
    ``one_per_word`` keeps one row per word and POS (see
    :func:`one_row_per_word`); batched runs always ask for it.

    Explicit ``pending_ids`` are returned as given, so a specific row can be
    re-reviewed after a prompt change without waiting for it to come up in the
    ordinary scan -- except that ``one_per_word`` still applies to them.
    """
    query = session.query(PendingImport).filter(PendingImport.target_kind == "lemma")
    if pending_ids:
        explicit = query.filter(PendingImport.id.in_(list(pending_ids))).all()
        return one_row_per_word(explicit) if one_per_word else explicit

    same_pos_lemma = (
        session.query(Lemma.id)
        .filter(
            Lemma.lemma_text == PendingImport.english_word,
            Lemma.pos_type == PendingImport.pos_type,
        )
        .exists()
    )
    subtype_review = PendingImport.notes.contains(SUBTYPE_REVIEW_NOTE)
    spacing_variant = (
        PendingImport.queried_word.isnot(None)
        & (func.lower(PendingImport.queried_word) != func.lower(PendingImport.english_word))
        & (
            _sql_spacing_key(PendingImport.queried_word)
            == _sql_spacing_key(PendingImport.english_word)
        )
    )

    if only == ONLY_SUBTYPE_REVIEW:
        query = query.filter(subtype_review)
    elif only == ONLY_SPACING_VARIANTS:
        query = query.filter(spacing_variant)
    else:
        query = query.filter(~same_pos_lemma | subtype_review | spacing_variant)
    if pos_type:
        query = query.filter(PendingImport.pos_type == pos_type)
    query = query.order_by(PendingImport.id)
    if not (skip_multi_word or one_per_word):
        return query.limit(limit).all()

    # Filtered in Python, so the limit counts rows that will actually be sent.
    rows = [row for row in query.all() if not (skip_multi_word and is_multi_word(row))]
    if one_per_word:
        rows = one_row_per_word(rows)
    return rows[:limit]


def existing_senses_for(session: Session, lemma_text: Optional[str]) -> List[Dict[str, Any]]:
    """Describe every lemma already stored under ``lemma_text``.

    This is the duplicate-check context.  A row proposing a new head word may
    still restate a sense the queried word already holds, and that is only
    visible with these in hand.
    """
    if not lemma_text:
        return []

    lemmas = session.query(Lemma).filter(Lemma.lemma_text == lemma_text).all()
    return [
        {
            "lemma_id": lemma.id,
            "pos_type": lemma.pos_type,
            "pos_subtype": lemma.pos_subtype,
            "disambiguation": lemma.disambiguation,
            "definition": lemma.definition_text,
        }
        for lemma in lemmas
    ]


def brief_senses_for(session: Session, lemma_text: Optional[str]) -> List[Dict[str, Any]]:
    """Summarise the lemmas already stored under the proposed head word.

    Brief on purpose: the model needs to see that "representative" already
    means "a person chosen to act on behalf of others" before it files a near
    synonym there, not the full detail given for the queried word's senses.
    """
    if not lemma_text:
        return []
    lemmas = session.query(Lemma).filter(Lemma.lemma_text == lemma_text).all()
    return [
        {
            "lemma_id": lemma.id,
            # Without it the model takes an adjective for the row's adverb.
            "pos_type": lemma.pos_type,
            "pos_subtype": lemma.pos_subtype,
            "disambiguation": lemma.disambiguation,
            "definition": lemma.definition_text,
        }
        for lemma in lemmas
    ]


def prompt_senses(
    session: Session, pending: PendingImport
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """The queried word's and the proposed head word's senses, as the prompt shows them."""
    return (
        existing_senses_for(session, pending.queried_word),
        brief_senses_for(session, pending.english_word),
    )


def shown_lemma_ids(*sense_lists: Sequence[Dict[str, Any]]) -> List[int]:
    """The ids of every lemma a prompt showed, for :meth:`JonvabalisAgent.approve_distinct`."""
    return sorted({sense["lemma_id"] for senses in sense_lists for sense in senses})


def spellings_of(pending: PendingImport) -> List[str]:
    """The queried and proposed words of a row, read while the row is current."""
    return [word for word in (pending.queried_word, pending.english_word) if word]


def other_spelling(spellings: Sequence[str], head_text: str) -> Optional[str]:
    """For a spacing variant, the spelling that is not ``head_text``, if either is."""
    if head_text not in spellings:
        return None
    others = [word for word in spellings if word != head_text]
    return others[0] if others else None


def record_variant(session: Session, lemma: Lemma, variant_text: str, variant_kind: str) -> None:
    """Record ``variant_text`` on ``lemma`` with its paradigm.  Does not commit.

    ``store_spelling_variants`` inflects the variant by rule where that is
    safe ("break-up" -> "break-ups") and stores the base form alone where it
    is not -- an irregular lemma, or a verb with stored principal parts.
    """
    store_spelling_variants(session, lemma, "en", [variant_text], variant_kind, source=SOURCE)


def review_fact(pending: PendingImport, decision: Dict[str, Any], action: str) -> Dict[str, Any]:
    """What a resolved row was, for the operation log.  Read while the row is current.

    Approval deletes the pending row, and nothing else records that "realm"
    came from a query for "kingdom".  A later pass placing these senses by the
    word list that queried them -- or anyone asking where a lemma came from --
    needs the queried word and the row as it was queued, not as the model
    rewrote it.
    """
    return {
        "action": action,
        "pending_id": int(pending.id),
        "queried_word": pending.queried_word,
        "proposed_word": pending.english_word,
        "proposed_definition": pending.definition,
        "proposed_pos_type": pending.pos_type,
        "proposed_pos_subtype": pending.pos_subtype,
        "pending_source": pending.source,
        "pending_notes": pending.notes,
        "frequency_rank": pending.frequency_rank,
        "queued_at": str(pending.added_at) if pending.added_at else None,
        "verdict": decision.get("verdict"),
        "confidence": decision.get("confidence"),
        "reasoning": decision.get("reasoning"),
        "duplicate_of_lemma_id": decision.get("duplicate_of_lemma_id"),
        "proposed_word_relation": decision.get("proposed_word_relation"),
        "queried_word_relation": decision.get("queried_word_relation"),
    }


def log_review(session: Session, lemma: Lemma, fact: Dict[str, Any]) -> None:
    """Record a resolved row against the lemma it became or duplicated.  Does not commit."""
    log_entity_operation(
        session,
        source=SOURCE,
        operation_type=REVIEW_OPERATION,
        entity_guid=lemma.guid,
        fact=fact,
        lemma_id=lemma.id,
    )


def equivalent_word(session: Session, pending: PendingImport, lemma: Lemma) -> Optional[str]:
    """The proposed word of a duplicate row, when it should be recorded on ``lemma``.

    A duplicate verdict settles the sense, but the proposed word may still be
    an ordinary word with no lemma of its own -- "allocate" queued from
    "distribute" -- and every such token should belong to something.  Only a
    single token qualifies: a paraphrase like "protective measure" is a
    description of the sense, not a word anyone reads.  A word that is already
    a lemma keeps its own entry.
    """
    proposed = (pending.english_word or "").strip()
    if not proposed or re.search(r"\s", proposed):
        return None
    if spacing_key(proposed) == spacing_key(lemma.lemma_text):
        return None
    if session.query(Lemma.id).filter(func.lower(Lemma.lemma_text) == proposed.lower()).first():
        return None
    return proposed


def queried_word_variant(
    queried_word: Optional[str], head_word: str, relation: Any, pos_type: Optional[str]
) -> Optional[str]:
    """The queried word of a distinct row, when it should be recorded on the new lemma.

    The counterpart of :func:`equivalent_word` for a distinct verdict: when the
    model files the sense under another head word but the queried word is still
    a name for it -- "exponent" queried, the lemma is "advocate" -- the queried
    word is recorded as an equivalent, so the token belongs to the sense it was
    asked about.  Unlike a duplicate's proposed word, it may also be a lemma of
    its own: "exponent" the mathematical term is a different sense.  A spelling
    of the head word, or a verb form of it, is no equivalent.
    """
    if relation != RELATION_EQUIVALENT or not queried_word:
        return None
    if spacing_key(queried_word) == spacing_key(head_word):
        return None
    if pos_type == "verb":
        conjugation = expand_verb_forms({"infinitive": head_word.lower()}).values()
        if queried_word.lower() in {form.lower() for form in conjugation}:
            return None
    return queried_word


@functools.lru_cache(maxsize=None)
def build_context(pos_type: Optional[str]) -> str:
    """The review instructions, identical for every row of one part of speech.

    Sent as the system context so the provider can cache it: everything that
    varies by row goes in :func:`build_prompt`.  Every head word the model may
    choose shares the row's POS, so that POS's subtype list covers them all;
    it comes last, so the instructions before it are a prefix shared by every
    POS.
    """
    subtype_section = ""
    if pos_type and classifiable_subtypes(pos_type):
        subtype_section = f"\n\nSubtypes for {pos_type}:\n{render_subtype_list(pos_type)}"

    return (
        "A word was submitted to a vocabulary database. The server created the senses it "
        "was confident about and queued one more for review. Each message gives you one "
        "queued row, with a note on why it was queued, and you decide what to do with it.\n\n"
        "First, and most importantly: is this sense ALREADY COVERED by one of the existing "
        "senses listed under 'existing_senses_of_queried_word' or "
        "'existing_senses_of_proposed_head_word'? The queried word's senses were often "
        "created by the very same request, so a queued row restating one of them under a "
        "new name is the common failure. Compare meanings and translations, not just "
        "labels. Only an existing sense with the same pos_type as this row can cover it: "
        "the adverb 'worldwide' (sold worldwide) is not covered by the adjective "
        "'worldwide' (a worldwide campaign), nor the noun 'firstborn' (their firstborn) by "
        "the adjective. Subtype plays no part in this comparison: a sense with the same "
        "meaning is covered even when its pos_subtype differs, since the proposed subtype "
        "is often a guess or a placeholder. "
        "If it is covered, answer 'duplicate' and name the lemma id. "
        "Then say how the proposed head word relates to that sense, in "
        "proposed_word_relation: 'equivalent' only if it substitutes for the queried word "
        "in most sentences using this sense, and this is its main meaning ('allocate' for "
        "'distribute' funds, 'self-reliant' for 'self-sufficient'); 'own_word' if its main "
        "meaning lies elsewhere, is broader or narrower, or it only overlaps -- 'shortage' "
        "is not a substitute for 'lack' ('a lack of interest', never 'a shortage of "
        "interest'), and 'humanity' queried from 'world' needs an entry of its own; "
        "'paraphrase' if it is a description of the "
        "sense rather than a word anyone would look up ('protective measure').\n\n"
        "If it is genuinely a sense the database lacks, answer 'distinct' and work in "
        "this order:\n"
        "  1. definition: define this sense in one sentence.\n"
        "  2. sample_sentence: write one natural English sentence using this sense, "
        "phrased the way a speaker would actually say it, with the head word in its "
        "dictionary form or with a regular ending (-s, -ed, -ing).\n"
        "  3. head_word: the word or set phrase your sample sentence uses for this sense. "
        "It is usually one of: the queried word, the proposed head word, or a set phrase "
        "containing one of them. When neither word is the ordinary name of this meaning, "
        "use the word that is -- 'balance sheet' for a proposed 'financial statement of "
        "assets'. A verb is always its infinitive: if 'operating' was "
        "queried for a verb sense, the head word is 'operate'. Choose the form that is the ordinary name of this "
        "meaning, using two tests. First, would a dictionary give the phrase its own "
        "entry? 'pie chart', 'bail bond', 'high school' and 'ice cream' are entries; "
        "'chemical bond' and 'university chancellor' are just the word in a context. "
        "Second, would a reader meeting your sample sentence cold, with nothing said "
        "before it, understand the bare word in this sense? 'The report includes a pie "
        "showing expenses' fails: 'pie' for a chart is only a clipping used after 'pie "
        "chart' has been said, so the head word is 'pie chart'. When people do say the "
        "bare word on its own in context -- a chemist says 'bond', a university's staff "
        "say 'the chancellor' -- the head word is the bare word and the context goes in "
        "the disambiguation: 'bond' / 'chemical', not 'chemical bond'; 'chancellor' / "
        "'university', not 'university chancellor'. Write the sample sentence as an "
        "opening sentence, so it passes the second test on its own. "
        "Then ask whether the queried word itself carries this meaning. The proposed word "
        "is often only a near-synonym: a 'brand ambassador' is not simply a "
        "'representative', and 'too much bureaucracy' is not simply 'red tape'. If the "
        "queried word expresses this meaning, the head word is the queried word with a "
        "tag, unless the proposed word is clearly the more common way to say it. A "
        "proposed word that already has a broader sense listed is a strong sign the "
        "meaning belongs to the queried word. If you chose another head word, say in "
        "queried_word_relation whether the queried word is still a name for this sense: "
        "'equivalent' if it can stand in for the head word in sentences using this sense "
        "('a leading exponent of free trade' for 'advocate'), 'own_word' if it cannot.\n"
        "  4. disambiguation: a short tag, one to three words, that tells this sense apart "
        "from the head word's other meanings. Give one whenever the head word has other "
        "common meanings, whether or not they are in the database yet -- 'chancellor' / "
        "'university' needs a tag even though only the government sense is listed. A "
        "synonym is often the best tag: 'world' / 'realm' is fine, and does not mean "
        "'realm' should be the head word. Never put the tag in head_word, as in "
        "'world (realm)'.\n"
        "  5. pos_subtype: choose from the subtypes listed at the end of these instructions. "
        "Choose 'other' only if none of them fits; the proposed subtype is often a "
        "placeholder, especially when it is 'other'.\n"
        "  6. translations: translate the head word, in this sense, into each language. "
        "The staged translations were written for the proposed head word; reuse them "
        "where they still fit, and replace them where the head word or sense changed.\n\n"
        "If the answer depends on whether two everyday words for one concept should be one "
        "lemma or two (grandpa vs grandfather, couch vs sofa), answer 'unsure' -- that policy "
        "is unsettled and a human decides it."
        f"{subtype_section}"
    )


def build_prompt(
    pending: PendingImport,
    existing_senses: Sequence[Dict[str, Any]],
    proposed_senses: Sequence[Dict[str, Any]],
) -> str:
    """Build the per-row part of the review prompt; the rest is :func:`build_context`."""
    translations = read_pending_import_translations(pending)
    example_sentences = read_pending_import_example_sentences(pending)
    # Older rows carry no translations, only the one-word hint the reviewer
    # was shown; it still pins down which sense was meant.
    if pending.disambiguation_language and pending.disambiguation_translation:
        translations.setdefault(pending.disambiguation_language, pending.disambiguation_translation)

    payload = {
        "queried_word": pending.queried_word,
        "proposed_head_word": pending.english_word,
        "proposed_definition": pending.definition,
        "proposed_pos_type": pending.pos_type,
        "proposed_pos_subtype": pending.pos_subtype,
        "staged_translations_of_proposed_head_word": translations,
        "example_sentences": example_sentences,
        "server_note": pending.notes,
        "existing_senses_of_queried_word": list(existing_senses),
        "existing_senses_of_proposed_head_word": list(proposed_senses),
    }

    if is_subtype_review(pending):
        opening = (
            "This row was queued only because the server could not choose a subtype for "
            "it: the proposed subtype is a catch-all placeholder. The head word is not in "
            "question -- it is the proposed head word unless that is plainly wrong -- so "
            "the real work is the duplicate check and the subtype.\n\n"
        )
    else:
        opening = (
            "This row was queued because the sense seems to belong under a different "
            "English head word than the word that was asked about.\n\n"
        )
    if is_spacing_variant(pending):
        opening += (
            "Here the queried word and the proposed head word are the same word written "
            "differently, differing only in hyphens or spaces. If you answer 'distinct', "
            "head_word must be whichever of the two is the standard modern US spelling for "
            "this sense; the other is recorded as a spelling variant of it.\n\n"
        )

    return f"{opening}Row under review:\n{json.dumps(payload, indent=2, ensure_ascii=False)}"


class JonvabalisAgent:
    """Review queued pending imports and propose a disposition for each."""

    # Class-level defaults, so an agent built without __init__ (the batch
    # poller's, or a test's) parks new lemmas and makes no placement call.
    place_levels: bool = False
    level_profiles_path: Optional[Path] = None
    _placer: Optional[LevelPlacer] = None

    def __init__(
        self,
        config: DataSourceConfig,
        timeout: int = 120,
        place_levels: bool = False,
        level_profiles_path: Optional[Path] = None,
    ) -> None:
        """``place_levels`` moves each approved lemma out of ``PARKING_LEVEL``
        with a second model call (see :meth:`place_new_lemma`)."""
        self.config = config
        self.timeout = timeout
        self._client: Optional[UnifiedLLMClient] = None
        self.place_levels = place_levels
        self.level_profiles_path = level_profiles_path

    @property
    def client(self) -> UnifiedLLMClient:
        # Built on first use: applying a batched verdict makes no model call.
        if self._client is None:
            self._client = UnifiedLLMClient.from_config(self.config, timeout=self.timeout)
        return self._client

    def review_row(self, session: Session, pending: PendingImport) -> Dict[str, Any]:
        """Ask the model what to do with one queued row."""
        existing_senses, proposed_senses = prompt_senses(session, pending)
        prompt = build_prompt(pending, existing_senses, proposed_senses)

        response = self.client.generate_chat(
            prompt=prompt, context=build_context(pending.pos_type), json_schema=RESPONSE_SCHEMA
        )
        decision = response.structured_data if isinstance(response.structured_data, dict) else {}

        return {
            "pending_id": pending.id,
            "queried_word": pending.queried_word,
            "proposed_head_word": pending.english_word,
            "proposed_pos_subtype": pending.pos_subtype,
            "existing_sense_count": len(existing_senses),
            "shown_lemma_ids": shown_lemma_ids(existing_senses, proposed_senses),
            "decision": decision,
        }

    def review(
        self,
        limit: int = DEFAULT_LIMIT,
        pending_ids: Optional[Sequence[int]] = None,
        only: Optional[str] = None,
        pos_type: Optional[str] = None,
        skip_multi_word: bool = False,
    ) -> List[Dict[str, Any]]:
        """Review a batch of queued rows, one LLM call each, and act on each.

        Rows run one after another, each prompt built just before its call, so
        a row sees the lemmas its siblings created and no one-per-word limit
        is needed here.
        """
        results: List[Dict[str, Any]] = []
        session = create_backend_session(self.config)
        try:
            rows = select_pending_rows(
                session, limit, pending_ids, only, pos_type, skip_multi_word=skip_multi_word
            )
            LOGGER.info("Reviewing %d pending row(s)", len(rows))
            for index, pending in enumerate(rows, start=1):
                LOGGER.info(
                    "[%d/%d] pending %s: %s -> %s",
                    index,
                    len(rows),
                    pending.id,
                    pending.queried_word,
                    pending.english_word,
                )
                result = self.review_row(session, pending)
                result["outcome"] = self.apply_decision(
                    session, pending, result["decision"], result["shown_lemma_ids"]
                )
                results.append(result)
        finally:
            session.close()
        return results

    def apply_decision(
        self,
        session: Session,
        pending: PendingImport,
        decision: Dict[str, Any],
        shown_lemma_ids: Optional[Collection[int]] = None,
    ) -> Dict[str, Any]:
        """Clear one reviewed row through the ordinary approval path.

        ``distinct`` approves, creating the lemma; ``duplicate`` rejects.  Anything
        else -- ``unsure``, a missing verdict, a low-confidence call -- is left
        in the queue, because those are exactly the rows a human should see.

        ``shown_lemma_ids`` are the lemmas the verdict's prompt showed; see
        :meth:`approve_distinct`.
        """
        # Read before applying: a successful approval or rejection deletes the
        # row, so the ORM object is stale after.
        pending_id = int(pending.id)
        verdict = decision.get("verdict")
        confidence = decision.get("confidence")
        if not isinstance(confidence, (int, float)) or confidence < MIN_CONFIDENCE:
            return self.leave_in_queue("low_confidence")

        try:
            if verdict == VERDICT_DISTINCT:
                return self.approve_distinct(session, pending, decision, shown_lemma_ids)
            elif verdict == VERDICT_DUPLICATE:
                problem = self.duplicate_problem(
                    session, pending, decision.get("duplicate_of_lemma_id")
                )
                if problem is not None:
                    return self.leave_in_queue(problem)
                # Variants are flushed here and committed by the rejection below.
                if is_spacing_variant(pending):
                    self.record_variant_for(
                        session, spellings_of(pending), decision.get("duplicate_of_lemma_id")
                    )
                elif decision.get("proposed_word_relation") == RELATION_EQUIVALENT:
                    duplicate = session.get(Lemma, decision["duplicate_of_lemma_id"])
                    word = equivalent_word(session, pending, duplicate) if duplicate else None
                    if duplicate is not None and word is not None:
                        record_variant(session, duplicate, word, VARIANT_KIND_EQUIVALENT)
                        session.flush()
                duplicate_lemma = session.get(Lemma, decision["duplicate_of_lemma_id"])
                if duplicate_lemma is not None:
                    log_review(session, duplicate_lemma, review_fact(pending, decision, "rejected"))
                # No exclusion: it would key on the proposed head word and bar
                # that word from add_word entirely, when only this one sense
                # was a duplicate -- "humanity" is a real word even though
                # world's "humanity" sense is not new.
                outcome = reject_pending_import(
                    session=session,
                    pending_import_id=pending_id,
                    reason="jonvabalis_duplicate_sense",
                    add_to_exclusions=False,
                )
                action = "rejected"
            else:
                return self.leave_in_queue(f"verdict {verdict!r}")
        except Exception as exc:  # the batch continues past one bad row
            session.rollback()
            LOGGER.warning("Could not apply decision for pending %s: %s", pending_id, exc)
            return {"action": "error", "success": False, "error": str(exc)}

        return {
            "action": action,
            "success": bool(outcome.get("success")),
            "lemma_id": outcome.get("lemma_id"),
            "error": outcome.get("error"),
        }

    @staticmethod
    def duplicate_problem(session: Session, pending: PendingImport, lemma_id: Any) -> Optional[str]:
        """Why a ``duplicate`` verdict cannot be acted on, or None if it can.

        The named lemma must exist and share the row's POS.  The model has
        called an adverb ("sold worldwide") a duplicate of the adjective
        ("a worldwide campaign"), and a noun ("their firstborn") of the
        adjective ("firstborn child"); another POS is another lemma, so such a
        row is left for a human rather than rejected.
        """
        if not isinstance(lemma_id, int):
            return "duplicate verdict names no lemma"
        lemma = session.get(Lemma, lemma_id)
        if lemma is None:
            return f"duplicate of unknown lemma {lemma_id}"
        if pending.pos_type and lemma.pos_type != pending.pos_type:
            return f"duplicate of lemma {lemma_id} is a {lemma.pos_type}, not a {pending.pos_type}"
        return None

    @staticmethod
    def record_variant_for(session: Session, spellings: Sequence[str], lemma_id: Any) -> bool:
        """Record the spelling of a spacing-variant row that ``lemma_id`` does not use.

        ``spellings`` comes from :func:`spellings_of`, read before approval
        rewrites or deletes the row.

        Returns whether a variant was recorded.  Nothing is recorded when the
        lemma is not under either spelling (the verdict landed on some other
        sense), or when the other spelling is itself a lemma, since a variant
        must not make one lemma's text resolve to another.  Does not commit.
        """
        if not isinstance(lemma_id, int):
            return False
        lemma = session.get(Lemma, lemma_id)
        if lemma is None:
            return False
        variant_text = other_spelling(spellings, lemma.lemma_text)
        if variant_text is None:
            return False
        if session.query(Lemma.id).filter(Lemma.lemma_text == variant_text).first():
            return False
        record_variant(session, lemma, variant_text, VARIANT_KIND_SPELLING)
        session.flush()
        return True

    def approve_distinct(
        self,
        session: Session,
        pending: PendingImport,
        decision: Dict[str, Any],
        shown_lemma_ids: Optional[Collection[int]] = None,
    ) -> Dict[str, Any]:
        """Approve a ``distinct`` row as the model described it, not as it was queued.

        Approval builds the lemma from the pending row, so the model's head
        word, definition, subtype, translations and example sentences are written onto the
        row first, in this session and uncommitted: a failed approval rolls
        them back and the row stays queued as it was.  The disambiguation has
        no pending-row column and is passed to approval directly.

        The new lemma is moved to ``PARKING_LEVEL``, then, when the agent
        places levels, on to the level :meth:`place_new_lemma` picks.

        An incomplete verdict is left in the queue rather than approved with
        the gaps filled from the queued row.

        With ``shown_lemma_ids``, a head word that has gained a lemma of the
        row's POS the prompt did not show -- another row of the same batch
        created it -- leaves the row queued: the verdict never compared the two.
        """
        pending_id = int(pending.id)
        head_word = decision.get("head_word")
        definition = decision.get("definition")
        sample_sentence = decision.get("sample_sentence")
        disambiguation = decision.get("disambiguation")

        problem = head_word_problem(head_word, sample_sentence)
        if problem is not None:
            return self.leave_in_queue(problem)
        assert isinstance(head_word, str) and isinstance(sample_sentence, str)
        if not isinstance(definition, str) or not definition.strip():
            return self.leave_in_queue("no definition")

        pos_subtype = decision.get("pos_subtype") or pending.pos_subtype
        # The rendered list offers the catch-all under its bare name.
        if pos_subtype == "other" and pending.pos_type:
            pos_subtype = f"{pending.pos_type}_other"
        problem = subtype_problem(pending.pos_type, pos_subtype)
        if problem is not None:
            return self.leave_in_queue(problem)

        # Asked for on every row: a changed head word needs new translations,
        # and older rows were staged with none at all.
        translations = decision_translations(decision)
        missing = [code for code in TRANSLATION_LANGUAGES if code not in translations]
        if missing:
            return self.leave_in_queue(f"missing translations {missing}")

        # A tag tells apart senses that share a head word *and* a part of
        # speech.  The first verb "pack" beside the noun "pack" needs none: the
        # part of speech already separates them.
        if (
            not disambiguation
            and session.query(Lemma.id)
            .filter(Lemma.lemma_text == head_word, Lemma.pos_type == pending.pos_type)
            .first()
        ):
            return self.leave_in_queue(
                f"{head_word!r} already has a {pending.pos_type} sense; no disambiguation"
            )

        # The "distinct" verdict was reached against the senses in the prompt,
        # which are those of the queried and proposed words.  A head word that
        # is neither -- "place value", "pie chart" -- may already hold this
        # sense unseen, so a human compares.
        head_word_was_shown = head_word in (pending.queried_word, pending.english_word)
        if not head_word_was_shown:
            unseen = (
                session.query(Lemma.id)
                .filter(
                    func.lower(Lemma.lemma_text) == head_word.lower(),
                    Lemma.pos_type == pending.pos_type,
                )
                .first()
            )
            if unseen is not None:
                return self.leave_in_queue(
                    f"lemma {unseen[0]} is already {head_word!r} {pending.pos_type}; "
                    "the model was not shown its senses"
                )
        elif shown_lemma_ids is not None:
            newer = (
                session.query(Lemma.id)
                .filter(
                    func.lower(Lemma.lemma_text) == head_word.lower(),
                    Lemma.pos_type == pending.pos_type,
                    Lemma.id.notin_(list(shown_lemma_ids)),
                )
                .first()
            )
            if newer is not None:
                return self.leave_in_queue(
                    f"lemma {newer[0]} for {head_word!r} {pending.pos_type} was created "
                    "after the prompt was built; review again"
                )

        # The queued examples were written for the proposed word; only those
        # that use the chosen head word illustrate this lemma.
        queued_examples = [
            example
            for example in read_pending_import_example_sentences(pending)
            if uses_head_word(example, head_word)
        ]
        spacing_spellings = spellings_of(pending) if is_spacing_variant(pending) else []
        # Read before the row is rewritten below and deleted by approval.
        fact = review_fact(pending, decision, "approved")
        queried_equivalent = queried_word_variant(
            pending.queried_word,
            head_word,
            decision.get("queried_word_relation"),
            pending.pos_type,
        )
        pending.english_word = head_word
        pending.definition = definition.strip()
        pending.example_sentences = serialize_example_sentences([sample_sentence, *queued_examples])
        pending.pos_subtype = pos_subtype
        pending.translations = serialize_translations(translations)

        outcome = approve_pending_import(
            session=session,
            pending_import_id=pending_id,
            data_source_config=self.config,
            model=self.config.model or constants.DEFAULT_MODEL,
            disambiguation=disambiguation or None,
            # Approval would otherwise take a same-subtype lemma for this
            # sense and discard the row -- "phenomenology" the applied method
            # was lost to the knowledge_domain lemma for the philosophy.
            known_distinct=head_word_was_shown,
        )
        lemma_id = outcome.get("lemma_id")
        if not outcome.get("success"):
            session.rollback()
        elif lemma_id:
            update_lemma(session, lemma_id, difficulty_level=PARKING_LEVEL, source=SOURCE)
            lemma = session.get(Lemma, lemma_id)
            if lemma is not None:
                log_review(session, lemma, fact)
                if queried_equivalent:
                    record_variant(session, lemma, queried_equivalent, VARIANT_KIND_EQUIVALENT)
            if spacing_spellings:
                self.record_variant_for(session, spacing_spellings, lemma_id)
            session.commit()

        placement = (
            self.place_new_lemma(session, int(lemma_id))
            if outcome.get("success") and lemma_id
            else None
        )
        result: Dict[str, Any] = {
            # A success with no lemma means approval found the sense already
            # stored and only removed the row.
            "action": "approved" if lemma_id or not outcome.get("success") else "dropped",
            "success": bool(outcome.get("success")),
            "lemma_id": lemma_id,
            "error": outcome.get("error") or outcome.get("message"),
        }
        if placement is not None:
            result["placement"] = placement
        return result

    def placer_for(self, session: Session) -> LevelPlacer:
        """The run's level placer, built on first use: measuring profiles is slow."""
        if self._placer is None or self._placer.session is not session:
            profiles = load_profiles(session, self.level_profiles_path)
            self._placer = LevelPlacer(session, profiles, self.client)
        return self._placer

    def place_new_lemma(self, session: Session, lemma_id: int) -> Optional[Dict[str, Any]]:
        """Move a just-approved lemma from ``PARKING_LEVEL`` to the level the model picks.

        Returns what was decided, for the run's output, or None when placement
        is off.  Any failure leaves the lemma parked: the approval it follows
        is already committed and must not be undone by a placement problem.
        """
        if not self.place_levels:
            return None
        lemma = session.get(Lemma, lemma_id)
        if lemma is None:
            return None
        try:
            placer = self.placer_for(session)
            suggestion: PlacementSuggestion = placer.place_lemma(lemma)
        except Exception as exc:  # parked is a safe outcome
            session.rollback()
            LOGGER.warning("Level placement failed for lemma %s: %s", lemma_id, exc)
            return {"level": None, "error": str(exc)}

        if suggestion.level is not None:
            update_lemma(
                session, lemma_id, difficulty_level=suggestion.level, source=PLACEMENT_SOURCE
            )
            session.commit()
            placer.record(lemma, suggestion.level)
        return {
            "level": suggestion.level,
            "fit": suggestion.fit,
            "alternatives": list(suggestion.alternatives),
            "shortlist": list(suggestion.shortlist),
            "reasoning": suggestion.reasoning,
            "problems": list(suggestion.problems),
        }

    @staticmethod
    def leave_in_queue(reason: str) -> Dict[str, Any]:
        return {"action": "left_in_queue", "success": True, "reason": reason}


def submit_batch(config: DataSourceConfig, args: argparse.Namespace) -> None:
    """Send the selected rows' reviews as OpenAI batches; the poller applies them."""
    # Imported here, as everything under workqueue is: its registry imports
    # the job module, which imports this one.
    from agents.common.batch_run import run_batch_populate
    from workqueue.handlers.jonvabalis import JONVABALIS_JOB, review_state

    args.model = config.model or constants.DEFAULT_MODEL
    session = create_backend_session(config)
    try:
        rows = select_pending_rows(
            session,
            args.limit,
            args.pending_ids,
            args.only,
            args.pos,
            skip_multi_word=args.skip_multi_word,
            one_per_word=True,
        )
        summary = [f"Rows selected: {len(rows)} (one per word; siblings wait for the next round)"]
        if args.pos:
            summary.append(f"POS: {args.pos}")
        if args.only:
            summary.append(f"Only: {args.only}")
        run_batch_populate(
            JONVABALIS_JOB,
            [review_state(pending) for pending in rows],
            args,
            session,
            "JONVABALIS - BATCH REVIEW",
            summary,
        )
    finally:
        session.close()


def print_dry_run(
    config: DataSourceConfig,
    limit: int,
    pending_ids: Sequence[int],
    only: Optional[str] = None,
    pos_type: Optional[str] = None,
    skip_multi_word: bool = False,
) -> None:
    """Print the rows a run would review, making no LLM calls."""
    session = create_backend_session(config, readonly=True)
    try:
        rows = select_pending_rows(
            session, limit, pending_ids, only, pos_type, skip_multi_word=skip_multi_word
        )
        print(f"Rows selected for review: {len(rows)}")
        for pending in rows:
            senses = existing_senses_for(session, pending.queried_word)
            kind = ""
            if is_spacing_variant(pending):
                kind = " [spacing variant]"
            elif is_subtype_review(pending):
                kind = " [subtype review]"
            print(
                f"  [{pending.id}] {pending.queried_word or '(no queried word)'} "
                f"-> {pending.english_word} ({pending.pos_type}/{pending.pos_subtype}); "
                f"{len(senses)} existing sense(s) of the queried word{kind}"
            )
    finally:
        session.close()
    print("\nDry run: no LLM calls made. Re-run without --dry-run to review.")


def print_results(results: Sequence[Dict[str, Any]]) -> None:
    """Print one line per reviewed row, then a verdict tally."""
    print()
    for result in results:
        decision = result["decision"]
        verdict = decision.get("verdict", "(no verdict)")
        detail = ""
        if verdict == VERDICT_DUPLICATE:
            detail = f"of lemma {decision.get('duplicate_of_lemma_id')}"
        elif verdict == VERDICT_DISTINCT:
            detail = (
                f"as {decision.get('head_word')!r} "
                f"[{decision.get('disambiguation') or 'no disambiguation'}]: "
                f"{decision.get('sample_sentence')}"
            )
        outcome = result.get("outcome") or {}
        applied = outcome.get("action", "")
        if applied and not outcome.get("success"):
            applied = f"{applied} FAILED: {outcome.get('error')}"
        elif applied == "approved" and outcome.get("lemma_id"):
            applied = f"approved -> lemma {outcome['lemma_id']}"
        elif applied == "dropped":
            applied = f"dropped, no lemma created: {outcome.get('error')}"
        elif outcome.get("reason"):
            applied = f"{applied} ({outcome['reason']})"
        print(
            f"  [{result['pending_id']}] {result['proposed_head_word']:<22} "
            f"{verdict:<10} {detail}"
        )
        if decision.get("reasoning"):
            print(f"       {decision['reasoning']}")
        if applied:
            print(f"       => {applied}")
        placement = outcome.get("placement")
        if placement:
            if placement.get("error"):
                where = f"parked at {PARKING_LEVEL}: placement failed: {placement['error']}"
            elif placement.get("level") is None:
                where = f"parked at {PARKING_LEVEL}: no level fits"
            else:
                where = f"level {placement['level']} ({placement.get('fit')})"
            print(f"       => {where}")
            if placement.get("reasoning"):
                print(f"          {placement['reasoning']}")

    tally: Dict[str, int] = {}
    for result in results:
        verdict = result["decision"].get("verdict", "(no verdict)")
        tally[verdict] = tally.get(verdict, 0) + 1
    print("\nVerdicts: " + ", ".join(f"{k}={v}" for k, v in sorted(tally.items())))


def main() -> int:
    # Imported here; see submit_batch.
    from agents.common.batch_run import is_openai_model
    from workqueue.llm_batch import DEFAULT_ITEMS_PER_BATCH

    parser = argparse.ArgumentParser(
        description=(
            "Review pending imports whose proposed head word is not yet a lemma, "
            "and approve, reject or leave each one. --dry-run lists the rows and "
            "makes no LLM calls."
        )
    )
    add_common_args(parser)
    add_backend_args(parser)
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        help=f"How many queued rows to review (default: {DEFAULT_LIMIT})",
    )
    parser.add_argument(
        "--pending-id",
        type=int,
        action="append",
        default=[],
        dest="pending_ids",
        help="Review this specific pending row; repeatable. Overrides --limit.",
    )
    parser.add_argument(
        "--only",
        choices=ONLY_KINDS,
        help=(
            "Review only one kind of row: subtype-review (queued for a catch-all "
            "subtype such as noun_other) or spacing-variants (queried and proposed "
            "words differ only by hyphens or spaces)."
        ),
    )
    parser.add_argument(
        "--pos",
        choices=sorted(MAJOR_POS_TYPES),
        help="Review only rows of this part of speech.",
    )
    parser.add_argument(
        "--skip-multi-word",
        action="store_true",
        help=(
            'Leave rows with a multi-word head word ("sum up", "log in") in the queue; '
            "phrasal verbs need the lemma-or-variant test in docs/phrasal_verbs_plan.md."
        ),
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Write the full decisions to this path as JSON.",
    )
    parser.add_argument(
        "--batch",
        action="store_true",
        help=(
            "Send the reviews as OpenAI batches (half price); the Barsukas batch "
            "poller applies each verdict when its batch completes. Only one row per "
            "word goes in a batch; re-run for the rest once it is applied. With "
            "--dry-run, shows the plan without submitting."
        ),
    )
    parser.add_argument(
        "--items-per-batch",
        type=int,
        default=DEFAULT_ITEMS_PER_BATCH,
        help=f"With --batch: requests per OpenAI batch (default: {DEFAULT_ITEMS_PER_BATCH})",
    )
    parser.add_argument(
        "--park-levels",
        action="store_true",
        help=(
            f"Leave approved lemmas at level {PARKING_LEVEL} instead of asking the model "
            "for a level (a second call per approved row). Batched runs always park."
        ),
    )
    parser.add_argument(
        "--level-profiles",
        type=Path,
        help=(
            "Level corpus profiles saved by src/scripts/level_corpus_profile.py --json, for "
            "level placement; without it they are measured at the first approval (minutes)."
        ),
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    config = get_data_source_config(args)

    if args.batch:
        if not is_openai_model(config.model or constants.DEFAULT_MODEL):
            parser.error(
                f"--batch uses the OpenAI Batch API; {config.model} is not an OpenAI model"
            )
        if args.output:
            parser.error("--output does not apply with --batch: verdicts are applied later")
        if args.items_per_batch < 1:
            parser.error("--items-per-batch must be at least 1")
        submit_batch(config, args)
        return 0

    if args.dry_run:
        print_dry_run(
            config, args.limit, args.pending_ids, args.only, args.pos, args.skip_multi_word
        )
        return 0

    agent = JonvabalisAgent(
        config, place_levels=not args.park_levels, level_profiles_path=args.level_profiles
    )
    results = agent.review(
        limit=args.limit,
        pending_ids=args.pending_ids,
        only=args.only,
        pos_type=args.pos,
        skip_multi_word=args.skip_multi_word,
    )
    print_results(results)

    if args.output:
        args.output.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Decisions written to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
