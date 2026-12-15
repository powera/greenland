# Audio TODO

Working list, December 2026. Audio generation and evaluation is a top
priority. The main blocker so far has been that neither a person nor an AI
agent could judge audio quality efficiently, so evaluation (section 2) and
the pronunciation data it needs (section 3) come before more generation.

Related: `docs/20261028_audio_audit.md` (per-activity playback gaps),
`docs/20261101_lt_audio_coverage.md` (Lithuanian coverage baseline),
`src/audiotools/README.md`, `src/audioshoe/README.md`, and the `audio/`
submodule (`qualityreview/`).

## 1. Realtime TTS: choose the replacement voice

The code already uses `gpt-realtime-2.1-mini` (session-framed prompts in
`prompts/audio/realtime/`, 128k MP3, 100 ms silence trim). The legacy
`gpt-4o-mini-tts` model shuts down on January 6, 2027. Existing files are
unaffected; only new generation has to use Realtime voices.

- [ ] Choose a replacement for Rūta (nova is not on Realtime; coral, the
      current default, was not liked). Compare candidates on the golden set
      once the harness exists.
- [ ] Decide whether existing audio stays as it is or is regenerated in the
      new voice, per language. Not required by the shutdown.

## 2. Evaluation harness (the foundation)

The goal is a report that compares engines and voices, so nobody has to
listen to every file.

- [ ] **Golden set.** The reference data exists: most of the served es, fr,
      lt and zh audio in S3 is good. But there is no delimited set, and earlier
      tests may have used one on another machine. Pick a fixed sample (a few
      hundred clips across languages and voices, weighted to hard cases), and
      commit a small manifest of it (GUID or sentence id, language, voice,
      MD5, and a verdict: good, or what is wrong). Add the known-bad clips
      too, so every scorer is measured on both kinds. Then any machine can
      fetch the same clips from S3 and reproduce a score.
- [ ] **ASR round trip.** Transcribe each clip (Whisper; the drivers already
      exist in `src/audioshoe/driver.py`) and compare the result with the
      expected text. This is cheap and catches wrong or missing words, not
      stress. Check Whisper's Lithuanian accuracy on golden clips first.
- [ ] **Phoneme check against IPA.** Run a phoneme recognizer (e.g. a
      wav2vec2 phoneme model) and compare its output with the expected
      pronunciation. This is the only automatic signal that can catch stress
      errors. It is blocked on pronunciation data (section 3): as of December
      2026, only English forms have IPA in the database, and no Lithuanian
      text has stress marks.
- [ ] **LLM audio judge.** `src/audiotools/audio_checker.py` uses
      `gpt-4o-mini-audio-preview`. Add a second judge (Gemini audio input)
      and measure each judge against your golden-set verdicts before trusting
      either.
- [ ] **Acoustic checks.** Clipping, leading/trailing silence, a click after
      the trailing silence (deferred from the Realtime work), loudness, and
      duration outliers relative to text length.
- [ ] **Scorecard.** One run produces a table per language, engine and voice
      with each signal's pass rate. Store the scores per audio file so that
      review can be prioritized by them.
- [ ] **Barsukas page** for the scorecard and the per-file signals, in line
      with the "everything on Barsukas" principle.

## 3. Pronunciation data

Both the stress check (section 2) and pronunciation-controlled generation
(section 4) need to know the correct pronunciation. Today the database has
IPA only for English forms (about 16k), and nothing for es, fr, lt or zh.

- [ ] **Lithuanian accent marks.** Store the accented spelling (obuolỹs,
      with acute, grave or tilde on the stressed syllable) beside each
      Lithuanian translation. This is the form Lithuanian dictionaries use,
      and stress position and IPA can be derived from it. Possible sources,
      best first:
  - Wiktionary, whose Lithuanian headwords are written with accent marks
    (`src/clients/wiktionary` and `langtools/lt/wiktionary.py` already parse
    Lithuanian entries; check whether the accents survive parsing);
  - an automatic Lithuanian accentuation tool (VDU's Kirčiuoklis is the
    best-known);
  - LLM generation, trusted only where it agrees with one of the above.
- [ ] **Expand papuga's IPA beyond English** to the other tier-1 languages,
      starting with Lithuanian (derived from the accented spelling, not
      guessed). Chinese needs tones (pinyin with tone marks may be enough).
- [ ] **Store pronunciation per form**, since stress in Lithuanian moves
      between inflected forms.

## 4. Generation paths to compare

Score each one with the harness before adopting it.

- [ ] **Remote TTS.** OpenAI Realtime, Azure, Google, Polly and Gemini clients
      already exist in `src/clients/audio/`. Check which have Lithuanian voices
      and compare them per tier-1 language.
