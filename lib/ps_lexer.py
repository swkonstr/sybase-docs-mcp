"""PowerScript lexer: strip comments and string literals.

Удаляет // line comments, /* block comments */ и заменяет строковые
литералы на плейсхолдер, чтобы код внутри строк и комментариев
не участвовал в валидации и извлечении паттернов.
"""
from __future__ import annotations

import re

# Placeholder для удалённых строковых литералов.
# Не пустая строка, чтобы не ломать последующий regex (например, вызовы функций).
_STRING_PLACEHOLDER = '""'


def strip_strings(code: str, placeholder: str = _STRING_PLACEHOLDER) -> str:
    """Replace string literals with placeholder.

    Обрабатывает:
      - двойные кавычки "..." (с экранированием ~")
      - одинарные кавычки '...' (с экранированием ~')
    """
    out: list[str] = []
    i = 0
    n = len(code)
    while i < n:
        ch = code[i]
        if ch == '"' or ch == "'":
            quote = ch
            # Ищем закрывающую кавычку, учитывая экранирование ~"
            j = i + 1
            while j < n:
                if code[j] == "~" and j + 1 < n:
                    j += 2
                    continue
                if code[j] == quote:
                    j += 1
                    break
                j += 1
            out.append(placeholder)
            i = j
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def strip_comments(code: str) -> str:
    """Remove line and block comments from PowerScript code.

    Обрабатывает:
      - // line comments (до конца строки)
      - /* block comments */ (многострочные)
      - // внутри строк не трогает (нужно вызывать после strip_strings,
        либо использовать strip_all)
    """
    # Block comments /* ... */ (многострочные, non-greedy)
    code = re.sub(r"/\*.*?\*/", "", code, flags=re.DOTALL)
    # Line comments // ... до конца строки
    return re.sub(r"//[^\n]*", "", code)


def strip_all(code: str) -> str:
    """Strip strings first, then comments.

    Порядок важен: сначала убираем строки (чтобы // внутри строки не
    воспринималось как комментарий), затем комментарии.
    """
    return strip_comments(strip_strings(code))
