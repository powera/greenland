#!/usr/bin/python3

"""Routes for lemma management."""

from typing import Any, Dict, List, Optional, Tuple, Union


from barsukas.config import Config
from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from flask.typing import ResponseReturnValue

from audioshoe.coqui.types import CoquiVoice
from audioshoe.espeak.types import EspeakVoice
from audioshoe.piper.types import PiperVoice
from audioshoe.qwen.types import QwenVoice
from clients.audio.azure_tts import AzureVoice
from clients.audio.gemini_tts import GeminiTtsVoice
from clients.audio.google_tts import GoogleTtsVoice
from clients.audio.polly_tts import PollyVoice
from barsukas.helpers.elements import group_language_values
from barsukas.helpers.lemma_urls import resolve_lemma_ref
from barsukas.helpers.lemma_display import (
    build_lemma_pronunciation_rows,
    get_pronunciation_languages,
    get_difficulty_stats,
    group_derivative_forms,
    group_populated_pronunciations,
    group_variant_forms,
)
from workqueue.task_queue import get_tasks_for_target
from storage.crud.derivative_form import delete_derivative_form
from storage.crud.guid_tombstone import create_tombstone, get_tombstones_by_lemma_id
from storage.crud.difficulty_override import get_all_overrides_for_lemma
from storage.config.lemma_fact_registry import LEMMA_FACT_DEFINITIONS
from storage.crud.lemma import handle_lemma_type_subtype_change
from storage.utils.guid import LemmaWriteBusyError, generate_guid, run_lemma_write
from storage.crud.lemma_fact import get_lemma_facts
from storage.crud.lemma_tags import parse_tags_input, serialize_tags_for_column
from storage.crud.operation_log import (
    VARIANT_DELETE,
    log_entity_operation,
    log_translation_change,
)
from storage.models.schema import (
    SENSE_PROMINENCE_VALUES,
    SYNONYM_GRAMMATICAL_FORMS,
    DerivativeForm,
    Lemma,
    LemmaTranslation,
)
from storage.models.guid_tombstone import TOMBSTONE_REASON_MANUAL_CORRECTION
from storage.models.variant_form import VARIANT_KIND_GENDER, VARIANT_KIND_SPELLING, VariantForm
from storage.variant_audio import invalidate_gender_variant_audio
from storage.queries.lemma import build_lemma_search_query
from words.emoji import (
    EmojiConflictError,
    assign_emoji,
    emoji_values,
    normalize_emoji_input,
)
from words.lemma_creation import attach_english_forms
from storage.translation_helpers import (
    DEFAULT_GENERATION_LANGUAGES,
    ensure_english_translation,
    get_supported_languages,
)

bp = Blueprint("lemmas", __name__, url_prefix="/lemmas")
bp.before_request(resolve_lemma_ref)


# Synthetic ranks each tier source contributes to the combined frequency rank,
# keyed by source name -> {tier_name: rank}. Imported from the combined-rank
# module so the lemma view shows the exact value used in the harmonic mean.
def _tier_ranks_by_source() -> Dict[str, Dict[str, int]]:
    from wordfreq.frequency.combined_rank import (
        BASIC_ENGLISH_TIER_RANKS,
        CEFR_TIER_RANKS,
        YLE_TIER_RANKS,
    )

    return {
        "cambridge_yle": YLE_TIER_RANKS,
        "cefr": CEFR_TIER_RANKS,
        "basic_english": BASIC_ENGLISH_TIER_RANKS,
    }


