#!/usr/bin/env bash
# Rebuild every frequency corpus JSON (data/wordfreq/<corpus>.json).
# Usage: scripts/build_all_corpora.sh
#
# Run this after the database gains multi-word or hyphenated lemmas, forms or
# variants: each builder reads the phrase index from the database
# (--phrases-from-db), so a corpus built earlier still splits those phrases.
#
# Offline once the source caches exist (see src/wordfreq/corpora/README.md),
# makes no LLM calls, and writes only the JSON files.  It does NOT load them
# into the database; run the storage.admin steps under "After generating" in
# that README afterwards, with a backup first.
#
# Environment overrides:
#   GREENLAND_WPALH_CACHE  - WPA life-histories source dir
#                            (default: /Volumes/Dorothy Day/wpalh)
#   OANC uses constants.OANC_CACHE_DIR or $GREENLAND_OANC_CACHE.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

export GREENLAND_DISABLE_LLM=1
export PYTHONPATH=src

WPALH_SOURCE_DIR="${GREENLAND_WPALH_CACHE:-/Volumes/Dorothy Day/wpalh}"

run() {
    echo "=== $* ($(date +%H:%M:%S))"
    python "$@" --phrases-from-db
}

for c in 19th_books 20th_books religious_translated early_modern_science cooking; do
    run src/wordfreq/corpora/build_gutenberg.py --corpus "$c"
done
run src/wordfreq/corpora/build_scotus.py
run src/wordfreq/corpora/build_europarl.py
for c in openstax_science openstax_society; do
    run src/wordfreq/corpora/build_openstax.py --corpus "$c"
done
run src/wordfreq/corpora/build_wpalh.py --source-dir "$WPALH_SOURCE_DIR"
run src/wordfreq/corpora/build_oanc.py
for c in wiki_arts wiki_society wiki_linguistics wiki_physical_science \
         wiki_history wiki_math wiki_geography wiki_biology wiki_modern_life; do
    run src/wordfreq/corpora/build_wikipedia.py --corpus "$c"
done

echo "=== All corpora built ($(date +%H:%M:%S))"
