# Commands for code agents

## Distribution policy

- The whole project is distributed via git, including document processing
  artifacts: source PDFs (`source/pdf/`), the built FTS5 index
  (`index/docs.db`), pattern JSONs, and manifest.
- Large binaries (`*.pdf`, `*.db`) are tracked via Git LFS (see `.gitattributes`)
  to keep `.git` history small; cloners run `git lfs install` before clone
  (auto-pulls LFS files). `scripts/setup.py` aborts with a clear hint if
  `index/docs.db` is still an LFS pointer (clone done without LFS).
- Runtime (use the MCP server) needs only:
    `index/docs.db`              — SQLite FTS5 (all chunk text is in the DB)
    `docs/sql_patterns_*.json`   — SQL validator (code + syntax layers)
    `docs/ps_patterns_*.json`    — PS validator (code + syntax layers)
    `docs/syntax_patterns_*.json`— second-layer syntax patterns
    `manifest.json`              — document metadata (list_docs, list_products)
    `lib/`, `sybase_mcp/`        — server + validators
  Install: `python -m scripts.setup` (creates venv, installs runtime deps).
  Connect: see `SETUP.md`.
- Build-only (regenerable from source PDFs, gitignored):
    `docs/export/`               — Docling markdown export (intermediate)
    `docs/chunks/chunks.jsonl`   — chunks file (intermediate; all content is
                                   already in index/docs.db)
    `venv/`                      — virtualenv (created by setup)
  Rebuild the index from PDFs: install build deps (`requirements-build.txt`),
  then `python -m scripts.build_all`.
- Local-only state (gitignored): `runtime_state.json` (launcher setup flag),
  eval run outputs (`eval_report_*.json` except baselines), build logs.
- Committed test data: `validation/eval_cases_{product}.json`,
  `validation/eval_report_baseline_{product}.json`.
- At the end of each work cycle:
  1. Ensure documentation is updated (README.md, AGENTS.md, DEVELOPER.md)
  2. Verify the MCP server is functional:
     - `index/docs.db` exists and search returns results
     - All 4 pattern JSON files exist and load in validators
     - `sybase_mcp.server` imports without error
     - `manifest.json` loads and lists documents
  3. Commit source PDFs + `index/docs.db` + patterns + manifest + code changes.

## Launcher (main entry point)
```powershell
.\venv\Scripts\python -m scripts.launcher
```

## Lint
```powershell
.\venv\Scripts\python -m ruff check .
```

## Test
```powershell
.\venv\Scripts\python -m pytest tests/
```

## Type-check
```powershell
.\venv\Scripts\python -m pyright
```

## Build pipeline
```powershell
.\venv\Scripts\python -m scripts.build_all
```

## Quick test (single PDF + eval)
```powershell
.\venv\Scripts\python -m scripts.build_all --pdf source/pdf/ase15.5/sqlug.pdf --run-eval --tolerance-percent 5
```

## Eval
Cases are split per product: `validation/eval_cases_{product}.json`. The `--cases-file` is derived from `--product` when omitted.
```powershell
# ASE
.\venv\Scripts\python -m scripts.eval_retrieval --product ase15.5 --baseline-report validation/eval_report_baseline_ase15.5.json --tolerance-percent 5
# PB
.\venv\Scripts\python -m scripts.eval_retrieval --product pb12.5 --baseline-report validation/eval_report_baseline_pb12.5.json --tolerance-percent 5
```

# Session Context (2026-06-14)

## Goal
Multi-parser architecture: SQL (ASE 15.5, sqlparse) and PowerScript (PB 12.5, regex) in one MCP project, dispatched by product registry

## Constraints & Preferences
- One `build_all` pass for all products
- `source/pdf/{product_code}/` — product from folder name, no manual `--product`
- Pipeline: steps 1-3 shared, step 4 (code patterns) looped per product, step 5-6 shared
- Registry maps product → parser type; `validate_code(code, product)` dispatches accordingly
- PB validation = PS regex + embedded SQL extracted → delegated to `SqlPatternDB`
- Parameter: `sql: str` → `code: str` in both validators and MCP tool
- `Could not find platform independent libraries <prefix>` stderr from Python 3.14.5 — harmless, ignore

