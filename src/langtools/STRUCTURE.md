# Langtools Architecture

This document defines the cleanup target for `src/langtools`.

## 1) Organizing principle

Langtools should operate as a **language-plugin system**:

- Shared dispatch functions live at `src/langtools/*.py`.
- Language implementations live in `src/langtools/<lang>/`.
- Top-level dispatchers dynamically import language modules based on the
  requested language code.

## 2) Directory contract

### Per-language directories

Every supported language should have a dedicated folder:

- `src/langtools/<lang>/`

That folder may expose any subset of the standard capabilities. Missing
capabilities are valid and expected for some languages.

### Top-level dispatcher modules

Top-level modules in `src/langtools/` provide stable call points for the rest of
Greenland. Dispatcher functions should:

1. accept `language` as the first argument,
2. resolve the implementation module using dynamic import, and
3. call the language-specific function when present.

## 3) Capability model

Not every language should be forced to implement every function.

Use a **capability-based** model:

- If a language implements a capability, expose it via the expected module/file.
- If not implemented, fail clearly (or return an explicit “not supported” result,
  depending on caller contract).
- Avoid stubs that silently do nothing.

## 4) Core function surface (target ~8 functions)

The practical shared API should stay focused around a small set of key
capabilities. Current target categories:

1. **Collation key** (`collation` dispatcher; covers Latin, Cyrillic, Brahmic,
   and Thai; CJK uses script-specific helpers in `langtools/<lang>/`; all
   produced keys are plain ASCII)
2. **Alphabet letters** (`letters` dispatcher + per-language `letters.py` exposing
   `LETTERS_UPPER: List[str]`; used by dictionary-view letter bars)
3. **Grammatical words** (language-aware grammatical-word classification)
4. **Verb conjugation** (deterministic or assisted)
5. **General grammatical forms** (noun/adjective/etc form generation)
6. **Prompt direction notes** (`directions`)
7. **Tokenization and lemma matching** (`tokenizer` dispatcher + per-language
   `tokenizer.py` hooks: `tokenize`, `split_contractions`, `candidate_lemmas`).
   Callers matching sentence tokens against stored lemmas should use
   `lemma_lookup_keys(language, token)` / `surface_matches_lemma(language,
   surface, lemma)` rather than exact string comparison; inflected forms rarely
   equal the stored lemma in `lt`, the Romance languages, `de`, `nl` or `sv`.
   Implemented for the tier 1/2 languages (`lt`, `zh`, `fr`, `es`, `de`, `it`,
   `nl`, `pt`, `sv`); other languages get whitespace tokenization and exact
   matching only.
8. **Script/romanization helpers** (CJK-focused converters/readings)
9. **LLM form-query integration** (registry-based form slots + query adapters)
10. **Spelling to IPA** (`word_to_ipa` dispatcher + per-language `ipa_rules.py`
    exposing `text_to_ipa(text, language)`).  Implemented for `es` and `pt` (and
    their dialects), `fr`, `it`, `ko`, `lt` and `tr`.  It returns `None` for text it cannot read and
    lists what the spelling leaves open in `IpaResult.uncertain`; Lithuanian
    stress is always open unless the input carries accent marks.  English has
    no rules on purpose, and Chinese uses `zh/pinyin_helper.py`.

The exact function names can evolve, but architecture should keep this surface
small and explicit.

## 5) Core-language focus for cleanup

This cleanup pass tracks completeness only for:

- **CJK**: `zh`, `ja`, `ko`
- **FIGS + additional core**: `fr`, `it`, `de`, `es`, `pt`, `nl`, `sv`, `lt`

Do not treat missing features in other languages as blockers for this phase.

## 6) Migration guidance

When refactoring existing code toward this architecture:

1. Move language logic into `src/langtools/<lang>/...` if still top-level.
2. Keep top-level functions as lightweight dispatchers.
3. Prefer explicit capability checks over implicit fallbacks.
4. Keep shared logic generic; keep language exceptions local to the language
   folder.
5. Update `LANGUAGE_STATUS.md` whenever core-language capability status changes.
6. Cross-language script-family data (alphabets, position-code remap tables
   shared by multiple languages of the same script) lives under
   `src/langtools/family/<script>/`. Single-language data still lives under
   `src/langtools/<lang>/`. See `family/cyrillic/` and `family/brahmic/` for
   the current examples; single-language script data such as Thai collation
   lives in its language folder (`th/collation.py`).


## 7) File-format standardization

For the concrete per-language filename/entrypoint contract required by
conditional imports, see `LANGUAGE_MODULE_FORMAT.md`.
