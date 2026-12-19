"""The interactive menu (`memanga tui`) driven through the real CLI.

Input is scripted on a stdin that claims to be a terminal. Command
handlers that would change something are replaced by recorders, so each
test checks the exact arguments a menu path hands to its command; a few
tests keep the real handler where its own question is the point.
"""

from __future__ import annotations

import io
import json
import sys

import pytest

from memanga import cli, cli_tui
from memanga.config import Config


class _Tty(io.StringIO):
    """Scripted terminal input. A line "^C" raises KeyboardInterrupt;
    after the last line, input ends (Ctrl-D)."""

    def __init__(self, *lines):
        super().__init__("".join(line + "\n" for line in lines))

    def isatty(self):
        return True

    def readline(self, *args):
        line = super().readline(*args)
        if line == "^C\n":
            raise KeyboardInterrupt
        return line


RECORDED = ("cmd_add", "cmd_update", "cmd_remove", "cmd_check", "cmd_failed",
            "cmd_config", "cmd_cron", "cmd_status", "cmd_export", "cmd_import",
            "cmd_search", "cmd_path", "cmd_read", "cmd_send", "cmd_doctor",
            "cmd_setup", "cmd_sources", "cmd_tracker")

BACKED_UP = {
    "title": "Alpha", "status": "reading", "send_to_kindle": True,
    "fallback_delay_days": 3,
    "sources": [
        {"url": "https://mangadex.org/title/0/x", "source": "mangadex.org"},
        {"url": "https://mangadex.org/title/1/y", "source": "mangadex.org"},
    ],
}


@pytest.fixture
def cfg_dir(isolated_home):
    return isolated_home / ".config" / "memanga"


@pytest.fixture
def seed(cfg_dir):
    """Write the library: a title gets a plain single-source entry, a
    dict is stored as given."""
    def _seed(*items):
        config = Config(cfg_dir)
        config.set("manga", [
            item if isinstance(item, dict) else
            {"title": item, "source": "mangadex.org",
             "url": f"https://mangadex.org/title/{i}/x", "status": "reading"}
            for i, item in enumerate(items)
        ])
        config.save()
    return _seed


@pytest.fixture
def records(cfg_dir):
    """State in the menu's config dir, for failure and delivery records."""
    from memanga.state import State
    return State(config_dir=cfg_dir)


@pytest.fixture
def email_on(cfg_dir):
    """Email delivery set up (mode and a reserved, unreachable address);
    nothing here can send."""
    def _on(delete_after_send=False):
        config = Config(cfg_dir)
        config.set("delivery.mode", "email")
        config.set("email.kindle_email", "reader@kindle.invalid")
        config.set("email.smtp_server", "127.0.0.1")
        config.set("email.smtp_port", 1)
        config.set("delivery.delete_after_send", delete_after_send)
        config.save()
    return _on


@pytest.fixture
def calls(monkeypatch):
    """Replace the handlers that write with recorders; `list` stays real."""
    seen = []

    def recorder(name):
        def handler(args):
            seen.append((name, args))
        return handler

    for name in RECORDED:
        monkeypatch.setattr(cli, name, recorder(name))
    return seen


@pytest.fixture
def drive(monkeypatch, cfg_dir, capsys):
    """Run `memanga tui` with these input lines; return (code, out, err)."""
    def _drive(*lines):
        monkeypatch.setattr(sys, "stdin", _Tty(*lines))
        monkeypatch.setattr(sys, "argv",
                            ["memanga", "--config-dir", str(cfg_dir), "tui"])
        capsys.readouterr()
        try:
            cli.main()
            code = 0
        except SystemExit as exc:
            code = exc.code
        out, err = capsys.readouterr()
        return code, out, err
    return _drive


def parsed(*argv):
    """What the command line would hand the handler for ARGV."""
    return vars(cli.build_parser().parse_args(list(argv)))


def only(calls, name):
    return [vars(args) for handler, args in calls if handler == name]


# ── Screen and main menu ───────────────────────────────────────────────

def test_header_and_menu_have_no_kindle_or_emoji(drive, calls):
    code, out, _ = drive("q")
    assert code == 0
    assert out.startswith(f"MeManga {cli.__version__}\n{cli_tui.TAGLINE}\n")
    assert "automation" not in out
    # Kindle only where it is the function: the Send entry.
    assert [line for line in out.splitlines() if "Kindle" in line] == [
        "  s  Send to Kindle"]
    assert out.isascii()
    for label in ("List manga", "Show download folder", "Check for new chapters",
                  "Mark chapters read or unread", "Send to Kindle",
                  "  7  Settings", "  9  Status", "  d  Diagnostics and setup",
                  "  o  Sources", "  t  Trackers", "Import library", "Help",
                  "Quit"):
        assert label in out
    assert calls == []


