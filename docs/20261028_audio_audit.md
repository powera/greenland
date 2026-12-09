# Audio requirements audit — 2026-10-28

Status: code inspection complete; proposals await review. Only this document was edited. No database queries, generation, remote requests, builds, or content changes were performed. This is an inventory of implemented paths and gaps, not a measurement of production coverage or CDN availability.

## Main finding

“Audio for everything” spans three different requirements: recorded vocabulary/form pronunciation, full utterances for activities that currently have no playback path, and connected spoken content. Generating more lemma audio addresses only the first. Swift also deliberately treats non-Lithuanian sentence audio differently from Lithuanian and from React.

## Requirements matrix

| Content / consumer | Current code behavior | Audio requirement / gap | Kind of gap |
| --- | --- | --- | --- |
| Base vocabulary: flashcards, listening, spelling, typing, choice, dictionary, vocabulary list | Swift activities call `playWirewordAudio`; React uses its audio manager. Wireword carries voice-to-MD5 maps. | Exact spoken target, language variety, voice, accepted asset and manifest reference. Prioritize activities where sound is the question. Actual missing recordings unmeasured. | Recording, review, publication, export |
| Gender variants | Greenland has stable gender/form slots; exporter emits per-variant audio. Swift chooses variant words and only borrows base audio for identical text. | Audit each distinct spoken variant; do not count the base lemma as sufficient. | Recording / export coverage |
| Inflected forms | Greenland exports grammatical-form audio; React conjugation explicitly plays the correct form. Swift conjugation view has no playback references. | Record forms actually consumed by activities; separately decide whether Swift conjugation should play them. | Recording plus platform playback |
| Stored sentence completion | Sentence exporter attaches audio by translated text; Swift `sentenceAudioWord` requires a nonempty recorded-audio map. Mode plays whole sentence after an answer. | Whole-sentence playback; missing hashes currently prevent this route even when system speech is available. | Recording/export and playback gate |
| Other stored sentence words | Swift prefers system speech for sentence words in every language except Lithuanian; words prefer recordings with system fallback. | Decide where reviewed recordings should override synthesized speech; blanket sentence generation may not be heard by Swift. | Product/playback policy |
| Pattern sentences, authored pronoun drills, declension quizzes, grammar phrase / sentence builder, Block World | Inspected Swift runners/models contain no audio playback integration. Pronoun runner explicitly says authored grammar needs no audio. | Decide reveal/replay behavior and full correct-utterance text. Recording words alone will not make these activities speak. | Playback and utterance contract |
| Numbers / emoji count | Swift plays the answer's vocabulary `Word` on success. Number questions draw from number catalog; arithmetic is a visual expression. | Current requirement is answer-number pronunciation. Spoken operands, equation, counting phrase, or question are new requirements. | Scope/design, then playback |
| Listen and repeat | Dedicated Swift activity; speaking mode filters to non-sentence words with recorded-word eligibility. | Reliable recorded model pronunciation; decide separately whether to expand to sentences/turns. | Recording / eligibility and future scope |
| Conversations | Greenland already exports ordered conversation sentence entries with per-turn audio maps and a manifest auxiliary entry. No conversation/narrative consumer found in searched Swift/React source. | Speaker identity, per-turn playback, whole-dialogue sequence, pauses, replay, transcript reveal and quality review need a consumer contract. | Consumer/playback plus content design |
| Narratives | No dedicated narrative learning consumer found in searched Swift/React source. Existing `verbalator` narrative analysis is unrelated. | Passage/segment identity, sequencing, transcript alignment, replay and comprehension interaction. | Content model/export/playback design |
| Regional varieties | Manifest can override audio language code; Greenland distinguishes storage/presentation dialects. | Require the selected variety's pronunciation and check manifest language routing; textual similarity alone is not audio equivalence. | Recording / configuration |

## Evidence and implementation details

Paths below are repository-relative unless prefixed with `trakaido/` (sibling repository `/Users/powera/repo/trakaido`).

