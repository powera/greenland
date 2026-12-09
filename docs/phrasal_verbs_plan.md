# Phrasal verbs: plan

Status: proposal, December 2026.  Nothing here has been built.

## The gap

Phrasal verbs are missing from the database.  A check on 2026-12-04 found 0
of 36 common phrasal verbs (give up, find out, pick up, turn on, put on, take
off, carry out, figure out, throw out, ...) as a lemma, idiom, phrase,
derivative form, variant or pending import.  The only multi-word verb lemmas
are 21 scattered entries ("fly a kite", "ride a bicycle", "silt up", "let
go"), so "ride a bicycle" is a lemma and "give up" is not.

This was an omission, not a decision.  The August 2026 multi-word batch
(`data/multiword_lemmas.py`) left phrasal verbs out because that list was nouns
only.  "according to" exists as a lemma only because it was odd enough to be
added by hand.  The CEFR source (`data/cefr/cefr_wordlist.json`) lists almost
no phrasal verbs, so there is no ready-made list.  How many are worth adding
is not known yet.  The first batches will show it.

They matter for Trakaido in particular.  Many map to a single verb in the target
languages (give up → pasiduoti / abandonner, turn on → įjungti / allumer), so
each is a natural flashcard, and without the English lemma the target word may
never be taught.

## Scope

**In scope.** Two-word (give up, turn on) and three-word (put up with, look
forward to, run out of) phrasal verbs whose meaning a learner has to learn as a
unit:

* not predictable from the parts: give up, find out, figure out, make up, work
  out, carry out, point out, look after;
* or predictable but with its own translation: turn on, put on, take off
  (clothes), throw out, sit down, stand up.

**One lemma per sense**, as everywhere else: "work out" (exercise) and "work
out" (solve) are two lemmas.

**Out of scope.**

* Grammar, not vocabulary: keep + -ing ("keep going" is covered by
  *continue*).
* Idioms with figurative content (break the ice), which belong in `idioms`.
* Multi-word nouns from phrasal verbs (breakdown, takeoff, setup, workout).
  These are mostly solid single words and go through the ordinary paths.

## Lemma or variant: the translation test

A phrasal verb that means the same as an existing single verb is a **variant**
of that verb, not a new lemma.  The test is whether it translates the same:

* **wake up** → variant of *wake*.  Both are lt *pabusti*, fr *se réveiller*,
  es *despertar(se)*.
* **sit down** → its own lemma.  *sit* (be seated) is lt *sėdėti*; *sit down*
  (the change of state) is lt *atsisėsti*, es *sentarse*.  **stand up** likewise:
  *stand* is lt *stovėti* and es *estar de pie*, but *stand up* is lt
  *atsistoti* and es *ponerse de pie*.

Lithuanian often marks the difference with a verbal prefix (sėdėti / atsisėsti,
stovėti / atsistoti, valgyti / suvalgyti), so many "same meaning" pairs fail
the test.  Each entry is checked against the head verb's stored translations
before it is classed.

A problem this check exposed, to fix separately: *sit*'s stored translations
mix the two senses.  lt *sėdėti* is "be seated", but fr *s'asseoir* and es
*sentarse* are "sit down".

## Phases

### 1. Stop mechanical English forms for multi-word verbs

Multi-word lemmas are meant to get no mechanical English forms.  The noun
builder already declines them (`langtools.en.inflection`, rule 1), but the
verb path does not.  On 2026-11-18, lape2 stored the LLM principal parts for
the existing multi-word verbs, and the mechanical builder then derived the
rest from the whole string: "send offs", "send offing", "let goes", "let
going".  The LLM past forms ("sent off") are correct.

* Done (commit e4ddac6e): `langtools.mechanical_forms` now declines every
  multi-word English lemma text, for all parts of speech and their variants.
* Remaining: delete the forms generated before the guard (the verb forms
  above and about 1,200 multi-word possessives), as a one-off database fix.
  Until then, the release export keeps them, because they are no longer
  derivable.  The cleanup is not committed.
* Proper head-inflection rules (gives up, giving up) are deferred.  They are a
  lot of rules for little benefit.

### 2. The import script

`scripts/wordlists/import_phrasal_verbs_level_NNN.py`, alongside the other add
scripts, using `wordlist_import_helper.run_term_import`.

* Each `TermEntry` carries the headword, POS `verb`, subtype and definition.
  This is the add-term path, not `add_word`: sense discovery tends to replace a
  queried verb with a synonym (the add_word divergent-term problem), and it
  would not reliably keep "give up" as the headword.
* Entries that pass the translation test as variants (wake up) are listed
  separately and recorded as variants on the head verb, not imported as
  lemmas.
* Test with single entries first, then a first batch of about 40–150 senses.
* The script is committed in its dry-run state, like the others, with a
  docstring recording where the list came from.

### 3. Frequency

Rebuild the corpora with `--phrases-from-db` once the batch is in, then run
the form→token link step and recalculate ranks.  The link step must run
between the corpus load and the rank calculation, or ranks silently fall back
to tiers.  Known limits of the phrase index:

* Only adjacent words match: "threw the box out" is not counted.
* Literal uses count too ("look up at the sky").
* Joined occurrences move out of the head verb and the particle.

Until the rebuild, phrasal verbs rank by tier.

### 4. Levels

Placed like any other lemma.  A phrasal verb does not inherit its head verb's
level: "give" is early, "give up" can be later.  Basic ones (get up, put on,
turn on) belong in the early levels beside the everyday verbs.

### 5. Later

* Linking phrasal verbs in sentences.  Decomposition links single words, so
  "gave up" links "gave" to "give" and "up" to nothing useful.
* Mechanical head-inflected forms, if they turn out to be worth the rules.

## Open questions

1. Which level band the first batch goes in.
2. Literal combinations ("go out" = leave the house, "come in"): the common
   ones only, or none?
3. Is moving corpus counts out of "give" and "up" acceptable?

## Not affected

* varle skips multi-word lemmas (`is_scannable` requires a single word).
* Narrow-sense-only lemmas (discard, promote, capture, transfer) are a separate
  piece of work.
