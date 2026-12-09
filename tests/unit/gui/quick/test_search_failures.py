"""Why the sources of one search failed (S18): the bounds, the cut mark,
redaction, the text, the notice and the reasons (the widget Search
page's ``_keep_failure`` and failure details)."""

from __future__ import annotations

from pathlib import Path

from memanga.gui.quick.core.search_failures import (BROWSER_REASON,
                                                    SEARCH_ERRORS_MAX_CHARS,
                                                    SOURCE_ERROR_MAX_CHARS, Failures)


def _kept(failures):
    return [error for _source, error in failures._failures]


# 7
def test_failures_are_kept_whole_within_the_bounds():
    failures = Failures()
    text = "word " * 3000
    failures.add("a.com", text)
    assert _kept(failures) == [text.strip()]
    assert (failures.count, failures.cut) == (1, 0)


# 8
def test_one_error_is_cut_at_the_source_bound():
    failures = Failures()
    failures.add("a.com", "x" * 25_000)
    assert _kept(failures) == ["x" * SOURCE_ERROR_MAX_CHARS + "… [5000 more characters cut]"]
    assert failures.cut == 1


# 9 (TestSearchPage::test_search_failure_total_is_bounded)
def test_search_failure_total_is_bounded():
    failures = Failures()
    for index in range(7):
        failures.add(f"s{index}.com", "y" * 19_000)
    kept = sum(len(error.split("…")[0]) for error in _kept(failures))
    assert kept <= SEARCH_ERRORS_MAX_CHARS
    assert _kept(failures)[5] == "y" * 5_000 + "… [14000 more characters cut]"
    assert _kept(failures)[6] == "… [19000 more characters cut]"
    assert failures.cut == 2


# 10
def test_errors_are_redacted():
    failures = Failures()
    home = str(Path.home())
    failures.add("a.com", f"open {home}/secret/file failed; password=hunter2")
    shown = failures.text() + " ".join(row["reason"] for row in failures.rows())
    assert home not in shown and "hunter2" not in shown
    assert "~/secret/file" in failures.text()


# 11
def test_the_text():
    failures = Failures()
    failures.add("a.com", "boom")
    failures.add("b.org", "bang")
    assert failures.text() == "a.com: boom\n\nb.org: bang"
    assert failures.copy_text() == failures.text()
    failures.clear()
    assert (failures.count, failures.text(), failures.rows()) == (0, "", [])


# 12
def test_the_notice():
    failures = Failures()
    failures.add("a.com", "boom")
    assert failures.notice() == ""
    failures.add("b.com", "z" * 20_001)
    assert failures.notice() == (
        "1 of these errors is shortened where marked: a search keeps up to 20,000 "
        "characters per source and 100,000 in total.")
    failures.add("c.com", "z" * 20_001)
    assert failures.notice().startswith("2 of these errors are shortened where marked")
    assert failures.copy_text() == failures.text() + "\n\n" + failures.notice()


# 13
def test_reasons():
    failures = Failures()
    failures.add("a.com", "Timeout\n  while reading\tthe page")
    failures.add("b.com", "Playwright is missing; run playwright install")
    failures.add("c.com", "Executable doesn't exist at /opt/browser")
    failures.add(None, None)
    rows = failures.rows()
    assert rows[0] == {"source": "a.com", "reason": "Timeout while reading the page",
                       "install": False}
    assert [row["reason"] for row in rows[1:3]] == [BROWSER_REASON, BROWSER_REASON]
    assert [row["install"] for row in rows] == [False, True, True, False]
    assert rows[3] == {"source": "?", "reason": "Unknown error", "install": False}
