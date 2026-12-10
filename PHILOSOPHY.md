# Greenland: Philosophy

The principles behind how the code is organized, how the product is shaped,
and how the data is treated. Most rules in [AGENTS.md](AGENTS.md) follow from
one of these, so when a rule seems arbitrary, the reason is probably here.
[OVERVIEW.md](OVERVIEW.md) describes what the system is.

---

## Part 1: Code

### Python, typed, tested where it counts

Everything is Python 3.12+ with type hints (except `src/benchmarks`), absolute
imports, and `PYTHONPATH=src`. Black and mypy run before every commit.

Unit tests cover the core code: storage, CRUD, clients, and the word and
sentence libraries. `src/clients` and `src/storage/crud` always get tests.
Barsukas routes do not; they are checked in the browser. The test targets are
built around the failures that actually happen:

- **smoke** (seconds) checks that the tree imports and Barsukas starts. The
  most common breakage is a moved module that something still names as a
  string.
- **affected** runs only the tests for the directories that changed, and is
  the normal per-change check.
- **all** runs once, after black and mypy, before a push.

Tests never touch real credentials or models. The pytest guards block them,
and doubles are passed in explicitly.

### Libraries do the work, one directory per area

Each area of the system has one library directory that holds its logic:
`storage/` for the schema, CRUD and release I/O, `words/` for word-level
capabilities, `sentences/` for sentences and conversations, and
`langtools/<lang>/` for per-language rules. Anything that needs that logic (a
CLI, a queue task, a Barsukas page, a batch job) imports it from there. Logic
copied into a caller drifts.

The same rule applies to registries. Language codes live only in
`translation_helpers.py`, dialect meanings only in `dialect_overrides.py`, and
database selection goes only through `DataSourceConfig`.

### Agents find work; libraries do it

Agents (the Lithuanian-animal CLIs in `src/agents/`) are task entry points.
They select which lemmas or sentences need something, confirm, and dispatch,
and they hold argument parsing and display code, not domain logic. Several
began as self-contained scripts and are still being reduced to that shape.

### The workqueue runs anything batch-shaped

Any job that can run over more than one item is written as one function. It
can then run in each of these ways without being rewritten:

- once, inline, for debugging;
- as many capability-named `workqueue` tasks run by the Barsukas worker;
- as an OpenAI Batch submission (asynchronous and cheaper) or as synchronous
  LLM calls.

Task names describe *what* is done (`words.translations`), not *who* found the
work. New runners or sync tools are added only after a design review, because
the existing ones usually already fit.

---

## Part 2: App and product

### Everything is controllable from Barsukas

Barsukas is the operating console. The goal is that every recurring operation
can be launched, reviewed, and corrected from it: browsing, editing, review
queues, agent runs, batch status, sync, and exports. Not everything is there
yet (jonvabalis, ezys, varle, erelis and the `src/quality/` reviews still run
only from the command line), and new capabilities should arrive with a
Barsukas entry point. One-off migrations and wordlist import scripts are the
exception.

### A plain UI

Barsukas is a tool for careful editing, not a showcase. It uses ordinary form
POSTs (no AJAX submission), keeps CSS and JS in separate files, and avoids UI
elements that disappear before they have been read. Server-rendered pages are
easy to reason about, audit, and mirror in the `api/` facade.

### Learning happens in Trakaido

The learner-facing tools (flashcards, quizzes, listening, typing) belong to
the Trakaido apps. Greenland supplies their content. Barsukas hosts
server-rendered HTML versions of the study modes (`/trakaido/activities/`) for
local use and for checking content in every language, but learner state and
progress stay in Trakaido.

### Support most languages; focus quality on a few

Adding a language costs little, so the registry covers about 70 of them.
Russian, Hebrew, and modern Arabic are not among them; there is no policy
reason, they simply have not been added. Quality effort is tiered: tier 1 is
served and reviewed, and the lower tiers are increasingly experimental.
Regional varieties that would hold near-identical vocabulary become
presentation dialects (an accent and a prompt note) rather than a second copy
of every word.

