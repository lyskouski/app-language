# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import io
import logging
import os
import struct
import zipfile
from typing import Any

from domain.errors import LocalizedError
from domain.services.document_parser import IDocumentParser, ParsedDocument

logger = logging.getLogger(__name__)


MAX_FILE_SIZE = 256 * 1024 * 1024
# KFX-ZIP members are read into memory: refuse oversized ones (zip bombs)
MAX_ENTRY_SIZE = 256 * 1024 * 1024

CONTAINER_SIGNATURE = b'CONT'
ENTITY_SIGNATURE = b'ENTY'
DRMION_SIGNATURE = b'\xeaDRMION\xee'
ZIP_SIGNATURE = b'PK\x03\x04'
ION_VERSION_MARKER = b'\xe0\x01\x00\xea'

# Ion system symbols (ids 1-9); the shared "YJ_symbols" table of Kindle books names symbol N "$N"
_SYSTEM_SYMBOLS = ('', '$ion', '$ion_1_0', '$ion_symbol_table', 'name', 'version', 'imports', 'symbols',
                   'max_id', '$ion_shared_symbol_table')
_SINGLETON_ID = '$348'  # entity id of fragments that exist once per book (document data, metadata)

# Fragment types read for the text: content (strings), storylines, sections, structures, document data,
# metadata and book metadata. Others (images, fonts, styles, navigation, positions) are skipped
_CONTENT, _STORYLINE, _SECTION, _STRUCTURE = '$145', '$259', '$260', '$608'
_DOCUMENT_DATA, _METADATA, _BOOK_METADATA = '$538', '$258', '$490'
_TEXT_FRAGMENT_TYPES = {_CONTENT, _STORYLINE, _SECTION, _STRUCTURE, _DOCUMENT_DATA, _METADATA, _BOOK_METADATA}
# Content item types
_LIST_ITEM, _TABLE_ROW = '$277', '$279'


class KfxFormatError(ValueError):
    pass


class KfxProtectedError(Exception):
    pass


class IonSymbol(str):
    """Symbol value (fragment names, enumerations), told apart from string values (text)."""


_PADDING = object()


class IonReader:
    """
    Reader of Ion 1.0 binary values. Symbols resolve to their text through the given symbol list
    (index = symbol id); annotations are dropped.
    """

    def __init__(self, data: bytes, symbols: list[str]):
        self._data = data
        self._symbols = symbols

    def symbol(self, sid: int) -> str:
        return self._symbols[sid] if sid < len(self._symbols) and self._symbols[sid] else f'${sid}'

    def values(self) -> list[Any]:
        values, position = [], 0
        while position < len(self._data):
            if self._data.startswith(ION_VERSION_MARKER, position):
                position += len(ION_VERSION_MARKER)
                continue
            value, position = self._value(position, len(self._data))
            if value is not _PADDING:
                values.append(value)
        return values

    def single(self) -> Any:
        values = self.values()
        if len(values) != 1:
            raise KfxFormatError(f"Expected one Ion value, found {len(values)}")
        return values[0]

    def _varuint(self, position: int, end: int) -> tuple[int, int]:
        result = 0
        while True:
            if position >= end:
                raise KfxFormatError("Truncated Ion VarUInt")
            byte = self._data[position]
            position += 1
            result = (result << 7) | (byte & 0x7F)
            if byte & 0x80:
                return result, position

    def _value(self, position: int, end: int) -> tuple[Any, int]:
        data = self._data
        if position >= end:
            raise KfxFormatError("Truncated Ion value")
        descriptor = data[position]
        position += 1
        kind, length = descriptor >> 4, descriptor & 0x0F
        if kind == 1:  # bool: the value is in the length nibble
            return (None if length == 15 else bool(length)), position
        if length == 15:
            return None, position  # null and typed nulls
        if length == 14 or (kind == 13 and length == 1):  # long value / sorted struct
            length, position = self._varuint(position, end)
        start, stop = position, position + length
        if stop > end:
            raise KfxFormatError("Ion value exceeds its container")
        body = data[start:stop]

        if kind == 0:
            return _PADDING, stop  # NOP padding
        if kind == 2:
            return int.from_bytes(body, 'big'), stop
        if kind == 3:
            return -int.from_bytes(body, 'big'), stop
        if kind == 4:
            if length == 0:
                return 0.0, stop
            if length in (4, 8):
                return struct.unpack('>f' if length == 4 else '>d', body)[0], stop
            raise KfxFormatError("Invalid Ion float")
        if kind == 5:
            return self._decimal(start, stop), stop
        if kind == 6:
            return body, stop  # timestamps are not needed for the text
        if kind == 7:
            return IonSymbol(self.symbol(int.from_bytes(body, 'big'))), stop
        if kind == 8:
            return body.decode('utf-8', errors='replace'), stop
        if kind in (9, 10):
            return body, stop
        if kind in (11, 12):
            items = []
            while position < stop:
                item, position = self._value(position, stop)
                if item is not _PADDING:
                    items.append(item)
            return items, stop
        if kind == 13:
            fields: dict[str, Any] = {}
            while position < stop:
                sid, position = self._varuint(position, stop)
                item, position = self._value(position, stop)
                if item is not _PADDING:
                    fields.setdefault(self.symbol(sid), item)
            return fields, stop
        if kind == 14:
            annotations_length, position = self._varuint(position, stop)
            position += annotations_length
            if position >= stop:
                raise KfxFormatError("Ion annotation without value")
            value, position = self._value(position, stop)
            return value, stop
        raise KfxFormatError(f"Invalid Ion type descriptor 0x{descriptor:02x}")

    def _decimal(self, start: int, stop: int) -> float:
        if start == stop:
            return 0.0
        exponent, position = 0, start
        while True:  # VarInt: sign in the first byte
            byte = self._data[position]
            if position == start:
                negative = bool(byte & 0x40)
                exponent = byte & 0x3F
            else:
                exponent = (exponent << 7) | (byte & 0x7F)
            position += 1
            if byte & 0x80 or position >= stop:
                break
        exponent = -exponent if negative else exponent
        magnitude = self._data[position:stop]
        coefficient = int.from_bytes(magnitude, 'big') if magnitude else 0
        if magnitude and magnitude[0] & 0x80:
            coefficient = -(coefficient & ~(0x80 << (8 * (len(magnitude) - 1))))
        return coefficient * 10.0 ** exponent


