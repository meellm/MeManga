"""The reader view-model's layout and reading options (the View menu):
switch the layout, change an option, save what is on screen as every
series' default, and go back to the defaults. Each keeps the place on
screen; a change of the series' own choice is stored for the series.

A mixin of :class:`reader.ReaderViewModel`, which holds ``_controller``,
``_session``, ``_window``, ``_notice`` and ``_values``, provides
``_refresh`` and keeps the slots.
"""

from __future__ import annotations

import logging
from typing import Any

from ....config import ConfigError
from ..reader import options as reader_options
from ..reader.session import OPEN

logger = logging.getLogger("memanga.gui.quick")


class ReaderOptionsMixin:
    """The View menu's layouts and options."""

    def _set_layout(self, mode: str) -> None:
        """``mode`` at the same place, remembered for the series. Never
        raises."""
        try:
            if (mode not in reader_options.VIEW_MODES or mode == self._window.mode
                    or self._values["state"] != OPEN or not self._window.pages):
                return
            # Stored first, as _set_option does: the new layout's geometry
            # announces the values once, the series' choice in them.
            options = getattr(self._session, "options", None)
            if isinstance(options, dict):
                options["mode"] = mode
            if self._controller is not None:
                reader_options.store_mode(self._controller.config, self._session.title, mode)
            self._window.set_layout(mode)
            self._refresh()
        except Exception:
            logger.exception("The reader could not switch to the %s layout", mode)

    def _set_option(self, option: str, value: Any) -> None:
        """A reading option at the same place, remembered for the series;
        the reading direction of a paged layout is announced. An unknown
        option, an invalid or the current value do nothing. Never
        raises."""
        try:
            window = self._window
            if (option not in reader_options.READER_OPTIONS
                    or not reader_options.valid(option, value)
                    or getattr(window, option) == value):
                return
            options = getattr(self._session, "options", None)
            if isinstance(options, dict):
                options[option] = value
            if self._controller is not None:
                reader_options.store_option(self._controller.config, self._session.title,
                                            option, value)
            window.set_options({option: value})
            if option == "direction" and window.paged:
                self._notice.show(reader_options.DIRECTION_NAMES[value])
            self._refresh()
        except Exception:
            logger.exception("The reader could not change its %s option", option)

    def _use_as_default(self) -> None:
        """The layout and options on screen become the default of every
        series (one save). A failed save says so in a toast."""
        if self._controller is None:
            return
        window = self._window
        chosen = {"mode": window.mode}
        chosen.update({option: getattr(window, option)
                       for option in reader_options.READER_OPTIONS})
        try:
            reader_options.use_as_default(self._controller.config, chosen)
        except (ConfigError, OSError) as error:
            self._controller.toast(
                f"The default was not saved ({type(error).__name__}).", "error")
            return
        self._notice.show("Saved as default")

    def _reset_series(self) -> None:
        """Drop the series' own layout and options and follow the
        defaults again at the same place."""
        controller, title = self._controller, self._session.title
        if controller is None or not title:
            return
        reader_options.reset_series(controller.config, title)
        resolved = reader_options.resolve(controller.config, title)
        if isinstance(getattr(self._session, "options", None), dict):
            self._session.options = dict(resolved)
        changes = {option: resolved[option] for option in reader_options.READER_OPTIONS}
        window = self._window
        if resolved["mode"] != window.mode:
            # Switched as by a layout button, nothing stored.
            window.set_options(changes, relayout=False)
            window.set_layout(resolved["mode"])
        else:
            window.set_options(changes)
        self._notice.show("Reset to default")
        self._refresh()
