"""The settings frame at 1100 x 750, light,
in a probe window with two test tabs (``settings/FrameProbe.qml``) over the
real draft with test fields: the design's boxes, every row kind, a
dependent row, typing, discard, a refused save, the rail's keys, wrapping
when narrow, accessible names; then, in the application window, the dot on
the "Settings" tab and Ctrl+S."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from memanga.gui.quick.core.settings_fields import Field

from .test_library_shelf import _accessible, _click, _key, _scene

PROBE = Path(__file__).resolve().parent / "settings" / "FrameProbe.qml"


def _folder_problem(value, draft):
    return "" if str(value).strip() else "Choose a download folder."


FIELDS = {
    "auto": Field("auto", "general", "gui.auto", "bool", default=True),
    "only_wifi": Field("only_wifi", "general", "gui.only_wifi", "bool", default=False),
    "folder": Field("folder", "general", "delivery.download_dir", "str", default="~/Manga",
                    problem=_folder_problem),
    "format": Field("format", "general", "delivery.output_format", "choice", default="pdf",
                    choices=("pdf", "epub", "cbz")),
    "workers": Field("workers", "general", "gui.workers", "int", default=2, low=1, high=8),
    "prefetch": Field("prefetch", "reader", "reader.prefetch", "bool", default=True),
}


class Config:
    def __init__(self):
        self.data = {}
        self.saves = 0

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value

    def save(self):
        self.saves += 1


@pytest.fixture
def drafting(quick_services):
    """The draft over test fields and a fake config, installed before the
    window is built; the shell's dot follows it as in the application."""
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    config = Config()
    toasts = []
    controller = SimpleNamespace(
        config=config,
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind)))
    quick_services.settings_page.close()
    vm = SettingsViewModel(controller, quick_services.nav, quick_services.dialogs,
                           fields=dict(FIELDS))
    vm.register_tab("general")
    vm.register_tab("reader")
    vm.dirtyChanged.connect(quick_services.shell.set_settings_dirty)
    quick_services.settings_page = vm
    yield SimpleNamespace(vm=vm, config=config, toasts=toasts)
    vm.close()


@pytest.fixture
def probe(qtbot, drafting, quick_window, snippet, find):
    quick_window.services.nav.openSettings("general")
    window = snippet(quick_window.engine, PROBE.read_text(encoding="utf-8"))
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)
    frame = find(window, "probeFrame")
    qtbot.waitUntil(lambda: frame.property("width") > 0, timeout=2000)
    row = find(window, "probeFolderRow")
    qtbot.waitUntil(lambda: row.property("width") > 0, timeout=2000)
    return window


def _box(item):
    point = _scene(item)
    return (point.x(), point.y(), item.property("width"), item.property("height"))


def _right(item):
    return _scene(item).x() + item.property("width")


def _bottom(item):
    return _scene(item).y() + item.property("height")


def _in(item, name):
    from PySide6.QtCore import QObject

    found = item.findChild(QObject, name)
    assert found is not None, name
    return found


def _press(window, key, modifier=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.keyClick(window, key, modifier or Qt.KeyboardModifier.NoModifier)


def _click_in(window, item):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    centre = _scene(item, item.property("width") / 2, item.property("height") / 2)
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     centre.toPoint())


