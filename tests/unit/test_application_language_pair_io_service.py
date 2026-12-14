# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for LanguagePairIOService import modes (replace / merge)."""

import json

import pytest

from application.services.language_pair_io_service import LanguagePairIOService
from domain.entities.vocabulary_item import VocabularyItem
from infrastructure.persistence.database_connection import DatabaseConnection
from infrastructure.persistence.sqlite_config_repository import SQLiteConfigRepository
from infrastructure.persistence.sqlite_vocabulary_repository import (
    SQLiteVocabularyRepository,
)


@pytest.fixture
def vocab_repo(tmp_path):
    return SQLiteVocabularyRepository(DatabaseConnection(str(tmp_path / 'test_tlum.db')))


@pytest.fixture
def service(vocab_repo):
    return LanguagePairIOService(vocab_repo, SQLiteConfigRepository(vocab_repo._db))


@pytest.fixture
def stored(vocab_repo):
    """Vocabulary already in the database before the import."""
    vocab_repo.save_vocabulary_items('EN', 'DE', [
        VocabularyItem('Katze', 'cat', category='Animals'),
        VocabularyItem('Hund', 'dog', category='Animals'),
    ])


def _write_file(tmp_path, vocabulary):
    path = tmp_path / 'pair.json'
    path.write_text(json.dumps({
        'locale_from': 'EN',
        'locale_to': 'DE',
        'categories': [{'name': 'Animals'}],
        'vocabulary': vocabulary,
    }), encoding='utf-8')
    return str(path)


def _words(vocab_repo):
    return sorted((item.origin, item.translation) for item in vocab_repo.load_by_language_pair('EN', 'DE'))


FILE_VOCABULARY = [
    {'origin': ' katze ', 'translation': 'kitty', 'category': 'animals'},  # existing word, other spelling
    {'origin': 'Pferd', 'translation': 'horse', 'category': 'Animals'},
]


def test_merge_keeps_existing_words_and_adds_new_ones(service, vocab_repo, stored, tmp_path):
    """Test that merging does not fail on words that already exist, keeps them and adds the rest."""
    result = service.import_language_pair(_write_file(tmp_path, FILE_VOCABULARY), merge=True)

    assert _words(vocab_repo) == [('Hund', 'dog'), ('Katze', 'cat'), ('Pferd', 'horse')]
    assert result['vocabulary_imported'] == 1
    assert result['vocabulary_skipped'] == 1


def test_merge_of_own_export_adds_nothing(service, vocab_repo, stored, tmp_path):
    """Test that re-importing an exported pair with merge succeeds without duplicating words."""
    path = str(tmp_path / 'export.json')
    service.export_language_pair('EN', 'DE', path)

    result = service.import_language_pair(path, merge=True)

    assert _words(vocab_repo) == [('Hund', 'dog'), ('Katze', 'cat')]
    assert result['vocabulary_imported'] == 0
    assert result['vocabulary_skipped'] == 2


def test_replace_swaps_the_whole_vocabulary(service, vocab_repo, stored, tmp_path):
    """Test that importing without merge replaces the pair's vocabulary with the file's."""
    result = service.import_language_pair(_write_file(tmp_path, FILE_VOCABULARY), merge=False)

    assert _words(vocab_repo) == [(' katze ', 'kitty'), ('Pferd', 'horse')]
    assert result['vocabulary_imported'] == 2
    assert result['vocabulary_skipped'] == 0
