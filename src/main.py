# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

# Initialization:
# > python -m venv kivy_venv
# > source kivy_venv/Scripts/activate [OR] source kivy_venv/bin/activate
# > pip install -r requirements-dev.txt
# > python ./src/main.py

# Initialization for Android/iOS (with Buildozer):
# NOTE: Android target is not available on Windows-native Buildozer.
#       Use Linux (recommended: WSL2 on Windows) to build Android APK/AAB.
# > python3 -m pip install --user -U buildozer
# > buildozer -v android debug

# Dependencies:
# > choco install ffmpeg

import logging
import os
import kivy.resources
from kivy.config import Config

from l18n.script_fonts import font_for_text, install_script_fallback, register_fonts
from lib.app_paths import ASSETS_DIR

logger = logging.getLogger(__name__)

Config.set('kivy', 'window_icon', str(ASSETS_DIR / 'images' / 'logo_44.png'))
register_fonts(ASSETS_DIR / 'fonts')
install_script_fallback()

from component.checking_screen import CheckingScreen
from component.loading_screen import LoadingScreen
from component.main_screen import MainScreen
from component.game_selection_screen import GameSelectionScreen
from component.writing_screen import WritingScreen
from component.dictionary_management_screen import DictionaryManagementScreen
from component.listening_screen import ListeningScreen
from component.speaking_screen import SpeakingScreen
from component.store_update_screen import StoreUpdateScreen
from component.structure_screen import StructureScreen
from component.structure_update_screen import StructureUpdateScreen
from component.settings_screen import SettingsScreen
from component.vocabulary_add_screen import VocabularyAddScreen
from component.category_add_screen import CategoryAddScreen
from component.language_pair_add_screen import LanguagePairAddScreen
from component.language_pair_io_screen import LanguagePairExportScreen, LanguagePairImportScreen
from component.reading_library_screen import ReadingLibraryScreen
from component.reader_screen import ReaderScreen

# Clean Architecture imports
from infrastructure.di.container import DependencyContainer
from infrastructure.ui.window_workarounds import defer_wayland_resize, store_x11_window_name
from application.services.recorder_service import cleanup_temporary_recordings

# Widgets referenced only from KV rules: import them so they are registered before the KV files load
# (avoids "AttributeError: module 'component' has no attribute 'recorder_widget'" in packaged builds)
import component.checking_layout_widget  # noqa: F401
import component.listening_widget  # noqa: F401
import component.recorder_widget  # noqa: F401
import component.searchable_spinner  # noqa: F401
import component.writing_widget  # noqa: F401

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.lang import Builder
from kivy.metrics import dp
from kivy.properties import BooleanProperty, StringProperty, ListProperty, ObjectProperty, NumericProperty
from kivy.uix.screenmanager import ScreenManager
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.utils import platform

from kivy.base import EventLoop

# Create the window now: platform workarounds and KV rules need it
EventLoop.ensure_window()
defer_wayland_resize()