# 29
def test_the_frame_keeps_its_measures(qtbot, probe, find, rail_tab, assert_quiet,
                                         quick_window):
    heading = find(probe, "settingsHeading")
    assert heading.property("text") == "Settings"
    assert heading.property("font").pixelSize() == 60
    assert _scene(heading).x() == pytest.approx(33, abs=1)
    rail = find(probe, "settingsRail")
    general = rail_tab(probe, "general")
    reader = rail_tab(probe, "reader")
    rx, ry, rw, _rh = _box(rail)
    assert (rx, rw) == pytest.approx((33, 170), abs=1)
    assert ry == pytest.approx(14 + 22 + 60 + 26, abs=1)
    assert general.property("height") == pytest.approx(35, abs=2)
    assert _scene(reader).y() - _bottom(general) == pytest.approx(2, abs=1)
    content = find(probe, "settingsContent")
    assert (_scene(content).x(), content.property("width")) == pytest.approx((231, 836), abs=1)
    section = find(probe, "probeDownloads")
    title = _in(section, "settingsSectionTitle")
    card = _in(section, "settingsCard")
    assert title.property("font").pixelSize() == 26
    assert _scene(card).y() - _bottom(title) == pytest.approx(10, abs=1)
    assert (_scene(card).x(), card.property("width")) == pytest.approx((231, 836), abs=1)
    auto = find(probe, "probeAutoRow")
    ax, ay, aw, ah = _box(auto)
    assert (ax, aw) == pytest.approx((251, 796), abs=1)
    assert ay == pytest.approx(_scene(card).y() + 4, abs=1)
    assert ah == pytest.approx(51, abs=2)
    field = _in(find(probe, "probeFolderRow"), "settingField")
    browse = find(probe, "probeBrowse")
    assert field.property("width") == pytest.approx(260, abs=1)
    assert _right(browse) == pytest.approx(1047, abs=1)
    assert _scene(browse).x() - _right(field) == pytest.approx(16, abs=1)
    footer = find(probe, "settingsFooter")
    about_card = _in(find(probe, "probeAbout"), "settingsCard")
    assert _scene(footer).y() - _bottom(about_card) == pytest.approx(26, abs=1)
    save = find(probe, "settingsSave")
    assert _right(save) == pytest.approx(1067, abs=1)
    assert save.property("height") == pytest.approx(37, abs=3)
    assert _scene(save).y() - _scene(footer).y() == pytest.approx(19, abs=3)
    assert_quiet(quick_window)


# 30
def test_each_row_kind_keeps_its_measures(qtbot, probe, find, drafting, assert_quiet,
                                             quick_window):
    toggle = _in(find(probe, "probeAutoRow"), "settingToggle")
    assert (toggle.property("width"), toggle.property("height")) == (36, 22)
    assert toggle.property("checked") is True
    _click_in(probe, toggle)
    qtbot.waitUntil(lambda: drafting.vm.values["auto"] is False, timeout=2000)
    assert toggle.property("checked") is False
    field = _in(find(probe, "probeFolderRow"), "settingField")
    assert field.property("text") == "~/Manga"
    assert field.property("mono") is True
    assert field.property("height") == pytest.approx(32, abs=3)
    segments = _in(find(probe, "probeFormatRow"), "settingSegments")
    assert segments.property("value") == "pdf"
    drafting.vm.set("format", "cbz")
    qtbot.waitUntil(lambda: segments.property("value") == "cbz", timeout=2000)
    slider = _in(find(probe, "probeWorkersRow"), "settingSlider")
    value = _in(find(probe, "probeWorkersRow"), "settingSliderValue")
    assert slider.property("width") == pytest.approx(200, abs=1)
    assert value.property("text") == "2"
    drafting.vm.set("workers", 5)
    qtbot.waitUntil(lambda: value.property("text") == "5", timeout=2000)
    chip = _in(find(probe, "probeVersionRow"), "settingValue")
    assert chip.property("contentItem").property("text") == "9.9.9"
    copy = find(probe, "probeCopy")
    assert copy.property("variant") == "primary"
    _click_in(probe, copy)
    qtbot.waitUntil(lambda: probe.property("copies") == 1, timeout=2000)
    assert_quiet(quick_window)


# 31
def test_a_child_row_is_indented_and_follows_its_parent(qtbot, probe, find, drafting,
                                                        assert_quiet, quick_window):
    child = find(probe, "probeChildRow")
    assert child.property("visible") is True
    texts = _in(child, "settingTexts")
    assert _scene(texts).x() == pytest.approx(251 + 22, abs=1)
    drafting.vm.set("auto", False)
    qtbot.waitUntil(lambda: child.property("visible") is False, timeout=2000)
    folder = find(probe, "probeFolderRow")
    auto = find(probe, "probeAutoRow")
    qtbot.waitUntil(lambda: abs(_scene(folder).y() - _bottom(auto)) <= 1, timeout=2000)
    assert_quiet(quick_window)


