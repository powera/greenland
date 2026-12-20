"""Contracts shared by lemma work finders and word capability tasks."""

from __future__ import annotations

import json

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from agents.lape2.catalog import supported_languages
from agents.lape2.cli import enqueue_grammar_fact_work
from agents.sernas.cli import enqueue_sernas_work
from agents.varle.cli import enqueue_derivation_work
from agents.vilkas.cli import enqueue_vilkas_work
from words.translation_workflow import enqueue_translation_population
from storage.models.schema import BarsukasTask, Base, Lemma
from workqueue.handlers.words.lape2 import grammar_facts_state
from workqueue.task_queue import TaskStatus, TaskType


def _session_with_noun() -> tuple[Engine, Session, Lemma]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    lemma = Lemma(
        lemma_text="dog",
        definition_text="a domesticated canine",
        pos_type="noun",
        guid="N00_012",
    )
    session.add(lemma)
    session.commit()
    return engine, session, lemma


def test_lemma_finders_enqueue_canonical_keys_and_payloads() -> None:
    engine, session, lemma = _session_with_noun()
    try:
        enqueue_translation_population(session, [lemma], ["fr", "es"])
        enqueue_vilkas_work(session, [lemma], "en-noun-forms")
        enqueue_sernas_work(session, [lemma], ["en"])

        tasks = session.query(BarsukasTask).order_by(BarsukasTask.id).all()
        assert [task.task_type for task in tasks] == [
            TaskType.WORDS_TRANSLATIONS,
            TaskType.WORDS_FORMS,
            TaskType.WORDS_SYNONYMS,
        ]
        assert all(task.dedup_key and task.dedup_key.startswith(task.task_type) for task in tasks)
        assert all(
            animal_name not in (task.dedup_key or "")
            for task in tasks
            for animal_name in ("voras", "vilkas", "sernas")
        )

        payloads = [json.loads(task.payload or "{}") for task in tasks]
        assert payloads[0]["languages"] == ["fr", "es"]
        assert payloads[1]["language_code"] == "en"
        assert payloads[2]["language_code"] == "en"
        assert all(payload["lemma_id"] == lemma.id for payload in payloads)
        assert all("lang_code" not in payload for payload in payloads)
        assert all("lemma_guid" not in payload for payload in payloads)
    finally:
        session.close()
        engine.dispose()


def test_lemma_finders_recognize_active_legacy_dedup_keys() -> None:
    engine, session, lemma = _session_with_noun()
    try:
        session.add_all(
            [
                BarsukasTask(
                    task_type=TaskType.WORDS_TRANSLATIONS,
                    target_type="lemma",
                    target_id=lemma.id,
                    dedup_key=f"voras_populate_{lemma.id}",
                    status=TaskStatus.PENDING,
                ),
                BarsukasTask(
                    task_type=TaskType.WORDS_FORMS,
                    target_type="lemma",
                    target_id=lemma.id,
                    dedup_key=f"vilkas_en_noun_{lemma.id}",
                    status=TaskStatus.PENDING,
                ),
                BarsukasTask(
                    task_type=TaskType.WORDS_SYNONYMS,
                    target_type="lemma",
                    target_id=lemma.id,
                    dedup_key=f"sernas_{lemma.id}_en_all",
                    status=TaskStatus.PENDING,
                ),
            ]
        )
        session.commit()

        assert enqueue_translation_population(session, [lemma], ["fr"])["enqueued"] == 0
        assert enqueue_vilkas_work(session, [lemma], "en-noun-forms")["enqueued"] == 0
        assert enqueue_sernas_work(session, [lemma], ["en"])["enqueued"] == 0
        assert session.query(BarsukasTask).count() == 3
    finally:
        session.close()
        engine.dispose()


def test_lape2_enqueues_one_grammar_fact_task_per_lemma() -> None:
    engine, session, lemma = _session_with_noun()
    try:
        # Different filters for the same lemma still share one task: one
        # request per lemma, like LAPE2_JOB's item key.
        first = enqueue_grammar_fact_work(
            session, [grammar_facts_state(lemma.id, ["fr"], ["grammatical_gender"])]
        )
        second = enqueue_grammar_fact_work(session, [grammar_facts_state(lemma.id, ["de"])])

        assert (first["enqueued"], second["enqueued"], second["skipped"]) == (1, 0, 1)
        task = session.query(BarsukasTask).one()
        assert task.task_type == TaskType.WORDS_GRAMMAR_FACTS
        assert task.dedup_key == f"{TaskType.WORDS_GRAMMAR_FACTS}:{lemma.id}"
        assert "lape" not in (task.dedup_key or "")
        payload = json.loads(task.payload or "{}")
        assert payload["lemma_id"] == lemma.id
        assert payload["languages"] == ["fr"]
        assert payload["facts"] == ["grammatical_gender"]
        assert "lemma_guid" not in payload
    finally:
        session.close()
        engine.dispose()


def test_grammar_facts_state_defaults_to_every_supported_language() -> None:
    state = grammar_facts_state(7)
    assert state["languages"] == supported_languages()
    assert state["facts"] is None


def test_varle_enqueues_canonical_derivation_tasks_once() -> None:
    engine, session, lemma = _session_with_noun()
    try:
        first = enqueue_derivation_work(session, [lemma], max_new_rank=30000)
        second = enqueue_derivation_work(session, [lemma], max_new_rank=30000)

        assert (first["enqueued"], second["enqueued"], second["skipped"]) == (1, 0, 1)
        task = session.query(BarsukasTask).one()
        assert task.task_type == TaskType.WORDS_DERIVATIONS
        assert task.dedup_key == f"{TaskType.WORDS_DERIVATIONS}:{lemma.id}"
        assert "varle" not in (task.dedup_key or "")
        payload = json.loads(task.payload or "{}")
        assert payload["lemma_id"] == lemma.id
        assert payload["max_new_rank"] == 30000
        assert "lemma_guid" not in payload
    finally:
        session.close()
        engine.dispose()
