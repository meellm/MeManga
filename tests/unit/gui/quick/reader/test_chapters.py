"""The neighbour chapters of the reader (the widget reader's
``_sync_navigation_chapters``, ``_insert_navigation_chapter`` and
``_navigation_neighbor``)."""

from __future__ import annotations

from memanga.gui.quick.reader.chapters import Order, insert, sort_key


def test_sort_key():
    assert sort_key("12") == 12.0
    assert sort_key("12.5") == 12.5
    assert sort_key("Extra") is None


def test_insert_by_number_and_the_unnumbered_last():
    sequence = ["1", "3", "Extra"]
    insert(sequence, "2")
    assert sequence == ["1", "2", "3", "Extra"]
    insert(sequence, "Oneshot")
    assert sequence == ["1", "2", "3", "Extra", "Oneshot"]
    insert(sequence, "10")
    assert sequence == ["1", "2", "3", "10", "Extra", "Oneshot"]
    unnumbered = ["Extra"]
    insert(unnumbered, "4")
    assert unnumbered == ["4", "Extra"]
    middle = ["1", "Side story", "2"]  # a label inside the list keeps its place
    insert(middle, "3")
    assert middle == ["1", "Side story", "2", "3"]


# S57-1
def test_the_downloaded_list_is_the_order_while_it_holds_the_chapter():
    order = Order()
    downloaded = ["1", "2", "3"]
    assert order.sync(downloaded, "2") == ["1", "2", "3"]
    assert order.neighbour(+1, downloaded, "2") == "3"
    assert order.neighbour(-1, downloaded, "2") == "1"
    assert order.neighbour(+1, downloaded, "3") is None
    assert order.neighbour(-1, downloaded, "1") is None


# S57-2
def test_a_removed_chapter_keeps_its_place_as_the_anchor():
    order = Order()
    order.sync(["1", "2", "3"], "2")
    # Chapter 2 removed after reading; 2.5 downloaded meanwhile.
    downloaded = ["1", "3", "2.5"]
    assert order.sync(downloaded, "2") == ["1", "2", "2.5", "3"]
    assert order.neighbour(+1, downloaded, "2") == "2.5"
    assert order.neighbour(-1, downloaded, "2") == "1"
    # A stale entry (1 removed too) is skipped.
    downloaded = ["3", "2.5"]
    assert order.neighbour(-1, downloaded, "2") is None
    assert order.neighbour(+1, ["3"], "2") == "3"


def test_an_unparseable_label_goes_last_and_reset_forgets():
    order = Order()
    order.sync(["1", "2"], "2")
    downloaded = ["1", "Extra"]
    assert order.sync(downloaded, "2") == ["1", "2", "Extra"]
    assert order.neighbour(+1, downloaded, "2") == "Extra"
    order.reset()
    assert order.sync(["5"], "2") == ["2", "5"]


def test_labels_are_strings():
    order = Order()
    assert order.neighbour(+1, [1, 2], "1") == "2"