# 32
def test_typing_in_a_field_makes_the_footer_dirty_and_discard_puts_the_text_back(
        qtbot, probe, find, drafting, assert_quiet, quick_window):
    from PySide6.QtCore import Qt

    field = _in(find(probe, "probeFolderRow"), "settingField")
    field.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _press(probe, Qt.Key.Key_End)
    _press(probe, Qt.Key.Key_X)
    qtbot.waitUntil(lambda: drafting.vm.values["folder"] == "~/Mangax", timeout=2000)
    text = find(probe, "settingsSaveText")
    assert text.property("text") == "Unsaved changes"
    discard = find(probe, "settingsDiscard")
    assert discard.property("visible") is True
    # The row places Discard on its next polish; until then its place is
    # still the one it had while hidden.
    reset = find(probe, "settingsReset")
    qtbot.waitUntil(lambda: discard.property("x") >= reset.property("width"), timeout=2000)
    _click_in(probe, discard)
    qtbot.waitUntil(lambda: field.property("text") == "~/Manga", timeout=2000)
    assert text.property("text") == "All changes saved"
    assert drafting.toasts == [("Changes discarded", "info")]
    assert_quiet(quick_window)


# 33
def test_the_save_button_is_dim_while_clean(qtbot, probe, find, drafting, assert_quiet,
                                            quick_window):
    save = find(probe, "settingsSave")
    assert save.property("opacity") == pytest.approx(0.45)
    assert save.property("enabled") is True
    assert _accessible(save).property("description") == "Nothing to save"
    drafting.vm.set("workers", 3)
    qtbot.waitUntil(lambda: save.property("opacity") == pytest.approx(1), timeout=2000)
    _click_in(probe, save)
    qtbot.waitUntil(lambda: drafting.config.saves == 1, timeout=2000)
    assert_quiet(quick_window)


def test_discard_is_present_only_while_dirty(qtbot, probe, find, drafting, assert_quiet,
                                             quick_window):
    discard = find(probe, "settingsDiscard")
    assert discard.property("visible") is False
    drafting.vm.set("workers", 3)
    qtbot.waitUntil(lambda: discard.property("visible") is True, timeout=2000)
    drafting.vm.set("workers", 2)
    qtbot.waitUntil(lambda: discard.property("visible") is False, timeout=2000)
    assert_quiet(quick_window)


# 34
def test_a_refused_save_marks_the_row_and_focuses_its_field(qtbot, probe, find, drafting,
                                                            assert_quiet, quick_window):
    from PySide6.QtCore import QObject

    drafting.vm.setTab("reader")
    drafting.vm.set("folder", "  ")
    assert drafting.vm.save() is False
    assert drafting.vm.tab == "general"

    def marked():
        # The refused field's tab comes back in a new panel: the row is
        # looked up again until the one found is the new panel's, whose
        # field takes the focus (the old panel's row is deleted).
        try:
            row = probe.findChild(QObject, "probeFolderRow")
            field = row.findChild(QObject, "settingField") if row is not None else None
            return (field is not None and field.property("activeFocus") is True
                    and row.property("error") == "Choose a download folder.")
        except RuntimeError:
            return False

    qtbot.waitUntil(marked, timeout=2000)
    row = find(probe, "probeFolderRow")
    error = _in(row, "settingError")
    assert error.property("visible") is True
    assert _in(row, "settingFieldError").property("visible") is True
    assert_quiet(quick_window)


# 35
def test_the_rail_takes_arrow_keys_and_tab_enters_the_panel(qtbot, probe, find, rail_tab,
                                                            drafting, assert_quiet,
                                                            quick_window):
    from PySide6.QtCore import Qt

    general = rail_tab(probe, "general")
    general.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _press(probe, Qt.Key.Key_Down)
    qtbot.waitUntil(lambda: drafting.vm.tab == "reader", timeout=2000)
    reader = rail_tab(probe, "reader")
    qtbot.waitUntil(lambda: reader.property("activeFocus") is True, timeout=2000)
    _press(probe, Qt.Key.Key_Down)  # no wrap
    assert drafting.vm.tab == "reader"
    _press(probe, Qt.Key.Key_Home)
    qtbot.waitUntil(lambda: drafting.vm.tab == "general", timeout=2000)
    _press(probe, Qt.Key.Key_Tab)
    qtbot.waitUntil(lambda: probe.activeFocusItem().objectName() == "settingToggle",
                    timeout=2000)
    assert_quiet(quick_window)


