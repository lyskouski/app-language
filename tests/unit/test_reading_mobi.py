# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for reading Mobipocket / Kindle books (PalmDOC and HUFF/CDIC compression)."""

import random
import struct

import pytest

from domain.errors import LocalizedError
from infrastructure.di.container import DependencyContainer
from infrastructure.documents.mobi_parser import (
    HuffCdicReader,
    MobiDocumentParser,
    MobiFormatError,
    palmdoc_decompress,
)

# ===== PalmDOC test encoder =====


def _is_literal(byte):
    return byte == 0 or 9 <= byte <= 0x7F


def palmdoc_compress(data: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(data):
        best_length, best_distance = 0, 0
        for distance in range(1, min(i, 2047) + 1):
            length = 0  # copies may overlap the bytes they produce
            while length < 10 and i + length < len(data) and data[i + length - distance] == data[i + length]:
                length += 1
            if length > best_length:
                best_length, best_distance = length, distance
        if best_length >= 3:
            out += struct.pack('>H', 0x8000 | (best_distance << 3) | (best_length - 3))
            i += best_length
        elif data[i] == 0x20 and i + 1 < len(data) and 0x40 <= data[i + 1] <= 0x7F:
            out.append(data[i + 1] ^ 0x80)
            i += 2
        elif _is_literal(data[i]):
            out.append(data[i])
            i += 1
        else:
            end = i
            while end < len(data) and end - i < 8 and not _is_literal(data[end]):
                end += 1
            out.append(end - i)
            out += data[i:end]
            i = end
    return bytes(out)


# ===== HUFF / CDIC test encoder =====
# Phrase r < 128 has the 8-bit code 255 - r; phrase r >= 128 has the 16-bit code 0x807F - r


def huff_record() -> bytes:
    dict1 = [(8 | 0x80 | (0xFF << 8)) if byte >= 0x80 else 1 for byte in range(256)]
    pairs = [0] * 64
    for length in range(1, 16):  # no codes shorter than 16 bits below 0x80000000
        pairs[2 * length - 2] = (1 << length) - 1
    pairs[31] = 0x807F
    return b'HUFF\x00\x00\x00\x18' + struct.pack('>IIII', 24, 24 + 1024, 0, 0) + struct.pack('>256I', *dict1) \
        + struct.pack('>64I', *pairs)


def huff_encode(indices) -> bytes:
    bits = ''.join(format(255 - r, '08b') if r < 128 else format(0x807F - r, '016b') for r in indices)
    bits += '0' * (-len(bits) % 8)
    return bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))


def cdic_records(phrases, bits=8):
    """phrases: (bytes, plain) pairs, split into CDIC records of 2**bits phrases."""
    records = []
    for start in range(0, len(phrases), 1 << bits):
        chunk = phrases[start:start + (1 << bits)]
        offsets, body = [], bytearray()
        for phrase, plain in chunk:
            offsets.append(2 * len(chunk) + len(body))
            body += struct.pack('>H', len(phrase) | (0x8000 if plain else 0)) + phrase
        records.append(b'CDIC\x00\x00\x00\x10' + struct.pack('>II', len(phrases), bits)
                       + struct.pack(f'>{len(chunk)}H', *offsets) + bytes(body))
    return records


def huff_compress(text: bytes, record_size=64):
    """(text records, phrase dictionary): every distinct word / gap is a plain phrase."""
    import re
    tokens = re.findall(rb'\S+|\s+', text)
    vocabulary = sorted(set(tokens))
    index = {token: i for i, token in enumerate(vocabulary)}
    records, current, size = [], [], 0
    for token in tokens:
        current.append(index[token])
        size += len(token)
        if size >= record_size:
            records.append(huff_encode(current))
            current, size = [], 0
    if current:
        records.append(huff_encode(current))
    return records, [(token, True) for token in vocabulary]


# ===== Book builder =====


def palm_database(records, kind=b'BOOKMOBI') -> bytes:
    header = bytearray(b'test-book'.ljust(32, b'\0') + bytes(28))
    header += kind + struct.pack('>II', 0, 0) + struct.pack('>H', len(records))
    offset = len(header) + 8 * len(records) + 2
    for i, record in enumerate(records):
        header += struct.pack('>II', offset, i * 2)
        offset += len(record)
    return bytes(header) + b'\0\0' + b''.join(records)


def mobi_header(text_length, text_records, compression=2, encoding=65001, name=b'Full Name',
                exth_title=None, extra_flags=0, huff=(0, 0), encryption=0) -> bytes:
    header_length = 0xE8
    record = bytearray(16 + header_length)
    struct.pack_into('>HHIHHH', record, 0, compression, 0, text_length, text_records, 4096, encryption)
    record[16:20] = b'MOBI'
    struct.pack_into('>III', record, 20, header_length, 2, encoding)
    struct.pack_into('>II', record, 0x70, *huff)
    struct.pack_into('>H', record, 0xF2, extra_flags)
    if exth_title is not None:
        struct.pack_into('>I', record, 0x80, 0x40)
        entries = struct.pack('>II', 100, 8 + 6) + b'Author' \
            + struct.pack('>II', 503, 8 + len(exth_title)) + exth_title
        record += b'EXTH' + struct.pack('>II', 12 + len(entries), 2) + entries
    struct.pack_into('>II', record, 0x54, len(record), len(name))
    return bytes(record + name + b'\0\0')


