# phonetics/

Audio-to-IPA for TTS review, from waveform measurements, rules and fitted
acoustic profiles. Moved here from the `audio/` submodule's `qualityreview/`; the
evaluation and calibration harnesses and their data stayed there and import
this package (run them with `PYTHONPATH=src:audio`).

## Compound onsets

`compound_onsets.py` experimentally ranks singles and stop–liquid clusters
over a shared time window. It runs independently of the segmenter.
See the [BL evaluation](../../../audio/qualityreview/COMPOUND_ONSETS.md)
for offline commands, results and limitations.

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

Pitch-jump warnings compare adjacent active voiced frames. Internal silence
warnings exclude leading and trailing padding.

For German, the segmenter checks for breath noise after nasals and multiple release spikes in
a single aspiration interval. To reproduce the German Barsukas settings, run

```sh
GREENLAND_TEST_MODE=1 PYTHONPATH=src python -m audiotools.phonetics.phonetic_segmenter clip.wav --language de --recover-b --format html
```

Omit `--recover-b` to compare the same clip without the experimental
prevoicing detector. The detector can confuse other voiced stops with /b/.
Neither the filename nor the expected word is used for classification.

## Shared boundary rules

Three passes previously ran only for the language where the problem was
first observed. They now use the same acoustic checks in every language.

* `vowel_boundaries.py` looks for a sustained shift toward low-frequency
  energy before a stop closure. It estimates nasal place from the stop.
  This can overstate nasal consonants when a vowel itself is nasalized.
* `segment_merging.py` folds a brief false attack into the following
  sonorant or hiss. It preserves independently recovered releases.
* `medial_recovery.py` checks vowel onsets for releases after /s/ and a
  closure, and for voiced closures ending in a brief broadband release
  between vowels. A diffuse release after /s/ can confuse /p/ and /t/.

Compare runs on the same recordings. Sum the IPA evaluator's broad edit
counts over all recordings of each (language, word) pair and count each
pair once. Lower totals mean closer transcriptions. Equal totals include
changed predictions at the same distance and offsets between voices.

The cached December 2026 comparison used 4,260 recordings in nine
languages, after the short-onset and internal-nasal changes below.
Each isolated run added one pass outside its original language.

| Pass | Words closer | Words farther | Held-out closer | Held-out farther |
| --- | ---: | ---: | ---: | ---: |
| Nasal before stop (German) | 30 | 4 | 8 | 4 |
| Opening fragments (English) | 13 | 1 | 5 | 0 |
| Medial releases (Italian) | 19 | 7 | 7 | 3 |
| All three together | 61 | 11 | 20 | 7 |

In the combined run, 1,990 of 2,089 words had identical output and 27
changed without a net distance change. The held-out split contains 594
words. It has been inspected during development. Mandarin is outside
this benchmark. The separate English quiet-span release search stayed
English-only because extending it with voiceless stops moved two held-out
words closer and five farther.

## Short onsets and internal nasals

For languages using the shared initial onset detector, a release can
straddle a short vowel fragment. The detector checks the adjacent pair
with the existing vowel merge rule before rejecting a release that would
leave less than 40 ms of vowel. A 4 ms high-band lead at −20 dB is
borderline. It requires a lead of at least 15 ms at −10 dB and a rise
within the stop window. The ordinary 5 ms lead still suffices.

After glide splitting, the shared nasal pass looks inside each vowel for
at least 50 ms of voiced, low-frequency energy with brighter speech on
both sides. It checks F1, estimates nasal place from F2, and measures the
two remaining vowels separately. It can mistake liquids and high vowels
for nasals. It does not resolve adjacent taps.

On the cached nine-language evaluation (1,202 held-out clips), the
baseline had 4,861 exact edits. Onset recovery alone gave 4,863 edits
and both passes gave 4,836. Only five held-out clips changed in the
onset-only comparison. Adding nasal recovery raised exact nasal matches
from 146 to 169 of 631, with 21 more nasal predictions aligned to a
non-nasal or a gap. These are reference alignments, not hand-timed
boundaries. The eight non-English manifests use eSpeak references.

## Internal closures

Even when voicing continues, a consonant can sit between two vowel
nuclei. Before classification, `_voiced_valleys` brackets local RMS dips
of at least 8 dB inside speech, leaving at least 60 ms on each side.
The normal classifier labels all three spans. A dip alone does not
determine which consonant was spoken.

`medial_recovery.py` revisits short quiet intervals inside speech. Between
two vowels, or after a nasal or fricative before a vowel, it looks for a
high-frequency attack that precedes the return of low-frequency energy.
The search uses 3 ms windows at approximately 1 ms steps. A pause alone
does not trigger an insertion. The recovered stop carries `high_rise_db`,
`hf_lead_ms`, `closure_drop_db` and the release time. The normal stop-place
profile runs on the new burst.

For long voiceless stops after a closure and before a vowel, the same pass
checks for sustained high-frequency noise after the burst. Four consecutive
10 ms windows must have at least 5 dB more power above 3.5 kHz than below.
The earliest qualifying window after the first 20 ms estimates the split.
`frication_start_ms` marks it on the stop and `frication_balance_db` on the
fricative describes the tail. This is an estimated acoustic transition,
not a claim that every affricate represents two phonemes. Word-initial
clusters and final release noise are outside this pass.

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

## Sonorant evidence

For languages with a fitted profile, the shared nasal, lateral and other
approximant scores decide the manner. The segment's `nasal_log_margin`
is the nasal log score minus the better of the two alternatives. Positive
values favor nasal murmur. This does not measure vowel nasalization.

For nasals and approximants with ordered formants, `f3_f2_gap_hz` measures
F3 minus F2. When vowels have valid measurements, `f3_drop_hz` measures
median vowel F3 in this clip minus the segment's F3. Positive values mean
lowered F3. Both are diagnostics. A low F3 can support /ɹ/ but does not
identify all rhotics. Missing measurements are omitted.

Run the [sound evaluation](../../../audio/qualityreview/eval/README.md)
to compare their separation on held-out words.

## Other modules

* `consonant_profiles.py` / `consonant_profiles.json`: Gaussian stop-place and
  sonorant-manner profiles, fitted by `audio/qualityreview/profile_calibration.py`
  on the eval development split.
* `ipa_symbols.py`: sound classes, normalization and broad matching, shared
  with the IPA evaluation.
* `place_detection.py`: place-of-articulation rules.
