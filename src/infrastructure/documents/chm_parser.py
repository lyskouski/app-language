# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import codecs
import html
import os
import re
import struct
from typing import Dict, List, Optional, Tuple
from urllib.parse import unquote

from domain.errors import LocalizedError
from domain.services.document_parser import IDocumentParser, ParsedDocument
from infrastructure.documents.html_text import html_to_text
from infrastructure.documents.lzx import FRAME_SIZE, LzxDecoder, LzxError

MAX_FILE_SIZE = 256 * 1024 * 1024
MAX_CONTENT_SIZE = 512 * 1024 * 1024

_CONTENT = '::DataSpace/Storage/MSCompressed/Content'
_CONTROL_DATA = '::DataSpace/Storage/MSCompressed/ControlData'
_RESET_TABLE = ('::DataSpace/Storage/MSCompressed/Transform/{7FC28940-9D31-11D0-9B27-00A0C91E9C7C}/'
                'InstanceData/ResetTable')
_PARAM = re.compile(r'<param\b([^>]*)>', re.IGNORECASE)
_ATTRIBUTE = re.compile(r'(\w+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s>]+))')
_META_CHARSET = re.compile(rb'<meta[^>]+charset\s*=\s*["\']?\s*([A-Za-z0-9_.:-]+)', re.IGNORECASE)
_PAGE = re.compile(r'\.(html?|xhtml)$', re.IGNORECASE)

# Windows language id -> ANSI code page of texts without a declared charset
_CODEPAGES_BY_LANGUAGE = {
    0x01: 'cp1256', 0x02: 'cp1251', 0x05: 'cp1250', 0x08: 'cp1253', 0x0D: 'cp1255', 0x0E: 'cp1250',
    0x11: 'cp932', 0x12: 'cp949', 0x15: 'cp1250', 0x18: 'cp1250', 0x19: 'cp1251', 0x1A: 'cp1250',
    0x1B: 'cp1250', 0x1C: 'cp1250', 0x1E: 'cp874', 0x1F: 'cp1254', 0x22: 'cp1251', 0x23: 'cp1251',
    0x24: 'cp1250', 0x25: 'cp1257', 0x26: 'cp1257', 0x27: 'cp1257', 0x29: 'cp1256', 0x2A: 'cp1258',
    0x2C: 'cp1254', 0x2F: 'cp1251', 0x3F: 'cp1251', 0x40: 'cp1251', 0x43: 'cp1254', 0x44: 'cp1251',
}
_CODEPAGES_BY_LCID = {0x0404: 'big5', 0x0C04: 'big5', 0x1404: 'big5', 0x0804: 'gbk', 0x1004: 'gbk'}


class ChmFormatError(ValueError):
    pass


