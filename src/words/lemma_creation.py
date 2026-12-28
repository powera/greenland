"""Create one lemma from one sense: the write half of adding a word.

A "sense" here is the dict shape the definitions call returns -- ``pos``,
``pos_subtype``, ``definition``, the ``*_translation`` fields, ``examples``,
``ipa_spelling`` -- whether it came fresh from the LLM or was rebuilt from a
pending-import row.  :func:`create_sense_lemma` turns one of those into a
Lemma with a minted GUID, its translations, its example sentences and its
English base form, which is everything the lemma needs to be usable.

It is shared by :func:`words.add_word.add_word` and by pending-import approval,
so a word added directly and a word approved from the queue are written the
same way.  It works per sense rather than per token, so it can add a second
sense to a word that already has forms.

This module deliberately imports nothing from ``words.pending_imports``, so the
approval code can import it at module scope.
"""

import logging
from typing import Any, Dict, Optional, Tuple

from sqlalchemy.orm import Session

from storage.crud.derivative_form import add_derivative_form
from storage.crud.operation_log import log_translation_change
from storage.crud.sentence import EXAMPLE_SENTENCE_COLLECTION, add_sentence
from storage.crud.sentence_translation import add_sentence_translation
from storage.crud.uncertain_llm_result import (
    LLMQuestion,
    confidence_gated,
    record_uncertain_llm_result,
)
from langtools.en.base_forms import en_base_form
from storage.models.schema import Lemma, SentenceWordHint, WordToken
from storage.models.uncertain_llm_result import REASON_REJECTED, TOPIC_TRANSLATION
from storage.translation_helpers import (
    convert_llm_response_to_lang_codes,
    ensure_english_translation,
    set_translation,
)
from storage.translation_rules import TranslationRejectedError
from storage.utils.guid import generate_guid
from words.definitions import DEFINITIONS_PROMPT_LANGUAGES

logger = logging.getLogger(__name__)

# Level for a lemma whose difficulty nobody has decided yet. Exports skip it,
# so an unassessed sense does not ship at a made-up level.
UNSET_DIFFICULTY_LEVEL = -1

# Languages the definitions call already returns per sense, stored as the lemma
# is created so no second LLM call is needed for them.
TRANSLATION_LANGUAGES: Tuple[str, ...] = DEFINITIONS_PROMPT_LANGUAGES

# EXAMPLE_SENTENCE_COLLECTION tags the example sentences the definitions call
# returns. These are not teaching material: the model wrote them to illustrate
# one sense of one word, nobody chose them for a curriculum, and they carry no
# translations. The tag keeps them separable from sentences that were authored
# as lessons, so a level rollup or an export can exclude them. They are stored
# with ``minimum_level`` unset for the same reason -- a difficulty would imply
# they had been placed in the curriculum. It is defined in storage.crud.sentence
# so the integrity check can skip them without importing this module.

# How many examples to keep per sense. The prompt asks for up to three and the
# model generally returns one; the cap is here so a model that returns ten does
# not quietly fill the sentence table.
MAX_EXAMPLES_PER_SENSE = 3


def store_sense_examples(
    session: Session,
    lemma: Lemma,
    sense: Dict[str, Any],
    *,
    source: str,
) -> int:
    """Store the LLM's example sentences for one sense. Returns how many were kept.

    The definitions call already returns these -- the schema asks for them and
    the prompt requests up to three per sense -- so they are paid for whether or
    not they are stored. They were previously discarded.

    English only, and deliberately: the model was asked to illustrate an English
    sense, not to translate a sentence, so there is nothing to store for the
    other languages and no second call is made to get one. A later pass can
    translate these if they are wanted as teaching material.

    The link back to the lemma is a ``SentenceWordHint`` rather than a
    ``SentenceWord``: a hint records which lemma a sentence was built to
    exercise, which is exactly what this is, while SentenceWord is the
    authoritative per-position breakdown and would need a parse these raw
    strings have not had.
    """
    raw_examples = sense.get("examples")
    if not isinstance(raw_examples, list):
        return 0

    stored = 0
    for raw_example in raw_examples:
        if stored >= MAX_EXAMPLES_PER_SENSE:
            break
        if not isinstance(raw_example, str):
            continue
        example_text = raw_example.strip()
        if not example_text:
            continue

        sentence = add_sentence(
            session,
            source_filename=f"add_word:{lemma.lemma_text}",
            notes=f"LLM example for {lemma.guid}: {lemma.definition_text[:80]}",
            sentence_collection=EXAMPLE_SENTENCE_COLLECTION,
            source=source,
        )
        add_sentence_translation(
            session,
            sentence,
            "en",
            example_text,
            source=source,
        )
        session.add(
            SentenceWordHint(
                sentence_id=sentence.id,
                lemma_id=lemma.id,
                position=0,
                # slot_name carries the POS, matching what the generators write.
                slot_name=lemma.pos_type,
                english_text=lemma.lemma_text,
            )
        )
        stored += 1

    return stored


