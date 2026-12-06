# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import os
import re
from dataclasses import dataclass, replace
from typing import Dict, List, Optional, Tuple

from domain.errors import LocalizedError
from domain.services.document_parser import IDocumentParser, ParsedDocument

# RTF files are 7-bit text; refuse to load giant ones fully into memory
MAX_FILE_SIZE = 128 * 1024 * 1024

_TOKEN = re.compile(
    r"\\([a-zA-Z]{1,32})(-?\d{1,10})? ?"   # control word with optional parameter
    r"|\\'([0-9a-fA-F]{2})"                # hex-encoded byte
    r"|\\(.)"                               # control symbol
    r"|([{}])"                              # group
    r"|[\r\n]+"                             # source line breaks carry no meaning
    r"|([^\\{}\r\n]+)",                     # text
    re.DOTALL,
)

# Groups that are not part of the reading flow
_SKIPPED_DESTINATIONS = {
    'colortbl', 'stylesheet', 'pict', 'objdata', 'objclass', 'header', 'headerl', 'headerr', 'headerf',
    'footer', 'footerl', 'footerr', 'footerf', 'footnote', 'annotation', 'atnid', 'atnauthor', 'fldinst',
    'xe', 'tc', 'txe', 'rxe', 'themedata', 'colorschememapping', 'datastore', 'latentstyles', 'listtable',
    'listoverridetable', 'rsidtbl', 'revtbl', 'filetbl', 'generator', 'mmathPr', 'xmlnstbl', 'pn',
    'pntxta', 'pntxtb', 'template', 'nonshppict', 'bkmkstart', 'bkmkend', 'fchars', 'lchars', 'pgdsctbl',
    'author', 'operator', 'company', 'subject', 'keywords', 'comment', 'doccomm', 'category', 'manager',
    'hlinkbase', 'creatim', 'revtim', 'printim', 'buptim', 'falt', 'panose',
}
_CHARACTERS = {
    'emdash': '\u2014', 'endash': '\u2013', 'bullet': '\u2022', 'lquote': '\u2018', 'rquote': '\u2019',
    'ldblquote': '\u201c', 'rdblquote': '\u201d', 'emspace': ' ', 'enspace': ' ', 'qmspace': ' ',
    'tab': ' ', 'zwj': '', 'zwnj': '', 'zwbo': '', 'zwnbo': '',
}
# \fcharset -> code page
_CHARSETS = {
    0: None, 1: None, 2: 'symbol', 77: 'mac_roman', 128: 'cp932', 129: 'cp949', 130: 'johab', 134: 'gbk',
    136: 'big5', 161: 'cp1253', 162: 'cp1254', 163: 'cp1258', 177: 'cp1255', 178: 'cp1256', 186: 'cp1257',
    204: 'cp1251', 222: 'cp874', 238: 'cp1250', 254: 'cp437', 255: 'cp850',
}
_PARAGRAPH = '\x00'  # paragraph break marker
_CELL = '\x01'       # table cell end marker
_SYMBOLS = {'~': ' ', '-': '', '_': '-', '\\': '\\', '{': '{', '}': '}', '\r': _PARAGRAPH, '\n': _PARAGRAPH}


@dataclass
class _State:
    destination: str = ''     # '' = body text; 'skip', 'fonttbl', 'info', 'title', 'listtext'
    font: int = -1
    uc: int = 1               # characters to skip after \uN
    hidden: bool = False


