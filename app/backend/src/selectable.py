"""Normalization v1: follow frontend markdown.ts and textModel.ts DOM traversal."""

import re
from collections.abc import Callable
from html.parser import HTMLParser
from uuid import uuid4

from markdown_it import MarkdownIt

MD = MarkdownIt("js-default", {"html": False, "linkify": True})
BLOCKS = frozenset(
    [
        "blockquote",
        "div",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "hr",
        "li",
        "ol",
        "p",
        "table",
        "tbody",
        "td",
        "th",
        "thead",
        "tr",
        "ul",
    ]
)


def _is_standalone_on_lines(source: str, start_idx: int, end_idx: int) -> bool:
    prev_nl = source.rfind("\n", 0, start_idx)
    line_prefix = source[prev_nl + 1 : start_idx]
    if not re.fullmatch(r"[ \t]*", line_prefix):
        return False
    next_nl = source.find("\n", end_idx)
    line_suffix = source[end_idx : len(source) if next_nl == -1 else next_nl]
    return bool(re.fullmatch(r"[ \t]*", line_suffix))


def _has_balanced_braces(expr: str) -> bool:
    depth = 0
    i = 0
    while i < len(expr):
        ch = expr[i]
        if ch == "\\" and i + 1 < len(expr):
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return False
        i += 1
    return depth == 0


def _looks_like_bare_bracket_math(expr: str) -> bool:
    trimmed = expr.strip()
    if len(trimmed) < 2:
        return False
    if "CURIO" in trimmed:
        return False
    if re.match(r"^[A-Za-z]:\\", trimmed):
        return False
    if not _has_balanced_braces(trimmed):
        return False

    without_text_macros = re.sub(
        r"\\(?:text|mathrm|mathbf|mathit|mathsf|operatorname)\{[^}]*\}",
        "",
        trimmed,
    )
    if re.search(r"[\u3400-\u9fff]", without_text_macros):
        return False

    has_latex_cmd = bool(re.search(r"\\[a-zA-Z]{2,}|\\[,;:! ]", trimmed))
    has_braced_script = bool(re.search(r"[_^]\{[^}]+\}", trimmed))
    has_simple_script = bool(
        re.search(
            r"(?:^|[^A-Za-z_])[A-Za-z0-9)\]}](?:_[A-Za-z0-9]|_(?=\\[A-Za-z])|\^[A-Za-z0-9+-])",
            trimmed,
        )
    )
    has_math_op = bool(re.search(r"[=<>+\-*/|]", trimmed))
    return has_latex_cmd or ((has_braced_script or has_simple_script) and has_math_op)


def _extract_bare_bracket_math(source: str, register: Callable[[str], str]) -> str:
    out: list[str] = []
    cursor = 0
    i = 0
    n = len(source)

    while i < n:
        if source[i] != "[":
            i += 1
            continue

        prev_char = source[i - 1] if i > 0 else ""
        if prev_char in ("\\", "!") or (
            prev_char and re.match(r"[A-Za-z0-9_]", prev_char)
        ):
            i += 1
            continue

        if i + 1 < n and source[i + 1] == "^":
            i += 1
            continue

        depth = 1
        close_idx = -1
        j = i + 1
        while j < n:
            ch = source[j]
            if ch == "\\" and j + 1 < n:
                j += 2
                continue
            if ch == "\n" and re.match(r"[ \t]*\n", source[j + 1 :]):
                break
            if ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
                if depth == 0:
                    close_idx = j
                    break
            j += 1

        if close_idx == -1:
            i += 1
            continue

        next_char = source[close_idx + 1] if close_idx + 1 < n else ""
        if next_char in ("(", "[", ":"):
            i = close_idx + 1
            continue

        line_start = source.rfind("\n", 0, i) + 1
        before_on_line = source[line_start:i]
        inner = source[i + 1 : close_idx]
        trimmed = inner.strip()

        if re.fullmatch(r"\s*(?:[-*+]|\d+\.)\s+", before_on_line) and re.fullmatch(
            r"(?:x|X)?", trimmed
        ):
            i = close_idx + 1
            continue

        if not _looks_like_bare_bracket_math(inner):
            i += 1
            continue

        standalone = _is_standalone_on_lines(source, i, close_idx + 1) or (
            "\n" in trimmed
        )
        token = register(inner)
        out.append(source[cursor:i])
        out.append(f"\n\n{token}\n\n" if standalone else token)
        i = close_idx + 1
        cursor = i

    out.append(source[cursor:])
    return "".join(out)


