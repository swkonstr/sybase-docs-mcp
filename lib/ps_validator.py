"""PowerScript pattern validator with embedded SQL support."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from lib.paths import ps_patterns_path
from lib.pattern_constants import PS_KEYWORDS as _PS_KEYWORDS


class PsPatternDB:
    """PowerScript pattern database.

    Two-layer function lookup:
      1. Code patterns (functions seen in documentation code examples).
      2. Syntax patterns (functions documented in Syntax reference sections).
    """

    def __init__(self, patterns_path: Path | None = None, product: str = "pb12.5",
                 syntax_patterns_path: Path | None = None):
        self.functions: dict[str, int] = {}
        self.function_examples: dict[str, list[str]] = {}
        self.statement_types: dict[str, int] = {}
        self.object_references: dict[str, int] = {}
        self.dw_methods: dict[str, int] = {}
        self.embedded_sql_patterns: dict[str, Any] = {}
        self.anti_patterns: list[dict] = []
        self.product: str = product
        self.syntax_functions: set[str] = set()
        self.syntax_dw_methods: set[str] = set()

        if patterns_path is not None:
            self.load(patterns_path)
        else:
            prod_path = ps_patterns_path(product)
            if prod_path.exists():
                self.load(prod_path)

        if syntax_patterns_path is not None:
            self.load_syntax(syntax_patterns_path)
        else:
            sp = Path(__file__).parent.parent / "docs" / f"syntax_patterns_{product}.json"
            if sp.exists():
                self.load_syntax(sp)

    def load(self, patterns_path: Path) -> None:
        data = json.loads(patterns_path.read_text(encoding="utf-8"))
        self.functions = data.get("functions", {})
        self.function_examples = data.get("function_examples", {})
        self.statement_types = data.get("statement_types", {})
        self.object_references = data.get("object_references", {})
        self.dw_methods = data.get("dw_methods", {})
        self.embedded_sql_patterns = data.get("embedded_sql_patterns", {})
        self.anti_patterns = data.get("anti_patterns", [])
        self.product = data.get("product", self.product)

    def load_syntax(self, syntax_path: Path) -> None:
        if not syntax_path.exists():
            return
        data = json.loads(syntax_path.read_text(encoding="utf-8"))
        # Normalize to lowercase (validator uses lowercase lookup)
        self.syntax_functions = {f.lower() for f in data.get("functions", [])}
        # DW methods from syntax reference (dwref Chapter 8)
        self.syntax_dw_methods = {m.lower() for m in data.get("dw_methods", [])}

    def validate_code(self, code: str, product: str = "pb12.5") -> dict[str, Any]:
        result: dict[str, Any] = {
            "code": code,
            "product": product,
            "valid": True,
            "warnings": [],
            "info": [],
        }
        if not code.strip():
            return result

        # Strip comments and string literals before validation
        from lib.ps_lexer import strip_all
        cleaned = strip_all(code)

        self._validate_ps(cleaned, result)

        # Embedded SQL extraction uses ORIGINAL code (strings may contain SQL)
        embedded_sqls = self._extract_embedded_sql(code)
        if embedded_sqls:
            self._validate_embedded_sqls(embedded_sqls, result)

        result["valid"] = len(result["warnings"]) == 0
        return result

    # -- PS validation -------------------------------------------------

    def _validate_ps(self, code: str, result: dict) -> None:
        self._check_functions(code, result)
        self._check_statement_type(code, result)
        self._check_bind_vars(code, result)
        self._check_dw_methods(code, result)
        self._check_object_refs(code, result)
        self._check_sqlca(code, result)

    _FUNCTION_RE = re.compile(r"(?<![\w.])([A-Za-z_]\w+)\s*\(")

    # Function/subroutine declaration: public function <ret> <name>(
    # or: public subroutine <name>(
    _DECL_RE = re.compile(
        r"\b(?:public|private|protected|global|local)\s+"
        r"(?:function\s+\w+\s+|subroutine\s+)"
        r"(\w+)\s*\(",
        re.IGNORECASE,
    )
    # Event declaration: event <name>(  (not event post/trigger <name>)
    _EVENT_DECL_RE = re.compile(
        r"\bevent\s+(\w+)\s*\(",
        re.IGNORECASE,
    )

    def _extract_decl_names(self, code: str) -> set[str]:
        """Extract function/subroutine/event declaration names.

        These are definitions, not calls — must be excluded from
        unknown_function checks to avoid false positives.
        """
        names: set[str] = set()
        for m in self._DECL_RE.finditer(code):
            names.add(m.group(1).lower())
        for m in self._EVENT_DECL_RE.finditer(code):
            names.add(m.group(1).lower())
        return names

    def _check_functions(self, code: str, result: dict) -> None:
        decl_names = self._extract_decl_names(code)
        for match in self._FUNCTION_RE.finditer(code):
            name = match.group(1).lower()
            if name in _PS_KEYWORDS:
                continue
            if name in decl_names:
                continue
            if name in self.functions:
                # Layer 1: found in code examples
                continue
            if name in self.syntax_functions:
                # Layer 2: found in syntax reference sections
                result["info"].append({
                    "type": "syntax_ref",
                    "function": name,
                    "message": f"Function '{name}' documented in syntax reference",
                })
                continue
            # Not found in either layer
            examples = self.function_examples.get(name, [])
            suffix = f" e.g. {examples[0]}" if examples else ""
            result["warnings"].append({
                "type": "unknown_function",
                "function": name,
                "message": (
                    f"Function '{name}' is not documented in "
                    f"{result['product']} code examples{suffix}"
                ),
            })

    def _check_statement_type(self, code: str, result: dict) -> None:
        if not self.statement_types:
            return
        first_word = code.strip().split()[0].lower() if code.strip() else ""
        if first_word and first_word not in _PS_KEYWORDS and first_word not in self.statement_types:
                result["info"].append({
                    "type": "unknown_statement",
                    "statement": first_word,
                    "message": (
                        f"Statement type '{first_word}' not found "
                        f"in {result['product']} documentation examples"
                    ),
                })

    _BIND_VAR_RE = re.compile(r":[A-Za-z_]\w*")

    def _check_bind_vars(self, code: str, result: dict) -> None:
        bind_vars = self._BIND_VAR_RE.findall(code)
        if bind_vars:
            result["info"].append({
                "type": "bind_variable",
                "bind_vars": sorted(set(bind_vars)),
                "message": f"Bind variables used: {', '.join(sorted(set(bind_vars)))}",
            })

    _DW_CALL_RE = re.compile(r"\.(\w+)\s*\(")

    def _check_dw_methods(self, code: str, result: dict) -> None:
        if not self.dw_methods and not self.syntax_dw_methods:
            return
        for match in self._DW_CALL_RE.finditer(code):
            method = match.group(1).lower()
            if method in self.dw_methods:
                result["info"].append({
                    "type": "dw_method",
                    "method": method,
                    "message": f"DataWindow method '{method}' used",
                })
            elif method in self.syntax_dw_methods:
                result["info"].append({
                    "type": "dw_method_syntax_ref",
                    "method": method,
                    "message": f"DataWindow method '{method}' documented in syntax reference",
                })

    _OBJECT_REF_RE = re.compile(r"\b(SQLCA|SQLDA|SQLSA)\b", re.IGNORECASE)

    def _check_object_refs(self, code: str, result: dict) -> None:
        if not self.object_references:
            return
        for match in self._OBJECT_REF_RE.finditer(code):
            obj = match.group(0).upper()
            if obj.lower() in self.object_references:
                result["info"].append({
                    "type": "object_reference",
                    "object": obj,
                    "message": f"Transaction object '{obj}' referenced",
                })

    _DML_RE = re.compile(r"\b(INSERT|UPDATE|DELETE)\b", re.IGNORECASE)
    _SQLCA_CHECK_RE = re.compile(r"SQLCA\.SQLCode", re.IGNORECASE)

    def _check_sqlca(self, code: str, result: dict) -> None:
        if self._DML_RE.search(code) and not self._SQLCA_CHECK_RE.search(code):
            result["info"].append({
                "type": "missing_sqlca_check",
                "message": (
                    "DML statement found without SQLCA.SQLCode check. "
                    "Recommended after embedded SQL."
                ),
            })

    # -- Embedded SQL extraction & validation --------------------------

    _EMBEDDED_SQL_RE = re.compile(
        r"(SELECT\b.*?\bINTO\b.*?;"
        r"|INSERT\b.*?;"
        r"|UPDATE\b.*?;"
        r"|DELETE\b.*?;"
        r"|DECLARE\b.*?CURSOR\b.*?;"
        r"|PREPARE\b.*?FROM\b.*?;"
        r"|EXECUTE\s+IMMEDIATE\b.*?;)",
        re.IGNORECASE | re.DOTALL,
    )
    _USING_RE = re.compile(r"\s+USING\s+\w+(?:\s*,\s*\w+)*\s*;?\s*$", re.IGNORECASE)
    _BIND_STRIP_RE = re.compile(r":([A-Za-z_]\w*)")

    def _extract_embedded_sql(self, code: str) -> list[str]:
        sqls: list[str] = []
        for match in self._EMBEDDED_SQL_RE.finditer(code):
            sql_text = match.group(0)
            sql_text = self._USING_RE.sub("", sql_text)
            sql_text = sql_text.rstrip(";")
            sql_text = sql_text.strip()
            if sql_text:
                sqls.append(sql_text)
        return sqls

    def _validate_embedded_sqls(self, sqls: list[str], result: dict) -> None:
        from lib.sql_validator import SqlPatternDB

        sql_db = SqlPatternDB(product="ase15.5")
        for snippet in sqls:
            clean = self._BIND_STRIP_RE.sub(r"\1", snippet)
            sql_result = sql_db.validate_code(clean, product="ase15.5")
            for w in sql_result.get("warnings", []):
                w["message"] = f"[embedded SQL] {w['message']}"
                w["embedded_sql"] = snippet
                result["warnings"].append(w)
            for i in sql_result.get("info", []):
                i["message"] = f"[embedded SQL] {i['message']}"
                i["embedded_sql"] = snippet
                result["info"].append(i)
