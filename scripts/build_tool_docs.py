"""Auto-generate the Available documents/products blocks in server.py docstrings.

Reads the freshly-built index (docs.db) and rewrites the auto-generated
blocks in sybase_mcp/server.py so the tool descriptions reflect the actual
indexed content. Called at the end of build_index.py so the docstrings stay
in sync with whatever PDFs were processed.

The blocks are delimited by unique header/footer marker lines inside the
list_docs_tool and list_products_tool docstrings. The script replaces
everything between (and including) the markers — idempotent and safe to
re-run.
"""
from __future__ import annotations

import json
import re
import sqlite3

from lib.paths import DB_PATH, MANIFEST, ROOT

SERVER_PATH = ROOT / "sybase_mcp" / "server.py"
README_PATH = ROOT / "README.md"

_PRODUCT_INFO: dict[str, str] = {
    "ase15.5": "Sybase Adaptive Server Enterprise 15.5 (SQL)",
    "pb12.5": "Sybase PowerBuilder 12.5 (PowerScript)",
}

_PRODUCT_LABELS: dict[str, str] = {
    "ase15.5": "ASE 15.5",
    "pb12.5": "PB 12.5",
}

_DOCS_HEADER = "    Available documents (auto-generated from index by build_index):"
_DOCS_FOOTER = "    Use list_docs_tool() at runtime for the current, authoritative list."
_PRODUCTS_HEADER = "    Available products (auto-generated from index by build_index):"
_PRODUCTS_FOOTER = "    Use list_products_tool() at runtime for the current, authoritative list."

_MAX_LINE_WIDTH = 76