## Progress

### Done
- SSL workaround (`verify=False` in `_convert.py`) works — Docling downloaded models, full pipeline completed (20 PDFs, ~7200 pages)
- `source/pdf/ase15.5/`, `source/pdf/pb12.5/` created; PDFs moved
- `lib/paths.py`: `sql_patterns_path(product)`, `ps_patterns_path(product)`
- `lib/parser_registry.py` created: `PARSER_MAP = {"ase15.5": "sql", "pb12.5": "ps"}`
- `scripts/build_all.py`: step 4 calls `build_code_patterns_main(product)` per product; `_record_export` stores `pages` field; `src_path` includes product subdirectory
- `scripts/build_code_patterns.py` created: dispatcher calling SQL or PS builder per product
- `scripts/build_ps_patterns.py` created: extracts functions, statement types, object refs, DW methods, embedded SQL patterns
- `lib/sql_validator.py`: `validate(sql, product)` → `validate_code(code, product)`, key `sql` → `code`
- `lib/ps_validator.py` created: `PsPatternDB` with regex-based PS validation + embedded SQL → `SqlPatternDB`
- `sybase_mcp/server.py`: `validate_code(code, product)` dispatches by `parser_type()`, `_get_ps_pattern_db()` cache
- `tests/test_ps_validator.py` created: 7 tests
- `scripts/docling_export.py`: `ExportResult` includes `pages`
- `lib/index_db.py`: search returns `c.content` field
- `scripts/eval_retrieval.py`: `_text_of_rows` uses `content` not FTS5 `snippet`
- Page count fixed: 20 docs, 10,990 pages in manifest
- Eval baseline updated: 5/5 cases pass, 100% recall, 90.48% top1
- Multiple sessions of performance/space optimization

### State on 2026-06-16
- **Index DB**: 65 MB (was 10,400 MB — VACUUM after FTS5 rebuild removes 99.4% freelist pages)
- **Venv (full)**: 1,505 MB → **132 MB** after `[P] Prune build deps` (removes torch/transformers/docling)
- **Lint**: clean
- **Tests**: 20/20 passed
- **sql_patterns.json**: 66 functions (cleaned: filtered sample DB table names + freq<3), 12 statement types
- **ps_patterns_pb12.5.json**: 585 PS functions (cleaned: filtered out user-defined names + freq<3), 25 PS statement types, 3 object refs (SQLCA/SQLDA/SQLSA), 520 DW methods
- **eval baseline**: 5/5 cases pass, 90.48% top1, 100% recall
- **Manifest**: 20 docs, 10,990 pages
- **Multi-product**: ase15.5 (sql) + pb12.5 (powerscript) in PARSER_MAP

