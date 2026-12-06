# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import os
from typing import Dict, Iterable, List

from domain.services.document_parser import (
    IDocumentParser,
    ParsedDocument,
    UnsupportedDocumentFormatError,
)


class DocumentParserRegistry:
    """
    Selects a document parser by file extension (Open/Closed: new formats are
    supported by registering a new IDocumentParser, without changing callers).
    """

    def __init__(self, parsers: Iterable[IDocumentParser] = ()):
        self._parsers: Dict[str, IDocumentParser] = {}
        for parser in parsers:
            self.register(parser)

    def register(self, parser: IDocumentParser) -> None:
        extensions = parser.extensions
        if isinstance(extensions, str):  # ('.md') instead of ('.md',)
            extensions = (extensions,)
        for extension in extensions:
            self._parsers[extension.lower()] = parser

    def supported_extensions(self) -> List[str]:
        return sorted(self._parsers)

    def file_patterns(self) -> List[str]:
        """Glob patterns for file choosers (e.g. ['*.txt'])."""
        return [f'*{extension}' for extension in self.supported_extensions()]

    def format_names(self) -> List[str]:
        """Short names of the supported formats (e.g. ['EPUB', 'TXT'])."""
        return sorted({parser.format.upper() for parser in self._parsers.values()})

    def is_supported(self, file_path: str) -> bool:
        return self._extension(file_path) in self._parsers

    def parse(self, file_path: str) -> ParsedDocument:
        extension = self._extension(file_path)
        parser = self._parsers.get(extension)
        if parser is None:
            raise UnsupportedDocumentFormatError(
                'error_unsupported_format',
                extension=extension or os.path.basename(file_path),
                supported=', '.join(self.supported_extensions()),
            )
        return parser.parse(file_path)

    def _extension(self, file_path: str) -> str:
        """Longest registered extension the file name ends with ('.fb2.zip' before '.zip')."""
        name = os.path.basename(file_path).lower()
        matches = [extension for extension in self._parsers if name.endswith(extension)]
        return max(matches, key=len) if matches else os.path.splitext(name)[1]
