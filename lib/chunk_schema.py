from typing import TypedDict

CHUNK_SCHEMA_VERSION = 3


class Chunk(TypedDict):
    chunk_id: str
    product: str
    doc_id: str
    section_path: str | None
    section_title: str | None
    block_type: str
    page_start: int | None
    page_end: int | None
    source_pdf: str
    content: str

    item_type: str | None
    hierarchy_level: int | None
    table_rows: int | None
    table_cols: int | None
    code_language: str | None


def validate_chunk(chunk: dict) -> Chunk:
    required = {
        "chunk_id",
        "product",
        "doc_id",
        "section_path",
        "section_title",
        "block_type",
        "source_pdf",
        "content",
    }
    missing = sorted(required.difference(chunk))
    if missing:
        raise ValueError(f"Chunk missing required keys: {', '.join(missing)}")
    if not chunk["content"] or not str(chunk["content"]).strip():
        raise ValueError("Chunk content is empty")
    return chunk  # type: ignore[return-value]
