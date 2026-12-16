# Barsukas API quick reference

This file documents the main JSON endpoints under `src/barsukas/routes/api/v1.py` that are useful for automation/agents.

Base prefix: `/api`.

## Version + discovery

- `GET /api/v1`
  - Returns API version and endpoint descriptions.

## Search + lemma detail

- `GET /api/v1/search?q=<query>[&pos_type=...][&difficulty=...][&limit=...][&offset=...]`
  - Search lemmas by text/definition/translations.
  - `q` is optional; an empty/omitted `q` matches all lemmas (subject to the other filters and pagination).
  - `pos_type` may be any value in `VALID_POS_TYPES`, including `phrase` for fixed
    traveler phrases (subtypes `greetings`, `traveler`). Phrase lemmas store the
    full English phrase in their lemma/concept label and behave like any other
    lemma here; they are only excluded from sentence assembly and rhyming.

- `GET /api/v1/lemmas/by-difficulty?difficulty=<level>[&pos_type=...][&missing_translation=<code>][&limit=...][&offset=...]`
  - List lemmas for one difficulty level without supplying a text query.
  - `missing_translation`: optional language code; when supplied, only returns lemmas where that translation is missing/empty.
    Each returned lemma then includes `translation_absence[code]`.
  - Lemma summaries include `lexical_gap_reason` when populated.

- `GET /api/v1/lemmas/translations?guids=<guid1,guid2,...>[&language=<code>]`
  - Fetch translations for multiple GUIDs in one call.
  - With `language=<code>`, omitted translations are described in
    `metadata.translation_absence[guid][code]`.
  - Marked translations are described in
    `metadata.translation_metadata[guid][code]`.

- `GET /api/v1/lemma/<guid>`
  - Basic lemma details.
  - Includes `lexical_gap_reason` for concepts that may not have conventional
    native lexical items in historical/classical languages.
- `POST /api/v1/lemma/<guid>` or `PATCH /api/v1/lemma/<guid>`
  - Update mutable lemma fields.
  - Body: `{"difficulty_level": <int|null>}`.

- `POST /api/v1/lemmas/add`
  - Create one or more lemmas, returning their generated GUIDs.
  - Body: `{"lemmas": [{"lemma_text": ..., "definition_text": ..., "pos_type": ..., "pos_subtype": ..., "difficulty_level": <int|null>, "sense_prominence": <string|null>, "translations": {"<code>": "..."}}]}`.
  - `lemma_text`/`definition_text`/`pos_type`/`pos_subtype` are required per entry; `difficulty_level`, `sense_prominence` and `translations` are optional. Max 100 entries.
  - `sense_prominence` is one of `very_common`, `common`, `uncommon`, `rare`; omit it or pass null to take the default (`common`). It only affects lemmas that share a spelling with others, where it weights the split of that spelling's corpus frequency.
  - GUIDs are assigned automatically from the `pos_type`/`pos_subtype` prefix. An entry whose `(lemma_text, pos_type)` already exists is returned with `status: "already_exists"` and its existing GUID, and is not modified; created entries return `status: "created"`.

- `POST /api/v1/words/exists`
  - Check which of a list of English words the database already accounts for —
    the bulk, exact-accounting counterpart to `/api/v1/search`. Makes no LLM
    call and writes nothing.
  - Body: `{"words": ["...", ...], "include_exclusions": <bool, optional, default true>}`. Max 150 entries.
  - Answers the same question `/api/v1/words/add` asks before minting, so a
    wordlist survey agrees with what the add endpoint will do. A word counts as
    existing if it appears as a lemma, a disambiguated lemma, an English
    derivative form, or an alternate spelling (`variant_forms`).
  - `include_exclusions` defaults to `true`, matching how `/v1/words/add` gates
    imports. Pass `false` to measure dictionary coverage, where a word on the
    exclusions list is genuinely absent.
  - Response `data`: `{"<word>": true|false}`, keyed by the lowercased word.
    `metadata` carries `{checked, existing, include_exclusions}`.

