# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Workarounds for SDL window behaviour on Linux desktops (Wayland compositors, X11 tooling).

Both functions are no-ops on other window systems and never raise: a failed workaround must
not prevent the application from starting.
"""

import logging

logger = logging.getLogger(__name__)


def defer_wayland_resize():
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

    Call it once the window exists (after ``EventLoop.ensure_window()``).
    """
    from kivy.clock import Clock
    from kivy.core.window import Window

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


def store_x11_window_name(title: str):
    """Re-store the X11 title (WM_NAME) as a Latin-1 STRING.

    SDL2 stores WM_NAME as UTF8_STRING, which xdotool (e.g. the appimage.github.io test)
    cannot match by name, so the window is reported as missing. _NET_WM_NAME keeps UTF-8.
    """
    from kivy.core.window import Window

    try:
        import ctypes
        info = Window.get_window_info()
        if type(info).__name__ != 'WindowInfoX11':
            return
        x11 = ctypes.CDLL('libX11.so.6')
        x11.XStoreName.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_char_p]
        x11.XFlush.argtypes = [ctypes.c_void_p]
        x11.XStoreName(info.display, info.window, title.encode('latin-1', 'replace'))
        x11.XFlush(info.display)
    except Exception as e:
        logger.warning(f"Failed to store X11 window name: {e}")
