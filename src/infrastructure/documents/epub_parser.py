# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import logging
import os
import posixpath
import xml.etree.ElementTree as ElementTree
import zipfile
from urllib.parse import unquote

from domain.errors import LocalizedError
from domain.services.document_parser import IDocumentParser, ParsedDocument
from infrastructure.documents.html_text import html_to_text

logger = logging.getLogger(__name__)


_NS = {
    'container': 'urn:oasis:names:tc:opendocument:xmlns:container',
    'opf': 'http://www.idpf.org/2007/opf',
    'dc': 'http://purl.org/dc/elements/1.1/',
    'enc': 'http://www.w3.org/2001/04/xmlenc#',
}
_HTML_TYPES = ('application/xhtml+xml', 'text/html')
# Font obfuscation (IDPF / Adobe) "encrypts" fonts only and does not prevent reading
_FONT_OBFUSCATION = ('http://www.idpf.org/2008/embedding', 'http://ns.adobe.com/pdf/enc#RC')
# Archive entries are read into memory: refuse oversized ones (zip bombs)
MAX_ENTRY_SIZE = 32 * 1024 * 1024


class EpubDocumentParser(IDocumentParser):
    """
    Parser for EPUB 2/3 books: chapters (XHTML) are read in the reading order of the spine
    and converted to plain text; the title comes from the book metadata.
    DRM-protected books cannot be read.
    """

    @property
    def format(self) -> str:
        return 'epub'

    @property
    def extensions(self) -> tuple[str, ...]:
        return ('.epub',)

    def parse(self, file_path: str) -> ParsedDocument:
        try:
            with zipfile.ZipFile(file_path) as book:
                if self._is_drm_protected(book):
                    raise LocalizedError('error_epub_protected')
                opf_path = self._package_path(book)
                package = ElementTree.fromstring(self._read(book, opf_path))
                title = self._title(package)
                chapters = [
                    html_to_text(self._decode(self._read(book, path)))
                    for path in self._chapter_paths(book, package, opf_path)
                ]
        except LocalizedError:
            raise
        except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, OSError, ValueError) as e:
            logger.warning(f"{file_path}: {e}")
            raise LocalizedError('error_epub_unreadable') from e

        content = '\n\n'.join(chapter for chapter in chapters if chapter).strip()
        if not content:
            raise LocalizedError('error_epub_no_text')
        return ParsedDocument(
            content=content,
            format=self.format,
            suggested_title=title or os.path.splitext(os.path.basename(file_path))[0],
        )

    # ===== Package structure =====

    @staticmethod
    def _read(book: zipfile.ZipFile, name: str) -> bytes:
        info = book.getinfo(name)
        if info.file_size > MAX_ENTRY_SIZE:
            raise ValueError(f"Entry too large: {name}")
        return book.read(info)

    def _package_path(self, book: zipfile.ZipFile) -> str:
        container = ElementTree.fromstring(self._read(book, 'META-INF/container.xml'))
        rootfile = container.find('.//container:rootfile', _NS)
        if rootfile is None or not rootfile.get('full-path'):
            raise ValueError("No package document in META-INF/container.xml")
        return rootfile.get('full-path')

    @staticmethod
    def _title(package: ElementTree.Element) -> str:
        element = package.find('.//opf:metadata/dc:title', _NS)
        if element is None:
            element = package.find('.//dc:title', _NS)
        return ' '.join(''.join(element.itertext()).split()) if element is not None else ''

    @staticmethod
    def _chapter_paths(book: zipfile.ZipFile, package: ElementTree.Element, opf_path: str) -> list[str]:
        base = posixpath.dirname(opf_path)
        manifest = {}
        for item in package.findall('.//opf:manifest/opf:item', _NS):
            href = item.get('href')
            if href and item.get('media-type') in _HTML_TYPES:
                path = posixpath.normpath(posixpath.join(base, unquote(href.split('#')[0])))
                manifest[item.get('id')] = path

        ordered = [manifest[ref.get('idref')]
                   for ref in package.findall('.//opf:spine/opf:itemref', _NS)
                   if ref.get('idref') in manifest and ref.get('linear', 'yes') != 'no']
        paths = ordered or sorted(manifest.values())   # books without a spine: file order
        names = set(book.namelist())
        return list(dict.fromkeys(path for path in paths if path in names))

    def _is_drm_protected(self, book: zipfile.ZipFile) -> bool:
        if 'META-INF/encryption.xml' not in book.namelist():
            return False
        encryption = ElementTree.fromstring(self._read(book, 'META-INF/encryption.xml'))
        for data in encryption.iter(f"{{{_NS['enc']}}}EncryptedData"):
            method = data.find('enc:EncryptionMethod', _NS)
            if method is None or method.get('Algorithm') not in _FONT_OBFUSCATION:
                return True
        return False

    @staticmethod
    def _decode(raw: bytes) -> str:
        """Chapters are UTF-8 (or UTF-16 with a BOM) by the EPUB specification."""
        if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
            return raw.decode('utf-16')
        try:
            return raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            return raw.decode('latin-1')