Language support in `langtools` is partial by design. A missing capability
should be explicit (no implementation, or a capability check), never faked.

---

## Part 3: Data

### Three stores, three purposes

| Store | Purpose |
|-------|---------|
| The database (SQLite locally, Postgres in production) | The full data, in a form that supports real queries. Curation happens here. |
| `data/release` (JSONL in git) | Revision control: a reviewable history of the content. It is exported from the database. |
| WireWord (`data/trakaido_wordlists`) | The consumer format, shaped for the Trakaido apps. |

Data flows one way, from database to release to WireWord. Editing release
JSONL by hand works against that flow, because the next export overwrites it.
The release is also **lossy**: it carries what the app needs (for example
English forms only, approved audio only), not everything the database holds.
Treat a rebuild from release as a fresh database to reconcile, never as a free
restore.

### A word is a sense, and its identity is permanent

The unit of the database is a **sense**, not a spelling. "Bank" (money) and
"bank" (river) are separate lemmas, because they translate differently, are
taught at different levels, and pair with different sentences. Each sense gets
a GUID whose prefix records what kind of thing it is.

Once a GUID has shipped it is never reused. Removed or re-filed words leave a
gap and a tombstone (`data/release/tombstones/`), because learner progress and
audio are keyed by GUID. Local integer ids change on every rebuild, so nothing
durable may key on `lemma_id`.

### Protect the data before it is needed

The database holds years of paid generation and human review.

- **One backup path.** `storage.backup` is the only way to take a backup. The
  database runs in WAL mode, so a plain file copy captures a stale snapshot.
- **No file surgery.** Never `cp`/`mv` the database files without
  coordination; Barsukas usually has the database open.
- **Logged writes.** Curation goes through CRUD functions that record an
  `OperationLog`, so a change can be explained and reversed.
- **Restore by GUID**, never by local id.

### Spending is deliberate, and paid results are kept

- **Two kill switches.** `GREENLAND_DISABLE_LLM` blocks every model call, and
  `GREENLAND_TEST_MODE` also blocks every credential read. Each check sits at
  the backend's outbound request, the one layer that cannot be bypassed, and
  fails loudly instead of quietly falling back to a paid model.
- **Paid runs persist.** A live test run writes to the database through the
  normal persistence path.
- **Batch when possible**, and read batch status from local tracking rather
  than polling the API.
- **Rules before models.** Where morphology is regular enough (English verb
  forms, for example), forms are generated mechanically with no LLM call.

### Generated content has to earn its way in

LLM output is a proposal. New words enter as **pending imports** and become a
lemma, a name, or a concept only on approval. Answers below a caller's
confidence threshold are not stored as fact; they are recorded in
`UncertainLLMResult` so the same question is not paid for again. Barsukas
review pages are the human gate, and `src/quality/` applies LLM review to data
already stored.

### Absence is information

- A blank translation plus a `-1` difficulty override means "this language has
  no word for it." Populate jobs must never refill it.
- Function words (pronouns, articles, particles, modals) are deliberately not
  lemmas.
- Names are rendered per language (transliterated, not replaced with a
  cognate) but are not vocabulary: they have no level and no definition.

### Store each fact once, in the right shape

An inflection is another grammatical slot of one spelling (`DerivativeForm`).
A variant is another way of writing the same lemma, with its own paradigm
(`VariantForm`). A synonym is a different lemma (a lemma relation). Folding one
into another corrupts counts, exports, and deduplication.

### Editorial decisions are explicit

What to teach, and when, is a product decision. Level bands, topic units,
which senses are core, how names are rendered, and which corpora are
acceptable are all recorded as data or in `docs/`, not left to emerge from
model output. LLMs suggest placements; people decide them. School and
curriculum lists are used to check coverage, not as a source of words.
