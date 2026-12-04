"""Scan one lemma sense for its derivational family, and act on the answer.

The scan runs as a staged job (``workqueue.handlers.words.derivations``):

1. **family** -- :func:`find_candidates` proposes relatives by suffix rule:
   existing senses, plus corpus words with no lemma.  :func:`build_family_call`
   asks the model which existing senses belong to this sense's family and which
   relatives are missing.  :func:`apply_family_answer` links the confirmed
   senses (``derivational`` relation groups) and stages missing words as
   pending imports.
2. **resolve** -- only when the model named a relative that exists under
   several senses the rules did not show: :func:`build_resolve_call` asks which
   of those senses match, and :func:`apply_resolve_answer` links them.

Every finished scan is recorded (``record_derivation_scan``), including one
that found nothing, so the sense is not scanned again unless asked.  The record
keeps what was rejected, too: candidates the model turned down show which
suffix rules are noise.

Levels are never copied between relatives; each lemma keeps its own.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import func
from sqlalchemy.orm import Session

import util.prompt_loader
from clients.types import LLMCall, Schema, SchemaProperty
from storage.crud.lemma_relation import get_group_lemma_ids, get_relation_group, link_lemmas
from storage.crud.operation_log import record_derivation_scan
from storage.models.imports import TARGET_KIND_LEMMA
from storage.models.lemma_relation import RELATION_TYPE_DERIVATIONAL
from storage.models.schema import DerivativeForm, Lemma, WordToken
from storage.models.variant_form import VariantForm
from words.derivations.candidates import DERIVATION_POS_TYPES, candidate_words
from words.pending_imports.staging import create_pending_import, find_pending_import

logger = logging.getLogger(__name__)

PROMPT_CATEGORY = "derivations"
PENDING_IMPORT_SOURCE = "varle"
# Pending imports pin a sense with a translation; varle asks for Lithuanian.
DISAMBIGUATION_LANGUAGE = "lt"

# Prompt size caps.  The rules over-generate, so keep the commonest.
MAX_EXISTING_SENSES = 30
MAX_MISSING_WORDS = 15


@dataclass(frozen=True)
class ExistingSense:
    """A curated sense the rules matched, shown to the model under ``key``."""

    key: str
    lemma_id: int
    text: str
    pos_type: str
    definition: str
    already_linked: bool


@dataclass(frozen=True)
class MissingWord:
    """A corpus word the rules matched that is no lemma, form or variant."""

    text: str
    pos_type: Optional[str]
    frequency_rank: Optional[int]


@dataclass
class CandidateSet:
    existing: List[ExistingSense] = field(default_factory=list)
    missing: List[MissingWord] = field(default_factory=list)


def is_scannable(lemma: Lemma) -> bool:
    """Curated single-word senses of the parts of speech varle covers."""
    return bool(
        lemma.guid
        and lemma.pos_type in DERIVATION_POS_TYPES
        and lemma.lemma_text
        and lemma.lemma_text.strip().isalpha()
    )


def _token_ranks(session: Session, texts: Sequence[str]) -> Dict[str, Optional[int]]:
    if not texts:
        return {}
    rows = (
        session.query(WordToken.token, WordToken.frequency_rank)
        .filter(WordToken.language_code == "en", WordToken.token.in_(list(texts)))
        .all()
    )
    return {token.lower(): rank for token, rank in rows}


def token_rank(session: Session, text: str) -> Optional[int]:
    """The English corpus rank of ``text``, if it has a token."""
    return _token_ranks(session, [text.lower()]).get(text.lower())


def find_candidates(session: Session, lemma: Lemma) -> CandidateSet:
    """Rule-proposed relatives of ``lemma``: existing senses and missing words.

    Existing senses are curated lemmas spelled like a candidate, in another
    part of speech, plus anything already in the lemma's derivational group.
    Missing words are candidates with an English token but no lemma, form or
    variant of that spelling, commonest first.
    """
    candidates = candidate_words(lemma.lemma_text, lemma.pos_type)
    texts = sorted({candidate.text for candidate in candidates})
    if not texts:
        return CandidateSet()

    group = get_relation_group(session, lemma.id, RELATION_TYPE_DERIVATIONAL)
    linked_ids = set(get_group_lemma_ids(session, group.id)) if group else set()

    matched = (
        session.query(Lemma)
        .filter(
            func.lower(Lemma.lemma_text).in_(texts),
            Lemma.guid.isnot(None),
            Lemma.id != lemma.id,
        )
        .all()
    )
    shown: Dict[int, Lemma] = {
        row.id: row
        for row in matched
        if row.pos_type != lemma.pos_type and row.pos_type in DERIVATION_POS_TYPES
    }
    for linked_id in linked_ids - {lemma.id} - set(shown):
        linked_lemma = session.get(Lemma, linked_id)
        if linked_lemma is not None:
            shown[linked_id] = linked_lemma

    ordered = sorted(
        shown.values(),
        key=lambda row: (
            row.id not in linked_ids,
            row.frequency_rank is None,
            row.frequency_rank or 0,
            row.id,
        ),
    )[:MAX_EXISTING_SENSES]
    existing = [
        ExistingSense(
            key=f"S{index}",
            lemma_id=row.id,
            text=row.lemma_text,
            pos_type=row.pos_type,
            definition=row.definition_text,
            already_linked=row.id in linked_ids,
        )
        for index, row in enumerate(ordered, start=1)
    ]

    # A spelling any lemma, English form or variant already has is not missing.
    known = {
        text.lower()
        for (text,) in session.query(Lemma.lemma_text).filter(
            func.lower(Lemma.lemma_text).in_(texts)
        )
    }
    known |= {
        text.lower()
        for (text,) in session.query(DerivativeForm.derivative_form_text).filter(
            DerivativeForm.language_code == "en",
            func.lower(DerivativeForm.derivative_form_text).in_(texts),
        )
    }
    known |= {
        text.lower()
        for (text,) in session.query(VariantForm.variant_form_text).filter(
            VariantForm.language_code == "en",
            func.lower(VariantForm.variant_form_text).in_(texts),
        )
    }
    ranks = _token_ranks(session, [text for text in texts if text not in known])
    pos_by_text: Dict[str, Optional[str]] = {}
    for candidate in candidates:
        pos_by_text.setdefault(candidate.text, candidate.pos_type)
    missing = sorted(
        (
            MissingWord(text, pos_by_text.get(text), rank)
            for text, rank in ranks.items()
            if rank is not None
        ),
        key=lambda word: (word.frequency_rank or 0, word.text),
    )[:MAX_MISSING_WORDS]
    return CandidateSet(existing=existing, missing=missing)


# ---------------------------------------------------------------------------
# Stage 1: family
# ---------------------------------------------------------------------------


def _format_existing(existing: Sequence[ExistingSense]) -> str:
    if not existing:
        return "(none)"
    lines = []
    for sense in existing:
        linked = " [already linked]" if sense.already_linked else ""
        lines.append(f"- {sense.key}: {sense.text} ({sense.pos_type}){linked}: {sense.definition}")
    return "\n".join(lines)


def _format_missing(missing: Sequence[MissingWord]) -> str:
    if not missing:
        return "(none)"
    return "\n".join(
        f"- {word.text} ({word.pos_type or 'any'}), rank {word.frequency_rank}" for word in missing
    )


def _sense_fields(lemma: Lemma) -> Dict[str, str]:
    return {
        "word": lemma.lemma_text,
        "pos_type": lemma.pos_type,
        "disambiguation": lemma.disambiguation or "N/A",
        "definition": lemma.definition_text or "N/A",
    }


def build_family_call(lemma: Lemma, candidates: CandidateSet) -> LLMCall:
    """The stage-1 request: which shown senses link, and what is missing."""
    context = util.prompt_loader.get_context(PROMPT_CATEGORY, "family")
    template = util.prompt_loader.get_prompt(PROMPT_CATEGORY, "family")
    prompt = template.format(
        **_sense_fields(lemma),
        existing_senses=_format_existing(candidates.existing),
        missing_words=_format_missing(candidates.missing),
    )
    linked_schema = Schema(
        "LinkedSense",
        "An existing sense that belongs to this sense's family",
        {
            "id": SchemaProperty("string", "The sense id from the list, e.g. S1"),
            "confidence": SchemaProperty("number", "0.0-1.0", minimum=0.0, maximum=1.0),
        },
    )
    new_word_schema = Schema(
        "NewRelative",
        "A relative with no entry among the listed senses",
        {
            "word": SchemaProperty("string", "The relative, in its dictionary form"),
            "pos_type": SchemaProperty(
                "string", "Its part of speech", enum=list(DERIVATION_POS_TYPES)
            ),
            "definition": SchemaProperty(
                "string", "One-sentence definition of the sense matching the given sense"
            ),
            "lithuanian_translation": SchemaProperty(
                "string", "Lithuanian translation of that sense"
            ),
            "confidence": SchemaProperty("number", "0.0-1.0", minimum=0.0, maximum=1.0),
        },
    )
    schema = Schema(
        "DerivationalFamily",
        "The derivational relatives of one English word sense",
        {
            "linked_senses": SchemaProperty(
                "array", "Listed senses that are relatives", array_items_schema=linked_schema
            ),
            "new_words": SchemaProperty(
                "array", "Relatives with no listed sense", array_items_schema=new_word_schema
            ),
        },
    )
    return LLMCall(prompt=prompt, schema=schema, context=context)


def new_scan_report(candidates: CandidateSet) -> Dict[str, Any]:
    """The scan record's starting point; every list fills as the answer is applied."""
    return {
        "shown_senses": {sense.key: sense.lemma_id for sense in candidates.existing},
        "shown_missing": [word.text for word in candidates.missing],
        "linked": [],
        "staged": [],
        "already_pending": [],
        "known_form": [],
        "too_rare": [],
        "low_confidence": [],
        "conflicts": [],
        "unresolved": {},
        "unmatched": [],
    }


