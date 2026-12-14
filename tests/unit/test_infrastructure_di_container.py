# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for DependencyContainer."""

import pytest

from infrastructure.di.container import DependencyContainer


class TestDependencyInjection:
    """Test dependency injection container."""

    @pytest.fixture
    def container(self, tmp_path):
        """Create a DI container instance for testing."""
        return DependencyContainer(str(tmp_path))

    def test_vocabulary_repository_singleton(self, container):
        """Test that vocabulary repository is a singleton."""
        repo1 = container.vocabulary_repository()
        repo2 = container.vocabulary_repository()

        assert repo1 is repo2
        # Verify it's the SQLite implementation
        from infrastructure.persistence.sqlite_vocabulary_repository import (
            SQLiteVocabularyRepository,
        )
        assert isinstance(repo1, SQLiteVocabularyRepository)

    def test_settings_service_singleton(self, container):
        """Test that settings service is a singleton."""
        service1 = container.settings_service()
        service2 = container.settings_service()

        assert service1 is service2

    def test_media_service_creates_new_instance(self, container):
        """Test that media service creates new instances."""
        service1 = container.media_service('en', '/path1')
        service2 = container.media_service('es', '/path2')

        # Different instances with different configs
        assert service1 is not service2

    def test_audio_comparator_available(self, container):
        """Test that audio comparator can be created."""
        comparator = container.audio_comparator()

        assert comparator is not None
        assert hasattr(comparator, 'compare_audio')

    def test_recorder_service_available(self, container):
        """Test that recorder service can be created and handles missing dependencies gracefully."""
        # Service should always be creatable, even if PortAudio is unavailable
        service = container.recorder_service()

        assert service is not None
        assert hasattr(service, 'start_recording')
        assert hasattr(service, 'stop_recording')

        # The service should exist regardless of PortAudio availability
        # Actual recording will gracefully fail if PortAudio is not available

    def test_fresh_database_initializes_startup_schema(self, tmp_path):
        """A fresh install must initialize all startup database tables."""
        container = DependencyContainer(str(tmp_path))

        languages = container.config_repository().get_all_languages()

        assert languages
        assert any(language['locale'] == 'EN' for language in languages)


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
