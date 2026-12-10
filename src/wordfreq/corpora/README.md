# Corpus generation

Builds the `data/wordfreq/*.json` word-frequency corpora. Seven builders share
this directory, and everything after text extraction is common code in
`frequency_build.py` — proper-noun detection, per-document weighting and the
output format are the same for all of them:

| Builder | Source | Corpora |
| --- | --- | --- |
| `build_gutenberg.py` | Project Gutenberg books | the five below |
| `build_scotus.py` | Supreme Court opinions | `legal_scotus` |
| `build_europarl.py` | Europarl English debates | `eu_parliament_debates` |
| `build_wikipedia.py` | A Wikipedia dump snapshot | `wiki_math`, `wiki_geography`, `wiki_biology`, `wiki_modern_life`, `wiki_arts`, `wiki_society`, `wiki_linguistics`, `wiki_physical_science`, `wiki_history` |
| `build_openstax.py` | OpenStax textbooks, pinned by commit | `openstax_science`, `openstax_society` |
| `build_wpalh.py` | WPA life-history interviews, Library of Congress | `wpa_life_histories` |
| `build_oanc.py` | Open American National Corpus subcorpora | `oanc_slate` |

## Regenerating every corpus

The corpora must be rebuilt whenever the database gains multi-word or
hyphenated lemmas, forms or variants. The tokenizer joins only the phrases in
the index `--phrases-from-db` reads from the database at build time (see
`lemma_phrases.py`), so "ice cream" stays "ice" + "cream" in a corpus built
before the lemma existed. Capitalized lemmas mostly need no database input: a
capitalized spelling is published as its own entry whenever reliable corpus
spelling evidence supports it. Names are retained; their detection is diagnostic.

### Shared casing rules (generation version 2)

All six frequency builders use the same tokenizer, spelling allocation, and
publication rules. The tokenizer retains observed spellings such as `NGO`,
`LGBTQ`, `O'Connor`, `pH`, and `iPhone` instead of reconstructing title case.
Lowercase keys remain useful for phrase matching and grouping related spellings;
the cooccurrence tokenizer keeps its existing lowercase interface.

* First-letter capitals at sentence/line starts are ambiguous. Their counts are
  split between lowercase and initial-capital forms using reliable evidence
  pooled across documents. They never inflate an all-capital acronym's count.
  With no usable evidence, these occurrences count toward the lowercase form.
* Lowercase, acronym, and mixed-case occurrences provide evidence even at a
  sentence start. Passages separated by sentence punctuation or newlines with
  at least two words and at least 80% all-capital words are treated as forced
  uppercase formatting: their counts are allocated using ordinary-prose spelling
  evidence, rather than teaching the generator that `THE` is an acronym.
* Unsupported rare capitals fold into the lowercase count. Distinct forms
  normally need the existing count/share thresholds and reliable spelling
  evidence. Unknown all-capital acronyms additionally need reliable evidence in
  at least the configured minimum number of documents (clamped to the number
  analyzed). The matching word's document coverage always applies. Initial-capital
  words can use one document's evidence to allocate other documents' sentence starts.
* A small explicit exception set in `casing.py` preserves case-sensitive words
  such as `US/us`, `IT/it`, and `AIDS/aids` even below the share threshold.
  Exceptions require actual reliable occurrences; they never create an acronym
  from lowercase text. `build_corpus_payload(known_spellings=...)` can add known
  vocabulary, recorded in generation metadata for reproducibility.
* Names stay in the frequency counts. Per-document weighting and minimum
  document coverage limit individual texts' influence. WPALH's pooled names
  are also diagnostic; OpenStax and Europarl no longer apply separate
  capitalization-based exclusion filters. Their former
  `--min-capitalized-chapters`, `--min-capitalized-books`, `--show-dropped`, and
  `--max-capitalized-rank` options have been removed.

Allocation keeps fractional estimates until final publication, avoiding biased
rounding across short documents. List-size limits apply after casing decisions.
These heuristics separate observed spellings, not semantic senses within a
spelling. A later rebuild/reimport must also reconcile obsolete database tokens;
changing the generator does not remove existing `Ngo` or `Lgbtq` rows.

A full rebuild is offline once the caches below exist, makes no LLM calls,
and writes only the JSON files, which are in version control. It took about
12.5 minutes in October 2026, run one corpus at a time:

| Corpora | Time | Source cache |
| --- | --- | --- |
| 5 Gutenberg | ~1 min | `data/working/gutenberg` |
| `legal_scotus` | 25s | `data/working/scotus` |
| `eu_parliament_debates` | 35s | `data/working/europarl` |
| 2 OpenStax | 20s | `data/working/openstax` |
| `wpa_life_histories` | 30s | `/Volumes/Dorothy Day/wpalh` (extracted text) |
| `oanc_slate` | ~1 min | `/Volumes/Dorothy Day/data/oanc` |
| 9 Wikipedia | ~10 min (`wiki_history` alone 3.5 min) | `data/working/wiki_cache`; the dump is needed only for uncached titles |

