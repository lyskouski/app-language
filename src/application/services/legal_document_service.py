# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Legal documents (Privacy Policy, Terms of Use) shipped as localized Markdown in assets/l10n."""

import re
from pathlib import Path

from lib.app_paths import ASSETS_DIR

PRIVACY_POLICY = 'privacy_policy'
TERMS_OF_USE = 'terms_of_use'

_DEFAULT_DIR = ASSETS_DIR / 'l10n'
_LINK = re.compile(r'\[([^\]]*)\]\(((?:https?://|mailto:)[^)\s]+)\)')
_AUTOLINK = re.compile(r'(https?://[^\s)\]]+)|(?<![\w.])([\w.+-]+@[\w-]+(?:\.[\w-]+)+)')
_BOLD = re.compile(r'\*\*(.+?)\*\*')
_HEADING = re.compile(r'^(#{1,6})\s+(.*)$')
_LIST_ITEM = re.compile(r'^[-*]\s+(.*)$')

class LegalDocumentService:
    """Loads a legal document in the interface language and converts it to Kivy markup paragraphs."""

    def __init__(self, directory: Path = _DEFAULT_DIR):
        self._directory = Path(directory)

    @staticmethod
    def locale_suffix(locale: str) -> str:
        """Interface locale (e.g. 'PT-BR') to the file suffix (e.g. 'pt_br')."""
        return (locale or 'EN').strip().lower().replace('-', '_')

    def path(self, name: str, locale: str) -> Path:
        """Path of the localized document, falling back to English."""
        localized = self._directory / f'{name}_{self.locale_suffix(locale)}.md'
        return localized if localized.exists() else self._directory / f'{name}_en.md'

    def load(self, name: str, locale: str) -> str:
        return self.path(name, locale).read_text(encoding='utf-8')

    def paragraphs(self, name: str, locale: str) -> list:
        """Document as a list of Kivy markup paragraphs (one Label each: a single huge texture can exceed GPU limits)."""
        return self.to_markup(self.load(name, locale))

    @staticmethod
    def escape(text: str) -> str:
        return text.replace('&', '&amp;').replace('[', '&bl;').replace(']', '&br;')

    @classmethod
    def _plain(cls, text: str) -> str:
        """Escape text without Markdown links, turning bare URLs and e-mails into references."""
        result, position = [], 0
        for match in _AUTOLINK.finditer(text):
            result.append(cls.escape(text[position:match.start()]))
            target = match.group(1) or f'mailto:{match.group(2)}'
            result.append(f'[ref={target}][u]{cls.escape(match.group(0))}[/u][/ref]')
            position = match.end()
        result.append(cls.escape(text[position:]))
        return ''.join(result)

    @classmethod
    def inline(cls, text: str) -> str:
        """Escape the text and turn Markdown links, URLs and e-mails into clickable references, **bold** into bold."""
        result, position = [], 0
        for match in _LINK.finditer(text):
            result.append(cls._plain(text[position:match.start()]))
            result.append(f'[ref={match.group(2)}][u]{cls.escape(match.group(1))}[/u][/ref]')
            position = match.end()
        result.append(cls._plain(text[position:]))
        return _BOLD.sub(r'[b]\1[/b]', ''.join(result))

    @classmethod
    def to_markup(cls, markdown: str) -> list:
        """
        Split Markdown into paragraphs: the first heading is the title, other headings are section titles,
        wrapped lines are joined and list items are kept on their own lines.
        """
        result, has_title = [], False
        for block in re.split(r'\n\s*\n', markdown.replace('\r\n', '\n')):
            lines = [line.strip() for line in block.strip().split('\n') if line.strip()]
            if not lines:
                continue
            heading = _HEADING.match(lines[0])
            if heading:
                size = '18sp' if has_title else '22sp'
                has_title = True
                result.append(f'[size={size}][b]{cls.inline(heading.group(2))}[/b][/size]')
                lines = lines[1:]
                if not lines:
                    continue
            items = []
            for line in lines:
                item = _LIST_ITEM.match(line)
                if item:
                    items.append('• ' + item.group(1))
                elif items:
                    items[-1] += ' ' + line
                else:
                    items.append(line)
            result.append('\n'.join(cls.inline(item) for item in items))
        return result
