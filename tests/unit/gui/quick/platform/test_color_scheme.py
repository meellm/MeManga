"""The colour scheme the system is asked for (S98): it follows the theme.
A fake application records the calls; no engine and no window."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt

from memanga.gui.quick.core.appearance import Appearance
from memanga.gui.quick.platform.color_scheme import SchemeSync, apply

DARK, LIGHT = Qt.ColorScheme.Dark, Qt.ColorScheme.Light


class App:
    """``styleHints()`` of an application; ``hints`` replaces them."""

    def __init__(self, hints=None):
        self.asked = []
        self.hints = hints or SimpleNamespace(setColorScheme=self.asked.append)

    def styleHints(self):  # noqa: N802 (Qt's name)
        return self.hints


@pytest.mark.parametrize("dark, scheme", [(True, DARK), (False, LIGHT)])
def test_the_scheme_is_asked_for(dark, scheme):
    app = App()
    apply(app, dark)
    assert app.asked == [scheme]


def test_an_older_qt_is_not_asked():
    apply(App(hints=SimpleNamespace(colorScheme=lambda: DARK)), True)


def test_the_scheme_follows_the_theme(qapp, qsettings):
    qsettings.setValue("theme", "light")
    appearance, app = Appearance(qsettings), App()
    sync = SchemeSync(app, appearance)
    assert sync.parent() is appearance
    assert app.asked == [LIGHT]
    appearance.setTheme("dark")
    appearance.setTheme("dark")
    appearance.setTheme("light")
    assert app.asked == [LIGHT, DARK, LIGHT]


def test_a_failure_is_logged_once_and_the_theme_still_changes(qapp, qsettings, caplog):
    def broken(_scheme):
        raise RuntimeError("no theme")

    qsettings.setValue("theme", "light")
    appearance = Appearance(qsettings)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        SchemeSync(App(hints=SimpleNamespace(setColorScheme=broken)), appearance)
        appearance.setTheme("dark")
    assert appearance.theme == "dark"
    assert [record.getMessage() for record in caplog.records] == [
        "The system could not be told the colour scheme"]
