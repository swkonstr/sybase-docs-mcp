"""Build SQLite FTS5 index from chunks.jsonl."""
import contextlib
import json
import sqlite3
from datetime import date

from lib.chunk_schema import CHUNK_SCHEMA_VERSION, validate_chunk
from lib.index_db import connect, init_db, rebuild_fts
from lib.paths import CHUNKS_DIR, DB_PATH, MANIFEST


def _migrate_schema(conn: sqlite3.Connection) -> None:
    for col, col_type in [("item_type", "TEXT"), ("hierarchy_level", "INTEGER")]:
        with contextlib.suppress(sqlite3.OperationalError):
            conn.execute(f"ALTER TABLE chunks ADD COLUMN {col} {col_type}")


def main(product: str | None = None):
    chunks_file = CHUNKS_DIR / "chunks.jsonl"
    if not chunks_file.exists():
        print(f"Missing {chunks_file}. Run build_chunks.py after export.")
        raise SystemExit(1)

    # Schema migration: add new columns + recreate FTS5 table
    conn = connect(DB_PATH)
    _migrate_schema(conn)
    conn.executescript("""
        DROP TRIGGER IF EXISTS chunks_ai;
        DROP TRIGGER IF EXISTS chunks_ad;
        DROP TABLE IF EXISTS chunks_fts;
    """)
    conn.commit()
    conn.close()

    conn = init_db(DB_PATH)

    if product:
        conn.execute("DELETE FROM chunks WHERE product = ?", (product,))
    else:
        conn.execute("DELETE FROM chunks")

    count = 0
    with chunks_file.open(encoding="utf-8") as f:
        for line in f:
            c = validate_chunk(json.loads(line))
            if product and c.get("product") != product:
                continue
            conn.execute(
                """
                INSERT INTO chunks (
                    chunk_id, product, doc_id, section_path, section_title,
                    block_type, page_start, page_end, source_pdf, content,
                    item_type, hierarchy_level
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    c["chunk_id"],
                    c["product"],
                    c["doc_id"],
                    c.get("section_path"),
                    c.get("section_title"),
                    c["block_type"],
                    c.get("page_start"),
                    c.get("page_end"),
                    c.get("source_pdf"),
                    c["content"],
                    c.get("item_type"),
                    c.get("hierarchy_level"),
                ),
            )
            count += 1
    rebuild_fts(conn)
    conn.commit()
    # VACUUM reclaims freelist pages left by FTS5 rebuild (can be 99% of file)
    conn.execute("VACUUM")
    conn.commit()
    conn.close()

    if MANIFEST.exists():
        m = json.loads(MANIFEST.read_text(encoding="utf-8"))
        m["chunk_count"] = count
        m["build_date"] = date.today().isoformat()
        m["chunk_schema_version"] = CHUNK_SCHEMA_VERSION
        MANIFEST.write_text(json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")

    suffix = f" (product={product})" if product else ""
    print(f"Indexed {count} chunks -> {DB_PATH}{suffix}")

    from scripts.build_tool_docs import main as build_tool_docs_main
    build_tool_docs_main()


if __name__ == "__main__":
    import sys
    product = sys.argv[1] if len(sys.argv) > 1 else None
    main(product=product)
