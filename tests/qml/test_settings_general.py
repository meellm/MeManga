"""The General tab of the Settings page
at 1100 x 750 in the application window, over the real
draft with the application's fields, a fake config and fake pickers: the
design's boxes, the theme cards outside the draft, the image types,
inserting a variable, the live preview, the slider, Browse, the Tab order
and the title bar's "Settings" tab opening the real page. Ports the
General-tab tests of ``pages/test_pages.py::TestSettingsPage`` and
``components/test_theme_picker.py``."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from .conftest import reported_check
from .test_library_shelf import _accessible, _activate, _click, _key, _scene, _type

TEMPLATE = "{title} - Chapter {chapter}"


class Config:
    """``get``/``set`` with dotted paths, ``save`` counted, and the
    properties the General fields read."""

    def __init__(self, folder):
        self.data = {"delivery": {"download_dir": str(folder), "output_format": "pdf",
                                  "mode": "local", "naming_template": TEMPLATE},
                     "gui": {"max_concurrent_downloads": 2},
                     "mangadex": {"data_saver": False}}
        self.saves = 0

    def get(self, key, default=None):
        value = self.data
        for part in key.split("."):
            if not isinstance(value, dict) or value.get(part) is None:
                return default
            value = value[part]
        return value

    def set(self, key, value):
        *parents, last = key.split(".")
        data = self.data
        for part in parents:
            data = data.setdefault(part, {})
        data[last] = value

    def save(self):
        self.saves += 1

    @property
    def download_dir(self):
        return self.get("delivery.download_dir")

    @property
    def output_format(self):
        return self.get("delivery.output_format", "pdf")

    @property
    def delivery_mode(self):
        return self.get("delivery.mode", "local")

    @property
    def delivery(self):
        return SimpleNamespace(naming_template=self.get("delivery.naming_template", TEMPLATE))


class Worker:
    def __init__(self):
        self.limits = []

    def set_max_concurrent_downloads(self, value):
        self.limits.append(value)


@pytest.fixture
def general(quick_services, tmp_path):
    """The draft over the application's fields with a fake controller and
    fake pickers, installed before the window is built; the dark theme."""
    from quick_fakes import FakePickers
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    folder = tmp_path / "Manga"
    folder.mkdir()
    config = Config(folder)
    toasts = []
    controller = SimpleNamespace(
        config=config, worker=Worker(),
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind)))
    pickers = FakePickers()
    quick_services.settings_page.close()
    vm = SettingsViewModel(controller, quick_services.nav, quick_services.dialogs,
                           pickers=pickers)
    quick_services.settings_page = vm
    quick_services.appearance.setTheme("dark")
    yield SimpleNamespace(vm=vm, g=vm.general, config=config, toasts=toasts, pickers=pickers,
                          folder=folder, tmp=tmp_path, appearance=quick_services.appearance)
    vm.close()


def _in(item, name):
    from PySide6.QtCore import QObject

    found = item.findChild(QObject, name)
    assert found is not None, name
    return found


def _box(item):
    point = _scene(item)
    return (point.x(), point.y(), item.property("width"), item.property("height"))


def _right(item):
    return _scene(item).x() + item.property("width")


def _bottom(item):
    return _scene(item).y() + item.property("height")


def _geometry(item):
    """Where every shown item under ``item`` is, in ``item``'s own
    coordinates: the page scrolling moves none of it."""
    from PySide6.QtCore import QPointF

    from .conftest import visual_descendants

    boxes = []
    for child in visual_descendants(item):
        if child.isVisible():
            point = child.mapToItem(item, QPointF(0, 0))
            boxes.append((round(point.x(), 1), round(point.y(), 1),
                          round(child.width(), 1), round(child.height(), 1)))
    return boxes


def _settled(qtbot, item, timeout=2000):
    """Waits until nothing under ``item`` moves between two looks 50 ms
    apart. Columns and rows place their items on their next polish, after
    a change: a box measured before that is the old one (a card still on
    its title, a control still left of the value it follows). Gives up
    quietly after ``timeout`` ms; the tests' own waits still apply."""
    import time

    deadline = time.monotonic() + timeout / 1000
    before = _geometry(item)
    while time.monotonic() < deadline:
        qtbot.wait(50)
        now = _geometry(item)
        if now == before:
            return
        before = now


