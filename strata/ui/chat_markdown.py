"""Chat Markdown blocks and inline spans. All offsets index the original message."""
from __future__ import annotations

from dataclasses import dataclass
import re

_TOKEN = re.compile(
    r"```[\s\S]*?(?:```|\Z)|`[^`\n]*`|"
    r"(?<!\\)(?:\$\$[\s\S]{1,1024}?(?<!\\)\$\$|"
    r"\\\[[\s\S]{1,1024}?\\\]|\\\([\s\S]{1,1024}?\\\)|"
    r"(?<!\$)\$(?![\s$])[^$\n]{1,1024}?(?<![\s\\])\$(?![\d$]))"
)
_EMPHASIS = re.compile(
    r"(?<!\\)(\*\*\*|\*\*|(?<!\w)__|\*|(?<!\w)_)(?=\S)(.{1,1024}?)(?<![\s\\])\1(?!\w)"
)
_PREFIX = re.compile(r"([ \t]*)(#{1,6}|[-+*]|\d{1,6}[.)]|>)[ \t]+")
_PIPE = re.compile(r"(?<!\\)\|")


@dataclass
class Block:
    cells: list[tuple[int, int]]
    marker: str = ""
    indent: int = 0
    align: tuple = ()
    row: int = 0
    header_only: bool = False


class Markdown:
    def __init__(self, text):
        self.text = text
        # Mask inline code, fenced code and math before finding pipes, line
        # breaks or emphasis. Keep their original offsets even while streaming.
        self.tokens = {}
        masked = list(text)
        for token in _TOKEN.finditer(text):
            self.tokens[token.start()] = token.end()
            masked[token.start():token.end()] = "x" * len(token[0])
        self.mask = "".join(masked)

    def cells(self, start, end):
        pipes = [m.start() for m in _PIPE.finditer(self.mask, start, end)]
        if not pipes:
            return []
        edges = [start-1, *pipes, end]
        cells = []
        for a, b in zip(edges, edges[1:]):
            a += 1
            while a < b and self.mask[a].isspace():
                a += 1
            while b > a and self.mask[b-1].isspace():
                b -= 1
            cells.append((a, b))
        if cells[-1][0] == cells[-1][1]:
            cells.pop()
        if cells and cells[0][0] == cells[0][1]:
            cells.pop(0)
        return cells

    def blocks(self):
        lines = [m.span() for m in re.finditer(r"^[^\r\n]*", self.mask, re.MULTILINE)]
        if len(lines) > 1 and lines[-1][0] == len(self.mask):
            lines.pop()
        i = 0
        while i < len(lines):
            a, b = lines[i]
            i += 1
            if re.fullmatch(r" *(?:-{3,}|\*{3,}|_{3,}) *", self.mask[a:b]):
                yield Block([], marker="rule")
                continue
            if i < len(lines) and "|" in self.mask[a:b]:
                head = self.cells(a, b)
                rule = [self.mask[x:y] for x, y in self.cells(*lines[i])]
                if head and len(head) == len(rule) and all(re.fullmatch(r":?-+:?", s) for s in rule):
                    align = tuple(.5 if s.startswith(":") and s.endswith(":") else
                                  1 if s.endswith(":") else 0 for s in rule)
                    i += 1
                    body = i < len(lines) and len(self.cells(*lines[i])) == len(head)
                    yield Block(head, align=align, header_only=not body)
                    row = 1
                    while i < len(lines):
                        cells = self.cells(*lines[i])
                        if len(cells) != len(head):
                            break
                        yield Block(cells, align=align, row=row)
                        row += 1
                        i += 1
                    continue
            prefix = _PREFIX.match(self.mask, a, b)
            if prefix:
                marker = prefix[2]
                if marker.startswith("#"):
                    suffix = re.search(r"\s+#+\s*$", self.mask[prefix.end():b])
                    if suffix:
                        b = prefix.end() + suffix.start()
                yield Block([(prefix.end(), b)], marker, len(prefix[1].expandtabs(4)))
            else:
                yield Block([(a, b)])

    def spans(self, start, end):
        """Yield (start, end, font style, special token) in source order."""
        def split(a, b, style):
            while a < b:
                if a in self.tokens:
                    stop = self.tokens[a]
                    yield a, stop, style, True
                    a = stop
                else:
                    stop = a + 1
                    while stop < b and stop not in self.tokens:
                        stop += 1
                    yield a, stop, style, False
                    a = stop

        cursor = start
        for m in _EMPHASIS.finditer(self.mask, start, end):
            yield from split(cursor, m.start(), 0)
            yield from split(m.start(2), m.end(2), len(m[1]))
            cursor = m.end()
        yield from split(cursor, end, 0)
