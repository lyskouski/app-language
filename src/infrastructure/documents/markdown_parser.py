# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import re
from typing import Tuple

from domain.services.document_parser import ParsedDocument
from infrastructure.documents.plain_text_parser import PlainTextDocumentParser

_FRONT_MATTER = re.compile(r'\A---\n.*?\n(?:---|\.\.\.)\n', re.DOTALL)
_HTML_COMMENT = re.compile(r'<!--.*?-->', re.DOTALL)
_FENCE = re.compile(r'^\s*(```|~~~)')
_SETEXT_UNDERLINE = re.compile(r'^\s*(=+|-+)\s*$')
_HEADING = re.compile(r'^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$')
_HORIZONTAL_RULE = re.compile(r'^\s{0,3}([-*_])(\s*\1){2,}\s*$')
_LINK_DEFINITION = re.compile(r'^\s{0,3}\[[^\]]+\]:\s*\S+')
_BLOCKQUOTE = re.compile(r'^\s{0,3}(>\s?)+')
_BULLET = re.compile(r'^(\s*)[-*+]\s+(\[[ xX]\]\s+)?')
_TABLE_SEPARATOR = re.compile(r'^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$')

_INLINE_RULES = (
    (re.compile(r'!\[([^\]]*)\]\([^)]*\)'), r'\1'),          # images -> alt text
    (re.compile(r'\[([^\]]+)\]\([^)]*\)'), r'\1'),           # inline links -> text
    (re.compile(r'\[([^\]]+)\]\[[^\]]*\]'), r'\1'),          # reference links -> text
    (re.compile(r'<(https?://[^>]+)>'), r'\1'),               # autolinks
    (re.compile(r'</?[A-Za-z][^>]*>'), ''),                   # HTML tags
    (re.compile(r'`([^`]+)`'), r'\1'),                        # inline code
    (re.compile(r'(\*\*|__)(?=\S)(.+?)(?<=\S)\1'), r'\2'),    # bold
    (re.compile(r'(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])'), r'\1'),  # italic *x*
    (re.compile(r'(?<![\w_])_(?=\S)(.+?)(?<=\S)_(?![\w_])'), r'\1'),    # italic _x_ (not snake_case)
    (re.compile(r'~~(?=\S)(.+?)(?<=\S)~~'), r'\1'),           # strikethrough
)

_ESCAPED = re.compile(r'\\([\\`*_{}\[\]()#+\-.!|>~])')
# Escaped characters are parked in the Unicode private use area while markup is removed
_PLACEHOLDER = re.compile('[\ue000-\ue0ff]')


class MarkdownDocumentParser(PlainTextDocumentParser):
    """
    Parser for Markdown files: keeps the readable text and drops the markup
    (headings, emphasis, links, images, code fences, tables, front matter, HTML).
    The first level-1 heading becomes the suggested title.
    """

    @property
    def format(self) -> str:
        return 'md'

    @property
    def extensions(self) -> Tuple[str, ...]:
        return ('.md',)

    def parse(self, file_path: str) -> ParsedDocument:
        document = super().parse(file_path)
        content, title = self.to_plain_text(document.content)
        return ParsedDocument(
            content=content,
            format=self.format,
            suggested_title=title or document.suggested_title,
        )

    @classmethod
    def to_plain_text(cls, markdown: str) -> Tuple[str, str]:
        """Return (plain text, first level-1 heading or '')."""
        text = _HTML_COMMENT.sub('', _FRONT_MATTER.sub('', markdown))
        lines = text.split('\n')
        result = []
        title = ''
        in_code = False

        for index, line in enumerate(lines):
            if _FENCE.match(line):
                in_code = not in_code
                continue
            if in_code:
                result.append(line)  # code is kept verbatim
                continue

            next_line = lines[index + 1] if index + 1 < len(lines) else ''
            if line.strip() and _SETEXT_UNDERLINE.match(next_line) and not _HORIZONTAL_RULE.match(line):
                if not title and next_line.strip().startswith('='):
                    title = cls._inline(line.strip())
                result.append(cls._inline(line.strip()))
                continue
            if _SETEXT_UNDERLINE.match(line) and result and result[-1].strip():
                continue  # underline of the previous (setext) heading
            if _HORIZONTAL_RULE.match(line) or _LINK_DEFINITION.match(line) or _TABLE_SEPARATOR.match(line):
                continue

            heading = _HEADING.match(line)
            if heading:
                heading_text = cls._inline(heading.group(2))
                if not title and len(heading.group(1)) == 1:
                    title = heading_text
                result.append(heading_text)
                continue

            line = _BLOCKQUOTE.sub('', line)
            line = _BULLET.sub(lambda m: m.group(1) + '• ', line)
            if line.strip().startswith('|') and line.strip().endswith('|'):
                line = '   '.join(cell.strip() for cell in line.strip().strip('|').split('|'))
            result.append(cls._inline(line.rstrip()))

        plain = re.sub(r'\n{3,}', '\n\n', '\n'.join(result)).strip()
        return plain, title

    @staticmethod
    def _inline(text: str) -> str:
        text = _ESCAPED.sub(lambda m: chr(0xE000 + ord(m.group(1))), text)
        for pattern, replacement in _INLINE_RULES:
            text = pattern.sub(replacement, text)
        return _PLACEHOLDER.sub(lambda m: chr(ord(m.group(0)) - 0xE000), text)
