# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for reading Rich Text Format (.rtf) documents."""

import pytest

from domain.errors import LocalizedError
from infrastructure.di.container import DependencyContainer
from infrastructure.documents.rtf_parser import RtfDocumentParser

HEADER = (r"{\rtf1\ansi\ansicpg1252\deff0"
          r"{\fonttbl{\f0\froman\fcharset0 Times New Roman;}{\f1\fswiss\fcharset204 Arial;}"
          r"{\f2\fnil\fcharset128 MS Mincho;}{\f3\fnil\fcharset2 Symbol;}}"
          r"{\colortbl;\red0\green0\blue0;}{\stylesheet{\s0 Normal;}}"
          r"{\info{\title Der Proce\'df}{\author Franz Kafka}}"
          "\n")

BODY = (
    r"{\header \pard Kopfzeile\par}"
    r"\pard\plain Jemand mu\'dfte Josef K. {\b verleumdet} haben,\tab denn"
    r"{\*\bkmkstart b1}{\*\bkmkend b1} ohne da\u223?\u223? er etwas "
    r"{\field{\*\fldinst HYPERLINK \"https://example.com\"}{\fldrslt B\'f6ses}}"
    r"{\v versteckt}\line getan h\'e4tte.{\super\chftn}{\footnote\pard{\super\chftn} Fu\'dfnote\par}\par"
    "\n"
    r"\pard {\f1 \'cf\'f0\'e8\'e2\'e5\'f2}, {\f2 \'82\'a0\'82\'a2} \u-10179?\u-8704? ?\par"
    r"{\pict\wmetafile8 0102030405060708}"
    r"{\*\shppict{\pict\pngblip 89504e47}}"
    r"\pard{\listtext\f3 \'b7\tab}erster Punkt\par"
    r"\pard{\listtext 2.\tab}zweiter Punkt\par"
    r"\trowd\cellx1000\cellx2000\pard\intbl Wort\cell Bedeutung\cell\row"
    r"\trowd\pard\intbl Gericht\par vor\cell court\cell\row"
    r"\pard \emdash \ldblquote Zitat\rdblquote\~Ende \{x\}\par"
    r"{\*\unknowndestination nicht zeigen}"
    r"\sect Zweiter Abschnitt {\pict\bin4 {}\\}abc"  # binary data may contain braces
    "}"
)

EXPECTED = [
    "Jemand mußte Josef K. verleumdet haben, denn ohne daßß er etwas Böses\ngetan hätte.[1]",
    "Привет, あい \U0001F600 ?",
    "• erster Punkt",
    "2. zweiter Punkt",
    "Wort   Bedeutung",
    "Gericht vor   court",
    "—“Zitat” Ende {x}",
    "Zweiter Abschnitt abc",
]


def make_rtf(path, body=BODY, header=HEADER):
    path.write_bytes((header + body).encode("latin-1"))
    return path


class TestRtfParser:
    def test_reads_document_body(self, tmp_path):
        document = RtfDocumentParser().parse(str(make_rtf(tmp_path / "process.rtf")))
        assert document.format == "rtf"
        assert document.suggested_title == "Der Proceß"
        assert document.content.split("\n\n") == EXPECTED

    def test_raw_8bit_text_and_code_page(self, tmp_path):
        path = tmp_path / "ru.rtf"
        path.write_bytes(r"{\rtf1\ansi\ansicpg1251 ".encode() + "Мир и \\'e2\\'ee\\'e9\\'ed\\'e0}".encode("cp1251"))
        document = RtfDocumentParser().parse(str(path))
        assert document.content == "Мир и война"
        assert document.suggested_title == "ru"

    def test_mac_textedit_unicode(self, tmp_path):
        rtf = (r"{\rtf1\ansi\ansicpg1252\cocoartf2709{\fonttbl\f0\fswiss\fcharset0 Helvetica;}"
               "\n" r"\pard\tx566\pardirnatural\f0\fs24 \cf0 Caf\'e9 \uc0\u8364 5" "\\\n" r"Neue Zeile}")
        document = RtfDocumentParser().parse(str(make_rtf(tmp_path / "note.rtf", body="", header=rtf)))
        assert document.content == "Café €5\n\nNeue Zeile"

    @pytest.mark.parametrize("data", [b"plain text", b"PK\x03\x04zip", b""])
    def test_unreadable(self, tmp_path, data):
        path = tmp_path / "broken.rtf"
        path.write_bytes(data)
        with pytest.raises(LocalizedError) as error:
            RtfDocumentParser().parse(str(path))
        assert error.value.key == "error_document_unreadable"

    def test_unterminated_document_is_read(self, tmp_path):
        path = make_rtf(tmp_path / "cut.rtf", header=r"{\rtf1\ansi Abgeschnitten\par mitten\\", body="")
        assert RtfDocumentParser().parse(str(path)).content == "Abgeschnitten\n\nmitten\\"

    def test_document_without_text(self, tmp_path):
        with pytest.raises(LocalizedError) as error:
            RtfDocumentParser().parse(str(make_rtf(tmp_path / "empty.rtf", body=r"\pard\par{\pict 0102}}")))
        assert error.value.key == "error_document_no_text"

    def test_registered_in_container(self, tmp_path):
        registry = DependencyContainer(str(tmp_path)).document_parser_registry()
        assert "*.rtf" in registry.file_patterns()
        assert "RTF" in registry.format_names()