class RtfDocumentParser(IDocumentParser):
    """
    Parser for Rich Text Format documents (.rtf; WordPad, TextEdit, Word, LibreOffice):
    keeps paragraphs, lists, tables and hyperlink texts; headers, footers, footnote bodies,
    pictures and hidden text are skipped. Code pages are taken from \\ansicpg and the font charsets.
    """

    @property
    def format(self) -> str:
        return 'rtf'

    @property
    def extensions(self) -> Tuple[str, ...]:
        return ('.rtf',)

    def parse(self, file_path: str) -> ParsedDocument:
        try:
            if os.path.getsize(file_path) > MAX_FILE_SIZE:
                raise ValueError("File too large")
            with open(file_path, 'rb') as stream:
                data = stream.read()
        except (OSError, ValueError) as e:
            print(f"[RtfDocumentParser] {file_path}: {e}")
            raise LocalizedError('error_document_unreadable') from e
        source = data.decode('latin-1').lstrip('\ufeff\xef\xbb\xbf \t\r\n')
        if not source.startswith('{\\rtf'):
            raise LocalizedError('error_document_unreadable')

        content, title = _RtfReader(source).read()
        if not content:
            raise LocalizedError('error_document_no_text')
        return ParsedDocument(
            content=content,
            format=self.format,
            suggested_title=title or os.path.splitext(os.path.basename(file_path))[0],
        )


