"""Read-only adapter for the optional audio submodule."""

import importlib
import io
import sys
import tempfile
from pathlib import Path
from threading import Lock

from flask import current_app, g
from barsukas.config import Config
from storage.models.schema import AudioQualityReview, DerivativeForm, LemmaTranslation
from storage.translation_helpers import LANGUAGE_NAMES

# The segmenter's matplotlib renderer uses process-wide pyplot state.
_render_lock = Lock()


def expected_ipa(review: AudioQualityReview) -> str | None:
    if not review.lemma_id or review.sentence_id:
        return None
    if review.grammatical_form:
        form: DerivativeForm | None = (
            g.db.query(DerivativeForm)
            .filter_by(
                lemma_id=review.lemma_id,
                language_code=review.language_code,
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
            language_code=review.language_code,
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


def _clip_bytes(review: AudioQualityReview) -> bytes:
    import requests

    limit = 10 * 1024 * 1024
    url = review.s3_prod_url or review.s3_staging_url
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
    import soundfile as sf

    audio_root = str(Config.BASE_DIR / "audio")
    if audio_root not in sys.path:
        sys.path.append(audio_root)
    segmenter = importlib.import_module("qualityreview.phonetic_segmenter")

    # The report embeds the input bytes as WAV, including for MP3 sources.
    with sf.SoundFile(io.BytesIO(_clip_bytes(review))) as clip:
        if clip.frames > 30 * clip.samplerate:
            raise ValueError("Analysis is limited to clips up to 30 seconds.")
        samples = clip.read(dtype="float32", always_2d=True).mean(axis=1)
        rate = clip.samplerate
    with tempfile.TemporaryDirectory() as folder:
        path = str(Path(folder) / "clip.wav")
        sf.write(path, samples, rate)
        result = segmenter.analyze(path, language=review.language_code)
        waveform, sr = segmenter.librosa.load(path, sr=segmenter.SAMPLE_RATE)
        with _render_lock:
            report = segmenter.format_html(result, waveform, sr)
    parts = [" " if s.label in ("SIL", "QUIET") else s.ipa or "" for s in result.segments]
    return " ".join("".join(parts).split()), report