def _system_reader(data: bytes) -> IonReader:
    return IonReader(data, list(_SYSTEM_SYMBOLS))


class KfxBook:
    """Fragments of the containers of a book, by type and name."""

    def __init__(self):
        self.fragments: dict[str, dict[str, Any]] = {kind: {} for kind in _TEXT_FRAGMENT_TYPES}

    def add_container(self, data: bytes) -> None:
        if len(data) < 18:
            raise KfxFormatError("Container too short")
        signature, _, header_length, info_offset, info_length = struct.unpack_from('<4sHIII', data, 0)
        if signature != CONTAINER_SIGNATURE:
            raise KfxFormatError("Invalid container signature")
        info = _system_reader(data[info_offset:info_offset + info_length]).single()
        if not isinstance(info, dict):
            raise KfxFormatError("Invalid container info")
        if info.get('$411'):  # DRM scheme
            raise KfxProtectedError()
        if info.get('$410'):
            raise KfxFormatError(f"Unsupported container compression {info.get('$410')}")

        symbols = list(_SYSTEM_SYMBOLS)
        symbols_offset, symbols_length = info.get('$415'), info.get('$416', 0)
        if symbols_length:
            symbols = self._symbol_table(data[symbols_offset:symbols_offset + symbols_length])
        reader = IonReader(b'', symbols)

        table_offset, table_length = info.get('$413'), info.get('$414', 0)
        if not table_length:
            return
        for position in range(table_offset, table_offset + table_length - 23, 24):
            id_number, type_number, offset, length = struct.unpack_from('<IIQQ', data, position)
            kind = reader.symbol(type_number)
            if kind not in _TEXT_FRAGMENT_TYPES:
                continue
            start = header_length + offset
            if start + length > len(data):
                raise KfxFormatError("Entity exceeds the container")
            name = reader.symbol(id_number)
            self.fragments[kind].setdefault(kind if name == _SINGLETON_ID else name,
                                            self._entity(data[start:start + length], symbols))

    @staticmethod
    def _symbol_table(data: bytes) -> list[str]:
        table = _system_reader(data).single()
        if not isinstance(table, dict):
            raise KfxFormatError("Invalid symbol table")
        imports = table.get('imports') or []
        # Kindle books count the system symbols in the max_id of an import
        shared = sum(max(0, int(entry.get('max_id') or 0) - len(_SYSTEM_SYMBOLS) + 1)
                     for entry in imports if isinstance(entry, dict))
        symbols = list(_SYSTEM_SYMBOLS) + [''] * shared  # shared symbols resolve to "$N"
        symbols += [str(symbol) if isinstance(symbol, str) else '' for symbol in table.get('symbols') or []]
        return symbols

    @staticmethod
    def _entity(data: bytes, symbols: list[str]) -> Any:
        if len(data) < 10 or data[:4] != ENTITY_SIGNATURE:
            raise KfxFormatError("Invalid entity signature")
        header_length = struct.unpack_from('<I', data, 6)[0]
        info = _system_reader(data[10:header_length]).single() if header_length > 10 else {}
        if isinstance(info, dict) and info.get('$411'):
            raise KfxProtectedError()
        return IonReader(data[header_length:], symbols).single()

    # ===== Text =====

    def title(self) -> str:
        book_metadata = self.fragments[_BOOK_METADATA].get(_BOOK_METADATA)
        if isinstance(book_metadata, dict):
            for category in book_metadata.get('$491') or []:
                if isinstance(category, dict) and category.get('$495') == 'kindle_title_metadata':
                    for entry in category.get('$258') or []:
                        if isinstance(entry, dict) and entry.get('$492') == 'title' and isinstance(entry.get('$307'), str):
                            return ' '.join(entry['$307'].split())
        metadata = self.fragments[_METADATA].get(_METADATA)
        if isinstance(metadata, dict) and isinstance(metadata.get('$153'), str):
            return ' '.join(metadata['$153'].split())
        return ''

    def paragraphs(self) -> list[str]:
        paragraphs: list[str] = []
        visited: set = set()
        for story in self._story_names():
            self._story(story, paragraphs, visited)
        if not paragraphs:  # no usable structure: the text strings in fragment order
            for content in self.fragments[_CONTENT].values():
                for text in content.get('$146', []) if isinstance(content, dict) else []:
                    self._add(paragraphs, self._clean(text) if isinstance(text, str) else '')
        return paragraphs

    def _story_names(self) -> list[str]:
        sections: list[str] = []
        for fragment in (self.fragments[_DOCUMENT_DATA].get(_DOCUMENT_DATA), self.fragments[_METADATA].get(_METADATA)):
            orders = fragment.get('$169') if isinstance(fragment, dict) else None
            for order in orders if isinstance(orders, list) else []:
                for name in order.get('$170', []) if isinstance(order, dict) else []:
                    if name not in sections:
                        sections.append(name)
            if sections:
                break
        stories: list[str] = []
        for name in sections or list(self.fragments[_SECTION]):
            self._collect_stories(self.fragments[_SECTION].get(name), stories, 0)
        return stories or list(self.fragments[_STORYLINE])

    def _collect_stories(self, value: Any, stories: list[str], depth: int) -> None:
        if depth > 64:
            return
        if isinstance(value, IonSymbol) and value in self.fragments[_STRUCTURE]:
            value = self.fragments[_STRUCTURE][value]  # page template stored as a fragment
        if isinstance(value, dict):
            for key, item in value.items():
                if key == '$176':
                    if isinstance(item, str) and item not in stories:
                        stories.append(item)
                else:
                    self._collect_stories(item, stories, depth + 1)
        elif isinstance(value, list):
            for item in value:
                self._collect_stories(item, stories, depth + 1)

    def _story(self, name: str, paragraphs: list[str], visited: set) -> None:
        if name in visited:
            return
        visited.add(name)
        story = self.fragments[_STORYLINE].get(name)
        if isinstance(story, dict):
            for item in story.get('$146') or []:
                self._item(item, paragraphs, visited, 0)

    def _item(self, item: Any, paragraphs: list[str], visited: set, depth: int) -> None:
        if depth > 64:
            raise KfxFormatError("Content nested too deeply")
        if isinstance(item, IonSymbol):
            item = self.fragments[_STRUCTURE].get(item)
        if not isinstance(item, dict):
            return
        kind = item.get('$159')
        if '$145' in item:
            text = self._text(item['$145'])
            self._add(paragraphs, '• ' + text if text and kind == _LIST_ITEM else text)
        elif isinstance(item.get('$146'), list):
            children: list[str] = []
            if kind == _TABLE_ROW:  # cells on one line
                for cell in item['$146']:
                    cell_paragraphs: list[str] = []
                    self._item(cell, cell_paragraphs, visited, depth + 1)
                    children.append(' '.join(cell_paragraphs))
                self._add(paragraphs, '   '.join(cell for cell in children if cell))
                return
            for child in item['$146']:
                self._item(child, children, visited, depth + 1)
            if kind == _LIST_ITEM and children and not children[0].startswith('• '):
                children[0] = '• ' + children[0]
            paragraphs.extend(children)
        elif isinstance(item.get('$176'), str):  # embedded storyline (sidebar, table cell, footnote)
            self._story(item['$176'], paragraphs, visited)

    def _text(self, reference: Any) -> str:
        if isinstance(reference, dict):
            content = self.fragments[_CONTENT].get(reference.get('name'))
            texts = content.get('$146') if isinstance(content, dict) else None
            index = reference.get('$403')
            if not isinstance(texts, list) or not isinstance(index, int) or not 0 <= index < len(texts):
                return ''
            reference = texts[index]
        return self._clean(reference) if isinstance(reference, str) else ''

    @staticmethod
    def _clean(text: str) -> str:
        lines = (' '.join(line.split()) for line in text.replace('\r\n', '\n').replace(' ', '\n').split('\n'))
        return '\n'.join(line for line in lines if line)

    @staticmethod
    def _add(paragraphs: list[str], text: str) -> None:
        if text:
            paragraphs.append(text)


