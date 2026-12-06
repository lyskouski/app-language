# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for reading OpenDocument text (.odt) documents."""

import zipfile

import pytest

from domain.errors import LocalizedError
from infrastructure.di.container import DependencyContainer
from infrastructure.documents.odt_parser import OdtDocumentParser

NS = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
      'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
      'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
      'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
      'xmlns:xlink="http://www.w3.org/1999/xlink"')
MANIFEST_NS = 'xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"'

BODY = """
<text:sequence-decls><text:sequence-decl text:name="Table"/></text:sequence-decls>
<text:tracked-changes><text:changed-region text:id="c1"><text:deletion>
    <text:p>gelöscht</text:p></text:deletion></text:changed-region></text:tracked-changes>
<text:h text:outline-level="1">Der Process</text:h>
<text:p>Jemand mußte Josef K. <text:span>verleumdet</text:span> haben,<text:tab/>denn<text:change text:change-id="c1"/>
    ohne<text:s text:c="3"/>daß <text:a xlink:href="#x">er etwas Böses</text:a><text:bookmark text:name="b"/>
    <text:line-break/>getan hätte.<text:note text:note-class="footnote"><text:note-citation>1</text:note-citation>
    <text:note-body><text:p>Fußnote</text:p></text:note-body></text:note></text:p>
<text:p/>
<text:list>
  <text:list-item><text:p>erster Punkt</text:p><text:p>Fortsetzung</text:p></text:list-item>
  <text:list-item><text:p>zweiter Punkt</text:p>
    <text:list><text:list-item><text:p>Unterpunkt</text:p></text:list-item></text:list></text:list-item>
</text:list>
<table:table><table:table-column/>
  <table:table-header-rows><table:table-row><table:table-cell><text:p>Wort</text:p></table:table-cell>
    <table:table-cell><text:p>Bedeutung</text:p></table:table-cell></table:table-row></table:table-header-rows>
  <table:table-row><table:table-cell><text:p>Gericht</text:p></table:table-cell>
    <table:covered-table-cell/><table:table-cell><text:p>court</text:p></table:table-cell></table:table-row>
</table:table>
<text:section><text:p>Im Abschnitt</text:p></text:section>
<text:p><draw:frame><draw:text-box><text:p>Textfeld</text:p></draw:text-box></draw:frame></text:p>
"""

EXPECTED = [
    "Der Process",
    "Jemand mußte Josef K. verleumdet haben, denn ohne   daß er etwas Böses\ngetan hätte.[1]",
    "• erster Punkt",
    "Fortsetzung",
    "• zweiter Punkt",
    "• Unterpunkt",
    "Wort   Bedeutung",
    "Gericht   court",
    "Im Abschnitt",
    "Textfeld",
]


def make_odt(path, body=BODY, title="Der Process", encrypted=False):
    with zipfile.ZipFile(path, "w") as package:
        package.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        encryption = '<manifest:encryption-data manifest:checksum="x"/>' if encrypted else ''
        package.writestr("META-INF/manifest.xml",
                         f'<manifest:manifest {MANIFEST_NS}>'
                         '<manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.'
                         'opendocument.text"/><manifest:file-entry manifest:full-path="content.xml" '
                         f'manifest:media-type="text/xml">{encryption}</manifest:file-entry></manifest:manifest>')
        package.writestr("content.xml",
                         f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {NS}>'
                         f'<office:body><office:text>{body}</office:text></office:body></office:document-content>')
        if title is not None:
            package.writestr("meta.xml",
                             '<office:document-meta xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
                             'xmlns:dc="http://purl.org/dc/elements/1.1/"><office:meta>'
                             f'<dc:title>{title}</dc:title></office:meta></office:document-meta>')
    return path


class TestOdtParser:
    def test_reads_document_body(self, tmp_path):
        document = OdtDocumentParser().parse(str(make_odt(tmp_path / "process.odt")))
        assert document.format == "odt"
        assert document.suggested_title == "Der Process"
        assert document.content.split("\n\n") == EXPECTED

    def test_spaces_around_inline_elements(self, tmp_path):
        body = '<text:p>ein <text:span>kleines</text:span> <text:span>Wort</text:span>,  hier</text:p>'
        document = OdtDocumentParser().parse(str(make_odt(tmp_path / "a.odt", body=body)))
        assert document.content == "ein kleines Wort, hier"

    @pytest.mark.parametrize("title", [None, "", "   "])
    def test_title_falls_back_to_file_name(self, tmp_path, title):
        path = make_odt(tmp_path / "Kafka.odt", title=title)
        assert OdtDocumentParser().parse(str(path)).suggested_title == "Kafka"

    def test_password_protected(self, tmp_path):
        with pytest.raises(LocalizedError) as error:
            OdtDocumentParser().parse(str(make_odt(tmp_path / "secret.odt", encrypted=True)))
        assert error.value.key == "error_document_protected"

    @pytest.mark.parametrize("kind", ["not_zip", "no_content", "broken_xml"])
    def test_unreadable(self, tmp_path, kind):
        path = tmp_path / "broken.odt"
        if kind == "not_zip":
            path.write_bytes(b"plain text")
        else:
            with zipfile.ZipFile(path, "w") as package:
                package.writestr("mimetype", "application/vnd.oasis.opendocument.text")
                if kind == "broken_xml":
                    package.writestr("content.xml", "<office:document-content")
        with pytest.raises(LocalizedError) as error:
            OdtDocumentParser().parse(str(path))
        assert error.value.key == "error_document_unreadable"

    def test_document_without_text(self, tmp_path):
        with pytest.raises(LocalizedError) as error:
            OdtDocumentParser().parse(str(make_odt(tmp_path / "empty.odt", body="<text:p/><text:p> </text:p>")))
        assert error.value.key == "error_document_no_text"

    def test_registered_in_container(self, tmp_path):
        registry = DependencyContainer(str(tmp_path)).document_parser_registry()
        assert "*.odt" in registry.file_patterns()
        assert "ODT" in registry.format_names()