`scripts/build_all_corpora.sh` runs exactly these steps; the loop is kept here
for reference and for rebuilding a single corpus:

```bash
export GREENLAND_DISABLE_LLM=1 PYTHONPATH=src
for c in 19th_books 20th_books religious_translated early_modern_science cooking; do
    python src/wordfreq/corpora/build_gutenberg.py --corpus $c --phrases-from-db
done
python src/wordfreq/corpora/build_scotus.py --phrases-from-db
python src/wordfreq/corpora/build_europarl.py --phrases-from-db
for c in openstax_science openstax_society; do
    python src/wordfreq/corpora/build_openstax.py --corpus $c --phrases-from-db
done
python src/wordfreq/corpora/build_wpalh.py \
    --source-dir "/Volumes/Dorothy Day/wpalh" --phrases-from-db
python src/wordfreq/corpora/build_oanc.py --phrases-from-db
for c in wiki_arts wiki_society wiki_linguistics wiki_physical_science \
         wiki_history wiki_math wiki_geography wiki_biology wiki_modern_life; do
    python src/wordfreq/corpora/build_wikipedia.py --corpus $c --phrases-from-db
done
```

The new JSON does not affect anything until it is loaded into the database:
run the four `storage.admin` steps under [After generating](#after-generating).
They write to the database, so take a backup first.

Five corpora have book lists here:

| Corpus | Books | Contents |
| --- | --- | --- |
| `19th_books` | 54 | Novels, children's books, essays and science first published 1800-1899, British / American / translated European |
| `20th_books` | 62 | Books first published 1900-1938, i.e. what Gutenberg carries of the 20th century |
| `early_modern_science` | 24 | Science writing from Boyle and Newton to the early twentieth century, written in English by its authors |
| `cooking` | 10 | Recipe writing, 1878-1920: general household cookery, vegetarian cookery, salads and baking |
| `religious_translated` | 23 | Old religious works in English translation: Bible (three translations), Apocrypha, Enoch, Talmud selections, Qur'an (two translations), Upanishads, Bhagavad-Gita, Mahabharata, Ramayana, Dhammapada, Tao Te Ching, Analects, Shih King, Eddas, Egyptian Book of the Dead, Augustine, Aquinas, à Kempis |

## Running it

Two steps. The first is the only one that touches the network.

```bash
# 0. Optional: re-confirm the book IDs against the catalogue (metadata only,
#    no book text). Required for any ID listed in book_lists.UNVERIFIED_IDS,
#    which is currently empty.
PYTHONPATH=src python src/wordfreq/corpora/download_gutenberg.py \
    --corpus early_modern_science --verify

# 1. Download the books to the cache (data/working/gutenberg, gitignored).
PYTHONPATH=src python src/wordfreq/corpora/download_gutenberg.py --corpus all

# 2. Build each corpus JSON from the cache.
PYTHONPATH=src python src/wordfreq/corpora/build_gutenberg.py --corpus 19th_books
PYTHONPATH=src python src/wordfreq/corpora/build_gutenberg.py --corpus 20th_books
PYTHONPATH=src python src/wordfreq/corpora/build_gutenberg.py --corpus religious_translated
PYTHONPATH=src python src/wordfreq/corpora/build_gutenberg.py --corpus early_modern_science
PYTHONPATH=src python src/wordfreq/corpora/build_gutenberg.py --corpus cooking
```

Six science books were removed from the list because Gutenberg has no
plain-text edition of them, only HTML, PDF or LaTeX source: Einstein (5001) and
Russell (41654) are HTML-only; Eddington (29782), Boole (15114), Poincare
(37157) and Whitehead (41568) are PDF and LaTeX only.  Their IDs were correct -
see the note in `book_lists.py` before re-adding any of them.  That cost the
corpus its relativity and mathematical-logic end.

The cache defaults to `$GREENLAND_GUTENBERG_CACHE`, else
`data/working/gutenberg` in the repo (gitignored, and persistent - Gutenberg
rate-limits, so a cache a reboot clears costs real re-download time);
`--dest` / `--source-dir` override it.
Downloads are skipped when the file is already cached, so step 2 can be redone
freely — it is deterministic and needs no network. `--delay` (default 1.5s)
paces requests to gutenberg.org; keep it polite.

Useful flags on the builder: `--dry-run` (report without writing),
`--report FILE` (per-book token/name counts), `--weighting pooled` (the old
behaviour, see below), `--min-books`, `--max-words`, `--skip-missing`.

## The SCOTUS corpus

`legal_scotus` is built from Supreme Court opinions rather than books, because
no book Project Gutenberg carries contains "credit card", "cruise ship" or
"elementary school": Gutenberg's copyright horizon is 1928, and those are
mid-twentieth-century terms. Federal judicial opinions are uncopyrightable
government edicts, and the Caselaw Access Project serves them as static JSON
with no API key.

```bash
# 1. Download the cases (data/working/scotus, gitignored).
PYTHONPATH=src python src/wordfreq/corpora/download_scotus.py --years 1997-2006

# 2. Build the corpus JSON from the cache.
PYTHONPATH=src python src/wordfreq/corpora/build_scotus.py --phrases-from-db
```

The unit of analysis is the **opinion**, not the case: a case carries a
majority and often several dissents and concurrences, each by a different
Justice, and counting them separately is what lets the per-document mean stop
one long opinion deciding a word's rank. The current corpus is 1,474 opinions
from 575 cases, about 5M tokens.

Two defaults differ from the book builder's, because opinions are not novels.
`--full-weight-tokens` is 4000 rather than 20000 (a long majority opinion runs
to about 10000 tokens, so the book threshold would down-weight every one), and
`--min-opinions` is 8 rather than 3 (there are 1,474 documents, not 54).

**Citation apparatus is stripped, case names are not.** About 5% of an
opinion's words are citations, and left in they would put `stat`, `ibid` and
`ante` into an English frequency list. Two rules do the work: a *run* rule
removes sequences of two or more abbreviations, numbers and section signs
(`La. Rev. Stat. Ann. §§27:301`), which is what covers the open-ended set of
jurisdictions without naming them; and a short list covers isolated
abbreviations (`Inc.`, `Cf.`, `e. g.`), which have no neighbour for the run
rule to catch. A 20-case sample holds 539 distinct abbreviation-shaped tokens,
so a list alone was never going to be complete. Party names stay in: the
per-document capitalization rule records them in `name_frequency` without removing them, and
removing them would take the surrounding syntax with them.

Editorial brackets are unwrapped before tokenizing. Quotations are altered in
brackets to fit the sentence quoting them (`"[w]hen"`, `"see[k]"`), and since
the tokenizer treats brackets as boundaries those would otherwise count as
`hen` and `see`.

## The EU parliament-debates corpus

`eu_parliament_debates` is built from European Parliament debates (Europarl v7),
for the vocabulary of *debating* politics — vote, coalition, amendment,
opposition — in the register politicians speak rather than the one
legislation is drafted in. Registered in `CORPUS_CONFIGS` at weight 0.5, with
the other topic corpora.

```bash
# 1. Download the release (~1.5GB, one tarball of every language) and extract
#    English to data/working/europarl (gitignored).  Resumes if interrupted.
PYTHONPATH=src python src/wordfreq/corpora/download_europarl.py

# 2. Choose ~10M words of chapters; writes europarl_chapters.yaml (checked in).
PYTHONPATH=src python src/wordfreq/corpora/europarl_select.py

# 3. Build the corpus JSON from the chosen chapters.
PYTHONPATH=src python src/wordfreq/corpora/build_europarl.py --phrases-from-db
```

The unit of analysis is the **chapter**, one agenda item. The selector drops
procedural chapters by title (minutes, agenda, voting time, explanations of
vote) and draws a deterministic, year-balanced sample; the list it writes is
what the builder reads, so it can be reviewed and hand-edited like the wiki
lists. The chair's speeches, stage directions and opening vocatives ("Mr
President, ladies and gentlemen,") are stripped before counting.

Name detection is diagnostic. Capitalized terms use the shared spelling rules;
there is no separate rank cutoff for capitalized vocabulary.

The text is British English and the database is American, so British
spellings are folded before counting ("programme" counts as "program"; see
`british_spelling.py`). This is a stopgap until en-GB spellings exist as
variant forms in the database.

From 2002 to mid-2006 a session file is a whole day in one chapter; those are
split at the chair's "The next item is ..." announcements, which become the
segments' titles.

Speeches given in other languages appear in the English files as professional
translations and are counted. The English files cannot identify the speeches
given in English — `LANGUAGE` tags translations, and is missing for most
speeches in some years — so there is no native-only variant; one would need a
second language's files, where the English originals are the tagged ones.

## The OpenStax corpora

`openstax_science` and `openstax_society` are built from OpenStax's
introductory college textbooks: plain modern expository English that defines
each term as it introduces it, a register none of the other corpora has.
Both are registered in `CORPUS_CONFIGS` at weight 0.5, with the other topic
corpora. At ~2.7M tokens each they are small, and may yet be merged into one.

`openstax_business` has a pinned book list (eight books: Introduction to
Business, Management, Organizational Behavior, Marketing, Entrepreneurship,
Business Ethics, Finance, Intellectual Property) and can be downloaded, but is
not built or registered: its CC BY books come to 1.3M words over 127
chapters, below the ~2M a corpus here should have. Principles of Accounting
and Business Law were NC-SA from their first commits. It needs another
source before it is built.

```bash
# 1. Check out each book's CNXML at its pinned commit (data/working/openstax,
#    gitignored; ~130MB).  Verifies every book declares CC BY 4.0 there.
PYTHONPATH=src python src/wordfreq/corpora/download_openstax.py --corpus all

# 2. Build each corpus JSON from the checkouts.
PYTHONPATH=src python src/wordfreq/corpora/build_openstax.py --corpus openstax_science --phrases-from-db
PYTHONPATH=src python src/wordfreq/corpora/build_openstax.py --corpus openstax_society --phrases-from-db
```

| Corpus | Books | Chapters | Tokens | Contents |
| --- | --- | --- | --- | --- |
| `openstax_science` | 10 | 242 | 2.6M | Biology 2e, Microbiology, Anatomy and Physiology 2e, Behavioral Neuroscience, Chemistry 2e, College Physics 2e, Astronomy 2e; Python Programming, Principles of Data Science, Foundations of Information Systems |
| `openstax_society` | 11 | 217 | 2.7M | Psychology 2e, Lifespan Development, Sociology 3e, Anthropology, Political Science, American Government 4e, Principles of Economics 3e, U.S. History, World History 1-2, Introduction to Philosophy |

**Every book is pinned to a commit, for licensing.** On 2026-04-23 OpenStax
relicensed nearly its whole catalogue from CC BY 4.0 to CC BY-NC-SA 4.0, and
this project does not use NC-SA text. A Creative Commons license cannot be
withdrawn from copies already released under it, so `openstax_books.py` pins
each book to the parent of its relicensing commit, and the downloader refuses
a checkout whose collection file does not declare CC BY 4.0. Organic Chemistry
was NC-SA from its first commit and is left out; Introduction to Philosophy is
its first edition, since the second was published NC-SA only. Duplicate
editions (AP Biology, Concepts of Biology, Chemistry: Atoms First, the
separate Micro/Macroeconomics books) and University Physics are left out
because they repeat another book's text. Mathematics, nursing and business
are out of scope.

The downloader fetches only the pinned commit, without history, and sparse-
checks-out the collection files and each module's `index.cnxml`: the
repositories are mostly images (Anatomy and Physiology alone is ~400MB).

**The unit of analysis is the chapter** — a `subcollection` that lists
modules, with its sections' prose joined. Extraction (`openstax_text.py`)
keeps paragraphs, lists, quotations, captions and feature boxes, and drops:
every *classed* `section` (the body's sections carry no class; the classed
ones are review questions, summaries, key terms, learning objectives and
reference lists), exercises, titles, glossaries, tables, MathML and code (so
the computing books keep their prose without their listings), citation and
link-to-website notes, teacher-edition notes, front and back matter, and
image credits at the end of captions.

**Capitalized entries use the shared casing rules.** Names remain in the
counts, subject to ordinary chapter coverage and weighting. The old extra
capitalized-chapter/book exclusion filters are removed.

## The WPA life-histories corpus

`wpa_life_histories` is built from the Library of Congress collection
"American Life Histories: Manuscripts from the Federal Writers' Project,
1936-1940": about 2,800 interviews with ordinary Americans about their work,
families and towns.  It is the only conversational corpus here -- "I" is rank
7 and "you" rank 19 -- and supplies words no other corpus reaches: ranch,
critters, gonna, fella, guys, mules, plow, chores, yeah.  The writers were
federal employees and every item is listed as "No known restrictions on use or
reproduction."

```bash
# 1. Download one PDF per interview (~2,830 requests, ~5 hours, ~1.1GB).
#    Resumable.  The Library asks for at most 10 requests a minute.
PYTHONPATH=src python src/wordfreq/corpora/download_wpalh.py \
    --dest "/Volumes/Dorothy Day/wpalh"

# 2. Extract the PDF text once (~5 minutes; needs `pip install pypdf`,
#    which is not a project dependency), then build.
PYTHONPATH=src python src/wordfreq/corpora/build_wpalh.py \
    --source-dir "/Volumes/Dorothy Day/wpalh" --report /tmp/wpalh_report.csv
```

There is no bulk download.  The PDFs carry the Library's own OCR as a text
layer; nothing here runs OCR.  The cleanup, in `wpalh_text.py`:

* **Questionnaire pages** (the Folklore Project's Forms A and B, editors'
  checking sheets) are dropped whole; field labels, credits, page headers,
  accession stamps and all-capitals title lines are dropped line by line.
* **Heavy eye-dialect interviews are left out** (`--max-dialect-share`,
  default 1%: 86 interviews).  The writers rendered some speakers in dialect
  spelling -- mostly Southern Black interviewees, but also Brooklyn, Italian
  and French-Canadian accents -- and those spellings recur, so the
  minimum-document threshold would keep them.  The corpus under-represents
  those speakers as a result.
* **Recurring OCR misreadings are corrected** against the collection's own
  counts: an unknown word one typewriter confusion (c/o, n/h, l/t ...) or one
  lost first letter away from a common known word ten times as frequent is
  rewritten, so "tne", "oould" and "fter" count as "the", "could" and "after".
  "Known" is every word of the other corpus files.  About 10,000 misreadings,
  80,000 occurrences.  A tail of short OCR noise remains ("hie", "tae",
  "ler"), and some of it lands on rare real words ("hose" is mostly "those").
* **Names are pooled across interviews.**  The per-document test needs four
  mid-sentence uses; an interview names its informant two or three times.
  Pooling the capitalization evidence records additional diagnostics without
  removing the names from the frequency counts.

The result is ~4.8M tokens from 2,623 interviews.  Registered in
`CORPUS_CONFIGS` at weight 0.5, with the other topic corpora.

## The OANC Slate corpus

`oanc_slate` is built from the Slate subcorpus of the Open American National
Corpus (https://anc.org/data/oanc/): 4,531 magazine articles from 1996-2000,
for modern general-audience American prose.  The book corpora predate words
like "charisma" in their everyday sense, and "meticulous", "pristine" and
"conundrum" are too rare in them to rank.  The OANC is described by its
publishers as free for research and development, including commercial
development; they ask that derived frequency lists be contributed back.

```bash
# 1. Download the GrAF release (~660MB, one tarball) and extract Slate's
#    primary texts to "/Volumes/Dorothy Day/data/oanc/slate" (constants.OANC_CACHE_DIR;
#    override with $GREENLAND_OANC_CACHE or --dest).  Resumes.
PYTHONPATH=src python src/wordfreq/corpora/download_oanc.py

# 2. Build the corpus JSON.
PYTHONPATH=src python src/wordfreq/corpora/build_oanc.py --phrases-from-db
```

The text needs little cleaning: each article's title-case headline is dropped
and hard-wrapped lines are rejoined.  The archive carries a macOS `._` file
beside every text; both the downloader and the reader skip them.

The 711 daily "Today's Papers" press roundups are left out
(`oanc_text.is_press_roundup`; `--keep-press-roundups` counts them).  They are
a sixth of the articles, all in the same press-review idiom, and summarise
stories other articles cover; with them in, NYT, WP, LAT and USAT ranked in
the top 420.  "Prudie", from the advice column, still ranks ~280.

The list runs to 15000 words, like the book corpora; its cutoff word occurs
~17 times.  A 20000 list was tried and reaches more of the vocabulary this
corpus is for (derision, congenial, pristine rank 15000-19000), but its cutoff
word occurs only ~11 times.  ~3.6M tokens from 3,819 articles.  Registered
in `CORPUS_CONFIGS` at weight 0.8, with 19th_books and the broad wiki corpora.

## The Wikipedia corpora

The `wiki_*` corpora are built from a Wikipedia dump snapshot rather
than per-document downloads, which is what makes this builder different from
the other two: there is no `download_wikipedia.py`. You fetch one
`pages-articles-multistream.xml.bz2` and its `-index.txt` companion by hand,
point `constants.WIKI_CORPUS_BASE_PATH` at the directory, and index it once.

```bash
# 0. The index file must be decompressed first; the dump itself stays bz2,
#    because the builder seeks into its multistream blocks.
bunzip2 -k enwiki-20220501-pages-articles-multistream-index.txt.bz2

# 1. Index the snapshot by page title (once per snapshot; slow).
PYTHONPATH=src python src/wordfreq/corpora/build_wikipedia.py --build-index

# 2. Build any of the corpora from it.
PYTHONPATH=src python src/wordfreq/corpora/build_wikipedia.py \
    --corpus wiki_arts --phrases-from-db
PYTHONPATH=src python src/wordfreq/corpora/build_wikipedia.py \
    --corpus wiki_math --phrases-from-db
PYTHONPATH=src python src/wordfreq/corpora/build_wikipedia.py \
    --corpus wiki_geography --phrases-from-db
PYTHONPATH=src python src/wordfreq/corpora/build_wikipedia.py \
    --corpus wiki_biology --phrases-from-db
PYTHONPATH=src python src/wordfreq/corpora/build_wikipedia.py \
    --corpus wiki_modern_life --phrases-from-db
```

**If the snapshot is on an exFAT drive** — the usual case for 21GB on an
external disk — step 1 fails part-way with `attempt to write a readonly
database`. exFAT lacks the byte-range locking SQLite needs to *write*, though
ordinary file writes to the same directory succeed. Build the index somewhere
local and copy it back afterwards; reading an exFAT-hosted index works fine, so
the finished index can live beside the dump:

```bash
PYTHONPATH=src python src/wordfreq/corpora/build_wikipedia.py \
    --build-index --offset-dir data/working/wiki_offset
rsync -a data/working/wiki_offset/ "$WIKI_BASE/offset/"
```

| Corpus | Articles | Contents |
| --- | --- | --- |
| `wiki_arts` | 703 | Level 4 arts: architecture, literature, music, the performing and visual arts, film |
| `wiki_society` | 1172 | Level 4 society, philosophy and religion: law, politics, economics, ethics, belief |
| `wiki_linguistics` | 602 | Level 5 language: grammar, phonetics, punctuation, semantics, sociolinguistics, writing systems, families and individual languages |
| `wiki_physical_science` | 1317 | Level 4 physical sciences and molecular biology: physics, chemistry, astronomy, earth science, biochemistry |
| `wiki_history` | 2606 | Level 4 history and biography, merged: periods, empires, wars, and the people in them |
| `wiki_math` | 299 | Mathematics in depth, from arithmetic to category theory. A strict superset of the vital list's 53-title Mathematics section |
| `wiki_geography` | 1204 | Wikipedia's Level 4 Geography list, from the continents down to their rivers, ranges and cities |
| `wiki_biology` | 1004 | Level 4 organisms and anatomy — the ordinary names of plants and animals. Molecular biology, ecology and medicine are deliberately excluded |
| `wiki_modern_life` | 1200 | Level 4 everyday life and technology, merged: appliances, clothing, sport, computing, transport |

All nine are built, registered in `CORPUS_CONFIGS`, and enabled. Registration
must wait on the file existing: an enabled corpus with no JSON file makes
`combined_rank` charge every lemma that corpus's unknown-rank floor.

Weights split into two groups. `wiki_arts` and `wiki_society` are weighted 0.8,
with `wiki_modern_life`: all three carry ordinary educated English — the
critical metalanguage of the arts, the institutional vocabulary of law and
politics — rather than a technical register. `wiki_math`,
`wiki_physical_science`, `wiki_geography` and `wiki_biology` are weighted 0.5
and `wiki_history` 0.6: each is a narrow register or largely proper nouns, so
it earns its place by covering vocabulary the others barely touch rather than
by describing how English is weighted. `wiki_linguistics` is weighted 0.5 with
them: its subject matter is exactly what a language-learning app wants, but
outside that subject it is a technical register, and its commonest words
(`language`, `word`, `vowel`) are already well attested elsewhere.

`wiki_linguistics` comes from the Level **5** Language list rather than Level 4.
Level 4's Language branch is 197 titles and mostly names individual languages,
while the terminology a learner needs — `morpheme`, `declension`, `diacritic`,
`allophone`, `serial comma` — is concentrated in the Level 5 expansion. Those
197 titles were removed from `lists/society.yaml` when this corpus was added
(926 → 729 titles there, and 1369 → 1172 for the merged corpus), so the two
share no article and a word can be exclusive to one of them.

Each list is checked against the snapshot rather than taken verbatim, because
`wiki_dump` looks a page up by exact title: a redirect is a miss, and so is a
page created after May 2022. A title that was a redirect in 2022 is followed to
its target and stored under that; one renamed since is stored under its 2022
spelling; titles with no snapshot article under any spelling tried are dropped.
Every such decision is recorded in the header comment of the list's YAML file.
The per-list counts above are what survives that check — hit rates run 98–99%,
and the builder reports the rest as missing rather than failing the run.

`wiki_modern_life` merges the Everyday life and Technology lists. Each is small
alone, and both are after the same thing — the vocabulary of modern material
life, which the book corpora predate and which encyclopedic prose about history
and science never reaches. It is weighted 0.8 rather than the 0.5 the other
topic corpora get, because that vocabulary is ordinary English rather than a
technical register.

`wiki_vital` was removed in August 2026. It was the 1000-article Level 3 vital
list, and the one general Wikipedia corpus. Five of its eleven sections were
already covered in depth by Level 4 corpora (geography, everyday life,
technology, mathematics, and the organism half of biology); the four corpora
added alongside its removal — `wiki_arts`, `wiki_society`,
`wiki_physical_science` and `wiki_history` — cover the remaining six at roughly
six times the article count. Its Health and medicine section is deliberately
not replaced: the Level 4 expansion of it is named drugs, syndromes and
procedures, a technical register that helps no learner. Nothing inherited its
role as a named default: `translation/processor.py` orders word tokens by the
combined rank across every enabled corpus, and a corpus's tier rank-buckets are
bootstrapped by name when it is imported, so neither names a corpus in code.

The article lists themselves live in `wikipedia/lists/` as YAML, one file per
upstream page, loaded by `wikipedia/article_lists.py`. They were Python dicts
in a single `vital_articles.py` until the same August 2026 change; at twelve
lists and ~9800 titles that file was almost entirely data. YAML rather than
JSON because the provenance is worth keeping beside the titles — which were
renamed between the 2026 upstream revision and the 2022 snapshot, which were
dropped, and why — and JSON cannot hold a comment. `lists/redactions.yaml`
names titles kept out of every list with the reason; filtering at load time
means a re-fetch of an upstream page cannot quietly reintroduce one.

Transcribing a new list from a current upstream page produces titles under
their *2026* spelling, and a build resolves nothing — `wiki_dump` looks a page
up by exact title, so a renamed article is simply a miss. `wikipedia/
snapshot_check.py` is the curation tool for that gap: `check_titles` /
`check_groups` report which titles the snapshot lacks (offset index only, so
the 21GB dump need not be mounted), and `resolve_redirect` /
`resolve_candidates` read the dump to say whether a title is an article or a
redirect and how large it is — enough to choose between two candidate
spellings. It never rewrites a list: which target a rename maps to is a
judgement, and it belongs in the list's header beside the others.

The Arts list (`lists/arts.yaml`, 703 titles) is loaded by
`article_lists.py`. It was long left without a corpus on the grounds that its
vocabulary overlaps the general corpora and the book corpora, but that conflates
subject matter with register: the book corpora *are* literature, supplying
narrative English (`he said`, `the room`, `walked`), while an encyclopedia
article *about* literature supplies the critical metalanguage (`narrative`,
`protagonist`, `genre`, `motif`, `stanza`, `counterpoint`, `chiaroscuro`,
`choreography`, `cinematography`), which the novels essentially never use. The
overlap that does exist is titles and character names, and those are proper
nouns, already separated per-document by `analyze_book`.

The dump is a *multistream* bz2: it concatenates independently compressed ~2MB
blocks, so a block holding a given page can be seeked to and decompressed
alone. `wiki_dump.py` turns the index file into SQLite databases sharded by the
MD5 of the page title, and the builder then asks for its articles by name. A
title that has been renamed since the snapshot was taken is reported as missing
and costs the corpus one document rather than failing the run.

**Article text is cached.** Seeking and decompressing a block per article is
the expensive part of a build, so the wikitext each article yields is written
under `data/working/wiki_cache/` (gitignored) and read from there next time. A
rebuild after a parser change or a word-list edit therefore does not touch the
dump, and the drive holding the snapshot need not even be mounted. The cache is
sharded into 256 subdirectories by the MD5 of the title — the same scheme the
offset index uses — because the article lists run to thousands of titles and a
single flat directory of them is slow to stat and awkward to inspect. Files are
named by the full MD5 with the title on the first line, since titles like
`AC/DC` are not usable as filenames. Budget roughly 120KB per article. Delete
the directory to reclaim the space; it rebuilds on the next run.

What is cached is *raw wikitext*, not extracted prose, so a change to
`wiki_text.py` cannot serve stale text — the snapshot is fixed at May 2022 and
the wikitext with it. If the cache is ever changed to store parsed text
instead, a parser change must wipe the directory.

**Wikitext is parsed, not regex-stripped.** Its constructs nest — a template
argument holds another template, an infobox holds a table holding links — and a
pattern like `\{\{[^}]*\}\}` stops at the first `}}` it meets, so on
`{{convert|5|km|{{abbr|mi}}}}` it consumes through the inner close and leaves
`}}` behind as prose. An earlier version of the wiki corpora was built that
way. `wiki_text.py` instead runs a character-level tokenizer into a block tree,
so every construct closes where it actually closes. Links contribute their
display text (`[[Pablo Picasso|Picasso]]` → "Picasso"); templates, tables,
references, headings and `[[File:]]` links contribute nothing, except the few
templates in `RAW_TEMPLATES` that wrap running prose. An infobox is a data
table, and counting it would put "caption", "align" and "px" into an English
frequency list.

Two defaults differ from the book builder's. `--full-weight-tokens` is 2500
rather than 20000 (a substantial article runs to about 5000 tokens of prose
once apparatus is stripped), and `--min-articles` is 15 for the thousand-article lists
against `--min-books` 3, because there are 1000 documents rather than 54.
`--section` limits a run to one group of the article list.

## How words are counted

**Boilerplate is stripped.** Everything outside the
`*** START OF THE PROJECT GUTENBERG EBOOK ***` / `*** END OF ... ***` markers
is dropped, along with the "Produced by ..." credits, `[Illustration: ...]`
and transcriber's notes. Pre-2006 files that use the `*END*THE SMALL PRINT*`
header are handled too. A file with no recognizable markers is counted whole
rather than skipped.

**Proper nouns are separated per book.** A word is treated as a name in a
given book when its occurrences *away from a sentence or line start* are at
least 90% capitalized. Judging it per book means `rose` can be a character in
one novel and a flower in the next; judging it away from line starts keeps
verse and chapter headings from marking every word a name. Names are reported
in `name_frequency`, not silently dropped. `I`/`I'm`/`I've` and friends are
exempt — the previous 19th-century corpus lost the first-person pronoun
entirely to this rule.

**Apostrophes and dashes are folded before counting.** Books are individually
consistent in their typography but differ from each other, so `don't`, `don’t`
and `donʼt` would otherwise be three separate words and `--min-books` could
drop all three. Every apostrophe variant becomes ASCII `'`; every dash variant
(and `--`) becomes a word separator, because an unspaced em dash is ordinary
19th-century typesetting rather than a compound. A plain hyphen is left alone.

**Rank comes from a word's average rate across books, not pooled counts.**
Pooling lets one long book decide a word's rank: that is why `whale` sat near
rank 150 in the old 19th-century corpus, on the strength of one novel.
Averaging each book's rate divides such a word by the number of books, while a
word that is genuinely common everywhere is unaffected. Books shorter than
`--full-weight-tokens` (20k) count proportionally less, so a short text cannot
swing the average. `--min-books` (default 3) then drops words that never
spread beyond a couple of books — one book's jargon and invented vocabulary.

This is also why a topic-heavy book is safe to include: the method, not the
reading list, is what kept `whale` from looking like common English.

## Output format

Matches the existing corpus files, plus a `generation` block recording the
settings used:

```json
{
  "global_word_frequency": {"the": 406936, "and": 254889, ...},
  "name_frequency": {"84_Frankenstein__Or__The_Modern_Prometheus": {"elizabeth": 88, ...}},
  "books_processed": ["84_Frankenstein__Or__The_Modern_Prometheus", ...],
  "total_unique_words": 27758,
  "total_names_identified": 37795,
  "generation": {"corpus": "19th_books", "weighting": "per-book-mean", ...}
}
```

Counts in `global_word_frequency` are scaled to the size of the whole corpus,
so they read like occurrence counts; only their ratios are meaningful.

## After generating

Every corpus in the builder table above is enabled in `wordfreq.frequency.corpus.CORPUS_CONFIGS`, and each
one's JSON exists.
**Import them before relying on `combined_rank`**: an enabled corpus with no annotations makes
`combined_rank` charge every lemma that corpus's unknown-rank floor, which
drags every rank down.

```bash
PYTHONPATH=src python -m storage.admin --sync-config --yes
PYTHONPATH=src python -m storage.admin --load <corpus> [<corpus> ...] --yes
PYTHONPATH=src python -m storage.admin --link-forms --yes
PYTHONPATH=src python -m storage.admin --calc-ranks --yes
```

`--link-forms` must run between the load and `--calc-ranks`: it attaches
derivative forms to the word tokens the corpora just created, and ranks
calculated before it silently fall back to tier estimates.

The `cooking` corpus replaces the older hand-built `cooking_wordfreq.json`
(the file is renamed to `cooking.json`, matching every other corpus). Five of
that file's seven books carried their Gutenberg IDs in the `books_processed`
keys and are carried over; the other two (`veg100`, `bread_500`) were locally
named files with no recoverable ID, so vegetarian cookery and a baking-heavy
volume stand in for them.

## Adding or changing books

Edit `book_lists.py`. **Check every new ID with `--verify` before committing
it** — of 35 IDs written from memory for the science list, 15 pointed at an
unrelated book, which would have fed the corpus the wrong text silently. Put
anything unchecked in `UNVERIFIED_IDS` in the meantime; a test fails if it is
not empty. Each entry's `title` and `author` are the Gutenberg catalogue values
for that ID, and `year` is the work's first publication,
which is what decides the century list it belongs in. Tests in
`src/tests/wordfreq/corpora/test_book_lists.py` check for duplicate IDs,
cross-corpus overlap, century boundaries, list size, a cap of two works per
author across all the lists together, and that no unverified ID ships. No work appears twice (a complete
posting and its volume splits are never both included). Volume splits of a
single work are deliberately excluded so no book is counted twice.