def test_enter_reprints_menu_and_runs_nothing(drive, calls, seed):
    seed("Alpha")
    code, out, _ = drive("", "  ", "q")
    assert code == 0
    assert out.count("Remove manga") == 3
    assert "Press Enter" not in out
    assert calls == []


def test_unknown_choice_asks_again(drive, calls):
    code, out, _ = drive("x", "Q")
    assert code == 0
    assert "Unknown choice: x. Enter a number or letter from the menu." in out
    assert out.count("Remove manga") == 1
    assert calls == []


def test_eof_at_main_menu_quits_cleanly(drive, calls):
    code, out, err = drive()
    assert code == 0
    assert "Traceback" not in out + err


def test_ctrl_c_at_main_menu_keeps_exit_130(drive, calls):
    code, _, err = drive("^C")
    assert code == cli.EXIT_INTERRUPTED
    assert "Interrupted." in err


def test_help_names_desktop_reader_only_outside_cli_only(drive, calls,
                                                         monkeypatch):
    _, out, _ = drive("?", "q")
    assert "memanga --gui" in out
    assert "cannot start" in out
    missing = out.split("Not in this menu:")[1].split(".")[0]
    for covered in ("search", "send,", "failed", "sources", "doctor", "setup"):
        assert covered not in missing
    assert "connecting trackers and sending progress to them" in missing
    monkeypatch.setenv("MEMANGA_CLI_ONLY", "1")
    _, out, _ = drive("?", "q")
    assert "--gui" not in out


# ── Cancelling ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("lines", [
    ("4", "b", "q"), ("4", "B", "q"), ("4", "^C", "q"), ("4",),
], ids=["b", "B", "ctrl-c", "ctrl-d"])
def test_back_at_a_menu_question_changes_nothing(drive, calls, seed, lines):
    seed("Alpha")
    code, out, _ = drive(*lines)
    assert code == 0
    assert "Cancelled. Nothing was changed." in out
    assert only(calls, "cmd_remove") == []


@pytest.mark.parametrize("lines", [
    ("1", "b"), ("2", "b"), ("2", "1", "b"), ("2", "1", "Berserk", "^C"),
    ("3", "#1", "b"), ("3", "#1", "5", "b"), ("p", "b"), ("r", "#1", "b"),
    ("r", "#1", "1"),  # Ctrl-D at the chapter question
    ("5", "#1", "3", "b"), ("5", "#1", "", "4", "^C"), ("s", "b"),
    ("7", "b"), ("d", "^C"), ("d", "3", "b"), ("d", "3", "2", "^C"),
    ("o", "b"), ("o", "", "b"),
], ids=["list", "add", "search", "search-source", "edit", "backup", "path",
        "read", "chapters-eof", "check-start", "check-stop", "send",
        "settings", "diagnostics", "setup-choice", "setup-confirm",
        "sources-query", "sources-filter"])
def test_back_at_menu_flow_questions_changes_nothing(drive, calls, seed, lines):
    seed(BACKED_UP)
    code, out, _ = drive(*lines)
    assert code == 0
    assert "Cancelled. Nothing was changed." in out
    assert calls == []


@pytest.mark.parametrize("back", ["b", "B", " b "])
def test_b_at_a_menu_yes_no_question_goes_back(drive, calls, seed, records,
                                               email_on, tmp_path, back):
    seed("Alpha")
    email_on()
    records.add_failed_chapter("Alpha", "3", "mangadex.org", "HTTP 503")
    records.failures.add_undelivered("Alpha", "4", "/nowhere/a.pdf", "SMTP down")
    target = tmp_path / "backup.json"
    target.write_text("{}", encoding="utf-8")
    code, out, _ = drive("8", "3", back,          # remove the schedule
                         "d", "3", "2", back,     # download browsers
                         "e", str(target), back,  # overwrite the export file
                         "6", "1", back,          # retry failed downloads
                         "6", "2", back,          # clear failed records
                         "s", "3", back,          # send waiting chapters
                         "q")
    assert code == 0
    assert out.count("Cancelled. Nothing was changed.") == 6
    assert "Please enter Y or N" not in out
    # Only the listings the flows show before asking; nothing that writes.
    assert [(name, vars(args)) for name, args in calls] == [
        ("cmd_failed", parsed("failed", "list")),
        ("cmd_failed", parsed("failed", "list")),
        ("cmd_send", parsed("send", "--pending", "--list")),
    ]


def test_eof_inside_a_command_ends_the_session(drive, cfg_dir, seed):
    seed("Alpha")
    code, out, err = drive("2", "2", "q")  # `add -i` reads "q" as the title
    assert code == 1
    assert "error: input closed; stopped." in err
    assert "Traceback" not in out + err
    assert [m["title"] for m in Config(cfg_dir).get("manga")] == ["Alpha"]


