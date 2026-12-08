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


def test_display_constants_are_kept(settings):
    appearance = Appearance(settings, pt_per_px=0.5, motion=False)
    assert appearance.ptPerPx == 0.5
    assert appearance.motion is False
