# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for localized error messages."""

import os
import re

from application.services.resource_service import LocalizationService
from domain.errors import LocalizedError
from l18n.labels_en import labels_en

SRC_DIR = os.path.join(os.path.dirname(__file__), '..', '..', 'src')


def test_message_is_rendered_in_english_by_default():
    error = LocalizedError('error_file_not_found', path='/tmp/a.txt')
    assert str(error) == 'File not found: /tmp/a.txt'
    assert isinstance(error, ValueError)


def test_translate_error_uses_interface_locale():
    service = LocalizationService()
    error = LocalizedError('error_category_exists', name='Verbs')
    assert service.translate_error(error, 'PL') == 'Kategoria już istnieje: Verbs'
    assert service.translate_error(RuntimeError('raw'), 'PL') == 'raw'


def test_missing_parameter_keeps_template():
    assert str(LocalizedError('error_file_not_found')) == labels_en['error_file_not_found']


def test_all_keys_used_in_sources_exist():
    """Every key raised as LocalizedError or passed to app._() in src must be a label."""
    pattern = re.compile(
        r"(?:LocalizedError|TranslationError|UnsupportedDocumentFormatError)\(\s*'(\w+)'"
        r"|app\._\(\s*['\"](\w+)['\"]"
    )
    missing = set()
    for root, _, files in os.walk(SRC_DIR):
        if 'l18n' in root:
            continue
        for name in files:
            if not name.endswith(('.py', '.kv')):
                continue
            with open(os.path.join(root, name), encoding='utf-8') as f:
                for match in pattern.finditer(f.read()):
                    key = match.group(1) or match.group(2)
                    if key not in labels_en:
                        missing.add(f"{name}: {key}")
    assert not missing, sorted(missing)
