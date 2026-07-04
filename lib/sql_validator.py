from __future__ import annotations

import difflib
import functools
import json
import re
from pathlib import Path
from typing import Any

import sqlparse

from lib.paths import alien_dialect_path, sql_patterns_path, syntax_patterns_path
from lib.pattern_constants import NOT_FUNCTIONS as _NOT_FUNCTIONS
from lib.pattern_db import BasePatternDB
from lib.sql_parser_utils import extract_functions


class SqlPatternDB(BasePatternDB):
    """ASE SQL pattern database extracted from Sybase documentation.

    Two-layer function lookup:
      1. Code patterns (functions seen in documentation code examples).
      2. Syntax patterns (functions documented in Syntax reference sections).

    Plus an alien-dialect blacklist: constructs known to exist in MSSQL,
    Oracle, PostgreSQL or MySQL but absent from ASE 15.5. These are reported
    as hard ``errors`` (they make ``valid`` False). Unknown functions that
    are not in any blacklist are reported as soft ``warnings``; they may be
    user-defined stored procedures and do not affect ``valid``.
    """

    def __init__(
        self,
        patterns_path: Path | None = None,
        product: str = "ase15.5",
        syntax_path: Path | None = None,
        alien_path: Path | None = None,
    ):
        super().__init__(patterns_path, product, syntax_path)
        self.alien_functions: dict[str, dict[str, Any]] = {}
        self.alien_statements: dict[str, dict[str, Any]] = {}
        self.alien_clauses: list[tuple[str, re.Pattern[str], dict[str, Any]]] = []
        self.alien_types: list[tuple[str, re.Pattern[str], dict[str, Any]]] = []
        self.alien_schemas: list[tuple[str, re.Pattern[str], dict[str, Any]]] = []
        self._load_alien(alien_path)

    def _default_patterns_path(self, product: str) -> Path:
        return sql_patterns_path(product)

    def _default_syntax_path(self, product: str) -> Path:
        return syntax_patterns_path(product)

    def _default_alien_path(self, product: str) -> Path:
        return alien_dialect_path(product)

    def _load_alien(self, alien_path: Path | None) -> None:
        """Load and compile the alien-dialect blacklist."""
        if alien_path is None:
            alien_path = self._default_alien_path(self.product)
        if not alien_path.exists():
            return
        data = json.loads(alien_path.read_text(encoding="utf-8"))
        self.alien_functions = {
            name.lower(): meta for name, meta in data.get("functions", {}).items()
        }
        self.alien_statements = {
            name.lower(): meta for name, meta in data.get("statements", {}).items()
        }
        self.alien_clauses = self._compile_alien_patterns(data.get("clauses", {}))
        self.alien_types = self._compile_alien_patterns(data.get("types", {}))
        self.alien_schemas = self._compile_alien_patterns(data.get("schemas", {}))

    @staticmethod
    def _compile_alien_patterns(
        patterns: dict[str, dict[str, Any]]
    ) -> list[tuple[str, re.Pattern[str], dict[str, Any]]]:
        compiled: list[tuple[str, re.Pattern[str], dict[str, Any]]] = []
        for rule_id, meta in patterns.items():
            pattern = meta.get("pattern")
            if not pattern:
                continue
            compiled.append(
                (rule_id, re.compile(pattern, re.IGNORECASE | re.DOTALL), meta)
            )
        return compiled

    @functools.cached_property
    def _all_known_function_names(self) -> list[str]:
        """Return sorted list of documented ASE function names for did-you-mean."""
        names = set(self.functions.keys()) | self.syntax_functions
        names -= _NOT_FUNCTIONS
        return sorted(names)

    def validate_code(self, code: str, product: str | None = None) -> dict[str, Any]:
        product = product or "ase15.5"
        result: dict[str, Any] = {
            "code": code,
            "product": product,
            "valid": True,
            "errors": [],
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

        all_funcs = extract_functions(code)
        self._check_alien_dialect(code, parsed, all_funcs, result)
        for stmt in parsed:
            self._check_statement(stmt, all_funcs, result)
        self._check_raw_code(code, result)

        result["valid"] = len(result["errors"]) == 0
        return result

    def _check_alien_dialect(
        self,
        code: str,
        parsed: tuple[sqlparse.sql.Statement, ...],
        all_funcs: list[str],
        result: dict,
    ) -> None:
        """Detect constructs from other SQL dialects and emit hard errors."""
        # Function-level alien constructs
        if self.alien_functions:
            funcs = set(all_funcs)
            for func in sorted(funcs):
                meta = self.alien_functions.get(func)
                if meta is not None:
                    self._add_alien_error(result, "function", func, meta)

        # Statement-level alien constructs
        for stmt in parsed:
            keyword = self._statement_keyword(stmt)
            if keyword:
                meta = self.alien_statements.get(keyword)
                if meta is not None:
                    self._add_alien_error(result, "statement", keyword, meta)

        # Regex-level alien constructs
        for category, patterns in (
            ("clause", self.alien_clauses),
            ("type", self.alien_types),
            ("schema", self.alien_schemas),
        ):
            seen: set[str] = set()
            for rule_id, pattern, meta in patterns:
                if rule_id in seen:
                    continue
                if pattern.search(code):
                    seen.add(rule_id)
                    self._add_alien_error(result, category, rule_id, meta)

    @staticmethod
    def _statement_keyword(stmt: sqlparse.sql.Statement) -> str | None:
        """Return the first keyword/token of a statement in lowercase."""
        for token in stmt.tokens:
            if token.is_whitespace:
                continue
            value = str(token).strip()
            if value:
                # If the first token is a grouped construct, try its first child.
                if hasattr(token, "tokens"):
                    for child in token.tokens:
                        if child.is_whitespace:
                            continue
                        child_val = str(child).strip()
                        if child_val:
                            return child_val.split()[0].lower()
                return value.split()[0].lower()
        return None

    @staticmethod
    def _add_alien_error(
        result: dict,
        category: str,
        construct: str,
        meta: dict[str, Any],
    ) -> None:
        dialect = meta.get("dialect", "unknown")
        message = meta.get("message", f"{construct} is not valid in ASE 15.5")
        result["errors"].append({
            "type": "alien_dialect",
            "category": category,
            "construct": construct,
            "dialect": dialect,
            "message": f"[alien {dialect}] {message}",
        })

    def _check_statement(
        self, stmt: sqlparse.sql.Statement, all_funcs: list[str], result: dict
    ) -> None:
        functions = set(all_funcs)
        known_names = self._all_known_function_names
        for func in sorted(functions):
            if func in _NOT_FUNCTIONS:
                continue
            # Already caught as an alien-dialect hard error; skip soft warning.
            if func in self.alien_functions:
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
            # Not found in either layer — soft warning (may be user-defined).
            warning: dict[str, Any] = {
                "type": "unknown_function",
                "function": func,
                "message": (
                    f"Function '{func}' is not documented in "
                    f"Sybase ASE {result['product']}"
                ),
            }
            suggestion = self._suggest_function_name(func, known_names)
            if suggestion:
                warning["did_you_mean"] = suggestion
                warning["message"] += f"; did you mean '{suggestion}'?"
            result["warnings"].append(warning)

        if self.statement_types:
            raw_type = stmt.get_type()
            stmt_type = raw_type.lower() if raw_type else ""
            if (
                stmt_type
                and stmt_type not in self.statement_types
                and stmt_type not in ("unknown", "")
            ):
                result["info"].append({
                    "type": "unknown_statement",
                    "statement": raw_type,
                    "message": (
                        f"Statement type '{raw_type}' "
                        "not found in documentation examples"
                    ),
                })

    def _suggest_function_name(self, name: str, known_names: list[str]) -> str | None:
        """Return the closest documented ASE function name, if any."""
        if not known_names:
            return None
        matches = difflib.get_close_matches(name, known_names, n=1, cutoff=0.6)
        return matches[0] if matches else None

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