class _RtfReader:
    def __init__(self, source: str):
        self._source = source
        self._codepage = 'cp1252'
        self._default_font = -1
        self._fonts: Dict[int, Optional[str]] = {}
        self._font_table_number = -1
        self._out: List[str] = []
        self._title: List[str] = []
        self._pending: bytearray = bytearray()   # hex bytes are decoded together (multibyte code pages)
        self._pending_codepage = ''
        self._in_table = False
        self._footnotes = 0

    def read(self) -> Tuple[str, str]:
        source = self._source
        state = _State()
        stack: List[_State] = []
        skip_chars = 0
        ignorable = False
        position = 0
        length = len(source)

        while position < length:
            match = _TOKEN.match(source, position)
            if match is None:  # stray backslash at the very end
                break
            position = match.end()
            word, parameter, hex_byte, symbol, brace, text = match.groups()

            if brace == '{':
                self._flush(state)
                stack.append(state)
                state = replace(state)
                skip_chars = 0
                continue
            if brace == '}':
                self._flush(state)
                skip_chars = 0
                if not stack:
                    break  # end of document
                state = stack.pop()
                continue
            if word is None and hex_byte is None and symbol is None and text is None:
                continue  # source line break

            if skip_chars > 0:  # fallback characters after \uN
                if text is not None and len(text) > skip_chars:
                    text = text[skip_chars:]
                    skip_chars = 0
                else:
                    skip_chars -= len(text) if text is not None else 1
                    continue

            if word is not None:
                if ignorable:
                    ignorable = False
                    if word not in ('shppict',):
                        state.destination = 'skip'
                        continue
                value = int(parameter) if parameter is not None else None
                if word == 'bin':
                    position += max(value or 0, 0)
                elif word == 'u' and value is not None:
                    self._emit(state, chr(value + 65536 if value < 0 else value))
                    skip_chars = state.uc
                else:
                    self._control(state, word, value)
            elif hex_byte is not None:
                self._byte(state, int(hex_byte, 16))
            elif symbol is not None:
                if symbol == '*':
                    ignorable = True
                elif symbol in _SYMBOLS:
                    self._emit(state, _SYMBOLS[symbol])
            else:
                if text.isascii():
                    self._emit(state, text)
                else:  # raw 8-bit characters in the document's code page
                    for byte in text.encode('latin-1'):
                        self._byte(state, byte)
        self._flush(state)
        return self._compose(), ' '.join(self._decode_surrogates(''.join(self._title)).split())

    # ===== Control words =====

    def _control(self, state: _State, word: str, value: Optional[int]) -> None:
        if state.destination == 'skip':
            return
        if state.destination == 'fonttbl':
            if word == 'f' and value is not None:
                self._font_table_number = value
            elif word == 'fcharset' and value is not None:
                self._fonts[self._font_table_number] = _CHARSETS.get(value)
            elif word == 'cpg' and value:
                self._fonts[self._font_table_number] = f'cp{value}'
            elif word in _SKIPPED_DESTINATIONS:
                state.destination = 'skip'
            return

        if word in _SKIPPED_DESTINATIONS:
            self._flush(state)
            state.destination = 'skip'
        elif word == 'fonttbl':
            state.destination = 'fonttbl'
        elif word == 'info':
            state.destination = 'info'
        elif word == 'title' and state.destination == 'info':
            state.destination = 'title'
        elif state.destination == 'info':
            pass
        elif word in ('listtext', 'pntext'):
            state.destination = 'listtext'
        elif word == 'ansicpg' and value:
            self._codepage = f'cp{value}'
        elif word in ('mac',):
            self._codepage = 'mac_roman'
        elif word in ('pc',):
            self._codepage = 'cp437'
        elif word == 'pca':
            self._codepage = 'cp850'
        elif word == 'deff' and value is not None:
            self._default_font = value
        elif word == 'f' and value is not None:
            self._flush(state)
            state.font = value
        elif word == 'plain':
            self._flush(state)
            state.font = self._default_font
            state.hidden = False
        elif word == 'uc' and value is not None:
            state.uc = max(value, 0)
        elif word == 'v':
            state.hidden = value != 0
        elif word in ('par', 'sect', 'page'):
            self._emit(state, ' ' if self._in_table and word == 'par' else _PARAGRAPH)
        elif word == 'line':
            self._emit(state, '\n')
        elif word in ('cell', 'nestcell'):
            self._emit(state, _CELL)
        elif word in ('row', 'nestrow'):
            self._emit(state, _PARAGRAPH)
            self._in_table = False
        elif word == 'intbl':
            self._in_table = True
        elif word == 'pard':
            self._in_table = False
        elif word == 'chftn':
            self._footnotes += 1
            self._emit(state, f'[{self._footnotes}]')
        elif word in _CHARACTERS:
            self._emit(state, _CHARACTERS[word])

    # ===== Text =====

    def _codepage_of(self, state: _State) -> str:
        font = state.font if state.font >= 0 else self._default_font
        return self._fonts.get(font) or self._codepage

    def _byte(self, state: _State, byte: int) -> None:
        if state.destination in ('skip', 'fonttbl', 'info') or state.hidden:
            return
        codepage = self._codepage_of(state)
        if codepage != self._pending_codepage:
            self._flush(state)
            self._pending_codepage = codepage
        self._pending.append(byte)

    def _flush(self, state: _State) -> None:
        if not self._pending:
            return
        data, codepage = bytes(self._pending), self._pending_codepage
        self._pending.clear()
        if codepage == 'symbol':
            # Symbol / Wingdings glyphs: only list bullets are meaningful in text
            text = '\u2022' * len(data) if state.destination == 'listtext' else \
                ''.join('\u2022' if b in (0xB7, 0xA7) else chr(b) for b in data)
        else:
            try:
                text = data.decode(codepage, errors='replace')
            except LookupError:
                text = data.decode('cp1252', errors='replace')
        self._write(state, text)

    def _emit(self, state: _State, text: str) -> None:
        if state.destination in ('skip', 'fonttbl', 'info') or state.hidden:
            return
        self._flush(state)
        self._write(state, text)

    def _write(self, state: _State, text: str) -> None:
        if state.destination == 'title':
            self._title.append(text)
        elif state.destination == 'listtext':
            # "1." stays; a single glyph (Symbol/Wingdings/OpenSymbol private use area, "o", "-") is a bullet
            stripped = text.strip()
            if len(stripped) == 1 and (not stripped.isalnum() or stripped == 'o' or '\ue000' <= stripped <= '\uf8ff'):
                text = '\u2022'
            self._out.append(text.replace(_PARAGRAPH, ' '))
        elif state.destination == '':
            self._out.append(text)

    # ===== Output =====

    @staticmethod
    def _decode_surrogates(text: str) -> str:
        return text.encode('utf-16-le', 'surrogatepass').decode('utf-16-le', 'replace')

    def _compose(self) -> str:
        text = self._decode_surrogates(''.join(self._out)).replace('\u00a0', ' ')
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