def split(data: bytes, size: int):
    return [data[i:i + size] for i in range(0, len(data), size)] or [b'']


BOOK_HTML = (
    '<html><head><guide><reference type="toc" filepos="0"/></guide></head><body>'
    '<h1>Kapitel Eins</h1><p>Die Straße war leer, über den Dächern lag Nebel.</p>'
    '<mbp:pagebreak/><p>Zweiter Absatz mit <b>fettem</b> Wort und&nbsp;mehr.</p>'
    '<ul><li>eins</li><li>zwei</li></ul></body></html>'
)
BOOK_TEXT = [
    "Kapitel Eins", "Die Straße war leer, über den Dächern lag Nebel.",
    "Zweiter Absatz mit fettem Wort und mehr.", "• eins", "• zwei",
]


def write(path, data):
    path.write_bytes(data)
    return str(path)


def paragraphs(document):
    return document.content.split("\n\n")


# ===== Tests =====


class TestPalmDoc:

    @pytest.mark.parametrize("data", [
        b"", b"a", b"aaaaaaaaaaaaaaaaaaaaaaaaa", b"Hello world, hello world, hello world!",
        "Größe über Maß — “quotes” ünd ümlauts".encode("utf-8"), bytes(range(256)) * 3,
        b"\x00\x01\x08\x09 x \x80\x81" * 40,
    ])
    def test_round_trip(self, data):
        assert palmdoc_decompress(palmdoc_compress(data)) == data

    def test_round_trip_random_text(self):
        rng = random.Random(7)
        words = [b"der", b"die", b"das", b"Haus", b"\xc3\xa4rger", b"\n", b"  ", b"Wort", b"\xe2\x80\x94"]
        for _ in range(20):
            data = b" ".join(rng.choice(words) for _ in range(rng.randint(1, 400)))
            assert palmdoc_decompress(palmdoc_compress(data)) == data

    def test_overlapping_copy(self):
        # "ab" then copy 10 bytes from distance 2
        assert palmdoc_decompress(b"ab" + struct.pack('>H', 0x8000 | (2 << 3) | 7)) == b"ab" * 6

    @pytest.mark.parametrize("data", [struct.pack('>H', 0x8000 | (5 << 3)), b"a" + struct.pack('>H', 0x8000)])
    def test_invalid_back_reference(self, data):
        with pytest.raises(MobiFormatError):
            palmdoc_decompress(data)


class TestHuffCdic:

    def test_eight_and_sixteen_bit_codes(self):
        phrases = [(f"p{i};".encode(), True) for i in range(600)]
        reader = HuffCdicReader(huff_record(), cdic_records(phrases))
        indices = [0, 127, 128, 599, 5, 300, 300]
        assert reader.unpack(huff_encode(indices)) == b"".join(phrases[i][0] for i in indices)

    def test_phrases_in_several_cdic_records(self):
        phrases = [(bytes([65 + i % 26]) * (1 + i % 3), True) for i in range(200)]
        records = cdic_records(phrases, bits=6)
        assert len(records) == 4
        reader = HuffCdicReader(huff_record(), records)
        indices = list(range(199, -1, -1))
        assert reader.unpack(huff_encode(indices)) == b"".join(phrases[i][0] for i in indices)

    def test_nested_phrases(self):
        # Phrase 2 is coded with phrases 0 and 1, phrase 3 with phrase 2 twice
        phrases = [(b"Hallo", True), (b" Welt", True), (huff_encode([0, 1]), False), (huff_encode([2, 2]), False)]
        reader = HuffCdicReader(huff_record(), cdic_records(phrases))
        assert reader.unpack(huff_encode([3, 1])) == b"Hallo WeltHallo Welt Welt"
        assert reader.unpack(huff_encode([2])) == b"Hallo Welt"

    def test_self_referencing_phrase(self):
        reader = HuffCdicReader(huff_record(), cdic_records([(huff_encode([0]), False)]))
        with pytest.raises(MobiFormatError):
            reader.unpack(huff_encode([0]))

    def test_unknown_code(self):
        reader = HuffCdicReader(huff_record(), cdic_records([(b"x", True)]))
        with pytest.raises(MobiFormatError):
            reader.unpack(huff_encode([5]))

    def test_invalid_records(self):
        with pytest.raises(MobiFormatError):
            HuffCdicReader(b"HUFX" + huff_record()[4:], [])
        with pytest.raises(MobiFormatError):
            HuffCdicReader(huff_record(), [b"CDIX" + cdic_records([(b"x", True)])[0][4:]])