@bp.route("/add", methods=["GET", "POST"])
def add_lemma() -> ResponseReturnValue:
    """Add a new lemma."""
    import json

    from flask import current_app

    from storage.utils.enums import VALID_POS_TYPES, get_subtype_values_for_pos

    if request.method == "POST":
        if current_app.config.get("READONLY", False):
            flash("Cannot add lemma: running in read-only mode", "error")
            return redirect(url_for("lemmas.list_lemmas"))

        # Get form data
        lemma_text = request.form.get("lemma_text", "").strip()
        definition_text = request.form.get("definition_text", "").strip()
        disambiguation = request.form.get("disambiguation", "").strip() or None
        pos_type = request.form.get("pos_type", "").strip()
        pos_subtype = request.form.get("pos_subtype", "").strip() or None
        difficulty_level_str = request.form.get("difficulty_level", "").strip()
        sense_prominence = request.form.get("sense_prominence", "").strip()
        initial_translation_lang = request.form.get("initial_translation_lang", "").strip()
        initial_translation_text = request.form.get("initial_translation_text", "").strip()

        # Validate required fields
        if not lemma_text:
            flash("Lemma text is required", "error")
            return render_template("lemmas/add.html")

        if not definition_text:
            flash("Definition is required", "error")
            return render_template("lemmas/add.html")

        if not pos_type:
            flash("POS type is required", "error")
            return render_template("lemmas/add.html")

        if not pos_subtype:
            flash("POS subtype is required for GUID generation", "error")
            return render_template("lemmas/add.html")

        if sense_prominence and sense_prominence not in SENSE_PROMINENCE_VALUES:
            flash(f'Invalid sense prominence "{sense_prominence}"', "error")
            return render_template("lemmas/add.html")

        # Check if lemma already exists
        matching_lemmas = g.db.query(Lemma).filter(
            Lemma.lemma_text == lemma_text, Lemma.pos_type == pos_type
        )
        if disambiguation is not None:
            matching_lemmas = matching_lemmas.filter(
                (Lemma.disambiguation == disambiguation)
                | (Lemma.definition_text == definition_text)
            )
        existing = matching_lemmas.order_by(Lemma.id).first()

        if existing:
            flash(f'Lemma "{lemma_text}" with POS type "{pos_type}" already exists', "error")
            return redirect(url_for("lemmas.view_lemma", lemma_id=existing.id))

        # Parse difficulty level
        difficulty_level = None
        if difficulty_level_str:
            try:
                difficulty_level = int(difficulty_level_str)
                # Validate difficulty level
                if difficulty_level != Config.EXCLUDE_DIFFICULTY_LEVEL and (
                    difficulty_level < Config.MIN_DIFFICULTY_LEVEL
                    or difficulty_level > Config.MAX_DIFFICULTY_LEVEL
                ):
                    flash(
                        f"Difficulty level must be -1 or between {Config.MIN_DIFFICULTY_LEVEL} and {Config.MAX_DIFFICULTY_LEVEL}",
                        "error",
                    )
                    return render_template("lemmas/add.html")
            except ValueError:
                flash("Invalid difficulty level", "error")
                return render_template("lemmas/add.html")

        assert pos_subtype is not None  # for the closure; required above

        def create_lemma() -> Lemma:
            new_lemma = Lemma(
                lemma_text=lemma_text,
                definition_text=definition_text,
                disambiguation=disambiguation,
                pos_type=pos_type,
                pos_subtype=pos_subtype,
                guid=generate_guid(g.db, pos_type, pos_subtype),
                difficulty_level=difficulty_level,
                confidence=0.0,
                verified=False,
            )
            if sense_prominence:
                new_lemma.sense_prominence = sense_prominence

            g.db.add(new_lemma)
            g.db.flush()  # Get the ID
            ensure_english_translation(g.db, new_lemma)
            attach_english_forms(g.db, new_lemma, source=Config.OPERATION_LOG_SOURCE)

            # Log the creation
            log_translation_change(
                session=g.db,
                source=Config.OPERATION_LOG_SOURCE,
                operation_type="lemma_create",
                lemma_id=new_lemma.id,
                field_name="created",
                old_value=None,
                new_value=f"{lemma_text} ({pos_type})",
            )

            # Save initial translation if provided
            if initial_translation_lang and initial_translation_text:
                from storage.translation_helpers import set_translation

                try:
                    set_translation(
                        g.db, new_lemma, initial_translation_lang, initial_translation_text
                    )
                    # Log the translation
                    log_translation_change(
                        session=g.db,
                        source=Config.OPERATION_LOG_SOURCE,
                        operation_type="translation_add",
                        lemma_id=new_lemma.id,
                        field_name=f"{initial_translation_lang}_translation",
                        old_value=None,
                        new_value=initial_translation_text,
                    )
                except Exception as e:
                    # Don't fail lemma creation if translation fails
                    flash(f"Warning: Failed to save translation: {str(e)}", "warning")
            return new_lemma

        # A person is waiting on this page, so a busy lock is reported at once
        # rather than held for up to the lock timeout.
        try:
            new_lemma = run_lemma_write(g.db, create_lemma, fail_fast=True)
        except ValueError as e:
            flash(f"Invalid POS subtype for GUID generation: {e}", "error")
            return render_template("lemmas/add.html")
        except LemmaWriteBusyError as e:
            flash(str(e), "error")
            return render_template("lemmas/add.html")

        success_message = f"Created new lemma: {lemma_text}"
        if initial_translation_lang and initial_translation_text:
            success_message += f" (with {initial_translation_lang.upper()} translation)"
        flash(success_message, "success")

        return redirect(url_for("lemmas.view_lemma", lemma_id=new_lemma.id))

    # For GET request, provide POS types and subtypes
    pos_types = sorted(list(VALID_POS_TYPES))

    # Build a mapping of POS type to subtypes for JavaScript
    pos_subtypes_map = {}
    for pos_type in pos_types:
        subtypes = get_subtype_values_for_pos(pos_type)
        if subtypes:
            pos_subtypes_map[pos_type] = subtypes

    return render_template(
        "lemmas/add.html",
        pos_types=pos_types,
        pos_subtypes_map=json.dumps(pos_subtypes_map),
    )


@bp.route("/")
def list_lemmas() -> ResponseReturnValue:
    """List all lemmas with pagination and filtering."""
    page = request.args.get("page", 1, type=int)
    search = request.args.get("search", "").strip()
    pos_type = request.args.get("pos_type", "").strip()
    pos_subtype = request.args.get("pos_subtype", "").strip()
    difficulty = request.args.get("difficulty", "", type=str).strip()
    supported_languages = get_supported_languages()
    requested_display_lang = getattr(g, "ui_lang", "en")
    display_language_code = (
        requested_display_lang if requested_display_lang in supported_languages else "en"
    )

    # Build filtered and ordered query
    query = build_lemma_search_query(
        session=g.db,
        search=search or None,
        pos_type=pos_type or None,
        pos_subtype=pos_subtype or None,
        difficulty=difficulty or None,
        display_language_code=display_language_code,
    )

    # Paginate
    total = query.count()
    lemmas = query.limit(Config.ITEMS_PER_PAGE).offset((page - 1) * Config.ITEMS_PER_PAGE).all()

    lemma_ids = [lemma.id for lemma in lemmas]
    translation_languages = {"en", display_language_code}
    translations_by_lemma: dict[int, dict[str, LemmaTranslation]] = {}
    if lemma_ids:
        translation_rows = (
            g.db.query(LemmaTranslation)
            .filter(
                LemmaTranslation.lemma_id.in_(lemma_ids),
                LemmaTranslation.language_code.in_(list(translation_languages)),
            )
            .all()
        )
        for translation_row in translation_rows:
            if translation_row.lemma_id not in translations_by_lemma:
                translations_by_lemma[translation_row.lemma_id] = {}
            translations_by_lemma[translation_row.lemma_id][
                translation_row.language_code
            ] = translation_row

    lemma_cards: list[dict[str, Any]] = []
    for lemma in lemmas:
        lemma_translations = translations_by_lemma.get(lemma.id, {})
        display_translation = lemma_translations.get(display_language_code)
        display_lemma_text = (
            display_translation.translation
            if display_language_code != "en"
            and display_translation
            and display_translation.translation
            else lemma.lemma_text
        )
        if display_language_code == "en":
            display_definition = lemma.definition_text
        elif display_translation and display_translation.definition_text:
            display_definition = display_translation.definition_text
        else:
            display_definition = f"{lemma.lemma_text}: {lemma.definition_text}"

        lemma_cards.append(
            {
                "id": lemma.id,
                "display_lemma_text": display_lemma_text,
                "display_definition": display_definition,
                "pos_type": lemma.pos_type,
                "pos_subtype": lemma.pos_subtype,
                "difficulty_level": lemma.difficulty_level,
                "verified": lemma.verified,
            }
        )

    # Get filter options in optimized queries (replaces 2 separate DISTINCT queries)
    from barsukas.helpers.db_optimization import get_lemma_list_filter_options

    filter_options = get_lemma_list_filter_options(g.db, pos_type or None)
    pos_types = filter_options["pos_types"]
    pos_subtypes = filter_options["pos_subtypes"]

    # Calculate pagination
    total_pages = (total + Config.ITEMS_PER_PAGE - 1) // Config.ITEMS_PER_PAGE

    return render_template(
        "lemmas/list.html",
        lemmas=lemma_cards,
        page=page,
        total_pages=total_pages,
        total=total,
        search=search,
        pos_type=pos_type,
        pos_subtype=pos_subtype,
        difficulty=difficulty,
        pos_types=pos_types,
        pos_subtypes=pos_subtypes,
        display_language_code=display_language_code,
    )


