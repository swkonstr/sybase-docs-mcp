# sybase-docs-mcp

Локальный MCP-сервер с документацией Sybase ASE 15.5 и Sybase PowerBuilder 12.5.2 для Cursor/OpenCode.

Позволяет агенту сверять генерируемый код (ASE SQL или PB PowerScript) с документацией конкретных версий продукта, а не с общими знаниями модели.

Для чего такие сложности, если можно просто передать агенту доки как есть?

- **Ранжирование** — grep выдаёт строки в порядке файла, а не релевантности. «Как конвертировать datetime» → строки с «convert» и «datetime» в алфавитном порядке файлов.
- **Структурные фильтры** — нельзя сказать «ищи только в code-блоках» или «только в таблицах dbparm». С chunk-архитектурой block_type и doc_id — параметры поиска.
- **Контекст** — нашли `TriggerEvent("onclick")` в code: grep даст строку с кодом. Chunk + context даёт code + narrative («A simpler way...») без второго запроса.
- **Валидация кода** — grep не проверит, есть ли `convert()` в задокументированных функциях ASE 15.5 или что `:var` в PowerScript — bind variable.
- **Дедупликация** — grep будет искать по 3M сырых элементов (98% дубли). Индекс — 31K чистых чанков.

То есть задача «найди описание класса PBNI визуального расширения с onclick + пример TriggerEvent + проверь, что код корректен» — одним grep'ом нерешаема.
Хотя за N проходов агент и сможет собрать данные, это будет непоследовательно. Без ранжирования неясно, какой результат релевантен. А без связывания code ↔ narrative можно ошибиться контекстом. И главное — на это расходуется очень много токенов, почти ничего не оставляя для решения самой задачи.