def test_eof_at_a_check_question_saves_marked_state(drive, cfg_dir, seed,
                                                    monkeypatch):
    from memanga.scrapers.base import Chapter
    from memanga.state import State

    seed("Alpha")

    def _updates(manga, *a, **k):
        cli.state.add_notification("info", "Marked before the input ended")
        return [Chapter(number="1")]
    monkeypatch.setattr(cli, "check_for_updates", _updates)
    # Check for new chapters, all reading manga, ask for each chapter,
    # configured format; the input ends at the first download question.
    code, out, err = drive("5", "", "2", "")
    assert code == 1
    assert "Download Chapter 1?" in out
    assert err.endswith("error: input closed; stopped.\n")
    assert "Traceback" not in out + err
    assert [n["message"] for n in State(config_dir=cfg_dir).get_notifications()] == [
        "Marked before the input ended"]


def test_ctrl_c_inside_a_command_keeps_exit_130(drive, cfg_dir, seed):
    seed("Alpha")
    code, _, err = drive("2", "2", "^C")
    assert code == cli.EXIT_INTERRUPTED
    assert "Interrupted." in err


def test_nonzero_exit_code_is_shown_and_menu_continues(drive, monkeypatch):
    monkeypatch.setattr(cli, "cmd_status", lambda args: 1)
    code, out, _ = drive("9", "q")
    assert code == 0
    assert "Finished with exit code 1." in out


# ── Targets ────────────────────────────────────────────────────────────

def test_empty_library_returns_with_one_line(drive, calls):
    code, out, _ = drive("3", "4", "5", "p", "r", "q")
    assert code == 0
    assert out.count("No manga tracked. Add one first.") == 5
    assert calls == []


def test_mistyped_target_asks_again(drive, calls, seed):
    seed("Alpha", "Beta")
    _, _, err = drive("4", "nope", "beta", "q")
    assert "Not found" in err
    assert only(calls, "cmd_remove") == [parsed("remove", "#2")]


def test_title_with_markup_and_dash_is_literal_and_selectable(drive, calls,
                                                              seed):
    seed("Alpha", "[b]-Dash[/b]")
    _, out, _ = drive("4", "[b]-dash[/b]", "q")
    assert "[b]-Dash[/b]" in out
    assert only(calls, "cmd_remove") == [parsed("remove", "#2")]


# ── List and add ───────────────────────────────────────────────────────

def test_list_filters_by_status(drive, seed, monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "cmd_list", lambda args: seen.append(vars(args)))
    drive("1", "q")
    assert seen == [parsed("list")]  # empty library: no question
    seed("Alpha")
    _, out, _ = drive("1", "", "1", "Plan, on-hold plan", "1", "bogus",
                      "reading", "q")
    assert "Unknown status: bogus." in out
    assert seen[1:] == [
        parsed("list"),
        parsed("list", "--status=plan", "--status=on-hold"),
        parsed("list", "--status=reading"),
    ]


def test_add_has_no_default_and_keeps_guided_add(drive, calls):
    _, out, _ = drive("2", "", "2", "q")
    assert "Please select one of the available options" in out
    assert only(calls, "cmd_add") == [parsed("add", "--interactive")]


def test_search_passes_query_literally_and_reports_no_add(drive, calls):
    _, out, _ = drive("2", "1", "", "-x [y]", "nosuch.invalid", "MangaDex.org",
                      "2", "q")
    assert "Unknown source: nosuch.invalid." in out
    assert "No manga was added." in out
    assert "Nothing was changed" not in out
    assert only(calls, "cmd_search") == [parsed(
        "search", "--source=MangaDex.org", "--status=plan", "--", "-x [y]")]


def test_search_with_defaults_and_an_added_manga(drive, seed, monkeypatch):
    seed("Alpha")
    seen = []

    def adds_one(args):
        seen.append(vars(args))
        cli.config.set("manga", cli.config.get("manga", []) + [
            {"title": "Berserk", "source": "mangadex.org",
             "url": "https://mangadex.org/title/9/x"}])

    monkeypatch.setattr(cli, "cmd_search", adds_one)
    _, out, _ = drive("2", "1", "Berserk", "", "", "q")
    assert seen == [parsed("search", "--", "Berserk")]
    assert "No manga was added." not in out


# ── Edit ───────────────────────────────────────────────────────────────

def test_edit_summary_shows_current_settings(drive, calls, seed):
    seed(BACKED_UP, "Beta")
    _, out, _ = drive("3", "#1", "b", "3", "#2", "b", "q")
    assert "Status: reading    Download mode: auto" in out
    assert "Kindle: on (set for this manga)" in out
    assert "Source: mangadex.org    Backups: 1, used after 3 days" in out
    assert "Kindle: on (follows email.kindle_scope)" in out
    assert "Backups: none" in out


