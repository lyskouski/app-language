# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import os
import struct
from typing import List, Optional, Tuple

from domain.errors import LocalizedError
from domain.services.document_parser import IDocumentParser, ParsedDocument
from infrastructure.documents.html_text import html_to_text

MAX_FILE_SIZE = 256 * 1024 * 1024
MAX_TEXT_SIZE = 256 * 1024 * 1024

_NO_COMPRESSION, _PALMDOC, _HUFF_CDIC = 1, 2, 17480
_EXTH_UPDATED_TITLE = 503


class MobiFormatError(ValueError):
    pass


def palmdoc_decompress(data: bytes) -> bytes:
    """PalmDOC LZ77: literals, raw runs, space + char pairs and 11-bit distance / 3-bit length copies."""
    out = bytearray()
    i, length = 0, len(data)
    while i < length:
        c = data[i]
        i += 1
        if c == 0 or 9 <= c <= 0x7F:
            out.append(c)
        elif c <= 8:
            out += data[i:i + c]
            i += c
        elif c >= 0xC0:
            out.append(0x20)
            out.append(c ^ 0x80)
        else:
            if i >= length:
                break
            pair = (c << 8) | data[i]
            i += 1
            distance = (pair >> 3) & 0x7FF
            count = (pair & 7) + 3
            start = len(out) - distance
            if distance == 0 or start < 0:
                raise MobiFormatError("Invalid PalmDOC back reference")
            if distance >= count:
                out += out[start:start + count]
            else:
                for _ in range(count):  # overlapping copy
                    out.append(out[-distance])
    return bytes(out)


class HuffCdicReader:
    """Huffman decompression of Kindle books (HUFF code tables + CDIC phrase dictionaries)."""

    def __init__(self, huff: bytes, cdics: List[bytes]):
        if huff[:8] != b'HUFF\x00\x00\x00\x18':
            raise MobiFormatError("Invalid HUFF record")
        table1, table2 = struct.unpack_from('>II', huff, 8)
        self._dict1 = []
        for value in struct.unpack_from('>256I', huff, table1):
            code_length, terminal, max_code = value & 0x1F, value & 0x80, value >> 8
            if code_length == 0:
                raise MobiFormatError("Invalid HUFF code length")
            self._dict1.append((code_length, terminal, ((max_code + 1) << (32 - code_length)) - 1))
        pairs = struct.unpack_from('>64I', huff, table2)
        self._min_code = [0] + [pairs[2 * i] << (31 - i) for i in range(32)]
        self._max_code = [0] + [((pairs[2 * i + 1] + 1) << (31 - i)) - 1 for i in range(32)]

        self._dictionary: List[Optional[Tuple[bytes, bool]]] = []
        for cdic in cdics:
            if cdic[:8] != b'CDIC\x00\x00\x00\x10':
                raise MobiFormatError("Invalid CDIC record")
            phrases, bits = struct.unpack_from('>II', cdic, 8)
            count = min(1 << bits, phrases - len(self._dictionary))
            for offset in struct.unpack_from(f'>{count}H', cdic, 16):
                size = struct.unpack_from('>H', cdic, 16 + offset)[0]
                phrase = cdic[18 + offset:18 + offset + (size & 0x7FFF)]
                self._dictionary.append((phrase, bool(size & 0x8000)))  # flag: phrase is plain text

    def unpack(self, data: bytes, depth: int = 0) -> bytes:
        if depth > 32:
            raise MobiFormatError("HUFF phrases nested too deeply")
        bits_left = len(data) * 8
        data = data + b'\0' * 8
        position, window, shift = 0, struct.unpack_from('>Q', data, 0)[0], 32
        out = bytearray()
        dict1, min_code, max_code, dictionary = self._dict1, self._min_code, self._max_code, self._dictionary
        while True:
            if shift <= 0:
                position += 4
                window = struct.unpack_from('>Q', data, position)[0]
                shift += 32
            code = (window >> shift) & 0xFFFFFFFF
            code_length, terminal, maximum = dict1[code >> 24]
            if not terminal:
                while code_length < 32 and code < min_code[code_length]:
                    code_length += 1
                maximum = max_code[code_length]
            shift -= code_length
            bits_left -= code_length
            if bits_left < 0:
                return bytes(out)
            index = (maximum - code) >> (32 - code_length)
            if index >= len(dictionary) or dictionary[index] is None:
                raise MobiFormatError("Invalid HUFF code")
            phrase, plain = dictionary[index]
            if not plain:
                dictionary[index] = None  # guards against a phrase that contains itself
                phrase = self.unpack(phrase, depth + 1)
                dictionary[index] = (phrase, True)
            out += phrase


