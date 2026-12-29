# scripts (src)

One-off administrative and maintenance scripts for data cleanup, migration,
and validation. Run with:

```bash
PYTHONPATH=src python src/scripts/<script>.py --help
```

- `check_duplicates.py` — classify word collisions in release data
- `find_duplicates.py` — find partial duplicates across non-English
  translations
- `accept_approved_sentence_audio.py` — promote staged sentence audio to
  production S3
- `backfill_derivative_form_tokens.py` — fix missing `word_token_id` links on
  derivative forms
- `update_prominence.py` — set `sense_prominence` from Trakaido difficulty
  levels
- `trace_sentence_pipeline.py` — run one sentence through all four
  translate-and-decompose phases, printing every LLM result, lemma link, and
  database write, plus estimated vs. actual output tokens per phase. Makes
  real LLM calls; use `--dry-run` to skip persistence and
  `GREENLAND_DISABLE_LLM=1` to block the calls entirely

For repo-level checks and deployment helpers, see the top-level `scripts/`
directory instead. Dated one-off migrations, including the historical staging
audio path migration, live in root-level `migrations/`.

## Applying reviewed fixes

- `apply_review_fixes.py`: apply a reviewed TSV of definition, translation,
  grammar-fact and form fixes. Shows every change and rolls back unless
  `--execute` is given, which backs up the database first. Rows whose data has
  changed since the review are skipped, so a file can be rerun safely.
- `merge_duplicate_lemmas.py`: fold duplicate lemmas together from a reviewed TSV
  of `keep_guid` / `remove_guid` pairs. Prints each pair side by side unless
  `--execute` is given, which backs up once and merges the rows marked `yes`
  through a running Barsukas.

## Vocabulary maintenance

These commands were moved from `wordfreq/tools/`. Use
`GREENLAND_TEST_MODE=1 PYTHONPATH=src python src/scripts/<name>.py --help`
to inspect their arguments. For deliberate local writes without LLM calls,
use `GREENLAND_DISABLE_LLM=1` and back up the database before risky changes.

- `apply_country_overrides.py`: preview, apply, inspect or clear country priorities.
- `apply_family_relation_overrides.py`: preview, apply, inspect or clear kinship exclusions.
- `manage_difficulty_overrides.py`: manage individual overrides and CSV import/export.
- `import_ancient_translations.py`: import ancient translations from release files.
- `level_corpus_profile.py`: report the corpus mix of each Trakaido level (read-only).
- `coverage_stats.py`: pipeline progress report — one matrix of what fraction of
  curated lemmas have translations, definitions, grammar facts, IPA and audio, by
  language, using each filling agent's rules.  Bulk queries, seconds, read-only;
  use it instead of the agents' own `--coverage` modes.
