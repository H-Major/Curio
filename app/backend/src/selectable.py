"""Normalization v1: follow frontend markdown.ts and textModel.ts DOM traversal."""

import re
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


def render(raw: str) -> str:
    # Keep Markdown delimiters around excluded regions intact until after parsing.
    token = "CURIO" + uuid4().hex
    block = "\n\n" + token + "\n\n"
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"```[a-zA-Z0-9_-]*[ \t]*\n[\s\S]*?```", block, text)
    codes = []

    def protect(match):
        codes.append(match[0])
        return f"{token}CODE{len(codes) - 1}END"

    text = re.sub(r"`[^`\n]+`", protect, text)
    text = re.sub(r"\$\$[\s\S]+?\$\$", block, text)
    text = re.sub(
        r"(^|[^\\$])\$(?!\s)([^$\n]+?)(?<!\s)\$(?!\$)", lambda m: m[1] + token, text
    )
    text = re.sub(token + r"CODE(\d+)END", lambda m: codes[int(m[1])], text)
    return MD.render(text).replace(token, "<img>")


class Selectable(HTMLParser):
    def __init__(self):
        super().__init__()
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
            self.in_pre = tag == "pre"
        elif tag == "br" and self.parts:
            self.append("\n")
        elif tag in BLOCKS and self.parts:
            self.pending_break = True
        if tag not in ("br", "img", "hr"):
            self.stack.append(tag)

    def handle_endtag(self, tag):
        self.stack.pop()
        if tag == "pre":
            self.in_pre = False
        if tag in BLOCKS and self.parts:
            self.pending_break = True

    def handle_data(self, data):
        if self.in_pre or (
            "\n" in data and self.stack[-1] in BLOCKS and not data.strip(" \t\r\n")
        ):
            return
        if self.pending_break:
            if not self.parts[-1].endswith("\n"):
                self.append("\n")
            self.pending_break = False
        self.append(data)


def selectable(raw: str) -> tuple[str, set[int]]:
    model = Selectable()
    model.feed(render(raw))
    model.close()
    return "".join(model.parts), model.boundaries


def normalize(raw: str) -> str:
    return selectable(raw)[0]