- `POST /api/v1/words/add`
  - Add a single English word to the database from **just the word** — the
    intelligent counterpart to `/v1/lemmas/add`. **Makes an LLM call and costs
    money.** Use `/api/v1/words/exists` to check first without paying for it.
  - Body: `{"word": "...", "model": "<model-name>"}`.
  - Queries the LLM for the word's senses, sizes how many senses to add by the
    word's corpus frequency (rarer words get fewer senses), caps closed-class
    words — anything other than noun/verb/adjective/adverb — to a single sense,
    collapses senses the LLM over-split (same POS and identical translations),
    and writes one lemma per surviving sense at difficulty `-1` with the
    lt/es/es-419/fr/zh translations the definitions call returned.
  - A word already accounted for — as a lemma, disambiguated lemma, English
    derivative form, or alternate spelling (`variant_forms`) — returns
    `status: "already_exists"` and nothing is written.
  - Optional `pos_type` (`noun`/`verb`/`adjective`/`adverb`) asks for and keeps
    only that part of speech's senses, and narrows the existence check to a
    sense of that part of speech (or an exclusion). This is how to add the verb
    "place" beside the stored noun, or the verb "found" whose text is already a
    form of "find".
  - Senses landing on a catch-all `*_other` subtype for an open-class word
    (noun/verb/adjective/adverb) are diverted to the pending-import queue for
    human review instead of being written as lemmas, and are returned in
    `pending_senses` with an empty `guid`. Closed-class words are unaffected:
    `<pos>_other` is their only subtype. A word whose every surviving sense is
    diverted returns `status: "pending_review"`.
  - The corpus rank falls back to inflected forms when the base form is absent
    from the corpora (the corpus holds `exclaimed`, not `exclaim`). Candidates
    are generated only for the POS the LLM returned. `frequency_rank_source`
    names the surface form the rank came from.
  - Response `data`: `{word, status, frequency_rank, frequency_rank_source, senses: [{guid, pos_type, pos_subtype, definition_text, sense_prominence, translations}], pending_senses: [...], dropped_senses}`.
    `status` is one of `created`, `pending_review`, `already_exists`, `no_definitions`.
    `metadata` carries `{model, created, pending}`.
  - There is no preview mode. A preview needs the LLM call, and that call is
    non-deterministic, so it cannot predict what a committing run writes. A
    request still sending `dry_run` is rejected with a 400 rather than written.

- `POST /api/v1/senses/add`
  - Add the sense an English word has in one field — "check" in chess — beside
    the headword's existing senses. `/v1/words/add` and `/v1/terms/add` both
    stop at a headword that already exists; this does not. **Makes an LLM call
    and costs money**, unless an existing sense already carries the requested
    `disambiguation` or every one of `tags`.
  - Body: `{"word": "...", "domain": "chess", "disambiguation": "chess"|null, "model": "<model-name>"}`,
    optionally `hint` (a short gloss), `difficulty_level`, `tags`,
    `abbreviation` (recorded as a variant form, e.g. `LBW`),
    `relevel_existing` and `pos_subtype` (fixes a new lemma's subtype; the
    part of speech follows and the model is asked for neither) or `pos_type`
    (fixes only the part of speech, for a headword used as both noun and verb;
    only senses of that part of speech can match), and `sense_prominence`.
  - One LLM call describes the domain sense and says whether one of the
    headword's existing senses already is it. A matched sense is tagged
    (`status: "covered"`); with `relevel_existing` it is also moved to
    `difficulty_level` and given the disambiguation if it had none
    (`status: "moved"`), and set `rare`. Otherwise one lemma is written; it
    gets the `sense_prominence` given, or by default `uncommon` below level
    1000 and `rare` from 1000 up (and for an unset level).
  - Response `data`: `{word, status, guid, disambiguation, definition_text, pos_type, pos_subtype, translations, missing_languages, low_confidence}`.
    `status` is one of `created`, `covered`, `moved`, `already_exists`.
    The model rates each translation; one under 0.85 is not stored, and comes
    back in `low_confidence` as `{lang: {translation, confidence}}` as well as
    in `missing_languages`.

