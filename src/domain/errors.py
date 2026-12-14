# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

from collections.abc import Callable

from l18n.labels_en import labels_en


class LocalizedError(ValueError):
    """
    Error whose message is a localization key with parameters, e.g.
    LocalizedError('error_file_not_found', path='/tmp/a.txt').

    Layers below the UI have no interface locale: `str(error)` renders the English label
    (logs, tests), while the UI renders it for the current locale via `render(translate)`.
    """

    def __init__(self, key: str, **params):
        self.key = key
        self.params = params
        super().__init__(self.render(lambda k: labels_en.get(k, k)))

    def render(self, translate: Callable[[str], str]) -> str:
        template = translate(self.key)
        try:
            return template.format(**self.params)
        except (KeyError, IndexError, ValueError):
            return template
