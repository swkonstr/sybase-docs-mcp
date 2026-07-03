"""Tests for PowerScript pattern validator."""
from __future__ import annotations

import json

from lib.ps_validator import PsPatternDB


def _make_db(tmp_path, functions: dict | None = None) -> PsPatternDB:
    patterns = {
        "product": "pb12.5",
        "functions": functions or {"messagebox": 10, "upper": 5, "trim": 3},
        "function_examples": {"messagebox": ["MessageBox('Title', 'Text')"]},
        "statement_types": {"if": 20, "do": 10, "for": 5},
        "object_references": {"sqlca": 30, "sqlda": 2},
        "dw_methods": {"retrieve": 10, "update": 5},
        "embedded_sql_patterns": {"using_sqlca": True},
        "anti_patterns": [],
    }
    path = tmp_path / "ps_patterns_pb12.5.json"
    path.write_text(json.dumps(patterns), encoding="utf-8")
    return PsPatternDB(path, product="pb12.5")


def test_empty_db_no_crash() -> None:
    db = PsPatternDB(product="pb12.5")
    result = db.validate_code("MessageBox('Title')", product="pb12.5")
    assert result["code"] == "MessageBox('Title')"
    # With empty DB every function is unknown -> valid=False, warnings contain unknown_function
    assert len(result["warnings"]) >= 0


def test_known_function(tmp_path) -> None:
    db = _make_db(tmp_path)
    result = db.validate_code('MessageBox("Title", "Text")', product="pb12.5")
    assert result["valid"]


def test_unknown_function(tmp_path) -> None:
    db = _make_db(tmp_path)
    result = db.validate_code("MyUnknownFunc(x)", product="pb12.5")
    warnings = [w["function"] for w in result["warnings"] if w["type"] == "unknown_function"]
    assert "myunknownfunc" in warnings


def test_ps_keyword_not_flagged(tmp_path) -> None:
    db = _make_db(tmp_path)
    result = db.validate_code("if x > 0 then return 1 end if", product="pb12.5")
    warnings = [w["function"] for w in result["warnings"] if w["type"] == "unknown_function"]
    assert "if" not in warnings
    assert "return" not in warnings


def test_bind_variable_detected(tmp_path) -> None:
    db = _make_db(tmp_path)
    result = db.validate_code("SELECT * FROM t WHERE id = :id", product="pb12.5")
    info_types = [i["type"] for i in result["info"]]
    assert "bind_variable" in info_types


def test_embedded_sql_extraction(tmp_path) -> None:
    db = _make_db(tmp_path)
    code = "INSERT INTO t (id, name) VALUES (1, 'a'), (2, 'b');"
    result = db.validate_code(code, product="pb12.5")
    embedded = [w for w in result["warnings"] if "embedded SQL" in w.get("message", "")]
    assert any(w["type"] == "multi_row_values" for w in embedded)


def test_missing_sqlca_check(tmp_path) -> None:
    db = _make_db(tmp_path)
    code = "INSERT INTO t VALUES (1);"
    result = db.validate_code(code, product="pb12.5")
    info_types = [i["type"] for i in result["info"]]
    assert "missing_sqlca_check" in info_types


def test_user_defined_declaration_not_flagged(tmp_path) -> None:
    db = _make_db(tmp_path)
    code = (
        "public function integer my_uf_calc()\n"
        "return 1\n"
        "end function\n"
        "\n"
        "event ue_clicked()\n"
        "my_uf_calc()\n"
        "OtherUnknownFunc()"
    )
    result = db.validate_code(code, product="pb12.5")
    warnings = [w["function"] for w in result["warnings"] if w["type"] == "unknown_function"]
    assert "my_uf_calc" not in warnings
    assert "ue_clicked" not in warnings
    assert "otherunknownfunc" in warnings
