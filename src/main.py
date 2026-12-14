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
import kivy
import kivy.resources
import kivy.utils
from pathlib import Path
from kivy.config import Config
from kivy.core.text import LabelBase

logger = logging.getLogger(__name__)


_PROJECT_ROOT = Path(__file__).resolve().parent.parent

_BOOTSTRAP_ICON = _PROJECT_ROOT / 'assets' / 'images' / 'logo_44.png'
Config.set('kivy', 'window_icon', str(_BOOTSTRAP_ICON))

_FONTS_DIR = _PROJECT_ROOT / 'assets' / 'fonts'

_APP_FONT = _FONTS_DIR / 'DejaVuSans.ttf'
LabelBase.register(name='DejaVu Sans', fn_regular=str(_APP_FONT))
Config.set('kivy', 'default_font', str(['DejaVu Sans', str(_APP_FONT)]))


def _register_font_safe(name, font_path):
    """Register a font, falling back to the default UI font if the file is
    missing/unreadable (e.g. excluded from a packaged build) so a packaging
    issue with a single font can't crash the whole app on startup."""
    try:
        LabelBase.register(name=name, fn_regular=str(font_path))
    except Exception as e:
        logger.warning(f"Failed to register font '{name}' from {font_path}: {e}")
        LabelBase.register(name=name, fn_regular=str(_APP_FONT))


# Script-specific fonts used as fallbacks by `l18n.script_fonts.font_for_text`
_register_font_safe('Noto Sans CJK SC', _FONTS_DIR / 'NotoSansCJK-Regular.ttc')
for _script_font in (
    'Arabic', 'Bengali', 'Devanagari', 'Ethiopic', 'Georgian', 'Gujarati', 'Gurmukhi',
    'Kannada', 'Khmer', 'Malayalam', 'Tamil', 'Telugu', 'Thai',
):
    _register_font_safe(
        f'Noto Sans {_script_font}',
        _FONTS_DIR / f'NotoSans{_script_font}-Regular.ttf',
    )

from l18n.script_fonts import install_script_fallback
install_script_fallback()

from component.checking_screen import CheckingScreen
from component.loading_screen import LoadingScreen
from component.main_screen import MainScreen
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
from l18n.script_fonts import font_for_text

# Clean Architecture imports
from infrastructure.di.container import DependencyContainer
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
EventLoop.ensure_window()


def _defer_wayland_resize():
    """Keep Kivy from redrawing inside SDL's Wayland event dispatch.

    On desktop Kivy handles SDL_WINDOWEVENT_RESIZED in the SDL event filter, which runs
    synchronously while SDL is processing the compositor's xdg_toplevel configure: it resizes
    the window and renders/swaps a frame right there. With SDL3 (sdl2-compat in the
    freedesktop 26.08 runtime) that re-entrant commit breaks the configure/ack ordering and
    compositors such as niri kill the client on fullscreen ("xdg_wm_base: wrong configure
    serial"). Queue the event instead, so Kivy's regular (delayed) resize path handles it.

    Kivy also re-runs ``create_window`` whenever ``_size``/``system_size`` change, which calls
    ``SDL_SetWindowFullscreen(self.fullscreen)`` (False) and ``SDL_SetWindowBordered``. So when
    the compositor makes the window fullscreen, Kivy immediately sends ``unset_fullscreen``
    while SDL still holds the un-acked fullscreen configure; SDL then acks the follow-up
    configure first and the stale one after it, and the compositor kills the client. Size
    changes therefore only resize the SDL window; fullscreen/borderless changes still go
    through ``create_window``.
    """
    try:
        if type(Window.get_window_info()).__name__ != 'WindowInfoWayland':
            return
        kivy_event_filter = Window._event_filter

        def event_filter(action, *largs):
            if action == 'windowresized':
                return 1  # keep the event in the SDL queue, handled by WindowSDL._mainloop
            return kivy_event_filter(action, *largs)

        Window._win.set_event_filter(event_filter)

        Window.unbind(_size=Window.trigger_create_window,
                      system_size=Window.trigger_create_window)
        # Programmatic `Window.size = ...` must still reach SDL (no-op when SDL already has it)
        trigger_resize = Clock.create_trigger(
            lambda dt: Window._win.resize_window(*Window.system_size), -1)
        Window.bind(_size=trigger_resize)
    except Exception as e:
        logger.warning(f"Failed to defer Wayland resize handling: {e}")


