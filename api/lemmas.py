"""HTTP facade for lemma-related Barsukas endpoints.

Mirrors ``src/barsukas/routes/api/v1.py``. Any change to a route signature or
response shape there must be reflected here in the same commit.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, TypedDict, cast

from api._mirror import mirrored_route
from api._http import get_json, patch_json, post_json
from api.constants import API_V1_PREFIX, LLM_TIMEOUT_SECONDS


class SearchResult(TypedDict, total=False):
    guid: str
    lemma_text: str
    definition: str
    pos_type: str
    pos_subtype: Optional[str]
    difficulty_level: Optional[int]
    disambiguation: Optional[str]
    lexical_gap_reason: Optional[str]
    translation_absence: Dict[str, Any]
    translations: Dict[str, str]
    verified: bool


class SearchResponse(TypedDict):
    data: List[SearchResult]
    metadata: Dict[str, Any]


class WordsExistResponse(TypedDict):
    data: Dict[str, bool]
    metadata: Dict[str, Any]


class TranslationMapResponse(TypedDict):
    data: Dict[str, str]
    metadata: Dict[str, Any]


class BulkTranslationMapResponse(TypedDict):
    data: Dict[str, Dict[str, str]]
    metadata: Dict[str, Any]


class TranslationAbsence(TypedDict, total=False):
    language_code: str
    is_populated: bool
    reason: str
    reason_codes: List[str]
    effective_difficulty_level: Optional[int]
    difficulty_override: Dict[str, Any]
    lexical_gap_reason: str


class TranslationMetadata(TypedDict, total=False):
    translation_status: Optional[str]
    translation_status_note: Optional[str]


class LemmaInfo(TypedDict, total=False):
    guid: str
    lemma_text: str
    definition: str
    pos_type: str
    pos_subtype: Optional[str]
    difficulty_level: Optional[int]
    verified: bool
    # Always a list; empty when the lemma has no tags.
    tags: List[str]
    disambiguation: Optional[str]
    lexical_gap_reason: Optional[str]


class DerivativeFormEntry(TypedDict, total=False):
    form_text: str
    language_code: str
    grammatical_form: str
    is_base_form: bool
    ipa_pronunciation: Optional[str]
    phonetic_pronunciation: Optional[str]
    verified: bool


class GrammarFactEntry(TypedDict, total=False):
    language_code: str
    fact_type: str
    fact_value: Optional[str]
    notes: Optional[str]
    verified: bool


class PronunciationEntry(TypedDict, total=False):
    ipa: Optional[str]
    phonetic: Optional[str]


class AudioFileEntry(TypedDict, total=False):
    grammatical_form: Optional[str]
    voice_name: str
    display_voice: str
    manifest_md5: str
    audio_url: Optional[str]
    s3_prod_url: Optional[str]
    s3_staging_url: Optional[str]
    status: str


class LanguageAudioEntry(TypedDict):
    has_lemma_audio: bool
    form_audio_count: int
    audio_files: List[AudioFileEntry]


class SentenceWordInfo(TypedDict, total=False):
    """Sentence token metadata."""

    position: int
    part_of_speech: str
    english_text: Optional[str]
    target_language_text: Optional[str]
    grammatical_form: Optional[str]
    declined_form: Optional[str]
    language_code: str


class SentenceEntry(TypedDict, total=False):
    sentence_id: int
    translations: Dict[str, str]
    minimum_level: Optional[int]
    pattern_type: Optional[str]
    tense: Optional[str]
    verified: bool
    word_info: List[SentenceWordInfo]


class WordfreqCorpusEntry(TypedDict):
    total_frequency: Optional[float]
    best_rank: Optional[int]


class WordfreqLanguageEntry(TypedDict):
    corpora: Dict[str, WordfreqCorpusEntry]


class WordfreqResponse(TypedDict):
    data: Dict[str, Dict[str, WordfreqCorpusEntry]]
    metadata: Dict[str, Optional[int]]


@mirrored_route("/api/v1/search", "GET")
def search(
    query: Optional[str] = None,
    *,
    pos_type: Optional[str] = None,
    difficulty: Optional[str] = None,
    limit: Optional[int] = None,
    offset: Optional[int] = None,
) -> SearchResponse:
    """Search lemmas by text/definition/translations.

    ``query`` is optional: omit it (or pass an empty string) to match all
    lemmas, subject to the ``pos_type``/``difficulty`` filters and pagination.
    """
    return cast(
        SearchResponse,
        get_json(
            f"{API_V1_PREFIX}/search",
            {
                "q": query,
                "pos_type": pos_type,
                "difficulty": difficulty,
                "limit": limit,
                "offset": offset,
            },
        ),
    )


@mirrored_route("/api/v1/lemmas/by-difficulty", "GET")
def list_by_difficulty(
    difficulty: str,
    *,
    pos_type: Optional[str] = None,
    missing_translation: Optional[str] = None,
    limit: Optional[int] = None,
    offset: Optional[int] = None,
) -> SearchResponse:
    """List lemmas by difficulty without requiring a search query."""
    return cast(
        SearchResponse,
        get_json(
            f"{API_V1_PREFIX}/lemmas/by-difficulty",
            {
                "difficulty": difficulty,
                "pos_type": pos_type,
                "missing_translation": missing_translation,
                "limit": limit,
                "offset": offset,
            },
        ),
    )


class AddLemmaInput(TypedDict, total=False):
    lemma_text: str
    definition_text: str
    pos_type: str
    pos_subtype: str
    disambiguation: str
    difficulty_level: Optional[int]
    translations: Dict[str, str]


@mirrored_route("/api/v1/lemmas/add", "POST")
def add_lemmas(lemmas: List[AddLemmaInput]) -> Any:
    """Create one or more lemmas, returning their generated GUIDs.

    Each entry requires ``lemma_text``, ``definition_text``, ``pos_type`` and
    ``pos_subtype``; ``difficulty_level`` and ``translations`` are optional.
    Supply ``disambiguation`` to add a distinct, explicitly defined sense.
    An existing sense with that label or definition is returned unchanged.
    Without a label, the existence check uses headword and part of speech.
    """
    return post_json(f"{API_V1_PREFIX}/lemmas/add", {"lemmas": lemmas})


@mirrored_route("/api/v1/words/exists", "POST")
def words_exist(words: List[str], include_exclusions: bool = True) -> WordsExistResponse:
    """Check which English words the database already accounts for.

    The bulk, exact-accounting counterpart to :func:`search`: it answers the same
    question :func:`add_word` asks before minting, so a wordlist survey agrees
    with what the add endpoint will do. A word counts as existing if it appears
    as a lemma, a disambiguated lemma, an English derivative form, or an
    alternate spelling. Makes no LLM call and writes nothing.

    ``include_exclusions`` defaults to true, matching how :func:`add_word` gates
    imports. Pass false to measure dictionary coverage, where a word on the
    exclusions list is genuinely absent.

    ``data`` maps each word, lowercased, to a boolean. At most 150 words.
    """
    return cast(
        WordsExistResponse,
        post_json(
            f"{API_V1_PREFIX}/words/exists",
            {"words": words, "include_exclusions": include_exclusions},
        ),
    )


@mirrored_route("/api/v1/words/add", "POST")
def add_word(
    word: str,
    model: str,
    difficulty_level: Optional[int] = None,
    *,
    pos_type: Optional[str] = None,
    timeout: float = LLM_TIMEOUT_SECONDS,
) -> Any:
    """Add a single English word to the database, from just the word.

    Unlike :func:`add_lemmas` (which takes fully specified lemma rows), this runs
    the intelligent pipeline: it queries the LLM for the word's senses, sizes how
    many senses to add by corpus frequency, caps closed-class words to one sense,
    collapses over-split senses, and writes one lemma per surviving sense.
    **Makes an LLM call and costs money.**

    A word already accounted for -- as a lemma, disambiguated lemma, English
    derivative form or alternate spelling -- returns ``status`` ``"already_exists"``
    and nothing is written. Use :func:`words_exist` to check first without paying
    for the LLM call.

    Senses landing on a catch-all ``*_other`` subtype for an open-class word are
    diverted to the pending-import queue for human review rather than written as
    lemmas, and come back in ``pending_senses``. A word whose every sense is
    diverted returns ``status`` ``"pending_review"``.

    ``difficulty_level`` creates the lemmas at that level instead of the -1
    default. A curated import should pass it rather than PATCHing each returned
    GUID afterwards: the patch is a second call that can fail after the lemma is
    committed, leaving it at -1 where :func:`words_exist` counts it as done and
    no later run revisits it.

    ``pos_type`` adds only that part of speech's senses, and the existence check
    then looks only for a sense of that part of speech: the verb "place" can be
    added beside the stored noun, which otherwise returns ``"already_exists"``.

    There is no preview mode: a preview needs the LLM call, and that call is
    non-deterministic, so it cannot predict what a committing run writes.

    ``timeout`` defaults to :data:`api.constants.LLM_TIMEOUT_SECONDS` rather
    than the short default: the server does not abandon the add when the
    client stops waiting, so a timeout here means a paid-for write lands with
    the caller believing it failed.
    """
    payload: Dict[str, Any] = {"word": word, "model": model}
    if difficulty_level is not None:
        payload["difficulty_level"] = difficulty_level
    if pos_type is not None:
        payload["pos_type"] = pos_type
    return post_json(f"{API_V1_PREFIX}/words/add", payload, timeout=timeout)


@mirrored_route("/api/v1/terms/add", "POST")
def add_term(
    term: str,
    model: str,
    *,
    pos_type: str,
    pos_subtype: str,
    definition: str,
    difficulty_level: Optional[int] = None,
    tags: Optional[List[str]] = None,
    timeout: float = LLM_TIMEOUT_SECONDS,
) -> Any:
    """Add one fully specified term, generating only its translations.

    The third add path. :func:`add_lemmas` takes everything pre-specified and
    makes no LLM call; :func:`add_word` takes a bare word and asks the LLM for
    senses, POS and translations alike. This supplies the term, POS, subtype
    and definition -- what a curated list already knows -- and asks the LLM for
    the translations only. **Makes an LLM call and costs money.**

    Use it for a term whose senses the discovery pipeline cannot enumerate. A
    borrowed term like "ex post facto" has no native English headword to find,
    so :func:`add_word` tries to invent one.

    ``pos_subtype`` may be a catch-all ``*_other``: unlike :func:`add_word`,
    where that signals the LLM failed to place a sense and diverts it to the
    pending queue, here it is the caller stating the term has no better
    subtype, and the lemma is written.

    ``definition`` is required -- it tells the model which sense to translate.

    Exactly one lemma per call. A term already accounted for returns ``status``
    ``"already_exists"`` with nothing written, checked before the LLM call so a
    re-run is free. Languages the model returned nothing for come back in
    ``missing_languages`` and the lemma is still created.
    """
    payload: Dict[str, Any] = {
        "term": term,
        "model": model,
        "pos_type": pos_type,
        "pos_subtype": pos_subtype,
        "definition": definition,
    }
    if difficulty_level is not None:
        payload["difficulty_level"] = difficulty_level
    if tags:
        payload["tags"] = tags
    return post_json(f"{API_V1_PREFIX}/terms/add", payload, timeout=timeout)


@mirrored_route("/api/v1/senses/add", "POST")
def add_sense(
    word: str,
    model: str,
    *,
    domain: str,
    disambiguation: Optional[str],
    hint: Optional[str] = None,
    difficulty_level: Optional[int] = None,
    tags: Optional[List[str]] = None,
    abbreviation: Optional[str] = None,
    relevel_existing: bool = False,
    pos_subtype: Optional[str] = None,
    pos_type: Optional[str] = None,
    sense_prominence: Optional[str] = None,
    timeout: float = LLM_TIMEOUT_SECONDS,
) -> Any:
    """Add the sense an English word has in one field -- "check" in chess.

    The fourth add path. :func:`add_word` and :func:`add_term` both stop at a
    headword that already exists, so neither can add the chess "check" beside
    "check (examine)". This takes the word, its ``domain`` and an optional
    ``hint``, and one LLM call both describes the domain sense and says whether
    one of the headword's existing senses already is it. **Makes an LLM call and
    costs money**, unless an existing sense already carries ``disambiguation``
    or every one of ``tags`` -- which is what makes re-running a list free.

    ``disambiguation`` labels a new lemma ("chess"); pass None for a headword
    with no other meaning. ``abbreviation`` ("LBW") is recorded as a variant
    form of the sense. With ``relevel_existing`` a matched existing sense is
    moved to ``difficulty_level`` and given the disambiguation, rather than only
    tagged. ``pos_subtype`` fixes the subtype of a new lemma, for a closed set
    whose members must share one; the model is then not asked for it.
    ``pos_type`` fixes only the part of speech, for a headword the field uses
    as both noun and verb ("dunk"); the model still chooses the subtype, and
    only senses of that part of speech can match. ``sense_prominence`` overrides
    the prominence a new sense gets, which is otherwise ``uncommon``
    below level 1000 and ``rare`` from 1000 up.

    ``data["status"]`` is ``created``, ``covered`` (matched and tagged),
    ``moved`` (matched and moved) or ``already_exists`` (matched without a call).
    """
    payload: Dict[str, Any] = {
        "word": word,
        "model": model,
        "domain": domain,
        "disambiguation": disambiguation,
        "relevel_existing": relevel_existing,
    }
    if hint:
        payload["hint"] = hint
    if difficulty_level is not None:
        payload["difficulty_level"] = difficulty_level
    if tags:
        payload["tags"] = tags
    if abbreviation:
        payload["abbreviation"] = abbreviation
    if pos_subtype:
        payload["pos_subtype"] = pos_subtype
    if pos_type:
        payload["pos_type"] = pos_type
    if sense_prominence:
        payload["sense_prominence"] = sense_prominence
    return post_json(f"{API_V1_PREFIX}/senses/add", payload, timeout=timeout)


@mirrored_route("/api/v1/lemma/<guid>", "GET")
def get_lemma(guid: str) -> Any:
    """Basic lemma details."""
    return get_json(f"{API_V1_PREFIX}/lemma/{guid}")


@mirrored_route("/api/v1/lemma/<guid>", "POST")
def set_lemma_difficulty(guid: str, difficulty_level: Optional[int]) -> Any:
    """Set or clear Barsukas difficulty level for a lemma."""
    return post_json(
        f"{API_V1_PREFIX}/lemma/{guid}",
        {"difficulty_level": difficulty_level},
    )


@mirrored_route("/api/v1/lemma/<guid>", "PATCH")
def patch_lemma_difficulty(guid: str, difficulty_level: Optional[int]) -> Any:
    """PATCH Barsukas difficulty level for a lemma."""
    return patch_json(
        f"{API_V1_PREFIX}/lemma/{guid}",
        {"difficulty_level": difficulty_level},
    )


@mirrored_route("/api/v1/lemma/<guid>/variants", "POST")
def add_variant(
    guid: str,
    variant_text: str,
    *,
    variant_kind: str = "spelling",
    language_code: str = "en",
) -> Any:
    """Add a variant to one lemma: "cheque" (spelling) on the bank sense of "check".

    No LLM call.  ``variant_kind`` is free-form ("spelling", "equivalent",
    "abbreviation", ...); gender variants are refused.  ``data["status"]`` is
    ``created`` or ``already_exists``; ``data["forms"]`` maps grammatical form to
    text for the stored paradigm.
    """
    return post_json(
        f"{API_V1_PREFIX}/lemma/{guid}/variants",
        {
            "variant_text": variant_text,
            "variant_kind": variant_kind,
            "language_code": language_code,
        },
    )


@mirrored_route("/api/v1/lemma/<main_guid>/merge-synonym/<synonym_guid>", "POST")
def merge_synonym(
    main_guid: str,
    synonym_guid: str,
    *,
    changed_by: Optional[str] = None,
    notes: Optional[str] = None,
) -> Any:
    """Merge ``synonym_guid`` into ``main_guid`` as per-language synonyms."""
    return post_json(
        f"{API_V1_PREFIX}/lemma/{main_guid}/merge-synonym/{synonym_guid}",
        {"changed_by": changed_by, "notes": notes},
    )


@mirrored_route("/api/v1/lemma/<guid>/translations", "GET")
def get_translations(guid: str, *, language: Optional[str] = None) -> Any:
    """Translations of a lemma keyed by language code."""
    return cast(
        TranslationMapResponse,
        get_json(
            f"{API_V1_PREFIX}/lemma/{guid}/translations",
            {"language": language},
        ),
    )


@mirrored_route("/api/v1/lemma/<guid>/translations/<language>/metadata", "PATCH")
def patch_translation_metadata(
    guid: str,
    language: str,
    *,
    translation_status: Optional[str] = None,
    translation_status_note: Optional[str] = None,
) -> Any:
    """Set metadata for one populated lemma translation."""
    return patch_json(
        f"{API_V1_PREFIX}/lemma/{guid}/translations/{language}/metadata",
        {
            "translation_status": translation_status,
            "translation_status_note": translation_status_note,
        },
    )


@mirrored_route("/api/v1/lemmas/translations", "GET")
def get_translations_bulk(
    guids: List[str], *, language: Optional[str] = None
) -> BulkTranslationMapResponse:
    """Translations for multiple lemmas keyed by GUID, then language code."""
    return cast(
        BulkTranslationMapResponse,
        get_json(
            f"{API_V1_PREFIX}/lemmas/translations",
            {"guids": ",".join(guids), "language": language},
        ),
    )


@mirrored_route("/api/v1/lemma/<guid>/forms", "GET")
def get_forms(guid: str, *, language: Optional[str] = None) -> Any:
    """Derivative/declined forms of a lemma."""
    return get_json(
        f"{API_V1_PREFIX}/lemma/{guid}/forms",
        {"language": language},
    )


@mirrored_route("/api/v1/lemma/<guid>/grammar", "GET")
def get_grammar(guid: str, *, language: Optional[str] = None) -> Any:
    """Grammar facts about a lemma."""
    return get_json(
        f"{API_V1_PREFIX}/lemma/{guid}/grammar",
        {"language": language},
    )


@mirrored_route("/api/v1/lemma/<guid>/pronunciations", "GET")
def get_pronunciations(guid: str, *, language: Optional[str] = None) -> Any:
    """Base-form IPA/phonetic pronunciations by language."""
    return get_json(
        f"{API_V1_PREFIX}/lemma/{guid}/pronunciations",
        {"language": language},
    )


@mirrored_route("/api/v1/lemma/<guid>/audio", "GET")
def get_audio(guid: str, *, language: Optional[str] = None) -> Any:
    """Audio availability for a lemma by language."""
    return get_json(
        f"{API_V1_PREFIX}/lemma/{guid}/audio",
        {"language": language},
    )


@mirrored_route("/api/v1/lemma/<guid>/wordfreq", "GET")
def get_wordfreq(guid: str) -> WordfreqResponse:
    """Wordfreq corpus rollups and best ranks for a lemma by language."""
    return cast(WordfreqResponse, get_json(f"{API_V1_PREFIX}/lemma/{guid}/wordfreq"))


@mirrored_route("/api/v1/lemma/<guid>/sentences", "GET")
def get_sentences(guid: str, *, language: Optional[str] = None) -> Any:
    """Example sentences using a lemma."""
    return get_json(
        f"{API_V1_PREFIX}/lemma/{guid}/sentences",
        {"language": language},
    )
