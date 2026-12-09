"""The Appearance object: the theme choice, its default, its storage in the
shared settings and its change signal. No QML engine."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QSettings

from memanga.gui.quick.core.appearance import Appearance


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


def _signals(appearance):
    seen = []
    appearance.themeChanged.connect(lambda: seen.append(appearance.theme))
    return seen


def test_theme_defaults_to_dark(settings):
    assert Appearance(settings).theme == "dark"


def test_stored_theme_is_used(settings):
    settings.setValue("theme", "light")
    assert Appearance(settings).theme == "light"


def test_unknown_stored_theme_falls_back_to_dark(settings):
    settings.setValue("theme", "sepia")
    assert Appearance(settings).theme == "dark"


def test_set_theme_stores_and_signals_once(settings, tmp_path):
    appearance = Appearance(settings)
    seen = _signals(appearance)
    appearance.setTheme("light")
    assert seen == ["light"]
    reread = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    assert reread.value("theme") == "light"


def test_setting_the_same_theme_does_nothing(settings):
    appearance = Appearance(settings)
    seen = _signals(appearance)
    appearance.setTheme("dark")
    assert seen == []
    assert settings.value("theme") is None


def test_unknown_theme_name_is_ignored(settings):
    appearance = Appearance(settings)
    seen = _signals(appearance)
    appearance.setTheme("blue")
    assert appearance.theme == "dark"
    assert seen == []
    assert settings.value("theme") is None


def test_dark_follows_theme(settings):
    appearance = Appearance(settings)
    assert appearance.dark is True
    appearance.setTheme("light")
    assert appearance.dark is False


def test_motion_is_kept(settings):
    assert Appearance(settings, motion=False).motion is False
    assert Appearance(settings).motion is True


# S30 1
def test_reader_background_defaults_to_theme_and_ignores_unknown_stored_values(settings):
    appearance = Appearance(settings)
    assert (appearance.readerBackground, appearance.readerDark) == ("theme", False)
    settings.setValue("reader/background", "dark")
    assert Appearance(settings).readerDark is True
    settings.setValue("reader/background", "sepia")
    assert Appearance(settings).readerBackground == "theme"


# S30 2
def test_set_reader_background_stores_and_emits_once(settings, tmp_path):
    appearance = Appearance(settings)
    seen = []
    appearance.readerBackgroundChanged.connect(lambda: seen.append(appearance.readerBackground))
    appearance.setReaderBackground("dark")
    assert seen == ["dark"]
    assert appearance.readerDark is True
    reread = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    assert reread.value("reader/background") == "dark"
    appearance.setReaderBackground("dark")
    appearance.setReaderBackground("sepia")
    assert seen == ["dark"]
    assert appearance.theme == "dark"  # the theme is its own choice