class KfxDocumentParser(IDocumentParser):
    """
    Parser for Kindle KFX books (.kfx containers, .kfx-zip packages of the containers of a book):
    the text of the storylines in reading order, read from the Ion fragments.
    DRM-protected books (DRMION) cannot be read.
    """

    @property
    def format(self) -> str:
        return 'kfx'

    @property
    def extensions(self) -> tuple[str, ...]:
        return ('.kfx', '.kfx-zip')

    def parse(self, file_path: str) -> ParsedDocument:
        try:
            if os.path.getsize(file_path) > MAX_FILE_SIZE:
                raise KfxFormatError("File too large")
            with open(file_path, 'rb') as stream:
                data = stream.read()
            book = KfxBook()
            for container in self._containers(data):
                book.add_container(container)
            paragraphs, title = book.paragraphs(), book.title()
        except KfxProtectedError as e:
            raise LocalizedError('error_document_protected') from e
        except (OSError, KfxFormatError, zipfile.BadZipFile, struct.error, IndexError, KeyError, TypeError,
                RecursionError) as e:
            logger.warning(f"{file_path}: {e}")
            raise LocalizedError('error_document_unreadable') from e

        content = '\n\n'.join(paragraphs).strip()
        if not content:
            raise LocalizedError('error_document_no_text')
        return ParsedDocument(
            content=content,
            format=self.format,
            suggested_title=title or self._name(file_path),
        )

    @staticmethod
    def _name(file_path: str) -> str:
        name = os.path.basename(file_path)
        for extension in ('.kfx-zip', '.kfx'):
            if name.lower().endswith(extension):
                return name[:-len(extension)]
        return os.path.splitext(name)[0]

    @staticmethod
    def _containers(data: bytes) -> list[bytes]:
        if data.startswith(DRMION_SIGNATURE):
            raise KfxProtectedError()
        if data.startswith(CONTAINER_SIGNATURE):
            return [data]
        if not data.startswith(ZIP_SIGNATURE):
            raise KfxFormatError("Not a KFX container")
        containers: list[bytes] = []
        protected = False
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            for info in package.infolist():
                if info.is_dir() or info.file_size < 18:
                    continue
                if info.file_size > MAX_ENTRY_SIZE:
                    raise KfxFormatError(f"Entry too large: {info.filename}")
                with package.open(info) as member:
                    head = member.read(len(DRMION_SIGNATURE))
                if head.startswith(CONTAINER_SIGNATURE):
                    containers.append(package.read(info))
                elif head.startswith(DRMION_SIGNATURE):
                    protected = True
        if protected:
            raise KfxProtectedError()
        if not containers:
            raise KfxFormatError("No KFX containers in the package")
        return containers

