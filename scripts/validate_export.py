"""Validate exported Markdown before indexing."""
import re
from pathlib import Path

from lib.paths import EXPORT_DIR


def _count_matches(pattern: str, text: str) -> int:
    return len(re.findall(pattern, text, flags=re.IGNORECASE | re.MULTILINE))


def _count_repeated_noise_lines(text: str) -> int:
    suspect = {
        "adaptive server enterprise",
        "transact-sql users guide",
    }
    counts: dict[str, int] = {}
    for line in text.splitlines():
        normalized = " ".join(line.lower().strip().split())
        if not normalized:
            continue
        if normalized in suspect or normalized.startswith("chapter "):
            counts[normalized] = counts.get(normalized, 0) + 1
    return sum(1 for _, count in counts.items() if count >= 10)


def validate_md(path: Path) -> list[str]:
    errors = []
    text = path.read_text(encoding="utf-8")
    fences = text.count("```")
    if fences % 2 != 0:
        errors.append(f"{path.name}: unpaired code fences ({fences})")
    body = text.split("---", 2)[-1] if text.startswith("---") else text
    if len(body.strip()) < 500:
        errors.append(f"{path.name}: body too short ({len(body)} chars)")
    heading_count = sum(1 for line in body.splitlines() if line.strip().startswith("#"))
    if heading_count == 0:
        errors.append(f"{path.name}: no markdown headings found")
    if heading_count < 2:
        errors.append(f"{path.name}: too few headings ({heading_count})")
    sql_or_code_like = _count_matches(
        r"^\s*(select|insert|update|delete|create|alter|drop|exec|execute|sp_[\w]+)\b",
        body,
    )
    table_like = _count_matches(r"^\s*\S+\s{2,}\S+", body)
    if table_like < 3:
        errors.append(f"{path.name}: table-like density too low ({table_like})")
    if sql_or_code_like == 0 and table_like < 5 and fences == 0:
        errors.append(f"{path.name}: no SQL/code-like blocks detected")
    repeated_noise = _count_repeated_noise_lines(body)
    if repeated_noise >= 30:
        errors.append(f"{path.name}: repeated header/footer noise detected ({repeated_noise})")
    if "тАЬ" in text or "тАЭ" in text:
        errors.append(f"{path.name}: mojibake detected — run text_cleanup in export")
    return errors


def main():
    if not EXPORT_DIR.exists():
        print("No exports in docs/export/. Run docling_export.py first.")
        raise SystemExit(1)

    all_errors: list[str] = []
    for product_dir in sorted(EXPORT_DIR.iterdir()):
        if not product_dir.is_dir():
            continue
        for md in product_dir.glob("*.md"):
            all_errors.extend(validate_md(md))

    md_files = list(EXPORT_DIR.rglob("*.md"))
    if not md_files:
        print("No exports in docs/export/. Run docling_export.py first.")
        raise SystemExit(1)

    if all_errors:
        print("Validation FAILED:")
        for e in all_errors:
            print(f"  - {e}")
        raise SystemExit(1)
    print("Validation OK")


if __name__ == "__main__":
    main()