def _open_tab(qtbot, quick_window, find, tab, panel_name):
    """The Settings page on ``tab``, its panel ``panel_name`` laid out."""
    quick_window.services.nav.openSettings(tab)
    page = find(quick_window.window, "page_settings")
    panel = find(page, panel_name)
    qtbot.waitUntil(lambda: panel.property("width") > 0 and panel.property("height") > 0,
                    timeout=2000)
    _settled(qtbot, panel)
    return page


def _open(qtbot, quick_window, find):
    quick_window.services.nav.go("settings")
    page = find(quick_window.window, "page_settings")
    panel = find(page, "generalPanel")
    qtbot.waitUntil(lambda: panel.property("width") > 0 and panel.property("height") > 0,
                    timeout=2000)
    _settled(qtbot, panel)
    return page


def _focused(quick_window):
    item = quick_window.window.activeFocusItem()
    return item.objectName() if item is not None else ""


def _footer_stops(page):
    """The footer's Tab stops while there are unsaved changes: those of the
    copy pinned to the page's bottom while it is in use (the footer itself
    not fully in view), else the footer's own."""
    suffix = "Pinned" if page.property("pinned") else ""
    return [name + suffix for name in ("settingsReset", "settingsDiscard", "settingsSave")]


# 23
def test_the_tab_keeps_its_measures(qtbot, general, quick_window, find, named_items,
                                       assert_quiet):
    page = _open(qtbot, quick_window, find)
    content = find(page, "settingsContent")
    cx, cy, cw, _ch = _box(content)
    title = find(page, "appearanceTitle")
    light, dark = find(page, "themeCard_light"), find(page, "themeCard_dark")

    def placed():
        # The column puts the cards under the title when it is laid out.
        return (abs(_scene(title).x() - cx) <= 1 and abs(_scene(title).y() - cy) <= 1
                and abs(light.property("width") - (cw - 14) / 2) <= 1
                and _scene(light).y() > _bottom(title))

    qtbot.waitUntil(placed, timeout=2000)
    assert title.property("text") == "Appearance"
    assert title.property("font").pixelSize() == 26
    assert _scene(light).y() - _bottom(title) == pytest.approx(12, abs=1)
    assert _scene(dark).x() - _right(light) == pytest.approx(14, abs=1)
    assert _scene(dark).y() == pytest.approx(_scene(light).y(), abs=1)
    assert light.property("height") == pytest.approx(145, abs=3)
    preview = _in(light, "themePreview")
    px, py, pw, ph = _box(preview)
    assert (px - _scene(light).x(), py - _scene(light).y(), ph) == pytest.approx((10, 10, 96),
                                                                                 abs=1)
    assert pw == pytest.approx(light.property("width") - 20, abs=1)
    blocks = sorted(named_items(light, "themeBlock"), key=lambda b: _scene(b).x())
    assert [(b.property("width"), b.property("height")) for b in blocks] == [(26, 38)] * 2
    assert _scene(blocks[0]).x() - px == pytest.approx(12, abs=1)
    assert _scene(blocks[1]).x() - _right(blocks[0]) == pytest.approx(8, abs=1)
    assert py + ph - _bottom(blocks[0]) == pytest.approx(12, abs=1)
    pill = _in(light, "themePill")
    assert (pill.property("width"), pill.property("height")) == (44, 14)
    assert px + pw - _right(pill) == pytest.approx(12, abs=1)
    assert py + ph - _bottom(pill) == pytest.approx(12, abs=1)
    assert _in(light, "themeName").property("text") == "Light"
    # Where MeManga has a title bar of its own, its row follows the cards.
    title_bar = find(page, "settingsTitleBarRow")
    above = dark
    if general.g.property("titleBarRow"):
        assert title_bar.property("visible") is True
        assert _scene(title_bar).y() - _bottom(dark) == pytest.approx(12, abs=1)
        assert title_bar.property("width") == pytest.approx(cw, abs=1)
        # Its hint is the view-model's: when the change applies, or why
        # MeManga's own title bar is not used.
        assert general.g.property("titleBarHint") == "Takes effect the next time MeManga starts."
        assert _in(title_bar, "settingHint").property("text") == general.g.property(
            "titleBarHint")
        above = title_bar
    else:
        assert title_bar.property("visible") is False
    fmt_title = find(page, "formatTitle")
    assert _scene(fmt_title).y() - _bottom(above) == pytest.approx(26, abs=1)
    switch = find(page, "settingsFormat")
    assert _scene(switch).x() == pytest.approx(cx, abs=1)
    assert _scene(switch).y() - _bottom(fmt_title) == pytest.approx(12, abs=1)
    assert switch.property("height") == pytest.approx(41, abs=2)
    assert switch.property("leftPadding") == 4
    assert switch.property("pill") is True
    segments = named_items(switch, "segment")
    assert [s.property("text") for s in segments] == ["PDF", "EPUB", "CBZ", "ZIP", "Images"]
    assert switch.property("width") < cw
    downloads, naming = find(page, "settingsDownloads"), find(page, "settingsNaming")
    assert _scene(downloads).y() - _bottom(switch) == pytest.approx(26, abs=1)
    assert _scene(naming).y() - _bottom(downloads) == pytest.approx(26, abs=1)
    rows = [find(page, name) for name in ("settingsDirectoryRow", "settingsConcurrentRow",
                                          "settingsDataSaverRow")]
    assert all(row.property("visible") for row in rows)
    field = _in(rows[0], "settingField")
    browse = find(page, "settingsBrowse")
    assert field.property("width") == pytest.approx(260, abs=1)
    assert _scene(browse).x() - _right(field) == pytest.approx(16, abs=1)
    assert _right(browse) == pytest.approx(cx + cw - 20, abs=1)
    slider = _in(rows[1], "settingSlider")
    value = _in(rows[1], "settingSliderValue")
    assert slider.property("width") == pytest.approx(200, abs=1)
    assert value.property("width") == pytest.approx(24, abs=1)
    assert value.property("text") == "2"
    template = _in(find(page, "settingsTemplateRow"), "settingField")
    assert template.property("width") == pytest.approx(320, abs=1)
    assert _right(template) == pytest.approx(cx + cw - 20, abs=1)
    assert template.property("text") == TEMPLATE
    links = named_items(page, "settingsVariable")
    assert [link.property("text") for link in links] == ["{title}", "{chapter}", "{source}",
                                                         "{date}"]
    preview_row = find(page, "settingsPreviewRow")
    assert preview_row.property("value") == "Chainsaw Man - Chapter 0001.000.pdf"
    assert find(page, "settingsFooter").property("visible") is True
    assert find(page, "settingsImageLine").property("visible") is False
    assert find(page, "settingsFormatNote").property("visible") is False
    assert_quiet(quick_window)


