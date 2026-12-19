"""On-demand phonetic reports for Barsukas, from audiotools.phonetics."""

import io
import tempfile
from pathlib import Path
from threading import Lock

from langtools.dialect_overrides import get_base_language, normalize_language_code

# The segmenter's matplotlib renderer uses process-wide pyplot state.
_render_lock = Lock()


def analyze_clip(data: bytes, language_code: str, *, word: str = "") -> tuple[str, str]:
    """Return estimated IPA and a standalone waveform report for a short clip."""
    # librosa, scipy and soundfile are the optional [audio] extra; import lazily.
    import librosa
    import soundfile as sf

    from audiotools.phonetics import phonetic_segmenter as segmenter
    from audiotools.phonetics.word_flags import word_flags

    language = normalize_language_code(language_code)
    supported = {code for code, _ in segmenter.VOWEL_TEMPLATES}
    if language not in supported:
        language = get_base_language(language)
    if language not in supported:
        raise ValueError(
            f"No acoustic model for {language_code}. Supported languages: {', '.join(sorted(supported))}."
        )

    # Decode once to mono for the segmenter. Barsukas plays the original asset.
    with sf.SoundFile(io.BytesIO(data)) as clip:
        if clip.frames > 30 * clip.samplerate:
            raise ValueError("Analysis is limited to clips up to 30 seconds.")
        samples = clip.read(dtype="float32", always_2d=True).mean(axis=1)
        rate = clip.samplerate
    with tempfile.TemporaryDirectory() as folder:
        path = str(Path(folder) / "clip.wav")
        sf.write(path, samples, rate, subtype="FLOAT")
        result = segmenter.analyze(path, language=language, recover_b=language == "de")
        if word:
            flags = word_flags(result.segments, language, word)
            result.artifact_notes.extend(flags.values())
        # librosa resamples to the requested rate, so the rate is SAMPLE_RATE.
        waveform, _ = librosa.load(path, sr=segmenter.SAMPLE_RATE)
        with _render_lock:
            report = segmenter.format_html(
                result, waveform, segmenter.SAMPLE_RATE, include_player=False
            )
    parts = [" " if s.label in ("SIL", "QUIET") else s.ipa or "" for s in result.segments]
    return " ".join("".join(parts).split()), report
