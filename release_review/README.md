# release_review

Reviewed data fixes for levels 1-499, as input to `src/scripts/apply_review_fixes.py`.
The review procedure is in `src/quality/README.md`.

Applied, in this order:

1. `fixes_pilot.tsv`, `fixes_L1_30.tsv`, `fixes_forms.tsv`, `fixes_rule_checks.tsv`
2. `L100_199_final.tsv`
3. `L200_299_final.tsv`, `L300_399_final.tsv`, `place_names_L200_399.tsv` (place names
   have no plural), then `L200_399_followup.tsv` (number facts of uncountable nouns)
4. `L400_499_final.tsv`
5. `form_sync_rule_fixes.tsv` (stored forms the corrected rules build differently)

Not applied: `duplicates_*.tsv` list pairs to review for
`src/scripts/merge_duplicate_lemmas.py`; mark `apply` before running it.
