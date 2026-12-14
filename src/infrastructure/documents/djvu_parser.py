# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import logging
import os
import re
import struct
from collections.abc import Iterator

from domain.errors import LocalizedError
from domain.services.document_parser import IDocumentParser, ParsedDocument
from infrastructure.documents.bzz import BzzError, bzz_decompress

logger = logging.getLogger(__name__)


MAX_FILE_SIZE = 512 * 1024 * 1024
MAX_PAGES = 20000

# Zone separators in the hidden text ([DjVu v3] 8.3.5): page, column, region, paragraph; lines end with \n
_BLOCK_SEPARATORS = re.compile('[\x0c\x0b\x1d\x1f]+')
_HAS_BLOCKS = re.compile('[\x0b\x1d\x1f]')
# Other control characters (e.g. a terminating NUL counted in the text length) carry no text
_CONTROL = re.compile('[\x00-\x08\x0e-\x1c\x1e\x7f]')
_TITLE = re.compile(rb'\(\s*title\s+"((?:[^"\\]|\\.)*)"', re.DOTALL)
_ESCAPE = re.compile(rb'\\([0-7]{1,3}|.)', re.DOTALL)
_SIMPLE_ESCAPES = {b'n': b'\n', b't': b'\t', b'r': b'\r', b'"': b'"', b'\\': b'\\'}


class DjvuFormatError(ValueError):
    pass


def iter_chunks(data: bytes, start: int, end: int) -> Iterator[tuple[bytes, int, int]]:
    """(chunk id, data offset, size) of the IFF chunks in data[start:end]; chunks are 16-bit aligned."""
    position = start
    while position + 8 <= end:
        chunk_id = data[position:position + 4]
        size = struct.unpack_from('>I', data, position + 4)[0]
        body = position + 8
        if body + size > end:
            raise DjvuFormatError(f"Chunk {chunk_id!r} out of range")
        yield chunk_id, body, size
        position = body + size + ((body + size) & 1)


