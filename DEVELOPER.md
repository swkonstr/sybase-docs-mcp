# Документация разработчика

## Архитектура

```
source/pdf/ ──→ Docling v2 (ACCURATE) ──→ .md + .items.jsonl
                                    │
                          structure-aware chunking
                          (SectionHeader/Table/Code/Paragraph)
                                    │
                            ┌───────┴───────┐
                            ▼               ▼
                     chunks.jsonl   sql_patterns.json
                            │         (build_all step 4)
                            ▼
                     SQLite FTS5
                     (index/docs.db)
                            │
                            ▼
                      FastMCP stdio server
                       tools: search_docs
                              get_section
                              list_products_tool
                              validate_code
```

Три режима работы:
- **Runtime** — MCP сервер, для пользователя
- **Build** — runtime + Docling для конвертации PDF
- **Dev** — runtime + pytest/ruff для разработки

## Лаунчер (`scripts/launcher.py`)

```powershell
.\venv\Scripts\python -m scripts.launcher
```

Главная точка входа. При первом запуске автоматически:
1. Проверяет Python >= 3.11
2. Проверяет/устанавливает pip
3. Создаёт venv при отсутствии
4. Устанавливает runtime-зависимости
5. Строит индекс из поставляемых chunks

### Main menu
- `[0] Exit` (по умолчанию, 10 сек)
- `[A] Advanced` — расширенное меню

### Advanced menu
| Пункт | Команда | Описание |
|-------|---------|----------|
| 1 | — | Статистика индекса (документы, чанки по типам, размер БД) |
| 2 | `build_all` | Полный pipeline: конвертация PDF → чанкинг → индекс |
| 3 | `pip install -r requirements-build.txt` | Установка build-зависимостей (docling) |
| 4 | `pip install -r requirements-dev.txt` | Установка dev-зависимостей (pytest, ruff) |
| 5 | `build_all --pdf sqlug.pdf --run-eval` | Тест: конвертация sqlug.pdf + оценка качества |
| 6 | `eval_retrieval` | Оценка качества на текущем индексе |
| 7 | — | Проверка MCP-сервера (список tools) |
| 8 | `ruff check .` + `pytest` | Линтер и тесты |
| 9 | — | Очистка export/ chunks/ index/ manifest |
| 10 | `build_sql_patterns` | Извлечение SQL-паттернов из code-чанков для валидатора |

## Структура проекта

| Путь | Назначение |
|------|-----------|
| `source/pdf/` | Исходные PDF-документы |
| `docs/export/{product}/{doc_id}.md` | Экспортированный Markdown |
| `docs/export/{product}/{doc_id}.items.jsonl` | Структурированные items из Docling |
| `docs/chunks/chunks.jsonl` | Чанки для индекса |
| `index/docs.db` | SQLite FTS5 база данных |
| `manifest.json` | Метаданные сборки |
| `validation/eval_cases_{product}.json` | Тестовые запросы для оценки качества (per product) |
| `validation/eval_report_baseline_{product}.json` | Базовый отчёт для сравнения регрессий (per product) |

## Полный pipeline (`scripts/build_all.py`)

```powershell
.\venv\Scripts\python -m scripts.build_all
```

Этапы:
1. Export PDF → `.md` + `.items.jsonl` (Docling subprocess, ACCURATE mode)
2. Validate экспортов
3. Chunking из `.items.jsonl` → `chunks.jsonl` (SectionHeader/Table/Code/Paragraph)
4. **Извлечение SQL-паттернов** из code-чанков → `docs/sql_patterns.json`
5. Построение FTS5-индекса `index/docs.db`
6. Обновление `manifest.json`
7. Опционально: eval retrieval + regression-check

### Паттерны кода (шаг 4)

Для каждого продукта из PARSER_MAP запускается соответствующий сборщик:
- **ASE 15.5** — `scripts/build_sql_patterns.py` (sqlparse, 66 functions + 12 statement types)
- **PB 12.5** — `scripts/build_ps_patterns.py` (regex, 442 functions + 445 DW methods + 25 statement types)
- **Syntax layer** — `scripts/build_syntax_patterns.py` (155 ASE + 871 PB functions, 33 DW properties, 43 DW events, 319 DW methods, 23 DW enum types, 180 DW constants, 35 PS statements)

