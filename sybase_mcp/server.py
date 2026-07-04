"""Sybase docs MCP server (read-only FTS search + SQL validation)."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from fastmcp import FastMCP

from lib.index_db import connect, get_chunk, get_section_range, list_docs, list_products, search
from lib.paths import DB_PATH, MANIFEST, ps_patterns_path, sql_patterns_path

mcp = FastMCP("sybase-docs")

_conn: sqlite3.Connection | None = None
_pattern_cache: dict[str, Any] = {}


def _get_conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        if not DB_PATH.exists():
            raise FileNotFoundError(
                f"Index not found: {DB_PATH}. Run `python -m scripts.build_index`."
            )
        _conn = connect(DB_PATH)
        _conn.execute("PRAGMA journal_mode=WAL")
    return _conn


def _get_pattern_db(product: str) -> Any:
    """Load and cache the pattern DB for a product (SQL or PS by registry)."""
    if product in _pattern_cache:
        return _pattern_cache[product]
    from lib.parser_registry import parser_type

    ptype = parser_type(product)
    if ptype == "sql":
        from lib.sql_validator import SqlPatternDB

        cls = SqlPatternDB
        path = sql_patterns_path(product)
    elif ptype == "ps":
        from lib.ps_validator import PsPatternDB

        cls = PsPatternDB
        path = ps_patterns_path(product)
    else:
        return None
    if not path.exists():
        return None
    db = cls(path, product=product)
    _pattern_cache[product] = db
    return db


def _no_patterns_response(code: str, product: str) -> dict:
    return {
        "code": code,
        "product": product,
        "valid": True,
        "errors": [],
        "warnings": [],
        "info": [
            {
                "type": "no_patterns",
                "message": (
                    f"Patterns not built for '{product}'. "
                    "Run: python -m scripts.build_code_patterns"
                ),
            }
        ],
    }


@mcp.tool()
def search_docs(
    query: str,
    product: str | None = None,
    doc_id: str | None = None,
    block_type: str | None = None,
    limit: int = 5,
) -> list[dict]:
    """Search the Sybase documentation corpus using full-text search.

    Returns snippets + metadata for speed. Workflow:
    1. Call search_docs(query) to find relevant chunks
    2. Use get_section(chunk_id) to get full text of interesting chunks
    3. Use read_context(chunk_id) to see surrounding chunks

    For code/table results, the 'context' field automatically includes
    the preceding narrative chunk that introduces the code/table.

    Args:
        query: Search terms (e.g., "SELECT statement", "Visible property", "DataWindow")
        product: Filter by product code ("ase15.5" for SQL, "pb12.5" for PowerBuilder)
        doc_id: Filter by specific document (e.g., "sqlug", "dwref", "psref")
        block_type: Filter by block type ("narrative", "code", "table")
        limit: Maximum results to return (default 5)

    Returns:
        List of dicts with: chunk_id, product, doc_id, section_path,
        section_title, block_type, page_start, page_end, source_pdf,
        item_type, hierarchy_level, snippet (with [[highlighted]] terms),
        score (BM25), and optional context for code/table blocks.

    Example:
        search_docs("Visible property", product="pb12.5")
        → finds chunks mentioning the Visible property in PowerBuilder docs
    """
    conn = _get_conn()
    return search(
        conn, query, product=product, doc_id=doc_id, block_type=block_type,
        limit=limit, include_content=False,
    )


@mcp.tool()
def get_section(chunk_id: str) -> dict | None:
    """Get the full text of a chunk by its chunk_id.

    Use this after search_docs() to retrieve complete content
    (the search only returns 40-token snippets for speed).

    Args:
        chunk_id: The chunk identifier from search_docs results.
                  Format: "{product}/{doc_id}/{section_slug}/{sequence}"
                  Example: "pb12.5/dwref/visible/1680"

    Returns:
        Dict with all chunk columns (chunk_id, product, doc_id, section_path,
        section_title, block_type, page_start, page_end, source_pdf, content,
        item_type, hierarchy_level), or None if chunk_id not found.

    Example:
        get_section("pb12.5/dwref/visible/1680")
        → returns full text of the chunk in the "Visible" section
    """
    conn = _get_conn()
    return get_chunk(conn, chunk_id)


@mcp.tool()
def list_docs_tool(product: str | None = None) -> list[dict]:
    """List all documents in the index.

    Returns metadata about each indexed document including product,
    source PDF, chunk count, and page range.

    Args:
        product: Filter by product code ("ase15.5" or "pb12.5").
                 If None, returns all documents.

    Returns:
        List of dicts with: product, doc_id, source_pdf, chunk_count,
        first_page, last_page.

    Available documents (auto-generated from index by build_index):

        ASE 15.5 (10 docs): blocks, commands, eftsug, errMessageAdvRes,
                            glossary, quickref, sprocs, sqlug, tables,
                            utility
        PB 12.5 (9 docs): apptech, connpb, dbparm, dwref, objcont, pbextref,
                          pbnigref, pbug, psref

    Use list_docs_tool() at runtime for the current, authoritative list.

    Example:
        list_docs_tool(product="pb12.5")
        → returns list of 10 PowerBuilder documentation files
    """
    conn = _get_conn()
    return list_docs(conn, product=product)


@mcp.tool()
def read_context(
    chunk_id: str, before: int = 1, after: int = 1
) -> list[dict] | None:
    """Get surrounding chunks for additional context.

    Useful when you need to understand what comes before/after a chunk,
    especially for code examples that span multiple chunks or when
    a concept is explained across several paragraphs.

    Args:
        chunk_id: The chunk identifier from search_docs or get_section
        before: Number of chunks before (default 1)
        after: Number of chunks after (default 1)

    Returns:
        List of chunks in document order (including the target chunk),
        or None if chunk_id not found. Each chunk has full content text.

    Example:
        read_context("pb12.5/dwref/visible/1680", before=2, after=1)
        → returns 4 chunks: 2 before + target + 1 after
    """
    conn = _get_conn()
    return get_section_range(conn, chunk_id, before=before, after=after)


@mcp.tool()
def list_products_tool() -> dict:
    """List all indexed products with their documentation metadata.

    Returns the list of products and the full manifest including
    document details, chunk counts, and build information.

    Returns:
        Dict with:
        - products: list of product codes (e.g., ["ase15.5", "pb12.5"])
        - manifest: full manifest.json content with document metadata

    Available products (auto-generated from index by build_index):

        - "ase15.5": Sybase Adaptive Server Enterprise 15.5 (SQL) — 10 docs, 13,418 chunks
        - "pb12.5": Sybase PowerBuilder 12.5 (PowerScript) — 9 docs, 17,691 chunks

    Use list_products_tool() at runtime for the current, authoritative list.

    Example:
        list_products_tool()
        → {"products": ["ase15.5", "pb12.5"], "manifest": {...}}
    """
    conn = _get_conn()
    products = list_products(conn)
    manifest = {}
    if MANIFEST.exists():
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return {"products": products, "manifest": manifest}


@mcp.tool()
def validate_code(code: str, product: str = "ase15.5") -> dict:
    """Validate code against documented Sybase patterns.

    Checks if functions, statements, and syntax match the official documentation.
    Returns warnings for unknown functions or invalid syntax patterns.

    Args:
        code: The code to validate (SQL or PowerScript)
        product: Product code to validate against:
                 - "ase15.5" for SQL (uses sqlparse AST analysis)
                 - "pb12.5" for PowerScript (uses regex + embedded SQL extraction)

    Returns:
        Dict with:
        - code: the input code
        - product: product validated against
        - valid: bool — True only if errors is empty.
          Soft warnings (e.g. unknown user-defined functions) do NOT affect
          validity; hard alien-dialect errors do.
        - errors: list of dicts with 'type', 'dialect', 'construct' and
          'message'. Types:
            - "alien_dialect": construct from MSSQL/Oracle/PostgreSQL/MySQL
              that is not documented for ASE 15.5 (also has 'category' and
              'construct')
        - warnings: list of dicts with 'type' and 'message'. Types:
            - "unknown_function": function not in docs (also has 'function'
              and optional 'did_you_mean')
            - "multi_row_values": INSERT...VALUES with multiple rows (ASE 15.7+)
            - "parse_error": sqlparse could not parse the code
          Note: warnings do NOT affect 'valid' — they are soft hints.
        - info: list of dicts with 'type' and 'message'. Types:
            - "syntax_ref": function found in syntax reference (layer 2)
            - "unknown_statement": statement type not in code examples
            - "quoted_identifier": quoted identifiers need SET QUOTED_IDENTIFIER ON
            - "missing_go": SELECT @var may need preceding GO in isql
            - "bind_variable": PowerScript bind variables (:var) used
            - "dw_method": DataWindow method recognised
            - "dw_method_syntax_ref": DW method from syntax reference
            - "object_reference": SQLCA/SQLDA/SQLSA referenced
            - "missing_sqlca_check": DML without SQLCA.SQLCode check
            - "no_patterns": patterns not built for this product

    Use cases:
        - Catch SQL that looks like ASE 15.5 but contains MSSQL/Oracle/PG/MySQL
          constructs (code hallucinations)
        - Verify SQL uses documented ASE 15.5 functions
        - Check PowerScript uses documented PB 12.5 methods
        - Catch typos in function names or deprecated syntax

    Example:
        validate_code("SELECT getdate(), my_func()", product="ase15.5")
        → soft warning that "my_func" is not a documented ASE function
        validate_code("SELECT TRY_CAST(x AS int)", product="ase15.5")
        → hard error: TRY_CAST is an MSSQL-only construct
    """
    db = _get_pattern_db(product)
    if db is None:
        return _no_patterns_response(code, product)
    return db.validate_code(code, product)


if __name__ == "__main__":
    mcp.run()
