"""Build structure-aware chunks from Docling items.jsonl."""
from __future__ import annotations

import json
import re
from pathlib import Path

from lib.chunk_schema import Chunk
from lib.paths import CHUNKS_DIR, EXPORT_DIR
from lib.text_cleanup import cleanup_text

MAX_NARRATIVE = 2000
OVERLAP = 80

FURNITURE_LABELS = {"footnote"}
HEADING_LABELS = {"section_header"}
ATOMIC_TYPES = {"table", "code"}


def slug(s: str) -> str:
    s = re.sub(r"[^\w\s-]", "", s.lower())
    return re.sub(r"[-\s]+", "-", s).strip("-")[:80]


def _read_items(items_path: Path) -> list[dict]:
    with items_path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def _clean_items(items: list[dict]) -> list[dict]:
    return [it for it in items if it.get("label") not in FURNITURE_LABELS]


def _section_title_from_item(item: dict) -> str:
    text = item.get("text", "") or ""
    return text.strip().lstrip("#").strip()


def _split_large_text(text: str) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if len(text) <= MAX_NARRATIVE:
        return [text]
    parts: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + MAX_NARRATIVE, len(text))
        if end < len(text):
            candidate = text[start:end]
            boundary = max(
                candidate.rfind("\n"),
                candidate.rfind(". "),
                candidate.rfind("; "),
            )
            if boundary > MAX_NARRATIVE // 2:
                end = start + boundary + 1
        parts.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - OVERLAP, start + 1)
    return [part for part in parts if part]


def split_narrative(text: str) -> list[str]:
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    if not paragraphs:
        return []
    parts: list[str] = []
    current = ""
    for paragraph in paragraphs:
        if len(paragraph) > MAX_NARRATIVE:
            if current:
                parts.append(current.strip())
                current = ""
            parts.extend(_split_large_text(paragraph))
            continue
        candidate = f"{current}\n\n{paragraph}".strip() if current else paragraph
        if len(candidate) <= MAX_NARRATIVE:
            current = candidate
            continue
        if current:
            parts.append(current.strip())
        current = paragraph
    if current:
        parts.append(current.strip())
    return parts


def chunk_items(items_path: Path, product: str) -> list[Chunk]:
    raw = _read_items(items_path)
    items = _clean_items(raw)
    if not items:
        return []

    doc_id = items_path.stem.replace(".items", "")
    source_pdf = f"{doc_id}.pdf"

    chunks: list[Chunk] = []
    current_section = doc_id
    current_page: int | None = None
    narrative_buffer: list[str] = []
    narrative_start_page: int | None = None
    idx = 0
    seen_content: set[tuple[str, str, str]] = set()

    def _is_dup(content: str, block_type: str) -> bool:
        key = (doc_id, block_type, content)
        if key in seen_content:
            return True
        seen_content.add(key)
        return False

    def flush_narrative() -> None:
        nonlocal idx, narrative_start_page
        text = "\n\n".join(narrative_buffer).strip()
        if not text:
            return
        start_page = narrative_start_page or current_page
        for part in split_narrative(text):
            if _is_dup(part, "narrative"):
                continue
            chunks.append(
                Chunk(
                    chunk_id=f"{product}/{doc_id}/{slug(current_section)}/{idx}",
                    product=product,
                    doc_id=doc_id,
                    section_path=current_section,
                    section_title=current_section,
                    block_type="narrative",
                    page_start=start_page,
                    page_end=current_page,
                    source_pdf=source_pdf,
                    content=part,
                    item_type="narrative",
                    hierarchy_level=None,
                    table_rows=None,
                    table_cols=None,
                    code_language=None,
                )
            )
            idx += 1
        narrative_start_page = None

    def emit_atomic(item: dict, block_type: str) -> None:
        nonlocal idx, current_page
        content = cleanup_text(item.get("text", "") or "")
        if not content:
            return
        page = item.get("page") or current_page
        if page:
            current_page = page
        if _is_dup(content, block_type):
            return
        chunks.append(
            Chunk(
                chunk_id=f"{product}/{doc_id}/{slug(current_section)}/{idx}",
                product=product,
                doc_id=doc_id,
                section_path=current_section,
                section_title=current_section,
                block_type=block_type,
                page_start=page,
                page_end=page,
                source_pdf=source_pdf,
                content=content,
                item_type=item.get("label"),
                hierarchy_level=item.get("level"),
                table_rows=item.get("rows") if block_type == "table" else None,
                table_cols=item.get("cols") if block_type == "table" else None,
                code_language=item.get("language") if block_type == "code" else None,
            )
        )
        idx += 1

    for item in items:
        label = item.get("label", "")
        item_type = item.get("type", "text")
        page = item.get("page")

        if page:
            current_page = page

        if label in HEADING_LABELS:
            # Update section context without flushing; flushing at every
            # heading fragments narrative and hurts retrieval quality.
            # Keep the heading text in the narrative buffer so the chunk
            # remains searchable by its heading terms.
            current_section = _section_title_from_item(item)
            heading_text = (item.get("text", "") or "").strip()
            if heading_text:
                if not narrative_buffer and page:
                    narrative_start_page = page
                narrative_buffer.append(heading_text)
        elif item_type in ATOMIC_TYPES:
            flush_narrative()
            emit_atomic(item, block_type=item_type)
        elif item_type == "text":
            text = (item.get("text", "") or "").strip()
            if text:
                if not narrative_buffer and page:
                    narrative_start_page = page
                narrative_buffer.append(text)

    flush_narrative()
    return chunks


def main():
    CHUNKS_DIR.mkdir(parents=True, exist_ok=True)
    all_chunks: list[dict] = []
    for product_dir in sorted(EXPORT_DIR.iterdir()):
        if not product_dir.is_dir():
            continue
        product = product_dir.name
        for items_file in sorted(product_dir.glob("*.items.jsonl")):
            all_chunks.extend(chunk_items(items_file, product))

    if not all_chunks:
        print(f"No chunks generated from {EXPORT_DIR}")
        raise SystemExit(1)

    out = CHUNKS_DIR / "chunks.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for c in all_chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    print(f"Wrote {len(all_chunks)} chunks -> {out}")


if __name__ == "__main__":
    main()