class TestMobiDocumentParser:

    def test_palmdoc_book_with_exth_title(self, tmp_path):
        raw = BOOK_HTML.encode("utf-8")
        chunks = split(raw, 50)  # records split inside multibyte characters
        records = [mobi_header(len(raw), len(chunks), exth_title="Die Straße".encode("utf-8"))]
        records += [palmdoc_compress(chunk) for chunk in chunks]
        document = MobiDocumentParser().parse(write(tmp_path / "book.mobi", palm_database(records)))
        assert paragraphs(document) == BOOK_TEXT
        assert document.format == "mobi" and document.suggested_title == "Die Straße"

    def test_trailing_entries_are_removed(self, tmp_path):
        raw = BOOK_HTML.encode("utf-8")
        chunks = split(raw, 64)
        # Flags: multibyte overlap (bit 0) and two variable-size entries (bits 1, 2). From the end: the bit 1
        # entry (132 bytes, two-byte size), the bit 2 entry (4 bytes), overlap bytes + their count
        trailer = b"\xc3\x01" + b"IDX\x84" + b"\x00" * 130 + b"\x81\x04"
        records = [mobi_header(len(raw), len(chunks), compression=1, extra_flags=0b111)]
        records += [chunk + trailer for chunk in chunks]
        document = MobiDocumentParser().parse(write(tmp_path / "book.azw3", palm_database(records)))
        assert paragraphs(document) == BOOK_TEXT
        assert document.suggested_title == "Full Name"

    def test_huff_cdic_book_with_trailing_entry(self, tmp_path):
        raw = BOOK_HTML.encode("utf-8")
        text_records, phrases = huff_compress(raw)
        cdics = cdic_records(phrases, bits=4)
        first = 1 + len(text_records)
        records = [mobi_header(len(raw), len(text_records), compression=17480, extra_flags=0b10,
                               huff=(first, 1 + len(cdics)))]
        records += [record + b"\xffT" + bytes([0x83]) for record in text_records]
        records += [huff_record()] + cdics
        document = MobiDocumentParser().parse(write(tmp_path / "kindle.azw", palm_database(records)))
        assert paragraphs(document) == BOOK_TEXT

    def test_cp1252_book_truncated_to_text_length(self, tmp_path):
        raw = "<p>Café – crème</p>".encode("cp1252")
        records = [mobi_header(len(raw), 1, compression=1, encoding=1252, name="Libro Señor".encode("cp1252")),
                   raw + b"<p>after text_length</p>"]
        document = MobiDocumentParser().parse(write(tmp_path / "libro.prc", palm_database(records)))
        assert document.content == "Café – crème"
        assert document.suggested_title == "Libro Señor"

    def test_palmdoc_text_document(self, tmp_path):
        raw = b"First line\nof a paragraph.\n\nSecond   paragraph.\r\n\r\nThird."
        header = struct.pack('>HHIHHH', 2, 0, len(raw), 1, 4096, 0) + bytes(2)
        data = palm_database([header, palmdoc_compress(raw)], kind=b'TEXtREAd')
        document = MobiDocumentParser().parse(write(tmp_path / "Notes.prc", data))
        assert paragraphs(document) == ["First line of a paragraph.", "Second paragraph.", "Third."]
        assert document.suggested_title == "Notes"

    def test_encrypted_book(self, tmp_path):
        records = [mobi_header(10, 1, encryption=2), b"0123456789"]
        with pytest.raises(LocalizedError) as error:
            MobiDocumentParser().parse(write(tmp_path / "drm.azw", palm_database(records)))
        assert error.value.key == "error_document_protected"

    def test_book_without_text(self, tmp_path):
        raw = b"<html><body><img recindex='1'/></body></html>"
        records = [mobi_header(len(raw), 1, compression=1), raw]
        with pytest.raises(LocalizedError) as error:
            MobiDocumentParser().parse(write(tmp_path / "images.mobi", palm_database(records)))
        assert error.value.key == "error_document_no_text"

    @pytest.mark.parametrize("data", [
        b"",
        b"x" * 100,
        palm_database([b"rec"], kind=b'BOOKPDF!'),
        palm_database([]),
        palm_database([mobi_header(4, 1, compression=99), b"text"]),
        palm_database([mobi_header(4, 1), struct.pack('>H', 0x8000 | (9 << 3))]),
        palm_database([mobi_header(4, 1, compression=17480, huff=(5, 2)), b"text"]),
        palm_database([b"short"]),
    ])
    def test_unreadable(self, tmp_path, data):
        with pytest.raises(LocalizedError) as error:
            MobiDocumentParser().parse(write(tmp_path / "broken.mobi", data))
        assert error.value.key == "error_document_unreadable"

    def test_invalid_record_offsets(self, tmp_path):
        data = bytearray(palm_database([mobi_header(4, 1, compression=1), b"text"]))
        struct.pack_into('>I', data, 78 + 8, len(data) + 10)
        with pytest.raises(LocalizedError) as error:
            MobiDocumentParser().parse(write(tmp_path / "broken.mobi", bytes(data)))
        assert error.value.key == "error_document_unreadable"

    def test_registered_in_container(self, tmp_path):
        registry = DependencyContainer(str(tmp_path)).document_parser_registry()
        for pattern in ("*.mobi", "*.prc", "*.azw", "*.azw3"):
            assert pattern in registry.file_patterns()
        assert "MOBI" in registry.format_names()
