# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import re
from html.parser import HTMLParser
from typing import List, Tuple

# Elements whose start and end separate paragraphs
_BLOCKS = {
    'address', 'article', 'aside', 'blockquote', 'dd', 'div', 'dl', 'dt', 'figcaption', 'figure',
    'footer', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'header', 'hr', 'li', 'main', 'nav', 'ol', 'p',
    'pre', 'section', 'table', 'tr', 'ul', 'body',
}
# Elements whose content is not readable text
_SKIPPED = {'head', 'script', 'style', 'svg', 'math', 'noscript', 'template', 'title'}
# Marks <br> while source whitespace (including newlines) collapses to single spaces
_LINE_BREAK = '\u2028'


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.paragraphs: List[str] = []
        self._current: List[str] = []
        self._skip_depth = 0
        self._pre_depth = 0
        self._title_parts: List[str] = []
        self._in_title = False
        self._heading_index = None  # paragraph index of the first <h1>

    def _close(self):
        text = ''.join(self._current)
        self._current = []
        if self._pre_depth:
            text = text.strip('\n')
        else:
            # \s also matches no-break spaces: they become plain spaces (easier to select and translate)
            text = '\n'.join(re.sub(r'\s+', ' ', line).strip() for line in text.split(_LINE_BREAK))
        text = text.replace(_LINE_BREAK, '\n').strip()
        if text:
            self.paragraphs.append(text)

    @property
    def title(self) -> str:
        """Document <title>, otherwise the first <h1>."""
        title = ' '.join(''.join(self._title_parts).split())
        if not title and self._heading_index is not None and self._heading_index < len(self.paragraphs):
            title = ' '.join(self.paragraphs[self._heading_index].split())
        return title

    def handle_starttag(self, tag, attrs):
        if tag == 'title':
            self._in_title = True
        if tag == 'h1' and self._heading_index is None and not self._skip_depth:
            self._close()
            self._heading_index = len(self.paragraphs)
        if tag in _SKIPPED:
            self._skip_depth += 1
        elif self._skip_depth:
            return
        elif tag in _BLOCKS:
            self._close()
            if tag == 'li':
                self._current.append('• ')
            elif tag == 'pre':
                self._pre_depth += 1
        elif tag == 'br':
            self._current.append(_LINE_BREAK)
        elif tag in ('td', 'th'):
            self._current.append('   ')
        elif tag == 'img':
            alt = dict(attrs).get('alt')
            if alt:
                self._current.append(alt)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag in _SKIPPED:
            self._skip_depth -= 1

    def handle_endtag(self, tag):
        if tag == 'title':
            self._in_title = False
        if tag in _SKIPPED:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif self._skip_depth:
            return
        elif tag in _BLOCKS:
            self._close()
            if tag == 'pre':
                self._pre_depth = max(0, self._pre_depth - 1)

    def handle_data(self, data):
        if self._in_title:
            self._title_parts.append(data)
        if not self._skip_depth:
            self._current.append(data)

    def close(self):
        super().close()
        self._close()


def html_to_text(html: str) -> str:
    """Readable text of an (X)HTML document: paragraphs separated by an empty line."""
    return html_to_text_and_title(html)[0]


def html_to_text_and_title(html: str) -> Tuple[str, str]:
    """Readable text and title (<title>, otherwise the first <h1>) of an (X)HTML document."""
    extractor = _TextExtractor()
    extractor.feed(html)
    extractor.close()
    return '\n\n'.join(extractor.paragraphs), extractor.title