def _link(session: Session, lemma: Lemma, other: Lemma, report: Dict[str, Any]) -> None:
    """Link one relative, recording either the link or the conflict."""
    result = link_lemmas(
        session, [lemma.id, other.id], RELATION_TYPE_DERIVATIONAL, concept_label=lemma.lemma_text
    )
    if result.conflict:
        report["conflicts"].append({"lemma_id": other.id, "group_ids": result.conflict_group_ids})
        return
    if other.id in result.added_lemma_ids:
        report["linked"].append(
            {
                "lemma_id": other.id,
                "guid": other.guid,
                "text": other.lemma_text,
                "pos": other.pos_type,
            }
        )


def _known_form_of(session: Session, word: str) -> Optional[Dict[str, str]]:
    """The lemma that already holds ``word`` as an English form or variant, if any.

    Synonym slots count (quick is a synonym row on fast): such a word is
    covered by design, so it is reported rather than staged as a new lemma.
    A lemma's own spelling does not count, so conversion still stages: the
    verb suspect's base form must not block staging the noun suspect.
    """
    lowered = word.lower()
    form = (
        session.query(Lemma.lemma_text, DerivativeForm.grammatical_form)
        .join(DerivativeForm, DerivativeForm.lemma_id == Lemma.id)
        .filter(
            DerivativeForm.language_code == "en",
            func.lower(DerivativeForm.derivative_form_text) == lowered,
            func.lower(Lemma.lemma_text) != lowered,
        )
        .first()
    )
    if form is not None:
        return {"word": word, "lemma": form[0], "form": form[1]}
    variant = (
        session.query(Lemma.lemma_text, VariantForm.variant_kind)
        .join(VariantForm, VariantForm.lemma_id == Lemma.id)
        .filter(
            VariantForm.language_code == "en",
            func.lower(VariantForm.variant_form_text) == lowered,
            func.lower(Lemma.lemma_text) != lowered,
        )
        .first()
    )
    if variant is not None:
        return {"word": word, "lemma": variant[0], "form": f"variant/{variant[1]}"}
    return None


