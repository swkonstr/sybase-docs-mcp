"""Shared pattern-extraction constants.

Used by both the runtime validators (lib/sql_validator, lib/ps_validator)
and the build-time extractors (scripts/build_sql_patterns, build_ps_patterns)
so the two never drift apart.
"""
from __future__ import annotations

# Sybase ASE data types that sqlparse falsely parses as Function tokens
# (e.g. `varchar(10)`, `numeric(18,2)`). Must not be treated as function calls.
SYBASE_TYPES: frozenset[str] = frozenset({
    "bigint", "bigdatetime", "bigtime", "binary", "bit", "char", "date",
    "datetime", "decimal", "dec", "double", "float", "image", "int",
    "integer", "money", "nchar", "number", "numeric", "nvarchar", "real",
    "smalldatetime", "smallint", "smallmoney", "text", "time", "timestamp",
    "tinyint", "unibinary", "unichar", "unitext", "unsigned", "varbinary",
    "varchar", "precision",
})

# DDL keywords that appear in `func(...)` position but are not functions
# (e.g. `clustered(...)`, `unique(...)` in index/constraint syntax).
DDL_KEYWORDS: frozenset[str] = frozenset({
    "clustered", "nonclustered", "unique", "identity", "check", "default",
    "range", "asc", "desc",
})

# Tokens that must never be reported as SQL functions.
NOT_FUNCTIONS: frozenset[str] = SYBASE_TYPES | DDL_KEYWORDS | frozenset({"update"})

# PowerScript keywords (control flow, SQL, declarations, access modifiers).
# Used to filter out keyword names that regex/sqlparse would otherwise capture
# as function calls (e.g. `if (...)`, `select(...)`). This is the canonical
# superset — both the validator and the pattern builder must use the same set.
PS_KEYWORDS: frozenset[str] = frozenset({
    # Control flow
    "if", "for", "do", "while", "choose", "case",
    "else", "elseif", "loop", "next", "until", "end",
    "return", "continue", "exit", "halt", "step",
    # SQL
    "select", "insert", "update", "delete", "create",
    "drop", "alter", "declare", "prepare", "execute",
    "commit", "rollback", "connect", "disconnect",
    "describe", "open", "close", "fetch", "call",
    # PB declaration keywords
    "function", "subroutine", "event", "trigger",
    "type", "class", "namespace",
    "try", "catch", "finally", "goto", "destroy",
    # Access modifiers (not statements, not function calls)
    "public", "private", "protected", "global", "local",
    # Declaration block keywords
    "forward", "prototypes", "variables", "shared",
    "instance", "constant", "auto",
})