def _get_lemma_page_context(lemma_id: int) -> Optional[Dict[str, Any]]:
    """Build the template context shared by all lemma subpages.

    Returns None when the lemma does not exist. The context includes the
    grouped derivative-form data plus the per-tab counts used by the lemma
    sub-navigation, so every subpage can render the same nav.
    """
    from barsukas.helpers.db_optimization import get_lemma_view_data

    data = get_lemma_view_data(g.db, lemma_id)
    lemma = data["lemma"]
    if not lemma:
        return None

    translations = data["translations"]
    language_names = get_supported_languages()
    derivative_forms = data["derivative_forms"]

    (
        forms_by_language,
        synonyms_by_language,
        alternative_forms_by_language,
        all_synonym_languages,
    ) = group_derivative_forms(derivative_forms)
    variants_by_language, all_variant_languages = group_variant_forms(data["variant_forms"])
    pronunciation_forms_by_language = group_populated_pronunciations(derivative_forms)
    lemma_pronunciation_rows = build_lemma_pronunciation_rows(
        derivative_forms,
        translations,
        data["translation_pronunciations"],
    )

    forms_total = sum(len(forms) for forms in forms_by_language.values())
    # Variants count once per paradigm rather than once per row: "grey" is one
    # entry in the UI even though it is three rows.
    variants_total = sum(len(variants) for variants in variants_by_language.values())
    related_total = (
        sum(len(forms) for forms in synonyms_by_language.values())
        + sum(len(forms) for forms in alternative_forms_by_language.values())
        + variants_total
        + len(data["related_lemmas"])
    )

    return {
        "lemma": lemma,
        "translations": translations,
        # The flat dicts above still drive the edit forms and the slash check,
        # which ask about absent keys; the grouped values feed the shared
        # elements/_language_values.html table.
        "values_by_language": group_language_values(lemma.language_values),
        "definitions": data["definitions"],
        "translation_disambiguations": data["translation_disambiguations"],
        "language_names": language_names,
        "overrides": data["overrides"],
        "effective_levels": data["effective_levels"],
        "derivative_forms": derivative_forms,
        "forms_by_language": forms_by_language,
        "synonyms_by_language": synonyms_by_language,
        "alternative_forms_by_language": alternative_forms_by_language,
        "all_synonym_languages": all_synonym_languages,
        "variants_by_language": variants_by_language,
        "all_variant_languages": all_variant_languages,
        "pronunciation_forms_by_language": pronunciation_forms_by_language,
        "lemma_pronunciation_rows": lemma_pronunciation_rows,
        "grammar_facts": data["grammar_facts"],
        "reflexivity_by_language": {
            fact.language_code: fact
            for fact in data["grammar_facts"]
            if fact.fact_type == "verb_reflexivity" and lemma.pos_type == "verb"
        },
        "audio_files": data["audio_files"],
        "sentence_count": data["sentence_count"],
        "needs_disambiguation_check": data["needs_disambiguation_check"],
        "related_lemmas": data["related_lemmas"],
        "tombstones": data["tombstones"],
        "hidden_languages": set(language_names) - set(DEFAULT_GENERATION_LANGUAGES),
        # Per-tab counts for the lemma sub-navigation
        "nav_counts": {
            "forms": forms_total + len(data["grammar_facts"]),
            "audio": len(data["audio_files"]),
            "related": related_total,
            "levels": len(data["overrides"]),
        },
    }


@bp.route("/<lemma:lemma_id>")
def view_lemma(lemma_id: int) -> ResponseReturnValue:
    """Lemma overview: details, translations, and per-language coverage summary."""
    from barsukas.helpers.lemma_display import build_language_coverage_rows
    from storage.crud.concept import get_link_for_lemma

    context = _get_lemma_page_context(lemma_id)
    if context is None:
        flash("Lemma not found", "error")
        return redirect(url_for("lemmas.list_lemmas"))

    # Paired concept (one-to-one, by Q-id). The link lives in the lemma/main DB,
    # so it is available here even when concepts are hosted in a separate,
    # read-only database. Only surfaced when the lemma is actually paired.
    concept_link = get_link_for_lemma(g.db, lemma_id)

    coverage_rows = build_language_coverage_rows(
        language_names=context["language_names"],
        translations=context["translations"],
        forms_by_language=context["forms_by_language"],
        pronunciation_forms_by_language=context["pronunciation_forms_by_language"],
        lemma_pronunciation_rows=context["lemma_pronunciation_rows"],
        audio_files=context["audio_files"],
        default_languages=DEFAULT_GENERATION_LANGUAGES,
    )

    queued_tasks = get_tasks_for_target(g.db, "lemma", lemma_id, limit=8)

    return render_template(
        "lemmas/view.html",
        active_tab="overview",
        concept_link=concept_link,
        coverage_rows=coverage_rows,
        queued_tasks=queued_tasks,
        **context,
    )


@bp.route("/<lemma:lemma_id>/translations/edit")
def edit_lemma_translations(lemma_id: int) -> ResponseReturnValue:
    """Edit every translation for a lemma on one page.

    The overview table previously carried a modal and an AI button per row,
    which meant its read-only presentation could not be shared with the other
    element types. Collecting the writes here keeps the overview a pure read
    view and gives each language a full-width form instead of a modal.
    """
    context = _get_lemma_page_context(lemma_id)
    if context is None:
        flash("Lemma not found", "error")
        return redirect(url_for("lemmas.list_lemmas"))

    return render_template(
        "lemmas/translations_edit.html",
        active_tab="overview",
        **context,
    )