- `POST /api/v1/lemma/<main_guid>/merge-synonym/<synonym_guid>`
  - Merge the synonym lemma into the main lemma. Requires the same `pos_type` and at least 3 matching non-empty translations after normalization.
  - Adds the synonym lemma text/translations as per-language `synonym` derivative forms on the main lemma (skipping languages whose translations already match), tombstones `synonym_guid`, repoints sentence/audio references, and deletes the synonym lemma row.
  - Optional body: `{"changed_by": "...", "notes": "..."}`.

- `POST /api/v1/lemma/<guid>/variants`
  - Add a variant to one lemma, as the Barsukas "Add Variant" form does. No LLM call.
  - Body: `{"variant_text": "cheque", "variant_kind": "spelling", "language_code": "en"}`; kind defaults to `spelling`, language to `en`. `gender` is refused.
  - `data.status` is `created` (with `data.forms`, grammatical form -> text) or `already_exists`.

- `GET /api/v1/lemma/<guid>/translations[?language=<code>]`
  - Translations keyed by language code.
  - With `language=<code>`, a missing translation returns an empty `data` map
    and `metadata.translation_absence[code]` with:
    - `reason`: primary reason, one of `not_populated`, `excluded`, or `lexical_gap`
    - `reason_codes`: all applicable reasons
    - `effective_difficulty_level`: per-language override if present, otherwise
      the lemma difficulty
    - `difficulty_override`: present when a language-specific override exists
    - `lexical_gap_reason`: present when the lemma has one
  - Populated translations with status markers appear in
    `metadata.translation_metadata[code]`.

- `PATCH /api/v1/lemma/<guid>/translations/<language>/metadata`
  - Mark one populated translation with optional metadata.
  - Body: `{"translation_status": <string|null>, "translation_status_note": <string|null>}`.
  - `translation_status` may be one of `conventional`, `late_construction`,
    `modern_loan`, `descriptive`, `modern_reimagining`, or `uncertain`.
  - Use `late_construction` for useful learner cues that are not ordinary
    historical/native vocabulary, such as Neo-Latin terms or modern Sanskrit
    coinages.
  - Use `modern_reimagining` when the word form is genuinely ancient but is
    being reapplied to a modern concept, so the attestation says nothing about
    the concept's age - Sanskrit `विमानम्` names a mythological flying palace,
    not an airplane.

Ancient/classical dictionary targets are grouped as `la` Latin, `sa` Sanskrit,
`grc` Ancient Greek, `ar-classical` Classical Arabic (pre-1200), and `non` Old
Norse. Expect more `late_construction`, `modern_loan`, `descriptive`, and
`modern_reimagining` cases for this group than for modern living-language
targets.

- `GET /api/v1/lemma/<guid>/wordfreq`
  - Word frequency rollups nested by `language_code -> corpus_name -> {total_frequency, best_rank}`.
  - `total_frequency` is the corpus rollup value for the lemma lexeme; `best_rank` is the best (lowest) available form rank in that corpus.

- `GET /api/v1/lemma/<guid>/forms[?language=<code>]`
  - Derivative forms for a lemma.

- `GET /api/v1/lemma/<guid>/grammar[?language=<code>]`
  - Grammar facts.

- `GET /api/v1/lemma/<guid>/pronunciations[?language=<code>]`
  - Base-form IPA/phonetic pronunciations by language.

- `GET /api/v1/lemma/<guid>/audio[?language=<code>]`
  - Audio availability by language with `has_lemma_audio`, `form_audio_count`, and `audio_files` (includes `manifest_md5` and URL pointers).
- `GET /api/v1/audio/voices[?language=<code>]`
  - Lists voice options by backend for discovery before generation.
  - Response entries include: `voice_name`, `display_voice`, `backend`, `language_code`, `gender`, `sample_url`.

- `GET /api/v1/lemma/<guid>/sentences[?language=<code>]`
  - Example sentences using the lemma.


- `GET /api/v1/tasks/<task_id>`
  - Task status/result snapshot for queued background work.

- `GET /api/v1/sentences/<id>`
  - Full sentence payload including translations and `sentence_words` rows.

## Model registry

