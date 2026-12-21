"""Single source of truth for observe-derived facts (AUDIT-20261221-001 P1-2 / H1).

Before this module, awareness.py, prompt.py and strategy.py each re-derived unit
classification from the raw observe dict and had drifted apart:

  * prompt.py combat filter missed refinery / repairBay (and Antinuke / nuke /
    Fabricator), so refineries leaked into the combat matrix;
  * `complete` missing-field semantics were opposite: awareness treated a
    missing `complete` as "built", prompt required a numeric >= 1.

Decision-layer consumers (awareness / prompt) must classify units through this
module instead of re-implementing filters.  This module is pure: no I/O, no
state, never mutates the observe dict it is given.
"""
from __future__ import annotations

from typing import Any

# Canonical structure marks (lower-case substrings matched against unit type).
BUILDING_MARKS = (
    "commandcenter", "factory", "extractor", "refinery", "turret",
    "repairbay", "wall", "bunker", "outpost", "antinuke", "nuke", "fabricator",
)
BUILDER_TYPE = "builder"

# `complete` >= this value counts as built (engine writes 0..1 progress).
COMPLETE_EPS = 0.999


def is_building(unit_type: Any) -> bool:
    """True when unit_type looks like a structure (any canonical mark)."""
    tl = str(unit_type or "").lower()
    return any(k in tl for k in BUILDING_MARKS)


def is_builder(unit_type: Any) -> bool:
    return str(unit_type or "") == BUILDER_TYPE


def progress(unit: dict[str, Any]) -> float | None:
    """Construction progress 0..1, or None when the observe row omits `complete`."""
    c = unit.get("complete")
    if c is None:
        return None
    if isinstance(c, bool):
        return 1.0 if c else 0.0
    try:
        return float(c)
    except (TypeError, ValueError):
        return None


def is_complete(unit: dict[str, Any]) -> bool:
    """Fact-only completion check. Missing `complete` counts as built (legacy
    observe rows predate the field and always described finished units)."""
    p = progress(unit)
    return True if p is None else p >= COMPLETE_EPS


def split_own(observe: dict[str, Any], player_id: Any) -> dict[str, list[dict[str, Any]]]:
    """Classify own units once; every downstream consumer reads these lists."""
    own = [u for u in (observe.get("ownedUnits") or [])
           if isinstance(u, dict) and u.get("playerId") == player_id]
    builders: list[dict[str, Any]] = []
    factories: list[dict[str, Any]] = []
    extractors: list[dict[str, Any]] = []
    combat: list[dict[str, Any]] = []
    buildings: list[dict[str, Any]] = []
    for u in own:
        t = str(u.get("type", ""))
        tl = t.lower()
        if is_builder(t):
            builders.append(u)
            continue
        if "extractor" in tl or "refinery" in tl:
            extractors.append(u)
        if "factory" in tl:
            factories.append(u)
        if is_building(t):
            buildings.append(u)
            continue
        combat.append(u)
    enemies = [e for e in (observe.get("visibleEnemies") or []) if isinstance(e, dict)]
    return {
        "own": own,
        "builders": builders,
        "factories": factories,
        "extractors": extractors,
        "combat": combat,
        "buildings": buildings,
        "enemies": enemies,
    }
