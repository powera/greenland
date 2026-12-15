"""Read-only adapter for the optional audio submodule."""

from pathlib import Path

from flask import current_app, g

from audiotools.phonetic_analysis import analyze_clip
from barsukas.config import Config
from langtools.dialect_overrides import get_translation_language
from storage.models.schema import AudioQualityReview, DerivativeForm, LemmaTranslation
from storage.translation_helpers import LANGUAGE_NAMES


def expected_ipa(review: AudioQualityReview) -> str | None:
    if not review.lemma_id or review.sentence_id:
        return None
    # Presentation dialects (fr-ca, en-gb) store no text or IPA of their own.
    text_language = get_translation_language(review.language_code)
    if review.grammatical_form:
        form: DerivativeForm | None = (
            g.db.query(DerivativeForm)
            .filter_by(
                lemma_id=review.lemma_id,
                language_code=text_language,
                grammatical_form=review.grammatical_form,
                derivative_form_text=review.expected_text,
            )
            .first()
        )
        if form and form.ipa_pronunciation:
            return form.ipa_pronunciation
    translation: LemmaTranslation | None = (
        g.db.query(LemmaTranslation)
        .filter_by(
            lemma_id=review.lemma_id,
            language_code=text_language,
            translation=review.expected_text,
        )
        .first()
    )
    return translation.ipa_pronunciation if translation else None


def local_clip(language: str, voice: str, filename: str) -> Path | None:
    directory = current_app.config.get("AUDIO_BASE_DIR")
    if not directory:
        return None
    root = Path(directory).resolve()
    for folder in (language, LANGUAGE_NAMES.get(language, language).lower()):
        path = (root / folder / voice / filename).resolve()
        if path.is_relative_to(root) and path.is_file():
            return path
    return None


def review_clip_url(review: AudioQualityReview) -> str | None:
    """CDN URL of this review's exact recording.

    A prod URL can name a later recording of the same word, so only a URL
    containing the review's md5 counts.
    """
    for url in (review.s3_prod_url, review.s3_staging_url):
        if url and review.manifest_md5 in url:
            return url
    return None


def _clip_bytes(review: AudioQualityReview) -> bytes:
    import requests

    limit = 10 * 1024 * 1024
    url = review_clip_url(review)
    if url:
        cdn = current_app.config.get("S3_CDN_BASE_URL", Config.S3_CDN_BASE_URL)
        if not url.startswith(cdn.rstrip("/") + "/"):
            raise ValueError("Clip URL is outside the configured audio CDN.")
        with requests.get(url, stream=True, timeout=15, allow_redirects=False) as response:
            if response.status_code != 200:
                raise ValueError(f"Audio CDN returned HTTP {response.status_code}.")
            data = response.raw.read(limit + 1)
    else:
        path = local_clip(review.language_code, review.voice_name, review.filename)
        if not path:
            raise ValueError("Local audio file unavailable.")
        with path.open("rb") as source:
            data = source.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Clip exceeds the 10 MiB analysis limit.")
    return bytes(data)


def analyze_review(review: AudioQualityReview) -> tuple[str, str]:
    word = "" if review.sentence_id else review.expected_text.strip()
    return analyze_clip(_clip_bytes(review), review.language_code, word=word)