## Key Decisions
- **`do_code_enrichment=False`**: отключён — 97% времени без пользы для SQL-документации
- **`TableFormerMode.ACCURATE` сохранён** (FAST 18.2s vs ACCURATE 24.8s — разница мала, качество таблиц важнее)
- **1-page overlap**: ~5% overhead, защита от разрывов таблиц/кода на стыках
- **Отказ от embedding'ов** в пользу человеческой экспертизы; SQL-валидатор на code-чанках, не embedding
- **SQL-валидатор по запросу**: MCP tool, non-blocking warnings
- **Паттерны всегда в pipeline** (шаг 4/6 build_all, без флага) — консистентность данных
- **Фильтр `_NOT_FUNCTIONS`**: sqlparse группирует `type(par)` и `table(col)` как `Function`-токены. Типы данных и DDL-ключевые слова фильтруются при извлечении и валидации. Имена таблиц (publishers, authors, …) остаются в pattern DB как «известные функции» — на практике не влияет на точность
- **`flatten()` не подходит** для поиска `Function`-токенов (возвращает только листовые токены). Используется рекурсивный `_walk_for_functions`
- **Очистка через `[9]`**: подтверждение `[y/N]`; удаляет export/, chunks/, index/docs.db, manifest.json, sql_patterns.json
- **Venv runtime-only**: build-депы удалены, доустанавливаются через `[3]` или `[2]`
- **Eval matching uses full chunk `content` instead of FTS5 `snippet`** — the snippet (40 tokens) truncates long keyword phrases
- **PB `validate_code`** runs PS regex first, then extracts embedded SQL via regex, validates each snippet with `SqlPatternDB` (ASE patterns)
- **VACUUM после FTS5 rebuild**: FTS5 rebuild allocates ~2.5M pages in temp space, which become freelist pages. Без VACUUM файл БД 10.4 GB при реальных данных 38 MB. VACUUM в DELETE journal mode (не WAL) сокращает до 65 MB
- **WAL mode только в server.py**: `connect()` в `index_db.py` не включает WAL (чтобы не блокировать VACUUM при сборке). `_get_conn()` в `server.py` включает WAL для конкурентного чтения
- **`[P] Prune build deps`**: удаляет torch, transformers, docling, scipy, sympy и др. (77 пакетов). Оставляет runtime (fastmcp/mcp со всеми транзитивными — pywin32, jsonschema, authlib, cyclopts и т.д.) + dev (pytest, ruff). Venv уменьшается с 1.5 GB до 132 MB. Для пересборки нужен `[3] Install build deps`

## Next Steps
1. ⬜ (optional) Create `tests/test_sql_validator.py`
2. ⬜ Update `README.md` / `DEVELOPER.md` with PS validator and multi-product

## Critical Context
- `verify=False` monkey-patch in `_convert.py` is the only working workaround for corporate SSL inspection — `SSL_CERT_FILE` and Windows CA store merge both failed
- Models cached in `~/.cache/huggingface/hub/` after first download; SSL no longer needed after cache
- PS patterns empty until `build_all` runs for PB — before that, every function flagged "unknown"
- `scripts/docling_export.py` auto-detection of product from parent folder name
- Eval cases keyword failure root cause: `_text_of_rows` used FTS5 `snippet()` (~40 tokens); long phrases never appear verbatim. Fix switched to full `content` field
- Eval report `validation/eval_report.json` shows 0/5 cases passing, 27.27% top1 — expected until keywords updated
- Manifest: all 20 docs have `pages` field; total 10,990 pages
- **Index DB**: 65 MB, 0 freelist pages, 31,109 chunks (was 10.4 GB before VACUUM fix)
- **Venv**: 132 MB after `[P] Prune` (was 1,505 MB full). Reinstall build deps via `[3]`
- **fastmcp requires**: `pywin32`, `jsonschema`, `authlib`, `cyclopts`, `keyring`, `beartype` and many more — these are runtime deps, NOT build-only

## Step 1 Done (2026-06-17)
- Все критерии п.1–6 шага 1: [x]
- git не используется — шаг commit пропущен

## Step 2 Done (2026-06-18)
- Все критерии шага 2: [x]
- Syntax layer: 155 ASE + 871 PB функций (4 extraction patterns)
- PS lexer: lib/ps_lexer.py (strip_comments + strip_strings)
- Two-layer lookup в SqlPatternDB и PsPatternDB (code + syntax)
- OLE-методы: negative lookbehind (?<![\w.]) в _FUNCTION_RE
- PS patterns rebuilt with lexer: functions 585→442, dw_methods 520→445
- FP rate: 80.2%→59.4% invalid, valid rate 19.8%→40.6%
- Regression: 25/25 pass, tests 23/23, lint clean

### Current State (2026-06-18)
- **sql_patterns_ase15.5.json**: 66 functions, 12 statement types
- **ps_patterns_pb12.5.json**: 442 functions, 25 statement types, 3 object refs, 445 DW methods
- **syntax_patterns_ase15.5.json**: 155 functions (layer 2)
- **syntax_patterns_pb12.5.json**: 871 functions + 33 DW properties + 43 DW events + 319 DW methods + 23 enum types + 180 constants + 35 PS statements (layer 2)
- **Code blocks**: 4442 ASE + 4740 PB = 9182 total

