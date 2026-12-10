# ephemera

Archived code and data that is not part of any production workflow. Nothing
here is on `PYTHONPATH`, tested, or type-checked; reviving any of it means
moving it back and repairing its imports by hand.

- `2024/` and the loose files: 2024 model-evaluation artifacts
  (prompt/response/critique JSON files and related test output).
- `verbalator/`: the Verbalator LLM text-analysis tool (sarcasm, fallacies,
  PII and similar actions), archived Dec 2026. It ran only inside the
  benchmarks server and never fed Trakaido content. Layout:
  - `verbalator/`: the action framework (was `src/verbalator/`)
  - `prompts/`: its prompts (was `prompts/verbalator/`)
  - `benchmarks_verbalator/`: prompt builder and samples (was
    `src/benchmarks/verbalator/`)
  - `benchmarks_server/`: its Flask route, test, templates, and JS (were
    under `src/benchmarks/server/`)
