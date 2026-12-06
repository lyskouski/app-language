# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import os
import struct
from bisect import bisect_right
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from domain.errors import LocalizedError
from domain.services.document_parser import IDocumentParser, ParsedDocument
from infrastructure.documents.docx_parser import DocxDocumentParser, clean_word_title
from infrastructure.documents.ole_file import OLE_SIGNATURE, OleFile, OleFileError
from infrastructure.documents.rtf_parser import RtfDocumentParser

MAX_FILE_SIZE = 128 * 1024 * 1024

_PARAGRAPH = '\x00'  # paragraph break marker
_CELL = '\x01'       # table cell end marker
# Word special characters ([MS-DOC] 2.4.1 / 2.8.25)
_REPLACEMENTS = {
    '\x0c': _PARAGRAPH, '\x0e': _PARAGRAPH,  # page/section and column break
    '\x0b': '\n', '\t': ' ', '\xa0': ' ', '\x1e': '-', '\x1f': '',
}
_FIELD_BEGIN, _FIELD_SEPARATOR, _FIELD_END = '\x13', '\x14', '\x15'
_FOOTNOTE_REFERENCE = '\x02'
_CELL_MARK = '\x07'


class _DocFormatError(ValueError):
    pass


@dataclass(frozen=True)
class _Paragraph:
    in_table: bool = False
    row_end: bool = False   # the paragraph mark is a table row end mark
    in_list: bool = False


_PLAIN = _Paragraph()
# Paragraph sprms ([MS-DOC] 2.6.2)
_SPRM_IN_TABLE, _SPRM_ROW_END, _SPRM_LIST, _SPRM_TABLE_DEPTH, _SPRM_INNER_ROW_END = 0x2416, 0x2417, 0x460B, 0x6649, 0x244C


class _ParagraphMap:
    """Paragraph properties by file position of a paragraph mark, from the PAPX FKP pages."""

    def __init__(self, document: bytes, bin_table: bytes):
        self._starts: List[int] = []
        self._ranges: List[Tuple[int, int, _Paragraph]] = []
        count = (len(bin_table) - 4) // 8
        if count <= 0:
            return
        pages = struct.unpack_from(f'<{count}I', bin_table, (count + 1) * 4)
        runs = []
        for page in pages:
            cache: Dict[int, _Paragraph] = {}  # PAPX offsets are local to their page
            offset = (page & 0x3FFFFF) * 512
            fkp = document[offset:offset + 512]
            if len(fkp) < 512:
                continue
            run_count = fkp[511]
            if run_count == 0 or (run_count + 1) * 4 + run_count * 13 > 511:
                continue
            positions = struct.unpack_from(f'<{run_count + 1}I', fkp, 0)
            for index in range(run_count):
                papx_offset = fkp[(run_count + 1) * 4 + index * 13] * 2
                runs.append((positions[index], positions[index + 1], self._properties(fkp, papx_offset, cache)))
        runs.sort(key=lambda run: run[0])
        self._ranges = runs
        self._starts = [run[0] for run in runs]

    def __bool__(self) -> bool:
        return bool(self._ranges)

    def at(self, position: int) -> _Paragraph:
        index = bisect_right(self._starts, position) - 1
        if index >= 0:
            start, end, properties = self._ranges[index]
            if start <= position < end:
                return properties
        return _PLAIN

    @staticmethod
    def _properties(fkp: bytes, offset: int, cache: Dict[int, _Paragraph]) -> _Paragraph:
        if offset == 0:
            return _PLAIN
        if offset in cache:
            return cache[offset]
        size = fkp[offset]
        if size == 0:
            start, end = offset + 2, offset + 2 + fkp[offset + 1] * 2
        else:
            start, end = offset + 1, offset + size * 2
        grpprl = fkp[start + 2:min(end, 511)]  # after the style index
        in_table = row_end = in_list = False
        position = 0
        while position + 2 <= len(grpprl):
            sprm = struct.unpack_from('<H', grpprl, position)[0]
            position += 2
            kind = (sprm >> 13) & 7
            if kind in (0, 1):
                size = 1
            elif kind in (2, 4, 5):
                size = 2
            elif kind == 3:
                size = 4
            elif kind == 7:
                size = 3
            elif sprm == 0xD608:  # sprmTDefTable: 2-byte length
                if position + 2 > len(grpprl):
                    break
                size = struct.unpack_from('<H', grpprl, position)[0] + 1
            else:
                if position >= len(grpprl):
                    break
                size = grpprl[position] + 1
            operand = grpprl[position:position + size]
            position += size
            if sprm == _SPRM_IN_TABLE and operand[:1] not in (b'', b'\x00'):
                in_table = True
            elif sprm in (_SPRM_ROW_END, _SPRM_INNER_ROW_END) and operand[:1] not in (b'', b'\x00'):
                row_end = True
            elif sprm == _SPRM_TABLE_DEPTH and len(operand) == 4 and struct.unpack('<i', operand)[0] > 0:
                in_table = True
            elif sprm == _SPRM_LIST and len(operand) == 2 and struct.unpack('<H', operand)[0] not in (0, 0xF801):
                in_list = True
        cache[offset] = _Paragraph(in_table, row_end, in_list)
        return cache[offset]


