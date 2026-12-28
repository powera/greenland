# src/quality

LLM review of data that is already in the database: is a word at the right
level, in the right category, with the right sense.  `src/words/` keeps the
shared word tooling these build on (`words.level_naming`, the add paths);
`src/reports/` keeps the rule-based, LLM-free reports.

Run each with `PYTHONPATH=src python src/quality/<name>.py --help`.  Prompts
live in `prompts/quality/<name>/`.

- `level_placement.py` — LLM placement of a word into a level, from every
  level title plus a shortlist from the rule and corpus-lean rankers.  Also
  the placement step jonvabalis runs on new head words.  Writes nothing.
- `level_outliers.py` — LLM review of one level for words to remove or fix
  (wrong sense, off topic, obscure).  Prints only; writes nothing.
- `subtype_review.py` — LLM review of the senses filed under each POS subtype,
  against that POS's full subtype list.  Writes a TSV with an `apply` column
  pre-filled `yes` on clear moves into a named subtype (never on moves into
  `<pos>_other`); edit the column, then `--apply` the file.  Applying renumbers
  each moved lemma's GUID and tombstones the old one; pass `--backup` to take
  a `.backup` of the database first.
- `rule_checks.py` — pattern checks with no LLM: articles and placeholders in
  translations, wrong characters, definitions worded for another part of
  speech, contradictory facts, stored forms the rules disagree with.  Prints
  counts, and `--output` lists every hit; writes nothing to the database.  Each
  hit is a place to look, not a proven error.  Add new rules to `CHECKS`.
- `release_review.py` — cuts the word data into shards for reviewers to check,
  scores them, and merges their findings into a TSV of fixes.  Makes no LLM
  calls and writes nothing to the database.  Procedure below.

## Sharded data review

Checks definitions, translations, grammar facts and forms for accuracy.

**Pronunciation is out of scope.**  About a third of the words in levels 1-30
had an IPA or respelling error, so pronunciation needs regenerating rather than
reviewing row by row.  The shards leave it out.

1. **Rule checks first.**  `rule_checks.py` is free and covers the whole
   database; fix or dismiss its hits before cutting shards.  A form-generator
   bug outranks any single wrong word, because one code fix corrects many words
   and the release files do not show regenerated forms.
2. **`release_review.py build DIR --min-level N --max-level M`** cuts shards
   from the current database, one language each (`es` with `es-419`).  `DIR-key`
   holds the planted errors: never point a reviewer at it.
3. **First pass:** one reviewer per file in `DIR/shards`, told its shard name,
   its language, and to follow `DIR/INSTRUCTIONS.md`.
4. **`release_review.py second-opinion DIR`** stops if any shard was not fully
   reviewed, reports how many planted errors were caught, and mixes false
   findings in with the real ones.
5. **Second pass:** a fresh reviewer per file in `DIR/second`, following
   `DIR/SECOND_OPINION.md`.
6. **`release_review.py merge DIR --output release_review/NAME`** writes
   `NAME_findings.tsv` and `NAME_fixes.tsv`.  Fixes both reviewers worded the
   same way are marked `yes`; the rest need a decision.  Confirmed problems in
   generated forms appear only in the findings, since the fix is in the code or
   a fact.
7. **Apply** with `src/scripts/apply_review_fixes.py`: dry-run, then
   `--execute` with every file in one call, so there is one backup.
8. **Refill** what a new translation cleared: `lape2.py populate` for facts,
   vilkas for forms.  Then export.

Fix English definitions before reviewing translations where possible: one bad
definition causes findings in every language.  Levels 1-30 in six languages took
20 shards and about 2.9M tokens.
