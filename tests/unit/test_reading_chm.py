# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for reading Compiled HTML Help (.chm) files and the LZX decoder."""

import random
import struct

import pytest

from domain.errors import LocalizedError
from infrastructure.di.container import DependencyContainer
from infrastructure.documents.chm_parser import ChmDocumentParser
from infrastructure.documents.lzx import (
    EXTRA_BITS,
    FRAME_SIZE,
    POSITION_BASE,
    LzxDecoder,
    LzxError,
)

# ===== LZX test encoder =====


class BitWriter:
    def __init__(self):
        self.data = bytearray()
        self._accumulator = 0
        self._count = 0

    def write(self, value, count):
        self._accumulator = (self._accumulator << count) | value
        self._count += count
        while self._count >= 16:
            self._count -= 16
            self.data += ((self._accumulator >> self._count) & 0xFFFF).to_bytes(2, 'little')
        self._accumulator &= (1 << self._count) - 1

    def align(self):
        if self._count:
            self.write(0, 16 - self._count)

    @property
    def aligned(self):
        return self._count == 0

    def raw(self, data):
        assert self._count == 0
        self.data += data


def canonical_codes(lengths):
    codes, code, previous = {}, 0, 0
    for length, symbol in sorted((length, symbol) for symbol, length in enumerate(lengths) if length):
        code <<= length - previous
        previous = length
        codes[symbol] = (code, length)
        code += 1
    return codes


def equal_lengths(used, size):
    """Every used symbol gets the same code length: a valid (possibly incomplete) prefix code."""
    bits = max(1, (len(used) - 1).bit_length())
    return [bits if symbol in used else 0 for symbol in range(size)]


def write_lengths(writer, new, previous):
    """Pretree coding with all four kinds of codes (delta, 17/18 zero runs, 19 same-value runs)."""
    pretree = [5] * 20
    for length in pretree:
        writer.write(length, 4)
    codes = canonical_codes(pretree)

    def symbol(value):
        writer.write(*codes[value])

    x = 0
    while x < len(new):
        run = 1
        while x + run < len(new) and new[x + run] == new[x]:
            run += 1
        if new[x] == 0 and run >= 20:
            run = min(run, 51)
            symbol(18)
            writer.write(run - 20, 5)
        elif new[x] == 0 and run >= 4:
            run = min(run, 19)
            symbol(17)
            writer.write(run - 4, 4)
        elif new[x] != 0 and run >= 4:
            run = min(run, 5)
            symbol(19)
            writer.write(run - 4, 1)
            symbol((previous[x] - new[x]) % 17)
        else:
            run = 1
            symbol((previous[x] - new[x]) % 17)
        x += run


