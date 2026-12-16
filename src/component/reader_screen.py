# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import logging
import threading

from kivy.app import App
from kivy.clock import Clock
from kivy.properties import BooleanProperty, NumericProperty, StringProperty
from kivy.uix.screenmanager import Screen
from kivy.uix.textinput import TextInput

logger = logging.getLogger(__name__)


# Longer selections are not sent for translation (and are not dictionary material)
MAX_PHRASE_LENGTH = 300


class ReaderTextInput(TextInput):
    """
    Read-only text of the reader that scrolls and selects without keyboard focus.

    On mobile (Kivy `desktop` config off) a read-only TextInput is not focusable, so that tapping it
    does not open the soft keyboard; but TextInput then drops every touch move and release, which
    leaves no swipe scrolling and no drag selection. Unfocused, this widget handles them itself:
    a quick swipe scrolls (`scroll_from_swipe`), a press held past `scroll_timeout` and dragged
    selects a phrase, a double tap still selects a word. Focused (desktop), TextInput handles all.
    """

    def on_touch_move(self, touch):
        if touch.grab_current is not self:
            return False
        if self.focus:
            return super().on_touch_move(touch)

        if self.scroll_from_swipe:
            self.scroll_text_from_swipe(touch)

        if not self._have_scrolled and self._selection_touch is touch:
            self.cursor = self.get_cursor_from_xy(touch.x, touch.y)
            self._selection_to = self.cursor_index()
            self._update_selection()
        return True

    def on_touch_up(self, touch):
        if touch.grab_current is not self:
            return False
        if self.focus:
            return super().on_touch_up(touch)

        touch.ungrab(self)
        self._touch_count -= 1
        self.cancel_long_touch_event()

        # A double / triple tap keeps the word (line) it has just selected
        prioritized_touch = touch.is_double_tap or touch.is_triple_tap or self._touch_count == 4
        if not self._have_scrolled and not prioritized_touch:
            # A single tap drops the selection
            self._cancel_update_selection(self._touch_down)

        if self._selection_touch is touch:
            self._selection_to = self.cursor_index()
            self._update_selection(True)
        return True