@bp.route("/<lemma:lemma_id>/forms")
def view_lemma_forms(lemma_id: int) -> ResponseReturnValue:
    """Grammatical forms, pronunciations, and grammar facts for a lemma."""
    from storage.config.grammar_fact_registry import get_generatable_fact_definitions

    context = _get_lemma_page_context(lemma_id)
    if context is None:
        flash("Lemma not found", "error")
        return redirect(url_for("lemmas.list_lemmas"))

    pronunciation_languages = get_pronunciation_languages(
        context["derivative_forms"], context["translations"]
    )
    generatable_grammar_fact_defs = [
        {
            "fact_type": definition.fact_type,
            "languages": list(definition.languages),
            "display_label": definition.display_label,
            "description": definition.description,
        }
        for definition in get_generatable_fact_definitions().values()
        if context["lemma"].pos_type in definition.required_pos
    ]

    lemma_fact_defs = [
        definition
        for definition in LEMMA_FACT_DEFINITIONS.values()
        if context["lemma"].pos_type in definition.required_pos and definition.allowed_values
    ]
    lemma_fact_values = sorted(
        {value for definition in lemma_fact_defs for value in definition.allowed_values},
        reverse=True,
    )

    return render_template(
        "lemmas/forms.html",
        active_tab="forms",
        pronunciation_languages=pronunciation_languages,
        generatable_grammar_fact_defs=generatable_grammar_fact_defs,
        lemma_facts=get_lemma_facts(g.db, lemma_id),
        lemma_fact_defs=lemma_fact_defs,
        lemma_fact_values=lemma_fact_values,
        **context,
    )


@bp.route("/<lemma:lemma_id>/audio")
def view_lemma_audio(lemma_id: int) -> ResponseReturnValue:
    """Audio files and audio generation for a lemma."""
    context = _get_lemma_page_context(lemma_id)
    if context is None:
        flash("Lemma not found", "error")
        return redirect(url_for("lemmas.list_lemmas"))

    return render_template(
        "lemmas/audio.html",
        active_tab="audio",
        **_build_voice_options(context["language_names"]),
        **context,
    )


@bp.route("/<lemma:lemma_id>/related")
def view_lemma_related(lemma_id: int) -> ResponseReturnValue:
    """Synonyms, alternative forms, related lemmas, and example sentences."""
    context = _get_lemma_page_context(lemma_id)
    if context is None:
        flash("Lemma not found", "error")
        return redirect(url_for("lemmas.list_lemmas"))

    return render_template(
        "lemmas/related.html",
        active_tab="related",
        **context,
    )


@bp.route("/<lemma:lemma_id>/levels")
def view_lemma_levels(lemma_id: int) -> ResponseReturnValue:
    """Frequency/tier signals and per-language difficulty overrides for a lemma."""
    from storage.lexeme import get_lexeme
    from storage.models.schema import (
        ExternalLexemeAnnotation,
        LemmaTier,
        TierDefinition,
    )
    from wordfreq.frequency.corpus import get_enabled_corpus_configs
    from wordfreq.frequency.combined_rank import (
        get_corpus_unknown_rank,
        get_corpus_zipf_exponent,
        get_lemma_corpus_rank,
    )
    from wordfreq.lexeme_frequency import (
        get_lexeme_form_rank_shares,
        get_lexeme_frequencies_all_corpora,
    )

    context = _get_lemma_page_context(lemma_id)
    if context is None:
        flash("Lemma not found", "error")
        return redirect(url_for("lemmas.list_lemmas"))

    lemma = context["lemma"]

    # Get difficulty level distribution for same POS type/subtype
    difficulty_stats = get_difficulty_stats(g.db, lemma.pos_type, lemma.pos_subtype)

    lemma_tiers = (
        g.db.query(LemmaTier)
        .filter(LemmaTier.lemma_id == lemma_id)
        .order_by(LemmaTier.source, LemmaTier.tier_name)
        .all()
    )

    tier_sources: set[str] = {tier.source for tier in lemma_tiers}
    tier_definitions = (
        g.db.query(TierDefinition).filter(TierDefinition.source.in_(tier_sources)).all()
        if tier_sources
        else []
    )
    tier_display_by_source_name: Dict[Tuple[str, str], str] = {
        (row.source, row.tier_name): (row.display_name or row.tier_name) for row in tier_definitions
    }
    tier_ordinal_by_source_name: Dict[Tuple[str, str], int] = {
        (row.source, row.tier_name): row.ordinal for row in tier_definitions
    }
    tier_size_by_source: Dict[str, int] = {}
    for row in tier_definitions:
        tier_size_by_source[row.source] = tier_size_by_source.get(row.source, 0) + 1

    # The synthetic rank each tier assignment contributes to the combined
    # frequency rank (lower = more common), surfaced so the view explains the
    # number rather than just the tier label.
    ranks_by_source = _tier_ranks_by_source()
    tier_rank_by_source_name: Dict[Tuple[str, str], Optional[int]] = {
        (tier.source, tier.tier_name): ranks_by_source[tier.source].get(tier.tier_name)
        for tier in lemma_tiers
        if tier.source in ranks_by_source
    }

    target_corpora = [cfg.name for cfg in get_enabled_corpus_configs()]
    lexeme_frequency_by_corpus = {}
    lexeme_rank_by_corpus: Dict[str, Optional[int]] = {}
    lexeme_best_rank_by_corpus: Dict[str, Optional[int]] = {}
    # Why a Zipf rank came out worse than the lemma's best form. Two separate
    # things can push it down, and the single combined number shows neither:
    # the lemma's share of a contested spelling, and the ceiling a rank is
    # clamped to once the share puts it past what the corpus can support.
    lexeme_share_by_corpus: Dict[str, Optional[float]] = {}
    lexeme_unknown_rank_by_corpus: Dict[str, int] = {}
    english_lexeme = get_lexeme(g.db, lemma_id, "en")
    if english_lexeme:
        all_rollups = get_lexeme_frequencies_all_corpora(g.db, english_lexeme)
        for corpus_name in target_corpora:
            lexeme_frequency_by_corpus[corpus_name] = all_rollups.get(corpus_name)
            # Best rank stays share-blind: it reports how the spelling itself
            # ranked in the corpus, which is a fact about the form.
            rank_shares = get_lexeme_form_rank_shares(g.db, english_lexeme, corpus_name)
            lexeme_best_rank_by_corpus[corpus_name] = (
                min(rank for rank, _share in rank_shares) if rank_shares else None
            )
            # The share belonging to that best-ranked form specifically, since
            # that is the pairing the "Best form" column invites the reader to
            # make. A form nothing else claims has a share of 1.0.
            lexeme_share_by_corpus[corpus_name] = (
                min(rank_shares, key=lambda pair: pair[0])[1] if rank_shares else None
            )
            lexeme_unknown_rank_by_corpus[corpus_name] = get_corpus_unknown_rank(g.db, corpus_name)
            # Ask scoring for the combined rank rather than recomputing it, so
            # the page cannot drift from it -- this is where the share split
            # and the unknown-rank cap are both applied.
            lexeme_rank_by_corpus[corpus_name] = get_lemma_corpus_rank(
                g.db, lemma_id, corpus_name, get_corpus_zipf_exponent(g.db, corpus_name)
            )

    return render_template(
        "lemmas/levels.html",
        active_tab="levels",
        difficulty_stats=difficulty_stats,
        lemma_tiers=lemma_tiers,
        tier_display_by_source_name=tier_display_by_source_name,
        tier_ordinal_by_source_name=tier_ordinal_by_source_name,
        tier_size_by_source=tier_size_by_source,
        tier_rank_by_source_name=tier_rank_by_source_name,
        lexeme_frequency_by_corpus=lexeme_frequency_by_corpus,
        lexeme_rank_by_corpus=lexeme_rank_by_corpus,
        lexeme_best_rank_by_corpus=lexeme_best_rank_by_corpus,
        lexeme_share_by_corpus=lexeme_share_by_corpus,
        lexeme_unknown_rank_by_corpus=lexeme_unknown_rank_by_corpus,
        **context,
    )