- `trakaido/SwiftApp/Trakaido/Managers/AudioManager.swift:116`: primary playback, system-speech preference/fallback, cached-only behavior and one-second timeout skip. `:164` checks language system-speech support. `Models/SupportedLanguage.swift:143` enables system speech for every target except Lithuanian. A playable UI is therefore not proof of recorded coverage.
- `trakaido/SwiftApp/Trakaido/Services/AudioService.swift:25`: recording URLs require voice and MD5, built from audio prefix and audio-language code; download validates status/MIME/nonempty payload and honors network restrictions. CDN existence was not verified.
- `trakaido/react/Managers/audioManager.ts:178`: missing audio maps return without playback; React does not share Swift's system-speech fallback. `Activities/ConjugationReviewActivity.tsx:186` plays the correct form; `SentenceCompletionActivity.tsx:130` passes the whole sentence.
- `trakaido/SwiftApp/Trakaido/Models/Word.swift:415`: variant audio only reuses same-text base; `:425` form audio handling; `:439` recorded-only gender eligibility; `:498` answer-specific audio word.
- `src/audiotools/lemma_audio.py:29`: target enumeration already supports base, derivative forms and gender slots, with exact-text reuse keyed by language/voice. `src/storage/variant_audio.py:20` defines stable slots. `src/exports/wireword/gendered_forms.py:82` reuses same-text recordings and emits variant/form audio.
- `src/exports/wireword/export_wireword.py:579`: bulk path includes production audio except `needs_replacement`, optionally staging. `src/storage/release/lemma_audio.py:34` publishes only `approved` / `approved_with_issues` to release files. These policies differ: audit direct-DB export acceptance separately from release export.
- `src/exports/wireword/export_wireword_sentences.py:229` and `export_wireword_conversations.py:169`: audio keyed by exact translated text and language, selected per voice. This permits shared recordings but supplies no conversation speaker casting. Text corrections must preserve/invalidate the correct association.
- `trakaido/SwiftApp/Trakaido/Utilities/SentenceCompletionGenerator.swift:100`: returns nil without recorded sentence audio; `Views/Modes/SentenceCompletionModeView.swift:256` plays only that optional word.
- `trakaido/SwiftApp/Trakaido/Views/Activities/{PatternSentenceActivityView,PronounQuizRunnerView,DeclensionQuizRunnerView,GrammarPhraseQuizRunnerView,BlockWorldRunnerView,ConjugationActivityView}.swift`: no direct playback integration found. `PronounQuizRunnerView.swift:107` explicitly excludes audio/download needs.
- `trakaido/SwiftApp/Trakaido/ViewModels/Activity/NumberQuizViewModel.swift:51` and `EmojiCountViewModel.swift:57`: answer-word playback. `Views/Modes/SpeakingPracticeModeView.swift:43` excludes sentences.
- `src/exports/wireword/generate_manifest.py:338`: conversations emitted as auxiliary file. Swift manifest model includes sentence files but no dedicated conversation field; source-wide conversation/narrative search found no learning consumer.
- `src/barsukas/routes/audio.py:1230`: queued sentence audio generation exists; lemma generation/review/acceptance also exists. `src/reports/stale_audio.py` checks stale lemma audio, explicitly not sentences. Its comparison is the base translation, so do not assume it correctly classifies every derivative/gender slot without further inspection.

## Recommended order (proposed, no implementation)

1. Approve a per-activity playback specification: required vs optional sound, prompt vs reveal, exact utterance, recorded vs system speech, repeat, variety and offline expectations. Make the silent grammar/Block World activities explicit decisions.
2. Build the readiness inventory around required `(content identity, exact text, audio language/variety, voice policy)` targets. Report separately: no text/form, no recording, pending review/rejected/stale, not published, missing export hash, missing consumer, and inaccessible asset. Avoid one “has audio” percentage.
3. Prioritize recordings for audio-dependent questions and listen-and-repeat, especially Lithuanian where no system fallback exists; then distinct variants/forms used by actual activities.
4. Resolve sentence playback policy and the completion recorded-map gate before spending on broad sentence audio. Define generated-pattern utterances independently: finite approved utterance sets, runtime speech, or deliberate silence are distinct options.
5. Define conversation/narrative turn/segment identity, speaker roles and playback sequence with the design task. Existing per-turn sentence export is useful groundwork, not a complete connected-audio experience.
6. After review, perform a read-only data audit against actual selected release scope and approved requirements; only then size generation batches. Include review status, expected-text freshness, export references, platform and variety. No counts in this document claim present production completeness.
