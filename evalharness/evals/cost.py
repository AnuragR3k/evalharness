"""Token accounting from ``config/cost_table.json``."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from .paths import load_json_data

_MISSING: dict[str, Any] = {}


@lru_cache(maxsize=1)
def _table() -> dict[str, Any]:
    data = load_json_data("cost_table", {})
    return data if isinstance(data, dict) else {}


def _rate(entry: dict[str, Any], aliases: tuple[str, ...]) -> float:
    for key in aliases:
        value = entry.get(key)
        if value is None:
            continue
        try:
            rate = float(value)
        except (TypeError, ValueError):
            continue
        return max(0.0, rate)
    return 0.0


def calculate_cost(tokens_in: int, tokens_out: int, model: str = "mock") -> float:
    """Return USD cost for a token pair, rounded to 6 decimal places.

    Unknown models fall back to the table's ``default`` entry (free unless
    configured otherwise). Token counts are clamped at zero.
    """
    data = _table()
    models = data.get("models", {})
    default = data.get("default", {})
    entry = models.get(model, _MISSING) if isinstance(models, dict) else _MISSING
    if not isinstance(entry, dict):
        entry = default if isinstance(default, dict) else _MISSING

    in_aliases = ("input", "input_per_million", "input_per_1m", "input_usd")
    out_aliases = ("output", "output_per_million", "output_per_1m", "output_usd")
    in_rate = _rate(entry, in_aliases)
    out_rate = _rate(entry, out_aliases)
    if entry is not default:
        base = default if isinstance(default, dict) else {}
        if not any(alias in entry for alias in in_aliases):
            in_rate = _rate(base, in_aliases)
        if not any(alias in entry for alias in out_aliases):
            out_rate = _rate(base, out_aliases)

    tin = max(0, int(tokens_in or 0))
    tout = max(0, int(tokens_out or 0))
    return round((tin * in_rate + tout * out_rate) / 1_000_000.0, 6)


def model_cost(model: str) -> tuple[float, float]:
    """Return ``(input_rate, output_rate)`` in USD per million tokens."""
    data = _table()
    models = data.get("models", {})
    entry = models.get(model, {}) if isinstance(models, dict) else {}
    if not isinstance(entry, dict):
        entry = {}
    return (
        _rate(entry, ("input", "input_per_million", "input_per_1m")),
        _rate(entry, ("output", "output_per_million", "output_per_1m")),
    )
