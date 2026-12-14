# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import logging
import os
import sys

import kivy.resources
from kivy.utils import platform

from application.services.media_service import KivyAudioPlaybackBackend, MediaService
from application.services.reading_service import ReadingService
from application.services.recorder_service import IRecorderController, RecorderService
from application.services.resource_service import LocalizationService, ResourceService
from application.services.settings_service import SettingsService
from application.services.theme_service import ThemeService

# Application
from application.services.vocabulary_service import VocabularyService
from domain.repositories.reading_text_repository import IReadingTextRepository
from domain.repositories.resource_repository import IResourceRepository
from domain.repositories.settings_repository import ISettingsRepository

# Domain
from domain.repositories.vocabulary_repository import IVocabularyRepository
from domain.services.audio_comparator import IAudioComparator
from domain.services.document_parser_registry import DocumentParserRegistry
from domain.services.translator import ITranslator
from domain.services.vocabulary_profiler import IVocabularyProfiler
from domain.use_cases.settings_use_cases import (
    LoadSettingsUseCase,
    UpdateLanguagePairUseCase,
    UpdateLocaleUseCase,
)
from domain.use_cases.vocabulary_use_cases import (
    LoadVocabularyUseCase,
    ShuffleVocabularyUseCase,
)
from infrastructure.documents.chm_parser import ChmDocumentParser
from infrastructure.documents.djvu_parser import DjvuDocumentParser
from infrastructure.documents.doc_parser import DocDocumentParser
from infrastructure.documents.docx_parser import DocxDocumentParser
from infrastructure.documents.epub_parser import EpubDocumentParser
from infrastructure.documents.fb2_parser import Fb2DocumentParser
from infrastructure.documents.html_parser import HtmlDocumentParser
from infrastructure.documents.kfx_parser import KfxDocumentParser
from infrastructure.documents.markdown_parser import MarkdownDocumentParser
from infrastructure.documents.mobi_parser import MobiDocumentParser
from infrastructure.documents.odt_parser import OdtDocumentParser
from infrastructure.documents.plain_text_parser import PlainTextDocumentParser
from infrastructure.documents.rtf_parser import RtfDocumentParser
from infrastructure.ml.sqlite_ml_vocabulary_profiler import SQLiteMLVocabularyProfiler

# Infrastructure - SQLite-based repositories
from infrastructure.persistence.database_connection import (
    DatabaseConnection,
    get_database,
)
from infrastructure.persistence.ini_settings_repository import IniSettingsRepository
from infrastructure.persistence.kivy_resource_repository import KivyResourceRepository
from infrastructure.persistence.sqlite_config_repository import SQLiteConfigRepository
from infrastructure.persistence.sqlite_reading_text_repository import (
    SQLiteReadingTextRepository,
)
from infrastructure.persistence.sqlite_vocabulary_repository import (
    SQLiteVocabularyRepository,
)
from infrastructure.translation.google_translator import GoogleTranslator
from infrastructure.ui.material3_theme_provider import Material3ThemeProvider
from lib.ini_config_parser import IniConfigParser

logger = logging.getLogger(__name__)


