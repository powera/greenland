# wireword

Exporters that convert linguistic data into the WireWord JSON format consumed
by the Trakaido language-learning app.

## Layout

- `export_wireword.py` — main word/lemma exporter
- `export_wireword_sentences.py` — sentence exports with translations and
  audio metadata
- `export_wireword_conversations.py` — conversation exports
- `export_manager.py` — orchestrates exports across formats
- `generate_manifest.py` — manifest files for audio and data exports
- `generate_categorychoice.py` — category-choice metadata for the app
- `helpers.py`, `readings.py`, `text_rendering.py`, `data_models.py` —
  formatting, pronunciation/reading data, and transfer objects

## Vocabulary group names

Each exported word carries its subtype as `group_id`. Match on the pair
`(word_type, group_id)` because subtypes such as `shape` occur in multiple
parts of speech. For example, a verb with `group_id` equal to
`emotional_state` has the English label “Feelings (verbs)” at
`config.groups.verb.emotional_state.name.en` in the v2 manifest.
The manifest includes only groups found in the exported level files.
The existing `group`, `tags` and `word_files[].groups` fields stay unchanged.

Edit [group_labels/en.py](group_labels/en.py) for English. To translate,
add a sibling module with the same keys and register its `GROUP_LABELS`
in [group_labels/__init__.py](group_labels/__init__.py). Translate the
complete label, including any parenthetical examples. Omit untranslated
entries. Use the requested language when available, then English, then
the word's legacy `group` for older bundles.

Regenerate level files once to add `group_id`. After that, edits to labels
alone only require rebuilding the manifest from the existing level files.

## Similar meanings

The optional `similar_meaning_guids` array lists other senses to avoid as
multiple-choice decoys. For example, mug (`N71_020`) has
`["N08_388", "N71_018"]` for drinking glass and cup. This gives no additional
accepted answers. The client can intersect these GUIDs with its candidate pool
and handle identical translations separately.

Curate groups in Barsukas under **Similar meanings** or from a lemma overview.
Choose words close enough that any two members would make poor alternatives.
Chair, stool and bench work, as do shoe, sandal and slipper. Sharing a category
alone is insufficient. Orange and lemon, or helmet and visor, are distinct
enough to quiz together. Select the specific senses, all with the same part
of speech. Subtypes may differ.

Only `similar_meaning` groups contribute. The exporter takes the sorted union
of direct peers across groups, removes the word itself and omits empty lists.
Overlaps do not propagate. Peers may appear in other levels or be absent from
a particular language export. Release sync writes concept names and sorted
member GUIDs to `lemma_relations/similar_meaning/<pos>.jsonl`. Editorial notes
stay in the database.

## Usage

Exports are normally run through `exports.wireword.cli` or workqueue handlers.
The `agents.ungurys` entry points remain as thin compatibility wrappers.

### Regional registries and source-language coverage

`variants.json` describes regional **target** varieties, not every target/source
pair. It belongs only in `lang_<base>/generated/wireword/`. The export service
refreshes that canonical registry after exporting any variety or source in the
standard wordlists layout. Each entry's `source_languages` is discovered from
completed sibling `wireword_manifest_v2.json` files, checking their target and
source codes. Export directories without a manifest do not advertise support.
Trakaido copies this registry and the manifests with `scripts/sync-wordlists.sh`;
level content remains on the CDN.

Required coverage currently includes `es` and `es-419` from `en`, `fr`, `zh`, and
`lt` from `en`, `es`, `fr`, `zh`. Other completed source exports remain available.
Lithuanian has no regional picker and needs no `variants.json`: its source
bundles live in `lang_lt_from_<source>/generated/wireword/` (English: `lang_lt/`).
