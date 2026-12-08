"""Short error summaries for the Qt Quick interface (ported from the widget
interface's error details module, same behaviour)."""

from __future__ import annotations

import pytest

from memanga.gui.quick.core import errors

# A real 246-character failure from a refused source connection.
LONG_ERROR = (
    "All sources failed for 'Issue 342 Repro': mangapill.com: "
    "HTTPSConnectionPool(host='127.0.0.1', port=9): Max retries exceeded "
    "with url: /manga/issue-342-repro (Caused by NewConnectionError("
    "\"HTTPSConnection(host='127.0.0.1', port=9): Failed to establish a "
    "new connection: [Errno 111] Connection refused\"))"
)


@pytest.fixture(autouse=True)
def _no_registered_secrets(monkeypatch):
    from memanga import output
    monkeypatch.setattr(output, "_secrets", set())


def test_summary_is_one_redacted_line_within_the_limit():
    assert errors.summarize_error("first\n  second\tthird") == "first second third"
    assert "hunter22" not in errors.summarize_error("auth password=hunter22")
    assert errors.summarize_error("network down") == "network down"
    assert len(errors.summarize_error(LONG_ERROR)) <= errors.SUMMARY_CHARS


def test_summary_cuts_at_a_word_and_marks_it():
    summary = errors.summarize_error(LONG_ERROR, 80)
    assert len(summary) <= 80
    assert summary.endswith("…")
    assert LONG_ERROR.startswith(summary[:-1].rstrip())
    assert not summary.endswith("hos…")


def test_notification_message_bounds_both_parts():
    message = errors.notification_message("Check failed: " + "T" * 100, LONG_ERROR)
    head, _, summary = message.partition(" - ")
    assert len(head) <= errors.PREFIX_CHARS
    assert len(summary) <= errors.SUMMARY_CHARS
    assert errors.notification_message("", "") == "Error - Unknown error"
    assert "hunter22" not in errors.notification_message("token=hunter22", "boom")


def test_has_more_detail():
    assert errors.has_more_detail("Check failed: X - All sources…", LONG_ERROR)
    assert not errors.has_more_detail("Check failed: X - boom", "boom")
    assert not errors.has_more_detail("anything", "")


def test_incomplete_notice_wording():
    assert errors.incomplete_notice(12345) == (
        "Only the first part of this error is shown: it was 12,345 characters long "
        "and the rest was not kept.")
    for unknown in (None, 0, -1, "12"):
        assert errors.incomplete_notice(unknown) == (
            "Only the first part of this error is shown; the rest was not kept.")


@pytest.mark.parametrize("value", [
    "network down", "first\n second", LONG_ERROR, "auth password=hunter22", "", None,
    ValueError("bad value"), "x" * 79, "x" * 80, "x" * 81,
])
def test_results_match_the_current_interface(value):
    # Remove with memanga/gui/components/error_details.py.
    from memanga.gui.components import error_details as widget

    assert errors.summarize_error(value) == widget.summarize_error(value)
    assert errors.summarize_error(value, 30) == widget.summarize_error(value, 30)
    assert errors.notification_message(value, value) == widget.notification_message(value, value)
    text = "" if value is None else str(value)
    assert errors.has_more_detail("x", text) == widget.has_more_detail("x", text)
    assert errors.incomplete_notice(len(text)) == widget.incomplete_notice(len(text))