class DependencyContainer:
    """
    Dependency Injection Container - Composition Root.
    Follows Dependency Inversion Principle: wires dependencies at the outermost layer.

    This is the only place where concrete implementations are instantiated.
    """

    def __init__(self, user_data_dir: str):
        self._user_data_dir = user_data_dir
        self._instances = {}

        # Setup resource paths early (needed for database schema loading)
        self._setup_resource_paths()

        # Initialize database connection
        db_path = os.path.join(user_data_dir, 'tlum.db')
        self._db = get_database(db_path)

    def _setup_resource_paths(self):
        """Setup Kivy resource paths early for schema loading."""
        current_dir = os.path.dirname(os.path.abspath(__file__))
        persistence_dir = os.path.join(os.path.dirname(current_dir), 'persistence')
        kivy.resources.resource_add_path(persistence_dir)

    def _get_or_create(self, key: str, factory):
        """Get or create a singleton instance."""
        if key not in self._instances:
            self._instances[key] = factory()
        return self._instances[key]

    def database(self) -> DatabaseConnection:
        """Get database connection instance."""
        return self._db

    def vocabulary_repository(self) -> IVocabularyRepository:
        """Get vocabulary repository instance (SQLite-based)."""
        return self._get_or_create(
            'vocabulary_repository',
            lambda: SQLiteVocabularyRepository(self._db)
        )

    def config_repository(self) -> SQLiteConfigRepository:
        """Get configuration repository instance (SQLite-based)."""
        return self._get_or_create(
            'config_repository',
            lambda: SQLiteConfigRepository(self._db)
        )

    def settings_repository(self) -> ISettingsRepository:
        """Get settings repository instance."""
        return self._get_or_create(
            'settings_repository',
            lambda: IniSettingsRepository(self.config_parser())
        )

    def resource_repository(self) -> IResourceRepository:
        """Get resource repository instance."""
        return self._get_or_create(
            'resource_repository',
            lambda: KivyResourceRepository(self._user_data_dir)
        )

    def config_parser(self):
        """Get config parser instance."""
        return self._get_or_create(
            'config_parser',
            lambda: IniConfigParser(self.resource_repository().get_home_dir())
        )

    def vocabulary_profiler(self, data_path: str) -> IVocabularyProfiler | None:
        """Get vocabulary profiler instance (SQLite-based ML profiler)."""
        try:
            locale_from, locale_to = None, None

            # Handle database path format: db_LOCALE_FROM_LOCALE_TO
            if data_path.startswith('db_'):
                # Extract locales from database path like "db_BE_RU"
                parts = data_path[3:].split('_')  # Remove "db_" prefix
                if len(parts) >= 2:
                    locale_from = parts[0]
                    locale_to = parts[1]
            else:
                # Handle file path format: assets/data/PL/EN/store
                # e.g., "assets/data/PL/EN/store" -> locale_to=PL, locale_from=EN
                parts = data_path.replace('\\', '/').split('/')
                if 'data' in parts:
                    data_idx = parts.index('data')
                    if len(parts) > data_idx + 2:
                        locale_to = parts[data_idx + 1]
                        locale_from = parts[data_idx + 2]

            if not locale_from or not locale_to:
                logger.warning(f"Could not extract locales from path: {data_path}")
                return None

            return SQLiteMLVocabularyProfiler(self._db, locale_from, locale_to)
        except Exception as e:
            logger.warning(f"ML profiling disabled due to error: {e}")
            return None

    def audio_comparator(self) -> IAudioComparator | None:
        """Get audio comparator instance"""
        def create_audio_comparator():
            if platform == 'ios':
                try:
                    from infrastructure.audio.ios_audio_comparator import (
                        IosAudioComparator,
                    )
                    ios_comparator = IosAudioComparator()
                    if ios_comparator.is_available():
                        return ios_comparator
                except Exception as e:
                    logger.warning(f"iOS audio comparator disabled due to error: {e}")

            if platform == 'android':
                try:
                    from infrastructure.audio.android_audio_comparator import (
                        AndroidAudioComparator,
                    )
                    android_comparator = AndroidAudioComparator()
                    if android_comparator.is_available():
                        return android_comparator
                except Exception as e:
                    logger.warning(f"Android audio comparator disabled due to error: {e}")

            try:
                from infrastructure.audio.librosa_audio_comparator import (
                    LibrosaAudioComparator,
                )
                return LibrosaAudioComparator()
            except Exception as e:
                logger.warning(f"Audio comparator disabled due to error: {e}")
                return None

        return self._get_or_create(
            'audio_comparator',
            create_audio_comparator
        )

    def recorder_controller(self) -> IRecorderController:
        """Get platform-specific recorder controller."""
        if platform == 'android':
            from controller.recorder_controller_android import RecorderControllerAndroid
            return RecorderControllerAndroid()
        elif platform == 'ios':
            from controller.recorder_controller_ios import RecorderControllerIos
            return RecorderControllerIos()
        else:
            from controller.recorder_controller_desktop import RecorderControllerDesktop
            return RecorderControllerDesktop()

    # Use Cases
    def load_vocabulary_use_case(self) -> LoadVocabularyUseCase:
        """Get load vocabulary use case."""
        return self._get_or_create(
            'load_vocabulary_use_case',
            lambda: LoadVocabularyUseCase(self.vocabulary_repository())
        )

    def shuffle_vocabulary_use_case(self) -> ShuffleVocabularyUseCase:
        """Get shuffle vocabulary use case."""
        return self._get_or_create(
            'shuffle_vocabulary_use_case',
            ShuffleVocabularyUseCase
        )

    def load_settings_use_case(self) -> LoadSettingsUseCase:
        """Get load settings use case."""
        return self._get_or_create(
            'load_settings_use_case',
            lambda: LoadSettingsUseCase(self.settings_repository())
        )

    def update_locale_use_case(self) -> UpdateLocaleUseCase:
        """Get update locale use case."""
        return self._get_or_create(
            'update_locale_use_case',
            lambda: UpdateLocaleUseCase(self.settings_repository())
        )

    def update_language_pair_use_case(self) -> UpdateLanguagePairUseCase:
        """Get update language pair use case."""
        return self._get_or_create(
            'update_language_pair_use_case',
            lambda: UpdateLanguagePairUseCase(self.settings_repository())
        )

    # Services
    def vocabulary_service(self, data_path: str | None = None) -> VocabularyService:
        """Get vocabulary service instance."""
        profiler = None
        if data_path:
            profiler = self.vocabulary_profiler(data_path)

        return VocabularyService(
            self.load_vocabulary_use_case(),
            self.shuffle_vocabulary_use_case(),
            profiler
        )

    def settings_service(self) -> SettingsService:
        """Get settings service instance."""
        return self._get_or_create(
            'settings_service',
            lambda: SettingsService(
                self.load_settings_use_case(),
                self.update_locale_use_case(),
                self.update_language_pair_use_case()
            )
        )

    def media_service(self, lang: str = 'en', audio_dir: str = 'assets/data/EN/audio/') -> MediaService:
        """Get media service instance."""
        return MediaService(lang, audio_dir, self.audio_playback_backend())

    def audio_playback_backend(self):
        """Get platform-specific audio playback backend."""
        if platform == 'android':
            try:
                from controller.android_audio_playback_backend import (
                    AndroidAudioPlaybackBackend,
                )
                android_backend = AndroidAudioPlaybackBackend()
                if android_backend.is_available():
                    return android_backend
            except Exception as e:
                logger.warning(f"Android audio playback backend unavailable: {e}")

        return KivyAudioPlaybackBackend()

    def recorder_service(self) -> RecorderService:
        """Get recorder service instance."""
        return self._get_or_create(
            'recorder_service',
            lambda: RecorderService(self.recorder_controller())
        )

    def resource_service(self) -> ResourceService:
        """Get resource service instance."""
        return self._get_or_create(
            'resource_service',
            lambda: ResourceService(self.resource_repository())
        )

    def localization_service(self) -> LocalizationService:
        """Get localization service instance."""
        return self._get_or_create(
            'localization_service',
            LocalizationService
        )

    def theme_service(self) -> ThemeService:
        """Get theme service instance."""
        return self._get_or_create(
            'theme_service',
            lambda: ThemeService(Material3ThemeProvider())
        )

    def reading_text_repository(self) -> IReadingTextRepository:
        """Get repository of texts imported for reading."""
        return self._get_or_create(
            'reading_text_repository',
            lambda: SQLiteReadingTextRepository(self._db)
        )

    def document_parser_registry(self) -> DocumentParserRegistry:
        """Get document parsers by file format (register new formats here)."""
        return self._get_or_create(
            'document_parser_registry',
            self._create_document_parser_registry
        )

    @staticmethod
    def _create_document_parser_registry() -> DocumentParserRegistry:
        registry = DocumentParserRegistry([
            PlainTextDocumentParser(),
            MarkdownDocumentParser(),
            HtmlDocumentParser(),
            EpubDocumentParser(),
            Fb2DocumentParser(),
            DocDocumentParser(),
            DocxDocumentParser(),
            OdtDocumentParser(),
            RtfDocumentParser(),
            ChmDocumentParser(),
            DjvuDocumentParser(),
            MobiDocumentParser(),
            KfxDocumentParser(),
        ])
        try:
            from infrastructure.documents.pdf_parser import PdfDocumentParser
            registry.register(PdfDocumentParser())
            from infrastructure.documents.azw4_parser import Azw4DocumentParser
            registry.register(Azw4DocumentParser())  # Print Replica: embedded PDF
        except ImportError as e:
            logger.warning(f"PDF reading disabled (pypdf unavailable): {e}")
        return registry

    def translator(self) -> ITranslator:
        """Get translator instance."""
        return self._get_or_create('translator', GoogleTranslator)

    def reading_service(self) -> ReadingService:
        """Get reading service instance."""
        return self._get_or_create(
            'reading_service',
            lambda: ReadingService(
                self.reading_text_repository(),
                self.document_parser_registry(),
                self.translator(),
                self.vocabulary_repository(),
            )
        )

    def setup_kivy_resources(self):
        """Setup Kivy resource paths."""
        home_dir = self.resource_repository().get_home_dir()
        kivy.resources.resource_paths.insert(0, home_dir)
        kivy.resources.resource_add_path(os.getcwd())
        current_dir = os.path.dirname(os.path.abspath(__file__))
        # Go up two levels from infrastructure/di to src
        src_dir = os.path.dirname(os.path.dirname(current_dir))
        kivy.resources.resource_add_path(src_dir)
        kivy.resources.resource_add_path(os.path.dirname(src_dir))
        # infrastructure/persistence (database schema) is already added by _setup_resource_paths()
        if getattr(sys, 'frozen', False):
            kivy.resources.resource_add_path(sys._MEIPASS)