- `GET /api/v1/models[?q=<search>]`
  - List LLM models from the benchmarks database (requires postgres backend).
  - `q`: optional substring search across codename, displayname, model_path, lmstudio_model_name.
  - Returns array of `{codename, displayname, model_path, model_type, lmstudio_model_name, launch_date, license_name}`.
  - Returns HTTP 503 if benchmarks database is not configured.

## Agent task + LLM check endpoints (GUID-based)

All LLM-invoking endpoints below require JSON body with `"model": "<model-name>"`.

- `POST /api/v1/agents/lemma/<guid>/add-missing-translations` (requires `languages`: a list of language codes; use a one-element list for a single language)
- `POST /api/v1/agents/lemma/<guid>/generate-pronunciations` (optional `lang_code`)
- `POST /api/v1/agents/lemma/<guid>/generate-forms` (optional `lang_code`)
- `POST /api/v1/agents/lemma/<guid>/generate-synonyms` (optional `lang_code`)

- `POST /api/v1/agents/lemma/<guid>/check-definition`
- `POST /api/v1/agents/lemma/<guid>/check-disambiguation`
- `POST /api/v1/agents/lemma/<guid>/check-translations`
- `POST /api/v1/agents/lemma/<guid>/check-pronunciations`
- `POST /api/llm/<agent>/generate-audio`
  - Bulk lemma audio generation (currently supports `agent=vieversys` and `agent=strazdas`).
  - Body: `{"guids": [...], "language": "bs", "voice": "...", "tts_engine": "openai", "include_variants": true, "include_forms": false, "force": false}`.

Check endpoints return:

- `data.status`: `"ok"` or `"issues_found"`
- `data.issues`: list of issues/suggestions
- `data.confidence_summary`: aggregate confidence/check metadata
- `metadata.guid`, `metadata.model`

## Metadata endpoints (for aggregate counting)

- `GET /api/v1/metadata/pos-subtypes[?pos_type=<type>]`
  - List distinct POS subtypes present in lemmas.
  - `pos_type`: optional exact POS filter (e.g. `noun`, `verb`).

- `GET /api/v1/metadata/levels/by-pos?pos_type=<type>&pos_subtype=<subtype>`
  - Return difficulty-level distribution for lemmas in one POS bucket.
  - Response `data` is a map of difficulty level string to count (uses `"null"` for unset levels).

- `GET /api/v1/metadata/words[?language=<code>][&max_difficulty=<int>][&difficulty=<int>]`

Returns per-language aggregate counts with this shape:

- `total_words`
- `words_by_subtype`
- `audio.with_audio` / `audio.without_audio`
- `derivative_forms.with_derivative_forms` / `derivative_forms.without_derivative_forms`

### Word counting rules

- Language lemma universe:
  - `en`: lemmas with non-null `lemma_text`
  - non-`en`: lemmas with non-empty `lemma_translations.translation` in that language
- "with audio": lemma-level audio rows in `audio_quality_reviews` (`guid` set, `sentence_id` null, `grammatical_form` null)
- "with derivative forms": at least one `derivative_forms` row for that lemma in that language
- `max_difficulty`: if supplied, restricts to words whose effective difficulty
  (`COALESCE(lemma_difficulty_overrides.difficulty_level, lemma.difficulty_level)` for the
  requested language) is between 1 and `max_difficulty` inclusive (excludes -1 / NULL)
- `difficulty`: if supplied, restricts to words whose effective difficulty exactly equals
  that value

- `GET /api/v1/metadata/sentences[?language=<code>][&max_difficulty=<int>]`

Returns per-language aggregate counts with this shape:

- `total_sentences`
- `sentences_by_pattern`
- `audio.with_audio` / `audio.without_audio`
- `verification.verified` / `verification.unverified`

### Sentence counting rules

- Language sentence universe: sentences with non-empty `sentence_translations.translation_text` in that language
- "with audio": at least one sentence-level row in `audio_quality_reviews` (`sentence_id` set) for the same language
- "verified": `sentences.verified` among the language sentence universe
- `max_difficulty`: if supplied, restricts to sentences whose `minimum_level` is between
  1 and `max_difficulty` inclusive (excludes NULL / unset sentences)

## Pending imports