# 24
def test_a_theme_card_switches_the_theme_at_once_and_marks_itself(
        qtbot, general, quick_window, find, accessibility, assert_quiet):
    from PySide6.QtCore import Qt

    accessibility.start()
    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    light, dark = find(page, "themeCard_light"), find(page, "themeCard_dark")
    assert _in(dark, "themeSelected").property("visible") is True
    assert _in(dark, "themeCardRing").property("visible") is True
    assert _in(light, "themeSelected").property("visible") is False
    assert (light.property("activeFocusOnTab"), dark.property("activeFocusOnTab")) == (
        False, True)
    assert _accessible(light).property("name") == "Light theme"
    assert (reported_check(dark), reported_check(light)) == ((True, True), (True, False))
    _click(quick_window, light)
    qtbot.waitUntil(lambda: general.appearance.theme == "light", timeout=2000)
    assert _in(light, "themeSelected").property("visible") is True
    assert _in(light, "themeCardRing").property("visible") is True
    assert _in(dark, "themeCardRing").property("visible") is False
    assert (reported_check(light), reported_check(dark)) == ((True, True), (True, False))
    light.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Right)
    qtbot.waitUntil(lambda: general.appearance.theme == "dark", timeout=2000)
    assert dark.property("activeFocus") is True
    _key(quick_window, Qt.Key.Key_Up)
    qtbot.waitUntil(lambda: general.appearance.theme == "light", timeout=2000)
    assert light.property("activeFocus") is True
    general.appearance.setTheme("dark")  # the focused card is not the current one now
    _key(quick_window, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: general.appearance.theme == "light", timeout=2000)
    assert_quiet(quick_window)


