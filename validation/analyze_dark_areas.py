"""
п.6: Отчёт «тёмных зон» — анализ покрытия validate_code на реальном коде MIS.

v2: Чистая классификация (built-in vs user-defined vs noise),
    weighted frequency, практическая метрика покрытия.
"""
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

DOCS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, DOCS_DIR)
sys.path.insert(0, os.path.join(DOCS_DIR, "lib"))

from lib.sql_validator import SqlPatternDB  # noqa: E402, I001
from lib.ps_validator import PsPatternDB  # noqa: E402, I001

MONOLITH = r"C:\SRC125\MIS_text_export"
REPORT_PATH = os.path.join(DOCS_DIR, "validation", "dark_areas_report.json")

# ---- Префиксы user-defined функций PB (по AGENTS.md) ----
_UD_PREFIXES = ("uf_", "wf_", "of_", "gf_", "nf_", "ue_", "d_", "f_", "g_", "dw_", "sp_", "spm_")
_UD_PREFIXES_OBJ = ("of_", "uf_", "gf_", "f_")  # для методов объектов

# ---- Известный шум (числа, даты, константы) ----
_NOISE_RE = re.compile(r"^\d+[\d.]*$|^\d{4}$|^\d+[a-z]{2}$", re.I)

# ---- Ключевые слова SQL (не функции, но ловятся regex) ----
_SQL_KEYWORDS = {
    "and", "or", "not", "in", "on", "as", "is", "for", "with",
    "where", "having", "group", "order", "by", "from", "join",
    "left", "right", "inner", "outer", "cross", "full",
    "select", "insert", "update", "delete", "create", "alter", "drop",
    "into", "values", "set", "go", "exec", "execute",
    "if", "else", "then", "when", "case",
    "union", "all", "distinct", "top", "exists",
    "begin", "end", "commit", "rollback", "save",
    "return", "break", "continue", "while", "goto",
    "use", "print", "raiserror", "waitfor",
    "declare", "cursor", "fetch", "open", "close", "deallocate",
    "primary", "foreign", "key", "references", "constraint",
    "index", "unique", "check", "default", "null", "not",
    "table", "view", "proc", "procedure", "function", "trigger",
}

# ---- Типы данных (тоже ловятся regex) ----
_SQL_DATATYPES = {
    "int", "integer", "smallint", "tinyint", "bigint",
    "numeric", "decimal", "dec", "float", "real", "double", "money", "smallmoney",
    "char", "varchar", "nchar", "nvarchar", "text", "ntext", "image",
    "date", "datetime", "smalldatetime", "timestamp", "time",
    "binary", "varbinary", "bit", "uniqueidentifier",
    "sysname", "tinyint",
}