@confidence_gated(
    question=lambda a: LLMQuestion(TOPIC_TRANSLATION, a["lang_code"], lemma_id=a["lemma"].id),
    value="translation",
)
def store_llm_translation(
    session: Session,
    lemma: Lemma,
    lang_code: str,
    translation: str,
    *,
    source: str,
    translation_status: Optional[str] = None,
    translation_status_note: Optional[str] = None,
    confidence: Optional[float] = None,
    min_confidence: Optional[float] = None,
    model: Optional[str] = None,
) -> Optional[str]:
    """Set one translation a model gave for ``lemma``, and log it.

    ``confidence``, ``min_confidence`` and ``model`` are for an answer rated
    per language; see storage.crud.uncertain_llm_result.confidence_gated.
    One below min_confidence is recorded as uncertain, not set, and the
    translation populate pass then leaves the language missing.

    A text that storage.translation_rules refuses is recorded as uncertain
    too, so one bad answer does not cost the caller the rest of its batch.

    Returns:
        The translation stored, or None for an answer below min_confidence or
        refused.
    """
    try:
        old_translation, _ = set_translation(
            session,
            lemma,
            lang_code,
            translation,
            translation_status=translation_status,
            translation_status_note=translation_status_note,
        )
    except TranslationRejectedError as error:
        logger.warning("Not stored for %s: %s", lemma.guid, error)
        record_uncertain_llm_result(
            session,
            TOPIC_TRANSLATION,
            lang_code,
            REASON_REJECTED,
            f"{model or 'unknown model'}: {error}",
            lemma_id=lemma.id,
        )
        return None
    log_translation_change(
        session=session,
        source=source,
        operation_type="translation",
        lemma_id=lemma.id,
        language_code=lang_code,
        old_translation=old_translation,
        new_translation=translation,
        entity_guid=lemma.guid,
        guid=lemma.guid,
        model=model,
    )
    return translation


def store_sense_translations(
    session: Session,
    lemma: Lemma,
    sense: Dict[str, Any],
    *,
    source: str,
    model: Optional[str],
    confidences: Optional[Dict[str, float]] = None,
    min_confidence: Optional[float] = None,
) -> Dict[str, str]:
    """Save the translations the definitions call already returned for this sense.

    The definitions schema returns lt/es/es-419/fr/zh per sense, so they arrive with
    the definition at no extra LLM cost, and each sense gets its own
    translation. Field names map to language codes through translation_helpers,
    per CLAUDE.md -- no local mapping.

    With ``confidences`` (by language code; a language absent from it counts
    as 0.0) each translation is gated on ``min_confidence``, and one below it
    is recorded as uncertain instead of stored.

    Returns:
        The language code -> translation text pairs actually stored.
    """
    by_lang_code = convert_llm_response_to_lang_codes(sense)
    stored: Dict[str, str] = {}
    for lang_code in TRANSLATION_LANGUAGES:
        translation = (by_lang_code.get(lang_code) or "").strip()
        if not translation:
            continue
        written = store_llm_translation(
            session,
            lemma,
            lang_code,
            translation,
            source=source,
            confidence=None if confidences is None else confidences.get(lang_code, 0.0),
            min_confidence=min_confidence,
            model=model,
        )
        if written is not None:
            stored[lang_code] = written
    return stored


