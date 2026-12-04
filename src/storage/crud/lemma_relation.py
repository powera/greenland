"""CRUD for lemma relation groups (``storage.models.lemma_relation``).

A lemma belongs to at most one group of a given ``relation_type``.  The model
leaves that to application logic, and :func:`link_lemmas` is where it is kept:
linking lemmas that already sit in two different groups is reported as a
conflict and changes nothing, because merging word families is a call for a
person, not a scan.

Helpers flush but never commit; the caller owns the transaction.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence

from sqlalchemy.orm import Session

from storage.models.lemma_relation import LemmaRelationGroup, LemmaRelationMember


@dataclass
class LinkResult:
    """What :func:`link_lemmas` did.

    Attributes:
        group: The group the lemmas now share; None on a conflict.
        created: Whether ``group`` was created by this call.
        added_lemma_ids: Lemmas that joined ``group`` in this call.
        conflict_group_ids: On a conflict, the distinct groups the lemmas
            were already in (two or more); empty otherwise.
    """

    group: Optional[LemmaRelationGroup]
    created: bool = False
    added_lemma_ids: List[int] = field(default_factory=list)
    conflict_group_ids: List[int] = field(default_factory=list)

    @property
    def conflict(self) -> bool:
        return bool(self.conflict_group_ids)


def get_relation_group(
    session: Session, lemma_id: int, relation_type: str
) -> Optional[LemmaRelationGroup]:
    """The group of ``relation_type`` that ``lemma_id`` belongs to, if any."""
    return (
        session.query(LemmaRelationGroup)
        .join(LemmaRelationMember, LemmaRelationMember.group_id == LemmaRelationGroup.id)
        .filter(
            LemmaRelationMember.lemma_id == lemma_id,
            LemmaRelationGroup.relation_type == relation_type,
        )
        .order_by(LemmaRelationGroup.id)
        .first()
    )


def get_group_lemma_ids(session: Session, group_id: int) -> List[int]:
    """Member lemma ids of a group, in id order."""
    rows = (
        session.query(LemmaRelationMember.lemma_id)
        .filter(LemmaRelationMember.group_id == group_id)
        .order_by(LemmaRelationMember.lemma_id)
        .all()
    )
    return [row[0] for row in rows]


def link_lemmas(
    session: Session,
    lemma_ids: Sequence[int],
    relation_type: str,
    concept_label: str,
    notes: Optional[str] = None,
) -> LinkResult:
    """Put ``lemma_ids`` in one group of ``relation_type``.

    * None of them in a group: a new group labelled ``concept_label``.
    * Some in exactly one group: the others join it (its label is kept).
    * Some in two or more different groups: nothing changes, and the result
      lists the groups as a conflict.

    Args:
        session: Database session; flushed, not committed.
        lemma_ids: Two or more lemmas; duplicates are ignored.
        relation_type: One of the ``RELATION_TYPE_*`` constants.
        concept_label: Label for a newly created group.
        notes: Notes for a newly created group.

    Raises:
        ValueError: Fewer than two distinct lemma ids.
    """
    distinct_ids = list(dict.fromkeys(lemma_ids))
    if len(distinct_ids) < 2:
        raise ValueError("A relation group needs at least two distinct lemmas")

    existing_rows = (
        session.query(LemmaRelationMember.lemma_id, LemmaRelationMember.group_id)
        .join(LemmaRelationGroup, LemmaRelationMember.group_id == LemmaRelationGroup.id)
        .filter(
            LemmaRelationMember.lemma_id.in_(distinct_ids),
            LemmaRelationGroup.relation_type == relation_type,
        )
        .all()
    )
    group_by_lemma = {lemma_id: group_id for lemma_id, group_id in existing_rows}
    group_ids = sorted(set(group_by_lemma.values()))

    if len(group_ids) > 1:
        return LinkResult(group=None, conflict_group_ids=group_ids)

    created = False
    if group_ids:
        group = session.get(LemmaRelationGroup, group_ids[0])
        assert group is not None
    else:
        group = LemmaRelationGroup(
            relation_type=relation_type, concept_label=concept_label, notes=notes
        )
        session.add(group)
        session.flush()
        created = True

    added: List[int] = []
    for lemma_id in distinct_ids:
        if lemma_id in group_by_lemma:
            continue
        session.add(LemmaRelationMember(group_id=group.id, lemma_id=lemma_id))
        added.append(lemma_id)
    session.flush()
    return LinkResult(group=group, created=created, added_lemma_ids=added)