class ChmFile:
    """Reader of Microsoft Compiled HTML Help archives (ITSF): directory, plain and LZX sections."""

    def __init__(self, data: bytes):
        if len(data) < 0x58 or data[:4] != b'ITSF':
            raise ChmFormatError("Not a CHM file")
        self._data = data
        version, header_length = struct.unpack_from('<II', data, 4)
        self.lcid = struct.unpack_from('<I', data, 0x14)[0]
        directory_offset, directory_length = struct.unpack_from('<QQ', data, 0x48)
        if version >= 3 and header_length >= 0x60:
            self._content_offset = struct.unpack_from('<Q', data, 0x58)[0]
        else:
            self._content_offset = directory_offset + directory_length
        self.entries = self._read_directory(directory_offset)
        self._compressed: Optional[bytes] = None

    def _read_directory(self, offset: int) -> Dict[str, Tuple[int, int, int]]:
        data = self._data
        if data[offset:offset + 4] != b'ITSP':
            raise ChmFormatError("Missing directory")
        header_length = struct.unpack_from('<I', data, offset + 8)[0]
        chunk_size = struct.unpack_from('<I', data, offset + 0x10)[0]
        chunk_count = struct.unpack_from('<I', data, offset + 0x2C)[0]
        if chunk_size < 0x20 or chunk_size > 0x100000:
            raise ChmFormatError("Invalid directory chunk size")
        entries: Dict[str, Tuple[int, int, int]] = {}
        start = offset + header_length
        for index in range(min(chunk_count, (len(data) - start) // chunk_size + 1)):
            chunk = data[start + index * chunk_size:start + (index + 1) * chunk_size]
            if chunk[:4] != b'PMGL' or len(chunk) < chunk_size:
                continue  # index (PMGI) chunks are not needed
            end = chunk_size - struct.unpack_from('<I', chunk, 4)[0]
            position = 0x14
            while position < end:
                length, position = self._encint(chunk, position)
                name = chunk[position:position + length].decode('utf-8', errors='replace')
                position += length
                section, position = self._encint(chunk, position)
                item_offset, position = self._encint(chunk, position)
                item_length, position = self._encint(chunk, position)
                entries[name.lower()] = (section, item_offset, item_length)
        return entries

    @staticmethod
    def _encint(data: bytes, position: int) -> Tuple[int, int]:
        value = 0
        for _ in range(10):
            if position >= len(data):
                raise ChmFormatError("Truncated directory entry")
            byte = data[position]
            position += 1
            value = (value << 7) | (byte & 0x7F)
            if not byte & 0x80:
                return value, position
        raise ChmFormatError("Invalid ENCINT")

    def exists(self, name: str) -> bool:
        return name.lower() in self.entries

    def read(self, name: str) -> bytes:
        section, offset, length = self.entries[name.lower()]
        if section == 0:
            start = self._content_offset + offset
            if start + length > len(self._data):
                raise ChmFormatError(f"Entry out of range: {name}")
            return self._data[start:start + length]
        if section != 1:
            raise ChmFormatError(f"Unknown section {section}")
        content = self._compressed_section()
        if offset + length > len(content):
            raise ChmFormatError(f"Entry out of range: {name}")
        return content[offset:offset + length]

    def _compressed_section(self) -> bytes:
        if self._compressed is None:
            # Decompress only as far as the furthest compressed file reaches
            needed = max((offset + length for section, offset, length in self.entries.values() if section == 1),
                         default=0)
            self._compressed = self._decompress(needed)
        return self._compressed

    def _decompress(self, needed: int) -> bytes:
        if needed == 0:
            return b''
        control = self.read(_CONTROL_DATA)
        if len(control) < 20 or control[4:8] != b'LZXC':
            raise ChmFormatError("Unsupported compression")
        version, reset_interval, window_size = struct.unpack_from('<III', control, 8)
        if version == 2:
            reset_interval *= FRAME_SIZE
            window_size *= FRAME_SIZE
        if window_size <= 0 or window_size & (window_size - 1):
            raise ChmFormatError("Invalid LZX window")

        table = self.read(_RESET_TABLE)
        count, entry_size, table_offset = struct.unpack_from('<III', table, 4)
        uncompressed_length, _, block_size = struct.unpack_from('<QQQ', table, 16)
        if entry_size != 8 or block_size != FRAME_SIZE or uncompressed_length > MAX_CONTENT_SIZE:
            raise ChmFormatError("Unsupported reset table")
        count = min(count, (len(table) - table_offset) // 8)
        offsets = list(struct.unpack_from(f'<{count}Q', table, table_offset)) if count > 0 else []
        decoder = LzxDecoder(window_size.bit_length() - 1)
        return decoder.decompress(self.read(_CONTENT), offsets, uncompressed_length,
                                  max(reset_interval // FRAME_SIZE, 1), limit=needed)


class ChmDocumentParser(IDocumentParser):
    """
    Parser for Microsoft Compiled HTML Help files (.chm): pages are read in the order
    of the table of contents (.hhc), or by name when there is none; the title comes
    from the help project settings (#SYSTEM).
    """

    @property
    def format(self) -> str:
        return 'chm'

    @property
    def extensions(self) -> Tuple[str, ...]:
        return ('.chm',)

    def parse(self, file_path: str) -> ParsedDocument:
        try:
            if os.path.getsize(file_path) > MAX_FILE_SIZE:
                raise ValueError("File too large")
            with open(file_path, 'rb') as stream:
                data = stream.read()
            chm = ChmFile(data)
            codepage = self._codepage(chm.lcid)
            system = self._system(chm, codepage)
            codepage = self._codepage(system.get('lcid', chm.lcid))
            pages = self._page_order(chm, system, codepage)
            texts = []
            for page in pages:
                text = html_to_text(self._decode(chm.read(page), codepage))
                if text.strip():
                    texts.append(text.strip())
        except (OSError, ValueError, KeyError, struct.error, LzxError, MemoryError) as e:
            print(f"[ChmDocumentParser] {file_path}: {e}")
            raise LocalizedError('error_document_unreadable') from e

        content = '\n\n'.join(texts)
        if not content:
            raise LocalizedError('error_document_no_text')
        return ParsedDocument(
            content=content,
            format=self.format,
            suggested_title=system.get('title') or os.path.splitext(os.path.basename(file_path))[0],
        )

    # ===== Project settings =====

    @staticmethod
    def _codepage(lcid: int) -> str:
        return _CODEPAGES_BY_LCID.get(lcid) or _CODEPAGES_BY_LANGUAGE.get(lcid & 0x3FF, 'cp1252')

    def _system(self, chm: ChmFile, codepage: str) -> Dict:
        """Settings from #SYSTEM: contents file, default topic, title and language."""
        result: Dict = {}
        if not chm.exists('/#SYSTEM'):
            return result
        data = chm.read('/#SYSTEM')
        position = 4
        raw: Dict[int, bytes] = {}
        while position + 4 <= len(data):
            code, length = struct.unpack_from('<HH', data, position)
            raw.setdefault(code, data[position + 4:position + 4 + length])
            position += 4 + length
        if len(raw.get(4, b'')) >= 4:
            result['lcid'] = struct.unpack_from('<I', raw[4])[0]
            codepage = self._codepage(result['lcid'])
        for code, key in ((0, 'contents'), (2, 'default'), (3, 'title')):
            if code in raw:
                value = raw[code].split(b'\0', 1)[0].decode(codepage, errors='replace')
                result[key] = ' '.join(value.split())
        return result

    def _page_order(self, chm: ChmFile, system: Dict, codepage: str) -> List[str]:
        pages: List[str] = []
        seen = set()

        def add(path: str) -> None:
            path = self._normalize(path)
            if path and path.lower() not in seen and chm.exists(path) and _PAGE.search(path):
                seen.add(path.lower())
                pages.append(path)

        contents = [system['contents']] if system.get('contents') else []
        contents += [name for name in chm.entries if name.endswith('.hhc') and not name.startswith('::')]
        for name in contents:
            path = self._normalize(name)
            if path and chm.exists(path):
                for local in self._contents_locals(self._decode(chm.read(path), codepage)):
                    add(local)
                if pages:
                    break
        if not pages:
            if system.get('default'):
                add(system['default'])
            for name in sorted(chm.entries):
                if not name.startswith(('/#', '/$', '::')):
                    add(name)
        return pages

    @staticmethod
    def _contents_locals(sitemap: str) -> List[str]:
        locals_ = []
        for match in _PARAM.finditer(sitemap):
            # findall yields '' for the quoting alternatives that did not match
            attributes = {key.lower(): next((value for value in values if value), '')
                          for key, *values in _ATTRIBUTE.findall(match.group(1))}
            if attributes.get('name', '').lower() == 'local' and attributes.get('value'):
                locals_.append(html.unescape(attributes['value']))
        return locals_

    @staticmethod
    def _normalize(path: str) -> str:
        """'ms-its:help.chm::/dir/page.htm#anchor' -> '/dir/page.htm'."""
        if '::' in path:
            path = path.split('::', 1)[1]
        if re.match(r'^[a-z][a-z0-9+.-]*:', path, re.IGNORECASE):
            return ''  # external link (http:, mailto:, ...)
        path = unquote(path.split('#', 1)[0].split('?', 1)[0]).replace('\\', '/').strip()
        if not path:
            return ''
        parts: List[str] = []
        for part in path.split('/'):
            if part == '..':
                if parts:
                    parts.pop()
            elif part not in ('', '.'):
                parts.append(part)
        return '/' + '/'.join(parts)

    @staticmethod
    def _decode(raw: bytes, codepage: str) -> str:
        if raw.startswith(codecs.BOM_UTF8):
            return raw[3:].decode('utf-8', errors='replace')
        if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            return raw.decode('utf-16', errors='replace')
        declared = _META_CHARSET.search(raw[:4096])
        if declared:
            try:
                return raw.decode(declared.group(1).decode('ascii'))
            except (LookupError, UnicodeDecodeError):
                pass
        try:
            return raw.decode('utf-8')
        except UnicodeDecodeError:
            return raw.decode(codepage, errors='replace')
