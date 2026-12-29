#!/usr/bin/python3

"""REST API v1 routes for external and automation consumption.

MIRRORED: routes annotated with ``@mirrored_facade`` have a typed Python
wrapper in the root-level ``api/`` package (``api/lemmas.py``,
``api/sentences.py``, ``api/batch_operations.py``, ...). Edits to a mirrored
route's path, query params, or response shape MUST be made in the matching
facade in the same commit. See ``api/AGENTS.md`` for the mirroring contract.
"""

from datetime import datetime, timedelta
import json
from typing import Any, Dict, List, Optional, Tuple, Union

from barsukas.config import Config
from barsukas.routes._mirror import mirrored_facade
from clients.audio.azure_tts import AzureVoice
from clients.audio.gemini_tts import GEMINI_ENGINE, GeminiTtsVoice
from clients.audio.google_tts import GoogleTtsVoice
from clients.audio.gpt_voices import GptVoice
from clients.audio.polly_tts import PollyVoice
from flask import Response, g, jsonify, request
from flask.typing import ResponseReturnValue
from sqlalchemy import and_, case, func, or_
from sqlalchemy.exc import IntegrityError
from audioshoe.coqui.types import CoquiVoice
from audioshoe.espeak.types import EspeakVoice
from audioshoe.piper.types import PiperVoice
from audioshoe.qwen.types import QwenVoice

from storage.crud.grammar_fact import get_grammar_facts
from storage.crud.guid_tombstone import create_tombstone, get_tombstone_by_guid
from storage.models.guid_tombstone import TOMBSTONE_REASON_SYNONYM_MERGE
from storage.crud.lemma import get_lemma_by_guid
from storage.crud.lemma_tags import read_tags
from storage.crud.operation_log import (
    LEMMA_UPDATE,
    FieldChange,
    log_field_changes,
    log_translation_change,
)
from storage.crud.sentence import add_sentence, find_sentence_by_text
from storage.crud.sentence_translation import add_sentence_translation
from storage.lexeme import get_lexeme
from storage.models import (
    DerivativeForm,
    GrammarFact,
    Lemma,
    LemmaTranslation,
    Sentence,
    SentenceWordHint,
    SentenceTranslation,
    SentenceWord,
)
from storage.models.schema import (
    AudioQualityReview,
    ExternalLexemeAnnotation,
    ExternalLexemeAnnotationLemma,
    LemmaDifficultyOverride,
    BarsukasTask,
    SENSE_PROMINENCE_VALUES,
    SYNONYM_GRAMMATICAL_FORMS,
)
from storage.queries.lemma import build_lemma_search_query
from storage.translation_helpers import (
    LANGUAGE_HIERARCHY,
    TRANSLATION_STATUS_VALUES,
    ensure_english_translation,
    get_all_translations,
    get_translation_pronunciations,
    set_translation,
)
from storage.utils.guid import LemmaWriteBusyError, generate_guid, run_lemma_write
from storage.translation_rules import TranslationRejectedError
from words.lemma_creation import attach_english_forms
from workqueue.task_queue import TaskStatus, TaskType, enqueue_task
from barsukas.routes.api import bp


@bp.route("/v1/search")
@mirrored_facade("/api/v1/search", "GET")
def search_lemmas() -> ResponseReturnValue:
    """
    Search for lemmas by keyword across multiple fields.

    Query parameters:
        - q: Optional. Search query to find in lemma text, definition, disambiguation, and translations. An empty/omitted query matches all lemmas (subject to the other filters).
        - pos_type: Optional. Filter by part of speech (e.g., 'noun', 'verb')
        - difficulty: Optional. Filter by difficulty level (1-199, '-1' for excluded, 'null' for not set)
        - limit: Optional. Maximum number of results to return (default: 20, max: 100)
        - offset: Optional. Number of results to skip for pagination (default: 0)

    Returns a list of matching lemmas with enough information to distinguish between them.
    Each result includes:
        - guid: The lemma's unique identifier
        - lemma_text: The lemma's base form (in English)
        - definition: The English definition (truncated if very long)
        - pos_type: Part of speech type
        - pos_subtype: Part of speech subtype (if populated)
        - difficulty_level: Difficulty level (or null)
        - disambiguation: Disambiguation text (or null)
        - translations: Sample of available translations (up to 3 languages)
        - verified: Whether the lemma has been verified

    The results are ordered by relevance (exact matches first, then starts-with, then contains).

    Example:
        GET /api/v1/search?q=tire
        GET /api/v1/search?q=dog&pos_type=noun&difficulty=1
        GET /api/v1/search?q=gyventi&limit=10&offset=0
    """
    # Get query parameters
    search_query = request.args.get("q", "").strip()
    pos_type = request.args.get("pos_type", "").strip()
    difficulty = request.args.get("difficulty", "").strip()

    # Pagination parameters
    try:
        limit = min(int(request.args.get("limit", "20")), 100)  # Max 100 results
    except ValueError:
        limit = 20

    try:
        offset = max(int(request.args.get("offset", "0")), 0)
    except ValueError:
        offset = 0

    # An empty 'q' is a valid query meaning "match all lemmas" (subject to the
    # other filters and pagination); build_lemma_search_query skips the text
    # filter when search is falsy and orders by difficulty/alphabetically.

    # Build the search query using existing function
    query = build_lemma_search_query(
        session=g.db,
        search=search_query,
        pos_type=pos_type or None,
        difficulty=difficulty or None,
    )

    # Get total count before pagination
    total_count = query.count()

    # Apply pagination
    results = query.limit(limit).offset(offset).all()

    # Bulk fetch all translations for all results in ONE query (replaces N separate queries)
    from barsukas.helpers.db_optimization import bulk_get_translations_for_lemmas

    all_translations_by_lemma = bulk_get_translations_for_lemmas(g.db, results)

    # Serialize results with enough info to distinguish between them
    lemmas_data = []
    for lemma in results:
        # Get translations from bulk-fetched data
        all_translations_raw = all_translations_by_lemma.get(lemma.id, {"en": lemma.lemma_text})
        all_translations = {
            k: v for k, v in all_translations_raw.items() if v is not None and v.strip()
        }

        # Pick up to 3 translations to show (follows LANGUAGE_HIERARCHY from translation_helpers)
        # Exclude 'en' since it's the source language (stored in lemma_text, not as a translation)
        priority_langs = [lang for lang in LANGUAGE_HIERARCHY if lang != "en"]
        sample_translations = {}
        for lang in priority_langs:
            if lang in all_translations:
                sample_translations[lang] = all_translations[lang]
                if len(sample_translations) >= 3:
                    break

        # If we don't have 3 yet, add any remaining
        if len(sample_translations) < 3:
            for lang, trans in all_translations.items():
                if lang not in sample_translations:
                    sample_translations[lang] = trans
                    if len(sample_translations) >= 3:
                        break

        # Truncate definition if very long (keep first 200 chars)
        definition = lemma.definition_text or ""
        if len(definition) > 200:
            definition = definition[:197] + "..."

        lemmas_data.append(
            {
                "guid": lemma.guid,
                "lemma_text": lemma.lemma_text,
                "definition": definition,
                "pos_type": lemma.pos_type,
                "pos_subtype": _serialize_value(lemma.pos_subtype),
                "difficulty_level": _serialize_value(lemma.difficulty_level),
                "disambiguation": _serialize_value(lemma.disambiguation),
                "translations": sample_translations,
                "verified": lemma.verified,
            }
        )

    # Build metadata
    metadata = {
        "query": search_query,
        "total_results": total_count,
        "limit": limit,
        "offset": offset,
        "returned": len(lemmas_data),
    }

    if pos_type:
        metadata["pos_type_filter"] = pos_type
    if difficulty:
        metadata["difficulty_filter"] = difficulty

    # Add pagination info
    metadata["has_more"] = (offset + limit) < total_count
    if metadata["has_more"]:
        metadata["next_offset"] = offset + limit

    return _build_success_response(lemmas_data, metadata)


@bp.route("/v1/lemmas/by-difficulty")
@mirrored_facade("/api/v1/lemmas/by-difficulty", "GET")
def list_lemmas_by_difficulty() -> ResponseReturnValue:
    """List lemmas at one difficulty level without requiring query text."""
    difficulty = request.args.get("difficulty", "").strip()
    if not difficulty:
        return _build_error_response("Query parameter 'difficulty' is required", 400)

    pos_type = request.args.get("pos_type", "").strip()
    missing_translation = request.args.get("missing_translation", "").strip().lower()
    try:
        limit = min(int(request.args.get("limit", "200")), 1000)
    except ValueError:
        limit = 200

    try:
        offset = max(int(request.args.get("offset", "0")), 0)
    except ValueError:
        offset = 0

    query = build_lemma_search_query(
        session=g.db,
        search=None,
        pos_type=pos_type or None,
        difficulty=difficulty,
    )
    if missing_translation:
        query = query.outerjoin(
            LemmaTranslation,
            and_(
                LemmaTranslation.lemma_id == Lemma.id,
                LemmaTranslation.language_code == missing_translation,
            ),
        ).filter(
            or_(
                LemmaTranslation.id.is_(None),
                func.trim(LemmaTranslation.translation) == "",
            )
        )
    total_count = query.count()
    results = query.order_by(Lemma.id.asc()).limit(limit).offset(offset).all()

    lemmas_data: List[Dict[str, Any]] = []
    for lemma in results:
        lemma_data: Dict[str, Any] = {
            "guid": lemma.guid,
            "lemma_text": lemma.lemma_text,
            "definition": lemma.definition_text,
            "pos_type": lemma.pos_type,
            "pos_subtype": _serialize_value(lemma.pos_subtype),
            "difficulty_level": _serialize_value(lemma.difficulty_level),
            "disambiguation": _serialize_value(lemma.disambiguation),
            "lexical_gap_reason": _serialize_value(lemma.lexical_gap_reason),
            "verified": lemma.verified,
        }
        if missing_translation:
            lemma_data["translation_absence"] = {
                missing_translation: _build_translation_absence_metadata(lemma, missing_translation)
            }
        lemmas_data.append(lemma_data)

    metadata = {
        "difficulty_filter": difficulty,
        "total_results": total_count,
        "limit": limit,
        "offset": offset,
        "returned": len(lemmas_data),
        "has_more": (offset + limit) < total_count,
    }
    if metadata["has_more"]:
        metadata["next_offset"] = offset + limit
    if pos_type:
        metadata["pos_type_filter"] = pos_type
    if missing_translation:
        metadata["missing_translation"] = missing_translation

    return _build_success_response(lemmas_data, metadata)


@bp.route("/v1/lemmas/translations")
@mirrored_facade("/api/v1/lemmas/translations", "GET")
def get_lemmas_translations_bulk() -> ResponseReturnValue:
    """Return translations for multiple GUIDs in one request."""
    guids_raw = request.args.get("guids", "").strip()
    if not guids_raw:
        return _build_error_response("Query parameter 'guids' is required", 400)

    guids = [guid.strip() for guid in guids_raw.split(",") if guid.strip()]
    if not guids:
        return _build_error_response("No valid GUIDs provided in 'guids'", 400)

    language_filter = request.args.get("language", "").strip().lower()
    lemmas = g.db.query(Lemma).filter(Lemma.guid.in_(guids)).all()
    lemma_by_guid = {lemma.guid: lemma for lemma in lemmas}

    data: Dict[str, Dict[str, str]] = {}
    translation_absence: Dict[str, Dict[str, Dict[str, Any]]] = {}
    translation_metadata: Dict[str, Dict[str, Dict[str, Any]]] = {}
    missing_guids: List[str] = []
    for guid in guids:
        lemma = lemma_by_guid.get(guid)
        if lemma is None:
            missing_guids.append(guid)
            continue
        all_translations_raw = get_all_translations(g.db, lemma)
        all_translations = {
            key: value
            for key, value in all_translations_raw.items()
            if value is not None and value.strip()
        }
        if language_filter:
            value = all_translations.get(language_filter)
            data[guid] = {language_filter: value} if value else {}
            if not value:
                translation_absence[guid] = {
                    language_filter: _build_translation_absence_metadata(lemma, language_filter)
                }
            row_metadata = _get_translation_status_metadata(lemma, [language_filter])
            if row_metadata:
                translation_metadata[guid] = row_metadata
        else:
            data[guid] = all_translations
            row_metadata = _get_translation_status_metadata(lemma, list(all_translations.keys()))
            if row_metadata:
                translation_metadata[guid] = row_metadata

    metadata: Dict[str, Any] = {
        "requested_guids": guids,
        "found_count": len(data),
        "missing_guids": missing_guids,
        "requested_language": language_filter or None,
    }
    if translation_absence:
        metadata["translation_absence"] = translation_absence
    if translation_metadata:
        metadata["translation_metadata"] = translation_metadata

    return _build_success_response(data, metadata)


