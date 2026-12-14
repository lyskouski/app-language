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


W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
MC_FALLBACK = '{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback'
_CORE_TITLE = '{http://purl.org/dc/elements/1.1/}title'
# Password-protected (encrypted) .docx files are OLE compound documents, not zip archives
_OLE_SIGNATURE = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'
# Archive entries are read into memory: refuse oversized ones (zip bombs)
MAX_ENTRY_SIZE = 64 * 1024 * 1024


def clean_word_title(title: str) -> str:
    """Normalized document title; '' for placeholders Word fills in, like "Microsoft Word - report.doc"."""
    title = ' '.join(title.split())
    if not title or title.lower().startswith('microsoft word') or re.search(r'\.(docx?|rtf|odt)$', title, re.I):
        return ''
    return title


class DocxDocumentParser(IDocumentParser):
    """
    Parser for Word documents (Office Open XML, .docx): paragraphs, lists, tables,
    hyperlinks and content controls of the main document; deleted revisions and field codes
    are skipped. The title comes from the document properties.
    """

    @property
    def format(self) -> str:
        return 'docx'

    @property
    def extensions(self) -> tuple[str, ...]:
        return ('.docx',)

    def parse(self, file_path: str) -> ParsedDocument:
        with open(file_path, 'rb') as f:
            if f.read(len(_OLE_SIGNATURE)) == _OLE_SIGNATURE:
                raise LocalizedError('error_document_protected')
        try:
            with zipfile.ZipFile(file_path) as package:
                document = ElementTree.fromstring(self._read(package, 'word/document.xml'))
                title = self._title(package)
        except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, OSError, ValueError) as e:
            logger.warning(f"{file_path}: {e}")
            raise LocalizedError('error_document_unreadable') from e

        body = document.find(f'{W}body')
        paragraphs: list[str] = []
        if body is not None:
            self._collect(body, paragraphs)
        content = '\n\n'.join(paragraphs).strip()
        if not content:
            raise LocalizedError('error_document_no_text')
        return ParsedDocument(
            content=content,
            format=self.format,
            suggested_title=title or os.path.splitext(os.path.basename(file_path))[0],
        )

    @staticmethod
    def _read(package: zipfile.ZipFile, name: str) -> bytes:
        info = package.getinfo(name)
        if info.file_size > MAX_ENTRY_SIZE:
            raise ValueError(f"Entry too large: {name}")
        return package.read(info)

    def _title(self, package: zipfile.ZipFile) -> str:
        try:
            core = ElementTree.fromstring(self._read(package, 'docProps/core.xml'))
        except (KeyError, ElementTree.ParseError, ValueError):
            return ''
        element = core.find(_CORE_TITLE)
        return clean_word_title(element.text or '') if element is not None else ''

    # ===== Body =====

    def _collect(self, container: ElementTree.Element, paragraphs: list[str]) -> None:
        for child in container:
            if child.tag == f'{W}p':
                text = self._paragraph_text(child)
                if text:
                    paragraphs.append(text)
            elif child.tag == f'{W}tbl':
                for row in child.iter(f'{W}tr'):
                    cells = []
                    for cell in row.findall(f'{W}tc'):
                        cell_paragraphs: list[str] = []
                        self._collect(cell, cell_paragraphs)
                        cells.append(' '.join(cell_paragraphs))
                    if any(cells):
                        paragraphs.append('   '.join(cell for cell in cells if cell))
            elif child.tag in (f'{W}sdt', f'{W}sdtContent', f'{W}customXml', f'{W}ins'):
                self._collect(child, paragraphs)  # content controls and tracked insertions

    def _paragraph_text(self, paragraph: ElementTree.Element) -> str:
        parts: list[str] = []
        self._runs_text(paragraph, parts)
        lines = [' '.join(line.split()) for line in ''.join(parts).split('\n')]
        text = '\n'.join(line for line in lines if line)
        if text and paragraph.find(f'{W}pPr/{W}numPr') is not None:
            text = '• ' + text  # numbered and bulleted list items
        return text

    def _runs_text(self, element: ElementTree.Element, parts: list[str]) -> None:
        for child in element:
            tag = child.tag
            if tag == f'{W}t':
                parts.append(child.text or '')
            elif tag == f'{W}tab':
                parts.append(' ')
            elif tag in (f'{W}br', f'{W}cr'):
                parts.append('\n')
            elif tag == f'{W}noBreakHyphen':
                parts.append('-')
            elif tag in (f'{W}del', f'{W}delText', f'{W}instrText', f'{W}pPr', f'{W}rPr', MC_FALLBACK):
                continue  # deleted revisions, field codes, formatting, duplicated fallback content
            elif tag == f'{W}p':
                # Paragraphs nested in text boxes
                parts.append('\n')
                self._runs_text(child, parts)
                parts.append('\n')
            else:
                self._runs_text(child, parts)
