"""Shared public-visibility checks for JSON metadata.

Visibility is intentionally the only concern here.  Callers remain responsible
for locality, liveness, ownership, access, and any domain-specific availability
rules.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_PUBLIC_VISIBILITY_VALUES = frozenset({"public", "visible"})
# Explicitly mirror Python's established ``str.strip`` whitespace set.  SQLite
# ``trim`` otherwise removes only U+0020, which made Python and SQL disagree for
# tabs, newlines, and Unicode spaces around an otherwise public value.
_VISIBILITY_WHITESPACE = (
    "\u0009\u000a\u000b\u000c\u000d"
    "\u001c\u001d\u001e\u001f"
    "\u0020\u0085\u00a0\u1680"
    "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000"
)
_SQL_VISIBILITY_WHITESPACE = " || ".join(
    f"char({ord(character)})" for character in _VISIBILITY_WHITESPACE
)
_SQL_COLUMN = re.compile(
    r"(?:[A-Za-z_][A-Za-z0-9_]*\.)?[A-Za-z_][A-Za-z0-9_]*\Z"
)


def is_publicly_visible(metadata: Any) -> bool:
    """Return whether one decoded metadata object is explicitly public-safe.

    Missing or null visibility retains the established public default.  A JSON
    numeric ``1`` is treated like JSON ``true`` for ``hidden`` so this check
    agrees with SQLite's JSON scalar comparison used by list queries.
    """

    if not isinstance(metadata, Mapping):
        return False
    if metadata.get("hidden") == 1:
        return False
    visibility = metadata.get("visibility")
    if visibility is None or visibility == "":
        visibility = "public"
    return (
        isinstance(visibility, str)
        and visibility.strip(_VISIBILITY_WHITESPACE).lower()
        in _PUBLIC_VISIBILITY_VALUES
    )


def animal_actor(stats: Any) -> bool:
    return isinstance(stats, Mapping) and (
        stats.get("wilderness_creature") is True or isinstance(stats.get("animal_husbandry"), Mapping)
    )


PERSON_STATS_SQL = """CASE WHEN json_valid(stats_json) THEN
    json_type(stats_json,'$.wilderness_creature') IS NOT 'true'
    AND json_type(stats_json,'$.animal_husbandry') IS NOT 'object' ELSE 0 END"""


def public_location(metadata: Any) -> bool:
    """Only locations use the generated map's public visibility marker."""
    return (
        isinstance(metadata, Mapping)
        and metadata.get("hidden") != 1
        and metadata.get("private") != 1
        and (is_publicly_visible(metadata)
             or str(metadata.get("visibility") or "").strip().lower() == "public_map")
    )


def public_road(metadata: Any) -> bool:
    """Only disclosed links can participate in an actor's route or exit list."""
    return is_publicly_visible(metadata) and metadata.get("private") != 1


def public_visibility_sql(json_column: str) -> str:
    """Build the SQLite predicate equivalent of :func:`is_publicly_visible`.

    ``json_column`` must be a static bare or once-qualified SQL identifier.  The
    returned expression rejects invalid/scalar JSON before inspecting paths and
    is intended to be placed in ``WHERE`` before an ``ORDER BY ... LIMIT``.
    """

    if not isinstance(json_column, str) or _SQL_COLUMN.fullmatch(json_column) is None:
        raise ValueError("json_column must be a bare or qualified SQL identifier")
    column = json_column
    return f"""(
        CASE
          WHEN json_valid({column}) = 1 AND json_type({column}) = 'object' THEN
            CASE
              WHEN COALESCE(json_extract({column}, '$.hidden'), 0) = 1 THEN 0
              WHEN (
                CASE
                  WHEN json_type({column}, '$.visibility') IS NULL
                    OR json_type({column}, '$.visibility') = 'null'
                    THEN 'public'
                  WHEN json_type({column}, '$.visibility') = 'text'
                    THEN lower(trim(
                      COALESCE(
                        NULLIF(json_extract({column}, '$.visibility'), ''),
                        'public'
                      ),
                      {_SQL_VISIBILITY_WHITESPACE}
                    ))
                  ELSE ''
                END
              ) IN ('public', 'visible') THEN 1
              ELSE 0
            END
          ELSE 0
        END
      ) = 1"""
