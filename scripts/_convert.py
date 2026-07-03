"""Internal subprocess entry: Docling PDF → Markdown + items.jsonl.

Called by scripts/docling_export.py via subprocess.
Args: <pdf_path> <md_out_path> <items_out_path> [--page-range START END] [--batch-label LABEL]
"""

import argparse
import json
import time
from datetime import datetime
from pathlib import Path

import httpx as _httpx
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions, TableFormerMode
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import ContentLayer, TableItem
from huggingface_hub.utils._http import (
    close_session as _close_hf_session,
)
from huggingface_hub.utils._http import (
    set_client_factory as _set_hf_client_factory,
)

# SSL workaround for corporate proxy (MITM certificate inspection)
_set_hf_client_factory(lambda: _httpx.Client(verify=False))
_close_hf_session()


def _log(msg: str, prefix: str = "docling") -> None:
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] [{prefix}] {msg}", flush=True)


def _count_pages(pdf_path: Path) -> int:
    try:
        import pymupdf

        doc = pymupdf.open(str(pdf_path))
        n = doc.page_count
        doc.close()
        return n
    except Exception:
        return 0


def _page_of(item) -> int | None:
    prov = getattr(item, "prov", None)
    if prov:
        return getattr(prov[0], "page_no", None)
    return None


def _to_table_md(item: TableItem, doc) -> str:
    try:
        import pandas as pd

        df: pd.DataFrame = item.export_to_dataframe(doc)
        return df.to_markdown(index=False, disable_numparse=True)
    except Exception:
        lines = ["| " + " | ".join(str(c.text) for c in row) + " |" for row in item.data.grid]
        if not lines:
            return ""
        header = lines[0]
        sep = "|" + "|".join("---" for _ in range(len(lines[0].split("|")) - 2)) + "|"
        return "\n".join([header, sep] + lines[1:])


def _emit_item(f, item, level: int, doc) -> None:
    label = item.label.value if hasattr(item.label, "value") else str(item.label)
    text = getattr(item, "text", "") or ""
    page = _page_of(item)
    is_code = hasattr(item, "code_language") or label.lower() == "code"

    if isinstance(item, TableItem):
        rows = len(item.data.grid) if hasattr(item.data, "grid") else None
        cols = len(item.data.grid[0]) if rows and item.data.grid else None
        f.write(
            json.dumps(
                {
                    "type": "table",
                    "label": label,
                    "level": level,
                    "text": _to_table_md(item, doc),
                    "page": page,
                    "rows": rows,
                    "cols": cols,
                },
                ensure_ascii=False,
            )
            + "\n"
        )
    elif is_code:
        lang = getattr(item, "code_language", None)
        f.write(
            json.dumps(
                {
                    "type": "code",
                    "label": label,
                    "level": level,
                    "text": text,
                    "page": page,
                    "language": lang,
                },
                ensure_ascii=False,
            )
            + "\n"
        )
    else:
        f.write(
            json.dumps(
                {"type": "text", "label": label, "level": level, "text": text, "page": page},
                ensure_ascii=False,
            )
            + "\n"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf", type=Path)
    parser.add_argument("md_out", type=Path)
    parser.add_argument("items_out", type=Path)
    parser.add_argument("--page-range", nargs=2, type=int, metavar=("START", "END"))
    parser.add_argument("--batch-label", type=str, default="")
    args = parser.parse_args()

    pdf_path = args.pdf
    md_path = args.md_out
    items_path = args.items_out
    page_range = tuple(args.page_range) if args.page_range else None
    log_prefix = args.batch_label if args.batch_label else "docling"

    total_pages = _count_pages(pdf_path)
    if page_range:
        pagemsg = f"pages {page_range[0]}-{page_range[1]} of {total_pages}"
        _log(f"File: {pdf_path.name}, {pagemsg}", prefix=log_prefix)
    else:
        _log(f"File: {pdf_path.name}, pages: {total_pages}", prefix=log_prefix)

    pipeline_options = PdfPipelineOptions(
        do_ocr=False,
        do_table_structure=True,
        do_code_enrichment=False,
    )
    pipeline_options.table_structure_options.mode = TableFormerMode.ACCURATE

    t0 = time.time()
    converter = DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options),
        }
    )
    kwargs = {}
    if page_range:
        kwargs["page_range"] = page_range
    _log("Docling loaded.", prefix=log_prefix)
    result = converter.convert(str(pdf_path), **kwargs)
    doc = result.document
    t1 = time.time()

    md_text = doc.export_to_markdown()
    md_path.write_text(md_text, encoding="utf-8")

    item_count = 0
    with items_path.open("w", encoding="utf-8") as f:
        for item, level in doc.iterate_items(
            included_content_layers={ContentLayer.BODY},
        ):
            _emit_item(f, item, level, doc)
            item_count += 1

    _log(
        f"Convert done in {t1 - t0:.1f}s. Markdown: {len(md_text)} chars. Items: {item_count}",
        prefix=log_prefix,
    )


if __name__ == "__main__":
    main()
