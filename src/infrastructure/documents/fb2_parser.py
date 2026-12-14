# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import logging
import os
import re
import xml.etree.ElementTree as ElementTree
import zipfile

from domain.errors import LocalizedError
from domain.services.document_parser import IDocumentParser, ParsedDocument

logger = logging.getLogger(__name__)


# Zipped books are read into memory: refuse oversized ones (zip bombs)
MAX_BOOK_SIZE = 64 * 1024 * 1024
# Bodies with footnotes and comments are not part of the reading flow
_SKIPPED_BODIES = ('notes', 'comments', 'footnotes')


def _local(tag) -> str:
    """Tag name without the namespace ({http://www.gribuser.ru/xml/fictionbook/2.0}p -> p)."""
    return tag.rsplit('}', 1)[-1] if isinstance(tag, str) else ''


def _inline_text(element: ElementTree.Element) -> str:
    """Text of a paragraph with inline markup (emphasis, strong, links, ...)."""
    parts = []
    if element.text:
        parts.append(element.text)
    for child in element:
        name = _local(child.tag)
        if name == 'a' and (child.get('type') == 'note' or ''.join(child.itertext()).strip().isdigit()):
            parts.append(f"[{''.join(child.itertext()).strip().strip('[]{}')}]")  # footnote reference
        elif name != 'image':
            parts.append(_inline_text(child))
        if child.tail:
            parts.append(child.tail)
    return ' '.join(''.join(parts).split())


class Fb2DocumentParser(IDocumentParser):
    """
    Parser for FictionBook 2 books (.fb2 and zipped .fb2.zip): sections, titles, epigraphs,
    poems, citations and tables of the main bodies; footnotes and images are skipped.
    """

    @property
    def format(self) -> str:
        return 'fb2'

    @property
    def extensions(self) -> tuple[str, ...]:
        return ('.fb2', '.fb2.zip')

    def parse(self, file_path: str) -> ParsedDocument:
        try:
            root = ElementTree.fromstring(self._read(file_path))
            if _local(root.tag) != 'FictionBook':
                raise ValueError(f"Not a FictionBook document: {_local(root.tag)}")
            title = self._title(root)
            paragraphs: list[str] = []
            for body in root:
                if _local(body.tag) == 'body' and (body.get('name') or '').lower() not in _SKIPPED_BODIES:
                    self._collect(body, paragraphs)
        except (zipfile.BadZipFile, ElementTree.ParseError, OSError, ValueError, KeyError) as e:
            logger.warning(f"{file_path}: {e}")
            raise LocalizedError('error_document_unreadable') from e

        content = '\n\n'.join(p for p in paragraphs if p).strip()
        if not content:
            raise LocalizedError('error_document_no_text')
        name = os.path.basename(file_path)
        return ParsedDocument(
            content=content,
            format=self.format,
            suggested_title=title or re.sub(r'(\.fb2)?(\.zip)?$', '', name, flags=re.IGNORECASE),
        )

    @staticmethod
    def _read(file_path: str) -> bytes:
        if not file_path.lower().endswith('.zip'):
            with open(file_path, 'rb') as f:
                return f.read()
        with zipfile.ZipFile(file_path) as archive:
            books = [info for info in archive.infolist() if info.filename.lower().endswith('.fb2')]
            if not books:
                raise ValueError("No .fb2 file in the archive")
            if books[0].file_size > MAX_BOOK_SIZE:
                raise ValueError(f"Book too large: {books[0].filename}")
            return archive.read(books[0])

    @staticmethod
    def _title(root: ElementTree.Element) -> str:
        for element in root.iter():
            if _local(element.tag) == 'book-title':
                return ' '.join(''.join(element.itertext()).split())
        return ''

    def _collect(self, element: ElementTree.Element, paragraphs: list[str]) -> None:
        for child in element:
            name = _local(child.tag)
            if name in ('p', 'subtitle', 'text-author'):
                text = _inline_text(child)
                if text:
                    paragraphs.append(text)
            elif name == 'title':
                # Multi-line titles ("Chapter 1" / "The Beginning") become one paragraph
                lines = [_inline_text(p) for p in child if _local(p.tag) == 'p']
                if any(lines):
                    paragraphs.append('\n'.join(line for line in lines if line))
            elif name == 'stanza':
                lines = [_inline_text(v) for v in child if _local(v.tag) in ('v', 'title', 'subtitle')]
                if any(lines):
                    paragraphs.append('\n'.join(line for line in lines if line))
            elif name == 'tr':
                cells = [_inline_text(cell) for cell in child if _local(cell.tag) in ('td', 'th')]
                if any(cells):
                    paragraphs.append('   '.join(cells))
            elif name in ('section', 'epigraph', 'cite', 'poem', 'table', 'annotation'):
                self._collect(child, paragraphs)
            # 'empty-line', 'image' and unknown elements carry no readable text
