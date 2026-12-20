"""Read-only request planning and serializable manifests for delayed answers."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Sequence

from sqlalchemy.orm import Session

from agents.lape2.catalog import CATALOG, SPECS, FactSpec, Kind
from langtools.es.gender import has_regional_gender
from storage.models.grammar_fact import GrammarFact
from storage.models.lemma_fact import LemmaFact
from storage.models.schema import Lemma
from storage.models.uncertain_llm_result import UncertainLLMResult
from storage.translation_helpers import (
    get_all_definitions,
    get_all_translation_disambiguations,
    get_all_translations,
    get_translation,
)

# 2: Question.list_valued.  3: RequestPlan.copies.
PLAN_VERSION = 3

# A variety asked through its main variety when both use the same word: the
# same Spanish word has the same gender, countability, reflexivity and
# participle on both sides of the Atlantic.  The copy is a row of the
# variety's own, written by apply_answers -- never a runtime fallback.
COPY_FROM = {"es-419": "es"}


def question_key(fact_type: str, language_code: str | None) -> str:
    return f"{language_code or 'concept'}__{fact_type}"


@dataclass(frozen=True)
class Question:
    fact_type: str
    language_code: str | None
    kind: Kind
    instruction: str
    values: tuple[str, ...]
    list_valued: bool = False

    @property
    def key(self) -> str:
        return question_key(self.fact_type, self.language_code)

    @property
    def completion_type(self) -> str:
        return f"{self.fact_type}_status" if self.kind == "override" else self.fact_type


@dataclass(frozen=True)
class RequestPlan:
    lemma_id: int
    source: dict[str, Any]
    known: dict[str, str]
    questions: tuple[Question, ...]
    uncertain: tuple[str, ...] = ()
    #: Question keys (``es-419__countability``) to fill by copying the main
    #: variety's value after the answers land, instead of asking (COPY_FROM).
    copies: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"version": PLAN_VERSION, **asdict(self)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RequestPlan:
        # Older manifests (batches still in flight) have no list-valued
        # questions (v1) or copies (v1-2), so the field defaults read them.
        if data.get("version") not in (1, 2, PLAN_VERSION):
            raise ValueError("Unsupported Lape2 request plan version")
        return cls(
            lemma_id=data["lemma_id"],
            source=data["source"],
            known=data["known"],
            questions=tuple(
                Question(**{**item, "values": tuple(item["values"])}) for item in data["questions"]
            ),
            uncertain=tuple(data["uncertain"]),
            copies=tuple(data.get("copies", ())),
        )


def source_snapshot(session: Session, lemma: Lemma, languages: Sequence[str]) -> dict[str, Any]:
    translations = get_all_translations(session, lemma)
    if "en" in languages:
        translations["en"] = get_translation(session, lemma, "en")
    definitions = get_all_definitions(session, lemma)
    disambiguations = get_all_translation_disambiguations(session, lemma)
    return {
        "guid": lemma.guid,
        "word": lemma.lemma_text,
        "definition": lemma.definition_text,
        "disambiguation": lemma.disambiguation,
        "pos_type": lemma.pos_type,
        "pos_subtype": lemma.pos_subtype,
        "translations": {
            language: translations.get(language) for language in sorted(set(languages))
        },
        "translation_definitions": {
            language: definitions.get(language) for language in sorted(set(languages))
        },
        "translation_disambiguations": {
            language: disambiguations.get(language) for language in sorted(set(languages))
        },
    }


def stored_values(session: Session, lemma_id: int) -> dict[str, str]:
    grammar = session.query(GrammarFact).filter(GrammarFact.lemma_id == lemma_id).all()
    concepts = session.query(LemmaFact).filter(LemmaFact.lemma_id == lemma_id).all()
    return {
        **{
            question_key(row.fact_type, row.language_code): row.fact_value
            for row in grammar
            if row.fact_value and row.fact_value.strip()
        },
        **{
            question_key(row.fact_type, None): row.fact_value
            for row in concepts
            if row.fact_value and row.fact_value.strip()
        },
    }


def plan_request(
    session: Session,
    lemma: Lemma,
    languages: Sequence[str],
    *,
    facts: Sequence[str] | None = None,
    retry_uncertain: bool = False,
) -> RequestPlan:
    """Plan every applicable missing question; never load a client or write data.

    An override is complete only with its status and, when needed, its value.
    Existing overrides without a status are checked without being overwritten.

    A variety in COPY_FROM that uses the same word as its main variety is not
    asked: it goes in ``copies``, and the main variety is asked instead when
    its own value is missing (even if it was not among ``languages``).  When
    the words differ, both are asked.
    """
    if facts is not None and set(facts) - CATALOG.keys():
        raise ValueError(f"Unknown facts: {sorted(set(facts) - CATALOG.keys())}")
    selected = set(facts) if facts is not None else set(CATALOG)
    # A filtered form check still needs its classifications to distinguish
    # absent slots from irregular forms. Ask for missing prerequisites together.
    if "plural" in selected:
        selected.add("number_type")
    if selected & {"comparative", "superlative"}:
        selected.add("gradability")
    requested = sorted(set(languages))
    # A copied variety's main variety joins the request even when not asked
    # for: its translation decides whether to copy, and its fact may be asked.
    snapshot_languages = sorted(
        {*requested, *(COPY_FROM[language] for language in requested if language in COPY_FROM)}
    )
    source = source_snapshot(session, lemma, snapshot_languages)
    existing = stored_values(session, lemma.id)
    uncertain_questions = {
        (row.topic, row.language_code)
        for row in session.query(UncertainLLMResult).filter_by(lemma_id=lemma.id).all()
    }
    known = {
        identifier: value
        for identifier, value in existing.items()
        if identifier.split("__", 1)[0] in {*snapshot_languages, "concept"}
    }

    def is_missing(spec: FactSpec, language_code: str | None) -> bool:
        if not spec.applies(lemma.pos_type, language_code):
            return False
        if language_code is not None and not _translation(source, language_code):
            return False
        completion = existing.get(question_key(spec.completion_type, language_code))
        return not (
            completion
            and (
                spec.kind != "override"
                or (
                    completion in ("regular", "not_applicable")
                    or (
                        completion == "override"
                        and question_key(spec.fact_type, language_code) in existing
                    )
                )
            )
        )

    questions: list[Question] = []
    uncertain: list[str] = []
    copies: list[str] = []
    for spec in SPECS:
        if spec.fact_type not in selected:
            continue
        targets: list[str | None] = [None]
        if spec.kind != "concept":
            targets = list(snapshot_languages)
        pending = [language_code for language_code in targets if is_missing(spec, language_code)]
        copied = [
            language_code
            for language_code in pending
            if language_code in requested
            and copies_from_main(spec, lemma.pos_type, source, language_code)
        ]
        # A main variety the request did not name is asked only for the facts
        # a copy needs from it.
        needed_mains = {COPY_FROM[str(language_code)] for language_code in copied}
        for language_code in pending:
            if language_code in copied:
                copies.append(question_key(spec.fact_type, language_code))
                continue
            if (
                language_code is not None
                and language_code not in requested
                and language_code not in needed_mains
            ):
                continue
            if (spec.completion_type, language_code) in uncertain_questions:
                uncertain.append(question_key(spec.fact_type, language_code))
                if not retry_uncertain:
                    continue
            questions.append(
                Question(
                    spec.fact_type,
                    language_code,
                    spec.kind,
                    spec.instruction,
                    spec.allowed_values(language_code),
                    spec.list_valued,
                )
            )
    return RequestPlan(lemma.id, source, known, tuple(questions), tuple(uncertain), tuple(copies))


def _translation(source: dict[str, Any], language_code: str) -> str:
    return (source["translations"].get(language_code) or "").strip()


def copies_from_main(
    spec: FactSpec, pos_type: str, source: dict[str, Any], language_code: str | None
) -> bool:
    """Whether this variety's fact is copied from its main variety, not asked.

    Only when both varieties use the same word.  A word whose gender is known
    to differ between them (el/la radio) is still asked directly.
    """
    main = COPY_FROM.get(str(language_code))
    if main is None or language_code is None or not spec.applies(pos_type, main):
        return False
    word = _translation(source, language_code)
    if not word or word != _translation(source, main):
        return False
    return not (spec.fact_type == "grammatical_gender" and has_regional_gender(word))