def attach_english_base_form(
    session: Session, lemma: Lemma, sense: Dict[str, Any], *, source: str
) -> None:
    """Record ``lemma``'s own text as its English base form.

    A lemma's English text is stored on Lemma rather than in LemmaTranslation,
    but the token-frequency system reaches lemmas only through
    DerivativeForm/VariantForm attachments. Recording the base form immediately
    lets the newly claimed token leave the unlinked-token queue, and its
    frequency roll up to every sense sharing it. ``sense`` is the LLM's answer
    for this lemma, which carries the pronunciations.
    """
    word_token = (
        session.query(WordToken)
        .filter(WordToken.token == lemma.lemma_text, WordToken.language_code == "en")
        .first()
    )
    if word_token is None:
        word_token = WordToken(token=lemma.lemma_text, language_code="en")
        session.add(word_token)
        session.flush()
    add_derivative_form(
        session,
        lemma,
        lemma.lemma_text,
        "en",
        en_base_form(lemma.pos_type),
        word_token=word_token,
        is_base_form=True,
        ipa_pronunciation=(sense.get("ipa_spelling") or None),
        phonetic_pronunciation=(sense.get("phonetic_spelling") or None),
        source=source,
    )


def attach_english_forms(
    session: Session, lemma: Lemma, *, source: str, sense: Optional[Dict[str, Any]] = None
) -> None:
    """Give a new lemma its English base form plus the forms the rules derive.

    For the creation paths that take a lemma as given -- add_term and the
    manual adds -- rather than from an LLM sense, so ``sense`` is usually None
    and the base form carries no pronunciation.  Without this the lemma has no
    DerivativeForm at all: invisible to token frequency, to the duplicate
    guard's form lookup, and to the lexeme facade until a later forms pass.
    The mechanical step adds whatever the rules can spell (plural, possessives,
    comparatives); a text the rules decline, such as a hyphenated adjective,
    keeps only its base form.
    """
    attach_english_base_form(session, lemma, sense or {}, source=source)
    # Imported here: the generator pulls in every langtools builder.
    from words.mechanical_forms import generate_lemma_forms

    generate_lemma_forms(session, lemma, "en")


def create_sense_lemma(
    session: Session,
    word: str,
    sense: Dict[str, Any],
    *,
    pos_type: str,
    pos_subtype: str,
    definition_text: str,
    sense_prominence: str,
    difficulty_level: int,
    source: str,
    model: Optional[str],
    frequency_rank: Optional[int] = None,
    best_corpus_rank: Optional[int] = None,
    disambiguation: Optional[str] = None,
) -> Tuple[Lemma, Dict[str, str]]:
    """Create one lemma for one sense of ``word``, flushed but not committed.

    The caller has already decided this sense is new and validated its POS;
    this only writes.  The caller commits, so it can decide whether a
    multi-sense word is one transaction or several -- through
    ``storage.utils.guid.run_lemma_write``, since the lemma takes a GUID.

    Raises:
        ValueError: from GUID generation, when ``pos_subtype`` has no prefix.

    Returns:
        The new lemma, and the translations stored on it by language code.
    """
    guid = generate_guid(session, pos_type, pos_subtype)

    lemma = Lemma(
        lemma_text=word,
        definition_text=definition_text,
        pos_type=pos_type,
        pos_subtype=pos_subtype,
        guid=guid,
        difficulty_level=difficulty_level,
        disambiguation=disambiguation,
        confidence=0.0,
        verified=False,
        sense_prominence=sense_prominence,
    )
    session.add(lemma)
    session.flush()
    ensure_english_translation(session, lemma)

    log_translation_change(
        session=session,
        source=source,
        operation_type="lemma_create",
        lemma_id=lemma.id,
        language_code="en",
        old_translation=None,
        new_translation=word,
        guid=guid,
        pos_type=pos_type,
        pos_subtype=pos_subtype,
        definition=definition_text,
        sense_prominence=sense_prominence,
        model=model,
        best_corpus_rank=best_corpus_rank,
    )
    translations = store_sense_translations(session, lemma, sense, source=source, model=model)
    # The definitions call already returned example sentences for this
    # sense; keep them rather than paying for them and dropping them.
    store_sense_examples(session, lemma, sense, source=source)

    # The full mechanical forms, as add_term and the manual adds attach, so a
    # lemma from add_word or a pending-import approval does not wait for the
    # next forms pass.
    attach_english_forms(session, lemma, source=source, sense=sense)

    # Record the corpus rank on the lemma itself, not only in the operation
    # log. This runs after the derivative form is attached because the rank
    # is a property of the token the form just linked: a lemma reached through
    # no DerivativeForm has nothing to roll up from, and downstream consumers
    # read Lemma.frequency_rank rather than re-deriving it.
    lemma.frequency_rank = frequency_rank

    return lemma, translations
