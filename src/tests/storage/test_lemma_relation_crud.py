"""CRUD for lemma relation groups, and varle's derivation-scan log entries."""

from __future__ import annotations

import json
from typing import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import storage.models  # noqa: F401 -- register every model before create_all
from storage.crud.lemma import add_lemma
from storage.crud.lemma_relation import get_group_lemma_ids, get_relation_group, link_lemmas
from storage.crud.operation_log import (
    DERIVATION_SCAN_OPERATION,
    get_derivation_scanned_lemma_ids,
    has_derivation_scan_record,
    record_derivation_scan,
)
from storage.models.lemma_relation import (
    RELATION_TYPE_DERIVATIONAL,
    RELATION_TYPE_SYNONYM,
    LemmaRelationGroup,
)
from storage.models.operation_log import OperationLog
from storage.models.schema import Base, Lemma


@pytest.fixture()
def session() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as active:
        yield active


def _lemma(session: Session, text: str, pos_type: str = "noun") -> Lemma:
    return add_lemma(
        session,
        lemma_text=text,
        definition_text=f"a {text}",
        pos_type=pos_type,
        auto_generate_guid=False,
    )


def test_link_creates_group(session: Session) -> None:
    noun = _lemma(session, "speculation")
    verb = _lemma(session, "speculate", "verb")

    result = link_lemmas(session, [noun.id, verb.id], RELATION_TYPE_DERIVATIONAL, "speculate")

    assert result.created
    assert result.group is not None
    assert result.group.concept_label == "speculate"
    assert sorted(result.added_lemma_ids) == sorted([noun.id, verb.id])
    assert get_group_lemma_ids(session, result.group.id) == sorted([noun.id, verb.id])
    group = get_relation_group(session, verb.id, RELATION_TYPE_DERIVATIONAL)
    assert group is not None and group.id == result.group.id


def test_link_joins_existing_group_and_keeps_label(session: Session) -> None:
    noun = _lemma(session, "speculation")
    verb = _lemma(session, "speculate", "verb")
    adjective = _lemma(session, "speculative", "adjective")
    first = link_lemmas(session, [noun.id, verb.id], RELATION_TYPE_DERIVATIONAL, "speculate")

    second = link_lemmas(
        session, [adjective.id, noun.id], RELATION_TYPE_DERIVATIONAL, "speculative"
    )

    assert not second.created
    assert second.group is not None and first.group is not None
    assert second.group.id == first.group.id
    assert second.group.concept_label == "speculate"
    assert second.added_lemma_ids == [adjective.id]
    assert session.query(LemmaRelationGroup).count() == 1


def test_relinking_is_a_no_op(session: Session) -> None:
    noun = _lemma(session, "speculation")
    verb = _lemma(session, "speculate", "verb")
    link_lemmas(session, [noun.id, verb.id], RELATION_TYPE_DERIVATIONAL, "speculate")

    again = link_lemmas(session, [verb.id, noun.id], RELATION_TYPE_DERIVATIONAL, "speculate")

    assert not again.created
    assert again.added_lemma_ids == []
    assert not again.conflict


def test_two_groups_conflict_and_change_nothing(session: Session) -> None:
    quick = _lemma(session, "quick", "adjective")
    quickly = _lemma(session, "quickly", "adverb")
    slow = _lemma(session, "slow", "adjective")
    slowly = _lemma(session, "slowly", "adverb")
    link_lemmas(session, [quick.id, quickly.id], RELATION_TYPE_DERIVATIONAL, "quick")
    link_lemmas(session, [slow.id, slowly.id], RELATION_TYPE_DERIVATIONAL, "slow")

    result = link_lemmas(session, [quick.id, slow.id], RELATION_TYPE_DERIVATIONAL, "quick")

    assert result.conflict
    assert result.group is None
    assert len(result.conflict_group_ids) == 2
    quick_group = get_relation_group(session, quick.id, RELATION_TYPE_DERIVATIONAL)
    assert quick_group is not None
    assert get_group_lemma_ids(session, quick_group.id) == sorted([quick.id, quickly.id])


