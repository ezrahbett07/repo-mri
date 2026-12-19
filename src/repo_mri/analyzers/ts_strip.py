"""Strip comments and non-import string/template literals, preserving newlines.

The import regexes must not fire inside strings or comments (sukit-v1 has
error-message strings containing 'require(' / 'import('), but import
specifiers ARE quoted strings — so strings preceded by import/from/require/
import( are kept verbatim. Replacement keeps every character's line/column so
line numbers in the analysis stay true.
"""
from __future__ import annotations

_IMPORT_TAIL_ENDINGS = (" from", "import(", "import", "require(", "require")


def _tail_is_import(tail: str) -> bool:
    tail = tail.rstrip()
    return any(tail.endswith(e) for e in _IMPORT_TAIL_ENDINGS)


def strip_strings_and_comments(source: str) -> str:
    out: list[str] = []
    i = 0
    n = len(source)
    state = "code"  # code | line_comment | block_comment | sq | dq | tpl
    keep = False

    def tail() -> str:
        return "".join(out)[-80:]

    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""

        if state == "code":
            if ch == "/" and nxt == "/":
                state = "line_comment"
                out.append("  ")
                i += 2
                continue
            if ch == "/" and nxt == "*":
                state = "block_comment"
                out.append("  ")
                i += 2
                continue
            if ch in "'\"":
                state = "sq" if ch == "'" else "dq"
                keep = _tail_is_import(tail())
                out.append(ch if keep else " ")
                i += 1
                continue
            if ch == "`":
                state = "tpl"
                keep = _tail_is_import(tail())
                out.append(ch if keep else " ")
                i += 1
                continue
            out.append(ch)
            i += 1
            continue

        if state == "line_comment":
            if ch == "\n":
                state = "code"
                out.append("\n")
            else:
                out.append(" ")
            i += 1
            continue

        if state == "block_comment":
            if ch == "*" and nxt == "/":
                state = "code"
                out.append("  ")
                i += 2
                continue
            out.append("\n" if ch == "\n" else " ")
            i += 1
            continue

        # inside a string/template literal
        if ch == "\\" and i + 1 < n:
            out.append(ch if keep else " ")
            i += 2
            continue
        if (state == "sq" and ch == "'") or (state == "dq" and ch == '"') or (state == "tpl" and ch == "`"):
            state = "code"
            out.append(ch if keep else " ")
            i += 1
            continue
        out.append(ch if keep else ("\n" if ch == "\n" else " "))
        i += 1

    return "".join(out)