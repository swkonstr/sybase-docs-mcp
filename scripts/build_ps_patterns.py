"""Extract PowerScript patterns from documentation code blocks for validation."""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from lib.pattern_constants import PS_KEYWORDS as _PS_KEYWORDS

ROOT = Path(__file__).resolve().parent.parent
CHUNKS_FILE = ROOT / "docs" / "chunks" / "chunks.jsonl"

# PS statement-starting keywords (can begin a PowerScript or embedded SQL statement)
_PS_STATEMENT_STARTERS: frozenset[str] = frozenset({
    "if", "for", "do", "while", "choose", "try",
    "return", "continue", "exit", "halt", "goto",
    "create", "destroy", "call",
    "select", "insert", "update", "delete", "declare",
    "prepare", "execute", "commit", "rollback",
    "connect", "disconnect", "open", "close", "fetch",
    "function", "subroutine", "event", "trigger",
    "type", "class", "namespace",
})

# User-defined function name patterns (from documentation examples, not real PS built-in functions)
_PS_UD_PREFIXES = (
    "uf_", "wf_", "of_", "gf_", "nf_", "ue_", "d_",
    "f_", "g_", "dw_", "sp_", "spm_",
)


def _output_path(product: str) -> Path:
    return ROOT / "docs" / f"ps_patterns_{product}.json"


def extract_ps_functions(code: str) -> list[str]:
    from lib.ps_lexer import strip_all
    code = strip_all(code)
    functions: list[str] = []
    for match in re.finditer(r"([A-Za-z_]\w+)\s*\(", code):
        name = match.group(1).lower()
        if name not in _PS_KEYWORDS:
            functions.append(name)
    return functions


def extract_statement_type(code: str) -> str | None:
    from lib.ps_lexer import strip_all
    code = strip_all(code)
    first = code.strip().split()[0].lower() if code.strip() else ""
    if first in _PS_STATEMENT_STARTERS:
        return first
    return None


def extract_object_refs(code: str) -> list[str]:
    from lib.ps_lexer import strip_all
    code = strip_all(code)
    return re.findall(r"\b(SQLCA|SQLDA|SQLSA)\b", code, re.IGNORECASE)


def extract_dw_methods(code: str) -> list[str]:
    from lib.ps_lexer import strip_all
    code = strip_all(code)
    return [m.lower() for m in re.findall(r"\.(\w+)\s*\(", code)]


def detect_embedded_patterns(code: str) -> dict[str, bool]:
    patterns: dict[str, bool] = {}
    if re.search(r"\bselect\b.*\binto\b", code, re.I | re.DOTALL):
        patterns["select_into"] = True
    if re.search(r"\busing\s+sqlca\b", code, re.I):
        patterns["using_sqlca"] = True
    if re.search(r"\bprepare\b.*\bfrom\b", code, re.I):
        patterns["prepare_execute"] = True
    if re.search(r"\bdeclare\b.*\bcursor\b", code, re.I):
        patterns["declare_cursor"] = True
    return patterns


def main(product: str = "pb12.5") -> None:
    code_blocks: list[str] = []
    with CHUNKS_FILE.open(encoding="utf-8") as f:
        for line in f:
            chunk = json.loads(line)
            if chunk.get("block_type") == "code" and chunk.get("product") == product:
                code_blocks.append(chunk["content"])

    if not code_blocks:
        print(f"No code blocks found for product '{product}'. Skipping.")
        return

    print(f"Processing {len(code_blocks)} PS code blocks for product '{product}'...")

    function_counter: Counter[str] = Counter()
    function_examples: dict[str, list[str]] = {}
    statement_counter: Counter[str] = Counter()
    object_counter: Counter[str] = Counter()
    dw_method_counter: Counter[str] = Counter()
    embedded_patterns: dict[str, bool] = {}

    for code in code_blocks:
        stmt = extract_statement_type(code)
        if stmt:
            statement_counter[stmt] += 1

        for func in extract_ps_functions(code):
            function_counter[func] += 1
            if func not in function_examples:
                function_examples[func] = []
            if len(function_examples[func]) < 3:
                function_examples[func].append(code[:200])

        for obj in extract_object_refs(code):
            object_counter[obj.lower()] += 1

        for meth in extract_dw_methods(code):
            dw_method_counter[meth] += 1

        for key, val in detect_embedded_patterns(code).items():
            if val:
                embedded_patterns[key] = True

    # Filter out user-defined function names and low-frequency noise
    MIN_FUNCTION_FREQ = 3
    cleaned_functions = {
        k: v for k, v in function_counter.items()
        if not k.startswith(_PS_UD_PREFIXES)
        and v >= MIN_FUNCTION_FREQ
    }
    cleaned_examples = {
        k: v for k, v in function_examples.items() if k in cleaned_functions
    }

    patterns = {
        "product": product,
        "functions": dict(sorted(cleaned_functions.items(), key=lambda x: -x[1])),
        "function_examples": cleaned_examples,
        "statement_types": dict(statement_counter.most_common()),
        "object_references": dict(object_counter.most_common()),
        "dw_methods": dict(dw_method_counter.most_common()),
        "embedded_sql_patterns": dict(embedded_patterns),
        "anti_patterns": [
            {
                "id": "missing_sqlca_check",
                "severity": "info",
                "description": "Check SQLCA.SQLCode after embedded SQL.",
            },
        ],
    }

    out = _output_path(product)
    out.write_text(json.dumps(patterns, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Wrote {out}")
    print(f"  Functions: {len(function_counter)} (cleaned: {len(cleaned_functions)})")
    print(f"  Statement types: {len(statement_counter)}")
    print(f"  Object refs: {len(object_counter)}")
    print(f"  DW methods: {len(dw_method_counter)}")
    print(f"  Embedded SQL patterns: {len(embedded_patterns)}")


if __name__ == "__main__":
    import sys

    product = sys.argv[1] if len(sys.argv) > 1 else "pb12.5"
    main(product=product)