**В индексе:** полная документация Sybase ASE 15.5 и PowerBuilder 12.5 — подробности в разделе [«Что в индексе»](#что-в-индексе).

## Быстрый старт

### 1) Установка

Проект поставляется с готовым индексом (`index/docs.db`) и паттернами — пересборка не требуется.

```powershell
git lfs install
git clone <repo-url> C:\Tools\sybase-docs-mcp
cd C:\Tools\sybase-docs-mcp
python -m scripts.setup
```

Крупные бинарники (PDF, индекс `docs.db`) хранятся через Git LFS — `git lfs install` включает автозагрузку при clone. Скрипт создаст venv и установит runtime-зависимости (fastmcp, sqlparse, psutil).

### 2) Добавить MCP-сервер

**Cursor:** в файл `%USERPROFILE%\.cursor\mcp.json`:

```json
{
  "mcpServers": {
    "sybase-docs": {
      "command": "C:\\Tools\\sybase-docs-mcp\\venv\\Scripts\\python.exe",
      "args": ["-m", "sybase_mcp.server"],
      "env": { "DOCS_ROOT": "C:\\Tools\\sybase-docs-mcp" }
    }
  }
}
```

**OpenCode:** при запуске `opencode` из корня проекта (`C:\Tools\sybase-docs-mcp`) конфигурация из `opencode.json` подхватывается автоматически.

### 3) Добавить в AGENTS.md целевого проекта (режим «включил и забыл»)

Добавьте в `AGENTS.md` вашего репозитория (или `.opencode/instructions.md`):

```markdown
## MCP sybase-docs

При генерации или правке ASE SQL / PowerScript (PB):
1. Напиши код
2. Запусти validate_code(code="<код>", product="ase15.5") через MCP sybase-docs (или product="pb12.5" для PowerScript)
3. Для каждого error (жёсткая ошибка — валидность сломана):
   - alien_dialect → код содержит конструкцию из другого диалекта (MSSQL/Oracle/PostgreSQL/MySQL); замени на ASE-эквивалент
4. Для каждого warning (мягкое предупреждение — может быть ложным):
   - unknown_function → search_docs(<имя>, product=<продукт>) — действительно ли её нет в документации?
   - did_you_mean → проверь опечатку
   - multi_row_values — INSERT...VALUES с несколькими строками требует ASE 15.7+
5. Для info (missing_go, quoted_identifier, missing_sqlca_check) — поясни в ответе, если релевантно
6. Исправь замечания, повтори с шага 2
7. Когда validate_code не выдаёт errors — фиксируй изменения (warnings не блокируют валидность)
```

После этого агент будет проверять код в каждом цикле «написал → проверил → исправил» без дополнительных напоминаний.

## MCP tools

- `search_docs(query, product?, doc_id?, block_type?, limit?)` — полнотекстовый поиск. Для code/table-чанков автоматически включает `context` с предыдущим narrative-чанком. Фильтр `doc_id` сужает поиск до конкретного документа.
- `get_section(chunk_id)` — полный текст фрагмента по chunk_id
- `read_context(chunk_id, before?, after?)` — прочитать N чанков до и после указанного для контекста
- `list_docs_tool(product?)` — список документов в индексе (doc_id, кол-во чанков, page range)
- `list_products_tool()` — список продуктов в индексе
- `validate_code(code, product?)` — проверка кода на соответствие задокументированным паттернам. Для ASE 15.5 — sqlparse AST + чёрный список чужеродных диалектов (MSSQL/Oracle/PostgreSQL/MySQL): hard errors ломают `valid`, soft warnings (неизвестные функции) — нет. Для PB 12.5 — PowerScript regex + embedded SQL → SqlPatternDB (SQLCA.SQLCode, bind vars, DW methods)

Подробная документация для разработчика: [DEVELOPER.md](DEVELOPER.md)

---

## Что в индексе

<!-- BEGIN INDEX_INVENTORY -->

В индексе: 31 109 чанков из 19 документов — полная документация Sybase ASE 15.5 и PowerBuilder 12.5.

### ASE 15.5 (~13 418 чанков)

| Документ | Чанков | Страниц | Содержание |
|---|---|---|---|
| **blocks** | 1 202 | 440 | Блочные команды и скрипты |
| **commands** | 2 281 | 754 | Все команды ASE: GRANT, REVOKE, CREATE/ALTER/DROP, WAITFOR, SET, CHECKPOINT, KILL |
| **eftsug** | 504 | 210 | Полнотекстовый поиск |
| **errMessageAdvRes** | 1 852 | 722 | Коды ошибок и сообщения |
| **glossary** | 72 | 72 | Глоссарий терминов |
| **quickref** | 251 | 126 | Шпаргалка |
| **sprocs** | 2 505 | 862 | CREATE PROCEDURE, системные процедуры (sp_help, sp_configure), триггеры |
| **sqlug** | 3 195 | 878 | SQL синтаксис, DML (SELECT, INSERT, UPDATE, DELETE), JOIN, подзапросы, курсоры |
| **tables** | 534 | 248 | CREATE TABLE, типы данных, IDENTITY, constraints, индексы, секционирование |
| **utility** | 1 022 | 408 | bcp, isql, dataserver, из командной строки |

### PB 12.5 (~17 691 чанков)

| Документ | Чанков | Страниц | Содержание |
|---|---|---|---|
| **apptech** | 1 979 | 716 | Техники: OLE, DDE, COM, MAIL, web-сервисы, XML |
| **connpb** | 839 | 424 | Подключения к БД: SQLCA, DBMS-специфичные параметры |
| **dbparm** | 683 | 280 | DB connection parameters: Oracle, MSSQL, Sybase ODBC/JDBC |
| **dwref** | 4 006 | 1 058 | DataWindow: методы (modify, describe, retrieve), свойства, события |
| **objcont** | 1 515 | 606 | Свойства контролов: tab, listview, treeview, richtextedit, inkedit |
| **pbextref** | 1 103 | 370 | Расширения: EJB, Jaguar/EA Server, ADO, REST |
| **pbnigref** | 788 | 286 | Native Interface C++: PBVM, PBDOM, API |
| **pbug** | 1 714 | 1 070 | Руководство пользователя PB: окна, меню, события |
| **psref** | 5 064 | 1 220 | PowerScript: функции, стейтменты, синтаксис, встроенный SQL |

### Типы контента

| Тип блока | Доля | Что внутри |
|---|---|---|
| **narrative** | 51% | Описательная часть: объяснения, примечания, синтаксические диаграммы |
| **code** | 29% | Примеры кода: SQL, PowerScript, обращения к DataWindow, C++ (PBNI) |
| **table** | 20% | Таблицы: списки параметров dbparm, коды ошибок, значения свойств, compatibility matrix |

<!-- END INDEX_INVENTORY -->

### Паттерны валидатора

Валидатор (SqlPatternDB / PsPatternDB) — трёхслойная база:

<!-- BEGIN PATTERNS_INVENTORY -->

**Слой 1: code-блоки** (функции из примеров в документации):

- **66 SQL-функций** (sum, convert, avg, count, getdate, object_id, substring, …)
- **12 SQL statement types** (SELECT, CREATE, ALTER, UPDATE, INSERT, DELETE, DROP, …)
- **434 PowerScript-функций** (messagebox, string, open, close, …)
- **423 DataWindow-методов** (modify, describe, retrieve, setitem, getitem, …)
- **25 PS statement types**
- **3 transaction objects** (SQLCA, SQLDA, SQLSA)

**Слой 2: syntax-разделы** (функции из Syntax reference-секций, index-ссылок и таблиц):

- **155 ASE-функций** (char_length, str_replace, len, getdate, convert, substring, isnull, ltrim, rtrim, upper, lower, abs, ceiling, floor, round, power, sqrt, datediff, suser_id, …)
- **870 PB-функций** (Round, Upper, Lower, Ceiling, GarbageCollect, RelativeDate, FileDelete, DirectoryExists, …)
- **33 DW-свойств** (Border, Visible, TitleBar, TabOrder, Width, Height, DataObject, dbParm, LogID, …)
- **43 DW-событий** (DBError, ItemChanged, RetrieveStart, SQLPreview, ButtonClicked, KeyDown, …)
- **319 DW-методов** (AcceptText, Retrieve, SetItem, GetItemNumber, RowCount, Describe, Modify, Update, Filter, Sort, …)
- **23 DW enum types** (AccessibleRole, Alignment, BorderStyle, DWBuffer, SaveAsType, …)
- **180 DW constants** (Left!, Right!, Primary!, Delete!, NewModified!, StyleRaised!, Excel!, Text!, …)
- **35 PS statements** (Assignment, CALL, CHOOSE CASE, CONTINUE, CREATE, DESTROY, DO...LOOP, FOR...NEXT, IF...THEN, TRY...CATCH...FINALLY, COMMIT, CONNECT, DECLARE Cursor, SELECT, INSERT, UPDATE, …)

**Слой 3: чёрный список чужеродных диалектов** (`docs/alien_dialect_ase15.5.json`):

- ~95 правил, покрывающих MSSQL, Oracle, PostgreSQL и MySQL конструкции, отсутствующие в ASE 15.5
- Функции: `TRY_CAST`, `IIF`, `STRING_AGG`, `ROW_NUMBER`, `NVL`, `TO_DATE`, `GROUP_CONCAT`, …
- Синтаксис: `MERGE`, `OFFSET ... FETCH`, `OUTPUT ... INTO`, `CROSS APPLY`, `PIVOT`, `FOR JSON`, `LIMIT ... OFFSET`, `RETURNING`, `AUTO_INCREMENT`, …
- Типы: `datetime2`, `datetimeoffset`, `varchar(max)`, `xml`, …
- Каталоги: `sys.tables`, `sys.columns`, `sys.objects`, …

Попадание в этот слой даёт hard `error` и делает `valid: false`. Неизвестные, но не чужеродные функции остаются soft `warning` (возможно, пользовательские proc'и).

<!-- END PATTERNS_INVENTORY -->