- [ ] **Pronunciation hints for Realtime.** OpenAI does not take SSML (see
      below), but the session prompt can carry the accented spelling ("Next
      word: obuolỹs"). Test whether that fixes stress.
- [ ] **SSML for Azure and Google.** SSML (Speech Synthesis Markup Language)
      is a small XML format several TTS services accept;
      `<phoneme alphabet="ipa" ph="...">word</phoneme>` forces a given
      pronunciation. It is generated mechanically from text plus IPA, so it
      is only as good as the IPA from section 3. Worth testing only if one of
      these services has a good Lithuanian voice (Azure lists lt-LT voices;
      verify Google's and whether either honors IPA for Lithuanian).
- [ ] **Local models.** Qwen3-TTS (CJK and FIGS, not Lithuanian), Piper and
      Coqui. Pick one local default per language for free bulk generation, or
      as a fallback.
- [ ] **eSpeak with IPA input** (`--use-ipa`). Low naturalness, but useful as
      a pronunciation reference and to check the IPA itself.
- [ ] **Voice cloning** (Qwen3, Coqui) from a reviewed reference recording,
      for consistent voices across engines.

## 5. Signal processing

- [ ] Loudness normalization to one target across voices and engines (none
      found in the code today).
- [ ] Detect and remove the trailing click that defeats the -50 dBFS trim.
- [ ] One output format, sample rate and bitrate for every engine.
- [ ] Decide what to do with the `audio/qualityreview` phonetic segmenter:
      promote it into the harness if it scores well against the golden set,
      or leave it as research.

### Phonetic segmenter: most common remaining errors

Measured December 14, 2026 with `qualityreview/ipa_eval.py` on the
`qualityreview/eval/` set (3,470 clips; de, fr, it, lt, nl, pt, sv). Every
reference is still eSpeak's estimate; no `reference_ipa` has been written yet.
Broad accuracy per sound is 32-47% by language, consonants 26-38%.
Development and held-out words score alike except German (39% vs 32%).
Counts below are broad errors, so near-miss vowels (e/ɛ) and any rhotic for
any rhotic are not counted.

1. **Dropped consonants** (2,513): sonorants n 345, r 271, l 269, m 141;
   stops t 205, p 176, b 123, d 114, k 111. These are probably absorbed into
   a neighbouring vowel rather than segmented on their own.
2. **Inserted sounds** (2,501), mostly inside the word (1,690) rather than at
   its edges (811): j 203, h 174, r 138, l 129, ʁ 111 (most of the ʁ were h
   before French and Portuguese h was mapped to ʁ), plus vowels. Probably
   vowel transitions split into separate segments.
3. **Wrong place, right manner**: stops k→t 102, t→k 84, k→p 65, p→k 35;
   nasals m→n 109, n→ŋ 42, n→m 39. *Stops improved December 14*: a
   burst-band profile (`qualityreview/consonant_profiles.json`) moved
   held-out stop place from 79% to 84%. Nasal place is unchanged: murmur
   F2/F3 and vowel transitions did not separate m/n/ŋ consistently.
4. **Vowel height**: e→i 125, o→u 106, the commonest of 2,282 vowel
   substitutions that fall outside the broad classes.
5. **Sonorant manner**: l→n 56, l→w 36, n→ɹ 36. *Improved December 14*: a
   nasal/lateral/other profile moved held-out /l/ from 5% to 13% and
   nasals from 33% to 39%. Still weak.
6. **Fricative voicing**: s→z 70, ʃ→ʒ 36. *Improved December 14*: voicing
   read from the middle of the fricative, 89% to 92% held out.
7. **v is never detected** (v→n 79, v→j 47). Deferred.
8. **Voiced stops** improved but remain weak. Only 26-41% are found as stops,
   up from 19-30%; about a quarter of those found are written D (place not
   measured).

Writing `reference_ipa`, starting with Lithuanian, should come before tuning
against these numbers, since part of each count is eSpeak error.

Next: **segmentation** (items 1 and 2). Dropped and inserted sounds are now
the largest error groups, and the labelling fixes above can only help
segments that exist. Refit the consonant profiles
(`python -m qualityreview.profile_calibration`) after any segmentation
change, since they were fitted on today's segment boundaries.

Segmentation, December 14 (Spanish added to the eval set, 300 words):

- Done: word-initial consonants lost before the first vowel are recovered
  from 1 ms onset timing (a click leading the voicing, or murmur before it).
  Dropped initial consonants 23% to 17% held out, in every language;
  Spanish broad accuracy 38% to 42% (mostly from Spanish joining the
  measured languages). Recovered voiced onsets are often the wrong sound
  (b written n, r written l): presence is reliable, identity is not.
- Tried and rejected: relaxing the English initial-release recovery for
  other languages; relabelling trailing QUIET or VOWEL/VOWEL splits as
  sonorants (about 50% precision); dropping short approximants (real ones
  are as short). Word-internal and word-final sonorants (n, l, r) are still
  the main drops.

## 6. Review workflow

Manual review of about 10k files has not been justified without a working
system, so review status (`pending_review` is what is served; `approved` is a
small hand-picked subset) currently says little about quality.

- [ ] Once the harness works, let its scores set a provisional status, and
      limit manual review to the files it flags, using the rapid-review page.
- [ ] Reuse recordings across identical text. The current helper only reuses
      within one GUID, language and voice; the November audit found 62 Lithuanian
      entries whose exact text was already recorded elsewhere.
- [ ] Extend `src/reports/stale_audio.py` to sentences and to form/gender
      slots.

## 7. Coverage

Re-measure first; the November 1 baseline predates later repairs.

- [ ] Lithuanian levels 1-30 base vocabulary (377 gaps at the baseline).
- [ ] Gender variants whose text differs from the base (49 in Lithuanian
      levels 1-30); the schema supports them, but none are generated.
- [ ] Inflected forms that activities actually play (React conjugation
      review). The schema supports them, but none are generated.
- [ ] Sentence audio, after deciding playback policy (see the audit's
      per-activity specification; Swift uses system speech outside Lithuanian).
- [ ] Other tier-1 languages, once the harness has picked an engine per
      language.

## 8. Structure and cleanup

- [ ] Build new production tooling in `src/audiotools`. The `audio/`
      submodule is on its way out of this repo (parts may be reused
      elsewhere), so overlap with it is acceptable and needs no cleanup.
- [ ] The release round trip publishes only `approved` audio, so it drops
      most of the served audio. Either publish served audio or document the
      gap where it bites (bootstrap).
- [ ] The Barsukas launcher covers vieversys and strazdas; the harness and
      the engine comparisons need launchers too.