def test_edit_with_nothing_to_change_skips_the_command(drive, calls, seed):
    seed(BACKED_UP)
    for lines in (("1", "", ""), ("2", ""), ("3", ""), ("4", ""), ("5", "2", "")):
        _, out, _ = drive("3", "#1", *lines, "q")
        assert "Nothing to change." in out
    assert only(calls, "cmd_update") == []


def test_edit_title_and_url(drive, calls, seed):
    seed("Alpha")
    _, out, _ = drive("3", "alpha", "", "1", "not-a-url",
                      "https://example.org/a", "-Renamed", "q")
    assert "Please select one of the available options" in out
    assert "Enter an http(s) URL." in out
    assert only(calls, "cmd_update") == [parsed(
        "edit", "#1", "--url=https://example.org/a", "--title=-Renamed")]


def test_edit_groups_build_one_change_each(drive, calls, seed):
    seed(BACKED_UP)
    _, out, _ = drive("3", "#1", "2", "3", "q")
    assert "Only manga with status reading" in out
    assert "reading (current)" in out
    drive("3", "#1", "3", "2", "q")
    drive("3", "#1", "4", "1", "q")  # equal to the shown value: still sent
    drive("3", "#1", "5", "1", "ftp://x", "https://example.org/b", "-1",
          "4", "q")
    drive("3", "#1", "5", "2", "x", "0", "q")
    assert only(calls, "cmd_update") == [
        parsed("edit", "#1", "--status=on-hold"),
        parsed("edit", "#1", "--mode=manual"),
        parsed("edit", "#1", "--kindle"),
        parsed("edit", "#1", "--backup=https://example.org/b",
               "--fallback-days=4"),
        parsed("edit", "#1", "--fallback-days=0"),
    ]


def test_kindle_group_notes_email_delivery_off(drive, calls, seed):
    seed("Alpha")
    _, out, _ = drive("3", "#1", "4", "2", "q")
    assert "Email delivery is off" in out
    assert only(calls, "cmd_update") == [parsed("edit", "#1", "--no-kindle")]


def test_backup_rows_need_a_backup_and_removal_asks(drive, calls, seed):
    seed("Alpha")
    _, out, _ = drive("3", "#1", "5", "2", "b", "q")
    assert "Set backup URL" in out
    assert "Change the waiting days" not in out
    seed(BACKED_UP)
    _, out, _ = drive("3", "#1", "5", "3", "", "q")
    assert "Cancelled. Nothing was changed." in out
    assert only(calls, "cmd_update") == []
    drive("3", "#1", "5", "3", "y", "q")
    assert only(calls, "cmd_update") == [parsed("edit", "#1", "--no-backup")]


# ── Path and read marks ────────────────────────────────────────────────

def test_path_runs_path_only(drive, calls, seed):
    seed("Alpha")
    drive("p", "#1", "q")
    assert only(calls, "cmd_path") == [parsed("path", "#1")]


def test_read_and_unread_chapters(drive, calls, seed):
    seed("Alpha")
    _, out, _ = drive("r", "#1", "", "1", "12, 13 10.5", "q")
    assert "Read marks are the per-chapter marks" in out
    assert "linked to a tracker" not in out
    _, out, _ = drive("r", "#1", "2", "", "-1", "all", "", "all", "y", "q")
    assert "Chapter labels cannot start with '-'." in out
    assert "Mark every read chapter of Alpha unread?" in out
    assert only(calls, "cmd_read") == [
        parsed("read", "#1", "12", "13", "10.5"),
        parsed("unread", "#1", "--all"),
    ]


def test_tracker_line_only_when_linked_and_marking_read(drive, calls, seed):
    linked = {"title": "Alpha", "source": "mangadex.org",
              "url": "https://mangadex.org/title/0/x",
              "trackers": {"anilist": {"id": 30013}}}
    seed(linked)
    _, out, _ = drive("r", "#1", "1", "all", "y", "q")
    assert "linked to a tracker" in out
    assert "sent now unless trackers.auto_sync is off" in out
    _, out, _ = drive("r", "#1", "2", "5", "q")
    assert "linked to a tracker" not in out
    assert only(calls, "cmd_read") == [parsed("read", "#1", "--all"),
                                       parsed("unread", "#1", "5")]


def test_unknown_chapter_is_the_handlers_rejection(drive, seed):
    seed("Alpha")
    code, out, err = drive("r", "#1", "1", "5", "q")
    assert code == 0
    assert "Unknown chapter" in err and "Nothing was changed." in err
    assert "Finished with exit code 1." in out


