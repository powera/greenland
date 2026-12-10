# Installation & Setup

## Prerequisites

- Python 3.12+
- pip

## Environment Setup

```bash
# Install core dependencies
pip install -e .

# Install development dependencies (black, mypy, pytest)
pip install -e ".[dev]"

# Install local TTS and ML model dependencies (optional)
pip install -e ".[ml]"
```

## Submodules (Optional)

`audio/`, `data/greenland_input/`, and `data/trakaido_wordlists/` are git
submodules. Initialize them only if you need their contents:

```bash
git submodule update --init <path>
```

## Pre-commit Hooks

Enable black formatting checks on commit:

```bash
git config core.hooksPath .githooks
```

## Database Initialization

The primary database (`data/wordfreq/linguistics.sqlite`) is gitignored.
When setting up a new environment, initialize it:

```bash
PYTHONPATH=src python src/agents/pradzia.py
```

## API Keys

LLM API keys are stored in `keys/` (gitignored). Create this directory and add
key files as needed by the providers you use (OpenAI, Anthropic, Google).

## Running the Web Editor

```bash
# Start Barsukas (web server + workqueue worker) on port 5555
src/barsukas/launch.sh
```

Access at `http://127.0.0.1:5555`. Use `launch.sh` rather than running
`app.py` directly: its loop is what brings Barsukas back after a restart from
the Settings page.

## Running Tests

```bash
# Import and Barsukas-startup checks (~1s); run frequently
./run_tests.sh smoke

# Tests covering the directories you changed; the normal check after a change
./run_tests.sh affected

# Everything (~45s); run once, after black and mypy, before pushing
./run_tests.sh all
```

`affected` maps changed directories to test directories through
`src/tests/affected_map.py`. Extra arguments are passed through to pytest, so
you can narrow a run:

```bash
# Specific directory
./run_tests.sh all src/tests/wordfreq

# Specific file
./run_tests.sh all src/tests/wordfreq/test_storage.py

# By keyword, stopping at the first failure
./run_tests.sh all -k combined_rank -x
```

## Running Agents

All agents are run from the repo root with `PYTHONPATH=src`:

```bash
# Check mode (read-only)
PYTHONPATH=src python src/agents/voras.py --mode coverage

# Fix mode (make changes)
PYTHONPATH=src python src/agents/dramblys.py --fix --limit 20

# Dry run (preview changes)
PYTHONPATH=src python src/agents/sernas.py --dry-run
```

## Interactive Shell

```bash
PYTHONPATH=src python -i src/interactive.py
# Provides: cl (LinguisticClient), session
```

## Code Style

- **Black:** `black --line-length 100 src/`
- **Mypy:** `mypy src/` (type hints required on all new code)
- **Imports:** Absolute imports only (e.g., `from agents.common_args import ...`)

## Gitignored Data Files

These are not checked in and must be initialized or copied:

- `keys/` - API keys
- `data/wordfreq/linguistics.sqlite` - Linguistics database
- `src/clients/data/batch_tracking.sqlite` - Batch tracking

## Key Path Constants

All important paths are defined in `src/constants.py`:

| Constant | Path |
|----------|------|
| `SRC_DIR` | `src/` |
| `PROJECT_ROOT` | Repository root |
| `WORDFREQ_DB_PATH` | `data/wordfreq/linguistics.sqlite` |
| `KEY_DIR` | `keys/` |
| `OUTPUT_DIR` | `../greenland_output` |
