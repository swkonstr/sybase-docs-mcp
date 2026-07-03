"""Export PDF to Markdown + items.jsonl via Docling (ACCURATE + code enrichment).

Uses scripts/_convert.py in a subprocess for crash isolation.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import NotRequired, TypedDict

from lib.paths import EXPORT_DIR, SOURCE_PDF
from lib.text_cleanup import cleanup_text


class ExportResult(TypedDict):
    pdf_file: str
    doc_id: str
    output_path: str
    engine: str
    diagnostics_report: str | None
    skipped: bool
    pages: NotRequired[int]
    dedup_removed: NotRequired[int]


def product_from_pdf(pdf_path: Path) -> str:
    return pdf_path.parent.name


def output_path(product: str, doc_id: str) -> Path:
    return EXPORT_DIR / product / f"{doc_id}.md"


def items_path(product: str, doc_id: str) -> Path:
    return EXPORT_DIR / product / f"{doc_id}.items.jsonl"


class DoclingExportError(RuntimeError):
    pass


def _dedup_items(items_text: str) -> tuple[str, int]:
    """Remove duplicate items by (type, content) from JSONL string.
    First occurrence wins; returns (deduped_text, removed_count)."""
    import json as json_mod

    seen: set[tuple[str, str]] = set()
    kept_lines: list[str] = []
    removed = 0
    for line in items_text.splitlines(keepends=True):
        if not line.strip():
            continue
        item = json_mod.loads(line)
        content = (item.get("text", "") or "").strip()
        key = (item.get("type", "?"), content)
        if key in seen:
            removed += 1
            continue
        seen.add(key)
        kept_lines.append(line)
    return "".join(kept_lines), removed


def _get_ca_bundle() -> str | None:
    try:
        import certifi
        return certifi.where()
    except Exception:
        return None


def _run_docling_subprocess(
    pdf_path: Path, md_path: Path, items_out: Path,
    batch_label: str = "",
) -> subprocess.Popen[str]:
    import io
    import os

    import psutil

    convert_script = Path(__file__).resolve().parent / "_convert.py"
    cmd = [
        sys.executable,
        str(convert_script),
        str(pdf_path),
        str(md_path),
        str(items_out),
    ]
    if batch_label:
        cmd += ["--batch-label", batch_label]
    env = os.environ.copy()
    env["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
    env["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
    bundle = _get_ca_bundle()
    if bundle:
        env["SSL_CERT_FILE"] = bundle
    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)

    def _read_stream(stream, buf, echo_to) -> None:
        if stream is None:
            return
        for line in stream:
            echo_to.write(line)
            echo_to.flush()
            buf.write(line)

    t_out = threading.Thread(target=_read_stream, args=(proc.stdout, stdout_buf, sys.stdout))
    t_err = threading.Thread(target=_read_stream, args=(proc.stderr, stderr_buf, sys.stderr))
    t_out.start()
    t_err.start()
    t_out.join()
    t_err.join()
    proc.wait()

    # Clean up process tree to prevent orphaned PyTorch workers
    try:
        pp = psutil.Process(proc.pid)
        children = pp.children(recursive=True)
        for child in children:
            child.kill()
        psutil.wait_procs(children, timeout=5)
    except psutil.NoSuchProcess:
        pass

    proc.stdout = stdout_buf.getvalue()  # type: ignore[assignment]
    proc.stderr = stderr_buf.getvalue()  # type: ignore[assignment]
    return proc


def _export_with_docling(
    pdf_path: Path,
) -> tuple[str, Path | None]:
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_md = Path(tmp_dir) / "docling.md"
        tmp_items = Path(tmp_dir) / "docling.items.jsonl"
        proc = _run_docling_subprocess(pdf_path, tmp_md, tmp_items)
        if proc.returncode != 0:
            stderr_text = (proc.stderr or "").strip()
            if stderr_text:
                print(stderr_text, file=sys.stderr, flush=True)
            raise DoclingExportError(
                f"Docling export failed (code={proc.returncode}).",
            )
        return cleanup_text(tmp_md.read_text(encoding="utf-8")), None


def _export_in_batches(
    pdf_path: Path,
    doc_id: str,
    batch_size: int = 20,
    page_overlap: int = 1,
) -> tuple[str, str, Path | None, int]:
    try:
        import pymupdf
    except ImportError:
        raise DoclingExportError("pymupdf required for batch export")

    import json as json_mod

    src = pymupdf.open(str(pdf_path))
    try:
        total_pages = src.page_count
    except Exception:
        src.close()
        raise

    batch_ranges: list[tuple[int, int]] = []
    for start in range(0, total_pages, batch_size):
        b_start = start + 1
        b_end = min(total_pages, start + batch_size + page_overlap)
        batch_ranges.append((b_start, b_end))
    total_batches = len(batch_ranges)

    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(
        f"[{ts}] [batch] Splitting {pdf_path.name} ({total_pages} pages) "
        f"into {total_batches} batches of {batch_size}+{page_overlap} overlap",
        flush=True,
    )

    combined_md_parts: list[str] = []
    combined_items_parts: list[str] = []

    # Phase 1: prepare all fragment PDFs upfront
    split_pdfs: list[tuple[Path, int, int]] = []
    with tempfile.TemporaryDirectory() as split_dir:
        for idx, (b_start, b_end) in enumerate(batch_ranges, start=1):
            split_pdf = Path(split_dir) / f"{doc_id}_p{b_start:04d}-{b_end:04d}.pdf"
            dst = pymupdf.open()
            try:
                dst.insert_pdf(src, from_page=b_start - 1, to_page=b_end - 1)
                dst.save(str(split_pdf))
            finally:
                dst.close()
            split_pdfs.append((split_pdf, b_start, b_end))

        src.close()

        # Phase 2: convert all fragments
        for idx, (split_pdf, b_start, b_end) in enumerate(split_pdfs, start=1):
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            print(
                f"[{ts}] [batch {idx:02d}/{total_batches}] Converting pages {b_start}-{b_end}...",
                flush=True,
            )
            with tempfile.TemporaryDirectory() as tmp_dir:
                tmp_md = Path(tmp_dir) / f"{doc_id}_{b_start}-{b_end}.md"
                tmp_items = Path(tmp_dir) / f"{doc_id}_{b_start}-{b_end}.items.jsonl"

                batch_label = f"{idx:02d}/{total_batches}"
                proc = _run_docling_subprocess(
                    split_pdf, tmp_md, tmp_items, batch_label=batch_label,
                )
                if proc.returncode != 0:
                    stderr_text = (proc.stderr or "").strip()
                    if stderr_text:
                        print(stderr_text, file=sys.stderr, flush=True)
                    raise DoclingExportError(
                        f"Batch {idx:02d}/{total_batches} ({b_start}-{b_end}) failed "
                        f"(code={proc.returncode}).",
                    )
                combined_md_parts.append(tmp_md.read_text(encoding="utf-8"))

                # Correct item page numbers from batch-local to global
                page_offset = b_start - 1
                batch_items_lines: list[str] = []
                for item_line in tmp_items.read_text(encoding="utf-8").splitlines():
                    if not item_line.strip():
                        continue
                    item = json_mod.loads(item_line)
                    if item.get("page") is not None:
                        item["page"] += page_offset
                    # Dedup: skip overlap page (first page of batch 2+)
                    if idx > 1 and item.get("page") == b_start:
                        continue
                    batch_items_lines.append(json_mod.dumps(item, ensure_ascii=False) + "\n")
                combined_items_parts.extend(batch_items_lines)

    combined_md = cleanup_text("\n\n".join(combined_md_parts))
    combined_items = "".join(combined_items_parts)

    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(
        f"[{ts}] [batch] Merged {total_batches} batches: "
        f"{len(combined_md)} md chars, {len(combined_items)} items chars",
        flush=True,
    )
    return combined_md, combined_items, None, total_pages


def export_pdf(
    pdf_path: Path,
    doc_id: str,
) -> tuple[Path, str, Path | None]:
    product = product_from_pdf(pdf_path)
    md, report_path = _export_with_docling(pdf_path=pdf_path)

    out_path = output_path(product, doc_id)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    frontmatter = (
        f"---\n"
        f"source: {pdf_path.name}\n"
        f"product: {product}\n"
        f"doc_id: {doc_id}\n"
        f"section: {pdf_path.stem}\n"
        f"export_engine: docling_v2\n"
        f"---\n\n"
    )
    out_path.write_text(frontmatter + md, encoding="utf-8")

    return out_path, "docling_v2", report_path


def export_if_missing(
    pdf_path: Path,
    doc_id: str,
    force: bool = False,
    dedup: bool = True,
) -> ExportResult:
    product = product_from_pdf(pdf_path)
    out = output_path(product, doc_id)
    items = items_path(product, doc_id)
    items.parent.mkdir(parents=True, exist_ok=True)

    if out.exists() and items.exists() and not force:
        print(f"Skip (already in library): {out}")
        return {
            "pdf_file": pdf_path.name,
            "product": product,
            "doc_id": doc_id,
            "output_path": str(out),
            "engine": "docling_v2",
            "diagnostics_report": None,
            "skipped": True,
        }

    # Run export — _export_in_batches handles single-shot or batch conversion
    raw_md, raw_items, report_path, total_pages = _export_in_batches(
        pdf_path=pdf_path,
        doc_id=doc_id,
    )

    dedup_removed = 0
    if dedup:
        raw_items, dedup_removed = _dedup_items(raw_items)
        if dedup_removed:
            print(f"  Dedup removed {dedup_removed} duplicate items")

    out.parent.mkdir(parents=True, exist_ok=True)
    frontmatter = (
        f"---\n"
        f"source: {pdf_path.name}\n"
        f"product: {product}\n"
        f"doc_id: {doc_id}\n"
        f"section: {pdf_path.stem}\n"
        f"export_engine: docling_v2\n"
        f"---\n\n"
    )
    out.write_text(frontmatter + raw_md, encoding="utf-8")
    items.write_text(raw_items, encoding="utf-8")

    return {
        "pdf_file": pdf_path.name,
        "product": product,
        "doc_id": doc_id,
        "output_path": str(out),
        "engine": "docling_v2",
        "diagnostics_report": None,
        "skipped": False,
        "pages": total_pages,
        "dedup_removed": dedup_removed,
    }


def discover_pdfs() -> list[tuple[Path, str]]:
    """Scan source/pdf/products/ for PDFs. Returns (pdf_path, product_code)."""
    if not SOURCE_PDF.exists():
        return []
    result: list[tuple[Path, str]] = []
    for entry in sorted(SOURCE_PDF.iterdir()):
        if entry.is_dir():
            product = entry.name
            for pdf in sorted(entry.glob("*.pdf")):
                result.append((pdf, product))
    # Fallback: scan root for flat PDFs (backward compat)
    if not result:
        for pdf in sorted(SOURCE_PDF.glob("*.pdf")):
            result.append((pdf, pdf.stem))
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--doc-id")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--no-dedup", action="store_true",
                        help="Disable content dedup at item level")
    args = parser.parse_args()

    dedup = not args.no_dedup

    if args.pdf:
        if not args.pdf.exists():
            print(f"PDF not found: {args.pdf}")
            raise SystemExit(1)
        doc_id = args.doc_id or args.pdf.stem
        try:
            out = export_if_missing(
                args.pdf,
                doc_id=doc_id,
                force=args.force,
                dedup=dedup,
            )
        except DoclingExportError as exc:
            print(str(exc))
            raise SystemExit(1) from exc
        if out["skipped"]:
            print(f"Skip (already in library): {out['output_path']}")
            return
        r = out.get("dedup_removed", 0)
        print(f"Exported -> {out['output_path']} (engine={out['engine']}, dedup_removed={r})")
        return

    pdfs = discover_pdfs()
    if not pdfs:
        print("No PDF found in source/pdf/. Add files and rerun.")
        raise SystemExit(1)

    converted = 0
    for pdf_path, product in pdfs:
        try:
            out = export_if_missing(
                pdf_path,
                doc_id=pdf_path.stem,
                force=args.force,
                dedup=dedup,
            )
        except DoclingExportError as exc:
            print(str(exc))
            raise SystemExit(1) from exc
        if out["skipped"]:
            continue
        converted += 1
        r = out.get("dedup_removed", 0)
        print(
            f"Exported -> {out['output_path']}"
            f" (product={product}, engine={out['engine']}, dedup_removed={r})"
        )
    print(f"Processed PDF files: {len(pdfs)}, converted: {converted}")


if __name__ == "__main__":
    main()
