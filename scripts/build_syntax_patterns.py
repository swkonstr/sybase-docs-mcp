"""Build second-layer pattern DB from Syntax sections in documentation.

Извлекает функции из структурно размеченных Syntax-разделов
(паттерн "Description ... Syntax <name>( ... ) Parameters ... Examples ...").
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict

from lib.paths import ROOT

DOCS_DIR = ROOT

# ---- Фильтры ----
# SQL keywords that appear as false positives
_SQL_KEYWORDS_FUNC = {
    "statements", "exec", "execute", "select", "insert", "update", "delete",
    "create", "alter", "drop", "begin", "end", "if", "else", "while",
    "declare", "cursor", "fetch", "open", "close", "return",
    "commit", "rollback", "save", "use", "go", "print",
    "grant", "revoke", "deny", "set", "waitfor", "raiserror",
    "truncate", "rename", "call", "describe", "prepare",
}
# Data types
_SQL_DTYPES_FUNC = {
    "int", "integer", "smallint", "tinyint", "bigint",
    "numeric", "decimal", "float", "real", "money", "smallmoney",
    "char", "varchar", "nchar", "nvarchar", "text", "ntext", "image",
    "date", "datetime", "smalldatetime", "timestamp", "time",
    "binary", "varbinary", "bit",
}
# Noise (numbers, versions)
_NOISE_RE_FUNC = re.compile(r"^\d+[\d.]*$")

# Known non-function objects parsed as syntax pattern
_NON_FUNCTIONS = {
    "describe", "column", "table", "index", "view", "procedure", "proc",
    "trigger", "function", "database", "server", "login", "user", "role",
    "permission", "option", "parameter", "argument",
    "next", "first", "last", "prior",
    "page",  # DW property
    "graphname",  # DW property
}

# Descriptive words that appear before "function" in text but are NOT function names
# e.g. "aggregate function", "system function", "user-defined function"
_FUNC_NAME_NOISE = {
    "aggregate", "system", "user-defined", "user", "built-in", "built",
    "mathematical", "string", "date", "time", "numeric", "text", "image",
    "binary", "conversion", "conditional", "security", "metadata",
    "java", "sqlj", "window", "analytic",
    "row", "set", "single", "multi", "scalar", "table",
    "the", "a", "an", "this", "that", "any", "each", "some", "all",
    "new", "old", "same", "other", "such", "many", "few", "several",
    "following", "above", "below", "previous", "next", "last", "first",
    "one", "two", "three",
    "null", "default", "empty", "blank",
}

def is_valid_function_name(name):
    """Check if a name looks like a valid function identifier."""
    if _NOISE_RE_FUNC.match(name):
        return False
    nl = name.lower()
    return not (nl in _SQL_KEYWORDS_FUNC or nl in _SQL_DTYPES_FUNC or nl in _NON_FUNCTIONS)

def is_valid_function_ref(name):
    """Stricter check for <Name> function pattern (second extraction)."""
    if not is_valid_function_name(name):
        return False
    nl = name.lower()
    # Reject descriptive words that appear before "function" in prose
    if nl in _FUNC_NAME_NOISE:
        return False
    # Reject names with hyphens (user-defined, built-in) — already filtered by regex \w+
    # Reject all-uppercase short names (likely abbreviations: DDL, DML)
    return not (name.isupper() and len(name) <= 3)

def extract_syntax_functions(chunks_path):
    """Scan all chunks for Syntax sections and function references.

    Two extraction patterns:
      1. "Syntax <name>(" — formal syntax section header
      2. "<Name> function" — index/TOC reference or prose mention
    """
    syntax_funcs = set()
    occurrences = defaultdict(list)

    syn_re = re.compile(r"Syntax\s+([A-Za-z_]\w*)\s*\(")
    # Index/TOC format: "Name function 123" (page number after "function")
    # This is stricter than prose "<Name> function" and avoids gerunds/stop words
    func_ref_re = re.compile(r"\b([A-Za-z_]\w*)\s+function\s+\d+\b")
    # Prose mention: "the Name function" (definite article + name + "function")
    # Catches "the getdate function", "the convert function" in narrative text
    func_prose_re = re.compile(r"\bthe\s+([A-Za-z_]\w*)\s+function\b")
    # Markdown table format: "| <name> | ( args ) | ..." (function reference tables)
    # Catches ASE function tables in sqlug (pages 564-607): floor, ceiling, round, abs, etc.
    func_table_re = re.compile(r"^\|\s*([A-Za-z_]\w*)\s*\|\s*\(", re.MULTILINE)

    with open(chunks_path, "r", encoding="utf-8") as f:
        for i, line in enumerate(f):
            c = json.loads(line)
            content = c.get("content", "")
            doc_id = c.get("doc_id", "")
            product = c.get("product", "")

            # Pattern 1: Syntax <name>(
            for m in syn_re.finditer(content):
                name = m.group(1)
                if is_valid_function_name(name):
                    syntax_funcs.add(name)
                    occurrences[name].append({
                        "doc_id": doc_id,
                        "product": product,
                        "chunk_idx": i,
                        "pattern": "syntax_header",
                        "context": content[max(0, m.start()-40):m.end()+60].strip()
                    })

            # Pattern 2: <Name> function <digit> (index/TOC reference)
            for m in func_ref_re.finditer(content):
                name = m.group(1)
                if is_valid_function_ref(name):
                    syntax_funcs.add(name)
                    occurrences[name].append({
                        "doc_id": doc_id,
                        "product": product,
                        "chunk_idx": i,
                        "pattern": "function_ref",
                        "context": content[max(0, m.start()-40):m.end()+60].strip()
                    })

            # Pattern 3: "the <Name> function" (prose mention with definite article)
            for m in func_prose_re.finditer(content):
                name = m.group(1)
                if is_valid_function_ref(name):
                    syntax_funcs.add(name)
                    occurrences[name].append({
                        "doc_id": doc_id,
                        "product": product,
                        "chunk_idx": i,
                        "pattern": "prose_ref",
                        "context": content[max(0, m.start()-40):m.end()+60].strip()
                    })

            # Pattern 4: Markdown table "| <name> | ( args ) |" (function reference tables)
            # Found in sqlug pages 564-607: system, string, math, date, security functions
            for m in func_table_re.finditer(content):
                name = m.group(1)
                if is_valid_function_ref(name):
                    syntax_funcs.add(name)
                    occurrences[name].append({
                        "doc_id": doc_id,
                        "product": product,
                        "chunk_idx": i,
                        "pattern": "func_table",
                        "context": content[max(0, m.start()-20):m.end()+80].strip()
                    })

    return syntax_funcs, occurrences


# ---- DW properties and events extraction (PB only) ----------------------------

# Noise words that appear in property/event tables but are not entities
_DW_NOISE = {
    "DataWindow", "DataStore", "DataWindows", "property", "datatype",
    "description", "PowerBuilder", "ActiveX", "PowerObject", "DWObject",
    "Boolean", "Integer", "Long", "String", "Icon", "General", "Database",
    "connection", "Transaction", "Topic", "Page", "EventData", "MessageText",
    "SetActionCode", "TreeNodeSelected", "TreeNodeSelecting", "TreeView",
    "SuppressEventProcessing",
    # Event table noise (category labels, prose words, table headers)
    "Graph", "Web", "Rich", "Text", "For", "Lists", "Down",
    "Changing", "Handling", "Focus", "Presses", "Printing",
    "Error", "Constructor", "Destructor",  # PB object events, not DW-specific
    "Collapsed", "Collapsing", "Expanded", "Expanding",  # TreeView events
    "Resize",  # Window event, not DW-specific
    # Cross-reference table noise (column headers, prose)
    "Argument", "Description", "Occurs", "See", "The", "Key",
    "Miscellaneous", "Scrolling",
}

def extract_dw_entities(chunks_path):
    """Extract DataWindow properties, events, and methods from dwref tables.

    Sources:
      - Properties: Table 7-1 (DataStore) and Table 7-2 (DataWindow control),
        pages 513-517, format: | DataWindow property | Datatype | Description |
      - Events: Categories of DataWindow events, pages 522-526,
        format: | Category | Event1 Event2 ... |
      - Methods: Chapter 8 "Methods for the DataWindow Control", pages 589+,
        syntax format: <type> dwcontrol . MethodName ( args )
    """
    dw_properties = set()
    dw_events = set()
    dw_methods = set()

    # Property table header: | <Type> property | (DataWindow, DataStore, Transaction, General)
    prop_table_re = re.compile(
        r"^\|\s*(?:DataWindow|DataStore|Transaction|General)\s+property\s*\|",
        re.MULTILINE,
    )
    # First column of a property row: | <Name> | <Datatype> |
    # Datatype can start with uppercase (String, Boolean) or lowercase (dwobject)
    prop_row_re = re.compile(r"^\|\s*([A-Za-z_]\w*)\s*\|\s*[A-Za-z]", re.MULTILINE)

    # Event categories table: second column has space-separated names
    # Matches CamelCase AND acronym-prefixed names: DBError, SQLPreview, WSError
    event_name_re = re.compile(r"\b([A-Z]+[a-z]*(?:[A-Z]+[a-z]*)*)\b")

    # Methods: syntax lines like "<type> dwcontrol . MethodName ("
    # Chapter 8 starts at p.589
    method_syntax_re = re.compile(r"\w+\s*\.\s*([A-Z]\w*)\s*\(")

    # Non-method names that appear in syntax context
    _METHOD_NOISE = {
        "DataWindow", "DataStore", "PowerBuilder", "Web", "ActiveX",
        "Description", "Argument", "Return", "Syntax", "Examples",
        "Usage", "See", "Applies", "Method", "Type", "Table",
        "TreeView", "Graph", "Report", "Button", "Column",
    }

    with open(chunks_path, "r", encoding="utf-8") as f:
        for i, line in enumerate(f):
            c = json.loads(line)
            if c.get("doc_id") != "dwref":
                continue
            content = c.get("content", "")
            ps = c.get("page_start", 0)

            # Properties: only from property table headers
            if prop_table_re.search(content):
                for m in prop_row_re.finditer(content):
                    name = m.group(1)
                    if name not in _DW_NOISE and not name.islower():
                        dw_properties.add(name)

            # Events: from categories table (p.522-523) and cross-reference (p.525-526)
            if ps in (522, 523, 525, 526):
                # Find table rows with event names in any column
                for line_text in content.split("\n"):
                    if line_text.startswith("|") and "|" in line_text[1:]:
                        cols = [col.strip() for col in line_text.split("|")[1:-1]]
                        # Search all columns for event names (not just column 1)
                        for col in cols:
                            for m in event_name_re.finditer(col):
                                name = m.group(1)
                                if name not in _DW_NOISE and len(name) > 2:
                                    dw_events.add(name)

            # Methods: from Chapter 8 syntax lines (p.589+)
            if ps >= 589:
                for m in method_syntax_re.finditer(content):
                    name = m.group(1)
                    if name not in _METHOD_NOISE:
                        dw_methods.add(name)

    return dw_properties, dw_events, dw_methods


def extract_dw_constants(chunks_path):
    """Extract DataWindow enumerated types and constants from dwref Chapter 6.

    Sources (pages 494-510):
      - TOC table on p.494: | Enumerated datatype | Page | → enum type names
      - Value tables p.495-510: | <Name>! | <num> | ... | → constant values
    """
    dw_enum_types = set()
    dw_constants = set()

    toc_re = re.compile(r"^\|\s*([A-Za-z]\w*)\s*\|\s*\d+\s*\|", re.MULTILINE)
    const_re = re.compile(r"\b([A-Za-z][\w]+!)")

    _TYPE_NOISE = {"Enumerated", "Topic", "Page", "datatype"}

    with open(chunks_path, "r", encoding="utf-8") as f:
        for i, line in enumerate(f):
            c = json.loads(line)
            if c.get("doc_id") != "dwref":
                continue
            content = c.get("content", "")
            ps = c.get("page_start", 0)

            # TOC on p.494: enum type names
            if ps == 494 and "Enumerated datatype" in content:
                for m in toc_re.finditer(content):
                    name = m.group(1)
                    if name not in _TYPE_NOISE:
                        dw_enum_types.add(name)

            # Value tables p.495-510: constant values (tokens ending with !)
            if 495 <= ps <= 510:
                for line_text in content.split("\n"):
                    if line_text.startswith("|"):
                        for m in const_re.finditer(line_text):
                            val = m.group(1)
                            if len(val) > 3:
                                dw_constants.add(val)

    return dw_enum_types, dw_constants


def extract_ps_statements(chunks_path):
    """Extract PowerScript statements from psref Chapters 7-8.

    Sources:
      - TOC on p.145 (PowerScript Statements): Assignment, CALL, CHOOSE CASE, …
      - TOC on p.171 (SQL in scripts): COMMIT, CONNECT, DECLARE Cursor, …
      - Section headers (Name followed by Usage/Description/Syntax)
    """
    ps_statements = set()

    # TOC table: | <Name> | <Page> |
    toc_re = re.compile(r"^\|\s*([A-Z][A-Za-z. ]{2,50}?)\s*\|\s*\d+\s*\|", re.MULTILINE)
    # Section header: Name on its own line, followed by Usage/Description/Syntax
    hdr_re = re.compile(
        r"(?:^|\n)([A-Z][A-Za-z. ]{2,40}?)\s*\n\s*\n\s*(?:Usage|Description|Syntax|Examples)",
        re.MULTILINE,
    )

    _STMT_NOISE = {
        "Topic", "Page", "Statement", "The", "This", "When", "Use", "For",
        "Note", "Example", "Examples", "See", "Chapter", "Contents",
        "Values", "Syntax", "Usage", "Description", "Parameters",
        "Return", "Arguments", "DataWindow", "Using SQL in scripts",
        "Using dynamic SQL",
    }

    with open(chunks_path, "r", encoding="utf-8") as f:
        for i, line in enumerate(f):
            c = json.loads(line)
            if c.get("doc_id") != "psref":
                continue
            content = c.get("content", "")
            ps = c.get("page_start", 0)

            # TOC tables on p.145 and p.171
            if ps in (145, 171):
                for m in toc_re.finditer(content):
                    name = m.group(1).strip()
                    if name not in _STMT_NOISE:
                        ps_statements.add(name)

            # Section headers on pages 146-210
            if 146 <= ps <= 210:
                for m in hdr_re.finditer(content):
                    name = m.group(1).strip()
                    if name not in _STMT_NOISE:
                        clean = re.sub(r"\s+", " ", name).strip()
                        if clean and len(clean) > 1:
                            ps_statements.add(clean)

    return ps_statements

def main():
    chunks_path = DOCS_DIR / "docs" / "chunks" / "chunks.jsonl"
    if not chunks_path.exists():
        print(f"ERROR: chunks not found at {chunks_path}")
        sys.exit(1)

    syntax_funcs, occurrences = extract_syntax_functions(chunks_path)

    # Extract DW properties, events, and methods (PB only, from dwref)
    dw_properties, dw_events, dw_methods = extract_dw_entities(chunks_path)
    print(f"DW properties: {len(dw_properties)}")
    print(f"DW events: {len(dw_events)}")
    print(f"DW methods: {len(dw_methods)}")

    # Extract DW enumerated types and constants (PB only, from dwref Chapter 6)
    dw_enum_types, dw_constants = extract_dw_constants(chunks_path)
    print(f"DW enum types: {len(dw_enum_types)}")
    print(f"DW constants: {len(dw_constants)}")

    # Extract PS statements (PB only, from psref Chapters 7-8)
    ps_statements = extract_ps_statements(chunks_path)
    print(f"PS statements: {len(ps_statements)}")

    # Split by product
    ase_funcs = set()
    pb_funcs = set()
    for name, occs in occurrences.items():
        products = set(o["product"] for o in occs)
        if "ase15.5" in products:
            ase_funcs.add(name)
        if "pb12.5" in products:
            pb_funcs.add(name)

    print("Functions found in Syntax sections:")
    print(f"  ASE (15.5): {len(ase_funcs)} unique")
    print(f"  PB (12.5):  {len(pb_funcs)} unique")
    print(f"  Total:      {len(syntax_funcs)} unique")

    # Save ASE
    ase_path = DOCS_DIR / "docs" / "syntax_patterns_ase15.5.json"
    ase_data = {
        "product": "ase15.5",
        "description": "Functions extracted from Syntax sections of ASE 15.5 documentation",
        "functions": sorted(ase_funcs),
        "source_docs": sorted(set(
            o["doc_id"] for name in ase_funcs for o in occurrences[name]
        )),
    }
    with open(ase_path, "w", encoding="utf-8") as f:
        json.dump(ase_data, f, ensure_ascii=False, indent=2)
    print(f"Wrote {ase_path}")

    # Save PB (with DW properties and events)
    pb_path = DOCS_DIR / "docs" / "syntax_patterns_pb12.5.json"
    pb_data = {
        "product": "pb12.5",
        "description": (
            "Functions from Syntax sections + DW properties and events "
            "from dwref tables (pages 513-523)"
        ),
        "functions": sorted(pb_funcs),
        "dw_properties": sorted(dw_properties),
        "dw_events": sorted(dw_events),
        "dw_methods": sorted(dw_methods),
        "dw_enum_types": sorted(dw_enum_types),
        "dw_constants": sorted(dw_constants),
        "ps_statements": sorted(ps_statements),
        "source_docs": sorted(set(
            o["doc_id"] for name in pb_funcs for o in occurrences[name]
        )),
    }
    with open(pb_path, "w", encoding="utf-8") as f:
        json.dump(pb_data, f, ensure_ascii=False, indent=2)
    print(f"Wrote {pb_path}")

    # Compare with existing code patterns
    code_p = DOCS_DIR / "docs" / "sql_patterns_ase15.5.json"
    if code_p.exists():
        existing = set(json.loads(code_p.read_text(encoding="utf-8")).get("functions", {}).keys())
        new_ase = ase_funcs - {e.lower() for e in existing}
        print("\nNew ASE functions (in syntax but NOT in code patterns):")
        print(f"  {sorted(new_ase)}")
    else:
        print(f"\nAll ASE functions from syntax: {sorted(ase_funcs)}")

if __name__ == "__main__":
    main()
