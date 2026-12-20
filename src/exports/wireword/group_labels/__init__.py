"""Learner-facing labels for the groups shipped in a Wireword bundle."""

import logging
from typing import TypedDict

from exports.wireword.group_labels import en
from exports.wireword.text_rendering import format_subtype_display_name

logger = logging.getLogger(__name__)

_TRANSLATIONS = {"en": en.GROUP_LABELS}


class GroupMetadata(TypedDict):
    name: dict[str, str]


def build_manifest_groups(
    shipped_groups: set[tuple[str, str]],
) -> dict[str, dict[str, GroupMetadata]]:
    """Keep only shipped identities and translations supplied by editors."""
    groups: dict[str, dict[str, GroupMetadata]] = {}
    for word_type, group_id in sorted(shipped_groups):
        names = {
            language: label
            for language, catalog in _TRANSLATIONS.items()
            if (label := catalog.get(word_type, {}).get(group_id))
        }
        if "en" not in names:
            logger.warning("Missing English Wireword label for %s/%s", word_type, group_id)
            names["en"] = format_subtype_display_name(group_id)
        groups.setdefault(word_type, {})[group_id] = {"name": names}
    return groups
