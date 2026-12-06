from kivy.app import App
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.popup import Popup


def show_delete_confirmation(on_confirm):
    app = App.get_running_app()
    text = app._('delete_confirmation_message', app.locale)
    # The message wraps to the popup width and sets its own height (a fixed popup height
    # cut the text off in narrow portrait windows)
    message = Label(
        text=text,
        font_name=app.font_for_text(text),
        halign='left',
        valign='top',
        size_hint_y=None,
    )
    message.bind(width=lambda instance, width: setattr(instance, 'text_size', (width, None)))
    message.bind(texture_size=lambda instance, size: setattr(instance, 'height', size[1]))

    buttons = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
    cancel_button = Button(text=app._('button_cancel', app.locale))
    delete_button = Button(text=app._('button_delete', app.locale))
    buttons.add_widget(cancel_button)
    buttons.add_widget(delete_button)

    content = BoxLayout(orientation='vertical', spacing=dp(12), padding=dp(16))
    content.add_widget(message)
    content.add_widget(buttons)

    popup = Popup(
        title=app._('delete_confirmation_title', app.locale),
        content=content,
        size_hint=(0.85, None),
        height=dp(190),
    )

    def fit_height(*_):
        # Popup chrome: its layout padding and the fixed-height rows (the wrapping title, the separator);
        # the stretching content row is left out, it would feed the popup height back into itself
        layout = popup.children[0] if popup.children else None
        chrome = dp(80)
        if layout is not None:
            chrome = layout.padding[1] + layout.padding[3] + sum(
                child.height for child in layout.children if child.size_hint_y is None)
        needed = chrome + content.padding[1] + content.padding[3] + content.spacing + message.height + buttons.height
        popup.height = min(needed, Window.height * 0.9)

    message.bind(height=fit_height)
    popup.bind(width=fit_height)
    if popup.children:
        for child in popup.children[0].children:
            child.bind(height=fit_height)  # the title label wraps in narrow windows too

    cancel_button.bind(on_release=lambda *_: popup.dismiss())

    def confirm(_button):
        popup.dismiss()
        on_confirm()

    delete_button.bind(on_release=confirm)
    popup.open()
    fit_height()
    return popup