def _stage_new_word(
    session: Session,
    lemma: Lemma,
    item: Dict[str, Any],
    max_new_rank: Optional[int],
    report: Dict[str, Any],
) -> None:
    """Stage one relative the database lacks, unless it is known, pending or too rare."""
    word = item["word"]
    known = _known_form_of(session, word)
    if known is not None:
        report["known_form"].append(known)
        return
    if find_pending_import(session, word) is not None:
        report["already_pending"].append(word)
        return
    rank = token_rank(session, word)
    if max_new_rank is not None and (rank is None or rank > max_new_rank):
        report["too_rare"].append({"word": word, "rank": rank})
        return
    definition = str(item.get("definition") or "").strip()
    if not definition:
        report["unmatched"].append({"word": word, "reason": "no definition"})
        return
    translation = str(item.get("lithuanian_translation") or "").strip()
    pending = create_pending_import(
        session,
        english_word=word,
        definition=definition,
        disambiguation_translation=translation or definition,
        disambiguation_language=DISAMBIGUATION_LANGUAGE,
        pos_type=item["pos_type"],
        source=PENDING_IMPORT_SOURCE,
        frequency_rank=rank,
        notes=f"Derivational relative of {lemma.lemma_text} ({lemma.pos_type}, {lemma.guid})",
        target_kind=TARGET_KIND_LEMMA,
        translations={DISAMBIGUATION_LANGUAGE: translation} if translation else None,
    )
    report["staged"].append(
        {"word": word, "pos": item["pos_type"], "rank": rank, "pending_import_id": pending.id}
    )


