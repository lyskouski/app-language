# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for reading DjVu documents and the BZZ/ZP decoder."""

import random
import struct

import pytest

from domain.errors import LocalizedError
from infrastructure.di.container import DependencyContainer
from infrastructure.documents.bzz import _DN, _M, _P, _UP, BzzError, bzz_decompress
from infrastructure.documents.djvu_parser import DjvuDocumentParser

# ===== ZP / BZZ test encoder (mirror of the decoder's model) =====


class ZpEncoder:
    def __init__(self):
        self.out = bytearray()
        self._a, self._scount, self._byte, self._delay = 0, 0, 0, 25
        self._subend, self._buffer, self._nrun = 0, 0xFFFFFF, 0

    def _outbit(self, bit):
        if self._delay > 0:
            if self._delay < 0xFF:
                self._delay -= 1
            return
        self._byte = (self._byte << 1) | bit
        self._scount += 1
        if self._scount == 8:
            self.out.append(self._byte & 0xFF)
            self._scount, self._byte = 0, 0

    def _zemit(self, bit):
        self._buffer = ((self._buffer << 1) + bit) & 0xFFFFFFFF
        bit = self._buffer >> 24
        self._buffer &= 0xFFFFFF
        if bit == 1:
            self._outbit(1)
            for _ in range(self._nrun):
                self._outbit(0)
            self._nrun = 0
        elif bit == 0xFF:
            self._outbit(0)
            for _ in range(self._nrun):
                self._outbit(1)
            self._nrun = 0
        elif bit == 0:
            self._nrun += 1
        else:
            raise AssertionError(bit)

    def _export(self):
        self._zemit(1 - (self._subend >> 15))
        self._subend = (self._subend << 1) & 0xFFFF
        self._a = (self._a << 1) & 0xFFFF

    def _mps(self, z):
        self._a = z
        if self._a >= 0x8000:
            self._export()

    def _lps(self, z):
        z = 0x10000 - z
        self._subend += z
        self._a += z
        while self._a >= 0x8000:
            self._export()

    def encode(self, bit, contexts, index):
        state = contexts[index]
        z = self._a + _P[state]
        if bit != (state & 1):
            d = 0x6000 + ((z + self._a) >> 2)
            contexts[index] = _DN[state]
            self._lps(min(z, d))
        elif z >= 0x8000:
            d = 0x6000 + ((z + self._a) >> 2)
            if self._a >= _M[state]:
                contexts[index] = _UP[state]
            self._mps(min(z, d))
        else:
            self._a = z

    def encode_raw(self, bit):
        z = 0x8000 + (self._a >> 1)
        if bit:
            self._lps(z)
        else:
            self._mps(z)

    def flush(self):
        if self._subend > 0x8000:
            self._subend = 0x10000
        elif self._subend > 0:
            self._subend = 0x8000
        while self._buffer != 0xFFFFFF or self._subend:
            self._zemit(1 - (self._subend >> 15))
            self._subend = (self._subend << 1) & 0xFFFF
        self._outbit(1)
        for _ in range(self._nrun):
            self._outbit(0)
        self._nrun = 0
        while self._scount > 0:
            self._outbit(1)
        self._delay = 0xFF
        return bytes(self.out)


def bzz_compress(data, block_size=1 << 20, fshift=0):
    zp, contexts = ZpEncoder(), bytearray(300)

    def raw_number(value, bits):
        for shift in range(bits - 1, -1, -1):
            zp.encode_raw((value >> shift) & 1)

    for start in range(0, len(data), block_size):
        chunk = data[start:start + block_size]
        size = len(chunk) + 1
        order = sorted(range(size), key=lambda i: chunk[i:])  # suffixes; the end marker sorts first
        last_column = [None if i == 0 else chunk[i - 1] for i in order]
        raw_number(size, 24)
        zp.encode_raw(fshift >= 1)
        if fshift >= 1:
            zp.encode_raw(fshift >= 2)
        mtf, freq, fadd, mtfno = list(range(256)), [0] * 4, 4, 3
        for value in last_column:
            context = min(2, mtfno)
            if value is None:  # end marker: "none of the ranges"
                zp.encode(0, contexts, context)
                zp.encode(0, contexts, 3 + context)
                base = 6
                for bits in range(1, 8):
                    zp.encode(0, contexts, base)
                    base += 1 << bits
                mtfno = 256
                continue
            mtfno = mtf.index(value)
            zp.encode(mtfno == 0, contexts, context)
            if mtfno:
                zp.encode(mtfno == 1, contexts, 3 + context)
                if mtfno > 1:
                    base = 6
                    for bits in range(1, 8):
                        inside = (1 << bits) <= mtfno < (2 << bits)
                        zp.encode(inside, contexts, base)
                        if inside:
                            n, offset = 1, mtfno - (1 << bits)
                            for shift in range(bits - 1, -1, -1):
                                bit = (offset >> shift) & 1
                                zp.encode(bit, contexts, base + n)
                                n = (n << 1) | bit
                            break
                        base += 1 << bits
            fadd += fadd >> fshift
            if fadd > 0x10000000:
                fadd >>= 24
                freq = [f >> 24 for f in freq]
            fc = fadd + (freq[mtfno] if mtfno < 4 else 0)
            k = mtfno
            while k >= 4:
                mtf[k] = mtf[k - 1]
                k -= 1
            while k > 0 and fc >= freq[k - 1]:
                mtf[k], freq[k] = mtf[k - 1], freq[k - 1]
                k -= 1
            mtf[k], freq[k] = value, fc
    raw_number(0, 24)
    return zp.flush()