def test_the_rail_reports_the_chosen_tab_to_an_assistive_tool(qtbot, probe, rail_tab, drafting,
                                                              assistive_tool, assert_quiet,
                                                              quick_window):
    from PySide6.QtCore import Qt

    assistive_tool()
    general, reader = (_accessible(rail_tab(probe, v)) for v in ("general", "reader"))
    assert [(a.property("checkable"), a.property("checked")) for a in (general, reader)] == [
        (True, True), (True, False)]
    rail_tab(probe, "general").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _press(probe, Qt.Key.Key_Space)  # the chosen tab stays chosen
    assert (drafting.vm.tab, general.property("checked")) == ("general", True)
    _press(probe, Qt.Key.Key_Down)
    qtbot.waitUntil(lambda: drafting.vm.tab == "reader", timeout=2000)
    assert (general.property("checked"), reader.property("checked")) == (False, True)
    assert_quiet(quick_window)


# 36
def test_controls_wrap_under_the_label_when_narrow(qtbot, probe, find, assert_quiet,
                                                   quick_window):
    row = find(probe, "probeFolderRow")
    texts, controls = _in(row, "settingTexts"), _in(row, "settingControls")
    assert row.property("wraps") is False
    probe.resize(760, 750)
    qtbot.waitUntil(lambda: row.property("wraps") is True, timeout=2000)
    qtbot.waitUntil(lambda: _scene(controls).y() > _scene(texts).y() + 10, timeout=2000)
    assert _scene(controls).y() - _bottom(texts) == pytest.approx(8, abs=1)
    assert _scene(controls).x() == pytest.approx(_scene(texts).x(), abs=1)
    rail = find(probe, "settingsRail")
    content = find(probe, "settingsContent")
    assert _scene(content).x() > _scene(rail).x() + 170  # the rail is still at the left
    probe.resize(600, 750)
    qtbot.waitUntil(lambda: _scene(content).y() > _bottom(rail), timeout=2000)
    assert _scene(content).y() - _bottom(rail) == pytest.approx(28, abs=1)
    assert _scene(content).x() == pytest.approx(_scene(rail).x(), abs=1)
    assert_quiet(quick_window)


# 37
def test_the_settings_tab_shows_a_dot_while_dirty(qtbot, drafting, quick_window, find,
                                                  named_items, assert_quiet):
    window = quick_window.window
    (tab,) = [t for t in named_items(window, "tab") if t.property("page") == "settings"]
    (dot,) = named_items(tab, "tabDot")
    width = tab.property("width")
    assert dot.property("visible") is False
    drafting.vm.set("workers", 4)
    qtbot.waitUntil(lambda: dot.property("visible") is True, timeout=2000)
    assert tab.property("width") == width
    assert _accessible(tab).property("name") == "Settings, unsaved changes"
    drafting.vm.discard()
    qtbot.waitUntil(lambda: dot.property("visible") is False, timeout=2000)
    assert _accessible(tab).property("name") == "Settings"
    assert_quiet(quick_window)


# 38
def test_ctrl_s_saves_on_the_settings_page_only(qtbot, drafting, quick_window, assert_quiet):
    from PySide6.QtCore import Qt

    from .test_library_shelf import _activate

    _activate(qtbot, quick_window)
    drafting.vm.set("workers", 4)
    _key(quick_window, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert drafting.config.saves == 0
    quick_window.services.nav.go("settings")
    _key(quick_window, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: drafting.config.saves == 1, timeout=2000)
    assert drafting.vm.dirty is False
    assert_quiet(quick_window)


# 39
def test_fields_carry_their_labels_as_accessible_names(probe, find, assert_quiet,
                                                       quick_window):
    names = {
        "probeAutoRow": ("settingToggle", "Download new chapters", ""),
        "probeChildRow": ("settingToggle", "Only on a fast connection",
                          "Waits for a connection that is not metered."),
        "probeFolderRow": ("settingField", "Download folder", "Where chapters are saved."),
        "probeWorkersRow": ("settingSlider", "Downloads at once", ""),
    }
    for row_name, (control, name, description) in names.items():
        item = _in(find(probe, row_name), control)
        attached = _accessible(item)
        assert attached.property("name") == name, row_name
        assert attached.property("description") == description, row_name
    rail = find(probe, "settingsRail")
    assert _accessible(rail).property("name") == "Settings sections"
    assert_quiet(quick_window)
