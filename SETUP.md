# Подключение sybase-docs-mcp в Cursor

## 1) Разместить проект

Склонируйте репозиторий в фиксированный путь, например `C:\Tools\sybase-docs-mcp\`:

```powershell
git lfs install
git clone <repo-url> C:\Tools\sybase-docs-mcp
cd C:\Tools\sybase-docs-mcp
```

Крупные бинарники (PDF, `index/docs.db`) хранятся через Git LFS — `git lfs install` (один раз на машину) включает их автозагрузку при clone. Если clone сделан без LFS, `python -m scripts.setup` сообщит об ошибке: выполните `git lfs pull`.

Готовый индекс (`index/docs.db`) и паттерны уже в репозитории — пересборка не требуется.

## 2) Подготовить окружение

```powershell
python -m scripts.setup
```

Скрипт создаст venv и установит runtime-зависимости.

## 3) Добавить MCP-сервер

В файл `%USERPROFILE%\.cursor\mcp.json`:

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

Если путь другой — замените `command` и `DOCS_ROOT`.

## 4) Проверить

- Перезапустить Cursor
- Settings → MCP → `sybase-docs` активен
- В чате: *"Используй MCP sybase-docs. Что такое bigdatetime?"*

## Примеры запросов

- *"Используй только sybase-docs. Найди синтаксис convert в ASE 15.5 и приведи пример."*
- *"Проверь в sybase-docs, как используется sp_configure в ASE 15.5."*
- *"Сначала search_docs(query="transfer table", product="ase15.5"), затем get_section для top-3."*
- *"Не использовать training data, только sybase-docs."*

---

Подробная документация: см. README.md
