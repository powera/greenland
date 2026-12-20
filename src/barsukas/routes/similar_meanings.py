"""Curate same-POS groups used for WireWord decoy selection."""

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from flask.typing import ResponseReturnValue
from sqlalchemy import or_
from sqlalchemy.orm import Query, joinedload

from barsukas.routes.sync.actions import is_readonly
from storage.crud.lemma_relation import save_similar_meaning
from storage.models.lemma_relation import (
    RELATION_TYPE_SIMILAR_MEANING,
    LemmaRelationGroup,
    LemmaRelationMember,
)
from storage.models.schema import Lemma
from storage.utils.enums import VALID_POS_TYPES

bp = Blueprint("similar_meanings", __name__, url_prefix="/similar-meanings")


def _groups() -> Query[LemmaRelationGroup]:
    query: Query[LemmaRelationGroup] = (
        g.db.query(LemmaRelationGroup)
        .filter_by(relation_type=RELATION_TYPE_SIMILAR_MEANING)
        .options(joinedload(LemmaRelationGroup.members).joinedload(LemmaRelationMember.lemma))
        .order_by(LemmaRelationGroup.concept_label)
    )
    return query


@bp.get("/")
def index() -> ResponseReturnValue:
    pos = request.args.get("pos", "")
    search = request.args.get("q", "").strip()
    groups = _groups()
    if pos:
        groups = groups.filter(
            LemmaRelationGroup.members.any(LemmaRelationMember.lemma.has(pos_type=pos))
        )
    if search:
        groups = groups.filter(LemmaRelationGroup.concept_label.icontains(search, autoescape=True))
    return render_template(
        "similar_meanings/index.html",
        groups=groups.all(),
        pos=pos,
        choices=sorted(VALID_POS_TYPES),
        search=search,
        add=request.args.get("add", type=int),
    )


@bp.route("/new", methods=["GET", "POST"])
@bp.route("/<int:group_id>", methods=["GET", "POST"])
def edit(group_id: int | None = None) -> ResponseReturnValue:
    group = _groups().filter_by(id=group_id).one_or_none() if group_id else None
    if group_id is not None and group is None:
        abort(404)
    if request.method == "POST" and is_readonly():
        abort(403)
    label = request.form.get("label", group.concept_label if group else "")
    notes = request.form.get("notes", group.notes if group else "") or ""
    selected = set(request.form.getlist("members", type=int))
    if request.method == "GET":
        if group:
            selected.update(member.lemma_id for member in group.members)
        extra = request.args.get("add", type=int)
        if extra:
            selected.add(extra)
    members = g.db.query(Lemma).filter(Lemma.id.in_(selected)).order_by(Lemma.lemma_text).all()
    pos = members[0].pos_type if members else request.form.get("pos", "noun")
    search = request.form.get("q", "").strip()
    if request.form.get("action") == "save":
        try:
            save_similar_meaning(
                g.db, label, sorted(selected), notes.strip() or None, group_id=group_id
            )
            g.db.commit()
            flash(f"Saved {label}.", "success")
            return redirect(url_for("similar_meanings.index", pos=pos))
        except ValueError as error:
            g.db.rollback()
            flash(str(error), "error")
    candidates: list[Lemma] = []
    if search:
        candidates = (
            g.db.query(Lemma)
            .filter(
                Lemma.pos_type == pos,
                Lemma.guid.isnot(None),
                ~Lemma.id.in_(selected),
                or_(Lemma.lemma_text.icontains(search, autoescape=True), Lemma.guid == search),
            )
            .order_by(Lemma.lemma_text, Lemma.guid)
            .limit(50)
            .all()
        )
    return render_template(
        "similar_meanings/edit.html",
        group=group,
        label=label,
        notes=notes,
        members=members,
        pos=pos,
        choices=sorted(VALID_POS_TYPES),
        candidates=candidates,
        search=search,
    )
