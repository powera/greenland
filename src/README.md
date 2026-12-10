# Source Code

## Directory Structure

```
src/
├── storage/               # Database layer (ORM, models, CRUD, administration)
│   └── admin/             # Empty-DB and data/release bootstrap workflows
├── wordfreq/              # Linguistic database system (core)
│   ├── translation/       # LLM-based translation and form generation
│   ├── frequency/         # Word frequency analysis
│   ├── dictionary/        # Word list management and export
│   ├── tiers/             # Difficulty tier importers (CEFR, Cambridge YLE)
│   ├── tools/             # CLI utilities
│   └── data/              # Python data modules (family_relations)
│
├── agents/                # Animal-named CLIs: discover work and enqueue it (see agents/README.md)
├── barsukas/              # Flask web interface
├── clients/               # Unified LLM client (OpenAI, Anthropic, Gemini, DigitalOcean,
│                          #   Ollama, LM Studio), batch queue, TTS
├── benchmarks/            # LLM benchmark suite
├── exports/               # Export services and formats
│   └── wireword/          # WireWord format export (Trakaido app)
├── quality/               # LLM review of existing data (level placement, outliers, subtypes)
├── reports/               # Read-only database coverage and distribution reports
├── verification/          # Translation verification CLI
├── util/                  # General utilities
├── langtools/             # Per-language logic (forms, collation, dialects)
├── ipa/                   # IPA pronunciation utilities
├── audiotools/            # Production audio: cloud TTS generation, S3 upload, manifests
├── audioshoe/             # Local TTS engines (eSpeak, Piper, Coqui, Qwen)
├── scripts/               # Standalone maintenance scripts
├── sentences/             # Sentence and conversation workflows
├── strings/               # Barsukas UI string localization tooling
├── words/                 # Word-level capabilities; pending_imports/ holds the review queue
├── verbalator/            # Text analysis tooling
├── workqueue/             # Background task queue (capability-named tasks)
├── regtest/               # Regression snapshots (langtools output, release export)
├── tests/                 # Tests
└── constants.py           # Centralized path configuration
```

---

## Agents

Each agent is named after a Lithuanian animal. Most are now thin CLIs that
find work and enqueue capability-named tasks; the implementations live in
`words/`, `sentences/` and `exports/`. See [agents/README.md](agents/README.md)
for the full table (including alpha agents not listed here), usage and
arguments.

| Agent | Animal | Purpose |
|-------|--------|---------|
| lokys | Bear | English lemma validation |
| dramblys | Elephant | Missing words detector; pending-import queue |
| jonvabalis | Firefly | Reviews pending imports that propose a new head word |
| bebras | Beaver | Database integrity checker |
| voras | Spider | Translation coverage and population |
| vilkas | Wolf | Word forms (mechanical first, then LLM) |
| ezys | Hedgehog | Native-language definitions for translations |
| varle | Frog | Derivational families (speculate/speculation) |
| sernas | Boar | Synonym/alternative form generator |
| papuga | Parrot | Pronunciation (IPA, simplified phonetic) |
| zvirblis | Sparrow | Finds sentence translation work |
| buivolas | Water Buffalo | Finds pattern/LLM sentence generation work |
| lape | Fox | Grammar facts generator |
| sarka | Magpie | Plans vocabulary-driven conversation work |
| strazdas | Thrush | Local TTS audio (eSpeak-NG, Qwen3-TTS) |
| vieversys | Lark | Cloud TTS audio (OpenAI, Polly, Azure, Google, Gemini) |
| ungurys | Eel | Compatibility wrapper for `exports.wireword` |
| elnias | Deer | WireWord bootstrap export |
| erelis | Eagle | False lemma match detection in sentences |
| gandras | Stork | Audio manifest downloader |
| genys | Woodpecker | Document parser and pending import stager |

---


## Configuration convention

Pass runtime backend/model settings via `storage.backend.config.DataSourceConfig`
rather than passing `db_path`, `model_name`, or similar values directly.

---

## Database

The primary local database is **`data/wordfreq/linguistics.sqlite`**
(gitignored, WAL mode); production Barsukas runs on PostgreSQL. Path constants
are defined in `src/constants.py`.

Key tables: `lemmas`, `lemma_translations`, `derivative_forms`,
`variant_forms`, `lemma_relation_groups`, `grammar_facts`, `curriculum_levels`,
`pending_imports`, `sentences`, `sentence_translations`, `word_tokens`,
`operation_logs`.

See `storage/models/schema.py` for the full schema.