# ── Check ──────────────────────────────────────────────────────────────

def test_enter_through_check_only_previews(drive, calls, seed):
    seed("Alpha")
    drive("5", "", "", "q")
    assert only(calls, "cmd_check") == [parsed("check", "--dry-run")]


def test_check_rejects_bad_chapter_and_format(drive, calls, seed):
    seed("Alpha", "Beta")
    _, out, _ = drive("5", "beta", "3",
                      "abc", "-1", "nan", "inf", "all", "", "n", "12", "",
                      "xyz", "CBZ", "q")
    assert "expected a number" in out
    assert out.count("must be 0 or more") == 3
    assert "Download every chapter of Beta?" in out
    assert only(calls, "cmd_check") == [parsed(
        "check", "--title=#2", "--download", "--from=12", "--safe",
        "--format=cbz")]


def test_check_all_chapters_after_confirming(drive, calls, seed):
    seed("Alpha")
    drive("5", "#1", "2", "all", "", "y", "", "q")
    assert only(calls, "cmd_check") == [parsed(
        "check", "--title=#1", "--all", "--safe")]


def test_whole_library_download_never_gets_a_start_chapter(drive, calls, seed):
    seed("Alpha")
    _, out, _ = drive("5", "", "3", "", "q")
    assert "Start from chapter" not in out and "Stop at chapter" not in out
    assert only(calls, "cmd_check") == [parsed("check", "--download")]


def test_check_stop_alone_caps_new_chapters(drive, calls, seed):
    seed("Alpha")
    drive("5", "#1", "3", "", "7", "", "q")
    assert only(calls, "cmd_check") == [parsed(
        "check", "--title=#1", "--download", "--to=7")]


def test_bounded_preview_asks_no_confirm_or_format(drive, calls, seed):
    seed("Alpha")
    _, out, _ = drive("5", "#1", "", "3", "5", "5", "#1", "", "all", "", "q")
    assert "Download every chapter" not in out and "Format:" not in out
    assert only(calls, "cmd_check") == [
        parsed("check", "--title=#1", "--dry-run", "--from=3", "--to=5"),
        parsed("check", "--title=#1", "--dry-run", "--all"),
    ]


def test_check_stop_must_be_a_number_not_below_start(drive, calls, seed):
    seed("Alpha")
    _, out, _ = drive("5", "#1", "2", "10", "abc", "-1", "nan", "inf", "5",
                      "12", "", "q")
    assert "expected a number" in out
    assert out.count("must be 0 or more") == 3
    assert ("Stop chapter 5 is below start chapter 10; the range must run "
            "from low to high.") in out
    assert only(calls, "cmd_check") == [parsed(
        "check", "--title=#1", "--from=10", "--to=12", "--safe")]


def test_every_chapter_confirm_names_the_stop(drive, calls, seed):
    seed("Alpha")
    _, out, _ = drive("5", "#1", "3", "all", "20", "", "0", "20", "y", "",
                      "q")
    assert out.count("Download every chapter of Alpha up to 20?") == 2
    assert only(calls, "cmd_check") == [parsed(
        "check", "--title=#1", "--download", "--from=0", "--to=20", "--safe")]


def test_check_download_shows_email_note_only_when_set_up(drive, calls, seed,
                                                          email_on):
    seed("Alpha")
    _, out, _ = drive("5", "#1", "3", "", "", "", "q")
    assert "tries to email" not in out
    email_on(delete_after_send=True)
    _, out, _ = drive("5", "#1", "3", "", "", "", "5", "#1", "", "", "",
                      "q")
    assert out.count("Email delivery is set up: MeManga tries to email each "
                     "saved chapter to the Kindle address") == 1  # not for the preview
    assert "password are checked only then" in out
    assert "A failed send waits under Send to Kindle." in out
    assert "The file is deleted after a successful send" in out
    assert "delivered" not in out


# ── Other flows ────────────────────────────────────────────────────────

# ── Failed downloads ───────────────────────────────────────────────────

def test_failed_without_records_asks_nothing(drive, calls):
    _, out, _ = drive("6", "q")
    assert only(calls, "cmd_failed") == [parsed("failed", "list")]
    assert "Retry" not in out and "Clear" not in out


def test_failed_one_manga_needs_an_explicit_yes(drive, calls, seed, records):
    seed("Alpha")
    records.add_failed_chapter("Alpha", "3", "mangadex.org", "HTTP 503")
    _, out, _ = drive("6", "", "1", "", "q")
    assert "Manga (#N" not in out  # one title: no scope question
    assert "Please select one of the available options" in out
    assert "Retrying contacts the sources." in out
    assert "Retry 1 chapter of Alpha?" in out
    assert "Cancelled. Nothing was changed." in out
    _, out, _ = drive("6", "2", "", "q")
    assert ("Clearing only removes these records. No file is deleted and "
            "nothing is downloaded; history and read marks are kept.") in out
    assert "Clear 1 record of Alpha?" in out
    drive("6", "1", "y", "6", "2", "y", "q")
    assert only(calls, "cmd_failed")[-4:] == [
        parsed("failed", "list"), parsed("failed", "retry", "--title=#1"),
        parsed("failed", "list"), parsed("failed", "clear", "--title=#1"),
    ]