Ручной перезапуск для конкретного продукта:
```powershell
.\venv\Scripts\python -m scripts.build_code_patterns ase15.5
.\venv\Scripts\python -m scripts.build_code_patterns pb12.5
```

### SQL-паттерны

SQL-паттерны собираются автоматически на шаге 4 pipeline (см. выше). Для ручного перестроения (например, если вручную правили `sql_patterns.json`):

```powershell
.\venv\Scripts\python -m scripts.build_sql_patterns
```

Подробнее в разделе «SQL-валидатор».

### Полезные флаги

| Флаг | Описание |
|------|----------|
| `--force` | Принудительная переконвертация PDF |
| `--skip-export` | Пропустить экспорт (использовать текущие файлы) |
| `--pdf path.pdf` | Обработать один PDF |
| `--product name` | Метка продукта (по умолч. `ase15.5`) |
| `--run-eval` | Запустить оценку качества после сборки |
| `--baseline-report path` | Сравнить с baseline (регрессия = exit 1) |
| `--tolerance-percent N` | Допуск на ухудшение метрик (по умолч. 0) |

> SQL-паттерны (шаг 4) собираются всегда. Для отключения нет флага — это консистентность данных.

## Оценка качества (`scripts/eval_retrieval.py`)

```powershell
# Baseline (per product; --cases-file выводится из --product)
.\venv\Scripts\python -m scripts.eval_retrieval --product ase15.5 --output validation/eval_report_baseline_ase15.5.json
.\venv\Scripts\python -m scripts.eval_retrieval --product pb12.5 --output validation/eval_report_baseline_pb12.5.json

# Сравнение
.\venv\Scripts\python -m scripts.eval_retrieval --product ase15.5 --baseline-report validation/eval_report_baseline_ase15.5.json

# С допуском 5%
.\venv\Scripts\python -m scripts.eval_retrieval --product ase15.5 --baseline-report validation/eval_report_baseline_ase15.5.json --tolerance-percent 5

# Quick test (один PDF + eval)
.\venv\Scripts\python -m scripts.build_all --pdf source/pdf/ase15.5/sqlug.pdf --run-eval --tolerance-percent 5
```

### Метрики
- `no_results_percent` — доля запросов без результатов
- `top1_accuracy_percent` — точность top-1
- `recall_at_k_percent` — полнота в top-k
- `case_passes` — число полностью пройденных кейсов

### Типы проверок
- `contains_any` — хотя бы одно ключевое слово в top-k
- `co_presence` — все группы ключевых слов присутствуют
- `topic_consistency` — ключевые слова темы в top-k

## Зависимости

| Файл | Режим | Содержит |
|------|-------|----------|
| `requirements-runtime.txt` | runtime | sybase-docs-mcp (editable) |
| `requirements-build.txt` | build | runtime + docling + pymupdf |
| `requirements-dev.txt` | dev | runtime + pytest + ruff |

## Диагностика ошибок Docling

```powershell
.\venv\Scripts\python -m scripts.docling_export --diagnostics-path validation/export_failures --force
```

Отчёт пишется в `validation/export_failures/*.json` при падении.

## Валидатор кода (`validate_code`)

MCP tool, который проверяет код на соответствие задокументированным паттернам продукта.
Для ASE 15.5 — sqlparse AST (SQL) + чёрный список чужеродных диалектов. Для PB 12.5 — regex (PowerScript) + embedded SQL → SqlPatternDB.

### SQL-валидатор (ASE 15.5)

**Как это работает:**

1. **Сборка паттернов**: `scripts/build_sql_patterns.py` читает ASE code-блоки из `docs/chunks/chunks.jsonl`, парсит их через sqlparse, извлекает функции и типы операторов. Результат — `docs/sql_patterns_ase15.5.json`. Syntax-разделы собираются в `docs/syntax_patterns_ase15.5.json`.
2. **Чёрный список диалектов**: `docs/alien_dialect_ase15.5.json` — hand-curated набор конструкций из MSSQL, Oracle, PostgreSQL и MySQL, отсутствующих в ASE 15.5. Загружается `SqlPatternDB` вместе с паттернами.
3. **Валидация**: `lib/sql_validator.py:SqlPatternDB` парсит входной SQL и проверяет три слоя:
   - **Слой 1 (code)** — функция найдена в примерах документации → known
   - **Слой 2 (syntax)** — функция найдена в Syntax-разделах → info `syntax_ref`
   - **Слой 3 (alien)** — конструкция из чужого диалекта → hard `error` `alien_dialect`, `valid` становится `false`
   - **Неизвестное, но не alien** — soft `warning` `unknown_function` с опциональным `did_you_mean`; `valid` не меняется (возможно, пользовательская процедура)
