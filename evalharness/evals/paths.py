"""Locate and load the JSON data files shipped in the project's ``config/`` dir.

Paths come from the shared :class:`~evalharness.config.Settings` (and can therefore
be overridden with ``EH_*_PATH`` env vars).  Everything here degrades gracefully
when a file is missing so importing this package never depends on config data.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

# evals/paths.py -> evals -> evalharness package -> project root
_PROJECT_ROOT = Path(__file__).resolve().parents[2]

_DEFAULT_PATHS: dict[str, str] = {
    "pii_patterns": "config/pii_patterns.json",
    "claims_lexicon": "config/claims_lexicon.json",
    "cost_table": "config/cost_table.json",
}


def resolve_data_path(name: str) -> Path:
    """Return the best existing path for a named config file.

    Relative settings paths are interpreted against the project root first and
    the current working directory second.  If nothing exists, the project-root
    candidate is returned so error messages point somewhere useful.
    """
    default = _DEFAULT_PATHS.get(name, f"config/{name}.json")
    configured = default
    try:
        from ..config import get_settings

        configured = getattr(get_settings(), f"{name}_path", default) or default
    except Exception:  # noqa: BLE001, S110 - settings may be unavailable at import time
        pass

    candidate = Path(configured).expanduser()
    if candidate.is_absolute():
        candidates = [candidate]
    else:
        candidates = [_PROJECT_ROOT / candidate, Path.cwd() / candidate, candidate]

    for path in candidates:
        if path.is_file():
            return path
    return candidates[0]


_MISSING = object()


@lru_cache(maxsize=8)
def _load_cached(name: str) -> Any:
    try:
        with resolve_data_path(name).open(encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError, TypeError):
        return _MISSING


def load_json_data(name: str, default: Any | None = None) -> Any:
    """Load a JSON config file, returning ``default`` on any read/parse error."""
    value = _load_cached(name)
    empty: Any = {} if default is None else default
    return empty if value is _MISSING else value