def render(raw: str, sources: list[str]) -> str:
    # Keep Markdown delimiters around excluded regions intact until after parsing.
    token = "CURIO" + uuid4().hex

    def register(source: str) -> str:
        sources.append(source)
        return f"{token}SRC{len(sources) - 1}END"

    def block(source: str) -> str:
        return "\n\n" + register(source) + "\n\n"

    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(
        r"```[a-zA-Z0-9_-]*[ \t]*\n([\s\S]*?)```",
        lambda m: block(m[1].removesuffix("\n")),
        text,
    )
    codes = []

    def protect(match):
        codes.append(match[0])
        return f"{token}CODE{len(codes) - 1}END"

    text = re.sub(r"(``+)([^\n]+?)\1|`([^`\n]+)`", protect, text)
    text = re.sub(r"\$\$([\s\S]+?)\$\$", lambda m: block(m[1]), text)

    def replace_latex_bracket(m):
        lead, expr = m[1], m[2]
        if re.search(r"\n\s*\n", expr):
            return m[0]
        start = m.start() + len(lead)
        end = m.end()
        standalone = _is_standalone_on_lines(text, start, end) or ("\n" in expr)
        return lead + (block(expr) if standalone else register(expr))

    text = re.sub(r"(^|[^\\])\\\[([\s\S]+?)\\\]", replace_latex_bracket, text)

    def replace_latex_paren(m):
        lead, expr = m[1], m[2]
        if re.search(r"\n\s*\n", expr):
            return m[0]
        return lead + register(expr)

    text = re.sub(r"(^|[^\\])\\\(([\s\S]+?)\\\)", replace_latex_paren, text)
    text = re.sub(
        r"(^|[^\\$])\$(?!\s)([^$\n]+?)(?<!\s)\$(?!\$)",
        lambda m: m[1] + register(m[2]),
        text,
    )
    text = _extract_bare_bracket_math(text, register)
    text = re.sub(token + r"CODE(\d+)END", lambda m: codes[int(m[1])], text)
    return re.sub(token + r"SRC(\d+)END", r'<img data-src="\1">', MD.render(text))


class Selectable(HTMLParser):
    def __init__(self, sources: list[str]):
        super().__init__()
        self.sources = sources
        self.regions: list[str] = []
        self.pre: list[str] = []
        self.parts: list[str] = []
        self.boundaries: set[int] = set()
        self.codepoints = 0
        self.pending_break = False
        self.in_pre = False
        self.stack = ["div"]

    def append(self, text):
        self.parts.append(text)
        self.codepoints += len(text)

    def handle_starttag(self, tag, attrs):
        if tag in ("pre", "img"):
            self.boundaries.add(self.codepoints)
            if tag == "pre":
                self.in_pre = True
            elif (idx := dict(attrs).get("data-src")) is not None:
                self.regions.append(self.sources[int(idx)])
        elif tag == "br" and self.parts:
            self.append("\n")
        elif tag in BLOCKS and self.parts:
            self.pending_break = True
        if tag not in ("br", "img", "hr"):
            self.stack.append(tag)

    def handle_endtag(self, tag):
        self.stack.pop()
        if tag == "pre":
            self.regions.append("".join(self.pre))
            self.pre.clear()
            self.in_pre = False
        if tag in BLOCKS and self.parts:
            self.pending_break = True

    def handle_data(self, data):
        if self.in_pre:
            self.pre.append(data)
            return
        if "\n" in data and self.stack[-1] in BLOCKS and not data.strip(" \t\r\n"):
            return
        if self.pending_break:
            if not self.parts[-1].endswith("\n"):
                self.append("\n")
            self.pending_break = False
        self.append(data)


def selectable(raw: str, *, rich: bool = True) -> tuple[str, set[int]]:
    sources: list[str] = []
    model = Selectable(sources)
    model.feed(render(raw, sources))
    model.close()
    # Keep every original v1 coordinate stable, including anchors on repeated
    # text after a formula. Each source occupies an independent suffix range.
    if rich:
        for source in model.regions:
            if not source:
                continue
            if model.codepoints:
                model.boundaries.add(model.codepoints)
                model.append("\n")
                model.boundaries.add(model.codepoints)
            model.append(source)
    return "".join(model.parts), model.boundaries


def normalize(raw: str) -> str:
    return selectable(raw, rich=False)[0]
