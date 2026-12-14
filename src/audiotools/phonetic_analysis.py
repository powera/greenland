"""On-demand phonetic reports from the optional audio research submodule."""

import importlib
import importlib.util
import inspect
import io
import sys
import tempfile
from pathlib import Path
from threading import Lock

from langtools.dialect_overrides import get_base_language, normalize_language_code

# The segmenter's matplotlib renderer uses process-wide pyplot state.
_render_lock = Lock()


def analyze_clip(data: bytes, language_code: str, *, word: str = "") -> tuple[str, str]:
    """Return estimated IPA and a standalone waveform report for a short clip."""
    import soundfile as sf

    audio_root = str(Path(__file__).resolve().parents[2] / "audio")
    if audio_root not in sys.path:
        sys.path.append(audio_root)
    segmenter = importlib.import_module("qualityreview.phonetic_segmenter")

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
        # The German release detector is optional on older audio checkouts.
        options = {}
        if language == "de" and "recover_b" in inspect.signature(segmenter.analyze).parameters:
            options["recover_b"] = True
        result = segmenter.analyze(path, language=language, **options)
        if word and importlib.util.find_spec("qualityreview.word_flags") is not None:
            filters = importlib.import_module("qualityreview.word_flags")
            flags = filters.word_flags(result.segments, language, word)
            result.artifact_notes.extend(flags.values())
        waveform, sr = segmenter.librosa.load(path, sr=segmenter.SAMPLE_RATE)
        with _render_lock:
            # Older submodule checkouts only expose the standalone renderer.
            renderer = segmenter.format_html
            if "include_player" in inspect.signature(renderer).parameters:
                report = renderer(result, waveform, sr, include_player=False)
            else:
                report = renderer(result, waveform, sr)
    parts = [" " if s.label in ("SIL", "QUIET") else s.ipa or "" for s in result.segments]
    return " ".join("".join(parts).split()), report
