#!/usr/bin/python3

"""Routes for translation management."""

from typing import Union

from barsukas.config import Config
from barsukas.helpers.lemma_urls import resolve_lemma_ref
from flask import Blueprint, flash, g, jsonify, redirect, request, url_for
from werkzeug.wrappers import Response

from storage.crud.operation_log import log_operation, log_translation_change
from storage.models.schema import Lemma
from storage.translation_helpers import (
    get_definition,
    get_supported_languages,
    get_translation,
    set_definition,
    set_translation,
    set_translation_disambiguation,
)
from storage.translation_rules import TranslationRejectedError

bp = Blueprint("translations", __name__, url_prefix="/translations")
bp.before_request(resolve_lemma_ref)


@bp.route("/<lemma:lemma_id>/<lang_code>", methods=["POST"])
def update_translation(lemma_id: int, lang_code: str) -> Response:
    """Update a translation for a lemma."""
    from flask import current_app

    if current_app.config.get("READONLY", False):
        flash("Cannot update: running in read-only mode", "error")
        return redirect(url_for("lemmas.view_lemma", lemma_id=lemma_id))

    lemma = g.db.query(Lemma).get(lemma_id)
    if not lemma:
        flash("Lemma not found", "error")
        return redirect(url_for("lemmas.list_lemmas"))

    # Validate language code
    if lang_code not in get_supported_languages():
        flash("Invalid language code", "error")
        return redirect(url_for("lemmas.view_lemma", lemma_id=lemma_id))

    # Get new translation value and optional return_to parameter
    new_translation = request.form.get("translation", "").strip()
    new_disambiguation = request.form.get("disambiguation", "").strip() or None
    return_to = request.form.get("return_to", "").strip()

    # Failures return to whichever page submitted the form, so a rejected edit
    # does not also lose the user their place.
    if return_to == "edit_translations":
        failure_target = url_for("lemmas.edit_lemma_translations", lemma_id=lemma_id)
    else:
        failure_target = url_for("lemmas.view_lemma", lemma_id=lemma_id)

    if not new_translation:
        flash("Translation cannot be empty", "error")
        return redirect(failure_target)

    # Check for slash warning (will be shown in UI, but we allow it)
    has_slash = "/" in new_translation

    try:
        # Update translation using helper
        old_translation, new_translation = set_translation(
            g.db,
            lemma,
            lang_code,
            new_translation,
            allow_problems=request.form.get("allow_problems") == "yes",
        )

        # Update disambiguation if provided (non-English languages only)
        if lang_code != "en":
            set_translation_disambiguation(g.db, lemma, lang_code, new_disambiguation)

        # Log the change
        log_translation_change(
            session=g.db,
            source=Config.OPERATION_LOG_SOURCE,
            operation_type="translation",
            lemma_id=lemma.id,
            language_code=lang_code,
            old_translation=old_translation,
            new_translation=new_translation,
        )

        g.db.commit()

        # Flash message with warning if needed
        message = f"Updated {get_supported_languages()[lang_code]} translation"
        if has_slash:
            message += ' (note: contains "/")'
            flash(message, "warning")
        else:
            flash(message, "success")

    except TranslationRejectedError as e:
        flash(f'Not saved: {e}. To keep it, tick "Save anyway" and save again.', "error")
        return redirect(url_for("lemmas.edit_lemma_translations", lemma_id=lemma_id))
    except ValueError as e:
        flash(str(e), "error")
        return redirect(failure_target)

    # Redirect based on return_to parameter
    if return_to == "check_translations":
        return redirect(url_for("agents.check_translations", lemma_id=lemma_id))
    elif return_to == "edit_translations":
        return redirect(url_for("lemmas.edit_lemma_translations", lemma_id=lemma_id))
    else:
        return redirect(url_for("lemmas.view_lemma", lemma_id=lemma_id))


@bp.route("/<lemma:lemma_id>/<lang_code>/definition", methods=["POST"])
def update_definition(lemma_id: int, lang_code: str) -> Response:
    """Set (or, when blank, clear) a lemma's native definition in one language.

    English is not edited here: its definition is the lemma's own, on the
    lemma edit page.  Always returns to the translations edit page.
    """
    from flask import current_app

    target = url_for("lemmas.edit_lemma_translations", lemma_id=lemma_id)
    if current_app.config.get("READONLY", False):
        flash("Cannot update: running in read-only mode", "error")
        return redirect(target)

    lemma = g.db.query(Lemma).get(lemma_id)
    if not lemma:
        flash("Lemma not found", "error")
        return redirect(url_for("lemmas.list_lemmas"))

    if lang_code == "en" or lang_code not in get_supported_languages():
        flash("Invalid language code for a translation definition", "error")
        return redirect(target)

    new_definition = request.form.get("definition", "").strip()
    old_definition = get_definition(g.db, lemma, lang_code)
    if (old_definition or "") == new_definition:
        flash("Definition unchanged", "info")
        return redirect(target)

    try:
        set_definition(g.db, lemma, lang_code, new_definition)
    except ValueError as e:
        flash(str(e), "error")
        return redirect(target)

    log_operation(
        g.db,
        operation_type="definition",
        source=Config.OPERATION_LOG_SOURCE,
        entity_type="lemma",
        entity_id=lemma.id,
        lemma_id=lemma.id,
        entity_guid=lemma.guid,
        details={
            "language_code": lang_code,
            "old_definition": old_definition,
            "new_definition": new_definition or None,
        },
    )
    g.db.commit()

    language_name = get_supported_languages()[lang_code]
    if new_definition:
        flash(f"Updated {language_name} definition", "success")
    else:
        flash(f"Cleared {language_name} definition", "success")
    return redirect(target)


@bp.route("/<lemma:lemma_id>/<lang_code>/check", methods=["GET"])
def check_translation(lemma_id: int, lang_code: str) -> Response:
    """Check if a translation has a slash (for AJAX validation)."""
    translation = request.args.get("translation", "")
    has_slash = "/" in translation
    return jsonify({"has_slash": has_slash})
