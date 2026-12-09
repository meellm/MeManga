"""The bottom bar's numbers (the widget reader's ``_update_progress_display``
and ``_unit_text``): the page field's text and description, the
percentage and the slider's steps in a paged layout and in the strip."""

from __future__ import annotations

from memanga.gui.quick.reader.seek import (EMPTY_TEXT, Progress, empty, page_index,
                                           paged_progress, strip_progress, unit_text)

SINGLE = [(page, page) for page in range(21)]
# Two-page spreads with the cover alone: (0), (1, 2), (3, 4) ... (19, 20).
DOUBLE = [(0, 0)] + [(page, page + 1) for page in range(1, 21, 2)]


# S58-1
def test_paged_progress_names_the_view():
    assert paged_progress(SINGLE, 2, 21) == Progress("3 / 21", "Page 3 of 21", 14, 21, 2)
    spread = Progress("4–5 / 21", "Pages 4–5 of 21", 23, 11, 2)
    assert paged_progress(DOUBLE, 3, 21) == spread
    assert paged_progress(DOUBLE, 4, 21) == spread  # either page of the view
    assert paged_progress(DOUBLE, 20, 21).percent == 100  # from the view's last page
    assert paged_progress([], 0, 21) == empty()
    assert paged_progress(SINGLE, 0, 0) == empty()


# S58-2 (TestDisplayBounds::test_continuous_read_rule_puts_the_slider_at_its_end)
def test_strip_progress_and_the_read_rule():
    assert strip_progress(4, 40, False) == Progress("5 / 40", "Page 5 of 40", 12, 40, 4)
    read = strip_progress(37, 40, True)
    assert (read.text, read.percent, read.unit) == ("38 / 40", 100, 39)
    assert strip_progress(99, 40, False).text == "40 / 40"  # clamped
    assert strip_progress(0, 0, False) == empty()


# S58-3
def test_empty_unit_text_and_page_index():
    assert empty() == Progress(EMPTY_TEXT, "", 0, 0, 0)
    assert EMPTY_TEXT == "— / —"
    assert unit_text(9, paged=False, views=[], total=40) == "10 / 40"
    assert unit_text(99, paged=False, views=[], total=40) == "40 / 40"
    assert unit_text(-3, paged=False, views=[], total=40) == "1 / 40"
    assert unit_text(2, paged=True, views=DOUBLE, total=21) == "4–5 / 21"
    assert unit_text(99, paged=True, views=DOUBLE, total=21) == "20–21 / 21"
    assert unit_text(0, paged=True, views=SINGLE, total=21) == "1 / 21"
    assert unit_text(0, paged=True, views=[], total=21) == ""
    assert unit_text(0, paged=False, views=[], total=0) == ""
    assert [page_index(n, 40) for n in (0, 1, 40, 41)] == [0, 0, 39, 39]
    assert page_index(5, 0) == 0