def _serialize_value(value: Any, field_name: str = "") -> Any:
    """
    Serialize a value for JSON response, preserving None/null for unpopulated fields.

    This helps distinguish between:
    - None/null: field hasn't been populated yet
    - False: field is explicitly false
    - Empty string: field is explicitly empty (but populated)
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        return value
    return str(value)


class _LemmaItemError(ValueError):
    """An invalid item of a /v1/lemmas/add batch; the message is the error response."""


def _build_error_response(message: str, status_code: int = 400) -> ResponseReturnValue:
    """Build a standardized error response."""
    return jsonify({"error": message}), status_code


def _build_success_response(
    data: Union[Dict[str, Any], List[Dict[str, Any]]], metadata: Optional[Dict[str, Any]] = None
) -> ResponseReturnValue:
    """Build a standardized success response with optional metadata."""
    response: Dict[str, Any] = {"data": data}
    if metadata:
        response["metadata"] = metadata
    return jsonify(response)


def _require_model() -> Tuple[Optional[str], Optional[ResponseReturnValue]]:
    payload = request.get_json(silent=True) or {}
    model = payload.get("model")
    if not isinstance(model, str) or not model.strip():
        return None, _build_error_response("model is required and must be a non-empty string")
    return model.strip(), None


def _require_languages(
    payload: Dict[str, Any],
) -> Tuple[Optional[List[str]], Optional[ResponseReturnValue]]:
    """Read a required list of language codes from the JSON payload.

    The server API accepts only the plural ``languages`` list; single-language
    callers pass a one-element list. The typed Python facade in ``api/`` may
    expose a singular ``language`` convenience that it collapses to a list.
    """
    raw_value = payload.get("languages")
    if raw_value is None:
        return None, _build_error_response("languages is required")
    if not isinstance(raw_value, list) or not raw_value:
        return None, _build_error_response("languages must be a non-empty list of strings")
    languages: List[str] = []
    for item in raw_value:
        if not isinstance(item, str) or not item.strip():
            return None, _build_error_response("languages must contain non-empty strings")
        languages.append(item.strip())
    return languages, None


@bp.route("/v1/agents/lemma/<guid>/add-missing-translations", methods=["POST"])
@mirrored_facade("/api/v1/agents/lemma/<guid>/add-missing-translations", "POST")
def queue_add_missing_translations(guid: str) -> ResponseReturnValue:
    payload = request.get_json(silent=True) or {}
    model, error = _require_model()
    if error is not None:
        return error
    languages, language_error = _require_languages(payload)
    if language_error is not None:
        return language_error
    assert model is not None
    assert languages is not None
    return _queue_task_for_guid_with_optional_batch(
        guid,
        TaskType.ADD_MISSING_TRANSLATIONS,
        {"model": model, "languages": languages},
        dedup_key=f"{TaskType.ADD_MISSING_TRANSLATIONS}:{{lemma_id}}:{':'.join(sorted(languages))}",
        batch_dedup_prefix=str(TaskType.ADD_MISSING_TRANSLATIONS),
    )


def _queue_task_for_guid(
    guid: str, task_type: str, payload: Dict[str, Any], dedup_key: str
) -> ResponseReturnValue:
    lemma = get_lemma_by_guid(g.db, guid)
    if lemma is None:
        return _build_error_response(f"Lemma with GUID '{guid}' not found", 404)
    result = enqueue_task(
        g.db,
        task_type=task_type,
        target_type="lemma",
        target_id=lemma.id,
        payload={
            "schema_version": 1,
            "lemma_id": lemma.id,
            **payload,
            "source_component": "barsukas.api",
        },
        dedup_key=dedup_key.format(lemma_id=lemma.id),
    )
    return _build_success_response({"queued": result.created}, {"guid": guid, **payload})


def _queue_task_for_guid_with_optional_batch(
    guid: str,
    task_type: str,
    payload: Dict[str, Any],
    *,
    dedup_key: str,
    batch_dedup_prefix: str,
) -> ResponseReturnValue:
    request_payload = request.get_json(silent=True) or {}
    use_batch = bool(request_payload.get("batch", False))
    batch_window_minutes = int(request_payload.get("batch_window_minutes", 10))
    if batch_window_minutes < 1 or batch_window_minutes > 10:
        return _build_error_response("batch_window_minutes must be between 1 and 10")
    if not use_batch:
        return _queue_task_for_guid(guid, task_type, payload, dedup_key)

    lemma = get_lemma_by_guid(g.db, guid)
    if lemma is None:
        return _build_error_response(f"Lemma with GUID '{guid}' not found", 404)

    window_index = int(datetime.utcnow().timestamp() // (batch_window_minutes * 60))
    model_name = str(payload.get("model", ""))
    language_code = str(payload.get("language_code", payload.get("lang_code", "")))
    languages = payload.get("languages")
    languages_key = ""
    if isinstance(languages, list):
        languages_key = ":".join(sorted(str(language_code) for language_code in languages))
    batch_dedup_key = f"{batch_dedup_prefix}:{window_index}:{batch_window_minutes}:{model_name}:{language_code}:{languages_key}"
    existing = (
        g.db.query(BarsukasTask)
        .filter(
            BarsukasTask.dedup_key == batch_dedup_key,
            BarsukasTask.status.in_(TaskStatus.ACTIVE),
            BarsukasTask.created_at >= datetime.utcnow() - timedelta(minutes=batch_window_minutes),
        )
        .order_by(BarsukasTask.created_at.desc())
        .first()
    )
    if existing:
        existing_payload = json.loads(existing.payload or "{}")
        lemma_ids = set(existing_payload.get("lemma_ids", []))
        lemma_ids.add(lemma.id)
        existing_payload["lemma_ids"] = sorted(lemma_ids)
        existing.payload = json.dumps(existing_payload)
        g.db.flush()
        return _build_success_response(
            {"queued": False, "batched": True},
            {
                "guid": guid,
                **payload,
                "batch": True,
                "batch_window_minutes": batch_window_minutes,
                "batch_task_id": existing.id,
            },
        )

    result = enqueue_task(
        g.db,
        task_type=task_type,
        target_type="batch",
        target_id=None,
        payload={
            "schema_version": 1,
            **payload,
            "lemma_ids": [lemma.id],
            "batch": True,
            "source_component": "barsukas.api",
        },
        dedup_key=batch_dedup_key,
    )
    return _build_success_response(
        {"queued": result.created, "batched": True},
        {
            "guid": guid,
            **payload,
            "batch": True,
            "batch_window_minutes": batch_window_minutes,
            "batch_task_id": result.task.id,
        },
    )


@bp.route("/v1/agents/lemma/<guid>/generate-pronunciations", methods=["POST"])
@mirrored_facade("/api/v1/agents/lemma/<guid>/generate-pronunciations", "POST")
def queue_generate_pronunciations(guid: str) -> ResponseReturnValue:
    model, error = _require_model()
    if error is not None:
        return error
    payload = request.get_json(silent=True) or {}
    language_code = payload.get("language_code", payload.get("lang_code", "en"))
    assert model is not None
    return _queue_task_for_guid_with_optional_batch(
        guid,
        TaskType.GENERATE_PRONUNCIATIONS,
        {"language_code": language_code, "model": model},
        dedup_key=f"{TaskType.GENERATE_PRONUNCIATIONS}:{{lemma_id}}:{language_code}",
        batch_dedup_prefix=str(TaskType.GENERATE_PRONUNCIATIONS),
    )


@bp.route("/v1/agents/lemma/<guid>/generate-forms", methods=["POST"])
@mirrored_facade("/api/v1/agents/lemma/<guid>/generate-forms", "POST")
def queue_generate_forms(guid: str) -> ResponseReturnValue:
    model, error = _require_model()
    if error is not None:
        return error
    payload = request.get_json(silent=True) or {}
    language_code = payload.get("language_code", payload.get("lang_code", "lt"))
    assert model is not None
    return _queue_task_for_guid_with_optional_batch(
        guid,
        TaskType.GENERATE_FORMS,
        {"language_code": language_code, "model": model},
        dedup_key=f"{TaskType.GENERATE_FORMS}:{{lemma_id}}:{language_code}",
        batch_dedup_prefix=str(TaskType.GENERATE_FORMS),
    )


@bp.route("/v1/agents/lemma/<guid>/generate-synonyms", methods=["POST"])
@mirrored_facade("/api/v1/agents/lemma/<guid>/generate-synonyms", "POST")
def queue_generate_synonyms(guid: str) -> ResponseReturnValue:
    model, error = _require_model()
    if error is not None:
        return error
    payload = request.get_json(silent=True) or {}
    language_code = payload.get("language_code", payload.get("lang_code", "en"))
    assert model is not None
    return _queue_task_for_guid_with_optional_batch(
        guid,
        TaskType.GENERATE_SYNONYMS,
        {"language_code": language_code, "model": model},
        dedup_key=f"{TaskType.GENERATE_SYNONYMS}:{{lemma_id}}:{language_code}",
        batch_dedup_prefix=str(TaskType.GENERATE_SYNONYMS),
    )


@bp.route("/v1/agents/lemma/<guid>/check-definition", methods=["POST"])
@mirrored_facade("/api/v1/agents/lemma/<guid>/check-definition", "POST")
def check_definition_by_guid(guid: str) -> ResponseReturnValue:
    model, error = _require_model()
    if error is not None:
        return error
    from storage.backend.config import BackendType, DataSourceConfig
    from words.validation import LemmaValidationService

    lemma = get_lemma_by_guid(g.db, guid)
    if lemma is None:
        return _build_error_response(f"Lemma with GUID '{guid}' not found", 404)
    service = LemmaValidationService(
        config=DataSourceConfig(
            backend_type=BackendType.SQLITE,
            sqlite_path=Config.DB_PATH,
            model=model,
            debug=Config.DEBUG,
        )
    )
    result = service.check_single_definition(lemma, session=g.db)
    status = (
        "ok"
        if bool(result.get("is_valid")) and float(result.get("confidence", 0)) >= 0.7
        else "issues_found"
    )
    return _build_success_response(
        {
            "status": status,
            "issues": result.get("issues", []),
            "confidence_summary": {"confidence": result.get("confidence", 0)},
        },
        {"guid": guid, "model": model},
    )


@bp.route("/v1/agents/lemma/<guid>/check-disambiguation", methods=["POST"])
@mirrored_facade("/api/v1/agents/lemma/<guid>/check-disambiguation", "POST")
def check_disambiguation_by_guid(guid: str) -> ResponseReturnValue:
    model, error = _require_model()
    if error is not None:
        return error
    from storage.backend.config import BackendType, DataSourceConfig
    from words.validation import LemmaValidationService

    lemma = get_lemma_by_guid(g.db, guid)
    if lemma is None:
        return _build_error_response(f"Lemma with GUID '{guid}' not found", 404)
    service = LemmaValidationService(
        config=DataSourceConfig(
            backend_type=BackendType.SQLITE,
            sqlite_path=Config.DB_PATH,
            model=model,
            debug=Config.DEBUG,
        )
    )
    result = service.check_single_disambiguation(lemma, session=g.db)
    issues = [] if not result.get("needs_disambiguation") else [result]
    return _build_success_response(
        {
            "status": "ok" if not issues else "issues_found",
            "issues": issues,
            "confidence_summary": {"duplicate_count": result.get("duplicate_count", 0)},
        },
        {"guid": guid, "model": model},
    )


@bp.route("/v1/agents/lemma/<guid>/check-translations", methods=["POST"])
@mirrored_facade("/api/v1/agents/lemma/<guid>/check-translations", "POST")
def check_translations_by_guid(guid: str) -> ResponseReturnValue:
    model, error = _require_model()
    if error is not None:
        return error
    from storage.backend.config import BackendType, DataSourceConfig
    from storage.translation_helpers import LANGUAGE_FIELDS
    from words.llm_validators import validate_all_translations_for_word
    from words.translation_workflow import TranslationWorkflow

    lemma = get_lemma_by_guid(g.db, guid)
    if lemma is None:
        return _build_error_response(f"Lemma with GUID '{guid}' not found", 404)
    workflow = TranslationWorkflow(
        config=DataSourceConfig(
            backend_type=BackendType.SQLITE,
            sqlite_path=Config.DB_PATH,
            model=model,
            debug=Config.DEBUG,
        )
    )
    translations = {
        lc: t for lc in LANGUAGE_FIELDS.keys() if (t := workflow.get_translation(g.db, lemma, lc))
    }
    validation_results = validate_all_translations_for_word(
        lemma.lemma_text, translations, lemma.pos_type, model
    )
    issues = [
        value
        for value in validation_results.values()
        if (not value["is_correct"] or not value["is_lemma_form"]) and value["confidence"] >= 0.7
    ]
    return _build_success_response(
        {
            "status": "ok" if not issues else "issues_found",
            "issues": issues,
            "confidence_summary": {"translations_checked": len(translations)},
        },
        {"guid": guid, "model": model},
    )


@bp.route("/v1/agents/lemma/<guid>/check-pronunciations", methods=["POST"])
@mirrored_facade("/api/v1/agents/lemma/<guid>/check-pronunciations", "POST")
def check_pronunciations_by_guid(guid: str) -> ResponseReturnValue:
    model, error = _require_model()
    if error is not None:
        return error
    from words.llm_validators import validate_pronunciation

    lemma = get_lemma_by_guid(g.db, guid)
    if lemma is None:
        return _build_error_response(f"Lemma with GUID '{guid}' not found", 404)
    forms = g.db.query(DerivativeForm).filter(DerivativeForm.lemma_id == lemma.id).all()
    issues: List[Dict[str, Any]] = []
    confidences: List[float] = []
    assert model is not None
    for form in forms:
        result = validate_pronunciation(
            form.derivative_form_text,
            form.ipa_pronunciation,
            form.phonetic_pronunciation,
            lemma.pos_type,
            definition=lemma.definition_text,
            model=model,
        )
        confidences.append(float(result.get("confidence", 0)))
        if result.get("needs_update") and float(result.get("confidence", 0)) >= 0.7:
            issues.append(result)
    avg_conf = sum(confidences) / len(confidences) if confidences else 0.0
    return _build_success_response(
        {
            "status": "ok" if not issues else "issues_found",
            "issues": issues,
            "confidence_summary": {"forms_checked": len(forms), "average_confidence": avg_conf},
        },
        {"guid": guid, "model": model},
    )


@bp.route("/v1/lemma/<guid>")
@mirrored_facade("/api/v1/lemma/<guid>", "GET")
def get_lemma_info(guid: str) -> ResponseReturnValue:
    """
    Get basic information about a lemma by GUID.

    Returns:
        - guid: The lemma's unique identifier
        - lemma_text: The lemma's base form (in English)
        - definition: The English definition
        - pos_type: Part of speech type (noun, verb, etc.)
        - pos_subtype: Part of speech subtype (if populated)
        - difficulty_level: Difficulty level (1-199, or -1 for excluded, or null if not set)
        - verified: Whether the lemma has been human-verified
        - tags: List of tags (empty list if none); see /api/v1/lemma/<guid>/tags
        - disambiguation: Disambiguation text (or null)

    Example:
        GET /api/v1/lemma/N01_001
    """
    lemma = get_lemma_by_guid(g.db, guid)

    if not lemma:
        return _build_error_response(f"Lemma with GUID '{guid}' not found", 404)

    data = {
        "guid": lemma.guid,
        "lemma_text": lemma.lemma_text,
        "definition": lemma.definition_text,
        "pos_type": lemma.pos_type,
        "pos_subtype": _serialize_value(lemma.pos_subtype),
        "difficulty_level": _serialize_value(lemma.difficulty_level),
        "verified": lemma.verified,
        "tags": read_tags(lemma),
        "disambiguation": _serialize_value(lemma.disambiguation),
        "lexical_gap_reason": _serialize_value(lemma.lexical_gap_reason),
    }

    return _build_success_response(data)


@bp.route("/v1/lemma/<guid>", methods=["POST", "PATCH"])
@mirrored_facade("/api/v1/lemma/<guid>", "POST")
@mirrored_facade("/api/v1/lemma/<guid>", "PATCH")
def update_lemma_info(guid: str) -> ResponseReturnValue:
    """Update mutable lemma fields.

    Supports:
      - ``difficulty_level``: integer in configured range, ``-1`` to exclude,
        or ``null`` to unset.
    """
    lemma = get_lemma_by_guid(g.db, guid)
    if not lemma:
        return _build_error_response(f"Lemma with GUID '{guid}' not found", 404)

    payload = request.get_json(silent=True) or {}
    if "difficulty_level" not in payload:
        return _build_error_response("JSON body must include 'difficulty_level'", 400)

    difficulty_value = payload["difficulty_level"]
    if difficulty_value is None:
        new_difficulty_level: Optional[int] = None
    else:
        try:
            new_difficulty_level = int(difficulty_value)
        except (TypeError, ValueError):
            return _build_error_response("difficulty_level must be an integer or null", 400)

        if new_difficulty_level != Config.EXCLUDE_DIFFICULTY_LEVEL and (
            new_difficulty_level < Config.MIN_DIFFICULTY_LEVEL
            or new_difficulty_level > Config.MAX_DIFFICULTY_LEVEL
        ):
            return _build_error_response(
                f"difficulty_level must be between {Config.MIN_DIFFICULTY_LEVEL} and "
                f"{Config.MAX_DIFFICULTY_LEVEL}, or {Config.EXCLUDE_DIFFICULTY_LEVEL}",
                400,
            )

    old_difficulty_level = lemma.difficulty_level
    lemma.difficulty_level = new_difficulty_level
    log_field_changes(
        g.db,
        source=Config.OPERATION_LOG_SOURCE,
        operation_type=LEMMA_UPDATE,
        entity_guid=lemma.guid,
        changes=[FieldChange("difficulty_level", old_difficulty_level, new_difficulty_level)],
        lemma_id=lemma.id,
    )
    g.db.commit()

    return _build_success_response(
        {
            "guid": lemma.guid,
            "difficulty_level": _serialize_value(lemma.difficulty_level),
            "previous_difficulty_level": _serialize_value(old_difficulty_level),
            "updated": old_difficulty_level != lemma.difficulty_level,
        }
    )


_ADD_LEMMAS_MAX = 100


@bp.route("/v1/lemmas/add", methods=["POST"])
@mirrored_facade("/api/v1/lemmas/add", "POST")
def add_lemmas() -> ResponseReturnValue:
    """Create one or more lemmas, returning their generated GUIDs.

    JSON body:
      - ``lemmas``: non-empty list (max 100) of objects, each requiring
        ``lemma_text``, ``definition_text``, ``pos_type`` and ``pos_subtype``.
        Optional per-lemma fields: ``difficulty_level`` (int in the configured
        range, ``-1`` to exclude, or ``null``/omitted to leave unset) and
        ``translations`` (mapping of language code to translation text used to
        seed initial translations), and ``disambiguation`` (a distinct sense label).

    Unlabeled entries match by headword and part of speech. Labeled entries
    match by headword, part of speech, and either the label or the definition.
    Matching entries are returned unchanged. New GUIDs are assigned from the
    ``pos_type``/``pos_subtype`` prefix.
    """
    payload = request.get_json(silent=True) or {}
    lemmas_raw = payload.get("lemmas")
    if not isinstance(lemmas_raw, list) or not lemmas_raw:
        return _build_error_response("lemmas must be a non-empty list")
    if len(lemmas_raw) > _ADD_LEMMAS_MAX:
        return _build_error_response(f"lemmas may contain at most {_ADD_LEMMAS_MAX} items")

    results: List[Dict[str, Any]] = []
    created_count = 0
    already_exists_count = 0

    def add_items() -> None:
        """Validate and create every item; any invalid item rolls back the batch."""
        nonlocal created_count, already_exists_count
        for index, item in enumerate(lemmas_raw):
            if not isinstance(item, dict):
                raise _LemmaItemError(f"lemmas[{index}] must be an object")

            required_fields: Dict[str, str] = {}
            for field_name in ("lemma_text", "definition_text", "pos_type", "pos_subtype"):
                field_value = item.get(field_name)
                if not isinstance(field_value, str) or not field_value.strip():
                    raise _LemmaItemError(
                        f"lemmas[{index}].{field_name} is required and must be a non-empty string"
                    )
                required_fields[field_name] = field_value.strip()
            lemma_text = required_fields["lemma_text"]
            definition_text = required_fields["definition_text"]
            pos_type = required_fields["pos_type"]
            pos_subtype = required_fields["pos_subtype"]
            label_value = item.get("disambiguation")
            disambiguation: Optional[str] = None
            if "disambiguation" in item:
                if not isinstance(label_value, str) or not label_value.strip():
                    raise _LemmaItemError(
                        f"lemmas[{index}].disambiguation must be a non-empty string"
                    )
                disambiguation = label_value.strip()

            difficulty_value = item.get("difficulty_level")
            if difficulty_value is None:
                difficulty_level: Optional[int] = None
            else:
                try:
                    difficulty_level = int(difficulty_value)
                except (TypeError, ValueError):
                    raise _LemmaItemError(
                        f"lemmas[{index}].difficulty_level must be an integer or null"
                    )
                if difficulty_level != Config.EXCLUDE_DIFFICULTY_LEVEL and (
                    difficulty_level < Config.MIN_DIFFICULTY_LEVEL
                    or difficulty_level > Config.MAX_DIFFICULTY_LEVEL
                ):
                    raise _LemmaItemError(
                        f"lemmas[{index}].difficulty_level must be between "
                        f"{Config.MIN_DIFFICULTY_LEVEL} and {Config.MAX_DIFFICULTY_LEVEL}, "
                        f"or {Config.EXCLUDE_DIFFICULTY_LEVEL}"
                    )

            prominence_value = item.get("sense_prominence")
            sense_prominence: Optional[str] = None
            if prominence_value is not None:
                if (
                    not isinstance(prominence_value, str)
                    or prominence_value not in SENSE_PROMINENCE_VALUES
                ):
                    raise _LemmaItemError(
                        f"lemmas[{index}].sense_prominence must be one of "
                        f"{sorted(SENSE_PROMINENCE_VALUES)} or null"
                    )
                sense_prominence = prominence_value

            translations_raw = item.get("translations")
            translations: Dict[str, str] = {}
            if translations_raw is not None:
                if not isinstance(translations_raw, dict):
                    raise _LemmaItemError(
                        f"lemmas[{index}].translations must be an object mapping language to text"
                    )
                for lang_code, translation_text in translations_raw.items():
                    if not isinstance(lang_code, str) or not lang_code.strip():
                        raise _LemmaItemError(
                            f"lemmas[{index}].translations has an invalid language code"
                        )
                    if not isinstance(translation_text, str) or not translation_text.strip():
                        raise _LemmaItemError(
                            f"lemmas[{index}].translations[{lang_code}] must be a non-empty string"
                        )
                    translations[lang_code.strip().lower()] = translation_text.strip()

            matching_lemmas = g.db.query(Lemma).filter(
                Lemma.lemma_text == lemma_text, Lemma.pos_type == pos_type
            )
            if disambiguation is not None:
                matching_lemmas = matching_lemmas.filter(
                    (Lemma.disambiguation == disambiguation)
                    | (Lemma.definition_text == definition_text)
                )
            existing = matching_lemmas.order_by(Lemma.id).first()
            if existing is not None:
                results.append(
                    {
                        "lemma_text": lemma_text,
                        "pos_type": pos_type,
                        "guid": existing.guid,
                        "status": "already_exists",
                    }
                )
                already_exists_count += 1
                continue

            try:
                guid = generate_guid(g.db, pos_type, pos_subtype)
            except ValueError as exc:
                raise _LemmaItemError(f"lemmas[{index}]: {exc}")

            new_lemma = Lemma(
                lemma_text=lemma_text,
                definition_text=definition_text,
                pos_type=pos_type,
                pos_subtype=pos_subtype,
                disambiguation=disambiguation,
                guid=guid,
                difficulty_level=difficulty_level,
                confidence=0.0,
                verified=False,
            )
            if sense_prominence is not None:
                new_lemma.sense_prominence = sense_prominence
            g.db.add(new_lemma)
            g.db.flush()
            ensure_english_translation(g.db, new_lemma)
            attach_english_forms(g.db, new_lemma, source=Config.OPERATION_LOG_SOURCE)

            log_translation_change(
                session=g.db,
                source=Config.OPERATION_LOG_SOURCE,
                operation_type="lemma_create",
                lemma_id=new_lemma.id,
                field_name="created",
                old_value=None,
                new_value=f"{lemma_text} ({pos_type})",
            )

            seeded_languages: List[str] = []
            for lang_code, translation_text in translations.items():
                try:
                    set_translation(g.db, new_lemma, lang_code, translation_text)
                except TranslationRejectedError as exc:
                    raise _LemmaItemError(f"{lemma_text}: {exc}")
                log_translation_change(
                    session=g.db,
                    source=Config.OPERATION_LOG_SOURCE,
                    operation_type="translation_add",
                    lemma_id=new_lemma.id,
                    field_name=f"{lang_code}_translation",
                    old_value=None,
                    new_value=translation_text,
                )
                seeded_languages.append(lang_code)

            results.append(
                {
                    "lemma_text": lemma_text,
                    "pos_type": pos_type,
                    "pos_subtype": pos_subtype,
                    "guid": guid,
                    "difficulty_level": _serialize_value(difficulty_level),
                    "translations": sorted(seeded_languages),
                    "status": "created",
                }
            )
            created_count += 1

    # Every new lemma takes a GUID, so the whole batch runs under the lemma
    # write lock; an API caller is told at once when the lock is busy.
    try:
        run_lemma_write(g.db, add_items, fail_fast=True)
    except _LemmaItemError as item_error:
        return _build_error_response(str(item_error))
    except LemmaWriteBusyError as busy:
        return _build_error_response(str(busy), status_code=409)

    return _build_success_response(
        results,
        {
            "total": len(lemmas_raw),
            "created": created_count,
            "already_exists": already_exists_count,
        },
    )


MAX_EXISTS_WORDS = 150


@bp.route("/v1/words/exists", methods=["POST"])
@mirrored_facade("/api/v1/words/exists", "POST")
def words_exist_endpoint() -> ResponseReturnValue:
    """Check which of a list of English words the database already accounts for.

    This is the exact-accounting counterpart to ``/v1/search``: it answers the
    same question ``/v1/words/add`` asks before minting anything, so a caller
    surveying a wordlist gets the same verdict the add endpoint will. A word
    counts as existing if it appears as a lemma, a disambiguated lemma, an
    English derivative form, or an alternate spelling in ``variant_forms``.

    Makes no LLM call and writes nothing.

    JSON body:
      - ``words``: list of English words to check (required, max 150).
      - ``include_exclusions``: also count words on the English exclusions list.
        Optional, default true -- matching how ``/v1/words/add`` gates imports,
        so a word rejected once is not re-proposed. Pass false to measure
        dictionary coverage, where an excluded word is genuinely absent.

    Returns a ``data`` object mapping each word (lowercased) to a boolean.
    """
    from storage.queries.lemma import filter_existing_english_words

    payload = request.get_json(silent=True) or {}
    words = payload.get("words")
    if not isinstance(words, list) or not words:
        return _build_error_response("words is required and must be a non-empty list")
    if not all(isinstance(word, str) for word in words):
        return _build_error_response("words must be a list of strings")
    if len(words) > MAX_EXISTS_WORDS:
        return _build_error_response(
            f"words may contain at most {MAX_EXISTS_WORDS} entries; got {len(words)}"
        )

    include_exclusions = payload.get("include_exclusions", True)
    if not isinstance(include_exclusions, bool):
        return _build_error_response("include_exclusions must be a boolean")

    existing = filter_existing_english_words(g.db, words, include_exclusions=include_exclusions)

    # Key on the normalized word, since that is what the helper reports back and
    # what "already exists" is actually keyed on. Duplicates in the request
    # collapse to one entry.
    results = {}
    for word in words:
        normalized = word.strip().lower()
        if normalized:
            results[normalized] = normalized in existing

    return _build_success_response(
        results,
        {
            "checked": len(results),
            "existing": sum(1 for found in results.values() if found),
            "include_exclusions": include_exclusions,
        },
    )


@bp.route("/v1/words/add", methods=["POST"])
@mirrored_facade("/api/v1/words/add", "POST")
def add_word_endpoint() -> ResponseReturnValue:
    """Add a single English word to the database, from just the word.

    Unlike ``/v1/lemmas/add`` (which takes fully specified lemma rows), this
    endpoint takes a bare word and runs the intelligent pipeline: it queries the
    LLM for the word's senses, sizes how many senses to add by the word's corpus
    frequency, caps closed-class words to a single sense, collapses senses the
    LLM over-split, and writes one lemma per surviving sense. **It makes an LLM
    call and costs money.**

    JSON body:
      - ``word``: the English word to add (required).
      - ``model``: LLM model name (required).
      - ``difficulty_level``: level to create the lemmas at (optional;
        defaults to -1, unset). Lets a curated import stamp the level as the
        lemma is written instead of PATCHing each GUID afterwards, where a
        failed patch would strand the lemma at -1.

    Synchronous, one word per request. A word already accounted for -- as a
    lemma, disambiguated lemma, English derivative form or alternate spelling --
    is returned with ``status: "already_exists"`` and nothing is written.

    Senses that land on a catch-all ``*_other`` subtype for an open-class word
    are diverted to the pending-import queue for human review instead of being
    written as lemmas; they come back in ``pending_senses`` with an empty GUID.
    A word whose every sense is diverted returns ``status: "pending_review"``.

    There is no preview mode: a preview needs the LLM call, and that call is
    non-deterministic, so it cannot predict what a committing run writes. A
    request still sending ``dry_run`` is rejected rather than silently written.
    """
    from storage.backend.config import BackendType, DataSourceConfig
    from words.add_word import DIFFICULTY_LEVEL as ADD_WORD_DEFAULT_DIFFICULTY
    from words.add_word import add_word

    model, error = _require_model()
    if error is not None:
        return error

    payload = request.get_json(silent=True) or {}
    word = payload.get("word")
    if not isinstance(word, str) or not word.strip():
        return _build_error_response("word is required and must be a non-empty string")

    # Fail loudly on the removed flag: a caller that still sends dry_run=True is
    # expecting a preview, and silently committing would be the worst outcome.
    if "dry_run" in payload:
        return _build_error_response(
            "dry_run is no longer supported: the preview required the LLM call and "
            "was non-deterministic, so it did not predict what a committing run "
            "writes. Remove the flag to write, or do not call this endpoint."
        )

    difficulty_value = payload.get("difficulty_level", ADD_WORD_DEFAULT_DIFFICULTY)
    try:
        difficulty_level = int(difficulty_value)
    except (TypeError, ValueError):
        return _build_error_response("difficulty_level must be an integer")

    if difficulty_level != Config.EXCLUDE_DIFFICULTY_LEVEL and (
        difficulty_level < Config.MIN_DIFFICULTY_LEVEL
        or difficulty_level > Config.MAX_DIFFICULTY_LEVEL
    ):
        return _build_error_response(
            f"difficulty_level must be between {Config.MIN_DIFFICULTY_LEVEL} and "
            f"{Config.MAX_DIFFICULTY_LEVEL}, or {Config.EXCLUDE_DIFFICULTY_LEVEL}"
        )

    # Optional: add only this part of speech's senses, for a word whose other
    # part of speech is stored already (the verb "place" beside the noun).
    # add_word validates the value.
    pos_type = payload.get("pos_type")
    if pos_type is not None and not isinstance(pos_type, str):
        return _build_error_response("pos_type must be a string")

    config = DataSourceConfig(
        backend_type=BackendType.SQLITE,
        sqlite_path=Config.DB_PATH,
        model=model,
        debug=Config.DEBUG,
    )
    result = add_word(
        g.db,
        word.strip(),
        config=config,
        model=model,
        source=Config.OPERATION_LOG_SOURCE,
        difficulty_level=difficulty_level,
        pos_type=pos_type,
    )

    if result.status == "error":
        return _build_error_response(result.error or "failed to add word")

    def _serialize_sense(sense: Any) -> Dict[str, Any]:
        return {
            "guid": sense.guid,
            "pos_type": sense.pos_type,
            "pos_subtype": sense.pos_subtype,
            "definition_text": sense.definition_text,
            "sense_prominence": sense.sense_prominence,
            "translations": sense.translations,
        }

    data = {
        "word": result.word,
        "status": result.status,
        "frequency_rank": _serialize_value(result.frequency_rank),
        "frequency_rank_source": _serialize_value(result.frequency_rank_source),
        "senses": [_serialize_sense(sense) for sense in result.senses],
        "pending_senses": [_serialize_sense(sense) for sense in result.pending_senses],
        "dropped_senses": result.dropped_senses,
    }
    return _build_success_response(
        data,
        {
            "model": model,
            "created": len(result.senses),
            "pending": len(result.pending_senses),
        },
    )


@bp.route("/v1/terms/add", methods=["POST"])
@mirrored_facade("/api/v1/terms/add", "POST")
def add_term_endpoint() -> ResponseReturnValue:
    """Add one fully specified term, generating only its translations.

    The third add path, between the other two. ``/v1/lemmas/add`` takes
    everything pre-specified including translations and makes no LLM call;
    ``/v1/words/add`` takes a bare word and asks the LLM for senses, POS and
    translations alike. This endpoint takes the term, its POS, subtype and
    definition -- the facts a curated list already knows -- and asks the LLM for
    the translations alone. **It makes an LLM call and costs money.**

    Use it for a term whose senses the sense-discovery pipeline cannot
    enumerate: a borrowed term like "ex post facto" has no native English
    headword to find and no sense inventory to size, so ``/v1/words/add``
    mangles it.

    JSON body:
      - ``term``: the English term, which may be several words (required).
      - ``pos_type`` / ``pos_subtype``: required; must be a pair that has a
        GUID prefix. A caller-specified ``*_other`` subtype is honored rather
        than diverted to the pending queue -- unlike ``/v1/words/add``, where
        ``*_other`` signals the LLM failed to place the sense, here it is the
        caller stating the term has no better subtype.
      - ``definition``: required. It is what tells the model which sense to
        translate; a borrowed term's sense cannot be inferred from its form.
      - ``model``: LLM model name (required).
      - ``difficulty_level``: level to create the lemma at (optional; defaults
        to -1, unset).
      - ``tags``: optional list of free-form tags, e.g. ``["legal"]``.

    Exactly one lemma is created per request; there is no sense selection. A
    term already accounted for is returned with ``status: "already_exists"``
    and nothing is written, and that check runs before the LLM call, so a
    re-run is free. A target language the model returned nothing for comes back
    in ``missing_languages``; the lemma is still created.
    """
    from storage.backend.config import BackendType, DataSourceConfig
    from words.add_term import DIFFICULTY_LEVEL as ADD_TERM_DEFAULT_DIFFICULTY
    from words.add_term import add_term

    model, error = _require_model()
    if error is not None:
        return error

    payload = request.get_json(silent=True) or {}

    required_values: Dict[str, str] = {}
    for field_name in ("term", "pos_type", "pos_subtype", "definition"):
        field_value = payload.get(field_name)
        if not isinstance(field_value, str) or not field_value.strip():
            return _build_error_response(f"{field_name} is required and must be a non-empty string")
        required_values[field_name] = field_value.strip()

    difficulty_value = payload.get("difficulty_level", ADD_TERM_DEFAULT_DIFFICULTY)
    try:
        difficulty_level = int(difficulty_value)
    except (TypeError, ValueError):
        return _build_error_response("difficulty_level must be an integer")

    if difficulty_level != Config.EXCLUDE_DIFFICULTY_LEVEL and (
        difficulty_level < Config.MIN_DIFFICULTY_LEVEL
        or difficulty_level > Config.MAX_DIFFICULTY_LEVEL
    ):
        return _build_error_response(
            f"difficulty_level must be between {Config.MIN_DIFFICULTY_LEVEL} and "
            f"{Config.MAX_DIFFICULTY_LEVEL}, or {Config.EXCLUDE_DIFFICULTY_LEVEL}"
        )

    tags_raw = payload.get("tags")
    tags: Optional[List[str]] = None
    if tags_raw is not None:
        if not isinstance(tags_raw, list):
            return _build_error_response("tags must be a list of strings")
        tags = []
        for tag in tags_raw:
            if not isinstance(tag, str) or not tag.strip():
                return _build_error_response("tags entries must be non-empty strings")
            tags.append(tag.strip())

    config = DataSourceConfig(
        backend_type=BackendType.SQLITE,
        sqlite_path=Config.DB_PATH,
        model=model,
        debug=Config.DEBUG,
    )
    result = add_term(
        g.db,
        required_values["term"],
        pos_type=required_values["pos_type"],
        pos_subtype=required_values["pos_subtype"],
        definition=required_values["definition"],
        config=config,
        difficulty_level=difficulty_level,
        tags=tags,
        source=Config.OPERATION_LOG_SOURCE,
    )

    if result.status == "error":
        return _build_error_response(result.error or "failed to add term")

    data = {
        "term": result.term,
        "status": result.status,
        "guid": result.guid,
        "translations": result.translations,
        "missing_languages": result.missing_languages,
    }
    return _build_success_response(
        data,
        {
            "model": model,
            "created": 1 if result.status == "created" else 0,
        },
    )


@bp.route("/v1/senses/add", methods=["POST"])
@mirrored_facade("/api/v1/senses/add", "POST")
def add_sense_endpoint() -> ResponseReturnValue:
    """Add the sense an English word has in one field -- "check" in chess.

    The fourth add path. ``/v1/words/add`` and ``/v1/terms/add`` both stop at a
    headword that already exists, so neither can add the chess "check" beside
    "check (examine)". This endpoint takes the word, the domain and an optional
    hint, and makes one LLM call that describes the domain sense and says
    whether one of the headword's existing senses already is it. **It makes an
    LLM call and costs money**, unless an existing sense already carries the
    requested disambiguation or tags.

    JSON body:
      - ``word``: the English headword, which may be several words (required).
      - ``domain``: the field, as the prompt should name it (required).
      - ``disambiguation``: label for a new lemma, e.g. ``"chess"``; omit or
        null for a headword with no other meaning.
      - ``hint``: optional short gloss naming the sense.
      - ``model``: LLM model name (required).
      - ``difficulty_level``: level to create at, or to move a matched sense
        to (optional; defaults to -1, unset).
      - ``tags``: optional list of tags for the new or matched sense.
      - ``abbreviation``: optional abbreviation recorded as a variant ("LBW").
      - ``relevel_existing``: when true, a matched existing sense is moved to
        ``difficulty_level`` and given ``disambiguation`` rather than only
        tagged.
      - ``pos_subtype``: optional subtype for a new lemma, e.g. ``"region"``.
        The part of speech follows from it and the model is asked for neither.
      - ``pos_type``: optional part of speech, e.g. ``"verb"``, for a headword
        the field uses as both noun and verb. The model still chooses the
        subtype; only senses of this part of speech can match.
      - ``sense_prominence``: optional prominence for a new sense,
        e.g. ``"common"``. Omitted, it is ``uncommon`` below level 1000 and
        ``rare`` from 1000 up.

    ``status`` is ``created``, ``covered`` (an existing sense matched and was
    tagged), ``moved`` (matched and moved), or ``already_exists`` (matched with
    no LLM call).
    """
    from storage.backend.config import BackendType, DataSourceConfig
    from words.add_sense import DIFFICULTY_LEVEL as ADD_SENSE_DEFAULT_DIFFICULTY
    from words.add_sense import add_sense

    model, error = _require_model()
    if error is not None:
        return error

    payload = request.get_json(silent=True) or {}

    required_values: Dict[str, str] = {}
    for field_name in ("word", "domain"):
        field_value = payload.get(field_name)
        if not isinstance(field_value, str) or not field_value.strip():
            return _build_error_response(f"{field_name} is required and must be a non-empty string")
        required_values[field_name] = field_value.strip()

    optional_values: Dict[str, Optional[str]] = {}
    for field_name in (
        "disambiguation",
        "hint",
        "abbreviation",
        "pos_subtype",
        "pos_type",
        "sense_prominence",
    ):
        field_value = payload.get(field_name)
        if field_value is not None and not isinstance(field_value, str):
            return _build_error_response(f"{field_name} must be a string or null")
        optional_values[field_name] = field_value.strip() if field_value else None

    relevel_existing = payload.get("relevel_existing", False)
    if not isinstance(relevel_existing, bool):
        return _build_error_response("relevel_existing must be a boolean")

    difficulty_value = payload.get("difficulty_level", ADD_SENSE_DEFAULT_DIFFICULTY)
    try:
        difficulty_level = int(difficulty_value)
    except (TypeError, ValueError):
        return _build_error_response("difficulty_level must be an integer")

    if difficulty_level != Config.EXCLUDE_DIFFICULTY_LEVEL and (
        difficulty_level < Config.MIN_DIFFICULTY_LEVEL
        or difficulty_level > Config.MAX_DIFFICULTY_LEVEL
    ):
        return _build_error_response(
            f"difficulty_level must be between {Config.MIN_DIFFICULTY_LEVEL} and "
            f"{Config.MAX_DIFFICULTY_LEVEL}, or {Config.EXCLUDE_DIFFICULTY_LEVEL}"
        )

    tags_raw = payload.get("tags")
    tags: Optional[List[str]] = None
    if tags_raw is not None:
        if not isinstance(tags_raw, list):
            return _build_error_response("tags must be a list of strings")
        tags = []
        for tag in tags_raw:
            if not isinstance(tag, str) or not tag.strip():
                return _build_error_response("tags entries must be non-empty strings")
            tags.append(tag.strip())

    config = DataSourceConfig(
        backend_type=BackendType.SQLITE,
        sqlite_path=Config.DB_PATH,
        model=model,
        debug=Config.DEBUG,
    )
    result = add_sense(
        g.db,
        required_values["word"],
        domain=required_values["domain"],
        disambiguation=optional_values["disambiguation"],
        hint=optional_values["hint"],
        abbreviation=optional_values["abbreviation"],
        config=config,
        difficulty_level=difficulty_level,
        tags=tags,
        relevel_existing=relevel_existing,
        pos_subtype=optional_values["pos_subtype"],
        pos_type=optional_values["pos_type"],
        sense_prominence=optional_values["sense_prominence"],
        source=Config.OPERATION_LOG_SOURCE,
    )

    if result.status == "error":
        return _build_error_response(result.error or "failed to add sense")

    data = {
        "word": result.word,
        "status": result.status,
        "guid": result.guid,
        "disambiguation": result.disambiguation,
        "definition_text": result.definition_text,
        "pos_type": result.pos_type,
        "pos_subtype": result.pos_subtype,
        "translations": result.translations,
        "missing_languages": result.missing_languages,
        "low_confidence": result.low_confidence,
    }
    return _build_success_response(
        data,
        {
            "model": model,
            "created": 1 if result.status == "created" else 0,
        },
    )


def _same_spelling(first: str, second: str) -> bool:
    """Whether two words differ only in case or in the style of apostrophe."""
    return first.replace("’", "'").casefold() == second.replace("’", "'").casefold()


@bp.route("/v1/lemma/<main_guid>/merge-synonym/<synonym_guid>", methods=["POST"])
@mirrored_facade("/api/v1/lemma/<main_guid>/merge-synonym/<synonym_guid>", "POST")
@mirrored_facade("/api/v1/lemma/<main_guid>/merge-synonym/<synonym_guid>", "POST")
def merge_lemma_synonym(main_guid: str, synonym_guid: str) -> ResponseReturnValue:
    """Merge one lemma into another as per-language synonym forms.

    The merge is intentionally conservative: the two lemmas must have the same
    part of speech, and at least three non-empty translations must match exactly
    after whitespace normalization and case folding. On success the synonym
    lemma's base text/translations are added as ``synonym`` derivative forms on
    the main lemma (skipping languages where the two translations already
    match), the synonym GUID is tombstoned, sentence/audio references are
    repointed to the main lemma, and the synonym lemma row is deleted.
    """
    if main_guid == synonym_guid:
        return _build_error_response("main_guid and synonym_guid must be different", 400)

    main_lemma = get_lemma_by_guid(g.db, main_guid)
    if main_lemma is None:
        return _build_error_response(f"Lemma with GUID '{main_guid}' not found", 404)

    synonym_lemma = get_lemma_by_guid(g.db, synonym_guid)
    if synonym_lemma is None:
        return _build_error_response(f"Lemma with GUID '{synonym_guid}' not found", 404)

    if get_tombstone_by_guid(g.db, synonym_guid) is not None:
        return _build_error_response(f"GUID '{synonym_guid}' is already tombstoned", 409)

    if main_lemma.pos_type != synonym_lemma.pos_type:
        return _build_error_response(
            "Cannot merge lemmas with different part-of-speech values: "
            f"{main_lemma.pos_type!r} != {synonym_lemma.pos_type!r}",
            400,
        )

    main_translations = _non_empty_translations(main_lemma)
    synonym_translations = _non_empty_translations(synonym_lemma)
    matched_languages = _matching_translation_languages(main_translations, synonym_translations)
    if len(matched_languages) < 3:
        return _build_error_response(
            "At least 3 matching translations are required to merge synonyms; "
            f"found {len(matched_languages)}",
            400,
        )

    payload = request.get_json(silent=True) or {}
    changed_by_value = payload.get("changed_by", "barsukas_api")
    notes_value = payload.get("notes")
    changed_by = changed_by_value if isinstance(changed_by_value, str) else "barsukas_api"
    notes = notes_value if isinstance(notes_value, str) else None

    added_synonyms: List[Dict[str, Optional[str]]] = []
    existing_synonyms: List[Dict[str, str]] = []
    matched_language_set = set(matched_languages)
    for language_code, synonym_text in synonym_translations.items():
        # Where both lemmas share a translation, a synonym form would only
        # repeat the main lemma's own translation.
        if language_code in matched_language_set:
            continue
        # Nor is a word a synonym of itself, or of its other apostrophe.
        main_text = (
            main_lemma.lemma_text
            if language_code == "en"
            else main_translations.get(language_code, "")
        )
        if _same_spelling(synonym_text, main_text):
            continue
        if _main_has_synonym(main_lemma.id, language_code, synonym_text):
            existing_synonyms.append({"language_code": language_code, "text": synonym_text})
            continue
        ipa_pronunciation, phonetic_pronunciation = get_translation_pronunciations(
            g.db, synonym_lemma, language_code
        )
        synonym_form = DerivativeForm(
            lemma_id=main_lemma.id,
            language_code=language_code,
            derivative_form_text=synonym_text,
            grammatical_form="synonym",
            is_base_form=False,
            ipa_pronunciation=ipa_pronunciation,
            phonetic_pronunciation=phonetic_pronunciation,
            verified=False,
            notes=f"Merged from {synonym_guid}",
        )
        g.db.add(synonym_form)
        added_synonyms.append(
            {
                "language_code": language_code,
                "text": synonym_text,
                "ipa_pronunciation": ipa_pronunciation,
                "phonetic_pronunciation": phonetic_pronunciation,
            }
        )

    sentence_word_updates = _repoint_lemma_references(SentenceWord, synonym_lemma.id, main_lemma.id)
    word_hint_updates = _repoint_lemma_references(SentenceWordHint, synonym_lemma.id, main_lemma.id)
    audio_review_updates = _repoint_lemma_references(
        AudioQualityReview, synonym_lemma.id, main_lemma.id
    )
    annotation_link_updates = _repoint_external_annotation_links(synonym_lemma.id, main_lemma.id)

    create_tombstone(
        g.db,
        guid=synonym_guid,
        original_lemma_text=synonym_lemma.lemma_text,
        original_pos_type=synonym_lemma.pos_type,
        original_pos_subtype=synonym_lemma.pos_subtype,
        replacement_guid=main_guid,
        lemma_id=synonym_lemma.id,
        reason=TOMBSTONE_REASON_SYNONYM_MERGE,
        notes=notes,
        changed_by=changed_by,
        source=changed_by,
    )
    g.db.delete(synonym_lemma)

    try:
        g.db.commit()
    except IntegrityError as exc:
        g.db.rollback()
        return _build_error_response(f"Merge would violate a database constraint: {exc.orig}", 409)

    return _build_success_response(
        {
            "main_guid": main_guid,
            "removed_guid": synonym_guid,
            "tombstoned_guid": synonym_guid,
            "replacement_guid": main_guid,
            "added_synonyms": added_synonyms,
            "existing_synonyms": existing_synonyms,
            "matched_translations": [
                {
                    "language_code": language_code,
                    "translation": main_translations[language_code],
                }
                for language_code in matched_languages
            ],
            "repointed_references": {
                "sentence_words": sentence_word_updates,
                "sentence_word_hints": word_hint_updates,
                "audio_reviews": audio_review_updates,
                "external_annotation_links": annotation_link_updates,
            },
        }
    )


@bp.route("/v1/lemma/<guid>/variants", methods=["POST"])
@mirrored_facade("/api/v1/lemma/<guid>/variants", "POST")
def add_lemma_variant(guid: str) -> ResponseReturnValue:
    """Add a variant ("cheque" on the bank sense of "check") to one lemma.

    The JSON body carries ``variant_text``, ``language_code`` (default "en")
    and ``variant_kind`` (default "spelling").  This is the API twin of the
    Barsukas "Add Variant" form and goes through the same
    ``store_spelling_variants``, which expands an English variant into a full
    paradigm where the rules are confident.  Gender variants have their own
    referent-keyed path and are refused here.  ``data["status"]`` is
    ``created``, or ``already_exists`` when the lemma already holds the
    variant text in that language.
    """
    from storage.models.variant_form import (
        VARIANT_KIND_GENDER,
        VARIANT_KIND_SPELLING,
        VariantForm,
    )
    from words.synonyms import store_spelling_variants

    lemma = get_lemma_by_guid(g.db, guid)
    if lemma is None:
        return _build_error_response(f"Lemma with GUID '{guid}' not found", 404)

    payload = request.get_json(silent=True) or {}
    variant_text = str(payload.get("variant_text") or "").strip()
    language_code = str(payload.get("language_code") or "en").strip()
    variant_kind = str(payload.get("variant_kind") or VARIANT_KIND_SPELLING).strip()
    if not variant_text:
        return _build_error_response("variant_text is required", 400)
    if variant_kind == VARIANT_KIND_GENDER:
        return _build_error_response("Gender variants are not added through this endpoint", 400)

    existing_variant = (
        g.db.query(VariantForm)
        .filter(
            VariantForm.lemma_id == lemma.id,
            VariantForm.language_code == language_code,
            func.lower(VariantForm.variant_form_text) == variant_text.lower(),
        )
        .first()
    )
    if existing_variant is not None:
        return _build_success_response(
            {
                "guid": guid,
                "status": "already_exists",
                "variant_kind": existing_variant.variant_kind,
                "variant_text": existing_variant.variant_form_text,
            }
        )

    stored = store_spelling_variants(
        session=g.db,
        lemma=lemma,
        language_code=language_code,
        alternate_spellings=[variant_text],
        variant_kind=variant_kind,
        source=Config.OPERATION_LOG_SOURCE,
    )
    if not stored:
        g.db.rollback()
        return _build_error_response(f"Could not store variant '{variant_text}'", 400)

    try:
        g.db.commit()
    except IntegrityError as exc:
        g.db.rollback()
        return _build_error_response(
            f"Variant would violate a database constraint: {exc.orig}", 409
        )

    stored_forms = (
        g.db.query(VariantForm)
        .filter(
            VariantForm.lemma_id == lemma.id,
            VariantForm.language_code == language_code,
            VariantForm.variant_key == variant_text,
        )
        .all()
    )
    return _build_success_response(
        {
            "guid": guid,
            "status": "created",
            "variant_kind": variant_kind,
            "variant_text": variant_text,
            "forms": {form.grammatical_form: form.variant_form_text for form in stored_forms},
        }
    )


def _normalized_translation(value: str) -> str:
    """Normalize translation text for conservative exact-match comparisons."""
    return " ".join(value.split()).casefold()


def _non_empty_translations(lemma: Lemma) -> Dict[str, str]:
    """Return non-empty translations for a lemma keyed by language code."""
    translations = get_all_translations(g.db, lemma)
    return {
        language_code: translation.strip()
        for language_code, translation in translations.items()
        if translation is not None and translation.strip()
    }


def _matching_translation_languages(
    main_translations: Dict[str, str], synonym_translations: Dict[str, str]
) -> List[str]:
    """Return languages whose translations match after normalization."""
    matched_languages: List[str] = []
    for language_code, main_translation in main_translations.items():
        if language_code == "en":
            continue
        synonym_translation = synonym_translations.get(language_code)
        if synonym_translation is None:
            continue
        if _normalized_translation(main_translation) == _normalized_translation(
            synonym_translation
        ):
            matched_languages.append(language_code)
    return matched_languages


def _build_translation_absence_metadata(lemma: Lemma, language_code: str) -> Dict[str, Any]:
    """Describe why a lemma has no populated translation for a language."""
    override = (
        g.db.query(LemmaDifficultyOverride)
        .filter(
            LemmaDifficultyOverride.lemma_id == lemma.id,
            LemmaDifficultyOverride.language_code == language_code,
        )
        .first()
    )
    effective_difficulty = (
        override.difficulty_level if override is not None else lemma.difficulty_level
    )

    reason_codes: List[str] = []
    if effective_difficulty == Config.EXCLUDE_DIFFICULTY_LEVEL:
        reason_codes.append("excluded")
    if lemma.lexical_gap_reason:
        reason_codes.append("lexical_gap")
    if not reason_codes:
        reason_codes.append("not_populated")

    data: Dict[str, Any] = {
        "language_code": language_code,
        "is_populated": False,
        "reason": reason_codes[0],
        "reason_codes": reason_codes,
        "effective_difficulty_level": _serialize_value(effective_difficulty),
    }

    if override is not None:
        data["difficulty_override"] = {
            "difficulty_level": override.difficulty_level,
            "notes": _serialize_value(override.notes),
        }
    if lemma.lexical_gap_reason:
        data["lexical_gap_reason"] = lemma.lexical_gap_reason

    return data


def _serialize_translation_status(translation: LemmaTranslation) -> Optional[Dict[str, Any]]:
    """Return status metadata for a translation row if any status field is set."""
    if not translation.translation_status and not translation.translation_status_note:
        return None
    return {
        "translation_status": _serialize_value(translation.translation_status),
        "translation_status_note": _serialize_value(translation.translation_status_note),
    }


def _get_translation_status_metadata(
    lemma: Lemma, language_codes: Optional[List[str]] = None
) -> Dict[str, Dict[str, Any]]:
    """Return per-language translation status metadata for populated rows."""
    query = g.db.query(LemmaTranslation).filter(LemmaTranslation.lemma_id == lemma.id)
    if language_codes is not None:
        query = query.filter(LemmaTranslation.language_code.in_(language_codes))

    metadata: Dict[str, Dict[str, Any]] = {}
    for translation in query.all():
        serialized = _serialize_translation_status(translation)
        if serialized is not None:
            metadata[translation.language_code] = serialized
    return metadata


def _main_has_synonym(lemma_id: int, language_code: str, synonym_text: str) -> bool:
    """Return whether the main lemma already has this synonym text."""
    existing_count = int(
        g.db.query(DerivativeForm)
        .filter(
            DerivativeForm.lemma_id == lemma_id,
            DerivativeForm.language_code == language_code,
            DerivativeForm.derivative_form_text == synonym_text,
            DerivativeForm.grammatical_form.in_(SYNONYM_GRAMMATICAL_FORMS),
        )
        .count()
    )
    return existing_count > 0


def _repoint_lemma_references(model_class: Any, old_lemma_id: int, new_lemma_id: int) -> int:
    """Update simple ``lemma_id`` references from one lemma to another."""
    return int(
        g.db.query(model_class)
        .filter(model_class.lemma_id == old_lemma_id)
        .update({model_class.lemma_id: new_lemma_id}, synchronize_session=False)
    )


def _repoint_external_annotation_links(old_lemma_id: int, new_lemma_id: int) -> int:
    """Move external annotation links without creating duplicate pairs."""
    links = (
        g.db.query(ExternalLexemeAnnotationLemma)
        .filter(ExternalLexemeAnnotationLemma.lemma_id == old_lemma_id)
        .all()
    )
    updated_count = 0
    for link in links:
        duplicate = (
            g.db.query(ExternalLexemeAnnotationLemma)
            .filter(
                ExternalLexemeAnnotationLemma.annotation_id == link.annotation_id,
                ExternalLexemeAnnotationLemma.lemma_id == new_lemma_id,
            )
            .first()
        )
        if duplicate is not None:
            g.db.delete(link)
            continue
        link.lemma_id = new_lemma_id
        updated_count += 1
    return updated_count


@bp.route("/v1/lemma/<guid>/translations")
@mirrored_facade("/api/v1/lemma/<guid>/translations", "GET")
def get_lemma_translations(guid: str) -> ResponseReturnValue:
    """
    Get translations of a lemma in various languages.

    Query parameters:
        - language: Optional. Filter to a specific language code (e.g., 'zh', 'fr', 'lt')

    Returns a dictionary mapping language codes to translations.
    Languages with no translation will not appear in the response (distinguishing
    "not populated" from "explicitly empty").

    Example:
        GET /api/v1/lemma/N01_001/translations
        GET /api/v1/lemma/N01_001/translations?language=zh
    """
    lemma = get_lemma_by_guid(g.db, guid)

    if not lemma:
        return _build_error_response(f"Lemma with GUID '{guid}' not found", 404)

    language_filter = request.args.get("language", "").strip().lower()

    # Get all translations for this lemma (only include populated ones)
    all_translations_raw = get_all_translations(g.db, lemma)
    all_translations = {
        k: v for k, v in all_translations_raw.items() if v is not None and v.strip()
    }

    # Filter by language if requested
    translations: Dict[str, str]
    if language_filter:
        if language_filter in all_translations:
            translations = {language_filter: all_translations[language_filter]}
        else:
            translations = {}
    else:
        translations = all_translations

    # Add metadata about available vs requested
    metadata: Dict[str, Any] = {
        "guid": guid,
        "available_languages": list(all_translations.keys()),
    }

    if language_filter:
        metadata["requested_language"] = language_filter
        metadata["is_populated"] = language_filter in all_translations
        if language_filter not in all_translations:
            metadata["translation_absence"] = {
                language_filter: _build_translation_absence_metadata(lemma, language_filter)
            }
        else:
            translation_metadata = _get_translation_status_metadata(lemma, [language_filter])
            if translation_metadata:
                metadata["translation_metadata"] = translation_metadata
    else:
        translation_metadata = _get_translation_status_metadata(
            lemma, list(all_translations.keys())
        )
        if translation_metadata:
            metadata["translation_metadata"] = translation_metadata

    return _build_success_response(translations, metadata)


@bp.route("/v1/lemma/<guid>/translations/<language>/metadata", methods=["PATCH"])
@mirrored_facade("/api/v1/lemma/<guid>/translations/<language>/metadata", "PATCH")
def patch_lemma_translation_metadata(guid: str, language: str) -> ResponseReturnValue:
    """Set metadata for one populated lemma translation row."""
    lemma = get_lemma_by_guid(g.db, guid)
    if not lemma:
        return _build_error_response(f"Lemma with GUID '{guid}' not found", 404)

    language_code = language.strip().lower()
    translation = (
        g.db.query(LemmaTranslation)
        .filter(
            LemmaTranslation.lemma_id == lemma.id,
            LemmaTranslation.language_code == language_code,
        )
        .first()
    )
    if translation is None:
        return _build_error_response(
            f"Translation for language '{language_code}' not found on lemma '{guid}'",
            404,
        )

    payload = request.get_json(silent=True) or {}
    status_value = payload.get("translation_status")
    note_value = payload.get("translation_status_note")

    if status_value is not None:
        if not isinstance(status_value, str):
            return _build_error_response("translation_status must be a string or null")
        status_value = status_value.strip()
        if status_value and status_value not in TRANSLATION_STATUS_VALUES:
            return _build_error_response(
                "translation_status must be one of: " + ", ".join(sorted(TRANSLATION_STATUS_VALUES))
            )
        translation.translation_status = status_value or None

    if "translation_status_note" in payload:
        if note_value is not None and not isinstance(note_value, str):
            return _build_error_response("translation_status_note must be a string or null")
        translation.translation_status_note = note_value.strip() if note_value else None

    g.db.commit()

    return _build_success_response(
        {
            "guid": guid,
            "language_code": language_code,
            "translation": translation.translation,
            "translation_status": _serialize_value(translation.translation_status),
            "translation_status_note": _serialize_value(translation.translation_status_note),
        }
    )


@bp.route("/v1/lemma/<guid>/forms")
@mirrored_facade("/api/v1/lemma/<guid>/forms", "GET")
def get_lemma_forms(guid: str) -> ResponseReturnValue:
    """
    Get derivative/declined forms of a lemma (conjugations, declensions, etc.).

    Query parameters:
        - language: Optional. Filter to a specific language code (e.g., 'zh', 'fr', 'lt')

    Returns a list of derivative forms, each containing:
        - form_text: The actual derivative form
        - language_code: Language of this form
        - grammatical_form: The grammatical form (e.g., "gerund", "1st_person_singular_present")
        - is_base_form: Whether this is the base/dictionary form
        - ipa_pronunciation: IPA pronunciation (if populated)
        - phonetic_pronunciation: Phonetic pronunciation (if populated)
        - verified: Whether this form has been verified

    Example:
        GET /api/v1/lemma/V01_001/forms
        GET /api/v1/lemma/V01_001/forms?language=lt
    """
    lemma = get_lemma_by_guid(g.db, guid)

    if not lemma:
        return _build_error_response(f"Lemma with GUID '{guid}' not found", 404)

    language_filter = request.args.get("language", "").strip().lower()

    # Query derivative forms
    query = g.db.query(DerivativeForm).filter(DerivativeForm.lemma_id == lemma.id)

    if language_filter:
        query = query.filter(DerivativeForm.language_code == language_filter)

    forms = query.order_by(
        DerivativeForm.language_code,
        DerivativeForm.is_base_form.desc(),
        DerivativeForm.grammatical_form,
    ).all()

    # Serialize forms
    forms_data = []
    languages_present = set()

    for form in forms:
        languages_present.add(form.language_code)
        forms_data.append(
            {
                "form_text": form.derivative_form_text,
                "language_code": form.language_code,
                "grammatical_form": form.grammatical_form,
                "is_base_form": form.is_base_form,
                "ipa_pronunciation": _serialize_value(form.ipa_pronunciation),
                "phonetic_pronunciation": _serialize_value(form.phonetic_pronunciation),
                "verified": form.verified,
            }
        )

    metadata = {
        "guid": guid,
        "count": len(forms_data),
        "languages_present": sorted(list(languages_present)),
    }

    if language_filter:
        metadata["requested_language"] = language_filter
        metadata["is_populated"] = len(forms_data) > 0

    return _build_success_response(forms_data, metadata)


@bp.route("/v1/lemma/<guid>/grammar")
@mirrored_facade("/api/v1/lemma/<guid>/grammar", "GET")
def get_lemma_grammar(guid: str) -> ResponseReturnValue:
    """
    Get grammar facts about a lemma (e.g., grammatical gender, plurale tantum,
    declension class).

    Query parameters:
        - language: Optional. Filter to a specific language code (e.g., 'zh', 'fr', 'lt')

    Returns a list of grammar facts, each containing:
        - language_code: Language this fact applies to
        - fact_type: Type of grammatical fact (e.g., "grammatical_gender",
          "number_type", "declension_class")
        - fact_value: The value of this fact (e.g., "masculine", "plurale_tantum", "1")
        - notes: Any additional notes (if present)
        - verified: Whether this fact has been verified

    Example:
        GET /api/v1/lemma/N05_012/grammar
        GET /api/v1/lemma/N05_012/grammar?language=lt
    """
    lemma = get_lemma_by_guid(g.db, guid)

    if not lemma:
        return _build_error_response(f"Lemma with GUID '{guid}' not found", 404)

    language_filter = request.args.get("language", "").strip().lower()

    # Query grammar facts
    query = g.db.query(GrammarFact).filter(GrammarFact.lemma_id == lemma.id)

    if language_filter:
        query = query.filter(GrammarFact.language_code == language_filter)

    facts = query.order_by(GrammarFact.language_code, GrammarFact.fact_type).all()

    # Serialize facts
    facts_data = []
    languages_present = set()

    for fact in facts:
        languages_present.add(fact.language_code)
        facts_data.append(
            {
                "language_code": fact.language_code,
                "fact_type": fact.fact_type,
                "fact_value": _serialize_value(fact.fact_value),
                "notes": _serialize_value(fact.notes),
                "verified": fact.verified,
            }
        )

    metadata = {
        "guid": guid,
        "count": len(facts_data),
        "languages_present": sorted(list(languages_present)),
    }

    if language_filter:
        metadata["requested_language"] = language_filter
        metadata["is_populated"] = len(facts_data) > 0

    return _build_success_response(facts_data, metadata)


@bp.route("/v1/lemma/<guid>/pronunciations")
@mirrored_facade("/api/v1/lemma/<guid>/pronunciations", "GET")
def get_lemma_pronunciations(guid: str) -> ResponseReturnValue:
    """
    Get pronunciations for the base forms of a lemma.

    Query parameters:
        - language: Optional. Filter to a specific language code (e.g., 'en', 'lt', 'fr')

    Returns a dictionary mapping language codes to pronunciation objects.
    Each pronunciation object contains:
        - ipa: IPA pronunciation (if populated)
        - phonetic: Phonetic/simplified pronunciation (if populated)

    Only languages with at least one pronunciation populated will be included.

    Example:
        GET /api/v1/lemma/N01_001/pronunciations
        GET /api/v1/lemma/N01_001/pronunciations?language=en
    """
    lemma = get_lemma_by_guid(g.db, guid)

    if not lemma:
        return _build_error_response(f"Lemma with GUID '{guid}' not found", 404)

    language_filter = request.args.get("language", "").strip().lower()

    # Build pronunciations dictionary (only include if at least one pronunciation exists)
    pronunciations: Dict[str, Dict[str, Any]] = {}
    languages_present: set = set()
    language_codes = [language_filter] if language_filter else sorted(LANGUAGE_HIERARCHY)

    for language_code in language_codes:
        translation_ipa, translation_phonetic = get_translation_pronunciations(
            g.db, lemma, language_code
        )

        base_form = (
            g.db.query(DerivativeForm)
            .filter(
                DerivativeForm.lemma_id == lemma.id,
                DerivativeForm.language_code == language_code,
                DerivativeForm.is_base_form == True,
            )
            .first()
        )

        ipa_value = translation_ipa or (base_form.ipa_pronunciation if base_form else None)
        phonetic_value = translation_phonetic or (
            base_form.phonetic_pronunciation if base_form else None
        )

        if ipa_value or phonetic_value:
            languages_present.add(language_code)
            pronunciations[language_code] = {
                "ipa": _serialize_value(ipa_value),
                "phonetic": _serialize_value(phonetic_value),
            }

    metadata: Dict[str, Any] = {
        "guid": guid,
        "languages_with_pronunciations": sorted(list(languages_present)),
    }

    if language_filter:
        metadata["requested_language"] = language_filter
        metadata["is_populated"] = language_filter in pronunciations

    return _build_success_response(pronunciations, metadata)


@bp.route("/v1/lemma/<guid>/audio")
@mirrored_facade("/api/v1/lemma/<guid>/audio", "GET")
def get_lemma_audio(guid: str) -> ResponseReturnValue:
    """
    Get audio availability for a lemma by language.

    Query parameters:
        - language: Optional. Filter to a specific language code (e.g., 'en', 'lt', 'fr')

    Returns a dictionary mapping language codes to:
        - has_lemma_audio: Whether lemma-level audio exists for this language
        - form_audio_count: Number of distinct grammatical forms with form-level audio
        - audio_files: Audio file pointers (md5 + URL metadata)

    Only languages with at least one audio row (lemma-level or form-level) are included.

    Example:
        GET /api/v1/lemma/N01_001/audio
        GET /api/v1/lemma/N01_001/audio?language=lt
    """
    lemma = get_lemma_by_guid(g.db, guid)

    if not lemma:
        return _build_error_response(f"Lemma with GUID '{guid}' not found", 404)

    language_filter = request.args.get("language", "").strip().lower()

    has_lemma_audio_expr = func.max(
        case(
            (AudioQualityReview.grammatical_form.is_(None), 1),
            else_=0,
        )
    ).label("has_lemma_audio")
    form_audio_count_expr = func.count(
        func.distinct(
            case(
                (
                    AudioQualityReview.grammatical_form.is_not(None),
                    AudioQualityReview.grammatical_form,
                ),
                else_=None,
            )
        )
    ).label("form_audio_count")

    audio_query = (
        g.db.query(
            AudioQualityReview.language_code.label("language_code"),
            has_lemma_audio_expr,
            form_audio_count_expr,
        )
        .filter(
            AudioQualityReview.guid == lemma.guid,
            AudioQualityReview.sentence_id.is_(None),
        )
        .group_by(AudioQualityReview.language_code)
    )

    if language_filter:
        audio_query = audio_query.filter(AudioQualityReview.language_code == language_filter)

    audio_rows = audio_query.all()

    details_query = g.db.query(AudioQualityReview).filter(
        AudioQualityReview.guid == lemma.guid,
        AudioQualityReview.sentence_id.is_(None),
    )
    if language_filter:
        details_query = details_query.filter(AudioQualityReview.language_code == language_filter)
    detail_rows = details_query.order_by(
        AudioQualityReview.language_code,
        AudioQualityReview.grammatical_form,
        AudioQualityReview.voice_name,
    ).all()

    language_audio: Dict[str, Dict[str, Any]] = {}
    for row in audio_rows:
        language_audio[row.language_code] = {
            "has_lemma_audio": bool(row.has_lemma_audio),
            "form_audio_count": int(row.form_audio_count or 0),
        }

    files_by_language: Dict[str, List[Dict[str, Any]]] = {}
    for detail_row in detail_rows:
        detail_language = detail_row.language_code
        if detail_language not in files_by_language:
            files_by_language[detail_language] = []

        files_by_language[detail_language].append(
            {
                "grammatical_form": _serialize_value(detail_row.grammatical_form),
                "voice_name": detail_row.voice_name,
                "display_voice": detail_row.display_voice,
                "manifest_md5": detail_row.manifest_md5,
                "audio_url": _serialize_value(detail_row.s3_prod_url or detail_row.s3_staging_url),
                "s3_prod_url": _serialize_value(detail_row.s3_prod_url),
                "s3_staging_url": _serialize_value(detail_row.s3_staging_url),
                "status": detail_row.status,
            }
        )

    if language_filter:
        language_codes = [language_filter]
    else:
        hierarchy_languages = [lang for lang in LANGUAGE_HIERARCHY if lang in language_audio]
        extra_languages = sorted(
            [lang for lang in language_audio if lang not in LANGUAGE_HIERARCHY]
        )
        language_codes = hierarchy_languages + extra_languages

    audio_data: Dict[str, Dict[str, Any]] = {}
    languages_with_lemma_audio: List[str] = []
    languages_with_any_audio: List[str] = []

    for language_code in language_codes:
        current_audio = language_audio.get(language_code)
        if not current_audio:
            continue

        has_lemma_audio = current_audio["has_lemma_audio"]
        form_audio_count = current_audio["form_audio_count"]

        if has_lemma_audio or form_audio_count > 0:
            audio_data[language_code] = {
                "has_lemma_audio": has_lemma_audio,
                "form_audio_count": form_audio_count,
                "audio_files": files_by_language.get(language_code, []),
            }
            languages_with_any_audio.append(language_code)
            if has_lemma_audio:
                languages_with_lemma_audio.append(language_code)

    metadata: Dict[str, Any] = {
        "guid": guid,
        "languages_with_lemma_audio": languages_with_lemma_audio,
        "languages_with_any_audio": languages_with_any_audio,
    }

    if language_filter:
        metadata["requested_language"] = language_filter
        metadata["is_populated"] = language_filter in audio_data

    return _build_success_response(audio_data, metadata)


@bp.route("/v1/audio/voices")
@mirrored_facade("/api/v1/audio/voices", "GET")
def list_audio_voices() -> ResponseReturnValue:
    """List available voices across supported TTS backends."""
    language_filter = request.args.get("language", type=str)
    voice_entries: List[Dict[str, Any]] = []

    def append_voice(
        voice_name: str, display_voice: str, backend: str, language_code: str, gender: Optional[str]
    ) -> None:
        if language_filter and language_code != language_filter:
            return
        voice_entries.append(
            {
                "voice_name": voice_name,
                "display_voice": display_voice,
                "backend": backend,
                "language_code": language_code,
                "gender": gender,
                "sample_url": None,
            }
        )

    for language_code in LANGUAGE_HIERARCHY:
        for openai_voice in GptVoice.get_default_voices_for_language(language_code):
            append_voice(
                openai_voice.path_name, openai_voice.ui_name, "openai", language_code, None
            )
        for espeak_voice in EspeakVoice.get_voices_for_language(language_code):
            append_voice(
                espeak_voice.name,
                str(getattr(espeak_voice, "ui_name", espeak_voice.name)),
                "espeak",
                language_code,
                getattr(espeak_voice, "gender", None),
            )
        for qwen_voice in QwenVoice.get_voices_for_language(language_code):
            append_voice(
                qwen_voice.name,
                str(getattr(qwen_voice, "ui_name", qwen_voice.name)),
                "qwen",
                language_code,
                getattr(qwen_voice, "gender", None),
            )
        for piper_voice in PiperVoice.get_voices_for_language(language_code):
            append_voice(
                piper_voice.name,
                str(getattr(piper_voice, "ui_name", piper_voice.name)),
                "piper",
                language_code,
                getattr(piper_voice, "gender", None),
            )
        for coqui_voice in CoquiVoice.get_voices_for_language(language_code):
            append_voice(
                coqui_voice.name,
                str(getattr(coqui_voice, "ui_name", coqui_voice.name)),
                "coqui",
                language_code,
                getattr(coqui_voice, "gender", None),
            )
        for polly_voice in PollyVoice.get_voices_for_language(language_code):
            voice_key = str(getattr(polly_voice, "id", polly_voice.name))
            append_voice(
                voice_key,
                str(getattr(polly_voice, "name", voice_key)),
                "polly",
                language_code,
                getattr(polly_voice, "gender", None),
            )
        for azure_voice in AzureVoice.get_voices_for_language(language_code):
            voice_key = str(getattr(azure_voice, "short_name", getattr(azure_voice, "name", "")))
            append_voice(
                voice_key,
                str(getattr(azure_voice, "display_name", getattr(azure_voice, "name", voice_key))),
                "azure",
                language_code,
                getattr(azure_voice, "gender", None),
            )
        for google_voice in GoogleTtsVoice.get_voices_for_language(language_code):
            append_voice(
                google_voice.name,
                str(getattr(google_voice, "display_name", google_voice.name)),
                "google",
                language_code,
                getattr(google_voice, "gender", None),
            )
        for gemini_voice in GeminiTtsVoice.get_voices_for_language(language_code):
            append_voice(
                gemini_voice.storage_name,
                f"{gemini_voice.voice_name} — {gemini_voice.description}",
                GEMINI_ENGINE,
                language_code,
                gemini_voice.gender,
            )

    return _build_success_response(
        voice_entries, {"language": language_filter, "total": len(voice_entries)}
    )


@bp.route("/v1/lemma/<guid>/wordfreq")
@mirrored_facade("/api/v1/lemma/<guid>/wordfreq", "GET")
def get_lemma_wordfreq(guid: str) -> ResponseReturnValue:
    """Get wordfreq rollups and best ranks across enabled corpora for lemma lexemes."""
    lemma = get_lemma_by_guid(g.db, guid)
    if not lemma:
        return _build_error_response(f"Lemma with GUID '{guid}' not found", 404)

    from wordfreq.frequency.corpus import get_enabled_corpus_configs
    from wordfreq.lexeme_frequency import get_lexeme_frequencies_all_corpora

    enabled_corpora = {cfg.name for cfg in get_enabled_corpus_configs()}
    language_wordfreq: Dict[str, Dict[str, Dict[str, Optional[Union[float, int]]]]] = {}

    for translation in lemma.translations:
        language_code = translation.language_code
        lexeme = get_lexeme(g.db, lemma.id, language_code)
        if not lexeme:
            continue

        all_rollups = get_lexeme_frequencies_all_corpora(g.db, lexeme)
        form_token_ids = [
            form.word_token_id for form in lexeme.forms if form.word_token_id is not None
        ]
        corpus_data: Dict[str, Dict[str, Optional[Union[float, int]]]] = {}
        for corpus_name in sorted(enabled_corpora):
            rollup = all_rollups.get(corpus_name)
            total_frequency: Optional[float] = None
            if rollup is not None:
                total_frequency = float(rollup.total_frequency)

            best_rank: Optional[int] = None
            if form_token_ids:
                source_name = f"wordfreq_{corpus_name}"
                rank_row = (
                    g.db.query(func.min(ExternalLexemeAnnotation.ordinal_rank))
                    .filter(
                        ExternalLexemeAnnotation.word_token_id.in_(form_token_ids),
                        ExternalLexemeAnnotation.source == source_name,
                        ExternalLexemeAnnotation.ordinal_rank.isnot(None),
                    )
                    .scalar()
                )
                best_rank = int(rank_row) if rank_row is not None else None

            corpus_data[corpus_name] = {
                "total_frequency": total_frequency,
                "best_rank": best_rank,
            }

        language_wordfreq[language_code] = corpus_data

    metadata = {"frequency_rank": lemma.frequency_rank}
    return _build_success_response(language_wordfreq, metadata)


@bp.route("/v1/lemma/<guid>/sentences")
@mirrored_facade("/api/v1/lemma/<guid>/sentences", "GET")
def get_lemma_sentences(guid: str) -> ResponseReturnValue:
    """
    Get example sentences that use this lemma.

    Query parameters:
        - language: Optional. Filter sentence translations to a specific language code

    Returns a list of sentences, each containing:
        - sentence_id: The sentence's database ID
        - translations: Dictionary mapping language codes to sentence text
        - minimum_level: Minimum difficulty level needed to understand this sentence
        - pattern_type: Sentence pattern type (if populated)
        - tense: Sentence tense (if populated)
        - verified: Whether this sentence has been verified
        - word_info: Information about how this lemma is used in the sentence (part of speech, grammatical form, etc.)

    Example:
        GET /api/v1/lemma/V01_001/sentences
        GET /api/v1/lemma/V01_001/sentences?language=lt
    """
    lemma = get_lemma_by_guid(g.db, guid)

    if not lemma:
        return _build_error_response(f"Lemma with GUID '{guid}' not found", 404)

    language_filter = request.args.get("language", "").strip().lower()

    # Find all sentences that use this lemma
    sentence_words = (
        g.db.query(SentenceWord)
        .filter(SentenceWord.lemma_id == lemma.id)
        .order_by(SentenceWord.sentence_id)
        .all()
    )

    # Collect unique sentence IDs
    sentence_ids = list(set(sw.sentence_id for sw in sentence_words))

    if not sentence_ids:
        return _build_success_response([], {"guid": guid, "count": 0})

    # Fetch sentences
    sentences = g.db.query(Sentence).filter(Sentence.id.in_(sentence_ids)).all()

    # Build response
    sentences_data = []

    for sentence in sentences:
        # Get translations for this sentence
        translations_query = g.db.query(SentenceTranslation).filter(
            SentenceTranslation.sentence_id == sentence.id
        )

        if language_filter:
            translations_query = translations_query.filter(
                SentenceTranslation.language_code == language_filter
            )

        translations = {t.language_code: t.translation_text for t in translations_query.all()}

        # Skip this sentence if language filter is set and no translation exists
        if language_filter and not translations:
            continue

        # Find how this lemma is used in the sentence
        word_info_list = [sw for sw in sentence_words if sw.sentence_id == sentence.id]

        word_info = []
        for sw in word_info_list:
            word_info.append(
                {
                    "position": sw.position,
                    "part_of_speech": sw.part_of_speech,
                    "english_text": _serialize_value(sw.english_text),
                    "target_language_text": _serialize_value(sw.target_language_text),
                    "grammatical_form": _serialize_value(sw.grammatical_form),
                    "declined_form": _serialize_value(sw.declined_form),
                    "language_code": sw.language_code,
                }
            )

        sentences_data.append(
            {
                "sentence_id": sentence.id,
                "translations": translations,
                "minimum_level": _serialize_value(sentence.minimum_level),
                "pattern_type": _serialize_value(sentence.pattern_type),
                "tense": _serialize_value(sentence.tense),
                "verified": sentence.verified,
                "word_info": word_info,
            }
        )

    metadata = {
        "guid": guid,
        "count": len(sentences_data),
    }

    if language_filter:
        metadata["requested_language"] = language_filter

    return _build_success_response(sentences_data, metadata)


def _has_translation_expression(language_code: str) -> Any:
    """Build a SQL expression that indicates whether a lemma is available in the language."""
    if language_code == "en":
        return Lemma.lemma_text.isnot(None)

    return and_(
        LemmaTranslation.language_code == language_code,
        LemmaTranslation.translation.isnot(None),
        LemmaTranslation.translation != "",
    )


@bp.route("/v1/metadata/words")
@mirrored_facade("/api/v1/metadata/words", "GET")
def get_word_metadata() -> ResponseReturnValue:
    """Get per-language metadata counts for lemma coverage, audio, and derivative forms.

    Optional query params:
      language=<code>       Filter to a single language.
      max_difficulty=<int>  Only count words whose effective difficulty (COALESCE of
                            per-language override and base lemma difficulty) is between
                            1 and max_difficulty inclusive (excludes -1 / unset).
      difficulty=<int>      Only count words whose effective difficulty exactly equals this
                            value.
    """
    requested_language = request.args.get("language", "").strip().lower()
    max_difficulty_param = request.args.get("max_difficulty", "").strip()
    difficulty_param = request.args.get("difficulty", "").strip()
    max_difficulty: Optional[int] = None
    exact_difficulty: Optional[int] = None
    if max_difficulty_param:
        try:
            max_difficulty = int(max_difficulty_param)
        except ValueError:
            return _build_error_response("max_difficulty must be an integer", 400)
    if difficulty_param:
        try:
            exact_difficulty = int(difficulty_param)
        except ValueError:
            return _build_error_response("difficulty must be an integer", 400)

    translation_languages = {
        row[0]
        for row in g.db.query(LemmaTranslation.language_code)
        .filter(LemmaTranslation.translation.isnot(None), LemmaTranslation.translation != "")
        .distinct()
        .all()
    }
    derivative_languages = {
        row[0] for row in g.db.query(DerivativeForm.language_code).distinct().all()
    }
    audio_languages = {
        row[0]
        for row in g.db.query(AudioQualityReview.language_code)
        .filter(
            AudioQualityReview.guid.isnot(None),
            AudioQualityReview.sentence_id.is_(None),
            AudioQualityReview.grammatical_form.is_(None),
        )
        .distinct()
        .all()
    }

    available_languages = (
        set(LANGUAGE_HIERARCHY) | translation_languages | derivative_languages | audio_languages
    )

    if requested_language and requested_language not in available_languages:
        return _build_error_response(
            f"Language '{requested_language}' not found in metadata sources",
            404,
        )

    ordered_languages = [lang for lang in LANGUAGE_HIERARCHY if lang in available_languages]
    extra_languages = sorted(lang for lang in available_languages if lang not in LANGUAGE_HIERARCHY)
    all_languages = ordered_languages + extra_languages

    selected_languages = [requested_language] if requested_language else all_languages

    summary_data: Dict[str, Any] = {}

    for current_language in selected_languages:
        if current_language == "en":
            base_query = g.db.query(Lemma.id, Lemma.pos_subtype).filter(
                Lemma.lemma_text.isnot(None)
            )
        else:
            base_query = (
                g.db.query(Lemma.id, Lemma.pos_subtype)
                .join(LemmaTranslation, LemmaTranslation.lemma_id == Lemma.id)
                .filter(_has_translation_expression(current_language))
                .distinct()
            )

        if max_difficulty is not None:
            # COALESCE(override.difficulty_level, lemma.difficulty_level) BETWEEN 1 AND max_difficulty
            # We must join Lemma back (it is already the root of the query) and left-join overrides.
            effective_difficulty = case(
                (
                    LemmaDifficultyOverride.difficulty_level.isnot(None),
                    LemmaDifficultyOverride.difficulty_level,
                ),
                else_=Lemma.difficulty_level,
            )
            base_query = base_query.outerjoin(
                LemmaDifficultyOverride,
                BarsukasTask,
                (LemmaDifficultyOverride.lemma_id == Lemma.id)
                & (LemmaDifficultyOverride.language_code == current_language),
            ).filter(
                effective_difficulty >= 1,
                effective_difficulty <= max_difficulty,
            )
        elif exact_difficulty is not None:
            effective_difficulty = case(
                (
                    LemmaDifficultyOverride.difficulty_level.isnot(None),
                    LemmaDifficultyOverride.difficulty_level,
                ),
                else_=Lemma.difficulty_level,
            )
            base_query = base_query.outerjoin(
                LemmaDifficultyOverride,
                BarsukasTask,
                (LemmaDifficultyOverride.lemma_id == Lemma.id)
                & (LemmaDifficultyOverride.language_code == current_language),
            ).filter(effective_difficulty == exact_difficulty)

        base_subquery = base_query.subquery()

        total_words = g.db.query(func.count()).select_from(base_subquery).scalar() or 0

        subtype_rows = (
            g.db.query(
                case(
                    (base_subquery.c.pos_subtype.is_(None), "unspecified"),
                    else_=base_subquery.c.pos_subtype,
                ).label("subtype"),
                func.count().label("count"),
            )
            .group_by("subtype")
            .order_by("subtype")
            .all()
        )
        words_by_subtype = {row.subtype: row.count for row in subtype_rows}

        derivative_count = (
            g.db.query(func.count(func.distinct(base_subquery.c.id)))
            .select_from(base_subquery)
            .join(
                DerivativeForm,
                and_(
                    DerivativeForm.lemma_id == base_subquery.c.id,
                    DerivativeForm.language_code == current_language,
                ),
            )
            .scalar()
            or 0
        )

        audio_count = (
            g.db.query(func.count(func.distinct(base_subquery.c.id)))
            .select_from(base_subquery)
            .join(Lemma, Lemma.id == base_subquery.c.id)
            .join(
                AudioQualityReview,
                and_(
                    AudioQualityReview.guid == Lemma.guid,
                    AudioQualityReview.language_code == current_language,
                    AudioQualityReview.sentence_id.is_(None),
                    AudioQualityReview.grammatical_form.is_(None),
                ),
            )
            .scalar()
            or 0
        )

        words_without_audio = total_words - audio_count
        words_without_derivatives = total_words - derivative_count

        summary_data[current_language] = {
            "total_words": total_words,
            "words_by_subtype": words_by_subtype,
            "audio": {
                "with_audio": audio_count,
                "without_audio": words_without_audio,
            },
            "derivative_forms": {
                "with_derivative_forms": derivative_count,
                "without_derivative_forms": words_without_derivatives,
            },
        }

    metadata: Dict[str, Any] = {
        "languages": selected_languages,
        "count": len(selected_languages),
        "notes": {
            "word_definition": "A lemma with populated text in that language (lemma_text for 'en', non-empty lemma_translations.translation otherwise)",
            "audio_definition": "A lemma-level audio_quality_reviews row (guid set, sentence_id null, grammatical_form null)",
            "derivative_definition": "At least one derivative_forms row for the lemma in that language",
        },
    }

    if requested_language:
        metadata["requested_language"] = requested_language
    if max_difficulty is not None:
        metadata["max_difficulty"] = max_difficulty
    if exact_difficulty is not None:
        metadata["difficulty"] = exact_difficulty

    return _build_success_response(summary_data, metadata)