def test_failed_scope_over_several_manga(drive, calls, seed, records):
    seed("Alpha", "Beta", "Gamma")
    records.add_failed_chapter("Alpha", "3", "mangadex.org", "HTTP 503")
    records.add_failed_chapter("Beta", "1", "mangadex.org", "timeout")
    records.add_partial_chapter("Beta", "2", source="mangadex.org")
    _, out, err = drive("6", "Delta", "#3", "", "2", "y",
                        "6", "beta", "1", "y", "q")
    assert "Not found" in err
    assert "No failed or partial chapters recorded for Gamma." in out
    assert "Clear all 3 records of 2 manga?" in out
    assert "Retry 2 chapters of Beta?" in out
    assert [args for args in only(calls, "cmd_failed")
            if args["failed_action"] != "list"] == [
        parsed("failed", "clear"), parsed("failed", "retry", "--title=#2")]


def test_untracked_records_can_only_be_cleared(drive, calls, seed, records):
    seed("Alpha")
    records.add_failed_chapter("-Gone", "1", "mangadex.org", "HTTP 404")
    _, out, _ = drive("6", "1", "2", "y", "q")
    assert "-Gone is no longer in the library; its records can only be cleared." in out
    assert "Retry: download" not in out
    assert only(calls, "cmd_failed")[-1] == parsed(
        "failed", "clear", "--title=-Gone")
    records.add_failed_chapter("Alpha", "3", "mangadex.org", "HTTP 503")
    records.add_failed_chapter("Alpha", "4", "mangadex.org", "HTTP 503")
    _, out, _ = drive("6", "", "1", "y", "q")
    # Mixed scope: the question counts only the records `failed retry`
    # will retry; the untracked one is named as kept.
    assert ("Not retried, kept on the list: 1 chapter of manga no longer in "
            "the library.") in out
    assert "Retry 2 chapters of 1 manga?" in out
    assert only(calls, "cmd_failed")[-1] == parsed("failed", "retry")


# ── Send to Kindle ─────────────────────────────────────────────────────

def test_send_with_email_off_offers_only_list_and_forget(drive, calls, seed,
                                                         records):
    seed("Alpha")
    _, out, _ = drive("s", "3", "b", "s", "", "s", "2", "q")
    assert "Email delivery is off: the delivery mode is local." in out
    assert "Sending is unavailable." in out
    assert "Send waiting chapters" not in out
    assert "Please select one of the available options" in out
    assert out.count("No chapters are waiting to be sent.") >= 2
    assert only(calls, "cmd_send") == [parsed("send", "--pending", "--list")]
    records.failures.add_undelivered("Alpha", "3", "/nowhere/a.pdf", "SMTP down")
    records.save()
    _, out, _ = drive("s", "2", "", "s", "2", "y", "q")
    assert "Waiting to be sent: 1 chapter of 1 manga." in out
    assert "Nothing is sent and no file is deleted." in out
    assert "Forget 1 waiting chapter of Alpha?" in out
    assert [a for a in only(calls, "cmd_send") if not a["list"]] == [
        parsed("send", "--pending", "--clear", "#1")]


@pytest.mark.parametrize("delete_after_send", [False, True])
def test_send_waiting_states_effects_and_needs_yes(drive, calls, seed, records,
                                                   email_on, delete_after_send):
    seed("Alpha")
    email_on(delete_after_send)
    records.failures.add_undelivered("Alpha", "3", "/nowhere/a.pdf", "SMTP down")
    records.failures.add_undelivered("-Gone", "1", "/nowhere/b.pdf", "SMTP down")
    records.save()
    _, out, _ = drive("s", "3", "", "", "s", "3", "-gone", "y", "q")
    assert "Email delivery is set up, to ***@kindle.invalid." in out
    assert "reader@" not in out
    assert "MeManga tries to email each listed chapter to ***@kindle.invalid." in out
    assert ("Chapters that fail, or whose manga does not take part in Kindle "
            "delivery, stay on the list.") in out
    assert "Send 2 waiting chapters to Kindle now?" in out
    assert "Cancelled. Nothing was changed." in out
    assert ("The file is deleted after a successful send" in out) is delete_after_send
    assert [a for a in only(calls, "cmd_send") if not a["list"]] == [
        parsed("send", "--pending", "--", "-Gone")]


