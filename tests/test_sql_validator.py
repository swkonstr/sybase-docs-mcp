"""Tests for the ASE SQL pattern validator."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from lib.sql_validator import SqlPatternDB


def _make_alien_dialect(tmp_path: Path) -> Path:
    """Create a minimal alien-dialect blacklist for tests."""
    alien = {
        "product": "ase15.5",
        "functions": {
            "try_cast": {"dialect": "mssql", "message": "TRY_CAST is MSSQL-only"},
            "iif": {"dialect": "mssql", "message": "IIF is MSSQL-only"},
            "nvl": {"dialect": "oracle", "message": "NVL is Oracle-only"},
        },
        "statements": {
            "merge": {"dialect": "mssql", "message": "MERGE is MSSQL-only"},
        },
        "clauses": {
            "offset_fetch": {
                "dialect": "mssql",
                "pattern": (
                    "\\bOFFSET\\s+\\d+\\s+ROWS\\b.*?"
                    "\\bFETCH\\s+(?:FIRST|NEXT)\\s+\\d+\\s+ROWS\\b"
                ),
                "message": "OFFSET ... FETCH is MSSQL-only",
            },
            "top_parens": {
                "dialect": "mssql",
                "pattern": "\\bTOP\\s*\\(\\s*\\d+\\s*\\)",
                "message": "TOP (n) is MSSQL-only",
            },
            "dual_table": {
                "dialect": "oracle",
                "pattern": "\\bFROM\\s+DUAL\\b",
                "message": "DUAL is Oracle-only",
            },
        },
        "types": {
            "datetime2": {
                "dialect": "mssql",
                "pattern": "\\bdatetime2\\b",
                "message": "datetime2 is MSSQL-only",
            },
        },
        "schemas": {
            "sys_tables": {
                "dialect": "mssql",
                "pattern": "\\bsys\\.tables\\b",
                "message": "sys.tables is MSSQL-only",
            },
        },
    }
    alien_path = tmp_path / "alien_dialect_ase15.5.json"
    alien_path.write_text(json.dumps(alien), encoding="utf-8")
    return alien_path


def _make_patterns(
    tmp_path: Path,
    *,
    syntax: list[str] | None = None,
    alien_path: Path | None = None,
) -> SqlPatternDB:
    patterns = {
        "product": "ase15.5",
        "functions": {
            "convert": 42,
            "getdate": 30,
            "substring": 12,
            "datediff": 5,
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
        return SqlPatternDB(sql_path, syntax_path=syntax_path, alien_path=alien_path)

    return SqlPatternDB(sql_path, alien_path=alien_path)


def test_empty_code_is_valid(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path)
    result = db.validate_code("  ")
    assert result["valid"]
    assert result["errors"] == []
    assert result["warnings"] == []


def test_known_function_is_valid(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path)
    result = db.validate_code("SELECT convert(varchar, getdate())")
    assert result["valid"]
    assert result["errors"] == []


def test_unknown_function_warns_but_stays_valid(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path)
    result = db.validate_code("SELECT my_unknown_func(x)")
    warnings = [w["function"] for w in result["warnings"] if w["type"] == "unknown_function"]
    assert "my_unknown_func" in warnings
    # Unknown functions are soft warnings only; they may be user-defined procs.
    assert result["valid"]
    assert result["errors"] == []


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


# -- Alien-dialect (hard error) tests ------------------------------------


def test_alien_mssql_function_error(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path, alien_path=_make_alien_dialect(tmp_path))
    result = db.validate_code("SELECT TRY_CAST(x AS int) FROM t")
    errors = [e for e in result["errors"] if e["type"] == "alien_dialect"]
    assert any(e["construct"] == "try_cast" and e["dialect"] == "mssql" for e in errors)
    assert not result["valid"]


def test_alien_merge_statement_error(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path, alien_path=_make_alien_dialect(tmp_path))
    result = db.validate_code(
        "MERGE INTO t USING s ON t.id = s.id WHEN MATCHED THEN UPDATE SET t.x = 1"
    )
    errors = [e for e in result["errors"] if e["type"] == "alien_dialect"]
    assert any(e["construct"] == "merge" for e in errors)
    assert not result["valid"]


def test_alien_offset_fetch_error(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path, alien_path=_make_alien_dialect(tmp_path))
    result = db.validate_code("SELECT * FROM t ORDER BY id OFFSET 10 ROWS FETCH NEXT 5 ROWS ONLY")
    errors = [e for e in result["errors"] if e["type"] == "alien_dialect"]
    assert any(e["construct"] == "offset_fetch" for e in errors)
    assert not result["valid"]


def test_alien_top_parens_error(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path, alien_path=_make_alien_dialect(tmp_path))
    result = db.validate_code("SELECT TOP (10) * FROM t")
    errors = [e for e in result["errors"] if e["type"] == "alien_dialect"]
    assert any(e["construct"] == "top_parens" for e in errors)
    assert not result["valid"]


def test_alien_oracle_dual_error(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path, alien_path=_make_alien_dialect(tmp_path))
    result = db.validate_code("SELECT SYSDATE FROM DUAL")
    errors = [e for e in result["errors"] if e["type"] == "alien_dialect"]
    constructs = {e["construct"] for e in errors}
    assert "dual_table" in constructs
    assert not result["valid"]


def test_alien_type_error(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path, alien_path=_make_alien_dialect(tmp_path))
    result = db.validate_code("CREATE TABLE t (x datetime2)")
    errors = [e for e in result["errors"] if e["type"] == "alien_dialect"]
    assert any(e["construct"] == "datetime2" for e in errors)
    assert not result["valid"]


def test_alien_schema_error(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path, alien_path=_make_alien_dialect(tmp_path))
    result = db.validate_code("SELECT * FROM sys.tables")
    errors = [e for e in result["errors"] if e["type"] == "alien_dialect"]
    assert any(e["construct"] == "sys_tables" for e in errors)
    assert not result["valid"]


def test_user_defined_function_is_warning_not_error(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path, alien_path=_make_alien_dialect(tmp_path))
    result = db.validate_code("SELECT dbo.my_cleanup_proc()")
    assert result["valid"]
    assert result["errors"] == []
    warnings = [w["function"] for w in result["warnings"] if w["type"] == "unknown_function"]
    assert "my_cleanup_proc" in warnings


def test_did_you_mean_suggestion(tmp_path: Path) -> None:
    db = _make_patterns(tmp_path)
    result = db.validate_code("SELECT datedif(c1, c2)")
    warnings = [w for w in result["warnings"] if w["type"] == "unknown_function"]
    assert warnings
    assert warnings[0].get("did_you_mean") == "datediff"
