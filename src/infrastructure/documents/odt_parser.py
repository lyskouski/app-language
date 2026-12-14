# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import logging
import os
import xml.etree.ElementTree as ElementTree
import zipfile

from domain.errors import LocalizedError
from domain.services.document_parser import IDocumentParser, ParsedDocument

logger = logging.getLogger(__name__)


OFFICE = '{urn:oasis:names:tc:opendocument:xmlns:office:1.0}'
TEXT = '{urn:oasis:names:tc:opendocument:xmlns:text:1.0}'
TABLE = '{urn:oasis:names:tc:opendocument:xmlns:table:1.0}'
MANIFEST = '{urn:oasis:names:tc:opendocument:xmlns:manifest:1.0}'
_DC_TITLE = '{http://purl.org/dc/elements/1.1/}title'
# Archive entries are read into memory: refuse oversized ones (zip bombs)
MAX_ENTRY_SIZE = 64 * 1024 * 1024

# Containers whose children are read as blocks
_BLOCK_CONTAINERS = {
    f'{TEXT}section', f'{TABLE}table-header-rows', f'{TABLE}table-rows', f'{TABLE}table-row-group',
    f'{TEXT}index-body', f'{TEXT}table-of-content', f'{TEXT}illustration-index', f'{TEXT}alphabetical-index',
    f'{TEXT}bibliography', f'{TEXT}user-index', f'{TEXT}object-index', f'{TEXT}table-index',
}
# Not part of the reading flow: change log (deleted text), sequence/variable declarations, forms
_SKIPPED = {
    f'{TEXT}tracked-changes', f'{TEXT}sequence-decls', f'{TEXT}variable-decls', f'{TEXT}user-field-decls',
    f'{TEXT}index-title-template', f'{TEXT}table-of-content-source', f'{OFFICE}forms',
    f'{TEXT}note-body', f'{TEXT}bookmark', f'{TEXT}bookmark-start', f'{TEXT}bookmark-end',
    f'{TEXT}soft-page-break', f'{TEXT}change', f'{TEXT}change-start', f'{TEXT}change-end',
}


class OdtDocumentParser(IDocumentParser):
    """
    Parser for OpenDocument text documents (.odt; LibreOffice, Google Docs export):
    paragraphs, headings, lists, tables, sections and frames; footnote bodies and the
    tracked changes log are skipped. The title comes from the document metadata.
    """

    @property
    def format(self) -> str:
        return 'odt'

    @property
    def extensions(self) -> tuple[str, ...]:
        return ('.odt',)

    def parse(self, file_path: str) -> ParsedDocument:
        try:
            with zipfile.ZipFile(file_path) as package:
                if self._is_encrypted(package):
                    raise LocalizedError('error_document_protected')
                content = ElementTree.fromstring(self._read(package, 'content.xml'))
                title = self._title(package)
        except LocalizedError:
            raise
        except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, OSError, ValueError) as e:
            logger.warning(f"{file_path}: {e}")
            raise LocalizedError('error_document_unreadable') from e

        paragraphs: list[str] = []
        text_body = content.find(f'{OFFICE}body/{OFFICE}text')
        if text_body is not None:
            self._collect(text_body, paragraphs)
        text = '\n\n'.join(paragraphs).strip()
        if not text:
            raise LocalizedError('error_document_no_text')
        return ParsedDocument(
            content=text,
            format=self.format,
            suggested_title=title or os.path.splitext(os.path.basename(file_path))[0],
        )

    # ===== Package =====

    @staticmethod
    def _read(package: zipfile.ZipFile, name: str) -> bytes:
        info = package.getinfo(name)
        if info.file_size > MAX_ENTRY_SIZE:
            raise ValueError(f"Entry too large: {name}")
        return package.read(info)

    def _is_encrypted(self, package: zipfile.ZipFile) -> bool:
        try:
            manifest = ElementTree.fromstring(self._read(package, 'META-INF/manifest.xml'))
        except KeyError:
            return False
        for entry in manifest.iter(f'{MANIFEST}file-entry'):
            if entry.get(f'{MANIFEST}full-path') == 'content.xml':
                return entry.find(f'{MANIFEST}encryption-data') is not None
        return False

    def _title(self, package: zipfile.ZipFile) -> str:
        try:
            meta = ElementTree.fromstring(self._read(package, 'meta.xml'))
        except (KeyError, ElementTree.ParseError, ValueError):
            return ''
        element = meta.find(f'.//{_DC_TITLE}')
        return ' '.join((element.text or '').split()) if element is not None else ''

    # ===== Body =====

    def _collect(self, container: ElementTree.Element, paragraphs: list[str], bullet: str = '') -> None:
        for child in container:
            tag = child.tag
            if tag in _SKIPPED:
                continue
            if tag in (f'{TEXT}p', f'{TEXT}h'):
                parts: list[str] = []
                self._inline(child, parts, paragraphs)
                lines = [line.strip() for line in ''.join(parts).split('\n')]
                text = '\n'.join(line for line in lines if line)
                if text:
                    paragraphs.append(bullet + text)
                    bullet = ''  # only the first paragraph of a list item gets the bullet
            elif tag == f'{TEXT}list':
                for item in child:
                    if item.tag in (f'{TEXT}list-item', f'{TEXT}list-header'):
                        self._collect(item, paragraphs, '• ' if item.tag == f'{TEXT}list-item' else '')
            elif tag == f'{TABLE}table':
                self._table(child, paragraphs)
            elif tag in _BLOCK_CONTAINERS:
                self._collect(child, paragraphs)

    def _table(self, table: ElementTree.Element, paragraphs: list[str]) -> None:
        for row in table.iter(f'{TABLE}table-row'):
            cells = []
            for cell in row:
                if cell.tag == f'{TABLE}table-cell':
                    cell_paragraphs: list[str] = []
                    self._collect(cell, cell_paragraphs)
                    cells.append(' '.join(cell_paragraphs))
            if any(cells):
                paragraphs.append('   '.join(cell for cell in cells if cell))

    def _inline(self, element: ElementTree.Element, parts: list[str], paragraphs: list[str]) -> None:
        if element.text:
            parts.append(self._collapse(element.text))
        for child in element:
            tag = child.tag
            if tag == f'{TEXT}s':
                parts.append(' ' * int(child.get(f'{TEXT}c', '1') or 1))
            elif tag == f'{TEXT}tab':
                parts.append(' ')
            elif tag == f'{TEXT}line-break':
                parts.append('\n')
            elif tag == f'{TEXT}note':
                citation = child.find(f'{TEXT}note-citation')
                if citation is not None and (citation.text or '').strip():
                    parts.append(f"[{citation.text.strip()}]")
            elif tag in _SKIPPED:
                pass
            elif tag.endswith('}text-box'):
                # Paragraphs of a text box (inside draw:frame) become own paragraphs
                self._collect(child, paragraphs)
            else:
                self._inline(child, parts, paragraphs)  # span, a, frame, ruby, ...
            if child.tail:
                parts.append(self._collapse(child.tail))

    @staticmethod
    def _collapse(text: str) -> str:
        """ODF collapses whitespace in text nodes; explicit spaces come as <text:s/>."""
        if not text:
            return ''
        core = ' '.join(text.split())
        if not core:
            return ' '
        return (' ' if text[0].isspace() else '') + core + (' ' if text[-1].isspace() else '')
