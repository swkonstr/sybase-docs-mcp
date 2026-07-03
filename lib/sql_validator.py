from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import sqlparse

from lib.paths import sql_patterns_path, syntax_patterns_path
from lib.pattern_constants import NOT_FUNCTIONS as _NOT_FUNCTIONS
from lib.pattern_db import BasePatternDB
from lib.sql_parser_utils import extract_functions


class SqlPatternDB(BasePatternDB):
    """ASE SQL pattern database extracted from Sybase documentation.

    Two-layer function lookup:
      1. Code patterns (functions seen in documentation code examples).
      2. Syntax patterns (functions documented in Syntax reference sections).
    """

    def __init__(
        self,
        patterns_path: Path | None = None,
        product: str = "ase15.5",
        syntax_path: Path | None = None,
    ):
        super().__init__(patterns_path, product, syntax_path)

    def _default_patterns_path(self, product: str) -> Path:
        return sql_patterns_path(product)

    def _default_syntax_path(self, product: str) -> Path:
        return syntax_patterns_path(product)

    def validate_code(self, code: str, product: str = "ase15.5") -> dict[str, Any]:
        result: dict[str, Any] = {
            "code": code,
            "product": product,
            "valid": True,
            "warnings": [],
            "info": [],
        }
        if not code.strip():
            return result

        try:
            parsed = sqlparse.parse(code)
        except Exception as exc:
            result["warnings"].append({
                "type": "parse_error",
                "message": f"Parse error: {exc}",
            })
            return result

        if not parsed:
            return result

        for stmt in parsed:
            self._check_statement(stmt, result)
        self._check_raw_code(code, result)

        result["valid"] = len(result["warnings"]) == 0
        return result

    def _check_statement(self, stmt: sqlparse.sql.Statement, result: dict) -> None:
        functions = set(extract_functions(str(stmt)))
        for func in sorted(functions):
            if func in _NOT_FUNCTIONS:
                continue
            if func in self.functions:
                # Layer 1: found in code examples
                continue
            if func in self.syntax_functions:
                # Layer 2: found in syntax reference sections
                result["info"].append({
                    "type": "syntax_ref",
                    "function": func,
                    "message": f"Function '{func}' documented in syntax reference",
                })
                continue
            # Not found in either layer
            examples = self.function_examples.get(func, [])
            suffix = f" e.g. {examples[0]}" if examples else ""
            result["warnings"].append({
                "type": "unknown_function",
                "function": func,
                "message": (
                    f"Function '{func}' is not documented in "
                    f"Sybase ASE {result['product']}{suffix}"
                ),
            })

        if self.statement_types:
            stmt_type = stmt.get_type().lower()
            if stmt_type not in self.statement_types and stmt_type not in ("unknown", ""):
                result["info"].append({
                    "type": "unknown_statement",
                    "statement": stmt.get_type(),
                    "message": (
                        f"Statement type '{stmt.get_type()}' "
                        "not found in documentation examples"
                    ),
                })

    def _check_raw_code(self, code: str, result: dict) -> None:
        self._check_multi_row_values(code, result)
        self._check_quoted_identifiers(code, result)
        self._check_missing_go(code, result)

    _MULTI_ROW_RE = re.compile(r"\bvalues\s*\([^)]+\)\s*,\s*\(", re.IGNORECASE)

    def _check_multi_row_values(self, sql: str, result: dict) -> None:
        if self._MULTI_ROW_RE.search(sql):
            result["warnings"].append({
                "type": "multi_row_values",
                "message": "INSERT...VALUES with multiple row constructors requires ASE 15.7+. "
                "Use separate INSERT statements for ASE 15.5 compatibility.",
            })

    _QUOTED_ID_RE = re.compile(r'"([^"]+)"')

    def _check_quoted_identifiers(self, sql: str, result: dict) -> None:
        quoted = self._QUOTED_ID_RE.findall(sql)
        if quoted:
            result["info"].append({
                "type": "quoted_identifier",
                "identifiers": quoted,
                "message": f"Quoted identifiers detected: {quoted}. "
                "Requires SET QUOTED_IDENTIFIER ON.",
            })

    _SELECT_VAR_RE = re.compile(r"^\s*select\s+@", re.IGNORECASE | re.MULTILINE)

    def _check_missing_go(self, sql: str, result: dict) -> None:
        lines = sql.strip().split("\n")
        for i, line in enumerate(lines):
            stripped = line.strip()
            if self._SELECT_VAR_RE.match(stripped) and i > 0:
                prev = lines[i - 1].strip().lower()
                if prev != "go" and not prev.startswith("--"):
                    result["info"].append({
                        "type": "missing_go",
                        "message": (
                            f"Line {i + 1}: 'SELECT @...' may need "
                            "a preceding 'GO' in isql to produce output."
                        ),
                    })
                    break
