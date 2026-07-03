import re
import sqlite3
from pathlib import Path
from typing import Any

STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "if",
    "in",
    "into",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "to",
    "with",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT PRIMARY KEY,
    product TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    section_path TEXT,
    section_title TEXT,
    block_type TEXT NOT NULL,
    page_start INTEGER,
    page_end INTEGER,
    source_pdf TEXT,
    content TEXT NOT NULL,
    item_type TEXT,
    hierarchy_level INTEGER
);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    chunk_id UNINDEXED,
    product UNINDEXED,
    doc_id UNINDEXED,
    section_path,
    section_title,
    block_type UNINDEXED,
    content,
    item_type UNINDEXED,
    hierarchy_level UNINDEXED,
    content='chunks',
    content_rowid='rowid'
);

CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
  INSERT INTO chunks_fts(
    rowid, chunk_id, product, doc_id, section_path, section_title, block_type, content,
    item_type, hierarchy_level
  ) VALUES (
    new.rowid, new.chunk_id, new.product, new.doc_id, new.section_path,
    new.section_title, new.block_type, new.content,
    new.item_type, new.hierarchy_level
  );
END;

CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, chunk_id, product, doc_id, section_path,
    section_title, block_type, content, item_type, hierarchy_level)
  VALUES('delete', old.rowid, old.chunk_id, old.product, old.doc_id, old.section_path,
    old.section_title, old.block_type, old.content, old.item_type, old.hierarchy_level);
END;
"""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path) -> sqlite3.Connection:
    conn = connect(db_path)
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def rebuild_fts(conn: sqlite3.Connection) -> None:
    conn.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('rebuild')")
    conn.commit()


def _previous_narrative(
    conn: sqlite3.Connection, doc_id: str, chunk_id: str
) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT chunk_id, content, section_path, section_title
        FROM chunks
        WHERE doc_id = ?
          AND rowid < (SELECT rowid FROM chunks WHERE chunk_id = ?)
          AND block_type = 'narrative'
        ORDER BY rowid DESC
        LIMIT 1
        """,
        (doc_id, chunk_id),
    ).fetchone()
    return dict(row) if row else None


def search(
    conn: sqlite3.Connection,
    query: str,
    product: str | None = None,
    doc_id: str | None = None,
    block_type: str | None = None,
    limit: int = 5,
    include_content: bool = True,
) -> list[dict[str, Any]]:
    query = _sanitize_fts_query(query)
    select_cols = (
        "c.chunk_id, c.product, c.doc_id, c.section_path, c.section_title,"
        " c.block_type, c.page_start, c.page_end, c.source_pdf,"
        " c.content, c.item_type, c.hierarchy_level"
        if include_content
        else """c.chunk_id, c.product, c.doc_id, c.section_path, c.section_title,
               c.block_type, c.page_start, c.page_end, c.source_pdf,
               c.item_type, c.hierarchy_level"""
    )
    sql = f"""
        SELECT {select_cols},
               snippet(chunks_fts, 6, '[[', ']]', '...', 40) AS snippet,
               bm25(chunks_fts, 0, 0, 0, 0.2, 0.2, 0, 1.0, 0, 0) AS score
        FROM chunks_fts f
        JOIN chunks c ON c.chunk_id = f.chunk_id
        WHERE chunks_fts MATCH ?
    """
    params: list[Any] = [query]
    if product:
        sql += " AND c.product = ?"
        params.append(product)
    if doc_id:
        sql += " AND c.doc_id = ?"
        params.append(doc_id)
    if block_type:
        sql += " AND c.block_type = ?"
        params.append(block_type)
    sql += " ORDER BY score LIMIT ?"
    params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    results = [dict(r) for r in rows]
    for r in results:
        if r.get("block_type") in ("code", "table"):
            prev = _previous_narrative(conn, r["doc_id"], r["chunk_id"])
            if prev:
                r["context"] = prev
    return results


def _sanitize_fts_query(query: str) -> str:
    cleaned = " ".join(query.strip().split())
    if not cleaned:
        return '""'

    fts5_operators = {"AND", "OR", "NOT", "NEAR"}
    tokens = re.findall(r"[\w.@#+\-]+", cleaned)
    if not tokens:
        return '""'

    terms = [t for t in tokens if t.upper() not in fts5_operators]
    if not terms:
        return '""'

    content_terms = [t for t in terms if t.lower() not in STOPWORDS]
    if content_terms:
        terms = content_terms

    terms = terms[:8]
    escaped = [f'"{t.replace(chr(34), chr(34) * 2)}"' for t in terms]
    joiner = " AND " if len(escaped) <= 2 else " OR "
    return joiner.join(escaped)


def get_chunk(conn: sqlite3.Connection, chunk_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM chunks WHERE chunk_id = ?", (chunk_id,)
    ).fetchone()
    return dict(row) if row else None


def list_docs(
    conn: sqlite3.Connection, product: str | None = None
) -> list[dict[str, Any]]:
    sql = """
        SELECT product, doc_id, source_pdf,
               COUNT(*) AS chunk_count,
               MIN(page_start) AS first_page,
               MAX(page_end) AS last_page
        FROM chunks
    """
    params: list[Any] = []
    if product:
        sql += " WHERE product = ?"
        params.append(product)
    sql += " GROUP BY product, doc_id, source_pdf ORDER BY product, doc_id"
    rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def list_products(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT DISTINCT product FROM chunks ORDER BY product"
    ).fetchall()
    return [r["product"] for r in rows]


def get_section_range(
    conn: sqlite3.Connection,
    chunk_id: str,
    before: int = 1,
    after: int = 1,
) -> list[dict[str, Any]] | None:
    rows = conn.execute(
        """
        WITH target AS (
            SELECT rowid AS tid, doc_id FROM chunks WHERE chunk_id = ?
        )
        SELECT c.* FROM chunks c, target t
        WHERE c.doc_id = t.doc_id
          AND c.rowid BETWEEN t.tid - ? AND t.tid + ?
        ORDER BY c.rowid
        """,
        (chunk_id, before, after),
    ).fetchall()
    return [dict(r) for r in rows] if rows else None