# ===== DjVu test builders =====

def chunk(chunk_id, body):
    data = chunk_id + struct.pack('>I', len(body)) + body
    return data + (b'\0' if len(body) & 1 else b'')


def form(form_type, chunks):
    return chunk(b'FORM', form_type + b''.join(chunks))


def info_chunk(width=2550, height=3300):
    return chunk(b'INFO', struct.pack('>HHBB', width, height, 26, 0) + struct.pack('<H', 300) + bytes([22, 1]))


def text_chunk(text, compressed=True):
    encoded = text.encode('utf-8')
    zone = struct.pack('>B5H', 1, 0x8000, 0x8000, 0x8000 + 2550, 0x8000 + 3300, 0x8000)
    zone += len(encoded).to_bytes(3, 'big') + (0).to_bytes(3, 'big')  # zone lengths count UTF-8 bytes
    body = len(encoded).to_bytes(3, 'big') + encoded + b'\x01' + zone
    return chunk(b'TXTz', bzz_compress(body)) if compressed else chunk(b'TXTa', body)


def annotation_chunk(title, compressed=True):
    body = f'(metadata (author "Franz Kafka") (title "{title}"))'.encode('utf-8')
    return chunk(b'ANTz', bzz_compress(body)) if compressed else chunk(b'ANTa', body)


def page_form(text=None, compressed=True, extra=()):
    chunks = [info_chunk(), chunk(b'Sjbz', b'\x00' * 32)]
    if text is not None:
        chunks.append(text_chunk(text, compressed))
    return form(b'DJVU', chunks + list(extra))


def single_page(text, compressed=True, extra=()):
    return b'AT&T' + page_form(text, compressed, extra)


def directory_chunk(components, bundled, offsets=(), sizes=None):
    """components = [(identifier, kind)]; kind: 0 include, 1 page, 2 thumbnails, 3 shared annotations."""
    table = b''.join(size.to_bytes(3, 'big') for size in (sizes or [1] * len(components)))
    table += bytes(kind for _, kind in components)
    table += b''.join(identifier.encode() + b'\0' for identifier, _ in components)
    head = bytes([0x81 if bundled else 0x01]) + struct.pack('>H', len(components))
    if bundled:
        head += struct.pack(f'>{len(offsets)}I', *offsets)
    return chunk(b'DIRM', head + bzz_compress(table))


def bundled(forms, kinds):
    """Forms placed after DIRM; offsets count from the file start (AT&T magic included), as DjVuLibre does."""
    identifiers = [(f'p{i:04}.djvu', kind) for i, kind in enumerate(kinds)]
    offsets = [0] * len(forms)
    for _ in range(2):
        directory = directory_chunk(identifiers, True, offsets, [len(component) for component in forms])
        position = 4 + 12 + len(directory)
        for index, component in enumerate(forms):
            offsets[index] = position
            position += len(component)
    body = b'DJVM' + directory + b''.join(forms)
    return b'AT&T' + chunk(b'FORM', body)


PAGE_1 = ("Der Process\x1f\x1d"
          "Jemand mußte Josef K. verleum-\ndet haben, denn ohne daß er etwas Bö-\nses getan hätte,\n\x1f"
          "wurde er eines Morgens verhaftet.\n\x1f\x1d\x0b\x0c")
PAGE_2 = "Erste Zeile\nZweite Zeile ohne Absätze\n\n"
EXPECTED_1 = ("Der Process\n\nJemand mußte Josef K. verleumdet haben, denn ohne daß er etwas Böses getan hätte,"
              "\n\nwurde er eines Morgens verhaftet.")
EXPECTED_2 = "Erste Zeile\nZweite Zeile ohne Absätze"


def write(path, data):
    path.write_bytes(data)
    return path


# ===== Tests =====

