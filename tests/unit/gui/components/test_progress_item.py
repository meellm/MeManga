"""Download row states: text, bar, tooltip and the "x" button follow
the row's one state."""

from __future__ import annotations

import pytest


@pytest.fixture
def row(qapp, theme):
    from memanga.gui.components.progress_item import ProgressItem
    return ProgressItem(None, task_id="T:1", title="T", chapter="1",
                        on_cancel=lambda _id: None)


def _shown(row):
    return (row.state, row._status_label.text(), row._progress.value(),
            row._status_label.toolTip())


def test_new_row_is_waiting(row):
    assert _shown(row) == ("queued", "Waiting", 0, "")


def test_running_says_so_before_the_first_page(row):
    row.set_running()
    assert _shown(row) == ("running", "Downloading", 0, "")
    row.update_progress(3, 12)
    assert _shown(row) == ("running", "3/12 pages", 25, "")


def test_waiting_again_clears_pages_and_bar(row):
    row.update_progress(1, 1)
    row.set_waiting()
    assert _shown(row) == ("queued", "Waiting", 0, "")


def test_held_and_stopped_have_no_bar(row):
    row.update_progress(1, 1)
    row.set_held("img.a.test")
    assert _shown(row) == ("held", "Waiting · img.a.test asked to wait", 0, "")
    assert row.held_host() == "img.a.test"
    row.set_stopped("img.a.test")
    assert _shown(row) == ("stopped", "Stopped · img.a.test asked to wait", 0,
                           "Press Resume all to try again.")
    row.set_waiting()
    assert row.held_host() is None


def test_saved_and_partial(row):
    row.set_complete("/x.cbz")
    assert _shown(row)[:3] == ("saved", "Complete", 100)
    row.set_complete("/x.cbz", partial={"failed_pages": [3, 7], "total": 20})
    assert _shown(row)[:3] == ("partial", "Saved · 2 of 20 page(s) missing", 100)


def test_failed_row_says_when_the_old_copy_is_kept(row):
    from PySide6.QtWidgets import QPushButton
    row.update_progress(5, 10)
    row.set_error("HTTP 404 for page 3", kept_copy=True)
    state, text, bar, tooltip = _shown(row)
    assert state == "failed" and bar == 0
    assert text == "Error: HTTP 404 for page 3 · existing copy kept"
    assert "HTTP 404" in tooltip
    # Nothing left to cancel: the button dismisses the row.
    assert row.findChild(QPushButton).accessibleName() == "Dismiss"


def test_error_then_waiting_clears_the_error(row):
    from PySide6.QtWidgets import QPushButton
    row.set_error("HTTP 503")
    row.set_waiting()
    assert _shown(row) == ("queued", "Waiting", 0, "")
    assert row._status_label.accessibleDescription() == "Waiting"
    assert row.findChild(QPushButton).accessibleName() == "Cancel download"


def test_x_button_has_room_for_its_glyph_under_the_app_theme(row):
    # The app's button padding (6px 14px) is wider than the 22px row
    # button; the button's own style must leave its "x" room to draw.
    from PySide6.QtWidgets import QPushButton, QStyle, QStyleOptionButton
    btn = row.findChild(QPushButton)
    btn.ensurePolished()
    opt = QStyleOptionButton()
    opt.initFrom(btn)
    opt.text = btn.text()
    contents = btn.style().subElementRect(
        QStyle.SubElement.SE_PushButtonContents, opt, btn)
    assert (btn.width(), btn.height()) == (22, 22)
    assert contents.width() >= btn.fontMetrics().horizontalAdvance("x")
    assert contents.height() > 0


def test_row_has_no_style_sheet_of_its_own(row):
    # Styled by role in the app sheet, like the Detail chapter rows.
    from PySide6.QtWidgets import QWidget
    assert all(not w.styleSheet() for w in [row, *row.findChildren(QWidget)])


@pytest.mark.parametrize("setter, tone, token", [
    (lambda r: r.set_waiting(), "muted", "text.t_3"),
    (lambda r: r.set_held("h.test"), "muted", "text.t_3"),
    (lambda r: r.set_stopped("h.test"), "warn", "status.warn"),
    (lambda r: r.set_running(), "muted", "text.t_3"),
    (lambda r: r.set_complete("/x"), "ok", "status.success"),
    (lambda r: r.set_complete("/x", partial={"failed_pages": [1], "total": 2}),
     "warn", "status.warn"),
    (lambda r: r.set_error("boom"), "error", "status.danger"),
])
def test_status_tone_and_colour_follow_the_state(row, theme, setter, tone, token):
    from PySide6.QtGui import QColor, QPalette
    label = row._status_label
    # Start from another tone, so the change itself is tested.
    if tone == "error":
        row.set_complete("/start")
    else:
        row.set_error("first")
    setter(row)
    label.ensurePolished()
    assert label.property("tone") == tone
    colour = label.palette().color(QPalette.ColorRole.WindowText)
    assert colour == QColor(theme.tokens()[token])


def test_x_keeps_its_name_size_and_glyph_under_the_theme(row):
    from PySide6.QtWidgets import QPushButton
    btn = row.findChild(QPushButton)
    btn.ensurePolished()
    assert btn.property("variant") == "row_x"
    assert (btn.text(), btn.width(), btn.height()) == ("x", 22, 22)
    assert btn.accessibleName() == "Cancel download"
    row.set_error("boom")
    assert btn.accessibleName() == "Dismiss" and btn.toolTip() == "Dismiss"
