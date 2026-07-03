"""Runtime health check for sybase-docs-mcp.

Verifies that the shipped index, pattern JSONs, manifest and MCP server
are present, loadable and internally consistent. Intended for CI and for
post-setup sanity checks.

Usage:
    python -m scripts.health_check

Exit code:
    0 if all checks pass, 1 otherwise.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
from pathlib import Path

from lib.index_db import connect, list_products, search
from lib.paths import DB_PATH, MANIFEST, ROOT

PATTERN_FILES: list[Path] = [
    ROOT / "docs" / "sql_patterns_ase15.5.json",
    ROOT / "docs" / "ps_patterns_pb12.5.json",
    ROOT / "docs" / "syntax_patterns_ase15.5.json",
    ROOT / "docs" / "syntax_patterns_pb12.5.json",
]

EXPECTED_TOOLS: set[str] = {
    "search_docs",
    "get_section",
    "list_docs_tool",
    "read_context",
    "list_products_tool",
    "validate_code",
}


def _ok(msg: str) -> str:
    return f"OK: {msg}"


def _error(msg: str) -> str:
    return f"ERROR: {msg}"


def _warn(msg: str) -> str:
    return f"WARNING: {msg}"


def check_index() -> list[str]:
    """Check that the SQLite index exists, is valid and queryable."""
    results: list[str] = []
    if not DB_PATH.exists():
        results.append(_error(f"index not found: {DB_PATH}"))
        return results

    with DB_PATH.open("rb") as f:
        header = f.read(16)
    if not header.startswith(b"SQLite format 3"):
        results.append(_error(f"{DB_PATH} is not a SQLite database"))
        return results

    try:
        conn = connect(DB_PATH)
    except sqlite3.Error as exc:
        results.append(_error(f"cannot open index: {exc}"))
        return results

    try:
        chunk_count = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        doc_count = conn.execute(
            "SELECT COUNT(DISTINCT doc_id) FROM chunks"
        ).fetchone()[0]
        products = list_products(conn)
        sample = search(conn, "sp_configure", limit=1)
    except sqlite3.Error as exc:
        results.append(_error(f"cannot query index: {exc}"))
        return results
    finally:
        conn.close()

    results.append(
        _ok(f"index {DB_PATH} - {chunk_count} chunks, {doc_count} docs, products {products}")
    )
    if not sample:
        results.append(_warn("sample FTS query returned no results"))
    return results


def check_patterns() -> list[str]:
    """Check that all runtime pattern JSONs exist and are loadable."""
    results: list[str] = []
    for path in PATTERN_FILES:
        if not path.exists():
            results.append(_error(f"pattern file missing: {path}"))
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            results.append(_error(f"cannot parse {path.name}: {exc}"))
            continue
        functions = data.get("functions", {})
        results.append(_ok(f"{path.name} - {len(functions)} functions loaded"))
    return results


def check_server() -> list[str]:
    """Check that the MCP server imports and exposes the expected tools."""
    results: list[str] = []
    try:
        from sybase_mcp import server as mcp_server
    except Exception as exc:
        results.append(_error(f"cannot import sybase_mcp.server: {exc}"))
        return results

    try:
        tools = asyncio.run(mcp_server.mcp.list_tools())
    except Exception as exc:
        results.append(_error(f"cannot list MCP tools: {exc}"))
        return results

    names = {tool.name for tool in tools}
    results.append(_ok(f"sybase_mcp.server imports - {len(names)} tools registered"))

    missing = EXPECTED_TOOLS - names
    if missing:
        results.append(_error(f"missing expected tools: {sorted(missing)}"))
    return results


def check_manifest() -> list[str]:
    """Check that manifest.json loads and is consistent with the index."""
    results: list[str] = []
    if not MANIFEST.exists():
        results.append(_error(f"manifest not found: {MANIFEST}"))
        return results

    try:
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        results.append(_error(f"cannot parse manifest: {exc}"))
        return results

    docs = data.get("documents", [])
    products = data.get("products", [])
    results.append(_ok(f"manifest - {len(docs)} documents, products {products}"))

    if DB_PATH.exists():
        try:
            conn = connect(DB_PATH)
            indexed_docs = {
                row["doc_id"]
                for row in conn.execute("SELECT DISTINCT doc_id FROM chunks").fetchall()
            }
            conn.close()
        except sqlite3.Error as exc:
            results.append(_warn(f"cannot compare manifest with index: {exc}"))
            return results

        manifest_doc_ids = {d.get("doc_id") for d in docs if d.get("doc_id")}
        missing_in_index = sorted(manifest_doc_ids - indexed_docs)
        extra_in_index = sorted(indexed_docs - manifest_doc_ids)
        if missing_in_index:
            results.append(_warn(f"manifest docs not in index: {missing_in_index}"))
        if extra_in_index:
            results.append(_warn(f"index docs not in manifest: {extra_in_index}"))

    return results


CHECKS: list[tuple[str, callable]] = [
    ("Index DB", check_index),
    ("Pattern files", check_patterns),
    ("MCP server", check_server),
    ("Manifest", check_manifest),
]


def main() -> int:
    failed = False
    for name, fn in CHECKS:
        print(f"\n## {name}")
        for line in fn():
            print(f"  {line}")
            if line.startswith("ERROR"):
                failed = True

    print()
    if failed:
        print("health check: FAILED")
        return 1
    print("health check: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
