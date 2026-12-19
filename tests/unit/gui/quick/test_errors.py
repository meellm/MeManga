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


LONG_HEAD = "All sources failed for 'Issue 342 Repro': mangapill.com"
NOTICE = ("Only the first part of this error is shown: it was {} characters long and "
          "the rest was not kept.")
NO_NOTICE = "Only the first part of this error is shown; the rest was not kept."


# The results the earlier interface gave for the same values, kept as values:
# (value, summary, summary at 30, message, more detail, length for the notice).
@pytest.mark.parametrize("value, summary, short, message, more, length", [
    ("network down", "network down", "network down", "network down - network down", True, 12),
    ("first\n second", "first second", "first second", "first second - first second",
     True, 13),
    (LONG_ERROR, LONG_HEAD + "…", "All sources failed for…",
     f"{LONG_HEAD}… - {LONG_HEAD}…", True, 303),
    ("auth password=hunter22", "auth password=***", "auth password=***",
     "auth password=*** - auth password=***", True, 22),
    ("", "", "", "Error - Unknown error", False, 0),
    (None, "", "", "Error - Unknown error", False, 0),
    (ValueError("bad value"), "bad value", "bad value", "bad value - bad value", True, 9),
    ("x" * 79, "x" * 79, "x" * 29 + "…", "x" * 59 + "… - " + "x" * 79, True, 79),
    ("x" * 80, "x" * 80, "x" * 29 + "…", "x" * 59 + "… - " + "x" * 80, True, 80),
    ("x" * 81, "x" * 79 + "…", "x" * 29 + "…", "x" * 59 + "… - " + "x" * 79 + "…", True, 81),
])
def test_results_match_the_current_interface(value, summary, short, message, more, length):
    assert errors.summarize_error(value) == summary
    assert errors.summarize_error(value, 30) == short
    assert errors.notification_message(value, value) == message
    text = "" if value is None else str(value)
    assert errors.has_more_detail("x", text) is more
    assert len(text) == length
    assert errors.incomplete_notice(length) == (NOTICE.format(length) if length else NO_NOTICE)


# ── a lost connection, told apart from other failures ───────────────


def _wrapped(cause):
    try:
        raise cause
    except Exception as error:
        try:
            raise RuntimeError("the check failed") from error
        except RuntimeError as outer:
            return outer


def _connection_errors():
    import socket

    import requests

    return [requests.exceptions.ConnectionError("HTTPSConnectionPool(host='x'): Max retries"),
            requests.exceptions.Timeout("read timed out"),
            requests.exceptions.ReadTimeout("read timed out"),
            socket.gaierror(-3, "Temporary failure in name resolution"),
            TimeoutError("timed out"), ConnectionRefusedError(111, "refused")]


@pytest.mark.parametrize("index", range(6))
def test_a_lost_connection_is_a_network_failure(index):
    error = _connection_errors()[index]
    assert errors.network_failure(error) is True
    assert errors.network_failure(_wrapped(error)) is True


def test_other_failures_are_not_network_failures():
    import errno

    assert errors.network_failure(OSError(errno.ENOSPC, "No space left on device")) is False
    assert errors.network_failure(ValueError("bad answer")) is False
    assert errors.network_failure(_wrapped(ValueError("bad"))) is False
    assert errors.network_failure(None) is False


def test_the_cause_chain_is_followed_five_steps_only():
    error = TimeoutError("timed out")
    for _wrapper in range(5):
        error = _wrapped(error)
    assert errors.network_failure(error) is True
    assert errors.network_failure(_wrapped(error)) is False
