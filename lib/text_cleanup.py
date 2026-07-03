import re

_REPLACEMENTS = {
    # PDF mojibake (Windows-1251 bytes displayed as Cyrillic)
    "тАЬ": '"',
    "тАЭ": '"',
    "тАЩ": "'",
    "тАУ": "-",
    "тАФ": "--",
    # Unicode normalization
    "\u201c": '"',
    "\u201d": '"',
    "\u2018": "'",
    "\u2019": "'",
    "\u2013": "-",
    "\u2014": "--",
    "\u00a0": " ",
    "\u2026": "...",
    "\u2022": "*",
}


def cleanup_text(text: str) -> str:
    for bad, good in _REPLACEMENTS.items():
        text = text.replace(bad, good)
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
