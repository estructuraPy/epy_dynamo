"""The bundled ``_config`` entries, read through the suite's one store.

``_config`` holds one plural folder per category (``_settings``,
``_catalogs``). The store (owned by ``epy_kepygit``) discovers the entries
by scanning, applies the user's key-level overlay and refuses a missing or
malformed entry by name. Nothing is read at import time.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from epy_kepygit.epy_suite_connect import ConfigEntryError, ConfigStore

__all__ = [
    "STORE",
    "ConfigEntryError",
    "clear_config_caches",
    "config_catalogue",
    "config_categories",
    "config_schema",
    "list_config",
    "read_config",
    "remove_config",
    "reset_config",
    "set_config_value",
    "settings",
    "template",
    "user_config_home",
    "write_config",
]

STORE = ConfigStore(
    "epy_dynamo", Path(__file__).resolve().parents[2] / "_config"
)

list_config = STORE.list_config
read_config = STORE.read_config
write_config = STORE.write_config
set_config_value = STORE.set_config_value
reset_config = STORE.reset_config
remove_config = STORE.remove_config
config_categories = STORE.categories
config_catalogue = STORE.catalogue
config_schema = STORE.config_schema
user_config_home = STORE.user_home
clear_config_caches = STORE.clear_caches

_SETTINGS_ENTRY = ("_settings", "settings")
_TEMPLATE_ENTRY = ("_catalogs", "pipeline")


def settings() -> dict[str, Any]:
    """Return the bundled application defaults."""
    return read_config(*_SETTINGS_ENTRY)


def template() -> dict[str, Any]:
    """Return the bundled default pipeline document."""
    return read_config(*_TEMPLATE_ENTRY)
