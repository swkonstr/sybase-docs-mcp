"""Tests for the ASE SQL pattern validator."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from lib.sql_validator import SqlPatternDB


def _make_patterns(tmp_path: Path, *, syntax: list[str] | None = None) -> SqlPatternDB:
    patterns = {
        "product": "ase15.5",
        "functions": {
            "convert": 42,
            "getdate": 30,
            "substring": 12,
        },
        "function_examples": {
            "convert": ["SELECT convert(varchar, getdate())"],
        },
        "statement_types": {
            "select": 100,
            "insert": 50,
            "update": 40,
        },
        "anti_patterns": [
            {
                "id": "multi_row_values",
                "severity": "warning",
                "description": "INSERT...VALUES with multiple row constructors requires ASE 15.7+.",
            },
        ],
    }
    sql_path = tmp_path / "sql_patterns_ase15.5.json"
    sql_path.write_text(json.dumps(patterns), encoding="utf-8")

    if syntax is not None:
        syntax_path = tmp_path / "syntax_patterns_ase15.5.json"
        syntax_path.write_text(json.dumps({"functions": syntax}), encoding="utf-8")
        return SqlPatternDB(sql_path, syntax_path=syntax_path)

    return SqlPatternDB(sql_path)


def test_empty_code_is_valid(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path)
    result = db.validate_code("  ")
    assert result["valid"]
    assert result["warnings"] == []


def test_known_function_is_valid(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path)
    result = db.validate_code("SELECT convert(varchar, getdate())")
    assert result["valid"]


def test_unknown_function_warns(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path)
    result = db.validate_code("SELECT my_unknown_func(x)")
    warnings = [w["function"] for w in result["warnings"] if w["type"] == "unknown_function"]
    assert "my_unknown_func" in warnings
    assert not result["valid"]


def test_data_types_not_flagged_as_functions(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path)
    result = db.validate_code("CREATE TABLE t (id int, name varchar(50))")
    warnings = [w["function"] for w in result["warnings"] if w["type"] == "unknown_function"]
    assert "int" not in warnings
    assert "varchar" not in warnings


def test_ddl_keywords_not_flagged_as_functions(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path)
    result = db.validate_code("CREATE INDEX i ON t(c) NONCLUSTERED")
    warnings = [w["function"] for w in result["warnings"] if w["type"] == "unknown_function"]
    assert "nonclustered" not in warnings


def test_syntax_layer_function_info(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path, syntax=["char_length", "str_replace"])
    result = db.validate_code("SELECT char_length(name), str_replace(name, 'a', 'b') FROM t")
    info_types = {i["type"] for i in result["info"]}
    assert "syntax_ref" in info_types
    assert result["valid"]


def test_multi_row_values_warning(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path)
    result = db.validate_code("INSERT INTO t VALUES (1, 'a'), (2, 'b')")
    warnings = [w["type"] for w in result["warnings"]]
    assert "multi_row_values" in warnings


def test_quoted_identifier_info(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path)
    result = db.validate_code('SELECT "col" FROM t')
    info_types = {i["type"] for i in result["info"]}
    assert "quoted_identifier" in info_types


def test_missing_go_info(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path)
    result = db.validate_code("DECLARE @x int\nSELECT @x = 1")
    info_types = {i["type"] for i in result["info"]}
    assert "missing_go" in info_types


def test_parse_error_graceful(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path)
    # sqlparse rarely raises on malformed input, so force an exception
    with patch("lib.sql_validator.sqlparse.parse", side_effect=ValueError("boom")):
        result = db.validate_code("SELECT 1")
    assert any(w["type"] == "parse_error" for w in result["warnings"])
