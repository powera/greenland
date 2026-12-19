# phonetics/

Audio-to-IPA for TTS review, from waveform and FFT measurements only (no ML
models). Moved here from the `audio/` submodule's `qualityreview/`; the
evaluation and calibration harnesses and their data stayed there and import
this package (run them with `PYTHONPATH=src:audio`).

## The segmenter

`phonetic_segmenter.analyze(path, language=...)` runs STFT (25 ms window,
10 ms hop), computes per-frame features (RMS, voicing via `librosa.pyin`
with an autocorrelation fallback, band energies, centroid, flatness, ZCR),
detects segment boundaries from spectral novelty peaks, quiet-region edges
and voiced/unvoiced transitions, then classifies each segment into one of
{SIL, QUIET, VOWEL, NASAL, STOP-BURST, FRICATIVE, APPROXIMANT}. Each
segment is also tagged with voicing ({voiced, voiceless, mixed}) and place
of articulation ({bilabial, alveolar, velar, glottal, …}). Output is text,
JSON, or HTML (waveform + mel spectrogram + color-coded segment timeline +
per-segment table). The module docstring of `phonetic_segmenter.py` maps
the step modules; `analyze` holds the order of the passes.

```sh
PYTHONPATH=src python -m audiotools.phonetics.phonetic_segmenter clip.wav --language es
```

For Italian, the segmenter checks vowel onsets for releases following
/s/ and a closure, and for voiced closures ending in a brief broadband
release between vowels. For ambiguous intervocalic /n/ segments it also
checks the first two formants and the relative energy from 3 to 4.5 kHz
in the central 40 ms for evidence of /l/. These rules use the waveform
without the spelling.
Pitch-jump warnings compare adjacent active voiced frames. Internal silence
warnings exclude leading and trailing padding.

For German, the segmenter checks for a sustained shift toward low-frequency
energy before stop closures, then estimates nasal place from the release.
It also checks for breath noise after nasals and multiple release spikes in
a single aspiration interval. To reproduce the German Barsukas settings, run

```sh
GREENLAND_TEST_MODE=1 PYTHONPATH=src python -m audiotools.phonetics.phonetic_segmenter clip.wav --language de --recover-b --format html
```

Omit `--recover-b` to compare the same clip without the experimental
prevoicing detector. The detector can confuse other voiced stops with /b/.
Neither the filename nor the expected word is used for classification.

## `onset_features.py`

Shared NumPy, SciPy and librosa measurements. Use `--language zh` for
Mandarin. The detector searches the waveform at 1 ms intervals before coarse
segmentation. It checks attack rise, low-band energy, transient decay and
sustained noise before inserting a missed stop. The measured interval is
applied after coarse merging and before vowel tracking. Early spectral bands
(0–4 and 4–10 ms) estimate place. A delay of 45 ms or longer marks aspiration
(ʰ). These rules are calibrated on two Mandarin voices. They do not
distinguish every affricate from a stop.

English keeps its post-segmentation release search, including recovery of
a transient in the quiet span before a vowel. Aspiration contributes to
the English voicing decision. Later stops keep the original context rules.
Fricatives use noise spectral moments, peak, relative level and
low-frequency energy. English sonorants use formants and transition
evidence. Thresholds are provisional.

Inspect the JSON segment `cue_values` for `release_ms` (clip time), `vot_ms`
(relative to release), `aspiration_db`, `noise_peak_hz`, `relative_db`,
`f2_change` and `gap_change` (later minus early F3−F2 separation, in Hz).
Missing cues are omitted. The older `post_voice_lag_ms` uses 10 ms frames
relative to the segment boundary and is separate from VOT.

## `word_flags.py`

Use `word_flags(segments, language, word)` for isolated words. It returns
a mapping of review codes to evidence. The optional `espeak-ng` executable
provides estimated pronunciations. A missing executable, unsupported language,
language switch or nonalphabetic input can leave a word unscored. An empty
result does not certify a recording.

* `unexpected_final` checks for a distinct stop release after a short closure
  where a vowel should end the word. It skips stops already present immediately
  before the expected vowel.
* `possible_english` compares that release with the English reading of the
  same spelling. It cannot identify arbitrary languages or accents.
* `possible_truncation` looks for sparse vowel segments and a missing final
  vowel in unusually short speech for words with at least four estimated nuclei.
  Leading and trailing silence are excluded from the duration. This is separate
  from full-scale sample clipping.

Supply a UTF-8 TSV with columns `path`, `language` and `word`. Paths are
relative to the working directory or absolute. Omit `--only` for all matches.
A recording can have multiple rows.

```sh
PYTHONPATH=src python -m audiotools.phonetics.word_flags words.tsv --only possible_english
```

## Other modules

* `consonant_profiles.py` / `consonant_profiles.json`: Gaussian stop-place and
  sonorant-manner profiles, fitted by `audio/qualityreview/profile_calibration.py`
  on the eval development split.
* `ipa_symbols.py`: sound classes, normalization and broad matching, shared
  with the IPA evaluation.
* `place_detection.py`: place-of-articulation rules.