Every pending import carries a `target_kind`: what it becomes when approved.
One of `lemma` (vocabulary, the default), `name` (proper noun), or `concept`
(encyclopedia entry). Only the lemma path makes an LLM call on approval.

- `GET /pending-imports/api/duplicates`
  - Find pending imports that are duplicates of existing lemmas (direct match or form-of-lemma match), or of an existing name or name form (`match_type: "name"`).
  - Only checks imports with `target_kind == "lemma"` where `definition == english_word` (not yet staged).
  - Each result has: pending import fields + `match_type` ("direct"/"form"), `matched_lemma_guid`, `matched_lemma_text`, `matched_pos_type`.

- `GET /pending-imports/api/list[?search=...][&pos_type=...][&pos_subtype=...][&source=...][&language=...][&target_kind=...][&page=N]`
  - List pending imports as JSON. Supports the same filters as the HTML list view.
  - Returns `{"data": [...], "metadata": {"total": N, "page": P, "total_pages": T}}`.
  - Each item: `id`, `english_word`, `definition`, `disambiguation_translation`, `disambiguation_language`, `target_kind`, `name_kind`, `concept_type`, `pos_type`, `pos_subtype`, `example_sentence`, `source`, `frequency_rank`, `notes`, `added_at`.

- `GET /pending-imports/api/words[?search=...][&pos_type=...][&pos_subtype=...][&source=...][&language=...][&target_kind=...]`
  - Every word the queue accounts for, unpaginated, in one request.
  - Returns `{"data": {"words": [...]}, "metadata": {"total": N}}`, one deduplicated sorted list.
  - Covers both `english_word` (what a row is filed under) and `queried_word` (the term asked about, when the LLM answered with a different headword). A caller testing membership skips a re-glossed word rather than re-staging it.
  - The cheap path for callers that only need the words: no pagination and no per-row synonym-candidate work, unlike `/api/list`.

- `POST /pending-imports/<id>/set-kind` (form submit, not JSON)
  - Fields: `target_kind` (required), `name_kind`, `concept_type`. Redirects to the detail page.

## Tags

Tags are free-form labels on a lemma, stored as a JSON array (`["archaic", "legal"]`).
There is no controlled vocabulary: an unrecognized tag is stored, not rejected.
Tags are normalized to lowercase and deduplicated, so `Legal` and `legal` cannot
both accumulate on one lemma.

Corpus ingestion applies tags in bulk with no human in the loop, so these
endpoints exist to review the result afterwards. Removal is a **hard delete** —
the tag is gone from the array, not flagged — but every mutation is written to
the operation log (`operation_type: "lemma_tags"`) with the old and new arrays,
so the removal stays auditable.

- `GET /api/v1/tags`
  - List every tag in use with the number of lemmas carrying it.
  - Returns `{"data": [{"tag": "legal", "lemma_count": 42}], "metadata": {"total": N}}`.

- `GET /api/v1/tags/<tag>`
  - List the lemmas carrying one tag — the review sweep after a bulk corpus run.
  - Each item: `guid`, `lemma_text`, `definition`, `pos_type`, `tags`.

- `GET /api/v1/lemma/<guid>/tags`
  - Return one lemma's tags: `{"data": {"guid": ..., "tags": [...]}}`.

- `POST /api/v1/lemma/<guid>/tags`
  - Add tags, keeping any already present. Body: `{"tags": ["legal"]}`.
  - Adding a tag the lemma already carries is a no-op and is not logged.
  - `metadata.added` lists the tags that were actually new.

- `DELETE /api/v1/lemma/<guid>/tags`
  - Hard-delete tags. Body: `{"tags": ["legal"]}`.
  - Removing a tag the lemma does not carry is a no-op and is not logged.
  - `metadata.removed` lists the tags that were actually removed.
  - Removing a lemma's last tag sets the column to NULL rather than `[]`.

## Response conventions

- Success: `{"data": ... , "metadata": ...}` (metadata optional)
- Error: `{"error": "..."}` with HTTP error status

## Notes for agent authors

- Prefer `/api/v1` and `/api/v1/metadata/words` for machine-friendly summaries.
- Use `language=<code>` to avoid downloading unnecessary multi-language payloads.
