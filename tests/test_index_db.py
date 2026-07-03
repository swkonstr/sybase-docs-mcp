from pathlib import Path

from lib.index_db import get_chunk, init_db, list_products, search


def _insert_chunk(db_path: Path) -> None:
    conn = init_db(db_path)
    conn.execute(
        """
        INSERT INTO chunks (
            chunk_id, product, doc_id, section_path, section_title,
            block_type, page_start, page_end, source_pdf, content
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "ase15.5/sqlug/intro/0",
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


def test_search_and_filters(tmp_path: Path) -> None:
    db_path = tmp_path / "docs.db"
    _insert_chunk(db_path)
    conn = init_db(db_path)
    rows = search(conn, 'bigdatetime "or"')
    assert rows
    rows_nl = search(
        conn,
        "How can I use bigdatetime and sp_configure in table transfer operation",
    )
    assert rows_nl
    rows_filtered = search(conn, "bigdatetime", product="ase15.5", block_type="narrative")
    assert len(rows_filtered) == 1
    rows_wrong_filter = search(conn, "bigdatetime", product="pb12.5")
    assert rows_wrong_filter == []
    conn.close()


def test_get_chunk_and_products(tmp_path: Path) -> None:
    db_path = tmp_path / "docs.db"
    _insert_chunk(db_path)
    conn = init_db(db_path)
    chunk = get_chunk(conn, "ase15.5/sqlug/intro/0")
    assert chunk is not None
    assert chunk["doc_id"] == "sqlug"
    assert list_products(conn) == ["ase15.5"]
    conn.close()