def _query_index(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT product, doc_id, COUNT(*) AS chunk_count
        FROM chunks
        GROUP BY product, doc_id
        ORDER BY product, doc_id
        """
    ).fetchall()
    return [dict(r) for r in rows]


def _wrap_doc_line(label: str, docs: list[str]) -> list[str]:
    """Wrap a comma-separated doc list to fit within _MAX_LINE_WIDTH."""
    indent = " " * len(label)
    body = ", ".join(docs)
    if len(label) + len(body) <= _MAX_LINE_WIDTH:
        return [f"{label}{body}"]

    lines: list[str] = []
    current = label
    for i, doc in enumerate(docs):
        candidate = doc if current == label else f", {doc}"
        if len(current) + len(candidate) <= _MAX_LINE_WIDTH:
            current += candidate
        else:
            lines.append(current.rstrip())
            current = f"{indent}{doc}"
    if current.strip():
        lines.append(current.rstrip())

    if len(lines) > 1:
        lines = [line + "," for line in lines[:-1]] + [lines[-1]]
    return lines


def _format_doc_block(rows: list[dict]) -> str:
    by_product: dict[str, list[str]] = {}
    for r in rows:
        by_product.setdefault(r["product"], []).append(r["doc_id"])

    lines: list[str] = []
    for product in sorted(by_product):
        docs = by_product[product]
        label = _PRODUCT_LABELS.get(product, product)
        prefix = f"        {label} ({len(docs)} docs): "
        lines.extend(_wrap_doc_line(prefix, docs))
    return "\n".join(lines)


def _format_product_block(rows: list[dict]) -> str:
    by_product: dict[str, dict[str, int]] = {}
    for r in rows:
        p = r["product"]
        d = by_product.setdefault(p, {"docs": 0, "chunks": 0})
        d["docs"] += 1
        d["chunks"] += r["chunk_count"]

    lines: list[str] = []
    for product in sorted(by_product):
        name = _PRODUCT_INFO.get(product, product)
        info = by_product[product]
        lines.append(
            f'        - "{product}": {name} — {info["docs"]} docs, {info["chunks"]:,} chunks'
        )
    return "\n".join(lines)


def _replace_block(text: str, header: str, footer: str, new_body: str) -> str:
    """Replace content between header and footer (inclusive) in text."""
    pattern = re.compile(
        re.escape(header) + r"\n.*?\n" + re.escape(footer),
        re.DOTALL,
    )
    replacement = f"{header}\n\n{new_body}\n\n{footer}"
    new_text, count = pattern.subn(replacement, text)
    if count != 1:
        raise ValueError(
            f"Expected exactly 1 match for block, found {count}.\n"
            f"Header: {header!r}\nFooter: {footer!r}"
        )
    return new_text


# -- README inventory auto-generation --------------------------------

DOC_DESCRIPTIONS: dict[str, str] = {
    # ASE 15.5
    "sqlug": "SQL синтаксис, DML (SELECT, INSERT, UPDATE, DELETE), JOIN, подзапросы, курсоры",
    "sprocs": "CREATE PROCEDURE, системные процедуры (sp_help, sp_configure), триггеры",
    "commands": "Все команды ASE: GRANT, REVOKE, CREATE/ALTER/DROP, WAITFOR, SET, CHECKPOINT, KILL",
    "errMessageAdvRes": "Коды ошибок и сообщения",
    "tables": "CREATE TABLE, типы данных, IDENTITY, constraints, индексы, секционирование",
    "utility": "bcp, isql, dataserver, из командной строки",
    "eftsug": "Полнотекстовый поиск",
    "quickref": "Шпаргалка",
    "blocks": "Блочные команды и скрипты",
    "glossary": "Глоссарий терминов",
    # PB 12.5
    "psref": "PowerScript: функции, стейтменты, синтаксис, встроенный SQL",
    "dwref": "DataWindow: методы (modify, describe, retrieve), свойства, события",
    "apptech": "Техники: OLE, DDE, COM, MAIL, web-сервисы, XML",
    "pbug": "Руководство пользователя PB: окна, меню, события",
    "objcont": "Свойства контролов: tab, listview, treeview, richtextedit, inkedit",
    "pbextref": "Расширения: EJB, Jaguar/EA Server, ADO, REST",
    "pbnigref": "Native Interface C++: PBVM, PBDOM, API",
    "connpb": "Подключения к БД: SQLCA, DBMS-специфичные параметры",
    "dbparm": "DB connection parameters: Oracle, MSSQL, Sybase ODBC/JDBC",
    "dwprgug": "Программирование DataWindow: динамический, crosstab, gridext",
}

CONTENT_TYPE_DESC: dict[str, str] = {
    "narrative": "Описательная часть: объяснения, примечания, синтаксические диаграммы",
    "code": "Примеры кода: SQL, PowerScript, обращения к DataWindow, C++ (PBNI)",
    "table": "Таблицы: списки параметров dbparm, коды ошибок, значения свойств, "
    "compatibility matrix",
}

README_INDEX_HEADER = "<!-- BEGIN INDEX_INVENTORY -->"
README_INDEX_FOOTER = "<!-- END INDEX_INVENTORY -->"
README_PATTERNS_HEADER = "<!-- BEGIN PATTERNS_INVENTORY -->"
README_PATTERNS_FOOTER = "<!-- END PATTERNS_INVENTORY -->"


def _num(n: int) -> str:
    """Format integer with thin-space thousands separator (Russian style)."""
    return f"{n:,}".replace(",", " ")


def _query_content_types(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT block_type, COUNT(*) AS n FROM chunks "
        "GROUP BY block_type ORDER BY n DESC"
    ).fetchall()
    return [dict(r) for r in rows]


def _load_pages() -> dict[str, int]:
    if not MANIFEST.exists():
        return {}
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return {d["doc_id"]: d.get("pages", 0) for d in data.get("documents", [])}


def _load_json(path) -> dict | None:
    p = ROOT / path if not isinstance(path, type(ROOT)) else path
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def _format_readme_inventory(
    rows: list[dict], content_rows: list[dict], pages: dict[str, int]
) -> str:
    by_product: dict[str, list[dict]] = {}
    for r in rows:
        by_product.setdefault(r["product"], []).append(r)
    total_chunks = sum(r["chunk_count"] for r in rows)
    total_docs = len(rows)

    out: list[str] = [
        f"В индексе: {_num(total_chunks)} чанков из {total_docs} документов — "
        "полная документация Sybase ASE 15.5 и PowerBuilder 12.5.",
        "",
    ]

    for product in sorted(by_product):
        docs = by_product[product]
        psum = sum(r["chunk_count"] for r in docs)
        label = _PRODUCT_LABELS.get(product, product)
        out.append(f"### {label} (~{_num(psum)} чанков)")
        out.append("")
        out.append("| Документ | Чанков | Страниц | Содержание |")
        out.append("|---|---|---|---|")
        for r in docs:
            doc = r["doc_id"]
            pg = pages.get(doc, 0)
            pg_str = _num(pg) if pg else "—"
            desc = DOC_DESCRIPTIONS.get(doc, "")
            out.append(f"| **{doc}** | {_num(r['chunk_count'])} | {pg_str} | {desc} |")
        out.append("")

    total_ct = sum(r["n"] for r in content_rows) or 1
    out.append("### Типы контента")
    out.append("")
    out.append("| Тип блока | Доля | Что внутри |")
    out.append("|---|---|---|")
    for r in content_rows:
        bt = r["block_type"]
        pct = round(r["n"] / total_ct * 100)
        desc = CONTENT_TYPE_DESC.get(bt, "")
        out.append(f"| **{bt}** | {pct}% | {desc} |")
    return "\n".join(out)


def _format_readme_patterns() -> str:
    from lib.paths import ps_patterns_path, sql_patterns_path

    out: list[str] = []
    ase = _load_json(sql_patterns_path("ase15.5"))
    pb = _load_json(ps_patterns_path("pb12.5"))

    out.append("**Слой 1: code-блоки** (функции из примеров в документации):")
    out.append("")
    if ase:
        out.append(
            "- **" + _num(len(ase.get("functions", {})))
            + " SQL-функций** (sum, convert, avg, count, getdate, object_id, substring, …)"
        )
        out.append(
            "- **" + _num(len(ase.get("statement_types", {})))
            + " SQL statement types** (SELECT, CREATE, ALTER, UPDATE, INSERT, DELETE, DROP, …)"
        )
    if pb:
        out.append(
            "- **" + _num(len(pb.get("functions", {})))
            + " PowerScript-функций** (messagebox, string, open, close, …)"
        )
        out.append(
            "- **" + _num(len(pb.get("dw_methods", {})))
            + " DataWindow-методов** (modify, describe, retrieve, setitem, getitem, …)"
        )
        out.append("- **" + _num(len(pb.get("statement_types", {}))) + " PS statement types**")
        out.append(
            "- **" + _num(len(pb.get("object_references", {})))
            + " transaction objects** (SQLCA, SQLDA, SQLSA)"
        )
    out.append("")

    syn_ase = _load_json(ROOT / "docs" / "syntax_patterns_ase15.5.json")
    syn_pb = _load_json(ROOT / "docs" / "syntax_patterns_pb12.5.json")
    out.append(
        "**Слой 2: syntax-разделы** (функции из Syntax reference-секций, index-ссылок и таблиц):"
    )
    out.append("")
    if syn_ase:
        out.append(
            "- **" + _num(len(syn_ase.get("functions", [])))
            + " ASE-функций** (char_length, str_replace, len, getdate, convert, substring, "
            "isnull, ltrim, rtrim, upper, lower, abs, ceiling, floor, round, power, sqrt, "
            "datediff, suser_id, …)"
        )
    if syn_pb:
        out.append(
            "- **" + _num(len(syn_pb.get("functions", [])))
            + " PB-функций** (Round, Upper, Lower, Ceiling, GarbageCollect, RelativeDate, "
            "FileDelete, DirectoryExists, …)"
        )
        out.append(
            "- **" + _num(len(syn_pb.get("dw_properties", [])))
            + " DW-свойств** (Border, Visible, TitleBar, TabOrder, Width, Height, DataObject, "
            "dbParm, LogID, …)"
        )
        out.append(
            "- **" + _num(len(syn_pb.get("dw_events", [])))
            + " DW-событий** (DBError, ItemChanged, RetrieveStart, SQLPreview, ButtonClicked, "
            "KeyDown, …)"
        )
        out.append(
            "- **" + _num(len(syn_pb.get("dw_methods", [])))
            + " DW-методов** (AcceptText, Retrieve, SetItem, GetItemNumber, RowCount, Describe, "
            "Modify, Update, Filter, Sort, …)"
        )
        out.append(
            "- **" + _num(len(syn_pb.get("dw_enum_types", [])))
            + " DW enum types** (AccessibleRole, Alignment, BorderStyle, DWBuffer, SaveAsType, …)"
        )
        out.append(
            "- **" + _num(len(syn_pb.get("dw_constants", [])))
            + " DW constants** (Left!, Right!, Primary!, Delete!, NewModified!, StyleRaised!, "
            "Excel!, Text!, …)"
        )
        out.append(
            "- **" + _num(len(syn_pb.get("ps_statements", [])))
            + " PS statements** (Assignment, CALL, CHOOSE CASE, CONTINUE, CREATE, DESTROY, "
            "DO...LOOP, FOR...NEXT, IF...THEN, TRY...CATCH...FINALLY, COMMIT, CONNECT, "
            "DECLARE Cursor, SELECT, INSERT, UPDATE, …)"
        )
    out.append("")
    out.append("Функция считается известной, если найдена хотя бы в одном слое.")
    return "\n".join(out)


def _update_readme(rows: list[dict], content_rows: list[dict]) -> None:
    if not README_PATH.exists():
        print(f"  build_tool_docs: README.md not found at {README_PATH}, skipping")
        return
    pages = _load_pages()
    inventory = _format_readme_inventory(rows, content_rows, pages)
    patterns = _format_readme_patterns()
    text = README_PATH.read_text(encoding="utf-8")
    try:
        text = _replace_block(text, README_INDEX_HEADER, README_INDEX_FOOTER, inventory)
        text = _replace_block(text, README_PATTERNS_HEADER, README_PATTERNS_FOOTER, patterns)
    except ValueError as exc:
        print(f"  build_tool_docs: README markers missing, skipping README update ({exc})")
        return
    README_PATH.write_text(text, encoding="utf-8")
    print(f"  build_tool_docs: updated {README_PATH.name} inventory + patterns")


def main() -> None:
    if not SERVER_PATH.exists():
        print(f"  build_tool_docs: server.py not found at {SERVER_PATH}, skipping")
        return
    if not DB_PATH.exists():
        print(f"  build_tool_docs: index not found at {DB_PATH}, skipping")
        return

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    rows = _query_index(conn)
    content_rows = _query_content_types(conn)
    conn.close()

    if not rows:
        print("  build_tool_docs: no chunks in index, skipping")
        return

    doc_body = _format_doc_block(rows)
    product_body = _format_product_block(rows)

    text = SERVER_PATH.read_text(encoding="utf-8")
    text = _replace_block(text, _DOCS_HEADER, _DOCS_FOOTER, doc_body)
    text = _replace_block(text, _PRODUCTS_HEADER, _PRODUCTS_FOOTER, product_body)
    SERVER_PATH.write_text(text, encoding="utf-8")

    products = sorted({r["product"] for r in rows})
    print(
        f"  build_tool_docs: updated {SERVER_PATH.name} "
        f"({len(rows)} docs across {len(products)} products: {', '.join(products)})"
    )

    _update_readme(rows, content_rows)


if __name__ == "__main__":
    main()
