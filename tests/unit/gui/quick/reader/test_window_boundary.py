"""The page window at the chapter's ends: a paged panel in place of the
view, the room under the strip's last page, the read rule's measures and
showing a focused control (the widget reader's ``_enter_boundary``,
``_leave_boundary``, ``TestPanelIsNotReading`` and ``_reveal_focused``)."""

from __future__ import annotations

import pytest

from .page_fakes import pages
from .test_window import HEIGHT, WIDTH, Strip

SINGLE = {"mode": "single"}
TALL = {"mode": "single", "fit": "width"}  # 1064 x 1596 in a 1100 x 696 view
LAST_BOTTOM = 40 * 1080  # the strip's last page ends here


@pytest.fixture
def window_of(qapp):
    made = []

    def make(options=None):
        made.append(Strip(pages(40), options=options))
        return made[-1]

    yield make
    for each in made:
        each.window.shutdown()


# S57-10
def test_a_panel_replaces_the_view(window_of):
    s = window_of(TALL)
    window = s.window
    window.go_to_view(39)
    assert window.set_boundary("end") is True
    assert window.boundary == "end" and window.view_at() == 39
    assert window.rows() == []
    assert (window.content_width, window.content_height) == (WIDTH, HEIGHT)
    assert window.maximum() == 0 and s.places[-1] == (0.0, 0.0)
    assert window.set_boundary("end") is False
    assert window.set_boundary(None) is True  # back at the reading corner
    assert [row[1] for row in window.rows()] == [39]
    assert window.maximum() == pytest.approx(936) and s.places[-1] == (0.0, 0.0)
    window.set_boundary("start")
    window.set_boundary(None, land_bottom=True)
    assert s.places[-1] == (0.0, pytest.approx(936))
    assert window.set_boundary("middle") is False


def test_the_strip_has_no_panels(window_of):
    window = window_of().window
    assert window.set_boundary("end") is False and window.boundary is None


# S57-10 (test_panel_survives_zoom_fit_and_resize_not_a_layout_switch)
def test_panel_survives_zoom_fit_and_resize_not_a_layout_switch(window_of):
    s = window_of(SINGLE)
    window = s.window
    window.go_to_view(39)
    window.set_boundary("end")
    window.set_zoom(1.5)
    assert window.boundary == "end" and window.rows() == [] and s.places[-1] == (0.0, 0.0)
    window.set_options({"fit": "width"})
    assert window.boundary == "end" and window.rows() == [] and s.places[-1] == (0.0, 0.0)
    window.set_viewport(900, 600, 1.0)
    window._resize_timer.stop()
    window._on_resize_timeout()
    assert window.boundary == "end" and window.rows() == []
    assert (window.content_width, window.content_height) == (900, 600)
    assert window.view_at() == 39
    window.set_layout("double")
    assert window.boundary is None and window.rows() != []


def test_a_new_chapter_starts_without_a_panel(window_of):
    s = window_of(SINGLE)
    s.window.set_boundary("start")
    s.window.open(pages(5), options=SINGLE)
    assert s.window.boundary is None and s.window.rows() != []


# S57-11
def test_the_tail_is_content_not_chapter(window_of):
    s = window_of()
    window = s.window
    assert window.strip_end() == LAST_BOTTOM
    assert window.content_height == LAST_BOTTOM + 40
    window.scrolled(0, 5 * 1080 + 100)
    count = len(s.places)
    window.set_tail(32 + 250)
    assert window.content_height == LAST_BOTTOM + 282 + 40
    assert window.maximum() == pytest.approx(LAST_BOTTOM + 322 - HEIGHT)
    assert s.places[count:] == [(0.0, 5 * 1080 + 100)]  # the place held
    assert "geometry" in s.signals
    window.set_tail(282)
    assert s.places[count + 1:] == []  # the same room: nothing
    # TestPanelIsNotReading: the read rule counts pages only.
    end = LAST_BOTTOM - HEIGHT
    assert window.page_end() == end
    window.scrolled(0, end - 17)
    assert window.strip_read() is False and window.at_bottom() is False
    window.scrolled(0, end)
    assert window.strip_read() is True and window.at_bottom() is False
    window.scrolled(0, window.maximum())
    assert window.at_bottom() is True
    assert window.strip_end() == LAST_BOTTOM


# M4-3: a view at the bottom stays at the bottom when the end panel
# grows or shrinks; any other view keeps its page.
def test_a_view_at_the_bottom_stays_there_when_the_tail_changes(window_of):
    s = window_of()
    window = s.window
    window.set_tail(200)
    window.scrolled(0, window.maximum())
    assert window.at_bottom() is True
    count = len(s.places)
    window.set_tail(260)
    assert window.maximum() == pytest.approx(LAST_BOTTOM + 300 - HEIGHT)
    assert window.y == window.maximum() and window.at_bottom() is True
    assert s.places[count:] == [(0.0, window.maximum())]
    window.set_tail(120)
    assert window.y == window.maximum()
    window.scrolled(0, window.maximum() - 30)
    before = window.y
    window.set_tail(300)
    assert window.y == before and window.at_bottom() is False


def test_the_tail_stays_from_chapter_to_chapter_and_paged_ignores_it(window_of):
    s = window_of()
    window = s.window
    window.set_tail(100)
    window.open(pages(3))
    assert window.content_height == 3 * 1080 + 100 + 40
    window.set_layout("single")
    assert window.content_height == window.geometry.content_height  # no room added
    assert window.strip_end() == 0 and window.page_end() == 0
    assert window.strip_read() is False and window.at_bottom() is False


def test_nothing_is_read_while_restoring_or_without_a_layout(qapp):
    from memanga.gui.pages.reader_layout import Anchor
    from memanga.gui.quick.reader.position import Saved

    s = Strip(pages(40), viewport=None, saved=Saved(anchor=Anchor(39, 0.5)))
    window = s.window
    assert window.restoring is True
    assert window.strip_read() is False and window.at_bottom() is False
    assert window.page_end() == 0 and window.reveal(0, 10) is False
    window.shutdown()


# S57-12
def test_reveal_makes_the_smallest_move(window_of):
    s = window_of()
    window = s.window
    count = len(s.places)
    assert window.reveal(100, 200) is False  # inside with its margin
    assert window.reveal(1000, 1100) is True
    assert s.places[count:] == [(0.0, 1150.0 - HEIGHT)]
    window.scrolled(0, 1150 - HEIGHT)
    assert window.reveal(10, 50) is True  # above: its top, clamped
    assert s.places[-1] == (0.0, 0.0)
    window.scrolled(0, 0)
    assert window.reveal(2000, 3000) is True  # taller than the view: its top
    assert s.places[-1] == (0.0, 1950.0)
    window.scrolled(0, window.maximum())
    assert window.reveal(LAST_BOTTOM, LAST_BOTTOM + 30) is False  # clamped: no move
