from pathlib import Path

import pytest

import scripts.docling_export as docling_export


def _make_pdf_in_product(tmp_path: Path, product: str, name: str) -> Path:
    """Create a PDF inside a product subdirectory."""
    pdf_dir = tmp_path / product
    pdf_dir.mkdir(parents=True, exist_ok=True)
    pdf = pdf_dir / name
    pdf.write_text("fake pdf content", encoding="utf-8")
    return pdf


def test_discover_pdfs_lists_source_folder(monkeypatch, tmp_path: Path) -> None:
    _make_pdf_in_product(tmp_path, "ase15.5", "a.pdf")
    _make_pdf_in_product(tmp_path, "ase15.5", "b.pdf")
    monkeypatch.setattr(docling_export, "SOURCE_PDF", tmp_path)
    files = docling_export.discover_pdfs()
    assert [(path.name, product) for path, product in files] == [
        ("a.pdf", "ase15.5"),
        ("b.pdf", "ase15.5"),
    ]


def test_export_if_missing_skips_existing(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(docling_export, "EXPORT_DIR", tmp_path)
    existing = docling_export.output_path("ase15.5", "sqlug")
    existing.parent.mkdir(parents=True, exist_ok=True)
    existing.write_text("ready", encoding="utf-8")

    # Also create the accompanying .items.jsonl
    items_f = docling_export.items_path("ase15.5", "sqlug")
    items_f.write_text("{}", encoding="utf-8")

    called = {"value": False}

    def fake_export_pdf(
        _pdf_path: Path, _doc_id: str
    ) -> tuple[Path, str, Path | None]:
        called["value"] = True
        return existing, "docling", None

    monkeypatch.setattr(docling_export, "export_pdf", fake_export_pdf)
    # Must pass a pdf_path whose parent name matches the product expected by output_path()
    pdf_path = _make_pdf_in_product(tmp_path, "ase15.5", "sqlug.pdf")
    result = docling_export.export_if_missing(pdf_path, "sqlug")
    assert result["skipped"] is True
    assert result["output_path"] == str(existing)
    assert called["value"] is False


def test_export_pdf_docling_failure_raises(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(docling_export, "EXPORT_DIR", tmp_path)

    def fail_docling(**kwargs) -> tuple[str, Path | None]:  # noqa: ARG001
        raise docling_export.DoclingExportError("boom")

    monkeypatch.setattr(docling_export, "_export_with_docling", fail_docling)
    with pytest.raises(docling_export.DoclingExportError):
        pdf_path = _make_pdf_in_product(tmp_path, "ase15.5", "sqlug.pdf")
        docling_export.export_pdf(pdf_path, doc_id="sqlug")
