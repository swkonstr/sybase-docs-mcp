"""Extract SQL patterns from documentation code blocks for validation."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import sqlparse
from sqlparse.sql import Function
from sqlparse.tokens import Punctuation

from lib.pattern_constants import NOT_FUNCTIONS as _NOT_FUNCTIONS

# Non-function tokens falsely parsed as functions by sqlparse
_SQL_NON_FUNCTIONS: frozenset[str] = frozenset({
    # Literals and syntax
    "5pm", "?",
    # Syntax notation brackets
    "[ ]", "[clustered | nonclustered]",
    # Single letters that are correlation/alias names
    "y",
    # Example placeholder names
    "junk", "mymsgs_rr4", "infosystems",
    "administrator", "service", "facility", "intvalue",
    # Keywords captured as functions
    "exit", "return", "list", "page", "error", "value",
    # Role name arguments (string constants, not functions)
    "sa_role", "sso_role", "oper_role", "proc_role", "sybase_ts_role",
    # Syntax placeholders
    "derived_stat", "row_aggregate",
    # DBCC commands (not SQL functions)
    "checkdb", "checktable", "checkverify", "settrunc",
    # System procedures parsed as functions
    "tablealloc", "indexalloc", "lct_admin", "monitor",
})

# Sample database table names that sqlparse falsely parses as functions (e.g. table(col))
_EXAMPLE_TABLES: frozenset[str] = frozenset({
    "publishers", "authors", "titles", "stores", "sales", "salesdetail",
    "titleauthor", "roysched", "discounts", "blurbs", "books", "reviews",
    "accounts", "employees", "cities", "categories", "composers",
    "parts_table", "friends_etc",
    "mysalesdetail", "newpublishers", "currentpublishers",
    "mytitles", "my_titles", "my_salesdetail",
    "pback_sales", "salesz", "storesz", "stores_cal", "stores_south",
    "sales_daily", "publish8_idx", "publish9_idx",
})

ROOT = Path(__file__).resolve().parent.parent
CHUNKS_FILE = ROOT / "docs" / "chunks" / "chunks.jsonl"


def _output_path(product: str) -> Path:
    return ROOT / "docs" / f"sql_patterns_{product}.json"


def _get_function_name(func_token: Function) -> str | None:
    for tok in func_token.flatten():
        if not tok.is_whitespace and tok.ttype is not Punctuation:
            return str(tok).lower()
    return None


def _walk_functions(node, functions: list[str]) -> None:
    if isinstance(node, Function):
        name = _get_function_name(node)
        if name:
            functions.append(name)
    if hasattr(node, "tokens"):
        for child in node.tokens:
            _walk_functions(child, functions)


def extract_functions(code: str) -> list[str]:
    functions: list[str] = []
    try:
        parsed = sqlparse.parse(code)
    except Exception:
        return functions
    for stmt in parsed:
        _walk_functions(stmt, functions)
    return functions


def extract_statement_type(code: str) -> str | None:
    try:
        parsed = sqlparse.parse(code)
    except Exception:
        return None
    if not parsed:
        return None
    stmt_type = parsed[0].get_type()
    return stmt_type.lower() if stmt_type else None


def main(product: str = "ase15.5") -> None:
    code_blocks: list[str] = []
    with CHUNKS_FILE.open(encoding="utf-8") as f:
        for line in f:
            chunk = json.loads(line)
            if chunk.get("block_type") == "code" and chunk.get("product") == product:
                code_blocks.append(chunk["content"])

    if not code_blocks:
        print(f"No code blocks found for product '{product}'. Skipping.")
        return

    print(f"Processing {len(code_blocks)} code blocks for product '{product}'...")

    function_counter: Counter[str] = Counter()
    function_examples: dict[str, list[str]] = {}
    statement_counter: Counter[str] = Counter()

    for code in code_blocks:
        stmt_type = extract_statement_type(code)
        if stmt_type:
            statement_counter[stmt_type] += 1

        functions = extract_functions(code)
        for func in functions:
            if func in _NOT_FUNCTIONS or func in _EXAMPLE_TABLES or func in _SQL_NON_FUNCTIONS:
                continue
            function_counter[func] += 1
            if func not in function_examples:
                function_examples[func] = []
            if len(function_examples[func]) < 3:
                function_examples[func].append(code[:200])

    # Filter out low-frequency noise
    MIN_FUNCTION_FREQ = 3
    cleaned_functions = {
        k: v for k, v in function_counter.items()
        if v >= MIN_FUNCTION_FREQ
    }
    cleaned_examples = {
        k: v for k, v in function_examples.items() if k in cleaned_functions
    }

    patterns = {
        "product": product,
        "functions": dict(sorted(cleaned_functions.items(), key=lambda x: -x[1])),
        "function_examples": cleaned_examples,
        "statement_types": dict(statement_counter.most_common()),
        "anti_patterns": [
            {
                "id": "multi_row_values",
                "severity": "warning",
                "description": (
                    "INSERT...VALUES with multiple row constructors requires ASE 15.7+. "
                    "Use separate INSERT statements for ASE 15.5 compatibility."
                ),
            },
        ],
    }

    out = _output_path(product)
    out.write_text(json.dumps(patterns, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Wrote {out}")
    print(f"  Functions: {len(function_counter)} (cleaned: {len(cleaned_functions)})")
    print(f"  Statement types: {len(statement_counter)}")


if __name__ == "__main__":
    import sys
    product = sys.argv[1] if len(sys.argv) > 1 else "ase15.5"
    main(product=product)