def _clean_new_word(lemma: Lemma, raw: Any) -> Optional[Dict[str, Any]]:
    """A usable new-word answer, or None for one outside varle's scope."""
    if not isinstance(raw, dict):
        return None
    word = str(raw.get("word") or "").strip()
    pos_type = str(raw.get("pos_type") or "").strip()
    if not word or not word.isalpha() or pos_type not in DERIVATION_POS_TYPES:
        return None
    # Same part of speech is not derivational (psychology / psychologist).
    if pos_type == lemma.pos_type:
        return None
    return {**raw, "word": word, "pos_type": pos_type}


def apply_family_answer(
    session: Session,
    lemma: Lemma,
    data: Dict[str, Any],
    report: Dict[str, Any],
    min_confidence: float,
    max_new_rank: Optional[int],
) -> Dict[str, List[int]]:
    """Link and stage from the stage-1 answer; fills ``report`` in place.

    Returns:
        Relatives that exist under several senses the model was not shown,
        as ``{word: [lemma_id, ...]}`` -- the resolve stage's work.  Empty
        when the scan is finished.
    """
    shown: Dict[str, int] = report["shown_senses"]
    linked_keys = set()
    for item in data.get("linked_senses") or []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("id") or "").strip()
        if key not in shown:
            report["unmatched"].append({"id": key, "reason": "not a listed sense"})
            continue
        if float(item.get("confidence") or 0.0) < min_confidence:
            report["low_confidence"].append({"id": key, "lemma_id": shown[key]})
            continue
        other = session.get(Lemma, shown[key])
        if other is not None:
            _link(session, lemma, other, report)
            linked_keys.add(key)
    report["rejected_senses"] = sorted(set(shown) - linked_keys)

    unresolved: Dict[str, List[int]] = {}
    named: List[str] = []
    shown_ids = set(shown.values())
    for raw in data.get("new_words") or []:
        item = _clean_new_word(lemma, raw)
        if item is None:
            report["unmatched"].append({"answer": raw, "reason": "out of scope"})
            continue
        word = item["word"]
        named.append(word.lower())
        if float(item.get("confidence") or 0.0) < min_confidence:
            report["low_confidence"].append({"word": word})
            continue
        senses = (
            session.query(Lemma)
            .filter(
                func.lower(Lemma.lemma_text) == word.lower(),
                Lemma.pos_type == item["pos_type"],
                Lemma.guid.isnot(None),
            )
            .order_by(Lemma.id)
            .all()
        )
        unseen = [sense for sense in senses if sense.id not in shown_ids]
        if senses and not unseen:
            # Every sense was listed and none was chosen: nothing to add.
            continue
        if len(senses) == 1:
            _link(session, lemma, senses[0], report)
        elif senses:
            unresolved[word] = [sense.id for sense in unseen]
        else:
            _stage_new_word(session, lemma, item, max_new_rank, report)
    report["unnamed_missing"] = [
        text for text in report["shown_missing"] if text.lower() not in named
    ]
    report["unresolved"] = unresolved
    return unresolved


