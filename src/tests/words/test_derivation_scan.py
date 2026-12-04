"""Varle's per-sense derivation scan, run through its staged job with a fake model."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, cast

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import storage.models  # noqa: F401 -- register every model before create_all
from clients.unified_client import UnifiedLLMClient
from storage.crud.lemma import add_lemma
from storage.crud.lemma_relation import get_group_lemma_ids, get_relation_group
from storage.crud.operation_log import DERIVATION_SCAN_OPERATION
from storage.models.imports import PendingImport
from storage.models.lemma_relation import RELATION_TYPE_DERIVATIONAL
from storage.models.operation_log import OperationLog
from storage.models.schema import Base, DerivativeForm, Lemma, WordToken
from words.derivations.scan import find_candidates
from workqueue.handlers.words.derivations import VARLE_JOB, derivation_state
from workqueue.llm_batch import run_inline


@dataclass
class _Response:
    structured_data: Dict[str, Any]


class _FakeClient:
    """Answers each generate_chat call with the next canned answer."""

    def __init__(self, answers: List[Dict[str, Any]]) -> None:
        self.answers = list(answers)
        self.prompts: List[str] = []

    def generate_chat(self, model: str, prompt: str, **_: Any) -> _Response:
        self.prompts.append(prompt)
        return _Response(self.answers.pop(0))


@pytest.fixture()
def session() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as active:
        yield active


def _lemma(session: Session, text: str, pos_type: str, guid: str, definition: str = "") -> Lemma:
    lemma = add_lemma(
        session,
        lemma_text=text,
        definition_text=definition or f"a sense of {text}",
        pos_type=pos_type,
        auto_generate_guid=False,
    )
    lemma.guid = guid
    session.flush()
    return lemma


def _token(session: Session, token: str, rank: int) -> None:
    session.add(WordToken(token=token, language_code="en", frequency_rank=rank))
    session.flush()


def _run(session: Session, lemma: Lemma, client: _FakeClient, **state: Any) -> Any:
    return run_inline(
        session,
        VARLE_JOB,
        [derivation_state(lemma.id, **state)],
        cast(UnifiedLLMClient, client),
        "fake-model",
    )[0]


def _scan_fact(session: Session, lemma: Lemma) -> Dict[str, Any]:
    entry = (
        session.query(OperationLog)
        .filter_by(operation_type=DERIVATION_SCAN_OPERATION, lemma_id=lemma.id)
        .one()
    )
    return dict(json.loads(entry.fact))


def test_candidates_split_existing_senses_and_missing_words(session: Session) -> None:
    noun = _lemma(session, "speculation", "noun", "N01_001")
    verb = _lemma(session, "speculate", "verb", "V01_001")
    _token(session, "speculative", 9000)
    # Two rule steps away (via speculate): left for the model to name.
    _token(session, "speculator", 30000)

    candidates = find_candidates(session, noun)

    assert [(sense.lemma_id, sense.key) for sense in candidates.existing] == [(verb.id, "S1")]
    assert [(word.text, word.frequency_rank) for word in candidates.missing] == [
        ("speculative", 9000)
    ]


def test_spelling_with_a_lemma_or_form_is_not_missing(session: Session) -> None:
    noun = _lemma(session, "speculation", "noun", "N01_001")
    _lemma(session, "speculate", "verb", "V01_001")
    # The verb's own token, ranked: still not "missing", because it is a lemma.
    session.query(WordToken).filter_by(token="speculate").update({"frequency_rank": 5000})

    candidates = find_candidates(session, noun)

    assert "speculate" not in {word.text for word in candidates.missing}


def test_scan_links_existing_and_stages_missing(session: Session) -> None:
    noun = _lemma(session, "speculation", "noun", "N01_001")
    verb = _lemma(session, "speculate", "verb", "V01_001")
    _token(session, "speculative", 9000)
    client = _FakeClient(
        [
            {
                "linked_senses": [{"id": "S1", "confidence": 0.95}],
                "new_words": [
                    {
                        "word": "speculative",
                        "pos_type": "adjective",
                        "definition": "Based on guesses rather than knowledge.",
                        "lithuanian_translation": "spekuliatyvus",
                        "confidence": 0.9,
                    }
                ],
            }
        ]
    )

    outcome = _run(session, noun, client)

    assert outcome.status == "written"
    group = get_relation_group(session, noun.id, RELATION_TYPE_DERIVATIONAL)
    assert group is not None
    assert get_group_lemma_ids(session, group.id) == sorted([noun.id, verb.id])
    pending = session.query(PendingImport).one()
    assert (pending.english_word, pending.pos_type, pending.source) == (
        "speculative",
        "adjective",
        "varle",
    )
    assert pending.frequency_rank == 9000
    assert pending.disambiguation_translation == "spekuliatyvus"
    fact = _scan_fact(session, noun)
    assert [item["lemma_id"] for item in fact["linked"]] == [verb.id]
    assert fact["model"] == "fake-model"


def test_empty_scan_is_recorded_and_not_repeated(session: Session) -> None:
    noun = _lemma(session, "speculation", "noun", "N01_001")
    _lemma(session, "speculate", "verb", "V01_001")
    client = _FakeClient([{"linked_senses": [], "new_words": []}])

    first = _run(session, noun, client)
    second = _run(session, noun, client)

    assert first.status == "skipped"
    fact = _scan_fact(session, noun)
    assert fact["linked"] == [] and fact["staged"] == []
    assert fact["rejected_senses"] == ["S1"]
    assert (second.status, second.detail) == ("skipped", "already scanned")
    assert len(client.prompts) == 1


def test_rescan_runs_again(session: Session) -> None:
    noun = _lemma(session, "speculation", "noun", "N01_001")
    client = _FakeClient([{"linked_senses": [], "new_words": []}] * 2)

    _run(session, noun, client)
    _run(session, noun, client, rescan=True)

    assert len(client.prompts) == 2


def test_low_confidence_and_out_of_scope_answers_change_nothing(session: Session) -> None:
    noun = _lemma(session, "speculation", "noun", "N01_001")
    _lemma(session, "speculate", "verb", "V01_001")
    client = _FakeClient(
        [
            {
                "linked_senses": [{"id": "S1", "confidence": 0.4}, {"id": "S9", "confidence": 1.0}],
                "new_words": [
                    # Same part of speech: not derivational.
                    {
                        "word": "speculator",
                        "pos_type": "noun",
                        "definition": "One who speculates.",
                        "lithuanian_translation": "spekuliantas",
                        "confidence": 0.9,
                    },
                    {
                        "word": "speculative",
                        "pos_type": "adjective",
                        "definition": "Based on guesses.",
                        "lithuanian_translation": "spekuliatyvus",
                        "confidence": 0.3,
                    },
                ],
            }
        ]
    )

    outcome = _run(session, noun, client)

    assert outcome.status == "skipped"
    assert get_relation_group(session, noun.id, RELATION_TYPE_DERIVATIONAL) is None
    assert session.query(PendingImport).count() == 0
    fact = _scan_fact(session, noun)
    assert len(fact["low_confidence"]) == 2
    assert {item.get("reason") for item in fact["unmatched"]} == {
        "not a listed sense",
        "out of scope",
    }


def test_too_rare_relatives_are_recorded_not_staged(session: Session) -> None:
    noun = _lemma(session, "speculation", "noun", "N01_001")
    _token(session, "speculative", 40000)
    client = _FakeClient(
        [
            {
                "linked_senses": [],
                "new_words": [
                    {
                        "word": "speculative",
                        "pos_type": "adjective",
                        "definition": "Based on guesses.",
                        "lithuanian_translation": "spekuliatyvus",
                        "confidence": 0.9,
                    }
                ],
            }
        ]
    )

    _run(session, noun, client, max_new_rank=20000)

    assert session.query(PendingImport).count() == 0
    assert _scan_fact(session, noun)["too_rare"] == [{"word": "speculative", "rank": 40000}]


def test_relative_with_several_unshown_senses_is_resolved_in_stage_two(session: Session) -> None:
    # "destruction" is a relative the suffix rules cannot spell from "destroy".
    verb = _lemma(session, "destroy", "verb", "V02_001", "to damage something beyond repair")
    act = _lemma(session, "destruction", "noun", "N02_001", "the act of destroying something")
    _lemma(session, "destruction", "noun", "N02_002", "a cause of ruin")
    client = _FakeClient(
        [
            {
                "linked_senses": [],
                "new_words": [
                    {
                        "word": "destruction",
                        "pos_type": "noun",
                        "definition": "The act of destroying something.",
                        "lithuanian_translation": "sunaikinimas",
                        "confidence": 0.95,
                    }
                ],
            },
            {"matching_senses": [{"id": "R1", "confidence": 0.9}]},
        ]
    )

    outcome = _run(session, verb, client)

    assert outcome.status == "written"
    assert len(client.prompts) == 2
    assert "R1: destruction (noun): the act of destroying something" in client.prompts[1]
    group = get_relation_group(session, verb.id, RELATION_TYPE_DERIVATIONAL)
    assert group is not None
    assert get_group_lemma_ids(session, group.id) == sorted([verb.id, act.id])
    assert session.query(PendingImport).count() == 0


def test_relative_with_one_unshown_sense_links_directly(session: Session) -> None:
    verb = _lemma(session, "destroy", "verb", "V02_001")
    noun = _lemma(session, "destruction", "noun", "N02_001")
    client = _FakeClient(
        [
            {
                "linked_senses": [],
                "new_words": [
                    {
                        "word": "destruction",
                        "pos_type": "noun",
                        "definition": "The act of destroying.",
                        "lithuanian_translation": "sunaikinimas",
                        "confidence": 0.95,
                    }
                ],
            }
        ]
    )

    _run(session, verb, client)

    assert len(client.prompts) == 1
    group = get_relation_group(session, verb.id, RELATION_TYPE_DERIVATIONAL)
    assert group is not None
    assert get_group_lemma_ids(session, group.id) == sorted([verb.id, noun.id])


def test_uncurated_and_function_words_are_skipped(session: Session) -> None:
    uncurated = add_lemma(
        session,
        lemma_text="speculation",
        definition_text="x",
        pos_type="noun",
        auto_generate_guid=False,
    )
    pronoun = _lemma(session, "they", "pronoun", "P01_001")
    client = _FakeClient([])

    assert _run(session, uncurated, client).status == "skipped"
    assert _run(session, pronoun, client).status == "skipped"
    assert client.prompts == []


def _new_word_answer(word: str, pos_type: str) -> Dict[str, Any]:
    return {
        "linked_senses": [],
        "new_words": [
            {
                "word": word,
                "pos_type": pos_type,
                "definition": f"A sense of {word}.",
                "lithuanian_translation": "x",
                "confidence": 0.9,
            }
        ],
    }


def test_synonym_slot_is_reported_not_staged(session: Session) -> None:
    quickly = _lemma(session, "quickly", "adverb", "D01_001")
    fast = _lemma(session, "fast", "adjective", "A01_002")
    session.add(
        DerivativeForm(
            lemma_id=fast.id,
            derivative_form_text="quick",
            language_code="en",
            grammatical_form="synonym",
            is_base_form=False,
            verified=False,
        )
    )
    session.flush()

    _run(session, quickly, _FakeClient([_new_word_answer("quick", "adjective")]))

    assert session.query(PendingImport).count() == 0
    assert _scan_fact(session, quickly)["known_form"] == [
        {"word": "quick", "lemma": "fast", "form": "synonym"}
    ]


def test_conversion_to_a_new_part_of_speech_is_staged(session: Session) -> None:
    # The verb's own base form "suspect" must not block staging the noun.
    verb = _lemma(session, "suspect", "verb", "V03_001")

    _run(session, verb, _FakeClient([_new_word_answer("suspect", "noun")]))

    pending = session.query(PendingImport).one()
    assert (pending.english_word, pending.pos_type) == ("suspect", "noun")


def test_workqueue_handler_runs_the_scan(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from workqueue.registry import TASK_HANDLERS
    from workqueue.task_queue import TaskType

    noun = _lemma(session, "speculation", "noun", "N01_001")
    verb = _lemma(session, "speculate", "verb", "V01_001")
    client = _FakeClient([{"linked_senses": [{"id": "S1", "confidence": 0.9}], "new_words": []}])
    monkeypatch.setattr(
        "workqueue.tools.build_default_config", lambda: SimpleNamespace(model="queue-model")
    )
    monkeypatch.setattr(
        "clients.unified_client.UnifiedLLMClient.from_config", lambda config: client
    )
    handler = TASK_HANDLERS[TaskType.WORDS_DERIVATIONS]

    result = handler(
        session, {"schema_version": 1, "lemma_id": noun.id, "source_component": "agents.varle"}
    )

    assert result.startswith("written: 1 linked")
    group = get_relation_group(session, noun.id, RELATION_TYPE_DERIVATIONAL)
    assert group is not None
    assert get_group_lemma_ids(session, group.id) == sorted([noun.id, verb.id])
    assert _scan_fact(session, noun)["model"] == "queue-model"