def test_send_downloaded_chapters(drive, calls, seed, email_on):
    seed("Alpha", {"title": "Beta", "source": "mangadex.org",
                   "url": "https://mangadex.org/title/1/x",
                   "send_to_kindle": False})
    email_on()
    _, out, _ = drive("s", "4", "#2", "s", "4", "#1", "", "-1", "12, 13", "",
                      "s", "4", "#1", "12", "2", "", "s", "4", "#1", "12",
                      "2", "y", "q")
    assert ("Kindle delivery is off for Beta. Turn it on under Edit manga, "
            "Kindle delivery.") in out
    assert "Chapter labels cannot start with '-'." in out
    assert "even if it was sent before. A failed send goes to the waiting list." in out
    assert "For several chapters the command asks once more." in out
    assert "Cancelled. Nothing was changed." in out
    assert only(calls, "cmd_send") == [
        parsed("send", "#1", "12", "13", "--dry-run"),
        parsed("send", "#1", "12"),
    ]


def test_edit_summary_marks_kindle_inactive_without_email(drive, calls, seed,
                                                          email_on):
    seed("Alpha")
    _, out, _ = drive("3", "#1", "b", "q")
    assert ("Kindle: on (follows email.kindle_scope); inactive, email "
            "delivery is off") in out
    email_on()
    _, out, _ = drive("3", "#1", "b", "q")
    assert "Kindle: on (follows email.kindle_scope)\n" in out


# ── Settings, diagnostics, sources, trackers ───────────────────────────

def test_enter_through_setup_menus_only_reads(drive, calls):
    drive("7", "", "d", "", "o", "", "", "t", "q")
    assert [(name, vars(args)) for name, args in calls] == [
        ("cmd_config", parsed("config", "show")),
        ("cmd_doctor", parsed("doctor")),
        ("cmd_sources", parsed("sources")),
        ("cmd_tracker", parsed("tracker", "status")),
    ]


def test_settings_without_email_offers_no_tests(drive, calls):
    _, out, _ = drive("7", "3", "b", "7", "2", "q")
    assert "Email delivery is off: the delivery mode is local." in out
    assert ("Email tests are not offered until email delivery is set up "
            "(option 2).") in out
    assert "Test the email login" not in out
    assert "Please select one of the available options" in out
    assert ("Enter keeps a value that is shown. Settings are saved at the end, "
            "also when nothing changed.") in out
    assert "without saving, except a new app password: it is stored at once" in out
    assert only(calls, "cmd_config") == [parsed("config")]


def test_email_tests_state_effects_and_need_yes(drive, calls, email_on):
    email_on()
    _, out, _ = drive("7", "3", "", "7", "4", "", "7", "3", "y",
                      "7", "4", "y", "q")
    assert "Email delivery is set up, to ***@kindle.invalid." in out
    assert "reader@" not in out
    assert ("The login test connects to 127.0.0.1:1 and signs in with the "
            "sender address and the app password. No message is sent.") in out
    assert "Log in to 127.0.0.1:1 now?" in out
    assert ("MeManga tries to email a small test PDF to ***@kindle.invalid "
            "through 127.0.0.1:1.") in out
    assert "does not prove it reached the Kindle" in out
    assert out.count("Cancelled. Nothing was changed.") == 2
    assert only(calls, "cmd_config") == [
        parsed("config", "email", "--test"),
        parsed("config", "email", "--send-test"),
    ]


def test_diagnostics_and_setup_flags(drive, calls, monkeypatch):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", "/opt/[pw]")
    _, out, _ = drive("d", "2", "d", "3", "", "1", "d", "3", "2", "",
                      "d", "3", "2", "y", "q")
    assert "test folders with a temporary empty file" in out
    assert "no site is contacted" in out
    assert "installs no system packages" in out
    assert "(several hundred MB) to /opt/[pw]." in out
    assert "This can take up to 30 minutes." in out
    assert "Cancelled. Nothing was changed." in out
    assert only(calls, "cmd_doctor") == [parsed("doctor", "--launch-browsers")]
    setups = only(calls, "cmd_setup")
    assert setups == [parsed("setup", "--no-install-browsers"),
                      parsed("setup", "--install-browsers")]
    assert [s["install_browsers"] for s in setups] == [False, True]
    assert all(not d["smtp"] for d in only(calls, "cmd_doctor"))


def test_sources_query_and_filters(drive, calls):
    _, out, _ = drive("o", "-x", "a b", "manga", "2", "o", "", "4",
                      "o", "dex", "3", "q")
    assert out.count("Enter part of a domain, such as mangadex.") == 2
    sources = only(calls, "cmd_sources")
    assert sources == [
        parsed("sources", "--search=included", "manga"),
        parsed("sources", "--health=warning", "--health=error"),
        parsed("sources", "--search=not-searched", "dex"),
    ]
    assert sources[1]["health"] == ["warning", "error"]


