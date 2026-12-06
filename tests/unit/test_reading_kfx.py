# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for reading Kindle KFX books (KFX containers, Ion binary)."""

import io
import json
import struct
import zipfile

import pytest

from domain.errors import LocalizedError
from infrastructure.di.container import DependencyContainer
from infrastructure.documents.kfx_parser import IonReader, IonSymbol, KfxDocumentParser

# ===== Ion binary test encoder =====

BVM = b'\xe0\x01\x00\xea'
SYSTEM = {'name': 4, 'version': 5, 'imports': 6, 'symbols': 7, 'max_id': 8, '$ion_symbol_table': 3}
YJ_MAX_ID = 850  # as written by Kindle tools: includes the 9 system symbols


class Sym:
    def __init__(self, name):
        self.name = name


class Annot:
    def __init__(self, names, value):
        self.names, self.value = names, value


def varuint(value):
    groups = [value & 0x7F]
    value >>= 7
    while value:
        groups.append(value & 0x7F)
        value >>= 7
    groups.reverse()
    groups[-1] |= 0x80
    return bytes(groups)


def typed(kind, body):
    if len(body) < 14:
        return bytes([(kind << 4) | len(body)]) + body
    return bytes([(kind << 4) | 14]) + varuint(len(body)) + body


def magnitude(value):
    return value.to_bytes((value.bit_length() + 7) // 8, 'big')


class Encoder:
    """Ion binary writer with a local symbol table: "$N" names are shared symbols, others are local."""

    def __init__(self, local_symbols=()):
        self.local = list(local_symbols)

    def sid(self, name):
        if name in SYSTEM:
            return SYSTEM[name]
        if name.startswith('$') and name[1:].isdigit():
            return int(name[1:])
        if name not in self.local:
            self.local.append(name)
        return YJ_MAX_ID + 1 + self.local.index(name)

    def encode(self, value):
        if value is None:
            return b'\x0f'
        if isinstance(value, bool):
            return b'\x11' if value else b'\x10'
        if isinstance(value, int):
            return typed(2 if value >= 0 else 3, magnitude(abs(value)))
        if isinstance(value, float):
            return typed(4, struct.pack('>d', value))
        if isinstance(value, str):
            return typed(8, value.encode('utf-8'))
        if isinstance(value, Sym):
            return typed(7, magnitude(self.sid(value.name)))
        if isinstance(value, bytes):
            return typed(10, value)
        if isinstance(value, list):
            return typed(11, b''.join(self.encode(item) for item in value))
        if isinstance(value, dict):
            return typed(13, b''.join(varuint(self.sid(key)) + self.encode(item) for key, item in value.items()))
        if isinstance(value, Annot):
            annotations = b''.join(varuint(self.sid(name)) for name in value.names)
            return typed(14, varuint(len(annotations)) + annotations + self.encode(value.value))
        raise TypeError(value)


def ref(content, index):
    return {'name': Sym(content), '$403': index}


def text(value, kind='$269'):
    return {'$159': Sym(kind), '$145': value}


# ===== Container builder =====


def container(fragments, drm_scheme=0, symbol_order=()):
    """fragments: (type, name or None for singletons, value); raw bytes values for media types."""
    encoder = Encoder(symbol_order)
    entities, table = bytearray(), bytearray()
    for kind, name, value in fragments:
        info = BVM + encoder.encode({'$410': 0, '$411': 0})
        if isinstance(value, bytes):
            payload = value
        else:
            payload = BVM + encoder.encode(Annot([kind], value) if name is None else value)
        entity = b'ENTY' + struct.pack('<HI', 1, 10 + len(info)) + info + payload
        table += struct.pack('<IIQQ', encoder.sid(name or '$348'), encoder.sid(kind), len(entities), len(entity))
        entities += entity

    symbols = BVM + encoder.encode(Annot(['$ion_symbol_table'], {
        'imports': [{'name': 'YJ_symbols', 'version': 10, 'max_id': YJ_MAX_ID}],
        'symbols': list(encoder.local),
    }))
    table_offset = 18
    symbols_offset = table_offset + len(table)
    info_offset = symbols_offset + len(symbols)
    info = BVM + encoder.encode({
        '$409': 'CR!TEST', '$410': 0, '$411': drm_scheme, '$412': 4096,
        '$413': table_offset, '$414': len(table), '$415': symbols_offset, '$416': len(symbols),
    })
    generator = json.dumps([{'key': 'kfxgen_acr', 'value': 'CR!TEST'}]).encode('ascii')
    header_length = info_offset + len(info) + len(generator)
    header = b'CONT' + struct.pack('<HIII', 2, header_length, info_offset, len(info))
    return header + bytes(table) + symbols + info + generator + bytes(entities)


CONTENT = [
    "Kapitel Eins", "Die Straße war leer,\n  über den   Dächern.", "eins", "zwei", "A1", "B1",
    "Randnotiz", "Epilog", "unused",
]

MAIN_FRAGMENTS = [
    ('$145', 'content_1', {'name': Sym('content_1'), '$146': CONTENT}),
    ('$259', 'story_main', {'$176': Sym('story_main'), '$146': [
        {'$155': 1, '$159': Sym('$269'), '$145': ref('content_1', 0), '$157': Sym('style_h1')},
        text(ref('content_1', 1)),
        Sym('list_structure'),  # content stored as a structure fragment
        {'$159': Sym('$278'), '$146': [{'$159': Sym('$454'), '$146': [{'$159': Sym('$279'), '$146': [
            {'$159': Sym('$270'), '$146': [text(ref('content_1', 4))]},
            text(ref('content_1', 5)),
        ]}]}]},
        {'$159': Sym('$270'), '$176': Sym('story_sidebar')},
        text("Inline   string"),
        {'$159': Sym('$271'), '$164': Sym('resource_1')},
    ]}),
    ('$608', 'list_structure', {'$159': Sym('$276'), '$146': [
        {'$159': Sym('$277'), '$146': [text(ref('content_1', 2))]},
        text(ref('content_1', 3), '$277'),
    ]}),
    ('$259', 'story_sidebar', {'$176': Sym('story_sidebar'), '$146': [text(ref('content_1', 6))]}),
    ('$259', 'story_epilog', {'$176': Sym('story_epilog'), '$146': [text(ref('content_1', 7))]}),
    ('$260', 'section_2', {'$174': Sym('section_2'), '$141': [Sym('template_2')]}),
    ('$608', 'template_2', {'$159': Sym('$270'), '$176': Sym('story_epilog')}),
    ('$260', 'section_1', {'$174': Sym('section_1'), '$141': [
        {'$155': 5, '$159': Sym('$270'), '$156': Sym('$326'), '$176': Sym('story_main')},
    ]}),
    ('$538', None, {'$169': [{'$178': Sym('default'), '$170': [Sym('section_1'), Sym('section_2')]}]}),
    ('$417', 'resource_1', b'\x89PNG not decoded'),
    ('$157', 'style_h1', {'$16': 1.5}),
]
METADATA_FRAGMENTS = [
    ('$490', None, {'$491': [
        {'$495': 'kindle_audit_metadata', '$258': [{'$492': 'title', '$307': 'Wrong'}]},
        {'$495': 'kindle_title_metadata', '$258': [
            {'$492': 'author', '$307': 'Autor'}, {'$492': 'title', '$307': ' Die  Straße '},
        ]},
    ]}),
    ('$258', None, {'$153': 'Older title'}),
]
BOOK_TEXT = [
    "Kapitel Eins", "Die Straße war leer,\nüber den Dächern.", "• eins", "• zwei", "A1   B1",
    "Randnotiz", "Inline string", "Epilog",
]


def write(path, data):
    path.write_bytes(data)
    return str(path)


def kfx_zip(members):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as package:
        for name, data in members:
            package.writestr(name, data)
    return stream.getvalue()


def parse(tmp_path, data, name="book.kfx"):
    return KfxDocumentParser().parse(write(tmp_path / name, data))


def error_key(tmp_path, data, name="book.kfx"):
    with pytest.raises(LocalizedError) as error:
        parse(tmp_path, data, name)
    return error.value.key


# ===== Tests =====


class TestIonReader:

    @pytest.mark.parametrize("value", [
        0, 1, 255, 2 ** 70, -1, -300, 1.5, -2.25, "", "kurz", "ä" * 40, b"\x00\x01", None, True, False,
        [1, [2, "x"], []], {'$10': 1, '$20': [None, 2.0]},
    ])
    def test_round_trip(self, value):
        decoded = IonReader(BVM + Encoder().encode(value), []).single()
        assert decoded == ({'$10': 1, '$20': [None, 2.0]} if isinstance(value, dict) else value)

    def test_symbols_resolve_through_the_table(self):
        encoder = Encoder(['story'])
        data = encoder.encode([Sym('$145'), Sym('story'), Sym('name'), {'story': 1}])
        symbols = ['', '$ion', '$ion_1_0', '$ion_symbol_table', 'name'] + [''] * (YJ_MAX_ID - 4) + ['story']
        values = IonReader(data, symbols).single()
        assert values == ['$145', 'story', 'name', {'story': 1}]
        assert all(isinstance(value, IonSymbol) for value in values[:3])
        assert IonReader(Encoder().encode(Sym('$9999')), symbols).single() == '$9999'

    def test_annotations_padding_typed_nulls_and_decimals(self):
        data = (BVM + Encoder().encode(Annot(['$10', '$11'], [1]))
                + b'\x01\x00'  # two bytes of padding at top level
                + bytes([0xBE, 0x84, 0x2F, 0xDF, 0x21, 0x01])  # list (long form): null.int, null.struct, 1
                + bytes([0xD5, 0x8A, 0x00]) + bytes([0x83, 0x21, 0x07])  # struct with padding field, $10: 7
                + bytes([0x52, 0xC1, 0x0F]) + bytes([0x52, 0x81, 0x8F])  # decimals 1.5 and -150
                + bytes([0x44]) + struct.pack('>f', 0.5) + b'\x40')
        assert IonReader(data, []).values() == [[1], [None, None, 1], {'$3': 7}, 1.5, -150.0, 0.5, 0.0]

    def test_sorted_struct(self):
        body = varuint(10) + Encoder().encode("a")
        assert IonReader(bytes([0xD1]) + varuint(len(body)) + body, []).single() == {'$10': "a"}

    @pytest.mark.parametrize("data", [b'\x8e', b'\x85abc', b'\xb3\x21\x01\x21', b'\xf0', b'\x43abc', b'\xe3\x81\x8a'])
    def test_invalid(self, data):
        with pytest.raises(ValueError):
            IonReader(data, []).single()


class TestKfxDocumentParser:

    def test_single_container_book(self, tmp_path):
        document = parse(tmp_path, container(MAIN_FRAGMENTS + METADATA_FRAGMENTS))
        assert document.content.split("\n\n") == BOOK_TEXT
        assert document.format == "kfx" and document.suggested_title == "Die Straße"

    def test_kfx_zip_with_containers_of_their_own_symbol_tables(self, tmp_path):
        # The metadata container numbers its local symbols differently from the main container
        package = kfx_zip([
            ("book.azw", container(MAIN_FRAGMENTS)),
            ("book.res", container(METADATA_FRAGMENTS, symbol_order=["other", "symbols", "first"])),
            ("book.voucher.txt", b"not a container, ignored"),
        ])
        document = parse(tmp_path, package, "Roman.kfx-zip")
        assert document.content.split("\n\n") == BOOK_TEXT
        assert document.suggested_title == "Die Straße"

    def test_metadata_title_and_storylines_without_reading_order(self, tmp_path):
        fragments = [fragment for fragment in MAIN_FRAGMENTS if fragment[0] not in ('$538', '$260')]
        document = parse(tmp_path, container(fragments + [METADATA_FRAGMENTS[1]]))
        # Storylines in fragment order; the sidebar is not repeated after its embedding
        assert document.content.split("\n\n") == BOOK_TEXT
        assert document.suggested_title == "Older title"

    def test_content_strings_without_structure(self, tmp_path):
        document = parse(tmp_path, container([MAIN_FRAGMENTS[0]]), "Notizen.kfx")
        assert document.content.split("\n\n")[:2] == ["Kapitel Eins", "Die Straße war leer,\nüber den Dächern."]
        assert document.content.endswith("unused")
        assert document.suggested_title == "Notizen"

    def test_dangling_references_are_skipped(self, tmp_path):
        story = ('$259', 'story', {'$146': [
            text(ref('missing', 0)), text(ref('content_1', 99)), Sym('no_structure'),
            {'$176': Sym('no_story')}, text(ref('content_1', 7)),
        ]})
        document = parse(tmp_path, container([MAIN_FRAGMENTS[0], story]))
        assert document.content == "Epilog"

    @pytest.mark.parametrize("data", [
        b"\xeaDRMION\xee" + bytes(100),
        container(MAIN_FRAGMENTS, drm_scheme=1),
    ])
    def test_protected(self, tmp_path, data):
        assert error_key(tmp_path, data) == "error_document_protected"

    def test_protected_kfx_zip(self, tmp_path):
        package = kfx_zip([("book.azw", b"\xeaDRMION\xee" + bytes(100)), ("book.res", container(METADATA_FRAGMENTS))])
        assert error_key(tmp_path, package, "book.kfx-zip") == "error_document_protected"

    def test_no_text(self, tmp_path):
        data = container([('$145', 'content_1', {'name': Sym('content_1'), '$146': ["  ", "\n"]})]
                         + METADATA_FRAGMENTS)
        assert error_key(tmp_path, data) == "error_document_no_text"

    @pytest.mark.parametrize("data", [
        b"",
        b"BOOKMOBI" * 20,
        b"CONT" + bytes(10),
        container(MAIN_FRAGMENTS)[:300],
        kfx_zip([("readme.txt", b"no containers here")]),
        b"PK\x03\x04 broken zip",
    ])
    def test_unreadable(self, tmp_path, data):
        assert error_key(tmp_path, data) == "error_document_unreadable"

    def test_invalid_entity(self, tmp_path):
        data = bytearray(container(MAIN_FRAGMENTS))
        position = data.index(b"ENTY")
        data[position:position + 4] = b"XXXX"
        assert error_key(tmp_path, bytes(data)) == "error_document_unreadable"

    def test_registered_in_container(self, tmp_path):
        registry = DependencyContainer(str(tmp_path)).document_parser_registry()
        assert "*.kfx" in registry.file_patterns() and "*.kfx-zip" in registry.file_patterns()
        assert "KFX" in registry.format_names()
        assert registry.is_supported("Book.KFX-ZIP")
