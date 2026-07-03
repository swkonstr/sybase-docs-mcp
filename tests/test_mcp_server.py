from pathlib import Path

from lib.index_db import init_db
from sybase_mcp import server


def _insert_chunk(db_path: Path) -> str:
    chunk_id = "ase15.5/sqlug/intro/0"
    conn = init_db(db_path)
    conn.execute(
        """
        INSERT INTO chunks (
            chunk_id, product, doc_id, section_path, section_title,
            block_type, page_start, page_end, source_pdf, content
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            chunk_id,
            "ase15.5",
            "sqlug",
            "Intro",
            "Intro",
            "narrative",
            1,
            1,
            "sqlug.pdf",
            "bigdatetime and sp_configure reference",
        ),
    )
    conn.commit()
    conn.close()
    return chunk_id


def test_mcp_tools_use_index(monkeypatch, tmp_path: Path) -> None:
    db_path = tmp_path / "docs.db"
    chunk_id = _insert_chunk(db_path)
    monkeypatch.setattr(server, "DB_PATH", db_path)
    server._conn = None

    rows = server.search_docs("bigdatetime", product="ase15.5")
    section = server.get_section(chunk_id)
    products_payload = server.list_products_tool()

    assert rows[0]["chunk_id"] == chunk_id
    assert section["content"] == "bigdatetime and sp_configure reference"
    assert products_payload["products"] == ["ase15.5"]