class ReaderScreen(Screen):
    """
    "Reading" game, second level: paged reader of an imported text.
    Selecting a word or phrase shows a bottom panel with its translation, a "Play Sound"
    action (pronunciation in the learned language) and an "Add to Dictionary" action
    for the current category.
    """
    text_id = NumericProperty(0)
    title = StringProperty('')
    vocabulary_source = StringProperty('')
    page_text = StringProperty('')
    page_index = NumericProperty(0)
    page_count = NumericProperty(0)

    panel_visible = BooleanProperty(False)
    selected_phrase = StringProperty('')
    translation_text = StringProperty('')
    panel_status = StringProperty('')
    is_translating = BooleanProperty(False)
    is_added = BooleanProperty(False)
    is_loading_sound = BooleanProperty(False)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._pages = []
        self._request_seq = 0
        self._media = None  # (language, audio directory, MediaService): one player for the screen
        self._selection_trigger = Clock.create_trigger(self._on_selection_settled, 0.4)

    def on_kv_post(self, base_widget):
        self.ids.reader.bind(selection_text=lambda *_: self._selection_trigger())

    def _service(self):
        return App.get_running_app().container.reading_service()

    # ===== Document =====

    def open_text(self, text_id: int, vocabulary_source: str):
        """Load a text before navigating to the screen; restores the last opened page."""
        self.hide_panel()
        self.vocabulary_source = vocabulary_source or ''
        text = self._service().get_text(text_id)
        if text is None:
            self.text_id, self.title, self._pages = 0, '', ['']
        else:
            self.text_id = text.id
            self.title = text.title
            self._pages = self._service().paginate(text.content)
        self.page_count = len(self._pages)
        self._show_page(min(text.position if text else 0, self.page_count - 1))

    def _show_page(self, index: int):
        self.page_index = max(0, min(index, self.page_count - 1))
        reader = self.ids.reader
        self._clear_selection()
        self.page_text = self._pages[self.page_index] if self._pages else ''
        reader.cursor = (0, 0)
        reader.scroll_y = 0
        if self.text_id:
            try:
                self._service().save_progress(self.text_id, self.page_index, self.page_count)
            except Exception as e:
                logger.warning(f"Failed to save reading position: {e}")

    def next_page(self):
        if self.page_index + 1 < self.page_count:
            self._show_page(self.page_index + 1)

    def previous_page(self):
        if self.page_index > 0:
            self._show_page(self.page_index - 1)

    def go_back(self):
        self.hide_panel()
        App.get_running_app().next_screen('reading_library_screen')

    # ===== Selection & translation =====

    def _on_selection_settled(self, *_):
        phrase = self._service().normalize_phrase(self.ids.reader.selection_text)
        # An emptied selection (e.g. tapping the panel) keeps the panel with the last phrase
        if not phrase or phrase == self.selected_phrase:
            return
        if len(phrase) > MAX_PHRASE_LENGTH:
            phrase = phrase[:MAX_PHRASE_LENGTH].rsplit(' ', 1)[0]
        self._request_translation(phrase)

    def _request_translation(self, phrase: str):
        app = App.get_running_app()
        self._request_seq += 1
        seq = self._request_seq
        self.selected_phrase = phrase
        self.translation_text = ''
        self.panel_status = app._('reading_translating', app.locale)
        self.is_translating = True
        self.is_added = False
        self.panel_visible = True

        locale_from, locale_to = app.locale_from, app.locale_to
        service = self._service()

        def worker():
            try:
                result, error = service.translate(phrase, locale_from, locale_to), None
            except Exception as e:
                result, error = '', e
            Clock.schedule_once(lambda dt: self._on_translation(seq, result, error), 0)

        threading.Thread(target=worker, daemon=True).start()

    def _on_translation(self, seq: int, translation: str, error):
        if seq != self._request_seq:
            return  # a newer selection superseded this request
        self.is_translating = False
        self.translation_text = translation
        self.panel_status = App.get_running_app().error_text(error) if error else ''

    def retry_translation(self):
        if self.selected_phrase:
            self._request_translation(self.selected_phrase)

    def add_to_dictionary(self):
        app = App.get_running_app()
        if not self.selected_phrase or not self.translation_text or self.is_added:
            return
        try:
            self._service().add_to_dictionary(
                app.locale_from,
                app.locale_to,
                self.vocabulary_source,
                self.selected_phrase,
                self.translation_text,
            )
            self.is_added = True
            self.panel_status = app._('reading_added', app.locale)
        except Exception as e:
            self.panel_status = app.error_text(e)

    # ===== Pronunciation =====

    def _media_service(self, language: str, audio_dir: str):
        if self._media is None or self._media[:2] != (language, audio_dir):
            app = App.get_running_app()
            self._media = (language, audio_dir, app.container.media_service(language, audio_dir))
        return self._media[2]

    def play_sound(self):
        """Pronounce the selected fragment: the text is written in the learned language (locale_to)."""
        app = App.get_running_app()
        phrase = self.selected_phrase
        if not phrase or self.is_loading_sound:
            return
        media = self._media_service(app.locale_to, app.get_audio_dir())
        file_name = self._service().audio_file_name(phrase)
        self.is_loading_sound = True

        def worker():
            try:
                path = media.get_audio_file(phrase, file_name)  # cached, or downloaded (seconds)
            except Exception as e:
                logger.warning(f"Cannot get audio for '{phrase}': {e}")
                path = None
            Clock.schedule_once(lambda dt: self._on_sound_ready(phrase, media, path), 0)

        threading.Thread(target=worker, daemon=True).start()

    def _on_sound_ready(self, phrase: str, media, path):
        self.is_loading_sound = False
        if phrase != self.selected_phrase:
            return  # the panel moved on to another fragment
        if path:
            media.play_audio(path)
        else:
            app = App.get_running_app()
            self.panel_status = app._('reading_sound_unavailable', app.locale)

    def hide_panel(self):
        self._request_seq += 1
        self.panel_visible = False
        self.selected_phrase = ''
        self.translation_text = ''
        self.panel_status = ''
        self.is_translating = False
        self.is_added = False
        self._clear_selection()

    def _clear_selection(self):
        """Drop the selection with its handles: TextInput adds the handles to the Window
        (not to itself) and cancel_selection() keeps them, so they outlive the screen."""
        reader = self.ids.get('reader')
        if reader is None:
            return
        reader.cancel_selection()
        reader._hide_handles()
        reader._hide_cut_copy_paste()
        reader.focus = False

    def on_pre_leave(self, *args):
        self.hide_panel()
