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


def _reset_server_state() -> None:
    server._conn = None
    server._pattern_cache = {}


def test_mcp_tools_use_index(monkeypatch, tmp_path: Path) -> None:
    db_path = tmp_path / "docs.db"
    chunk_id = _insert_chunk(db_path)
    monkeypatch.setattr(server, "DB_PATH", db_path)
    _reset_server_state()

    rows = server.search_docs("bigdatetime", product="ase15.5")
    section = server.get_section(chunk_id)
    products_payload = server.list_products_tool()

    assert rows[0]["chunk_id"] == chunk_id
    assert section is not None
    assert section["content"] == "bigdatetime and sp_configure reference"
    assert products_payload["products"] == ["ase15.5"]


def test_validate_code_sql_known_and_unknown_functions(monkeypatch, tmp_path: Path) -> None:
    db_path = tmp_path / "docs.db"
    _insert_chunk(db_path)
    monkeypatch.setattr(server, "DB_PATH", db_path)
    _reset_server_state()

    known = server.validate_code("SELECT convert(varchar, getdate())", product="ase15.5")
    assert known["valid"]
    assert known["errors"] == []

    # Unknown functions are soft warnings (may be user-defined); validity is unchanged.
    unknown = server.validate_code("SELECT my_unknown_func()", product="ase15.5")
    assert unknown["valid"]
    assert unknown["errors"] == []
    assert any(w["type"] == "unknown_function" for w in unknown["warnings"])


def test_validate_code_sql_alien_dialect_is_hard_error(monkeypatch, tmp_path: Path) -> None:
    db_path = tmp_path / "docs.db"
    _insert_chunk(db_path)
    monkeypatch.setattr(server, "DB_PATH", db_path)
    _reset_server_state()

    result = server.validate_code("SELECT TRY_CAST(x AS int)", product="ase15.5")
    assert not result["valid"]
    assert any(
        e["type"] == "alien_dialect" and e["dialect"] == "mssql"
        for e in result["errors"]
    )


def test_validate_code_dispatches_to_ps(monkeypatch, tmp_path: Path) -> None:
    db_path = tmp_path / "docs.db"
    _insert_chunk(db_path)
    monkeypatch.setattr(server, "DB_PATH", db_path)
    _reset_server_state()

    result = server.validate_code('MessageBox("Title")', product="pb12.5")
    assert result["product"] == "pb12.5"
    assert result["valid"]


def test_validate_code_missing_patterns_returns_info(monkeypatch, tmp_path: Path) -> None:
    db_path = tmp_path / "docs.db"
    _insert_chunk(db_path)
    monkeypatch.setattr(server, "DB_PATH", db_path)
    _reset_server_state()

    result = server.validate_code("select 1", product="not_a_product")
    assert result["valid"]
    assert any(i["type"] == "no_patterns" for i in result["info"])
