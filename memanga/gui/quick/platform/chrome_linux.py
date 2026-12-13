"""MeManga's own title bar on Linux (X11 and Wayland): the window has no
system frame, the 54 px bars are the title bar and end with the window
buttons. Moving and resizing are the system's own (the base slots ask
``startSystemMove`` and ``startSystemResize``). In fullscreen there are
no buttons and no insets.

The default on X11 (``chrome_select.DEFAULTS``); under another window
system it is used when ``gui.native_title_bar`` is false or with
``MEMANGA_WINDOW_CHROME=custom``.
"""

from __future__ import annotations

from .chrome import CUSTOM, WindowChrome

# The app bar keeps the design's 22 px before the three 44 px buttons;
# the reader's bar ends its controls 14 px before them on its own.
APP_RIGHT_INSET = 134
READER_RIGHT_INSET = 132


class LinuxChrome(WindowChrome):
    """Frameless, with window buttons and their insets while windowed."""

    def _windowed(self, inset: int) -> int:
        return 0 if self._get_fullscreen() else inset

    def _get_mode(self) -> str:
        return CUSTOM

    def _get_frameless(self) -> bool:
        return True

    def _get_right_inset(self) -> int:
        return self._windowed(APP_RIGHT_INSET)

    def _get_reader_right_inset(self) -> int:
        return self._windowed(READER_RIGHT_INSET)

    def _get_show_window_buttons(self) -> bool:
        return not self._get_fullscreen()