def test_trackers_preview_only_with_a_saved_connection(drive, calls, records):
    _, out, _ = drive("t", "q")
    assert ("No tracker is connected. Connect one on the command line; see "
            "'memanga tracker --help'.") in out
    assert "Preview a sync" not in out
    assert only(calls, "cmd_tracker") == [parsed("tracker", "status")]
    records.trackers.connect_account("anilist", 424242, "reader")
    _, out, _ = drive("t", "", "t", "2", "q")
    assert "with the saved sign-in. It sends no progress" in out
    assert "record that a sign-in has expired or a tracker asked to wait" in out
    assert "To send progress, run 'memanga tracker sync'" in out
    assert only(calls, "cmd_tracker")[1:] == [
        parsed("tracker", "status"), parsed("tracker", "sync", "--dry-run")]


# ── Questions show data as typed ───────────────────────────────────────

LITERAL_TITLE = "Love♥ ★ 🔥 :x: [b]x[/b]"


def test_question_keeps_codes_and_brackets_as_data():
    question = cli._question(f"Remove [cyan]{cli._esc(LITERAL_TITLE)}[/cyan]?")
    assert question.plain == f"Remove {LITERAL_TITLE}?"
    assert str(question.style) == "prompt"


def test_menu_and_command_questions_show_the_title_as_typed(drive, seed):
    seed(LITERAL_TITLE)
    _, out, _ = drive("r", "#1", "1", "all", "", "b", "4", "#1", "n", "q")
    # A menu question, then the remove command's own question.
    assert f"Mark every downloaded chapter of {LITERAL_TITLE} read?" in out
    assert f"Remove {LITERAL_TITLE}?" in out


def test_tracker_questions_pass_data_literally(monkeypatch):
    from memanga import cli_trackers
    seen = []
    monkeypatch.setattr(cli_trackers.Confirm, "ask",
                        lambda question, **k: seen.append(question) or False)
    monkeypatch.setattr(cli_trackers.Prompt, "ask",
                        lambda question, **k: seen.append(question) or "")
    cli_trackers._confirm(f"Link {LITERAL_TITLE}?")
    cli_trackers._ask(f"Source for {LITERAL_TITLE}")
    assert [q.plain for q in seen] == [f"Link {LITERAL_TITLE}?",
                                       f"Source for {LITERAL_TITLE}"]


def test_schedule_defaults_to_status_and_remove_asks(drive, calls):
    drive("8", "", "q")
    assert only(calls, "cmd_cron") == [parsed("cron", "status")]
    calls.clear()
    _, out, _ = drive("8", "3", "", "q")
    assert "Cancelled. Nothing was changed." in out
    assert only(calls, "cmd_cron") == []
    drive("8", "3", "y", "q")
    assert only(calls, "cmd_cron") == [parsed("cron", "remove")]


def test_export_asks_before_overwriting(drive, calls, tmp_path):
    target = tmp_path / "backup.json"
    target.write_text("{}", encoding="utf-8")
    drive("e", str(target), "", "b", "q")
    assert only(calls, "cmd_export") == []
    drive("e", "-", str(target), "y", "q")
    assert only(calls, "cmd_export") == [parsed("export", str(target))]


def test_import_defaults_to_preview_and_never_passes_yes(drive, calls,
                                                         tmp_path):
    backup = tmp_path / "backup.json"
    backup.write_text("{}", encoding="utf-8")
    drive("i", str(tmp_path / "missing.json"), str(backup), "", "q")
    drive("i", str(backup), "3", "q")
    assert only(calls, "cmd_import") == [
        parsed("import", "--dry-run", str(backup)),
        parsed("import", "--replace", str(backup)),
    ]
    assert not any(args["yes"] for args in only(calls, "cmd_import"))


def test_declining_replace_import_writes_nothing(drive, run_export, seed,
                                                 cfg_dir, tmp_path):
    backup = tmp_path / "backup.json"
    seed("From Backup")
    run_export(backup)
    seed("Kept")
    _, out, _ = drive("i", str(backup), "3", "", "q")
    assert "Import cancelled; nothing was changed." in out
    assert [m["title"] for m in Config(cfg_dir).get("manga")] == ["Kept"]


@pytest.fixture
def run_export(monkeypatch, cfg_dir):
    def _export(path):
        monkeypatch.setattr(sys, "argv", ["memanga", "--config-dir",
                                          str(cfg_dir), "export", str(path)])
        cli.main()
        assert json.loads(path.read_text(encoding="utf-8"))["manga"]
    return _export