4. **Проверки**:
   - **Чужеродные диалекты** — `TRY_CAST`, `MERGE`, `OFFSET ... FETCH`, `sys.tables`, `DUAL`, `LIMIT ... OFFSET`, `AUTO_INCREMENT` и ~90 других правил
   - **Неизвестные функции** — имена в позиции `func(...)` не найдены в документации
   - **Multi-row VALUES** — `INSERT ... VALUES (...), (...)` требует ASE 15.7+
   - **Quoted identifiers** — `"col"` требует `SET QUOTED_IDENTIFIER ON`
   - **Missing GO** — `SELECT @var` без предшествующего GO в isql не выводит результат

**Зависимости:**
- `sqlparse>=0.5.0` — runtime-зависимость (pure Python, ~200KB)

**Сборка:** автоматически на шаге 4 `build_all` (см. «Полный pipeline»). Ручной перезапуск:
```powershell
.\venv\Scripts\python -m scripts.build_sql_patterns
```

### PS-валидатор (PB 12.5)

См. `lib/ps_validator.py:PsPatternDB`. Двухслойный lookup (code + syntax), PS-лексер (`lib/ps_lexer.py`) очищает код от комментариев и строковых литералов перед валидацией. Проверки:
- **Неизвестные функции** — имена `func(...)` не найдены в примерах PB-документации
- **Стейтменты** — первое слово кода не опознано
- **Bind variables** — `:var` в PowerScript → info
- **DW methods** — `control.method(...)` — если метод известен → info
- **Transaction objects** — SQLCA, SQLDA, SQLSA → info
- **SQLCA.SQLCode** — DML без проверки кода → info
- **Embedded SQL** — извлечение `SELECT...INTO`, `INSERT`, `UPDATE`, `DELETE`, `DECLARE CURSOR`, `PREPARE...FROM`, `EXECUTE IMMEDIATE` → очистка от `USING` и bind-синтаксиса → проверка через SqlPatternDB (ASE)

**Сборка:** автоматически на шаге 4 build_all. Ручной перезапуск:
```powershell
.\venv\Scripts\python -m scripts.build_code_patterns pb12.5
```

**Известные ограничения:**
- sqlparse группирует `type(par)`, `table(col)`, `func(args)` одинаково как `Function`-токены. Типы данных (`varchar`, `char`, `numeric`) и DDL-ключевые слова (`nonclustered`) фильтруются, но имена таблиц могут попасть в список «известных функций». На практике это не влияет на точность валидации, т.к. пользовательский SQL редко содержит `table_name(...)` как вызов функции.
- `upper`, `lower`, `rtrim`, `ltrim` и другие стандартные функции могут отсутствовать в паттернах, если они не используются ни в code-примерах, ни в Syntax-разделах документации. Это ограничение источника (PDF не содержит Syntax-разделов для этих функций). Функции, найденные в Syntax-разделах (`char_length`, `str_replace`, `len`, `FileDelete`, `DirectoryExists`, …), распознаются через второй слой без предупреждения.

## Пересборка и обновление

```powershell
.\venv\Scripts\python -m scripts.launcher
```

В лаунчере раздел Advanced → `[2] Run full pipeline` (docling → chunks → patterns → index). Для пересборки только кода валидатора — `[C] Build code patterns` (без docling и индекса).

Build-зависимости (docling, torch) не входят в runtime — после сборки их можно удалить через `[P] Prune build deps`, освободив ~1.4 GB. Для повторной сборки `[3] Install build deps` доустановит их.

## Переменные окружения

- `DOCS_ROOT` — корень проекта (по умолч. родитель `lib/paths.py`)

## Советы по разработке

- Docling — build-only зависимость (не входит в runtime)
- Code enrichment отключён — увеличивал build time на 97% (624s из 642s для 20 стр.) без пользы для SQL-документации
- Для быстрой итерации: `--skip-export` пропускает конвертацию
- При тестировании MCP: `python -m sybase_mcp.server` (Ctrl+C для выхода)