def _build_voice_options(language_names: Dict[str, str]) -> Dict[str, Any]:
    """Build the per-engine voice option lists used by the audio generation modal."""
    openai_voices = [
        "ash",
        "alloy",
        "nova",
        "ballad",
        "coral",
        "echo",
        "fable",
        "onyx",
        "sage",
        "shimmer",
    ]

    espeak_voices: Dict[str, List[Dict[str, Any]]] = {}
    piper_voices: Dict[str, List[Dict[str, Any]]] = {}
    coqui_voices: Dict[str, List[Dict[str, Any]]] = {}
    qwen3_voices: Dict[str, List[Dict[str, Any]]] = {}
    polly_voices: Dict[str, List[Dict[str, Any]]] = {}
    azure_voices: Dict[str, List[Dict[str, Any]]] = {}
    google_voices: Dict[str, List[Dict[str, Any]]] = {}
    gemini_voices: Dict[str, List[Dict[str, Any]]] = {}
    for lang_code in language_names.keys():
        espeak_voices[lang_code] = [
            {"name": v.name, "gender": v.gender}
            for v in EspeakVoice.get_voices_for_language(lang_code)
        ]
        piper_voices[lang_code] = [
            {"name": v.name, "ui_name": v.ui_name, "gender": v.gender}
            for v in PiperVoice.get_voices_for_language(lang_code)
        ]
        coqui_voices[lang_code] = [
            {"name": v.name, "ui_name": v.ui_name, "gender": v.gender}
            for v in CoquiVoice.get_voices_for_language(lang_code)
        ]
        qwen3_voices[lang_code] = [
            {"name": v.name, "ui_name": v.ui_name, "gender": v.gender}
            for v in QwenVoice.get_voices_for_language(lang_code)
        ]
        polly_voices[lang_code] = [
            {"name": v.name, "ui_name": v.ui_name, "gender": v.gender}
            for v in PollyVoice.get_voices_for_language(lang_code)
        ]
        azure_voices[lang_code] = [
            {"name": v.name, "ui_name": v.ui_name, "gender": v.gender}
            for v in AzureVoice.get_voices_for_language(lang_code)
        ]
        google_voices[lang_code] = [
            {"name": v.name, "ui_name": v.ui_name, "gender": v.gender}
            for v in GoogleTtsVoice.get_voices_for_language(lang_code)
        ]
        gemini_voices[lang_code] = [
            {
                "name": gemini_voice.storage_name,
                "ui_name": f"{gemini_voice.voice_name} — {gemini_voice.description}",
                "gender": gemini_voice.gender,
            }
            for gemini_voice in GeminiTtsVoice.get_voices_for_language(lang_code)
        ]

    return {
        "openai_voices": openai_voices,
        "espeak_voices": espeak_voices,
        "piper_voices": piper_voices,
        "coqui_voices": coqui_voices,
        "qwen3_voices": qwen3_voices,
        "polly_voices": polly_voices,
        "azure_voices": azure_voices,
        "google_voices": google_voices,
        "gemini_voices": gemini_voices,
    }


def _render_lemma_edit_form(lemma: Lemma) -> str:
    """Render the edit form with the dropdown data every return path needs.

    Also passes ``request.form`` through as ``submitted`` when there is one, so
    a validation failure redisplays what the user typed instead of the database
    values they were trying to replace. The template prefers ``submitted`` for
    every field and falls back to ``lemma`` on a GET.
    """
    import json

    from storage.utils.enums import VALID_POS_TYPES, get_subtype_values_for_pos

    pos_types = sorted(list(VALID_POS_TYPES))
    pos_subtypes_map: Dict[str, List[str]] = {}
    for pos_type in pos_types:
        subtypes = get_subtype_values_for_pos(pos_type)
        if subtypes:
            pos_subtypes_map[pos_type] = subtypes

    return render_template(
        "lemmas/edit.html",
        lemma=lemma,
        difficulty_stats=get_difficulty_stats(g.db, lemma.pos_type, lemma.pos_subtype),
        pos_types=pos_types,
        pos_subtypes_map=json.dumps(pos_subtypes_map),
        submitted=request.form if request.method == "POST" else None,
    )


