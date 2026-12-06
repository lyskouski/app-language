# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for reading binary Word (.doc) documents and the OLE compound file reader."""

import struct
import zipfile

import pytest

from domain.errors import LocalizedError
from infrastructure.di.container import DependencyContainer
from infrastructure.documents.doc_parser import DocDocumentParser
from infrastructure.documents.ole_file import OleFile, OleFileError

FREE, END, FAT_SECTOR, NO_STREAM = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD, 0xFFFFFFFF


# ===== Test file builders =====

def make_ole(streams):
    """Version 3 compound file; streams under 4096 bytes go to the mini stream."""
    sectors, fat = [], []

    def allocate(data):
        count = (len(data) + 511) // 512
        if count == 0:
            return END
        start = len(sectors)
        for index in range(count):
            sectors.append(data[index * 512:(index + 1) * 512].ljust(512, b'\0'))
            fat.append(start + index + 1 if index < count - 1 else END)
        return start

    mini_stream, mini_fat, placed = b'', [], []
    for name, data in streams.items():
        if len(data) < 4096:
            count = (len(data) + 63) // 64
            first = len(mini_fat)
            start = first if count else END
            mini_fat.extend([first + i + 1 if i < count - 1 else END for i in range(count)])
            mini_stream += data.ljust(count * 64, b'\0')
            placed.append((name, start, len(data)))
        else:
            placed.append((name, allocate(data), len(data)))
    mini_stream_start = allocate(mini_stream)
    mini_fat_data = struct.pack(f'<{len(mini_fat)}I', *mini_fat)
    mini_fat_data += struct.pack('<I', FREE) * ((-len(mini_fat)) % 128)
    mini_fat_start = allocate(mini_fat_data) if mini_fat else END

    def entry(name, kind, start, size, right=NO_STREAM, child=NO_STREAM):
        encoded = (name + '\0').encode('utf-16-le')
        return (encoded.ljust(64, b'\0') + struct.pack('<HBBIII', len(encoded), kind, 1, NO_STREAM, right, child)
                + b'\0' * 36 + struct.pack('<IQ', start, size))

    directory = entry('Root Entry', 5, mini_stream_start, len(mini_stream), child=1 if placed else NO_STREAM)
    for index, (name, start, size) in enumerate(placed):
        right = index + 2 if index + 1 < len(placed) else NO_STREAM
        directory += entry(name, 2, start, size, right=right)
    directory += entry('', 0, 0, 0) * ((-len(directory) // 128) % 4)
    directory_start = allocate(directory)

    fat_count = 1
    while len(fat) + fat_count > fat_count * 128:
        fat_count += 1
    fat_start = len(sectors)
    fat.extend([FAT_SECTOR] * fat_count)
    fat_data = struct.pack(f'<{len(fat)}I', *fat) + struct.pack('<I', FREE) * (fat_count * 128 - len(fat))
    sectors.extend(fat_data[i * 512:(i + 1) * 512] for i in range(fat_count))
    difat = list(range(fat_start, fat_start + fat_count)) + [FREE] * (109 - fat_count)
    header = (b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'\0' * 16
              + struct.pack('<HHHHH6xIIIIIIIII', 0x3E, 3, 0xFFFE, 9, 6, 0, fat_count, directory_start, 0, 4096,
                            mini_fat_start, (len(mini_fat_data) // 512) if mini_fat else 0, END, 0)
              + struct.pack('<109I', *difat))
    return header + b''.join(sectors)


def summary_information(title, codepage=1252):
    encoded = title.encode('cp1252' if codepage == 1252 else f'cp{codepage}') + b'\0'
    codepage_property = struct.pack('<HHhH', 0x02, 0, codepage, 0)
    title_property = struct.pack('<HHI', 0x1E, 0, len(encoded)) + encoded.ljust((len(encoded) + 3) // 4 * 4, b'\0')
    body_offset = 8 + 2 * 8
    section = (struct.pack('<II', body_offset + len(codepage_property) + len(title_property), 2)
               + struct.pack('<IIII', 1, body_offset, 2, body_offset + len(codepage_property))
               + codepage_property + title_property)
    fmtid = bytes.fromhex('e0859ff2f94f6810ab9108002b27b3d9')
    return struct.pack('<HHI16sI', 0xFFFE, 0, 0x20006, b'\0' * 16, 1) + fmtid + struct.pack('<I', 48) + section


PLAIN = None
LIST = bytes.fromhex('0dc603000000') + bytes.fromhex('0b460100')  # variable-size sprm, then sprmPIlfo = 1
CELL = bytes.fromhex('162401')                                                  # sprmPFInTable
ROW_END = bytes.fromhex('162401') + bytes.fromhex('172401')                                   # + sprmPFTtp


def fkp_page(runs):
    """One PAPX FKP: runs = [(fc start, fc end, grpprl or None)], contiguous."""
    page = bytearray(512)
    page[511] = len(runs)
    positions = [run[0] for run in runs] + [runs[-1][1]]
    struct.pack_into(f'<{len(positions)}I', page, 0, *positions)
    top = 510
    for index, (_, _, grpprl) in enumerate(runs):
        offset = 0
        if grpprl is not None:
            data = b'\0\0' + grpprl  # istd + sprms
            record = (bytes([0, len(data) // 2]) + data) if len(data) % 2 == 0 else (bytes([(len(data) + 1) // 2]) + data)
            top = (top - len(record)) & ~1
            page[top:top + len(record)] = record
            offset = top // 2
        page[(len(runs) + 1) * 4 + index * 13] = offset
    return bytes(page)


def make_word97(pieces, text_length, title=None, codepage=1252, flags=0x0200, extra_streams=None):
    """pieces = [(text, compressed, [grpprl per paragraph mark])]: paragraphs never cross pieces."""
    document = bytearray(1024)
    clx_positions, clx_descriptors, pages, cp = [], [], [], 0
    for text, compressed, paragraph_properties in pieces:
        offset = (len(document) + 511) // 512 * 512
        document.extend(b'\0' * (offset - len(document)))
        width = 1 if compressed else 2
        document.extend(text.encode('cp1252') if compressed else text.encode('utf-16-le', 'surrogatepass'))
        clx_positions.append(cp)
        clx_descriptors.append(struct.pack('<HIH', 0, (offset * 2) | 0x40000000 if compressed else offset, 0))
        runs, start, marks = [], offset, iter(paragraph_properties)
        for index, char in enumerate(text):
            if char in '\r\x07' and paragraph_properties:
                end = offset + (index + 1) * width
                runs.append((start, end, next(marks)))
                start = end
        if runs:
            pages.append(fkp_page(runs))
        cp += len(text.encode('utf-16-le', 'surrogatepass')) // 2 if not compressed else len(text)
    clx_positions.append(cp)
    page_numbers = []
    for page in pages:
        document.extend(b'\0' * ((-len(document)) % 512))
        page_numbers.append(len(document) // 512)
        document.extend(page)

    plc = struct.pack(f'<{len(clx_positions)}I', *clx_positions) + b''.join(clx_descriptors)
    clx = b'\x01\x02\x00\xaa\xbb' + b'\x02' + struct.pack('<I', len(plc)) + plc
    bin_table = struct.pack(f'<{len(page_numbers) + 1}I', *([0] * (len(page_numbers) + 1)))
    bin_table += struct.pack(f'<{len(page_numbers)}I', *page_numbers)
    table = b'\0' * 16 + clx + bin_table

    struct.pack_into('<HHHHHH', document, 0, 0xA5EC, 0xC1, 0, 0x0409, 0, flags)
    struct.pack_into('<H', document, 32, 14)
    struct.pack_into('<H', document, 62, 22)
    struct.pack_into('<I', document, 64 + 12, text_length)
    struct.pack_into('<H', document, 152, 93)
    struct.pack_into('<II', document, 154 + 13 * 8, 16 + len(clx), len(bin_table))
    struct.pack_into('<II', document, 154 + 33 * 8, 16, len(clx))

    streams = {'WordDocument': bytes(document), '1Table' if flags & 0x0200 else '0Table': table}
    if title is not None:
        streams['\x05SummaryInformation'] = summary_information(title, codepage)
    streams.update(extra_streams or {})
    return make_ole(streams)


MAIN = (
    "Der Proce\xdf\r"
    "Jemand mu\xdfte Josef K. verleumdet haben,\tdenn \x13 HYPERLINK \"https://example.com\" \x14er etwas "
    "B\xf6ses\x15\x0bgetan h\xe4tte.\x02\r"
    "erster Punkt\r"
    "zweiter Punkt\r"
    "Wort\x07Bedeutung\x07\x07"
    "Gericht\rvor\x07court\x07\x07"
)
MAIN_PROPERTIES = [PLAIN, PLAIN, LIST, LIST, CELL, CELL, ROW_END, CELL, CELL, CELL, ROW_END]
SECOND = (
    "Привет \U0001F600\x01\x08 \x13 PAGE \x15\x1f\r"
    "\x13 IF \x13 PAGE \x14 1\x15 = 1 \x14Ergebnis\x15 — nicht\x1etrennbar\x0c"
    "Seite zwei\r"
    "Fu\xdfnote\r"  # footnote story: after ccpText
)
SECOND_PROPERTIES = [PLAIN, PLAIN, PLAIN]

EXPECTED = [
    "Der Proceß",
    "Jemand mußte Josef K. verleumdet haben, denn er etwas Böses\ngetan hätte.[1]",
    "• erster Punkt",
    "• zweiter Punkt",
    "Wort   Bedeutung",
    "Gericht vor   court",
    "Привет \U0001F600",
    "Ergebnis — nicht-trennbar",
    "Seite zwei",
]


def main_text_length():
    return len(MAIN) + len(SECOND.encode('utf-16-le', 'surrogatepass')) // 2 - len("Fu\xdfnote\r")


def write(path, data):
    path.write_bytes(data)
    return path


def standard_doc(path, **kwargs):
    kwargs.setdefault('title', 'Der Proze\xdf')
    return write(path, make_word97([(MAIN, True, MAIN_PROPERTIES), (SECOND, False, SECOND_PROPERTIES)],
                                   main_text_length(), **kwargs))


# ===== Tests =====

class TestOleFile:
    def test_reads_regular_and_mini_streams(self):
        big, small = bytes(range(256)) * 40, b'tiny stream'
        ole = OleFile(make_ole({'Big': big, 'Small': small, 'Empty': b''}))
        assert sorted(ole.names()) == ['Big', 'Empty', 'Small']
        assert ole.read('Big') == big and ole.read('Small') == small and ole.read('Empty') == b''
        assert not ole.exists('Missing')

    def test_rejects_broken_files(self):
        with pytest.raises(OleFileError):
            OleFile(b'not an ole file' * 50)
        data = bytearray(make_ole({'Big': b'x' * 5000}))
        struct.pack_into('<I', data, 0x4C, 999)  # FAT sector out of range
        with pytest.raises(OleFileError):
            OleFile(bytes(data))


class TestDocParser:
    def test_reads_document_body(self, tmp_path):
        document = DocDocumentParser().parse(str(standard_doc(tmp_path / "process.doc")))
        assert document.format == "doc"
        assert document.suggested_title == "Der Prozeß"
        assert document.content.split("\n\n") == EXPECTED

    def test_table_stream_zero(self, tmp_path):
        document = DocDocumentParser().parse(str(standard_doc(tmp_path / "zero.doc", flags=0)))
        assert document.content.split("\n\n") == EXPECTED

    def test_title_in_document_code_page(self, tmp_path):
        path = standard_doc(tmp_path / "ru.doc", title="Процесс", codepage=1251)
        assert DocDocumentParser().parse(str(path)).suggested_title == "Процесс"

    @pytest.mark.parametrize("title", [None, "", "Microsoft Word - Entwurf.doc", "kapitel1.doc"])
    def test_title_placeholders_fall_back_to_file_name(self, tmp_path, title):
        path = standard_doc(tmp_path / "Kafka.doc", title=title)
        assert DocDocumentParser().parse(str(path)).suggested_title == "Kafka"

    def test_without_paragraph_properties_cells_are_guessed(self, tmp_path):
        data = make_word97([("Wort\x07Bedeutung\x07\x07Gericht\x07court\x07\x07", True, [])], 38)
        content = DocDocumentParser().parse(str(write(tmp_path / "t.doc", data))).content
        assert content == "Wort   Bedeutung\n\nGericht   court"

    def test_word95_document(self, tmp_path):
        document = bytearray(0x300)
        text = "Der Prozess\rПривет \x13 PAGE \x14Welt\x15\r".encode('cp1251')
        struct.pack_into('<HH', document, 0, 0xA5DC, 0x65)
        struct.pack_into('<II', document, 0x18, 0x300, 0x300 + len(text))
        struct.pack_into('<I', document, 0x34, len(text))
        document.extend(text)
        data = make_ole({'WordDocument': bytes(document), '\x05SummaryInformation': summary_information('', 1251)})
        content = DocDocumentParser().parse(str(write(tmp_path / "w95.doc", data))).content
        assert content == "Der Prozess\n\nПривет Welt"

    @pytest.mark.parametrize("kind", ["flag", "package"])
    def test_password_protected(self, tmp_path, kind):
        if kind == "flag":
            path = standard_doc(tmp_path / "secret.doc", flags=0x0300)
        else:
            path = write(tmp_path / "secret.doc", make_ole({'EncryptionInfo': b'\0' * 64, 'EncryptedPackage': b'\0' * 64}))
        with pytest.raises(LocalizedError) as error:
            DocDocumentParser().parse(str(path))
        assert error.value.key == "error_document_protected"

    def test_rtf_saved_as_doc(self, tmp_path):
        path = write(tmp_path / "letter.doc", br"{\rtf1\ansi Brief\par Gru\'df}")
        document = DocDocumentParser().parse(str(path))
        assert document.content == "Brief\n\nGruß"

    def test_docx_saved_as_doc(self, tmp_path):
        path = tmp_path / "renamed.doc"
        with zipfile.ZipFile(path, "w") as package:
            package.writestr("word/document.xml",
                             '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                             '<w:body><w:p><w:r><w:t>Hallo</w:t></w:r></w:p></w:body></w:document>')
        assert DocDocumentParser().parse(str(path)).content == "Hallo"

    @pytest.mark.parametrize("kind", ["text", "ole_without_word", "short_fib", "excel"])
    def test_unreadable(self, tmp_path, kind):
        if kind == "text":
            data = b"plain text, not a document"
        elif kind == "ole_without_word":
            data = make_ole({'Something': b'x'})
        elif kind == "excel":
            data = make_ole({'Workbook': b'\x09\x08' + b'\0' * 5000})
        else:
            data = make_ole({'WordDocument': b'\xec\xa5\xc1\x00' + b'\0' * 40})
        with pytest.raises(LocalizedError) as error:
            DocDocumentParser().parse(str(write(tmp_path / "broken.doc", data)))
        assert error.value.key == "error_document_unreadable"

    def test_document_without_text(self, tmp_path):
        data = make_word97([("\r\x01\r\x13 PAGE \x15\r", True, [PLAIN, PLAIN, PLAIN])], 13)
        with pytest.raises(LocalizedError) as error:
            DocDocumentParser().parse(str(write(tmp_path / "empty.doc", data)))
        assert error.value.key == "error_document_no_text"

    def test_registered_in_container(self, tmp_path):
        registry = DependencyContainer(str(tmp_path)).document_parser_registry()
        assert "*.doc" in registry.file_patterns()
        assert "DOC" in registry.format_names()
        assert registry.is_supported("report.DOC") and registry.is_supported("report.docx")