def test_relation_types_are_independent(session: Session) -> None:
    quick = _lemma(session, "quick", "adjective")
    swift = _lemma(session, "swift", "adjective")
    quickly = _lemma(session, "quickly", "adverb")
    link_lemmas(session, [quick.id, swift.id], RELATION_TYPE_SYNONYM, "quick")

    result = link_lemmas(session, [quick.id, quickly.id], RELATION_TYPE_DERIVATIONAL, "quick")

    assert result.created
    assert not result.conflict
    assert session.query(LemmaRelationGroup).count() == 2


def test_link_needs_two_distinct_lemmas(session: Session) -> None:
    noun = _lemma(session, "speculation")

    with pytest.raises(ValueError):
        link_lemmas(session, [noun.id, noun.id], RELATION_TYPE_DERIVATIONAL, "speculation")


def test_link_does_not_commit(session: Session) -> None:
    noun = _lemma(session, "speculation")
    verb = _lemma(session, "speculate", "verb")
    session.commit()

    link_lemmas(session, [noun.id, verb.id], RELATION_TYPE_DERIVATIONAL, "speculate")
    session.rollback()

    assert session.query(LemmaRelationGroup).count() == 0


def test_derivation_scan_record_round_trip(session: Session) -> None:
    scanned = _lemma(session, "speculation")
    other = _lemma(session, "speculate", "verb")
    assert not has_derivation_scan_record(session, scanned.id)

    record_derivation_scan(session, scanned.id, None, {"linked": [], "staged": []})

    assert has_derivation_scan_record(session, scanned.id)
    assert not has_derivation_scan_record(session, other.id)
    assert get_derivation_scanned_lemma_ids(session) == {scanned.id}
    entry = session.query(OperationLog).filter_by(operation_type=DERIVATION_SCAN_OPERATION).one()
    # An empty scan is still recorded, with its empty lists.
    assert json.loads(entry.fact) == {"linked": [], "staged": []}


def test_similar_meaning_overlap_and_edit(session: Session) -> None:
    from storage.crud.lemma_relation import save_similar_meaning, similar_meaning_guids
    from storage.models.lemma_relation import RELATION_TYPE_SIMILAR_MEANING

    boat, ship, ferry, yacht = [
        _lemma(session, text) for text in ("boat", "ship", "ferry", "yacht")
    ]
    boat.guid, ship.guid, ferry.guid, yacht.guid = "N4", "N3", "N2", "N1"
    first = link_lemmas(session, [boat.id, ship.id], RELATION_TYPE_SIMILAR_MEANING, "boats")
    assert first.group is not None
    link_lemmas(session, [boat.id, yacht.id], RELATION_TYPE_SIMILAR_MEANING, "boats")
    link_lemmas(session, [ship.id, ferry.id, yacht.id], RELATION_TYPE_SIMILAR_MEANING, "ships")
    link_lemmas(session, [boat.id, ferry.id], RELATION_TYPE_SYNONYM, "unrelated")
    assert similar_meaning_guids(session) == {
        "N4": ["N1", "N3"],
        "N3": ["N1", "N2", "N4"],
        "N2": ["N1", "N3"],
        "N1": ["N2", "N3", "N4"],
    }
    save_similar_meaning(session, "boats", [boat.id, ship.id], group_id=first.group.id)
    assert similar_meaning_guids(session)["N4"] == ["N3"]
    with pytest.raises(ValueError, match="already"):
        save_similar_meaning(session, "ships", [boat.id, ship.id])


def test_invalid_similar_meaning(session: Session) -> None:
    from storage.crud.lemma_relation import save_similar_meaning

    noun = _lemma(session, "cap")
    verb = _lemma(session, "cover", "verb")
    noun.guid, verb.guid = "N1", "V1"
    with pytest.raises(ValueError, match="part of speech"):
        save_similar_meaning(session, "covers", [noun.id, verb.id])
    with pytest.raises(ValueError, match="two distinct"):
        save_similar_meaning(session, "covers", [noun.id, noun.id])
    assert session.query(LemmaRelationGroup).count() == 0