class TestBzz:
    @pytest.mark.parametrize("fshift", [0, 1, 2])
    def test_round_trip(self, fshift):
        generator = random.Random(fshift)
        words = ['Prozess', 'Gericht', 'Türhüter', 'Gesetz', 'и', 'суд', '法律', '\x1f', '\n']
        data = ' '.join(generator.choice(words) for _ in range(3000)).encode('utf-8') + bytes(range(256))
        assert bzz_decompress(bzz_compress(data, fshift=fshift)) == data

    def test_several_blocks(self):
        data = bytes(random.Random(3).randrange(40, 60) for _ in range(5000))
        assert bzz_decompress(bzz_compress(data, block_size=1500)) == data

    @pytest.mark.parametrize("data", [b'', b'a', b'ab'])
    def test_tiny_inputs(self, data):
        assert bzz_decompress(bzz_compress(data)) == data

    def test_corrupt(self):
        with pytest.raises(BzzError):
            bzz_decompress(b'\x00\x01' * 4 + bzz_compress(b'Kafka' * 50)[8:])
        assert bzz_decompress(b'') == b''  # no data reads as the end-of-stream marker


class TestDjvuParser:
    @pytest.mark.parametrize("compressed", [True, False])
    def test_single_page(self, tmp_path, compressed):
        path = write(tmp_path / "Der Process.djvu",
                     single_page(PAGE_1, compressed, extra=[annotation_chunk("Der Proceß", compressed)]))
        document = DjvuDocumentParser().parse(str(path))
        assert document.format == "djvu"
        assert document.suggested_title == "Der Proceß"
        assert document.content == EXPECTED_1

    def test_bundled_pages_in_directory_order(self, tmp_path):
        forms = [form(b'DJVI', [annotation_chunk('Der Process')]), page_form(PAGE_1), form(b'DJVI', [chunk(b'Djbz', b'x')]),
                 page_form(None), page_form(PAGE_2), form(b'THUM', [chunk(b'TH44', b'x')])]
        path = write(tmp_path / "book.djvu", bundled(forms, [3, 1, 0, 1, 1, 2]))
        document = DjvuDocumentParser().parse(str(path))
        assert document.content == EXPECTED_1 + "\n\n" + EXPECTED_2
        assert document.suggested_title == "Der Process"

    def test_bundled_without_usable_directory(self, tmp_path):
        data = b'AT&T' + chunk(b'FORM', b'DJVM' + chunk(b'DIRM', b'\x81\x00\x02garbage') + page_form(PAGE_2)
                               + page_form(PAGE_1))
        document = DjvuDocumentParser().parse(str(write(tmp_path / "Buch.djvu", data)))
        assert document.content == EXPECTED_2 + "\n\n" + EXPECTED_1
        assert document.suggested_title == "Buch"

    def test_indirect_document(self, tmp_path):
        write(tmp_path / "seite1.djvu", single_page(PAGE_1))
        write(tmp_path / "seite3.djvu", single_page(PAGE_2))
        index = b'AT&T' + form(b'DJVM', [directory_chunk(
            [('seite1.djvu', 1), ('fehlt.djvu', 1), ('../seite3.djvu', 1)], False)])
        document = DjvuDocumentParser().parse(str(write(tmp_path / "index.djvu", index)))
        assert document.content == EXPECTED_1 + "\n\n" + EXPECTED_2

    def test_title_escapes(self, tmp_path):
        annotation = chunk(b'ANTa', b'(metadata (title "Der \\"Process\\" \\303\\244"))')
        path = write(tmp_path / "a.djvu", single_page(PAGE_2, extra=[annotation]))
        assert DjvuDocumentParser().parse(str(path)).suggested_title == 'Der "Process" ä'

    def test_scanned_pages_without_text(self, tmp_path):
        with pytest.raises(LocalizedError) as error:
            DjvuDocumentParser().parse(str(write(tmp_path / "scan.djvu", single_page(None))))
        assert error.value.key == "error_djvu_no_text"

    def test_corrupt_text_layer_of_one_page_is_skipped(self, tmp_path):
        broken = form(b'DJVU', [info_chunk(), chunk(b'TXTz', b'\x00' * 40)])
        path = write(tmp_path / "book.djvu", bundled([broken, page_form(PAGE_2)], [1, 1]))
        assert DjvuDocumentParser().parse(str(path)).content == EXPECTED_2

    @pytest.mark.parametrize("data", [b"plain text", b"AT&TFORM\x00\x00\x00\x04PM44", b"AT&TFORM\xff\xff\xff\xffDJVU",
                                      b"AT&T" + form(b'DJVU', [chunk(b'TXTz', b'\x00' * 40)])])
    def test_unreadable(self, tmp_path, data):
        with pytest.raises(LocalizedError) as error:
            DjvuDocumentParser().parse(str(write(tmp_path / "broken.djvu", data)))
        assert error.value.key == "error_document_unreadable"

    def test_registered_in_container(self, tmp_path):
        registry = DependencyContainer(str(tmp_path)).document_parser_registry()
        assert "*.djvu" in registry.file_patterns() and "*.djv" in registry.file_patterns()
        assert "DJVU" in registry.format_names()