@bp.route("/<lemma:lemma_id>/edit", methods=["GET", "POST"])
def edit_lemma(lemma_id: int) -> ResponseReturnValue:
    """Edit a lemma."""
    from flask import current_app

    lemma = g.db.query(Lemma).get(lemma_id)
    if not lemma:
        flash("Lemma not found", "error")
        return redirect(url_for("lemmas.list_lemmas"))

    if request.method == "POST":
        if current_app.config.get("READONLY", False):
            flash("Cannot update: running in read-only mode", "error")
            return redirect(url_for("lemmas.view_lemma", lemma_id=lemma_id))
        # Track changes for logging
        changes: List[Tuple[str, Any, Any]] = []

        # Update basic fields
        new_lemma_text = request.form.get("lemma_text", "").strip()
        if new_lemma_text != lemma.lemma_text:
            changes.append(("lemma_text", lemma.lemma_text, new_lemma_text))
            lemma.lemma_text = new_lemma_text

        new_definition = request.form.get("definition_text", "").strip()
        if new_definition != lemma.definition_text:
            changes.append(("definition_text", lemma.definition_text, new_definition))
            lemma.definition_text = new_definition

        # Handle type/subtype changes specially
        new_pos_type = request.form.get("pos_type", "").strip()
        new_pos_subtype = request.form.get("pos_subtype", "").strip() or None

        type_changed = new_pos_type != lemma.pos_type
        subtype_changed = new_pos_subtype != lemma.pos_subtype
        # The type/subtype change itself is applied last, in save_edit below:
        # it assigns a new GUID, so it runs under the lemma write lock with
        # the commit, after every field has validated.

        # Allow manual GUID override (but only if type/subtype didn't change)
        new_guid = request.form.get("guid", "").strip() or None
        if new_guid != lemma.guid and not (type_changed or subtype_changed):
            # Retire the old GUID the same way a type/subtype change does.
            # Without this a hand-edited GUID frees its old number for reuse,
            # which is the one thing the release format does not allow.
            if lemma.guid:
                create_tombstone(
                    session=g.db,
                    guid=lemma.guid,
                    original_lemma_text=lemma.lemma_text,
                    original_pos_type=lemma.pos_type,
                    original_pos_subtype=lemma.pos_subtype,
                    replacement_guid=new_guid,
                    lemma_id=lemma.id,
                    reason=TOMBSTONE_REASON_MANUAL_CORRECTION,
                    notes="GUID reassigned by hand via the BARSUKAS edit form.",
                    changed_by=Config.OPERATION_LOG_SOURCE,
                    source=Config.OPERATION_LOG_SOURCE,
                )
                flash(f"Old GUID {lemma.guid} tombstoned; it will not be reissued.", "warning")
            changes.append(("guid", lemma.guid, new_guid))
            lemma.guid = new_guid

        # Handle difficulty level
        difficulty_str = request.form.get("difficulty_level", "").strip()
        new_difficulty = None
        if difficulty_str:
            try:
                new_difficulty = int(difficulty_str)
                # Validate
                if new_difficulty != Config.EXCLUDE_DIFFICULTY_LEVEL and (
                    new_difficulty < Config.MIN_DIFFICULTY_LEVEL
                    or new_difficulty > Config.MAX_DIFFICULTY_LEVEL
                ):
                    flash(
                        f"Difficulty level must be -1 or between {Config.MIN_DIFFICULTY_LEVEL} and {Config.MAX_DIFFICULTY_LEVEL}",
                        "error",
                    )
                    return _render_lemma_edit_form(lemma)
            except ValueError:
                flash("Invalid difficulty level", "error")
                return _render_lemma_edit_form(lemma)

        if new_difficulty != lemma.difficulty_level:
            changes.append(("difficulty_level", lemma.difficulty_level, new_difficulty))
            lemma.difficulty_level = new_difficulty

        # Handle verified checkbox
        new_verified = request.form.get("verified") == "on"
        if new_verified != lemma.verified:
            changes.append(("verified", lemma.verified, new_verified))
            lemma.verified = new_verified

        # Handle confidence
        confidence_str = request.form.get("confidence", "").strip()
        if confidence_str:
            try:
                new_confidence = float(confidence_str)
                if new_confidence != lemma.confidence:
                    changes.append(("confidence", lemma.confidence, new_confidence))
                    lemma.confidence = new_confidence
            except ValueError:
                flash("Invalid confidence value", "error")
                return _render_lemma_edit_form(lemma)

        # Handle notes and tags
        new_notes = request.form.get("notes", "").strip() or None
        if new_notes != lemma.notes:
            changes.append(("notes", lemma.notes, new_notes))
            lemma.notes = new_notes

        # The field accepts either a JSON array or a comma-separated list; both
        # are normalized to the JSON array that Lemma.tags is defined to hold.
        # Storing the raw input here would write a bare string that read_tags()
        # then has to treat as one legacy tag.
        raw_tags = request.form.get("tags", "").strip()
        try:
            parsed_tags = parse_tags_input(raw_tags)
        except ValueError as tag_error:
            flash(f"Invalid tags: {tag_error}", "error")
            return _render_lemma_edit_form(lemma)

        new_tags = serialize_tags_for_column(parsed_tags)
        if new_tags != lemma.tags:
            changes.append(("tags", lemma.tags, new_tags))
            lemma.tags = new_tags

        # Handle disambiguation
        new_disambiguation = request.form.get("disambiguation", "").strip() or None
        if new_disambiguation != lemma.disambiguation:
            changes.append(("disambiguation", lemma.disambiguation, new_disambiguation))
            lemma.disambiguation = new_disambiguation

        # Handle emoji. An emoji belongs to at most one lemma, so a clash is a
        # user error to report rather than something to silently resolve; the
        # whole edit is abandoned so the form redisplays with the input intact.
        old_emoji_values = emoji_values(lemma)
        new_emoji_entries = normalize_emoji_input(request.form.get("emoji", ""))
        if [entry["value"] for entry in new_emoji_entries] != old_emoji_values:
            try:
                assign_emoji(g.db, lemma, new_emoji_entries)
            except EmojiConflictError as emoji_error:
                # The rollback abandons every pending field change with it, so
                # the form is redisplayed from request.form rather than from
                # the (now reverted) lemma -- a redirect here would issue a
                # fresh GET and silently discard the whole edit.
                g.db.rollback()
                lemma = g.db.query(Lemma).get(lemma_id)
                if lemma is None:
                    flash("Lemma not found", "error")
                    return redirect(url_for("lemmas.list_lemmas"))
                flash(str(emoji_error), "error")
                return _render_lemma_edit_form(lemma)
            changes.append(
                (
                    "emoji",
                    " ".join(old_emoji_values),
                    " ".join(entry["value"] for entry in new_emoji_entries),
                )
            )

        edited = lemma

        def save_edit() -> Optional[Dict[str, Any]]:
            type_result: Optional[Dict[str, Any]] = None
            if type_changed or subtype_changed:
                # Use the special handler for type/subtype changes
                # This will create tombstone and regenerate GUID; translations and
                # forms go only on a type change, or forms on request.
                type_result = handle_lemma_type_subtype_change(
                    session=g.db,
                    lemma=edited,
                    new_pos_type=new_pos_type,
                    new_pos_subtype=new_pos_subtype,
                    source=Config.OPERATION_LOG_SOURCE,
                    notes=f"Type/subtype changed via BARSUKAS edit form",
                    drop_forms_on_subtype_change=bool(
                        request.form.get("drop_forms_on_subtype_change")
                    ),
                )

                # Add changes to track for user feedback
                if type_changed:
                    changes.append(
                        ("pos_type", type_result.get("old_guid", edited.pos_type), new_pos_type)
                    )
                if subtype_changed:
                    changes.append(
                        (
                            "pos_subtype",
                            edited.pos_subtype if not subtype_changed else None,
                            new_pos_subtype,
                        )
                    )

            # Log all changes
            for field_name, old_value, new_value in changes:
                log_translation_change(
                    session=g.db,
                    source=Config.OPERATION_LOG_SOURCE,
                    operation_type="lemma_update",
                    lemma_id=edited.id,
                    field_name=field_name,
                    old_value=str(old_value) if old_value is not None else None,
                    new_value=str(new_value) if new_value is not None else None,
                )
            return type_result

        if type_changed or subtype_changed:
            try:
                result = run_lemma_write(g.db, save_edit, fail_fast=True)
            except LemmaWriteBusyError as busy:
                flash(str(busy), "error")
                return _render_lemma_edit_form(lemma)
        else:
            result = save_edit()
            g.db.commit()

        # Flash informative message about the type/subtype change
        if result is not None:
            if result["tombstone_created"]:
                flash(
                    f"Type/subtype changed. Old GUID {result['old_guid']} tombstoned, "
                    f"new GUID: {result['new_guid']}",
                    "warning",
                )
            if result["translations_cleared"] > 0:
                flash(
                    f"Cleared {result['translations_cleared']} translation(s) due to type/subtype change",
                    "warning",
                )
            if result["derivative_forms_deleted"] > 0:
                flash(
                    f"Deleted {result['derivative_forms_deleted']} derivative form(s) due to type/subtype change",
                    "warning",
                )

        flash(f"Updated lemma: {lemma.lemma_text}", "success")
        return redirect(url_for("lemmas.view_lemma", lemma_id=lemma.id))

    return _render_lemma_edit_form(lemma)