# ---- Загрузка pattern DB ----
def load_patterns():
    sql_p = Path(DOCS_DIR) / "docs" / "sql_patterns_ase15.5.json"
    ps_p = Path(DOCS_DIR) / "docs" / "ps_patterns_pb12.5.json"
    sql_db = SqlPatternDB(sql_p) if sql_p.exists() else None
    ps_db = PsPatternDB(ps_p) if ps_p.exists() else None

    # Загружаем сырые данные отдельно для анализа
    ps_data = json.loads(ps_p.read_text(encoding="utf-8")) if ps_p.exists() else {}
    sql_data = json.loads(sql_p.read_text(encoding="utf-8")) if sql_p.exists() else {}

    # Also load syntax patterns (second layer from step 2)
    ps_syntax_p = Path(DOCS_DIR) / "docs" / "syntax_patterns_pb12.5.json"
    sql_syntax_p = Path(DOCS_DIR) / "docs" / "syntax_patterns_ase15.5.json"
    ps_syntax = set()
    sql_syntax = set()
    ps_dw_syntax = set()
    if ps_syntax_p.exists():
        ps_data_syntax = json.loads(ps_syntax_p.read_text(encoding="utf-8"))
        ps_syntax = {
            f.lower()
            for f in ps_data_syntax.get("functions", [])
        }
        ps_dw_syntax = {
            m.lower()
            for m in ps_data_syntax.get("dw_methods", [])
        }
    if sql_syntax_p.exists():
        sql_syntax = {
            f.lower()
            for f in json.loads(sql_syntax_p.read_text(encoding="utf-8")).get("functions", [])
        }

    known_ps_funcs = set(ps_data.get("functions", {}).keys()) | ps_syntax
    known_ps_dw = set(ps_data.get("dw_methods", {}).keys()) | ps_dw_syntax
    known_ps_stmts = set(ps_data.get("statement_types", {}).keys())
    known_ps_objs = set(ps_data.get("object_references", {}).keys())
    known_sql_funcs = set(sql_data.get("functions", {}).keys()) | sql_syntax

    return {
        "ps_db": ps_db, "sql_db": sql_db,
        "known": {
            "ps_funcs": known_ps_funcs,
            "ps_dw": known_ps_dw,
            "ps_stmts": known_ps_stmts,
            "ps_objs": known_ps_objs,
            "sql_funcs": known_sql_funcs,
        }
    }

loaded = load_patterns()
known = loaded["known"]
ps_db = loaded["ps_db"]
sql_db = loaded["sql_db"]

# ---- Извлечение PS-кода из .sru ----
PS_CODE_RE = re.compile(
    r"(?:public\s+(?:function\s+\w+\s+|subroutine\s+)|private\s+(?:function\s+\w+\s+|subroutine\s+)|event\s+)"
    r"(\w+)\s*\([^)]*\)\s*;(.*?)(?=\bend\s+(?:function|subroutine|event)\b)",
    re.DOTALL | re.IGNORECASE
)
FUNC_CALL_RE = re.compile(r"(?<![\w.])([A-Za-z_]\w+)\s*\(")
DW_CALL_RE = re.compile(r"\.(\w+)\s*\(")

def extract_ps_code(filepath):
    with open(filepath, "r", encoding="utf-8", errors="replace") as f:
        text = f.read()
    blocks = []
    for m in PS_CODE_RE.finditer(text):
        code = m.group(2).strip()
        if len(code) > 20:
            blocks.append(code)
    return blocks

def collect_from_code(code):
    funcs, dw_methods = [], []
    for m in FUNC_CALL_RE.finditer(code):
        funcs.append(m.group(1))
    for m in DW_CALL_RE.finditer(code):
        dw_methods.append(m.group(1))
    return funcs, dw_methods

# ---- Извлечение SQL из DDL ----
PROC_RE = re.compile(
    r"CREATE\s+(?:PROCEDURE|PROC)\s+.*?\bAS\b\s*(.*?)(?=\n\s*go\b)",
    re.DOTALL | re.IGNORECASE
)

def collect_sql_functions(code):
    return [m.group(1) for m in FUNC_CALL_RE.finditer(code)]

def classify_items(items, known_set):
    """Классифицирует элементы: known / user_defined / noise / builtin_gap."""
    counts = {"known": 0, "user_defined": 0, "noise": 0, "builtin_gap": 0}
    items_set = set(items)
    known_lower = {k.lower() for k in known_set}
    for item in items_set:
        if item.lower() in known_lower:
            counts["known"] += 1
        elif _NOISE_RE.match(item):
            counts["noise"] += 1
        elif item.lower().startswith(_UD_PREFIXES):
            counts["user_defined"] += 1
        else:
            counts["builtin_gap"] += 1
    return counts

