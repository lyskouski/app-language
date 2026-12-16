# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for SQLiteVocabularyRepository."""

import pytest

from domain.entities.vocabulary_item import VocabularyItem
from infrastructure.persistence.database_connection import DatabaseConnection
from infrastructure.persistence.sqlite_vocabulary_repository import (
    SQLiteVocabularyRepository,
)


class TestSQLiteVocabularyRepository:
    """Test SQLite-based vocabulary repository."""

    @pytest.fixture
    def db_connection(self, tmp_path):
        """Create a temporary database connection for testing."""
        db_path = str(tmp_path / "test_tlum.db")
        return DatabaseConnection(db_path)

    @pytest.fixture
    def repository(self, db_connection):
        """Create a repository instance for testing."""
        return SQLiteVocabularyRepository(db_connection)

    def test_load_by_language_pair(self, repository, db_connection):
        """Test loading vocabulary by language pair."""
        # Arrange - Insert test data
        items = [
            VocabularyItem("hello", "hola", "hello.mp3", "hello.jpg"),
            VocabularyItem("world", "mundo"),
            VocabularyItem("good", "bueno", "good.mp3")
        ]
        repository.save_vocabulary_items("EN", "ES", items)

        # Act
        loaded_items = repository.load_by_language_pair("EN", "ES")

        # Assert
        assert len(loaded_items) == 3
        assert loaded_items[0].origin == "hello"
        assert loaded_items[0].translation == "hola"
        assert loaded_items[0].sound == "hello.mp3"
        assert loaded_items[0].image == "hello.jpg"

        assert loaded_items[1].origin == "world"
        assert loaded_items[1].translation == "mundo"
        assert loaded_items[1].sound is None
        assert loaded_items[1].image is None

    def test_save_vocabulary_items(self, repository):
        """Test saving vocabulary items to database."""
        # Arrange
        items = [
            VocabularyItem("cat", "gato"),
            VocabularyItem("dog", "perro", "dog.mp3")
        ]

        # Act
        repository.save_vocabulary_items("EN", "ES", items)

        # Assert - reload and verify
        loaded_items = repository.load_by_language_pair("EN", "ES")
        assert len(loaded_items) == 2
        assert loaded_items[0].origin == "cat"
        assert loaded_items[1].origin == "dog"
        assert loaded_items[1].sound == "dog.mp3"

    def test_load_by_language_pair_and_category(self, repository):
        """Test loading only the vocabulary of one category (study set of a practice)."""
        repository.save_vocabulary_items("EN", "PL", [
            VocabularyItem("cat", "kot", category="Animals"),
            VocabularyItem("one", "jeden", category="Numbers"),
            VocabularyItem("dog", "pies", category="Animals"),
        ])

        loaded_items = repository.load_by_language_pair("EN", "PL", "Animals")

        assert [item.origin for item in loaded_items] == ["cat", "dog"]
        assert repository.load_by_language_pair("EN", "PL", "Unit 1.2") == []

    def test_replace_existing_items(self, repository):
        """Test replacing existing vocabulary items."""
        # Arrange - Initial data
        initial_items = [
            VocabularyItem("old1", "viejo1"),
            VocabularyItem("old2", "viejo2")
        ]
        repository.save_vocabulary_items("EN", "ES", initial_items, replace=True)

        # Act - Replace with new data
        new_items = [VocabularyItem("new1", "nuevo1")]
        repository.save_vocabulary_items("EN", "ES", new_items, replace=True)

        # Assert
        loaded_items = repository.load_by_language_pair("EN", "ES")
        assert len(loaded_items) == 1
        assert loaded_items[0].origin == "new1"

    def test_save_vocabulary_items_rejects_duplicate_word_in_same_category(self, repository):
        """Test duplicate origin in the same category is rejected when appending."""
        repository.save_vocabulary_items(
            "EN",
            "ES",
            [VocabularyItem("hello", "hola", category="verbs")],
            replace=False,
        )

        with pytest.raises(ValueError, match="Word already exists"):
            repository.save_vocabulary_items(
                "EN",
                "ES",
                [VocabularyItem(" hello ", "saludo", category="Verbs")],
                replace=False,
            )


    def test_update_vocabulary_item(self, repository):
        """Test editing an item replaces its fields in place, keeping its position."""
        old_item = VocabularyItem("cat", "gato", category="Animals")
        repository.save_vocabulary_items("EN", "ES", [
            old_item,
            VocabularyItem("dog", "perro", category="Animals"),
        ])

        new_item = VocabularyItem("kitten", "gatito", "kitten.mp3", "kitten.png", category="Animals")
        updated = repository.update_vocabulary_item("EN", "ES", old_item, new_item)

        assert updated == 1
        assert repository.load_by_language_pair("EN", "ES") == [
            new_item,
            VocabularyItem("dog", "perro", category="Animals"),
        ]

    def test_update_vocabulary_item_keeps_same_origin(self, repository):
        """Test editing only the translation of an item does not trip the duplicate check."""
        old_item = VocabularyItem("cat", "gato", category="Animals")
        repository.save_vocabulary_items("EN", "ES", [old_item])

        new_item = VocabularyItem("Cat", "gata", category="Animals")
        assert repository.update_vocabulary_item("EN", "ES", old_item, new_item) == 1
        assert repository.load_by_language_pair("EN", "ES") == [new_item]

    def test_update_vocabulary_item_rejects_duplicate_word(self, repository):
        """Test renaming an item to another word of the same category is rejected."""
        old_item = VocabularyItem("cat", "gato", category="Animals")
        repository.save_vocabulary_items("EN", "ES", [
            old_item,
            VocabularyItem("dog", "perro", category="Animals"),
        ])

        with pytest.raises(ValueError, match="Word already exists"):
            repository.update_vocabulary_item(
                "EN", "ES", old_item, VocabularyItem(" Dog ", "gato", category="Animals")
            )

        assert repository.load_by_language_pair("EN", "ES")[0] == old_item

    def test_update_missing_vocabulary_item(self, repository):
        """Test editing an item that is no longer stored updates nothing."""
        repository.save_vocabulary_items("EN", "ES", [VocabularyItem("cat", "gato")])

        updated = repository.update_vocabulary_item(
            "EN", "ES", VocabularyItem("bird", "pajaro"), VocabularyItem("owl", "buho")
        )

        assert updated == 0
        assert repository.load_by_language_pair("EN", "ES") == [VocabularyItem("cat", "gato")]


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
