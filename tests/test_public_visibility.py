"""Shared JSON visibility stays identical at Python and SQLite boundaries."""

from __future__ import annotations

import json
import sqlite3

import pytest

from world_engine.public_visibility import (
    is_publicly_visible,
    public_visibility_sql,
)


@pytest.mark.parametrize(
    ("metadata", "expected"),
    [
        ({}, True),
        ({"visibility": None}, True),
        ({"visibility": ""}, True),
        ({"visibility": " PUBLIC "}, True),
        ({"visibility": "\tpublic\n"}, True),
        ({"visibility": "\u00a0public\u00a0"}, True),
        ({"visibility": "\u1680visible\u2003"}, True),
        ({"visibility": "\u202fpublic\u3000"}, True),
        ({"visibility": "visible"}, True),
        ({"visibility": "private"}, False),
        ({"visibility": "hidden"}, False),
        ({"visibility": " "}, False),
        ({"visibility": "\t\n"}, False),
        ({"visibility": "\u00a0"}, False),
        ({"visibility": "\u200bpublic\u200b"}, False),
        ({"visibility": False}, False),
        ({"visibility": 0}, False),
        ({"hidden": True}, False),
        ({"hidden": 1}, False),
        ({"hidden": 1.0}, False),
        ({"hidden": False}, True),
        ({"hidden": "true"}, True),
        ([], False),
        (None, False),
        ("public", False),
    ],
)
def test_python_and_sql_visibility_predicates_agree(metadata: object, expected: bool) -> None:
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE records(metadata_json TEXT NOT NULL)")
    db.execute("INSERT INTO records VALUES(?)", (json.dumps(metadata),))

    selected = db.execute(
        f"SELECT 1 FROM records WHERE {public_visibility_sql('metadata_json')}"
    ).fetchone()

    assert is_publicly_visible(metadata) is expected
    assert (selected is not None) is expected


@pytest.mark.parametrize("payload", ["{", "not-json", ""])
def test_sql_visibility_rejects_malformed_json(payload: str) -> None:
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE records(metadata_json TEXT NOT NULL)")
    db.execute("INSERT INTO records VALUES(?)", (payload,))

    assert db.execute(
        f"SELECT 1 FROM records WHERE {public_visibility_sql('metadata_json')}"
    ).fetchone() is None


def test_visibility_filter_runs_before_limit() -> None:
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE records(id TEXT PRIMARY KEY, metadata_json TEXT NOT NULL)")
    db.executemany(
        "INSERT INTO records VALUES(?,?)",
        [
            *[(f"a-hidden-{index:03}", '{"hidden":true}') for index in range(60)],
            ("b-private", '{"visibility":"private"}'),
            ("c-malformed", "{"),
            ("z-public", "{}"),
        ],
    )

    rows = db.execute(
        "SELECT id FROM records "
        f"WHERE {public_visibility_sql('records.metadata_json')} "
        "ORDER BY id LIMIT 1"
    ).fetchall()

    assert rows == [("z-public",)]


@pytest.mark.parametrize(
    "column", ["metadata_json; DROP TABLE records", "a.b.c", "metadata-json", ""]
)
def test_visibility_sql_accepts_only_static_identifiers(column: str) -> None:
    with pytest.raises(ValueError):
        public_visibility_sql(column)