class MainApp(App):
    """Application lifecycle, screens and the state shared by them (locales, theme, study set).

    Services come from the DependencyContainer (composition root), exposed as `container`.
    """
    kv_directory = StringProperty('template')
    # True while the window is taller than wide (phone held upright, narrow desktop window).
    # KV rules bind to it to switch between landscape and portrait layouts without rebuilding screens.
    is_portrait = BooleanProperty(False)
    store = ListProperty([])
    locale = StringProperty('')
    locale_from = StringProperty('')
    locale_to = StringProperty('')
    theme_mode = StringProperty('light')
    theme = ObjectProperty(None)
    theme_version = NumericProperty(0)
    title = 'Tlum'

    @property
    def user_data_dir(self):
        # Sandboxed packages (Snap, Flatpak) have no write access to hidden folders in home
        data_dir = os.environ.get('TLUM_DATA_DIR', '').strip()
        if data_dir:
            os.makedirs(data_dir, exist_ok=True)
            return data_dir
        # Kivy creates only the last folder of $XDG_CONFIG_HOME/<name>: a fresh profile may have no ~/.config
        if platform == 'linux':
            os.makedirs(os.path.expanduser(os.environ.get('XDG_CONFIG_HOME') or '~/.config'), exist_ok=True)
        return super().user_data_dir

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

        # Initialize dependency injection container (Composition Root)
        self._container = DependencyContainer(self.user_data_dir)
        self._container.setup_kivy_resources()

        # Get services through dependency injection
        self._settings_service = self._container.settings_service()
        self._config_repo = self._container.config_repository()
        self._resource_service = self._container.resource_service()
        self._localization_service = self._container.localization_service()
        self._theme_service = self._container.theme_service()

        # Load persisted theme mode from database.
        saved_theme_mode = self._config_repo.get_app_setting('theme_mode', 'light')
        self.theme_mode = 'dark' if saved_theme_mode == 'dark' else 'light'
        self._theme_service.set_mode(self.theme_mode)
        self.theme = self._theme_service.get_theme()

        # Initialize vocabulary service (will be created when needed)
        self._vocabulary_service = None

        # True while a manually selected word set (dictionary management) replaces the default one
        self.custom_selection_active = False

        # Load settings
        settings = self._settings_service.load_settings()
        self.locale = settings.interface_locale
        self.locale_from = settings.locale_from
        self.locale_to = settings.locale_to

    @property
    def container(self) -> DependencyContainer:
        """Composition root: screens and widgets obtain their services from it."""
        return self._container

    @property
    def vocabulary_service(self):
        """Vocabulary service of the loaded language pair (None until `init_store` is called)."""
        return self._vocabulary_service

    def set_study_items(self, items):
        """Replace the current study set (published to `store`) with the given items."""
        self.store.clear()
        self.store.extend(items)
        if self._vocabulary_service:
            self._vocabulary_service.set_items(items)
            self._vocabulary_service.prepare_study_set(len(items), force_shuffle=False)

    def study_items(self):
        """Items of the current study set."""
        if self._vocabulary_service:
            return self._vocabulary_service.get_current_study_set()
        return self.store

    def _(self, key, locale):
        """Translate a key to the specified locale."""
        return self._localization_service.translate(key, locale)

    def error_text(self, error: Exception) -> str:
        """Message of an error in the interface locale (see domain.errors.LocalizedError)."""
        return self._localization_service.translate_error(error, self.locale)

    def update_locale(self, locale):
        """Update the interface locale."""
        self.locale = locale
        self._settings_service.update_interface_locale(locale)

    def theme_color(self, token_name: str, _theme_version: float = 0):
        """Get a theme token value.

        `_theme_version` is an explicit dependency used by KV bindings
        to force live theme re-evaluation when mode changes.
        """
        return getattr(self.theme, token_name)

    def font_for_text(self, text):
        """Resolve the registered font able to render every character in `text`."""
        return font_for_text(text)

    def icon_label(self, icon: int, text: str, compact: bool = False):
        """Button caption markup with a Material Design icon.

        `compact` drops the text and keeps only the icon (narrow portrait layouts).
        KV callers pass `app.is_portrait` so the caption re-evaluates on rotation.
        """
        glyph = f"[font=assets/fonts/materialdesignicons-webfont.ttf]{chr(icon)}[/font]"
        return glyph if compact or not text else f"{glyph} {text}"

    def _update_orientation(self, *_):
        self.is_portrait = Window.height > Window.width

    def toggle_theme_mode(self, dark_enabled: bool):
        """Switch between light and dark theme and persist choice in database."""
        new_mode = 'dark' if dark_enabled else 'light'
        if self.theme_mode == new_mode:
            return

        self.theme_mode = new_mode
        self._theme_service.set_mode(new_mode)
        self.theme = self._theme_service.get_theme()
        self.theme_version += 1
        Window.clearcolor = self.theme.md3_background
        self._config_repo.set_app_setting('theme_mode', new_mode)

        if self.root:
            self.root.canvas.ask_update()
            for widget in self.root.walk():
                if hasattr(widget, 'canvas') and widget.canvas:
                    widget.canvas.ask_update()

    def find_resource(self, path):
        """Find a resource by path."""
        return self._resource_service.find_resource(path)

    def get_home_dir(self):
        """Get the application home directory."""
        return self._resource_service.get_home_dir()

    def get_with_home_dir(self, file_path):
        """Get a path relative to home directory."""
        return self._resource_service.get_path_with_home(file_path)

    def get_audio_dir(self):
        """Get the audio directory for current locale."""
        return self._resource_service.get_audio_directory(self.locale_to)

    def get_image_dir(self):
        """Get the image directory for current locale."""
        return self._resource_service.get_image_directory(self.locale_to)

    def _load_screen(self, screen_manager, screen_class, screen_name):
        """Load a screen KV file and add the screen to the manager."""
        path = kivy.resources.resource_find(f'template/{screen_name}.kv')
        if path:
            Builder.load_file(path)
        screen_manager.add_widget(screen_class(name=screen_name))

    def on_start(self):
        if platform == 'linux':
            store_x11_window_name(self.title)

    def on_stop(self):
        # Not called when the OS kills the application (mobile): `build` repeats the cleanup on the next start
        cleanup_temporary_recordings(self.get_home_dir())

    def build(self):
        cleanup_temporary_recordings(self.get_home_dir())

        app_icon = kivy.resources.resource_find('assets/images/logo_44.png')
        if app_icon:
            self.icon = app_icon
            try:
                Window.set_icon(app_icon)
            except Exception:
                # Some platforms/backends may not support the chosen icon format.
                pass

        # Use themed clear color so transition gaps never expose default black.
        Window.clearcolor = self.theme.md3_background

        # Track device rotation / window resizing before KV rules are evaluated.
        self._update_orientation()
        Window.bind(size=self._update_orientation)

        # Load shared Material 3 styling rules first so all subsequent widgets inherit them.
        theme_path = kivy.resources.resource_find('template/theme.kv')
        if theme_path:
            Builder.load_file(theme_path)

        sm = ScreenManager()
        screens = [
            (MainScreen, 'main_screen'),
            (GameSelectionScreen, 'game_selection_screen'),
            (WritingScreen, 'writing_screen'),
            (DictionaryManagementScreen, 'dictionary_management_screen'),
            (ListeningScreen, 'listening_screen'),
            (SpeakingScreen, 'speaking_screen'),
            (StructureScreen, 'structure_screen'),
            (StructureUpdateScreen, 'structure_update_screen'),
            (StoreUpdateScreen, 'store_update_screen'),
            (LoadingScreen, 'loading_screen'),
            (CheckingScreen, 'checking_screen'),
            (SettingsScreen, 'settings_screen'),
            (VocabularyAddScreen, 'vocabulary_add_screen'),
            (CategoryAddScreen, 'category_add_screen'),
            (LanguagePairAddScreen, 'language_pair_add_screen'),
            (LanguagePairExportScreen, 'language_pair_export_screen'),
            (LanguagePairImportScreen, 'language_pair_import_screen'),
            (ReadingLibraryScreen, 'reading_library_screen'),
            (ReaderScreen, 'reader_screen')
        ]
        for cls, name in screens:
            self._load_screen(sm, cls, name)
        sm.current = 'settings_screen' if not self.locale else 'main_screen'
        return sm

    def next_screen(self, screen_name, widget = None):
        self.root.current = screen_name
        self.refresh_widgets(widget)

    def init_store(self, category: str | None = None, force_shuffle: bool = False, limit: int = 25):
        """Prepare the study set (published to `store`) for the current language pair.

        Args:
            category: Vocabulary category to load; None reshuffles the already loaded vocabulary.
            force_shuffle: Random shuffle instead of ML prioritization.
            limit: Maximum number of items in the study set.
        """
        if category:
            if not (self.locale_from and self.locale_to):
                logger.error("locale_from and locale_to must be set to load a vocabulary category")
                return
            items = self._container.vocabulary_repository().load_by_language_pair(
                self.locale_from, self.locale_to, category)
            self._vocabulary_service = self._container.vocabulary_service(self.locale_from, self.locale_to)
            self._vocabulary_service.set_items(items)

        if self._vocabulary_service:
            self._vocabulary_service.prepare_study_set(limit, force_shuffle)
            self.store = self._vocabulary_service.get_current_study_set()

    def refresh_widgets(self, item = None):
        if not self.root:
            return

        for widget in self.root.walk():
            if item is not None and hasattr(widget, 'init_data'):
                widget.init_data(item)
            if hasattr(widget, 'load_data'):
                widget.load_data()

    def focus_next_form_field(self, current_field):
        """Move focus to the next enabled single-line TextInput in the current screen."""
        if not self.root or not isinstance(current_field, TextInput):
            return

        current_screen = self.root.current_screen
        if not current_screen:
            return

        fields = [
            widget for widget in current_screen.walk(restrict=True)
            if isinstance(widget, TextInput)
            and not (widget.disabled or widget.readonly or widget.multiline)
        ]

        if not fields:
            return

        if current_field not in fields:
            fields[0].focus = True
            self._scroll_to_focused_field(fields[0])
            return

        current_index = fields.index(current_field)
        next_index = current_index + 1
        if next_index < len(fields):
            current_field.focus = False
            fields[next_index].focus = True
            self._scroll_to_focused_field(fields[next_index])
        else:
            current_field.focus = False

    def _scroll_to_focused_field(self, field):
        """Ensure focused field is visible inside its nearest parent ScrollView."""
        if not field:
            return

        parent = field.parent
        while parent is not None and not isinstance(parent, ScrollView):
            parent = parent.parent

        if isinstance(parent, ScrollView):
            Clock.schedule_once(lambda *_: parent.scroll_to(field, padding=dp(16), animate=True), 0)

if __name__ == '__main__':
    MainApp().run()
