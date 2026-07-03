"""Shared SQL parsing helpers for validators and pattern builders.

Centralises the sqlparse logic so that ``lib/sql_validator.py`` and
``scripts/build_sql_patterns.py`` never extract function names differently.
"""
from __future__ import annotations

import sqlparse
from sqlparse.sql import Function
from sqlparse.tokens import Punctuation


def get_function_name(func_token: Function) -> str | None:
    """Return the lowercase name of a sqlparse Function token."""
    for tok in func_token.flatten():
        if not tok.is_whitespace and tok.ttype is not Punctuation:
            return str(tok).lower()
    return None


def _walk_functions(node, functions: list[str]) -> None:
    if isinstance(node, Function):
        name = get_function_name(node)
        if name:
            functions.append(name)
    if hasattr(node, "tokens"):
        for child in node.tokens:
            _walk_functions(child, functions)


def extract_functions(code: str) -> list[str]:
    """Extract all function-call names from *code* via sqlparse."""
    functions: list[str] = []
    try:
        parsed = sqlparse.parse(code)
    except Exception:
        return functions
    for stmt in parsed:
        _walk_functions(stmt, functions)
    return functions


def extract_statement_type(code: str) -> str | None:
    """Return the lowercase sqlparse statement type for *code*."""
    try:
        parsed = sqlparse.parse(code)
    except Exception:
        return None
    if not parsed:
        return None
    stmt_type = parsed[0].get_type()
    return stmt_type.lower() if stmt_type else None