_defer_wayland_resize()

class MainApp(App):
    """
    Main Application class following SOLID principles.

    Responsibilities (following Single Responsibility Principle):
    - App lifecycle management
    - Screen management
    - Coordination between services and UI

    Dependencies are injected through the DependencyContainer (Dependency Inversion Principle).
    """
    kv_directory = StringProperty('template')
    is_mobile = BooleanProperty(False)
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
        if kivy.utils.platform == 'linux':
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

    def _sync_store_from_vocabulary_service(self, force_shuffle: bool, limit: int = 25):
        """Prepare the current study set and publish it to the app store."""
        self._vocabulary_service.prepare_study_set(limit, force_shuffle)
        self.store = self._vocabulary_service.get_current_study_set()

    def _load_screen(self, screen_manager, screen_class, screen_name):
        """Load a screen KV file and add the screen to the manager."""
        path = kivy.resources.resource_find(f'template/{screen_name}.kv')
        if path:
            Builder.load_file(path)
        screen_manager.add_widget(screen_class(name=screen_name))

    def on_start(self):
        if platform == 'linux':
            self._store_x11_window_name()

    def _store_x11_window_name(self):
        """Re-store the X11 title (WM_NAME) as a Latin-1 STRING.

        SDL2 stores WM_NAME as UTF8_STRING, which xdotool (e.g. the appimage.github.io test)
        cannot match by name, so the window is reported as missing. _NET_WM_NAME keeps UTF-8.
        """
        try:
            import ctypes
            info = Window.get_window_info()
            if type(info).__name__ != 'WindowInfoX11':
                return
            x11 = ctypes.CDLL('libX11.so.6')
            x11.XStoreName.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_char_p]
            x11.XFlush.argtypes = [ctypes.c_void_p]
            x11.XStoreName(info.display, info.window, self.title.encode('latin-1', 'replace'))
            x11.XFlush(info.display)
        except Exception as e:
            logger.warning(f"Failed to store X11 window name: {e}")

    def build(self):
        cleanup_temporary_recordings(self.get_home_dir())

        if platform in ['android', 'ios']:
            self.is_mobile = True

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

    def init_store(self, data_path = None, force_shuffle: bool = False):
        """
        Initialize the vocabulary store.
        Uses dependency injection to create vocabulary service.

        Args:
            data_path: Path to vocabulary file, 'db'/'all' to load from database, or category filter. If None, reshuffles current vocabulary.
            force_shuffle: If True, uses random shuffle instead of ML prioritization.
        """
        if data_path:
            # Check if we should load from database
            # If data_path is not a file path (no extension or assets/ prefix), treat it as database request
            is_file_path = (data_path.startswith('assets/') or '.' in data_path.split('/')[-1])

            if not is_file_path or data_path == 'db' or data_path == 'all':
                # Load vocabulary directly from database using current locale settings
                if self.locale_from and self.locale_to:
                    # Determine category filter
                    category_filter = None
                    if data_path not in ('db', 'all'):
                        category_filter = data_path

                    # Get repository directly from container
                    vocab_repo = self._container.vocabulary_repository()
                    items = vocab_repo.load_by_language_pair(self.locale_from, self.locale_to, category_filter)

                    # Create vocabulary service for this language pair
                    self._vocabulary_service = self._container.vocabulary_service(f"db_{self.locale_from}_{self.locale_to}")

                    self._vocabulary_service.set_items(items)

                    self._sync_store_from_vocabulary_service(force_shuffle)
                else:
                    logger.error("locale_from and locale_to must be set to load from database")
            else:
                # Legacy file-based loading
                self._vocabulary_service = self._container.vocabulary_service(data_path)

                # Find the actual file path and load vocabulary
                file_path = self._resource_service.find_resource(data_path)
                if file_path:
                    self._vocabulary_service.load_vocabulary(file_path)
                else:
                    logger.error(f"File not found: {data_path}")
                    return

                self._sync_store_from_vocabulary_service(force_shuffle)
        elif self._vocabulary_service:
            # Just shuffle if already loaded
            self._sync_store_from_vocabulary_service(force_shuffle)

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

        fields = []
        for widget in current_screen.walk(restrict=True):
            if not isinstance(widget, TextInput):
                continue
            if widget.disabled or getattr(widget, 'readonly', False):
                continue
            if getattr(widget, 'multiline', False):
                continue
            fields.append(widget)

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
