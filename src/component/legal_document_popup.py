# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import logging
import webbrowser

from kivy.app import App
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView

from application.services.legal_document_service import (
    PRIVACY_POLICY,
    TERMS_OF_USE,
    LegalDocumentService,
)

logger = logging.getLogger(__name__)


_TITLES = {PRIVACY_POLICY: 'button_privacy_policy', TERMS_OF_USE: 'button_terms_of_use'}


def _open_reference(_label, url):
    try:
        webbrowser.open(url)
    except Exception as e:
        logger.error(f"Failed opening {url}: {e}")


def show_legal_document(name, service=None):
    """Show a legal document (Privacy Policy / Terms of Use) in the interface language."""
    app = App.get_running_app()
    service = service or LegalDocumentService()
    try:
        paragraphs = service.paragraphs(name, app.locale)
    except OSError as e:
        logger.error(f"Failed loading legal document '{name}': {e}")
        paragraphs = []

    body = BoxLayout(orientation='vertical', size_hint_y=None, spacing=dp(10), padding=(dp(4), dp(4)))
    body.bind(minimum_height=body.setter('height'))
    for text in paragraphs:
        # One label per paragraph: a single label with the whole document can exceed the maximum texture size
        label = Label(
            text=text,
            markup=True,
            font_name=app.font_for_text(text),
            halign='left',
            valign='top',
            size_hint_y=None,
        )
        label.bind(width=lambda instance, width: setattr(instance, 'text_size', (width, None)))
        label.bind(texture_size=lambda instance, size: setattr(instance, 'height', size[1]))
        label.bind(on_ref_press=_open_reference)
        body.add_widget(label)

    scroll = ScrollView(do_scroll_x=False, bar_width=dp(6))
    scroll.add_widget(body)

    close_button = Button(text=app._('button_back', app.locale), size_hint_y=None, height=dp(48))

    content = BoxLayout(orientation='vertical', spacing=dp(12), padding=dp(8))
    content.add_widget(scroll)
    content.add_widget(close_button)

    popup = Popup(
        title=app._(_TITLES[name], app.locale),
        content=content,
        size_hint=(0.95, 0.9),
    )
    close_button.bind(on_release=lambda *_: popup.dismiss())
    popup.open()
    return popup