# ---------------------------------------------------------------------------
# Stage 2: resolve
# ---------------------------------------------------------------------------


def build_resolve_call(
    session: Session, lemma: Lemma, unresolved: Dict[str, List[int]]
) -> tuple[LLMCall, Dict[str, int]]:
    """The stage-2 request, and the ``{key: lemma_id}`` map it lists."""
    keyed: Dict[str, int] = {}
    lines: List[str] = []
    for lemma_ids in unresolved.values():
        for lemma_id in lemma_ids:
            sense = session.get(Lemma, lemma_id)
            if sense is None:
                continue
            key = f"R{len(keyed) + 1}"
            keyed[key] = sense.id
            lines.append(f"- {key}: {sense.lemma_text} ({sense.pos_type}): {sense.definition_text}")
    context = util.prompt_loader.get_context(PROMPT_CATEGORY, "resolve")
    template = util.prompt_loader.get_prompt(PROMPT_CATEGORY, "resolve")
    prompt = template.format(**_sense_fields(lemma), relative_senses="\n".join(lines) or "(none)")
    match_schema = Schema(
        "MatchingSense",
        "A relative's sense that corresponds to the given sense",
        {
            "id": SchemaProperty("string", "The sense id from the list, e.g. R1"),
            "confidence": SchemaProperty("number", "0.0-1.0", minimum=0.0, maximum=1.0),
        },
    )
    schema = Schema(
        "ResolvedRelatives",
        "Which relative senses match the given sense",
        {
            "matching_senses": SchemaProperty(
                "array", "Matching sense ids", array_items_schema=match_schema
            )
        },
    )
    return LLMCall(prompt=prompt, schema=schema, context=context), keyed


def apply_resolve_answer(
    session: Session,
    lemma: Lemma,
    data: Dict[str, Any],
    keyed: Dict[str, int],
    report: Dict[str, Any],
    min_confidence: float,
) -> None:
    """Link the relative senses the model matched; fills ``report`` in place."""
    for item in data.get("matching_senses") or []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("id") or "").strip()
        if key not in keyed:
            report["unmatched"].append({"id": key, "reason": "not a listed relative sense"})
            continue
        if float(item.get("confidence") or 0.0) < min_confidence:
            report["low_confidence"].append({"id": key, "lemma_id": keyed[key]})
            continue
        other = session.get(Lemma, keyed[key])
        if other is not None:
            _link(session, lemma, other, report)


def finish_scan(
    session: Session, lemma: Lemma, report: Dict[str, Any], model: str, via: str
) -> str:
    """Record the scan and return a one-line summary."""
    record_derivation_scan(session, lemma.id, lemma.guid, {**report, "model": model, "via": via})
    summary = f"{len(report['linked'])} linked, {len(report['staged'])} staged"
    if report["conflicts"]:
        summary += f", {len(report['conflicts'])} group conflict(s)"
    return summary