## Step 2 Plan (2026-06-17)
- **Aim**: снизить false positives в validate_code
- **Two-layer pattern DB**: code blocks (existing) + syntax sections (new)
- **PS lexer**: strip comments/strings before validation
- **Dependency**: Step 1 complete (regression corpus, eval harness, dark areas)

## Relevant Files
- `lib/parser_registry.py`: `PARSER_MAP` mapping product codes to parser types
- `lib/paths.py`: `sql_patterns_path(product)`, `ps_patterns_path(product)`, `RUNTIME_STATE`
- `lib/pattern_constants.py`: shared `NOT_FUNCTIONS` / `PS_KEYWORDS` (used by validators + builders)
- `lib/sql_validator.py`: `SqlPatternDB.validate_code(code, product)` — SQL via sqlparse
- `lib/ps_validator.py`: `PsPatternDB.validate_code(code, product)` — PS regex + embedded SQL → SqlPatternDB
- `lib/index_db.py`: search returns `c.content` field
- `scripts/build_code_patterns.py`: dispatcher calling SQL/PS builder per registry
- `scripts/build_ps_patterns.py`: PS pattern extractor (functions, objects, DW methods, embedded patterns)
- `scripts/_convert.py`: SSL workaround (`verify=False` for huggingface_hub client factory)
- `scripts/docling_export.py`: `ExportResult` includes `pages`, per-product export dispatch
- `scripts/eval_retrieval.py`: `_text_of_rows` uses `content` not `snippet`
- `scripts/build_index.py`: VACUUM after FTS5 rebuild (fixes 10 GB freelist); calls build_tool_docs at end
- `scripts/build_tool_docs.py`: auto-regen Available documents/products blocks in server.py docstrings + README "Что в индексе" inventory & patterns from index
- `scripts/prune_venv.py`: removes build-only deps (torch, docling, transformers), keeps runtime
- `sybase_mcp/server.py`: `validate_code(code, product)` — dispatches by `parser_type()`; WAL mode in `_get_conn()`
- `tests/test_ps_validator.py`: 7 tests for PS validator
- `scripts/launcher.py`: `[C]` hotkey, `[P]` prune, auto-setup skips index when no chunks, shows page counts
- `docs/chunks/chunks.jsonl`: unified chunks file (31,109 chunks after dedup)
- `source/pdf/{product_code}/`: product-structured PDF source
- `validation/eval_cases_{product}.json`: per-product retrieval cases (29 ASE + 26 PB = 55)
- `validation/eval_report_baseline_{product}.json`: per-product saved baseline (regenerate after rebuild)
- `manifest.json`: 20 documents with `pages`, `file` (incl. product subdir)

## Audit & quick fixes (2026-07-03)
- Added `syntax_patterns_path(product)` helper in `lib/paths.py`; validators now use it.
- Cached ASE `SqlPatternDB` in `lib/ps_validator.py` to avoid reloading JSON on every embedded-SQL validation.
- Moved repeated `strip_all` imports to top-level in `scripts/build_ps_patterns.py`.
- Refactored `scripts/build_index.py` to use `executemany` and added manifest/index consistency warnings.
- Synced `manifest.json` with the actual index (removed `dwprgug` doc that has no chunks).
- Added `.gitignore` entry for `*.egg-info/`.
- Added `tests/test_sql_validator.py` (10 tests).
- Introduced `lib/pattern_db.py` (`BasePatternDB`) and `lib/sql_parser_utils.py`; moved `SqlPatternDB`/`PsPatternDB` to shared base and deduplicated SQL function extraction.
- Added `tests/test_mcp_server.py` tests for `validate_code` dispatch (ASE, PB, missing patterns).
- Added `scripts/health_check.py` (runtime index/patterns/server/manifest checks) and `[H]` launcher menu item.
- Added `lib/ps_lexer.py:extract_declaration_names()` and used it in both `lib/ps_validator.py` and `scripts/build_ps_patterns.py` to filter out user-defined function/subroutine/event declarations.
- Lint: clean; tests: 37/37 pass.