def main():
    # 1. Сбор PS-кода
    sru_dirs = [
        "mis_common", "mis_subject", "mis_policy", "mis_hospital",
        "mis_agent", "mis_agreement", "mis_report", "mis_pult",
        "mis_collection", "mis_expertise", "mis_hospital_dw",
        "mis_ins_programms", "mis_jourdoc", "mis_proposal", "mis_sprw",
    ]
    all_ps_funcs = []
    all_ps_dw = []
    ps_blocks = []
    for d in sru_dirs:
        path = os.path.join(MONOLITH, d)
        if not os.path.isdir(path):
            continue
        for fname in os.listdir(path):
            if not fname.endswith(".sru"):
                continue
            try:
                blocks = extract_ps_code(os.path.join(path, fname))
                for code in blocks:
                    funcs, dw = collect_from_code(code)
                    all_ps_funcs.extend(funcs)
                    all_ps_dw.extend(dw)
                    ps_blocks.append(code)
            except Exception:
                pass
            if len(ps_blocks) >= 3000:
                break
        if len(ps_blocks) >= 3000:
            break

    # 2. Сбор SQL-кода
    all_sql_funcs = []
    for ddl_file in ["export_MIS_ddlgen_P.sql", "export_MIS_ddlgen_SF.sql"]:
        fpath = os.path.join(MONOLITH, ddl_file)
        if not os.path.exists(fpath):
            continue
        with open(fpath, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
        procs = PROC_RE.findall(text)[:600]
        for body in procs:
            all_sql_funcs.extend(collect_sql_functions(body))

    # 3. Weighted frequency: считаем вхождения каждого элемента
    ps_func_freq = defaultdict(int)
    ps_dw_freq = defaultdict(int)
    sql_func_freq = defaultdict(int)
    for f in all_ps_funcs:
        ps_func_freq[f] += 1
    for d in all_ps_dw:
        ps_dw_freq[d] += 1
    for f in all_sql_funcs:
        sql_func_freq[f] += 1

    # 4. Классификация элементов
    def classify_with_freq(freq_map, known_set, use_sql_filters=False):
        categories = [
            "known", "user_defined", "noise",
            "sql_keyword", "sql_datatype", "builtin_gap",
        ]
        result = {c: {} for c in categories}
        known_lower = {k.lower() for k in known_set}
        for item, cnt in freq_map.items():
            il = item.lower()
            if il in known_lower:
                result["known"][item] = cnt
            elif _NOISE_RE.match(item):
                result["noise"][item] = cnt
            elif il.startswith(_UD_PREFIXES):
                result["user_defined"][item] = cnt
            elif use_sql_filters and il in _SQL_KEYWORDS:
                result["sql_keyword"][item] = cnt
            elif use_sql_filters and il in _SQL_DATATYPES:
                result["sql_datatype"][item] = cnt
            else:
                result["builtin_gap"][item] = cnt
        for cat in categories:
            result[cat] = dict(sorted(result[cat].items(), key=lambda x: -x[1]))
        return result

    ps_func_cls = classify_with_freq(ps_func_freq, known["ps_funcs"])
    ps_dw_cls = classify_with_freq(ps_dw_freq, known["ps_dw"])
    sql_func_cls = classify_with_freq(sql_func_freq, known["sql_funcs"], use_sql_filters=True)

    # 5. Анализ validate_code на PS-блоках
    valid_count = 0
    invalid_count = 0
    warn_types = defaultdict(int)
    info_types = defaultdict(int)
    for code in ps_blocks[:500]:  # 500 блоков для скорости
        if not ps_db:
            break
        result = ps_db.validate_code(code, "pb12.5")
        if result.get("valid"):
            valid_count += 1
        else:
            invalid_count += 1
        for w in result.get("warnings", []):
            wt = w.get("type", "unknown")
            func = w.get("function", "") or w.get("message", "")
            warn_types[f"{wt}: {func[:60]}"] += 1
        for info in result.get("info", []):
            msg = info.get("message", "")
            info_types[msg] += 1

    # Практическая метрика: weighted coverage
    def weighted_coverage(cls_dict):
        total = sum(sum(v.values()) for v in cls_dict.values())
        known_total = sum(cls_dict["known"].values())
        return {
            "total_weighted": total,
            "known_weighted": known_total,
            "coverage_pct": round(known_total / total * 100, 1) if total else 0,
            "user_defined_weighted": sum(cls_dict.get("user_defined", {}).values()),
            "builtin_gap_weighted": sum(cls_dict.get("builtin_gap", {}).values()),
            "sql_keyword_weighted": sum(cls_dict.get("sql_keyword", {}).values()),
            "sql_datatype_weighted": sum(cls_dict.get("sql_datatype", {}).values()),
            "noise_weighted": sum(cls_dict.get("noise", {}).values()),
        }

    report = {
        "summary": {
            "sampled_ps_blocks": len(ps_blocks),
            "sampled_sql_procs": len(all_sql_funcs) // 20,  # approximate
            "sru_directories": sorted(set(
                d for d in sru_dirs if os.path.isdir(os.path.join(MONOLITH, d))
            )),
        },
        "ps_functions": {
            "unique_total": len(set(all_ps_funcs)),
            "classification": {k: len(v) for k, v in ps_func_cls.items()},
            "weighted_coverage": weighted_coverage(ps_func_cls),
            "top_builtin_gaps": dict(list(ps_func_cls["builtin_gap"].items())[:30]),
        },
        "ps_dw_methods": {
            "unique_total": len(set(all_ps_dw)),
            "classification": {k: len(v) for k, v in ps_dw_cls.items()},
            "weighted_coverage": weighted_coverage(ps_dw_cls),
            "top_builtin_gaps": dict(list(ps_dw_cls["builtin_gap"].items())[:30]),
        },
        "sql_functions_in_ddl": {
            "unique_total": len(set(all_sql_funcs)),
            "classification": {k: len(v) for k, v in sql_func_cls.items()},
            "weighted_coverage": weighted_coverage(sql_func_cls),
            "top_builtin_gaps": dict(list(sql_func_cls["builtin_gap"].items())[:30]),
            "top_sql_keywords_parsed_as_functions": dict(
                list(sql_func_cls["sql_keyword"].items())[:15]
            ),
            "top_sql_datatypes_parsed_as_functions": dict(
                list(sql_func_cls["sql_datatype"].items())[:15]
            ),
        },
        "validate_code_on_ps_blocks": {
            "blocks_tested": min(len(ps_blocks), 500),
            "valid": valid_count,
            "invalid": invalid_count,
            "valid_pct": round(valid_count / min(len(ps_blocks), 500) * 100, 1) if ps_blocks else 0,
            "top_warnings": dict(sorted(warn_types.items(), key=lambda x: -x[1])[:15]),
            "top_info_messages": dict(sorted(info_types.items(), key=lambda x: -x[1])[:15]),
        },
    }

    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"Dark areas report v2 -> {REPORT_PATH}")
    wc = report["ps_functions"]["weighted_coverage"]
    print(f"PS funcs: unique={report['ps_functions']['unique_total']}, "
          f"known={wc['known_weighted']}/{wc['total_weighted']} "
          f"({wc['coverage_pct']}%), gap={wc['builtin_gap_weighted']}")
    wc2 = report["ps_dw_methods"]["weighted_coverage"]
    print(f"PS DW:    unique={report['ps_dw_methods']['unique_total']}, "
          f"known={wc2['known_weighted']}/{wc2['total_weighted']} "
          f"({wc2['coverage_pct']}%), gap={wc2['builtin_gap_weighted']}")
    wc3 = report["sql_functions_in_ddl"]["weighted_coverage"]
    print(f"SQL funcs: unique={report['sql_functions_in_ddl']['unique_total']}, "
          f"known={wc3['known_weighted']}/{wc3['total_weighted']} "
          f"({wc3['coverage_pct']}%), gap={wc3['builtin_gap_weighted']}")

if __name__ == "__main__":
    main()