# 25
def test_the_theme_is_not_part_of_the_draft(qtbot, general, quick_window, find,
                                            assert_quiet):
    page = _open(qtbot, quick_window, find)
    _click(quick_window, find(page, "themeCard_light"))
    qtbot.waitUntil(lambda: general.appearance.theme == "light", timeout=2000)
    assert general.vm.dirty is False
    assert find(page, "settingsSaveText").property("text") == "All changes saved"
    general.vm.set("data_saver", True)
    general.vm.discard()
    assert general.appearance.theme == "light"
    assert_quiet(quick_window)


# 26
def test_images_shows_the_image_types_and_another_format_hides_them(
        qtbot, general, quick_window, find, named_items, assert_quiet):
    page = _open(qtbot, quick_window, find)
    switch = find(page, "settingsFormat")
    line = find(page, "settingsImageLine")
    segments = named_items(switch, "segment")
    _click(quick_window, segments[4])
    qtbot.waitUntil(lambda: line.property("visible") is True, timeout=2000)
    assert general.vm.values["output_format"] == "jpg"
    assert switch.property("value") == "images"
    types = find(page, "settingsImageType")
    assert types.property("value") == "jpg"
    # The column places the line on its next polish.
    qtbot.waitUntil(lambda: abs(_scene(line).y() - _bottom(switch) - 8) <= 1, timeout=2000)
    _click(quick_window, named_items(types, "segment")[2])
    qtbot.waitUntil(lambda: general.vm.values["output_format"] == "webp", timeout=2000)
    _click(quick_window, segments[0])
    qtbot.waitUntil(lambda: line.property("visible") is False, timeout=2000)
    assert general.vm.values["output_format"] == "pdf"
    _click(quick_window, segments[4])
    qtbot.waitUntil(lambda: general.vm.values["output_format"] == "webp", timeout=2000)
    assert_quiet(quick_window)