@bp.route("/<lemma:lemma_id>/delete-synonym/<int:form_id>", methods=["POST"])
def delete_synonym(lemma_id: int, form_id: int) -> ResponseReturnValue:
    """Delete a single synonym or alternative form."""
    from flask import current_app

    from storage.crud.grammar_fact import update_alternate_forms_facts_after_deletion

    if current_app.config.get("READONLY", False):
        flash("Cannot delete: running in read-only mode", "error")
        return redirect(url_for("lemmas.view_lemma_related", lemma_id=lemma_id))

    # Verify the form belongs to this lemma
    form = (
        g.db.query(DerivativeForm)
        .filter(DerivativeForm.id == form_id, DerivativeForm.lemma_id == lemma_id)
        .first()
    )

    if not form:
        flash("Synonym or alternative form not found", "error")
        return redirect(url_for("lemmas.view_lemma_related", lemma_id=lemma_id))

    # Store form details for flash message and grammar fact update
    form_text = form.derivative_form_text
    form_type = form.grammatical_form.replace("_", " ").title()
    language_code = form.language_code
    grammatical_form = form.grammatical_form

    # Delete the form
    if delete_derivative_form(g.db, form_id):
        # Update grammar facts based on remaining forms
        update_alternate_forms_facts_after_deletion(
            session=g.db,
            lemma_id=lemma_id,
            language_code=language_code,
            deleted_form_type=grammatical_form,
        )

        # Log the deletion
        log_translation_change(
            session=g.db,
            source=Config.OPERATION_LOG_SOURCE,
            operation_type="derivative_form_delete",
            lemma_id=lemma_id,
            field_name=f"{language_code}_{grammatical_form}",
            old_value=form_text,
            new_value=None,
        )
        g.db.commit()
        flash(f'Deleted {form_type}: "{form_text}"', "success")
    else:
        flash(f'Failed to delete {form_type}: "{form_text}"', "error")

    return redirect(url_for("lemmas.view_lemma_related", lemma_id=lemma_id))


@bp.route("/<lemma:lemma_id>/delete-all-synonyms", methods=["POST"])
def delete_all_synonyms(lemma_id: int) -> ResponseReturnValue:
    """Delete all synonyms and/or alternative forms for a lemma."""
    from flask import current_app

    from storage.crud.grammar_fact import update_alternate_forms_facts_after_deletion

    if current_app.config.get("READONLY", False):
        flash("Cannot delete: running in read-only mode", "error")
        return redirect(url_for("lemmas.view_lemma_related", lemma_id=lemma_id))

    # Get optional filters from request
    lang_code = request.form.get("lang_code")  # Optional: filter by language
    form_category = request.form.get("form_category")  # 'synonyms', 'alternatives', or 'all'

    # Verify lemma exists
    lemma = g.db.query(Lemma).get(lemma_id)
    if not lemma:
        flash("Lemma not found", "error")
        return redirect(url_for("lemmas.list_lemmas"))

    # Build query for forms to delete
    query = g.db.query(DerivativeForm).filter(DerivativeForm.lemma_id == lemma_id)

    # Apply language filter if provided
    if lang_code:
        query = query.filter(DerivativeForm.language_code == lang_code)

    # Apply form category filter
    if form_category == "synonyms":
        query = query.filter(DerivativeForm.grammatical_form.in_(tuple(SYNONYM_GRAMMATICAL_FORMS)))
    elif form_category == "alternatives":
        query = query.filter(
            DerivativeForm.grammatical_form.in_(
                ["abbreviation", "expanded_form", "alternate_spelling", "alternative_form"]
            )
        )
    # If 'all' or not specified, delete both synonyms and alternatives

    forms_to_delete = query.all()

    if not forms_to_delete:
        flash("No matching forms found to delete", "warning")
        return redirect(url_for("lemmas.view_lemma_related", lemma_id=lemma_id))

    # Collect affected languages for grammar fact updates
    affected_languages = set(form.language_code for form in forms_to_delete)

    # Delete all matching forms
    deleted_count = 0
    for form in forms_to_delete:
        if delete_derivative_form(g.db, form.id):
            deleted_count += 1
            # Log each deletion
            log_translation_change(
                session=g.db,
                source=Config.OPERATION_LOG_SOURCE,
                operation_type="derivative_form_delete",
                lemma_id=lemma_id,
                field_name=f"{form.language_code}_{form.grammatical_form}",
                old_value=form.derivative_form_text,
                new_value=None,
            )

    # Update grammar facts for all affected languages
    # Since we may have deleted forms of multiple types, recalculate all facts (deleted_form_type=None)
    for language in affected_languages:
        update_alternate_forms_facts_after_deletion(
            session=g.db,
            lemma_id=lemma_id,
            language_code=language,
            deleted_form_type=None,  # Recalculate all types since bulk delete may affect multiple
        )
    g.db.commit()

    # Create success message
    if deleted_count > 0:
        msg = f"Deleted {deleted_count} form(s)"
        if lang_code:
            from storage.translation_helpers import get_supported_languages

            language_names = get_supported_languages()
            msg += f" for {language_names.get(lang_code, lang_code)}"
        flash(msg, "success")
    else:
        flash("Failed to delete forms", "error")

    return redirect(url_for("lemmas.view_lemma_related", lemma_id=lemma_id))