class MobiDocumentParser(IDocumentParser):
    """
    Parser for Mobipocket / Kindle books (.mobi, .prc, .azw, .azw3) and PalmDOC texts:
    decompresses the text records (PalmDOC or HUFF/CDIC) and reads the book markup as HTML.
    DRM-protected books cannot be read.
    """

    @property
    def format(self) -> str:
        return 'mobi'

    @property
    def extensions(self) -> Tuple[str, ...]:
        return ('.mobi', '.prc', '.azw', '.azw3')

    def parse(self, file_path: str) -> ParsedDocument:
        try:
            if os.path.getsize(file_path) > MAX_FILE_SIZE:
                raise MobiFormatError("File too large")
            with open(file_path, 'rb') as stream:
                data = stream.read()
            records, kind = self.records(data)
            text, title, is_html = self._book(records, kind)
        except LocalizedError:
            raise
        except (OSError, MobiFormatError, struct.error, IndexError) as e:
            print(f"[MobiDocumentParser] {file_path}: {e}")
            raise LocalizedError('error_document_unreadable') from e

        content = html_to_text(text) if is_html else '\n\n'.join(
            ' '.join(line.split()) for line in text.replace('\r\n', '\n').split('\n\n') if line.strip())
        if not content.strip():
            raise LocalizedError('error_document_no_text')
        return ParsedDocument(
            content=content.strip(),
            format=self.format,
            suggested_title=title or os.path.splitext(os.path.basename(file_path))[0],
        )

    # ===== Palm database =====

    @staticmethod
    def records(data: bytes) -> Tuple[List[bytes], bytes]:
        if len(data) < 78:
            raise MobiFormatError("File too short")
        kind = data[60:68]
        if kind not in (b'BOOKMOBI', b'TEXtREAd'):
            raise MobiFormatError(f"Not a Mobipocket book: {kind!r}")
        count = struct.unpack_from('>H', data, 76)[0]
        offsets = [struct.unpack_from('>I', data, 78 + 8 * i)[0] for i in range(count)] + [len(data)]
        records = []
        for start, end in zip(offsets, offsets[1:]):
            if not 0 < start <= end <= len(data):
                raise MobiFormatError("Invalid record offsets")
            records.append(data[start:end])
        if not records:
            raise MobiFormatError("No records")
        return records, kind

    # ===== Book =====

    def _book(self, records: List[bytes], kind: bytes) -> Tuple[str, str, bool]:
        header = records[0]
        compression, _, text_length, text_records, _, encryption = struct.unpack_from('>HHIHHH', header, 0)
        if encryption:
            raise LocalizedError('error_document_protected')
        is_mobi = kind == b'BOOKMOBI' and header[16:20] == b'MOBI'
        encoding, extra_flags, huff = self.encoding(header) if is_mobi else 'cp1252', 0, None
        title = self.title(header, kind)
        if is_mobi:
            header_length = struct.unpack_from('>I', header, 20)[0]
            if header_length >= 0xE4 and len(header) >= 0xF4:
                extra_flags = struct.unpack_from('>H', header, 0xF2)[0]
            if compression == _HUFF_CDIC:
                first, count = struct.unpack_from('>II', header, 0x70)
                huff = HuffCdicReader(records[first], records[first + 1:first + count])

        parts = []
        total = 0
        for index in range(1, min(text_records, len(records) - 1) + 1):
            record = records[index]
            record = record[:len(record) - self._trailing_size(record, extra_flags)]
            if compression == _PALMDOC:
                chunk = palmdoc_decompress(record)
            elif compression == _HUFF_CDIC and huff is not None:
                chunk = huff.unpack(record)
            elif compression == _NO_COMPRESSION:
                chunk = record
            else:
                raise MobiFormatError(f"Unsupported compression {compression}")
            parts.append(chunk)
            total += len(chunk)
            if total > MAX_TEXT_SIZE:
                raise MobiFormatError("Text too large")
        raw = b''.join(parts)[:text_length] if text_length else b''.join(parts)
        return raw.decode(encoding, errors='replace'), title, is_mobi

    @staticmethod
    def encoding(header: bytes) -> str:
        return 'utf-8' if struct.unpack_from('>I', header, 28)[0] == 65001 else 'cp1252'

    @classmethod
    def title(cls, header: bytes, kind: bytes) -> str:
        """Book title from the MOBI header of record 0: EXTH "updated title", else the full name."""
        if kind != b'BOOKMOBI' or header[16:20] != b'MOBI':
            return ''
        encoding = cls.encoding(header)
        header_length = struct.unpack_from('>I', header, 20)[0]
        name_offset, name_length = struct.unpack_from('>II', header, 0x54)
        title = header[name_offset:name_offset + name_length].decode(encoding, errors='replace')
        if len(header) >= 0x84 and struct.unpack_from('>I', header, 0x80)[0] & 0x40:
            title = cls._exth_title(header, 16 + header_length, encoding) or title
        return ' '.join(title.split())

    @staticmethod
    def _trailing_size(record: bytes, flags: int) -> int:
        """Size of the trailing entries (index data, multibyte overlap) appended to a text record."""
        def entry_size(size: int) -> int:
            result, shift = 0, 0
            while size > 0:
                byte = record[size - 1]
                result |= (byte & 0x7F) << shift
                shift += 7
                size -= 1
                if byte & 0x80 or shift >= 28:
                    break
            return result

        total = 0
        bits = flags >> 1
        while bits:
            if bits & 1:
                total += entry_size(len(record) - total)
            bits >>= 1
        if flags & 1 and len(record) > total:
            total += (record[len(record) - total - 1] & 0x3) + 1
        return min(total, len(record))

    @staticmethod
    def _exth_title(header: bytes, offset: int, encoding: str) -> str:
        if header[offset:offset + 4] != b'EXTH':
            return ''
        count = struct.unpack_from('>I', header, offset + 8)[0]
        position = offset + 12
        for _ in range(min(count, 4096)):
            if position + 8 > len(header):
                break
            kind, size = struct.unpack_from('>II', header, position)
            if size < 8:
                break
            if kind == _EXTH_UPDATED_TITLE:
                return header[position + 8:position + size].decode(encoding, errors='replace')
            position += size
        return ''