class DocDocumentParser(IDocumentParser):
    """
    Parser for binary Word documents (.doc; Word 97-2003, and Word 6/95): reads the main
    document text via the piece table, keeps field results (hyperlink texts) and drops field
    codes, pictures, headers, footers and footnote bodies. Many ".doc" files are actually
    RTF or .docx: those are passed to the matching parser.
    """

    @property
    def format(self) -> str:
        return 'doc'

    @property
    def extensions(self) -> Tuple[str, ...]:
        return ('.doc', '.dot')

    def parse(self, file_path: str) -> ParsedDocument:
        try:
            if os.path.getsize(file_path) > MAX_FILE_SIZE:
                raise ValueError("File too large")
            with open(file_path, 'rb') as stream:
                data = stream.read()
        except (OSError, ValueError) as e:
            print(f"[DocDocumentParser] {file_path}: {e}")
            raise LocalizedError('error_document_unreadable') from e

        if data.lstrip(b'\xef\xbb\xbf \t\r\n').startswith(b'{\\rtf'):
            return RtfDocumentParser().parse(file_path)
        if data.startswith(b'PK\x03\x04'):
            return DocxDocumentParser().parse(file_path)
        if not data.startswith(OLE_SIGNATURE):
            raise LocalizedError('error_document_unreadable')

        try:
            ole = OleFile(data)
            if ole.exists('EncryptedPackage') or ole.exists('EncryptionInfo'):
                raise LocalizedError('error_document_protected')  # encrypted Office 2007+ package
            codepage, title = self._summary(ole)
            text, locations, paragraphs = self._main_text(ole, codepage)
        except LocalizedError:
            raise
        except (OleFileError, _DocFormatError, KeyError, struct.error) as e:
            print(f"[DocDocumentParser] {file_path}: {e}")
            raise LocalizedError('error_document_unreadable') from e

        content = self._compose(text, locations, paragraphs)
        if not content:
            raise LocalizedError('error_document_no_text')
        return ParsedDocument(
            content=content,
            format=self.format,
            suggested_title=title or os.path.splitext(os.path.basename(file_path))[0],
        )

    # ===== Text =====

    def _main_text(self, ole: OleFile, codepage: str) -> Tuple[str, List[Tuple[int, int, int]], Optional[_ParagraphMap]]:
        """(main text, [(cp start, file position, bytes per char)] of its pieces, paragraph properties)."""
        if not ole.exists('WordDocument'):
            raise _DocFormatError("No WordDocument stream")
        document = ole.read('WordDocument')
        if len(document) < 0x60:
            raise _DocFormatError("FIB too short")
        identifier, version = struct.unpack_from('<HH', document, 0)
        flags = struct.unpack_from('<H', document, 0x0A)[0]
        if identifier not in (0xA5EC, 0xA5DC):
            raise _DocFormatError(f"Not a Word document: {identifier:#x}")
        if flags & 0x0100:  # fEncrypted (password or XOR obfuscation)
            raise LocalizedError('error_document_protected')
        if version < 0xC0:
            return self._word95_text(document, flags, codepage), [], None
        return self._word97_text(ole, document, flags)

    def _word97_text(self, ole: OleFile, document: bytes, flags: int):
        position = 32
        rg_w_count = struct.unpack_from('<H', document, position)[0]
        position += 2 + rg_w_count * 2
        rg_lw_count = struct.unpack_from('<H', document, position)[0]
        rg_lw = position + 2
        if rg_lw_count < 4:
            raise _DocFormatError("FibRgLw too short")
        text_length = struct.unpack_from('<I', document, rg_lw + 12)[0]  # ccpText
        position = rg_lw + rg_lw_count * 4
        pair_count = struct.unpack_from('<H', document, position)[0]
        if pair_count <= 33:
            raise _DocFormatError("FibRgFcLcb too short")
        clx_offset, clx_size = struct.unpack_from('<II', document, position + 2 + 33 * 8)  # fcClx, lcbClx
        bin_offset, bin_size = struct.unpack_from('<II', document, position + 2 + 13 * 8)  # fcPlcfBtePapx

        table = ole.read('1Table' if flags & 0x0200 else '0Table')
        pieces = self._pieces(table[clx_offset:clx_offset + clx_size])
        try:
            paragraphs: Optional[_ParagraphMap] = _ParagraphMap(document, table[bin_offset:bin_offset + bin_size])
        except struct.error:
            paragraphs = None
        locations = []
        parts = []
        for start, end, raw_fc in pieces:
            if start >= text_length:
                break
            count = min(end, text_length) - start
            if raw_fc & 0x40000000:  # 8-bit "compressed" text
                offset = (raw_fc & 0x3FFFFFFF) // 2
                chunk = document[offset:offset + count]
                if len(chunk) < count:
                    raise _DocFormatError("Text piece out of range")
                parts.append(chunk.decode('cp1252', errors='replace'))
                locations.append((start, offset, 1))
            else:
                offset = raw_fc & 0x3FFFFFFF
                chunk = document[offset:offset + count * 2]
                if len(chunk) < count * 2:
                    raise _DocFormatError("Text piece out of range")
                # Surrogates stay separate: one character per CP until the output is composed
                parts.append(chunk.decode('utf-16-le', errors='surrogatepass'))
                locations.append((start, offset, 2))
        return ''.join(parts), locations, paragraphs

    def _word95_text(self, document: bytes, flags: int, codepage: str) -> str:
        text_start, text_end = struct.unpack_from('<II', document, 0x18)  # fcMin, fcMac
        text_length = struct.unpack_from('<I', document, 0x34)[0]
        if flags & 0x0004:  # fComplex (fast saved): text order comes from the piece table
            for clx_field in (0x160, 0x1A2):
                clx_offset, clx_size = struct.unpack_from('<II', document, clx_field)
                try:
                    pieces = self._pieces(document[clx_offset:clx_offset + clx_size])
                except (_DocFormatError, struct.error):
                    continue
                if pieces and pieces[-1][1] >= text_length:
                    return ''.join(
                        document[fc:fc + min(end, text_length) - start].decode(codepage, errors='replace')
                        for start, end, fc in pieces if start < text_length)
        length = min(text_length, max(text_end - text_start, 0))
        chunk = document[text_start:text_start + length]
        return chunk.decode(codepage, errors='replace')

    @staticmethod
    def _pieces(clx: bytes) -> List[Tuple[int, int, int]]:
        """(cp start, cp end, fc) of every text piece from a Clx structure."""
        position = 0
        while position < len(clx):
            kind = clx[position]
            if kind == 0x01:  # Prc: property modifiers, skipped
                position += 3 + struct.unpack_from('<H', clx, position + 1)[0]
            elif kind == 0x02:  # Pcdt: the piece table
                size = struct.unpack_from('<I', clx, position + 1)[0]
                table = clx[position + 5:position + 5 + size]
                count = (len(table) - 4) // 12
                if count <= 0:
                    break
                positions = struct.unpack_from(f'<{count + 1}I', table, 0)
                pieces = []
                for index in range(count):
                    fc = struct.unpack_from('<I', table, (count + 1) * 4 + index * 8 + 2)[0]
                    if positions[index + 1] < positions[index]:
                        raise _DocFormatError("Unordered piece table")
                    pieces.append((positions[index], positions[index + 1], fc))
                return pieces
            else:
                break
        raise _DocFormatError("No piece table")

    # ===== Metadata =====

    def _summary(self, ole: OleFile) -> Tuple[str, str]:
        """(code page, title) from the \\x05SummaryInformation property set."""
        try:
            data = ole.read('\x05SummaryInformation')
            section = struct.unpack_from('<I', data, 44)[0]
            count = struct.unpack_from('<I', data, section + 4)[0]
            properties = {}
            for index in range(min(count, 256)):
                identifier, offset = struct.unpack_from('<II', data, section + 8 + index * 8)
                properties[identifier] = section + offset
            codepage = 'cp1252'
            if 1 in properties and struct.unpack_from('<H', data, properties[1])[0] == 0x02:
                value = struct.unpack_from('<H', data, properties[1] + 4)[0]
                codepage = 'utf-16-le' if value == 1200 else 'utf-8' if value == 65001 else f'cp{value}'
                ''.encode(codepage)  # LookupError for unknown code pages
            return codepage, clean_word_title(self._string(data, properties.get(2), codepage))
        except (KeyError, struct.error, LookupError, OleFileError):
            return 'cp1252', ''

    @staticmethod
    def _string(data: bytes, offset: Optional[int], codepage: str) -> str:
        if offset is None:
            return ''
        kind, size = struct.unpack_from('<HxxI', data, offset)
        if kind == 0x1E:  # VT_LPSTR
            raw = data[offset + 8:offset + 8 + size]
            text = raw.decode(codepage, errors='replace')
        elif kind == 0x1F:  # VT_LPWSTR
            text = data[offset + 8:offset + 8 + size * 2].decode('utf-16-le', errors='replace')
        else:
            return ''
        return text.split('\x00', 1)[0]

    # ===== Output =====

    @staticmethod
    def _compose(text: str, locations: List[Tuple[int, int, int]], paragraph_map: Optional[_ParagraphMap]) -> str:
        starts = [location[0] for location in locations]

        def properties(cp: int) -> Optional[_Paragraph]:
            if not paragraph_map or not starts:
                return None
            start, position, width = locations[bisect_right(starts, cp) - 1]
            return paragraph_map.at(position + (cp - start) * width)

        parts: List[str] = []
        paragraph_start = 0
        fields: List[bool] = []  # per open field: True once its result part started
        footnotes = 0
        previous = ''
        for cp, char in enumerate(text):
            if char == _FIELD_BEGIN:
                fields.append(False)
                continue
            if char == _FIELD_SEPARATOR:
                if fields:
                    fields[-1] = True
                continue
            if char == _FIELD_END:
                if fields:
                    fields.pop()
                continue
            if not all(fields):
                continue  # field code (e.g. HYPERLINK "...", PAGE)
            if char in ('\r', _CELL_MARK):
                paragraph = properties(cp)
                if paragraph is not None and paragraph.in_list:
                    parts.insert(paragraph_start, '\u2022 ')
                if char == _CELL_MARK:
                    if paragraph is not None:
                        row_end = paragraph.row_end
                    else:  # no paragraph properties: the row end mark follows the last cell mark
                        row_end = previous == _CELL_MARK
                    parts.append(_PARAGRAPH if row_end else _CELL)
                    previous = '' if row_end else _CELL_MARK
                else:
                    parts.append(' ' if paragraph is not None and paragraph.in_table else _PARAGRAPH)
                    previous = char
                paragraph_start = len(parts)
                continue
            previous = char
            if char == _FOOTNOTE_REFERENCE:
                footnotes += 1
                parts.append(f'[{footnotes}]')
            elif char in _REPLACEMENTS:
                parts.append(_REPLACEMENTS[char])
            elif char >= ' ':
                parts.append(char)

        text = ''.join(parts).encode('utf-16-le', 'surrogatepass').decode('utf-16-le', 'replace')
        paragraphs = []
        for paragraph in text.split(_PARAGRAPH):
            lines = []
            for line in paragraph.split('\n'):
                cells = [' '.join(cell.split()) for cell in line.split(_CELL)]
                line = '   '.join(cell for cell in cells if cell)
                if line:
                    lines.append(line)
            if lines:
                paragraphs.append('\n'.join(lines))
        return '\n\n'.join(paragraphs)
