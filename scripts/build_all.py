"""Run full pipeline: export -> validate -> chunks -> sql_patterns -> index."""
import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from lib.paths import EXPORT_DIR, MANIFEST, ROOT
from lib.tee import _Tee
from scripts.build_chunks import main as build_chunks_main
from scripts.build_code_patterns import main as build_code_patterns_main
from scripts.build_index import main as build_index_main
from scripts.docling_export import discover_pdfs, export_if_missing, product_from_pdf
from scripts.eval_retrieval import compare_reports, evaluate
from scripts.validate_export import main as validate_export_main

_step_start: float | None = None


def log_step(msg: str) -> None:
    global _step_start
    _step_start = time.time()
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"\n[{ts}] {msg}", flush=True)


def log_done() -> None:
    elapsed = time.time() - _step_start if _step_start else 0
    print(f"  OK ({elapsed:.1f}s)", flush=True)


def _set_docling_version() -> None:
    manifest = _load_manifest()
    if not manifest:
        return
    try:
        from docling import __version__ as docling_version
    except Exception:
        return
    manifest["docling_version"] = docling_version
    _write_manifest(manifest)


def _load_manifest() -> dict:
    if not MANIFEST.exists():
        return {}
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def _write_manifest(manifest: dict) -> None:
    MANIFEST.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")


def _record_export(manifest: dict, export_result: dict, product: str) -> None:
    documents = manifest.setdefault("documents", [])
    src_path = f"source/pdf/{product}/{export_result['pdf_file']}"
    entry = None
    for doc in documents:
        if doc.get("file") == src_path:
            entry = doc
            break
    if entry is None:
        entry = {"file": src_path, "product": product, "title": export_result["doc_id"]}
        documents.append(entry)
    entry["product"] = product
    entry["doc_id"] = export_result["doc_id"]
    output_path = Path(export_result["output_path"])
    try:
        entry["export_output"] = output_path.relative_to(ROOT).as_posix()
    except ValueError:
        entry["export_output"] = str(output_path)
    entry["export_engine"] = export_result["engine"]
    entry["export_diagnostics_report"] = export_result["diagnostics_report"]
    if not export_result.get("skipped"):
        entry["export_updated_at"] = datetime.now(timezone.utc).isoformat()
    if "pages" in export_result:
        entry["pages"] = export_result["pages"]


def _products_from_export_dir() -> list[str]:
    if not EXPORT_DIR.exists():
        return []
    return sorted(
        d.name for d in EXPORT_DIR.iterdir() if d.is_dir()
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-export", action="store_true")
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--doc-id")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--label", type=str, default="")
    parser.add_argument("--run-eval", action="store_true")
    parser.add_argument("--tolerance-percent", type=float, default=0.0)
    args = parser.parse_args()

    with _Tee(label=args.label) as tee:
        print(f"Log: {tee.log_path}", flush=True)

        t_pipeline = time.time()
        log_step("Loading manifest")
        manifest = _load_manifest()
        log_done()
        exported_results: list[dict] = []
        if not args.skip_export:
            log_step("Step 1/5: Exporting PDF(s)")

            pdfs = discover_pdfs()

            if args.pdf:
                if not args.pdf.exists():
                    print(f"PDF not found: {args.pdf}")
                    raise SystemExit(1)
                # Derive product from parent dir, or use pdf stem as product
                # If --pdf points to a subdir PDF, product = dir name
                product = product_from_pdf(args.pdf)
                pdfs = [(args.pdf, product)]

            if not pdfs:
                print("No PDF found in source/pdf/. Add files and rerun.")
                raise SystemExit(1)

            for idx, (pdf_path, product) in enumerate(pdfs, start=1):
                doc_id = args.doc_id or pdf_path.stem
                print(
                    f"  [file {idx}/{len(pdfs)}] {pdf_path.name} (product={product})...",
                    flush=True,
                )
                out = export_if_missing(
                    pdf_path,
                    doc_id=doc_id,
                    force=args.force,
                )
                exported_results.append(out)
                if out["skipped"]:
                    print(f"  Skip (already in library): {out['output_path']}")
                else:
                    print(f"  Exported -> {out['output_path']} (engine={out['engine']})")

            for result in exported_results:
                _record_export(manifest, result, product=result.get("product", "?"))
            if manifest:
                _write_manifest(manifest)

            _set_docling_version()
            log_done()

        if not EXPORT_DIR.exists() or not list(EXPORT_DIR.rglob("*.md")):
            print("No exports in docs/export/. Run build_all without --skip-export.")
            raise SystemExit(1)

        # Determine available products from export dir
        products = _products_from_export_dir()
        if not products:
            print("No products found in docs/export/.", flush=True)
            raise SystemExit(1)

        log_step("Step 2/6: Validating exports")
        validate_export_main()
        log_done()

        log_step("Step 3/6: Building chunks")
        build_chunks_main()
        log_done()

        for product in products:
            log_step(f"Step 4/6: Building code patterns for '{product}'")
            build_code_patterns_main(product=product)
            log_done()

        log_step("Step 5/6: Building FTS5 index")
        build_index_main()
        log_done()

        if args.run_eval:
            # Eval runs per product: validation/eval_cases_{product}.json
            eval_products = (
                [product_from_pdf(args.pdf)] if args.pdf else products
            )
            for ep in eval_products:
                cases_file = Path("validation") / f"eval_cases_{ep}.json"
                if not cases_file.exists():
                    print(f"  Skip eval for {ep}: {cases_file} not found")
                    continue
                log_step(f"Step 6/6: Running eval (product={ep}) + regression check")
                report = evaluate(cases_file, top_k=5, product=ep)
                out_file = Path("validation") / f"eval_report_{ep}.json"
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text(
                    json.dumps(report, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
                print(f"Wrote eval report -> {out_file}")
                print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
                baseline_file = Path("validation") / f"eval_report_baseline_{ep}.json"
                if baseline_file.exists():
                    baseline = json.loads(baseline_file.read_text(encoding="utf-8"))
                    ok, issues = compare_reports(
                        report, baseline, tolerance_percent=args.tolerance_percent,
                    )
                    if not ok:
                        print("Regression detected:")
                        for issue in issues:
                            print(f"  - {issue}")
                        raise SystemExit(1)
                    print(f"No regression against baseline ({baseline_file.name}).")
                log_done()

        elapsed = time.time() - t_pipeline
        print(f"\nPipeline OK ({elapsed:.1f}s)")


if __name__ == "__main__":
    main()
