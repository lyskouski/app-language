# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for LegalDocumentService (Privacy Policy and Terms of Use)."""

import re

import pytest

from application.services.legal_document_service import (
    PRIVACY_POLICY,
    TERMS_OF_USE,
    LegalDocumentService,
)
from l18n.labels import labels

DOCUMENTS = (PRIVACY_POLICY, TERMS_OF_USE)


def _headings(text):
    return re.findall(r'^(#{1,3}) ', text, flags=re.MULTILINE)


def _effective_date(text):
    return re.search(r'\d{4}-\d{2}-\d{2}', text).group(0)


class TestLegalDocumentService:

    @pytest.fixture
    def service(self):
        return LegalDocumentService()

    @pytest.mark.parametrize('locale, suffix', [('EN', 'en'), ('PT-BR', 'pt_br'), ('ZH-TW', 'zh_tw'), ('', 'en')])
    def test_locale_suffix(self, locale, suffix):
        assert LegalDocumentService.locale_suffix(locale) == suffix

    def test_falls_back_to_english(self, tmp_path):
        (tmp_path / 'privacy_policy_en.md').write_text('## Privacy', encoding='utf-8')
        service = LegalDocumentService(tmp_path)
        assert service.path(PRIVACY_POLICY, 'XX') == tmp_path / 'privacy_policy_en.md'
        assert service.load(PRIVACY_POLICY, 'XX') == '## Privacy'

    def test_to_markup_joins_lines_and_formats_headings(self):
        paragraphs = LegalDocumentService.to_markup('## Title\n\nDate: 1\n\n### Section\nfirst line\nsecond line\n')
        assert paragraphs == [
            '[size=22sp][b]Title[/b][/size]',
            'Date: 1',
            '[size=18sp][b]Section[/b][/size]',
            'first line second line',
        ]

    def test_inline_escapes_markup_and_links_references(self):
        text = LegalDocumentService.inline('[CC](https://example.com/a) & [x] https://site.org or a@b.pl')
        assert '[ref=https://example.com/a][u]CC[/u][/ref]' in text
        assert '&amp; &bl;x&br;' in text
        assert '[ref=https://site.org][u]https://site.org[/u][/ref]' in text
        assert '[ref=mailto:a@b.pl][u]a@b.pl[/u][/ref]' in text

    def test_inline_keeps_mailto_links_and_bold(self):
        text = LegalDocumentService.inline('**Mic**: at [a@b.pl](mailto:a@b.pl).')
        assert text == '[b]Mic[/b]: at [ref=mailto:a@b.pl][u]a@b.pl[/u][/ref].'

    def test_to_markup_keeps_list_items_on_own_lines(self):
        paragraphs = LegalDocumentService.to_markup('# Title\n\n## Section\n\n- one\n  more\n- two\n')
        assert paragraphs == [
            '[size=22sp][b]Title[/b][/size]',
            '[size=18sp][b]Section[/b][/size]',
            '\u2022 one more\n\u2022 two',
        ]

    @pytest.mark.parametrize('name', DOCUMENTS)
    @pytest.mark.parametrize('locale', sorted(labels))
    def test_every_interface_locale_has_documents(self, service, name, locale):
        """Each interface language ships its own translation with the structure of the English original."""
        path = service.path(name, locale)
        assert path.name == f'{name}_{service.locale_suffix(locale)}.md'
        text = path.read_text(encoding='utf-8')
        assert _headings(text) == _headings(service.load(name, 'EN'))
        assert _effective_date(text) == _effective_date(service.load(name, 'EN'))
        assert service.paragraphs(name, locale)