class DjvuDocumentParser(IDocumentParser):
    """
    Parser for DjVu documents (.djvu, .djv): reads the hidden text layer (OCR) of every
    page, in page order. Single-page, bundled and indirect (multi-file) documents are
    supported; scans without a text layer have nothing to read.
    """

    @property
    def format(self) -> str:
        return 'djvu'

    @property
    def extensions(self) -> tuple[str, ...]:
        return ('.djvu', '.djv')

    def parse(self, file_path: str) -> ParsedDocument:
        try:
            data = self._load(file_path)
            pages, title = self._pages_and_title(data, os.path.dirname(file_path))
        except (OSError, DjvuFormatError, BzzError, struct.error) as e:
            logger.warning(f"{file_path}: {e}")
            raise LocalizedError('error_document_unreadable') from e

        texts, failures = [], 0
        for page in pages:
            try:
                text = self._page_text(page)
            except (DjvuFormatError, BzzError, struct.error) as e:
                logger.warning(f"{file_path}: page text skipped: {e}")
                failures += 1
                continue
            if text:
                texts.append(text)
        if not texts:
            raise LocalizedError('error_document_unreadable' if failures else 'error_djvu_no_text')
        return ParsedDocument(
            content='\n\n'.join(texts),
            format=self.format,
            suggested_title=title or os.path.splitext(os.path.basename(file_path))[0],
        )

    # ===== Document structure =====

    @staticmethod
    def _load(file_path: str) -> bytes:
        if os.path.getsize(file_path) > MAX_FILE_SIZE:
            raise DjvuFormatError("File too large")
        with open(file_path, 'rb') as stream:
            data = stream.read()
        if not data.startswith(b'AT&TFORM') or len(data) < 16:
            raise DjvuFormatError("Not a DjVu file")
        return data

    @staticmethod
    def _form(data: bytes, offset: int) -> tuple[bytes, int, int]:
        """(form type, first chunk offset, end) of the FORM chunk at `offset`."""
        if data[offset:offset + 4] != b'FORM':
            raise DjvuFormatError("FORM chunk expected")
        size = struct.unpack_from('>I', data, offset + 4)[0]
        end = offset + 8 + size
        if end > len(data) or size < 4:
            raise DjvuFormatError("FORM chunk out of range")
        return data[offset + 8:offset + 12], offset + 12, end

    def _pages_and_title(self, data: bytes, directory: str) -> tuple[list[tuple[bytes, int, int]], str]:
        """Pages as (data, first chunk, end) and the document title from the annotations."""
        form_type, start, end = self._form(data, 4)
        if form_type == b'DJVU':
            page = (data, start, end)
            return [page], self._title([page])
        if form_type != b'DJVM':
            raise DjvuFormatError(f"Unsupported DjVu form {form_type!r}")

        components: list[tuple[bytes, int, int, int]] = []  # (data, start, end, kind)
        directory_chunk = next(((body, size) for chunk_id, body, size in iter_chunks(data, start, end)
                                if chunk_id == b'DIRM'), None)
        if directory_chunk is not None:
            try:
                components = self._directory(data, *directory_chunk, directory)
            except (DjvuFormatError, BzzError, struct.error, OSError) as e:
                logger.warning(f"Directory ignored: {e}")
                components = []
        if not components:  # no usable directory: components in file order
            for chunk_id, body, size in iter_chunks(data, start, end):
                if chunk_id == b'FORM':
                    kind_id, first, last = self._form(data, body - 8)
                    components.append((data, first, last, 1 if kind_id == b'DJVU' else 0))
        pages = [(source, first, last) for source, first, last, kind in components if kind == 1][:MAX_PAGES]
        shared = [(source, first, last) for source, first, last, kind in components if kind == 3]
        return pages, self._title(shared + pages[:1])

    def _directory(self, data: bytes, body: int, size: int, directory: str) -> list[tuple[bytes, int, int, int]]:
        flags = data[body]
        count = struct.unpack_from('>H', data, body + 1)[0]
        bundled = bool(flags & 0x80)
        position = body + 3
        offsets = []
        if bundled:
            offsets = list(struct.unpack_from(f'>{count}I', data, position))
            position += 4 * count
        table = bzz_decompress(data[position:body + size], max_size=16 * 1024 * 1024)
        component_flags = table[3 * count:4 * count]
        if len(component_flags) < count:
            raise DjvuFormatError("Truncated directory")
        names = table[4 * count:].split(b'\0')
        identifiers, cursor = [], 0
        for index in range(count):
            identifiers.append(names[cursor].decode('utf-8', errors='replace'))
            cursor += 1 + bool(component_flags[index] & 0x80) + bool(component_flags[index] & 0x40)

        components = []
        for index in range(count):
            kind = component_flags[index] & 0x3F
            if kind not in (1, 3):
                continue  # includes (shared shapes) and thumbnails hold no text
            if bundled:
                offset = offsets[index]
                if data[offset:offset + 4] != b'FORM' and data[offset + 4:offset + 8] == b'FORM':
                    offset += 4  # offset counted without the AT&T magic
                _, first, last = self._form(data, offset)
                components.append((data, first, last, kind))
            else:
                path = os.path.join(directory, os.path.basename(identifiers[index]))
                if not os.path.isfile(path):
                    continue  # missing page file of an indirect document
                component = self._load(path)
                _, first, last = self._form(component, 4)
                components.append((component, first, last, kind))
        return components

    # ===== Text =====

    def _page_text(self, page: tuple[bytes, int, int]) -> str:
        data, start, end = page
        for chunk_id, body, size in iter_chunks(data, start, end):
            if chunk_id in (b'TXTa', b'TXTz'):
                raw = data[body:body + size]
                if chunk_id == b'TXTz':
                    raw = bzz_decompress(raw)
                if len(raw) < 3:
                    return ''
                length = int.from_bytes(raw[:3], 'big')
                return self._layout(raw[3:3 + length].decode('utf-8', errors='replace'))
        return ''

    @staticmethod
    def _layout(text: str) -> str:
        """Paragraph zones become paragraphs (their lines re-joined); without zones lines are kept."""
        text = _CONTROL.sub('', text.replace('\r\n', '\n').replace('\r', '\n').replace('\u00a0', ' '))
        reflow = bool(_HAS_BLOCKS.search(text))
        paragraphs = []
        for block in _BLOCK_SEPARATORS.split(text):
            lines = [' '.join(line.split()) for line in block.split('\n')]
            lines = [line for line in lines if line]
            if not lines:
                continue
            if not reflow:
                paragraphs.append('\n'.join(lines))
                continue
            joined = lines[0]
            for line in lines[1:]:
                if joined.endswith('­'):
                    joined = joined[:-1] + line
                elif joined.endswith('-') and not joined.endswith('--') and len(joined) > 1 \
                        and joined[-2].isalpha() and line[0].islower():
                    joined = joined[:-1] + line  # hyphenated word split over lines
                else:
                    joined += ' ' + line
            paragraphs.append(joined)
        return '\n\n'.join(paragraphs)

    # ===== Metadata =====

    def _title(self, components: list[tuple[bytes, int, int]]) -> str:
        for data, start, end in components:
            for chunk_id, body, size in iter_chunks(data, start, end):
                if chunk_id not in (b'ANTa', b'ANTz'):
                    continue
                raw = data[body:body + size]
                try:
                    if chunk_id == b'ANTz':
                        raw = bzz_decompress(raw, max_size=4 * 1024 * 1024)
                except BzzError:
                    continue
                metadata = raw.find(b'(metadata')
                match = _TITLE.search(raw, metadata) if metadata >= 0 else None
                if match:
                    title = self._unescape(match.group(1)).decode('utf-8', errors='replace')
                    title = ' '.join(title.split())
                    if title:
                        return title
        return ''

    @staticmethod
    def _unescape(value: bytes) -> bytes:
        def replace(match: re.Match) -> bytes:
            escaped = match.group(1)
            if escaped[:1].isdigit() and escaped[:1] in b'01234567':
                return bytes([int(escaped, 8) & 0xFF])
            return _SIMPLE_ESCAPES.get(escaped, escaped)
        return _ESCAPE.sub(replace, value)

