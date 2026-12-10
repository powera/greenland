# Greenland

Greenland is the core data and tooling repository for the **Trakaido** language-learning app.
It combines a multilingual linguistic database, editing interfaces, automation agents,
and language-model evaluation tools.

**Python 3.12+** | **SQLite (local) / PostgreSQL (prod)** | **~70 languages, 5 served**

## Main Components

- **WordFreq data layer**: stores lemmas, translations, forms, sentences, and metadata.

> **Note on the `Lemma` table:** the current `Lemma` schema is expected to be
> replaced with a redesigned version in the future. As a result, some content
> that isn't really a single-word concept is currently tacked onto it somewhat
> awkwardly — most notably **fixed phrases** (the traveler's dictionary), which
> are stored as lemmas with `pos_type="phrase"` to reuse the existing
> translation/difficulty/export/sync pipeline. These are deliberately excluded
> from word-only code paths (sentence assembly, rhyming, embeddings) via
> `storage.translation_helpers.NON_LEXEME_POS_TYPES`. When the schema is
> reworked, phrases are a candidate to split into their own first-class model.
- **Barsukas web editor**: Flask UI for browsing, editing, and reviewing linguistic content.
- **Automation agents**: task-focused scripts for data QA, generation, and maintenance.
- **Benchmarks**: framework for generating and scoring model responses on language tasks.
- **Langtools**: language-specific utilities (forms, romanization, sorting helpers).

## Supported Languages

English is the pivot language. Target languages are tiered in
`src/storage/translation_helpers.py`:

- **Tier 1 (served in Trakaido):** Lithuanian, Chinese (Simplified), French,
  Spanish, Spanish (Latin America)
- **Tier 2:** German, Italian, Dutch, Portuguese, Swedish
- **Tier 3 (experimental):** 15 languages, including Vietnamese, Japanese,
  Korean, Portuguese (Brazil) and Chinese (Taiwan)
- **Tier 4 (minimal coverage):** 45 more, plus an "ancient" group (Latin,
  Sanskrit, Ancient Greek, Classical Arabic, Old Norse)

Regional varieties are defined in `src/langtools/dialect_overrides.py`.

## Quick Start

See [INSTALL.md](INSTALL.md) for full setup and initialization.

```bash
# Run the Barsukas editor (default: http://127.0.0.1:5555)
PYTHONPATH=src python src/barsukas/app.py

# Open an interactive shell with project imports
PYTHONPATH=src python -i src/interactive.py

# Run tests (smoke | affected | all)
./run_tests.sh smoke
```

## Repository Layout

```text
greenland/
├── src/                 # Application and tooling source code
├── api/                 # Typed HTTP client facade over the Barsukas API
├── data/                # Source corpora and versioned release data
├── audio/               # Audio research tooling (git submodule: powera/audiotools);
│                        #   production audio lives in src/audiotools
├── prompts/             # Prompt templates used by agents/tools
├── docs/                # Project documentation
├── migrations/          # Dated one-off data migrations (YYYYMMDD_*.py)
├── scripts/             # Bootstrap, wordlist import, and pre-commit check scripts
├── strings/             # Localized UI string catalogs for Barsukas
├── prod/                # Production deployment configuration
├── .githooks/           # Git hooks (pre-commit config)
├── pyproject.toml       # Python/tooling configuration
└── run_tests.sh         # Test runner entry point (smoke|affected|all)
```

## Documentation

- [OVERVIEW.md](OVERVIEW.md) — what the system does: data model, languages, data flow
- [PHILOSOPHY.md](PHILOSOPHY.md) — design and editorial principles
- [INSTALL.md](INSTALL.md) — setup, database initialization, running tests
- [CONTRIBUTING.md](CONTRIBUTING.md) — contribution guidelines
- [src/README.md](src/README.md) — source-level structure and agent list
- [docs/](docs/README.md) — design documents and API reference
- Most directories have a short README describing their contents.