@bp.route("/<lemma:lemma_id>/add-variant", methods=["POST"])
def add_variant(lemma_id: int) -> ResponseReturnValue:
    """Add a spelling variant, expanding it into a paradigm where possible."""
    from flask import current_app

    from words.synonyms import store_spelling_variants

    if current_app.config.get("READONLY", False):
        flash("Cannot add variant: running in read-only mode", "error")
        return redirect(url_for("lemmas.view_lemma_related", lemma_id=lemma_id))

    lemma = g.db.query(Lemma).get(lemma_id)
    if not lemma:
        flash("Lemma not found", "error")
        return redirect(url_for("lemmas.list_lemmas"))

    variant_text = request.form.get("variant_text", "").strip()
    lang_code = request.form.get("lang_code", "").strip()
    variant_kind = request.form.get("variant_kind", "").strip() or VARIANT_KIND_SPELLING

    if not variant_text:
        flash("Variant spelling is required", "error")
        return redirect(url_for("lemmas.view_lemma_related", lemma_id=lemma_id))
    if not lang_code:
        flash("Language is required", "error")
        return redirect(url_for("lemmas.view_lemma_related", lemma_id=lemma_id))

    # store_spelling_variants logs one variant_create per form it writes,
    # keyed to the lemma's GUID.
    stored = store_spelling_variants(
        session=g.db,
        lemma=lemma,
        language_code=lang_code,
        alternate_spellings=[variant_text],
        variant_kind=variant_kind,
        source=Config.OPERATION_LOG_SOURCE,
    )

    if not stored:
        flash(f'Failed to add variant "{variant_text}"', "error")
        return redirect(url_for("lemmas.view_lemma_related", lemma_id=lemma_id))

    g.db.commit()

    flash(f'Added variant "{variant_text}"', "success")
    return redirect(url_for("lemmas.view_lemma_related", lemma_id=lemma_id))


@bp.route("/<lemma:lemma_id>/delete-variant-form/<int:form_id>", methods=["POST"])
def delete_variant_form(lemma_id: int, form_id: int) -> ResponseReturnValue:
    """Delete a single form of a variant paradigm."""
    from flask import current_app

    if current_app.config.get("READONLY", False):
        flash("Cannot delete: running in read-only mode", "error")
        return redirect(url_for("lemmas.view_lemma_related", lemma_id=lemma_id))

    form = (
        g.db.query(VariantForm)
        .filter(VariantForm.id == form_id, VariantForm.lemma_id == lemma_id)
        .first()
    )
    if not form:
        flash("Variant form not found", "error")
        return redirect(url_for("lemmas.view_lemma_related", lemma_id=lemma_id))

    form_text = form.variant_form_text

    # Logged before the delete, while the row is still there to describe, and
    # keyed to the owning lemma's GUID since a variant form has none of its own.
    log_entity_operation(
        session=g.db,
        source=Config.OPERATION_LOG_SOURCE,
        operation_type=VARIANT_DELETE,
        entity_guid=form.lemma.guid,
        fact={
            "language_code": form.language_code,
            "variant_kind": form.variant_kind,
            "variant_key": form.variant_key,
            "grammatical_form": form.grammatical_form,
            "text": form_text,
            "count": 1,
        },
        lemma_id=lemma_id,
    )
    if form.variant_kind == VARIANT_KIND_GENDER:
        # Its recording stays under a key a later form would reuse.
        invalidate_gender_variant_audio(
            g.db,
            form.lemma.guid,
            form.language_code,
            form.variant_key,
            None if form.is_base_form else form.grammatical_form,
        )
    g.db.delete(form)
    g.db.commit()

    flash(f'Deleted variant form: "{form_text}"', "success")
    return redirect(url_for("lemmas.view_lemma_related", lemma_id=lemma_id))


@bp.route("/<lemma:lemma_id>/delete-variant", methods=["POST"])
def delete_variant_paradigm(lemma_id: int) -> ResponseReturnValue:
    """Delete an entire variant paradigm (all forms of one spelling)."""
    from flask import current_app

    from storage.crud.variant_form import delete_variant

    if current_app.config.get("READONLY", False):
        flash("Cannot delete: running in read-only mode", "error")
        return redirect(url_for("lemmas.view_lemma_related", lemma_id=lemma_id))

    lemma = g.db.query(Lemma).get(lemma_id)
    if not lemma:
        flash("Lemma not found", "error")
        return redirect(url_for("lemmas.list_lemmas"))

    variant_key = request.form.get("variant_key", "").strip()
    lang_code = request.form.get("lang_code", "").strip()
    variant_kind = request.form.get("variant_kind", "").strip() or VARIANT_KIND_SPELLING

    if not variant_key or not lang_code:
        flash("Variant key and language are required", "error")
        return redirect(url_for("lemmas.view_lemma_related", lemma_id=lemma_id))

    # delete_variant logs one variant_delete for the paradigm, and writes
    # nothing when it matched no rows.
    deleted_count = delete_variant(
        session=g.db,
        lemma=lemma,
        variant_key=variant_key,
        language_code=lang_code,
        variant_kind=variant_kind,
        source=Config.OPERATION_LOG_SOURCE,
    )

    if deleted_count:
        g.db.commit()
        flash(f'Deleted variant "{variant_key}" ({deleted_count} form(s))', "success")
    else:
        flash(f'Variant "{variant_key}" not found', "error")

    return redirect(url_for("lemmas.view_lemma_related", lemma_id=lemma_id))
