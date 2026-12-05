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
            "cmd_config", "cmd_cron", "cmd_status", "cmd_export", "cmd_import")


@pytest.fixture
def cfg_dir(isolated_home):
    return isolated_home / ".config" / "memanga"


@pytest.fixture
def seed(cfg_dir):
    def _seed(*titles):
        config = Config(cfg_dir)
        config.set("manga", [
            {"title": t, "source": "mangadex.org",
             "url": f"https://mangadex.org/title/{i}/x", "status": "reading"}
            for i, t in enumerate(titles)
        ])
        config.save()
    return _seed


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
    assert "Kindle" not in out and "automation" not in out
    assert out.isascii()
    for label in ("List manga", "Check for new chapters", "Import library",
                  "Help", "Quit"):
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


def test_eof_inside_a_command_ends_the_session(drive, cfg_dir, seed):
    seed("Alpha")
    code, out, err = drive("2", "q")  # `add -i` reads "q" as the title
    assert code == 1
    assert "error: input closed; stopped." in err
    assert "Traceback" not in out + err
    assert [m["title"] for m in Config(cfg_dir).get("manga")] == ["Alpha"]


def test_ctrl_c_inside_a_command_keeps_exit_130(drive, cfg_dir, seed):
    seed("Alpha")
    code, _, err = drive("2", "^C")
    assert code == cli.EXIT_INTERRUPTED
    assert "Interrupted." in err


def test_nonzero_exit_code_is_shown_and_menu_continues(drive, monkeypatch):
    monkeypatch.setattr(cli, "cmd_status", lambda args: 1)
    code, out, _ = drive("9", "q")
    assert code == 0
    assert "Finished with exit code 1." in out


# ── Targets ────────────────────────────────────────────────────────────

def test_empty_library_returns_with_one_line(drive, calls):
    code, out, _ = drive("3", "4", "5", "q")
    assert code == 0
    assert out.count("No manga tracked. Add one first.") == 3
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


# ── Check ──────────────────────────────────────────────────────────────

def test_enter_through_check_only_previews(drive, calls, seed):
    seed("Alpha")
    drive("5", "", "", "q")
    assert only(calls, "cmd_check") == [parsed("check", "--dry-run")]


def test_check_rejects_bad_chapter_and_format(drive, calls, seed):
    seed("Alpha", "Beta")
    _, out, _ = drive("5", "beta", "3",
                      "abc", "-1", "nan", "inf", "all", "n", "12",
                      "xyz", "CBZ", "q")
    assert "expected a number" in out
    assert out.count("must be 0 or more") == 3
    assert "Download every chapter of Beta?" in out
    assert only(calls, "cmd_check") == [parsed(
        "check", "--title=#2", "--download", "--from=12", "--safe",
        "--format=cbz")]


def test_check_all_chapters_after_confirming(drive, calls, seed):
    seed("Alpha")
    drive("5", "#1", "2", "all", "y", "", "q")
    assert only(calls, "cmd_check") == [parsed(
        "check", "--title=#1", "--all", "--safe")]


def test_whole_library_download_never_gets_a_start_chapter(drive, calls, seed):
    seed("Alpha")
    _, out, _ = drive("5", "", "3", "", "q")
    assert "Start from chapter" not in out
    assert only(calls, "cmd_check") == [parsed("check", "--download")]


# ── Other flows ────────────────────────────────────────────────────────

def test_edit_with_nothing_to_change_skips_the_command(drive, calls, seed):
    seed("Alpha")
    _, out, _ = drive("3", "#1", "", "", "", "q")
    assert "Nothing to change." in out
    assert only(calls, "cmd_update") == []


def test_edit_passes_only_answered_fields(drive, calls, seed):
    seed("Alpha")
    drive("3", "alpha", "https://example.org/a", "", "-Renamed", "q")
    assert only(calls, "cmd_update") == [parsed(
        "edit", "#1", "--url=https://example.org/a", "--title=-Renamed")]


def test_failed_asks_to_retry_only_when_records_exist(drive, calls,
                                                      monkeypatch):
    _, out, _ = drive("6", "q")
    assert only(calls, "cmd_failed") == [parsed("failed", "list")]
    assert "Retry all now?" not in out

    calls.clear()
    monkeypatch.setattr(cli, "_collect_retryable",
                        lambda title=None: ({}, {}, {"Alpha": {"3": {}}}))
    drive("6", "", "q")
    assert only(calls, "cmd_failed") == [parsed("failed", "list")]
    drive("6", "y", "q")
    assert only(calls, "cmd_failed")[-1] == parsed("failed", "retry")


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