# 27
def test_a_variable_is_inserted_at_the_cursor(qtbot, general, quick_window, find,
                                              named_items, reveal, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    field = _in(find(page, "settingsTemplateRow"), "settingField")
    links = {link.property("text"): link for link in named_items(page, "settingsVariable")}
    field.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Home)
    _click(quick_window, links["{source}"])
    qtbot.waitUntil(lambda: field.property("text") == "{source}" + TEMPLATE, timeout=2000)
    assert field.property("cursorPosition") == len("{source}")
    assert field.property("activeFocus") is True
    assert general.vm.values["naming_template"] == "{source}" + TEMPLATE
    # A selection is replaced: select "{title}" after the inserted text.
    for _ in range(len("{title}")):
        _key(quick_window, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    # The change made the draft dirty: the pinned save bar may now cover
    # the links; the click goes to the link where the window shows it.
    reveal(links["{date}"])
    assert field.property("selectedText") == "{title}"
    _click(quick_window, links["{date}"])
    expected = "{source}{date}" + TEMPLATE[len("{title}"):]
    qtbot.waitUntil(lambda: field.property("text") == expected, timeout=2000)
    assert general.vm.values["naming_template"] == expected
    assert _accessible(links["{date}"]).property("name") == "Insert {date}"
    assert_quiet(quick_window)


# 28
def test_the_preview_changes_while_typing(qtbot, general, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    field = _in(find(page, "settingsTemplateRow"), "settingField")
    preview = find(page, "settingsPreviewRow")
    field.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_End)
    _type(quick_window, "x")
    qtbot.waitUntil(
        lambda: preview.property("value") == "Chainsaw Man - Chapter 0001.000x.pdf",
        timeout=2000)
    general.g.setFormat("epub")
    qtbot.waitUntil(
        lambda: preview.property("value") == "Chainsaw Man - Chapter 0001.000x.epub",
        timeout=2000)
    assert general.vm.dirty is True
    assert_quiet(quick_window)


# 29
def test_the_slider_shows_its_value_and_takes_arrow_keys(qtbot, general, quick_window, find,
                                                        assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    row = find(page, "settingsConcurrentRow")
    slider, value = _in(row, "settingSlider"), _in(row, "settingSliderValue")
    assert (slider.property("from"), slider.property("to")) == (1, 8)
    assert row.property("hint") == "Chapters downloading at once, at most 2 from one source."
    slider.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Right)
    qtbot.waitUntil(lambda: value.property("text") == "3", timeout=2000)
    assert general.vm.values["max_concurrent"] == 3
    assert general.vm.save() is True
    assert general.config.get("gui.max_concurrent_downloads") == 3
    assert general.vm._controller.worker.limits == [3]
    assert_quiet(quick_window)


# 30
def test_browse_fills_the_field(qtbot, general, quick_window, find, assert_quiet):
    page = _open(qtbot, quick_window, find)
    row = find(page, "settingsDirectoryRow")
    field = _in(row, "settingField")
    assert field.property("text") == str(general.folder)
    chosen = str(general.tmp / "Comics")
    general.pickers.answers = [chosen]
    _click(quick_window, find(page, "settingsBrowse"))
    qtbot.waitUntil(lambda: field.property("text") == chosen, timeout=2000)
    assert general.pickers.calls == [("folder", "Select the download directory",
                                      str(general.folder), "")]
    assert row.property("hint") == "Chapters already downloaded stay in the old folder."
    assert general.vm.dirty is True and general.config.saves == 0
    assert_quiet(quick_window)


# 31
def test_tab_order_of_the_general_tab(qtbot, general, quick_window, find, rail_tab,
                                      assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    general.vm.set("max_concurrent", 3)  # dirty: Discard is present
    discard = find(page, "settingsDiscard")
    qtbot.waitUntil(lambda: discard.property("visible") is True, timeout=2000)
    rail_tab(page, "general").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    # Where MeManga has a title bar of its own, its switch follows the cards.
    title_bar = ["settingToggle"] if general.g.property("titleBarRow") else []
    # The footer is below the fold at 1100 x 750: its pinned copy follows
    # the last control.
    expected = ["themeCard_dark", *title_bar, "segment", "settingField", "settingsBrowse",
                "settingSlider", "settingToggle", "settingField", "settingsVariable",
                "settingsVariable", "settingsVariable", "settingsVariable",
                "settingsResetPinned", "settingsDiscardPinned", "settingsSavePinned"]
    seen = []
    for _ in expected:
        _key(quick_window, Qt.Key.Key_Tab)
        seen.append(_focused(quick_window))
    assert seen == expected
    assert page.property("pinned") is True
    assert_quiet(quick_window)


def test_the_save_bar_is_pinned_while_dirty_and_the_footer_is_out_of_view(
        qtbot, general, quick_window, find, assert_quiet):
    page = _open(qtbot, quick_window, find)
    bar = find(page, "settingsPinnedBar")
    footer = find(page, "settingsFooter")
    scroller = find(page, "pageScroller")
    content = find(page, "settingsContent")
    assert _bottom(footer) > _bottom(scroller)  # below the fold at 1100 x 750
    assert page.property("pinned") is False  # nothing to save: nothing pinned
    assert bar.property("visible") is False
    assert footer.property("enabled") is True
    general.vm.set("max_concurrent", 3)
    qtbot.waitUntil(lambda: bar.property("visible") is True, timeout=2000)
    pinned = find(page, "settingsFooterPinned")
    assert bar.property("opacity") == pytest.approx(1)
    assert _bottom(bar) == pytest.approx(_bottom(page), abs=1)
    assert (_scene(bar).x(), bar.property("width")) == pytest.approx(
        (_scene(page).x(), page.property("width")), abs=1)
    assert (_scene(pinned).x(), pinned.property("width")) == pytest.approx(
        (_scene(content).x(), content.property("width")), abs=1)
    assert _scene(pinned).y() == pytest.approx(_scene(bar).y(), abs=1)
    assert bar.property("height") == pytest.approx(pinned.property("height") + 18, abs=1)
    assert find(page, "settingsSaveTextPinned").property("text") == "Unsaved changes"
    assert find(page, "settingsDiscardPinned").property("visible") is True
    assert footer.property("enabled") is False
    assert _accessible(footer).property("ignored") is True
    # Scrolled to the end, the footer is in view: the copy goes.
    scroller.setProperty("contentY", scroller.property("maxContentY"))
    qtbot.waitUntil(lambda: bar.property("visible") is False, timeout=2000)
    assert footer.property("enabled") is True
    scroller.setProperty("contentY", 0)
    qtbot.waitUntil(lambda: bar.property("visible") is True, timeout=2000)
    general.vm.discard()
    qtbot.waitUntil(lambda: bar.property("visible") is False, timeout=2000)
    assert page.property("pinned") is False
    assert footer.property("enabled") is True
    assert_quiet(quick_window)


def test_the_keys_follow_the_save_bar_and_never_hide_behind_it(
        qtbot, general, quick_window, find, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    bar = find(page, "settingsPinnedBar")
    scroller = find(page, "pageScroller")
    general.vm.set("max_concurrent", 3)
    qtbot.waitUntil(lambda: bar.property("visible") is True, timeout=2000)
    # A control reached with Tab is scrolled above the bar, not under it.
    last = named_items(page, "settingsVariable")[-1]
    last.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: last.property("activeFocus") is True, timeout=2000)
    assert bar.property("visible") is True
    assert _bottom(last) <= _scene(bar).y() + 0.5
    # The pinned Save hands the keys to the footer's when that comes into
    # view, and takes them back when it goes out of view.
    pinned_save = find(page, "settingsSavePinned")
    pinned_save.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: _focused(quick_window) == "settingsSavePinned", timeout=2000)
    scroller.setProperty("contentY", scroller.property("maxContentY"))
    qtbot.waitUntil(lambda: _focused(quick_window) == "settingsSave", timeout=2000)
    assert bar.property("visible") is False
    scroller.setProperty("contentY", 0)
    qtbot.waitUntil(lambda: _focused(quick_window) == "settingsSavePinned", timeout=2000)
    assert_quiet(quick_window)


# 32
def test_the_settings_tab_opens_the_real_page(qtbot, general, quick_window, find, named_items,
                                              rail_tab, assert_quiet):
    window = quick_window.window
    (tab,) = [t for t in named_items(window, "tab") if t.property("page") == "settings"]
    _click(quick_window, tab)
    qtbot.waitUntil(lambda: quick_window.services.nav.page == "settings", timeout=2000)
    page = find(window, "page_settings")
    heading = find(page, "settingsHeading")
    qtbot.waitUntil(lambda: heading.property("width") > 0, timeout=2000)
    assert heading.property("text") == "Settings"
    assert named_items(window, "pagePending") == []
    assert named_items(window, "pageTitle") == []
    assert rail_tab(page, "general").property("text") == "General"
    assert_quiet(quick_window)


def test_the_tab_walk_closes_on_the_general_tab(qtbot, general, quick_window, find, rail_tab,
                                                tab_walk, assert_quiet):
    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    names = tab_walk(quick_window, rail_tab(page, "general"))
    assert names[1] == "themeCard_dark"
    assert "settingsSave" in names
    assert_quiet(quick_window)
