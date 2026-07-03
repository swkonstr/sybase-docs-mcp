import json
from pathlib import Path

from scripts.build_chunks import (
    MAX_NARRATIVE,
    chunk_items,
    split_narrative,
)


def _write_items(items_path: Path, items: list[dict]) -> None:
    items_path.parent.mkdir(parents=True, exist_ok=True)
    with items_path.open("w", encoding="utf-8") as f:
        for item in items:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")


def test_split_narrative_overlap() -> None:
    text = "x" * (MAX_NARRATIVE + 300)
    parts = split_narrative(text)
    assert len(parts) == 2
    assert len(parts[0]) == MAX_NARRATIVE
    assert len(parts[1]) > 0


def test_chunk_items_emits_code_narrative_and_table(tmp_path: Path) -> None:
    items_file = tmp_path / "ase15.5" / "doc1.items.jsonl"
    _write_items(
        items_file,
        [
            {
                "type": "text", "label": "section_header",
                "level": 1, "text": "Heading", "page": None,
            },
            {
                "type": "text", "label": "text",
                "level": 2, "text": "Line one.\nLine two.", "page": None,
            },
            {
                "type": "code", "label": "code",
                "level": 2, "text": "select 1", "page": None, "language": "sql",
            },
            {
                "type": "table",
                "label": "table",
                "level": 2,
                "text": "| col1 | col2 |\n| v1  | v2  |\n| v3  | v4  |",
                "page": None,
                "rows": 3,
                "cols": 2,
            },
        ],
    )
    chunks = chunk_items(items_file, "ase15.5")
    block_types = {chunk["block_type"] for chunk in chunks}
    assert "narrative" in block_types
    assert "code" in block_types
    assert "table" in block_types


def test_chunk_items_uses_section_header_and_page(tmp_path: Path) -> None:
    items_file = tmp_path / "ase15.5" / "doc1.items.jsonl"
    _write_items(
        items_file,
        [
            {
                "type": "text",
                "label": "section_header",
                "level": 1,
                "text": "Chapter 7: Creating Databases and Tables",
                "page": 250,
            },
            {
                "type": "text", "label": "text",
                "level": 2, "text": "Enforcing data integrity.", "page": 251,
            },
            {
                "type": "text", "label": "text",
                "level": 2, "text": "Index entry text.", "page": 252,
            },
        ],
    )
    chunks = chunk_items(items_file, "ase15.5")
    assert len(chunks) == 1
    assert chunks[0]["section_title"] == "Chapter 7: Creating Databases and Tables"
    assert chunks[0]["page_start"] == 250
    assert chunks[0]["page_end"] == 252


def test_chunk_items_page_from_item_provenance(tmp_path: Path) -> None:
    items_file = tmp_path / "ase15.5" / "doc1.items.jsonl"
    _write_items(
        items_file,
        [
            {
                "type": "text", "label": "section_header",
                "level": 1, "text": "Altering tables", "page": 290,
            },
            {
                "type": "text", "label": "text",
                "level": 2, "text": "You cannot convert an existing column datatype.", "page": 290,
            },
        ],
    )
    chunks = chunk_items(items_file, "ase15.5")
    assert chunks[0]["page_start"] == 290


def test_chunk_items_metadata_fields(tmp_path: Path) -> None:
    items_file = tmp_path / "ase15.5" / "doc1.items.jsonl"
    _write_items(
        items_file,
        [
            {"type": "text", "label": "section_header", "level": 1, "text": "Section", "page": 1},
            {
                "type": "table",
                "label": "table",
                "level": 2,
                "text": "| a | b |",
                "page": 2,
                "rows": 3,
                "cols": 2,
            },
            {
                "type": "code",
                "label": "code",
                "level": 2,
                "text": "sp_configure 'max memory', 1",
                "page": 3,
                "language": "sql",
            },
        ],
    )
    chunks = chunk_items(items_file, "ase15.5")

    table_chunk = [c for c in chunks if c["block_type"] == "table"][0]
    assert table_chunk["table_rows"] == 3
    assert table_chunk["table_cols"] == 2
    assert table_chunk["item_type"] == "table"
    assert table_chunk["hierarchy_level"] == 2

    code_chunk = [c for c in chunks if c["block_type"] == "code"][0]
    assert code_chunk["code_language"] == "sql"
    assert code_chunk["item_type"] == "code"
    assert code_chunk["hierarchy_level"] == 2


def test_chunk_items_empty_body_returns_empty(tmp_path: Path) -> None:
    items_file = tmp_path / "ase15.5" / "empty.items.jsonl"
    _write_items(items_file, [])
    chunks = chunk_items(items_file, "ase15.5")
    assert chunks == []


def test_chunk_items_heading_propagates_to_section_title(tmp_path: Path) -> None:
    items_file = tmp_path / "pb12.5" / "psref.items.jsonl"
    _write_items(
        items_file,
        [
            {
                "type": "text",
                "label": "section_header",
                "level": 1,
                "text": "Asc",
                "page": 100,
            },
            {
                "type": "text",
                "label": "text",
                "level": 2,
                "text": "Returns the ASCII code of the first character.",
                "page": 100,
            },
        ],
    )
    chunks = chunk_items(items_file, "pb12.5")
    assert len(chunks) == 1
    assert chunks[0]["section_title"] == "Asc"
    assert chunks[0]["section_path"] == "Asc"
    assert chunks[0]["chunk_id"].startswith("pb12.5/psref/asc/")


def test_chunk_items_footnote_items_are_filtered(tmp_path: Path) -> None:
    items_file = tmp_path / "ase15.5" / "doc1.items.jsonl"
    _write_items(
        items_file,
        [
            {
                "type": "text",
                "label": "section_header",
                "level": 1,
                "text": "Chapter 1",
                "page": 1,
            },
            {
                "type": "text",
                "label": "text",
                "level": 2,
                "text": "Main body text.",
                "page": 1,
            },
            {
                "type": "text",
                "label": "footnote",
                "level": 2,
                "text": "This is a footnote and should be removed.",
                "page": 1,
            },
        ],
    )
    chunks = chunk_items(items_file, "ase15.5")
    assert len(chunks) == 1
    assert "footnote" not in chunks[0]["content"]


def test_chunk_items_section_path_equals_section_title(tmp_path: Path) -> None:
    items_file = tmp_path / "pb12.5" / "psref.items.jsonl"
    _write_items(
        items_file,
        [
            {
                "type": "text",
                "label": "section_header",
                "level": 1,
                "text": "ArrangeSheets",
                "page": 200,
            },
            {
                "type": "code",
                "label": "code",
                "level": 2,
                "text": "integer li_return\\nli_return = w_sheet.ArrangeSheets()",
                "page": 200,
                "language": "powershell",
            },
        ],
    )
    chunks = chunk_items(items_file, "pb12.5")
    code_chunk = [c for c in chunks if c["block_type"] == "code"][0]
    assert code_chunk["section_title"] == code_chunk["section_path"]
    assert code_chunk["section_title"] == "ArrangeSheets"
