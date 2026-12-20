"""CRUD for lemma relation groups (``storage.models.lemma_relation``).

Except for named similar meaning groups, a lemma belongs to at most one group of a given ``relation_type``.  The model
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

from storage.models.lemma_relation import (
    RELATION_TYPE_SIMILAR_MEANING,
    LemmaRelationGroup,
    LemmaRelationMember,
)
from storage.models.schema import Lemma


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
    """Return the first matching group. Similar meanings can have more than one."""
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

    Similar meanings use the exact group label, allowing overlaps.
    For other types:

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

    if relation_type == RELATION_TYPE_SIMILAR_MEANING:
        return save_similar_meaning(session, concept_label, distinct_ids, notes, extend=True)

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


def validate_similar_meaning(lemmas: Sequence[Lemma]) -> str:
    """Return the shared POS or reject a group that cannot round-trip."""
    if len({item.guid for item in lemmas}) < 2 or any(not item.guid for item in lemmas):
        raise ValueError("Select at least two distinct lemmas with GUIDs.")
    pos = lemmas[0].pos_type
    if not pos or any(item.pos_type != pos for item in lemmas):
        raise ValueError("All members must have the same part of speech.")
    return pos


def save_similar_meaning(
    session: Session,
    label: str,
    lemma_ids: Sequence[int],
    notes: Optional[str] = None,
    *,
    group_id: Optional[int] = None,
    extend: bool = False,
) -> LinkResult:
    """Create or edit a named group. Only explicit extension joins by label."""
    label = label.strip()
    if not label or "|" in label:
        raise ValueError("Enter a group name without the release separator |.")
    groups = session.query(LemmaRelationGroup).filter_by(
        relation_type=RELATION_TYPE_SIMILAR_MEANING
    )
    named = groups.filter_by(concept_label=label).one_or_none()
    group = groups.filter_by(id=group_id).one_or_none() if group_id is not None else None
    if group_id is not None and group is None:
        raise ValueError("Similar meaning group not found.")
    if extend and group_id is None:
        group = named
    if named is not None and named != group:
        raise ValueError("This group name is already in use.")
    previous = {member.lemma_id for member in group.members} if group else set()
    desired = set(lemma_ids)
    if extend:
        desired.update(previous)
    lemmas = session.query(Lemma).filter(Lemma.id.in_(desired)).all()
    if len(lemmas) != len(desired):
        raise ValueError("Unknown lemma in group.")
    pos = validate_similar_meaning(lemmas)
    created = group is None
    if group is None:
        group = LemmaRelationGroup(relation_type=RELATION_TYPE_SIMILAR_MEANING)
        session.add(group)
    elif any(member.lemma.pos_type != pos for member in group.members):
        raise ValueError("Cannot change a group's part of speech.")
    group.concept_label = label
    if not extend or notes is not None:
        group.notes = notes
    added = sorted(desired - previous)
    group.members = [member for member in group.members if member.lemma_id in desired]
    group.members.extend(LemmaRelationMember(lemma_id=item_id) for item_id in added)
    session.flush()
    return LinkResult(group=group, created=created, added_lemma_ids=added)


def similar_meaning_guids(session: Session) -> dict[str, list[str]]:
    """Expand each group independently, including peers from other export levels."""
    rows = (
        session.query(LemmaRelationMember.group_id, Lemma.guid, Lemma.pos_type)
        .join(Lemma, Lemma.id == LemmaRelationMember.lemma_id)
        .join(LemmaRelationGroup, LemmaRelationGroup.id == LemmaRelationMember.group_id)
        .filter(LemmaRelationGroup.relation_type == RELATION_TYPE_SIMILAR_MEANING)
    )
    groups: dict[tuple[int, str], set[str]] = {}
    for group_id, guid, pos in rows:
        if guid:
            groups.setdefault((group_id, pos), set()).add(guid)
    peers: dict[str, set[str]] = {}
    for members in groups.values():
        if len(members) > 1:
            for member in members:
                peers.setdefault(member, set()).update(members - {member})
    return {key: sorted(values) for key, values in peers.items()}