def tokenize(data, start, end, window):
    """Greedy LZ77 over data[start:end]; matches never cross 32 KB frames or reach before `start`."""
    tokens, heads, i = [], {}, start
    while i < end:
        frame_end = min((i // FRAME_SIZE + 1) * FRAME_SIZE, end)
        best_length, best_offset = 0, 0
        key = bytes(data[i:i + 3])
        for candidate in reversed(heads.get(key, [])[-8:]):
            offset = i - candidate
            if offset > window - 3:
                continue
            length = 0
            limit = min(257, frame_end - i)
            while length < limit and data[candidate + length] == data[i + length]:
                length += 1
            if length > best_length:
                best_length, best_offset = length, offset
        if best_length >= 3:
            tokens.append(('match', best_length, best_offset))
            for position in range(i, i + best_length):
                heads.setdefault(bytes(data[position:position + 3]), []).append(position)
            i += best_length
        else:
            tokens.append(('literal', data[i]))
            heads.setdefault(key, []).append(i)
            i += 1
    return tokens


def lzx_compress(data, window_bits=16, frames_per_reset=2, plan=('verbatim',), intel_size=0, tokens_per_block=0):
    """Returns (compressed bytes, reset table offsets): one entry per 32 KB frame."""
    writer, table = BitWriter(), []
    window = 1 << window_bits
    main_elements = 256 + {15: 30, 16: 32, 17: 34, 18: 36, 19: 38, 20: 42, 21: 50}[window_bits] * 8
    segment_size = FRAME_SIZE * frames_per_reset
    for segment_index, start in enumerate(range(0, len(data), segment_size)):
        end = min(start + segment_size, len(data))
        kind = plan[segment_index % len(plan)]
        table.append(len(writer.data))
        if intel_size:
            writer.write(1, 1)
            writer.write(intel_size >> 16, 16)
            writer.write(intel_size & 0xFFFF, 16)
        else:
            writer.write(0, 1)
        position = start
        r = [1, 1, 1]

        def frame_boundary():
            if position % FRAME_SIZE == 0 and start < position < end:
                writer.align()
                table.append(len(writer.data))

        if kind == 'uncompressed':
            writer.write(3, 3)
            writer.write((end - start) >> 8, 16)
            writer.write((end - start) & 0xFF, 8)
            if writer.aligned:
                writer.write(0, 16)
            writer.align()
            writer.raw(struct.pack('<III', *r))
            while position < end:
                chunk_end = min((position // FRAME_SIZE + 1) * FRAME_SIZE, end)
                writer.raw(data[position:chunk_end])
                position = chunk_end
                if position % FRAME_SIZE == 0 and position < end:
                    table.append(len(writer.data))
            if (end - start) & 1:
                writer.raw(b'\0')
            continue

        tokens = tokenize(data, start, end, window)
        blocks = [tokens[i:i + tokens_per_block] for i in range(0, len(tokens), tokens_per_block)] \
            if tokens_per_block else [tokens]
        previous_main, previous_length = [0] * main_elements, [0] * 249
        for block in blocks:
            encoded = []
            for token in block:
                if token[0] == 'literal':
                    encoded.append((token[1], None, None, 1))
                    continue
                _, length, offset = token
                if offset == r[0]:
                    slot, verbatim = 0, None
                elif offset == r[1]:
                    slot, verbatim = 1, None
                    r[1], r[0] = r[0], offset
                elif offset == r[2]:
                    slot, verbatim = 2, None
                    r[2], r[0] = r[0], offset
                else:
                    formatted = offset + 2
                    slot = max(s for s in range(3, 51) if POSITION_BASE[s] <= formatted)
                    verbatim = (formatted - POSITION_BASE[slot], EXTRA_BITS[slot])
                    r[2], r[1], r[0] = r[1], r[0], offset
                header = min(length - 2, 7)
                encoded.append((256 + slot * 8 + header, length - 9 if header == 7 else None, verbatim, length))
            main_lengths = equal_lengths({e[0] for e in encoded}, main_elements)
            length_lengths = equal_lengths({e[1] for e in encoded if e[1] is not None}, 249)
            if not any(length_lengths):
                length_lengths = [0] * 249
            main_codes, length_codes = canonical_codes(main_lengths), canonical_codes(length_lengths)
            block_kind = 2 if kind == 'aligned' else 1
            writer.write(block_kind, 3)
            size = sum(e[3] for e in encoded)
            writer.write(size >> 8, 16)
            writer.write(size & 0xFF, 8)
            if block_kind == 2:
                for _ in range(8):
                    writer.write(3, 3)  # all aligned codes 3 bits long: code == value
            write_lengths(writer, main_lengths[:256], previous_main[:256])
            write_lengths(writer, main_lengths[256:], previous_main[256:])
            write_lengths(writer, length_lengths, previous_length)
            previous_main, previous_length = main_lengths, length_lengths
            for symbol, length_symbol, verbatim, size in encoded:
                writer.write(*main_codes[symbol])
                if length_symbol is not None:
                    writer.write(*length_codes[length_symbol])
                if verbatim is not None and verbatim[1]:
                    writer.write(*verbatim)  # with 3-bit aligned codes the bits are identical
                position += size
                frame_boundary()
        writer.align()  # frame boundary; at the very end it flushes the last word
    return bytes(writer.data), table


def sample_text(size, seed=7):
    words = ['Prozess', 'Gericht', 'Josef', 'verhaftet', 'Morgen', 'Zimmer', 'Fenster', 'Herr', 'Advokat',
             'Kanzlei', 'Maler', 'Onkel', 'Leni', 'Dom', 'Gesetz', 'Türhüter', 'Eingang', 'und', 'der', 'die']
    generator = random.Random(seed)
    parts, total = [], 0
    while total < size:
        sentence = ' '.join(generator.choice(words) for _ in range(generator.randint(4, 14))) + '. '
        if generator.random() < 0.05:
            sentence += '=' * generator.randint(10, 300) + ' '  # long overlapping matches
        parts.append(sentence)
        total += len(sentence)
    return ''.join(parts)[:size]


# ===== CHM test writer =====

def encint(value):
    groups = [value & 0x7F]
    value >>= 7
    while value:
        groups.append(0x80 | (value & 0x7F))
        value >>= 7
    return bytes(reversed(groups))


def make_chm(section1, section0=None, lcid=0x0409, window_bits=16, frames_per_reset=2, plan=('verbatim',),
             chunk_size=4096, compressed=None):
    section0 = dict(section0 or {})
    offsets, stream = {}, bytearray()
    for name, data in section1.items():
        offsets[name] = (1, len(stream), len(data))
        stream += data
    content, table = compressed if compressed else lzx_compress(bytes(stream), window_bits, frames_per_reset, plan)
    section0['::DataSpace/Storage/MSCompressed/ControlData'] = struct.pack(
        '<I4sIIIII', 6, b'LZXC', 2, frames_per_reset, (1 << window_bits) // FRAME_SIZE, 0, 0)
    section0['::DataSpace/Storage/MSCompressed/Transform/{7FC28940-9D31-11D0-9B27-00A0C91E9C7C}/'
             'InstanceData/ResetTable'] = (struct.pack('<IIIIQQQ', 2, len(table), 8, 0x28, len(stream), len(content),
                                                       FRAME_SIZE) + struct.pack(f'<{len(table)}Q', *table))
    section0['::DataSpace/Storage/MSCompressed/Content'] = content
    blob = bytearray()
    for name, data in section0.items():
        offsets[name] = (0, len(blob), len(data))
        blob += data

    chunks, current = [], bytearray()
    for name, (section, offset, length) in offsets.items():
        encoded = name.encode('utf-8')
        entry = encint(len(encoded)) + encoded + encint(section) + encint(offset) + encint(length)
        if 0x14 + len(current) + len(entry) > chunk_size:
            chunks.append(current)
            current = bytearray()
        current += entry
    chunks.append(current)
    directory = struct.pack('<4sIIIIIiiiiiII16sIiii', b'ITSP', 1, 0x54, 10, chunk_size, 2, 1, -1, 0, len(chunks) - 1,
                            -1, len(chunks), lcid, b'\0' * 16, 0x54, -1, -1, -1)
    for index, entries in enumerate(chunks):
        header = struct.pack('<4sIIii', b'PMGL', chunk_size - 0x14 - len(entries), 0,
                             index - 1, index + 1 if index + 1 < len(chunks) else -1)
        directory += (header + entries).ljust(chunk_size, b'\0')
    directory_offset = 0x60 + 0x18
    content_offset = directory_offset + len(directory)
    header = struct.pack('<4sIIIII16s16sQQQQQ', b'ITSF', 3, 0x60, 1, 0, lcid, b'\0' * 16, b'\0' * 16,
                         0x60, 0x18, directory_offset, len(directory), content_offset)
    return header + b'\0' * 0x18 + directory + bytes(blob)


def system_file(contents='toc.hhc', default='intro.htm', title='Der Process', lcid=0x0409, codepage='cp1252'):
    records = b''
    for code, value in ((0, contents), (2, default), (3, title)):
        if value is not None:
            data = value.encode(codepage) + b'\0'
            records += struct.pack('<HH', code, len(data)) + data
    records += struct.pack('<HH', 4, 28) + struct.pack('<I', lcid) + b'\0' * 24
    return struct.pack('<I', 3) + records


TOC = """<!DOCTYPE HTML PUBLIC "-//IETF//DTD HTML//EN"><HTML><BODY><UL>
<LI><OBJECT type="text/sitemap"><param name="Name" value="Einleitung"><param name="Local" value="intro.htm"></OBJECT>
<UL><LI><OBJECT type="text/sitemap"><PARAM NAME='Local' VALUE='html/kapitel%201.htm#anfang'>
    <param name="Name" value="Kapitel 1"></OBJECT>
<LI><object type="text/sitemap"><param name="Local" value="ms-its:process.chm::/html/lang.htm"></object>
<LI><object type="text/sitemap"><param name="Local" value="http://example.com/extern.htm"></object>
<LI><object type="text/sitemap"><param name="Local" value="intro.htm#wieder"></object>
<LI><object type="text/sitemap"><param name="Local" value="html\\sub\\..\\ende.html"></object>
</UL></UL></BODY></HTML>"""


def standard_chm(plan=('verbatim', 'aligned', 'uncompressed'), **kwargs):
    long_text = sample_text(150000)
    pages = {
        '/html/lang.htm': f'<html><head><title>Lang</title></head><body><p>{long_text}</p></body></html>'.encode(),
        '/intro.htm': b'<html><head><meta charset="utf-8"><title>Intro</title><style>p{}</style></head>'
                      b'<body><h1>Der Process</h1><p>Jemand mu\xc3\x9fte Josef K. verleumdet haben.</p></body></html>',
        '/html/kapitel 1.htm': '<html><body><h2>Verhaftung</h2><p>Ohne daß er etwas Böses getan hätte'
                               '<img src="a.gif">, wurde er eines Morgens verhaftet.</p></body></html>'.encode(),
        '/html/ende.html': b'<html><body><p>Ende.</p></body></html>',
        '/html/popup.htm': b'<html><body><p>Nicht im Inhaltsverzeichnis</p></body></html>',
        '/a.gif': b'GIF89a' + bytes(range(256)),
        '/toc.hhc': TOC.encode(),
    }
    return make_chm(pages, {'/#SYSTEM': system_file(**kwargs)}, plan=plan), long_text


def write(path, data):
    path.write_bytes(data)
    return path


# ===== Tests =====

class TestLzxDecoder:
    @pytest.mark.parametrize("plan", [('verbatim',), ('aligned',), ('uncompressed',),
                                      ('uncompressed', 'aligned', 'verbatim')])
    @pytest.mark.parametrize("window_bits,frames_per_reset", [(15, 1), (16, 2), (17, 4)])
    def test_round_trip(self, plan, window_bits, frames_per_reset):
        data = sample_text(5 * FRAME_SIZE + 1234, seed=window_bits).encode()
        compressed, table = lzx_compress(data, window_bits, frames_per_reset, plan)
        assert LzxDecoder(window_bits).decompress(compressed, table, len(data), frames_per_reset) == data

    def test_several_blocks_per_reset_interval(self):
        data = (sample_text(3 * FRAME_SIZE) + 'x' * 5000).encode()
        compressed, table = lzx_compress(data, 16, 4, ('verbatim', 'aligned'), tokens_per_block=1500)
        assert LzxDecoder(16).decompress(compressed, table, len(data), 4) == data

    def test_without_reset_table_frames_are_aligned(self):
        data = sample_text(3 * FRAME_SIZE).encode()
        compressed, table = lzx_compress(data, 16, 4)
        assert LzxDecoder(16).decompress(compressed, table[:1], len(data), 4) == data

    def test_limit_decodes_only_needed_frames(self):
        data = sample_text(4 * FRAME_SIZE).encode()
        compressed, table = lzx_compress(data, 16, 2)
        assert LzxDecoder(16).decompress(compressed, table, len(data), 2, limit=100) == data[:FRAME_SIZE]

    def test_e8_call_translation_is_undone(self):
        intel_size = 1_000_000
        original = bytearray(sample_text(2 * FRAME_SIZE).encode())
        cases = {100: 4000, 40000: -2000, 41000: -40500, 50000: 2_000_000}  # position -> relative target
        for position, relative in cases.items():
            original[position] = 0xE8
            original[position + 1:position + 5] = struct.pack('<i', relative)
        translated = bytearray(original)
        for position, relative in cases.items():
            current = position % (2 * FRAME_SIZE)
            if -current <= relative < intel_size - current:  # encoder side of the translation
                absolute = relative + current if relative + current < intel_size else relative - intel_size
                translated[position + 1:position + 5] = struct.pack('<i', absolute)
        compressed, table = lzx_compress(bytes(translated), 16, 2, intel_size=intel_size)
        assert LzxDecoder(16).decompress(compressed, table, len(original), 2) == bytes(original)

    @pytest.mark.parametrize("damage", ["block_type", "truncated"])
    def test_corrupt_stream(self, damage):
        data = sample_text(FRAME_SIZE).encode()
        compressed, table = lzx_compress(data, 16, 2)
        if damage == "block_type":
            compressed = b'\x00\x00' + compressed[2:]  # header bit + block type 0
        else:
            compressed = compressed[:len(compressed) // 3]
        with pytest.raises(LzxError):
            LzxDecoder(16).decompress(compressed, table, len(data), 2)

    def test_unsupported_window(self):
        with pytest.raises(LzxError):
            LzxDecoder(22)


class TestChmParser:
    def test_reads_pages_in_contents_order(self, tmp_path):
        data, long_text = standard_chm()
        document = ChmDocumentParser().parse(str(write(tmp_path / "process.chm", data)))
        assert document.format == "chm"
        assert document.suggested_title == "Der Process"
        paragraphs = document.content.split("\n\n")
        assert paragraphs[:4] == [
            "Der Process",
            "Jemand mußte Josef K. verleumdet haben.",
            "Verhaftung",
            "Ohne daß er etwas Böses getan hätte, wurde er eines Morgens verhaftet.",
        ]
        assert paragraphs[4] == ' '.join(long_text.split())
        assert paragraphs[5:] == ["Ende."]

    def test_directory_over_several_chunks(self, tmp_path):
        pages = {f'/seite{i:03}.htm': f'<p>Seite {i}</p>'.encode() for i in range(300)}
        data = make_chm(pages, {'/#SYSTEM': system_file(contents=None, default='seite005.htm')}, chunk_size=512)
        content = ChmDocumentParser().parse(str(write(tmp_path / "pages.chm", data))).content.split("\n\n")
        assert content[0] == "Seite 5" and content[1] == "Seite 0" and len(content) == 300

    def test_code_page_from_language(self, tmp_path):
        pages = {'/index.htm': '<html><body><p>Мастер и Маргарита</p></body></html>'.encode('cp1251')}
        data = make_chm(pages, {'/#SYSTEM': system_file(contents=None, default='index.htm', title='Роман',
                                                       lcid=0x0419, codepage='cp1251')}, lcid=0x0419)
        document = ChmDocumentParser().parse(str(write(tmp_path / "roman.chm", data)))
        assert document.content == "Мастер и Маргарита"
        assert document.suggested_title == "Роман"

    def test_without_system_file(self, tmp_path):
        data = make_chm({'/b.htm': b'<p>Zwei</p>', '/a.html': b'<p>Eins</p>', '/style.css': b'p {}'})
        document = ChmDocumentParser().parse(str(write(tmp_path / "Hilfe.chm", data)))
        assert document.content == "Eins\n\nZwei"
        assert document.suggested_title == "Hilfe"

    @pytest.mark.parametrize("kind", ["not_chm", "truncated", "bad_stream"])
    def test_unreadable(self, tmp_path, kind):
        data, _ = standard_chm()
        if kind == "not_chm":
            data = b"ITSS" + data[4:]
        elif kind == "truncated":
            data = data[:len(data) // 2]
        else:
            data = make_chm({'/a.htm': b'<p>x</p>' * 100}, compressed=(b'\xff' * 64, [0]))
        with pytest.raises(LocalizedError) as error:
            ChmDocumentParser().parse(str(write(tmp_path / "broken.chm", data)))
        assert error.value.key == "error_document_unreadable"

    def test_document_without_text(self, tmp_path):
        data = make_chm({'/a.htm': b'<html><body><img src="x.gif"></body></html>'})
        with pytest.raises(LocalizedError) as error:
            ChmDocumentParser().parse(str(write(tmp_path / "empty.chm", data)))
        assert error.value.key == "error_document_no_text"

    def test_registered_in_container(self, tmp_path):
        registry = DependencyContainer(str(tmp_path)).document_parser_registry()
        assert "*.chm" in registry.file_patterns()
        assert "CHM" in registry.format_names()
