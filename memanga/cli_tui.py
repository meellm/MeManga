"""The interactive menu: `memanga` on a terminal, or `memanga tui`.

A numbered line menu over the command handlers in :mod:`memanga.cli`.
Every action runs a `memanga` command, built with the real parser, so
the handlers see the same defaults as on the command line and the menu
adds no behavior of its own.

Cancelling:

- At the main menu, Ctrl-D quits (exit 0); Ctrl-C ends the program as
  any command does (exit 130).
- At a question the menu asks before a command runs, ``b``, Ctrl-D or
  Ctrl-C go back to the main menu. Nothing has run yet, so nothing was
  changed.
- At a question a command asks while it runs, Ctrl-C ends the program
  as on the command line. Ctrl-D ends the session with exit 1: the
  command may have changed settings in memory that must not be saved by
  a later action.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Callable, List, NamedTuple, Optional, Sequence, Tuple

from rich.markup import escape
from rich.prompt import Confirm, Prompt

from . import cli
from .config import OUTPUT_FORMATS

TAGLINE = "Track manga and download new chapters."

_NOTHING_CHANGED = "Cancelled. Nothing was changed."
_MAYBE_CHANGED = "Cancelled."


class _Back(Exception):
    """``b``, or Ctrl-D/Ctrl-C, at a question the menu asks."""


class _Stop(Exception):
    """End the current action; its reason is already printed."""


class _InputClosed(Exception):
    """Ctrl-D (end of input) inside a running command."""


class _Flow:
    """One menu action: runs its commands and remembers whether any of
    them may have changed the library or settings."""

    def __init__(self):
        self.may_have_changed = False

    def run(self, *argv: str):
        """Run ``memanga ARGV`` through its handler; return its exit code."""
        try:
            args = cli.build_parser().parse_args(list(argv))
        except SystemExit:
            # Input is validated before this point, so this is a menu bug.
            cli.err_console.print("Internal error: could not build the command.")
            raise _Stop from None
        # Set before the call: a command stopped part way may have written.
        if cli._needs_config_lock(args):
            self.may_have_changed = True
        try:
            code = args.func(args)
        except EOFError:
            raise _InputClosed from None
        if code:
            cli.console.print(f"[dim]Finished with exit code {code}.[/dim]")
        return code


# ---------------------------------------------------------------------------
# Questions the menu asks
# ---------------------------------------------------------------------------

def _ask(prompt: str, **kwargs) -> str:
    """A Rich prompt where Ctrl-D and Ctrl-C mean back."""
    try:
        return Prompt.ask(prompt, console=cli.console, **kwargs)
    except (EOFError, KeyboardInterrupt):
        cli.console.print()
        raise _Back from None


def _ask_text(prompt: str) -> str:
    """Free text, stripped; ``b`` (any case) goes back."""
    value = _ask(prompt).strip()
    if value.lower() == "b":
        raise _Back
    return value


def _confirm(prompt: str) -> bool:
    """A yes/no question that defaults to No."""
    try:
        return Confirm.ask(prompt, console=cli.console, default=False)
    except (EOFError, KeyboardInterrupt):
        cli.console.print()
        raise _Back from None


def _ask_choice(prompt: str, keys: Sequence[str], default: str) -> str:
    """One of ``keys`` (any case) or ``b``; Enter gives ``default``.

    Checked here rather than with Rich's ``case_sensitive``, which needs
    a newer Rich than the package requires.
    """
    while True:
        answer = _ask(prompt, default=default,
                      show_default=bool(default)).strip().lower()
        if answer == "b":
            raise _Back
        if answer == default or answer in keys:
            return answer
        cli.console.print("[prompt.invalid]Please select one of the available options")


def _choose(options: Sequence[Tuple[str, str]]) -> str:
    """Print numbered options; return the chosen key. The first option
    is the default; ``b`` goes back."""
    for key, label in options:
        cli.console.print(f"  [cyan]{key}[/cyan]  {label}")
    cli.console.print("  [cyan]b[/cyan]  Back")
    keys = [key for key, _ in options]
    return _ask_choice("Select", keys, keys[0])


def _pick_manga(flow: _Flow, prompt: str, allow_all: bool = False):
    """Show the list and ask for one manga.

    Returns ``("#N", title)``, or ``(None, None)`` when ``allow_all``
    and the answer was blank. A title that matches nothing or several
    manga asks again.
    """
    manga_list = cli.config.get("manga", [])
    if not manga_list:
        cli.console.print("No manga tracked. Add one first.")
        raise _Stop
    flow.run("list")
    while True:
        target = _ask_text(prompt)
        if not target:
            if allow_all:
                return None, None
            continue
        found, index, candidates = cli._find_manga(target, manga_list)
        if found is None:
            cli._target_error(target, candidates)
            continue
        return f"#{index + 1}", found["title"]


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

def _list(flow: _Flow) -> None:
    flow.run("list")


def _add(flow: _Flow) -> None:
    flow.run("add", "--interactive")


def _edit(flow: _Flow) -> None:
    target, _ = _pick_manga(flow, "Manga (#N or title, b to go back)")
    url = _ask_text("New primary URL (Enter to keep, b to go back)")
    backup = _ask_text("New backup URL (Enter to keep, b to go back)")
    title = _ask_text("New title (Enter to keep, b to go back)")
    if not (url or backup or title):
        cli.console.print("Nothing to change.")
        return
    argv = ["edit", target]
    for flag, value in (("--url", url), ("--backup", backup), ("--title", title)):
        if value:
            argv.append(f"{flag}={value}")
    flow.run(*argv)


def _remove(flow: _Flow) -> None:
    target, _ = _pick_manga(flow, "Manga (#N or title, b to go back)")
    # The handler asks to confirm, then about history and files.
    flow.run("remove", target)


def _ask_start_chapter(title: str) -> Optional[str]:
    """``None`` for new chapters only, ``"all"``, or a validated number."""
    while True:
        answer = _ask_text(
            "Start from chapter (Enter for new chapters only, \"all\" for "
            "every chapter, or a number; b to go back)")
        if not answer:
            return None
        if answer.lower() == "all":
            value = 0.0
            answer = "all"
        else:
            try:
                value = cli._chapter_bound_arg(answer)
            except argparse.ArgumentTypeError as e:
                cli.console.print(f"[prompt.invalid]{escape(str(e))}")
                continue
        if value == 0 and not _confirm(
                f"Download every chapter of [cyan]{escape(title)}[/cyan]?"):
            continue
        return answer


def _ask_format() -> Optional[str]:
    """``None`` for the configured format, else one of OUTPUT_FORMATS."""
    configured = cli.config.output_format
    choice = _ask_choice(
        f"Format: {', '.join(OUTPUT_FORMATS)} "
        f"(Enter for {escape(str(configured))}, b to go back)",
        OUTPUT_FORMATS, "")
    return choice or None


def _check(flow: _Flow) -> None:
    target, title = _pick_manga(
        flow, "Manga (#N or title, Enter for all reading manga, b to go back)",
        allow_all=True)
    mode = _choose([
        ("1", "Preview: list new chapters, download nothing"),
        ("2", "Download, ask for each chapter"),
        ("3", "Download all new chapters"),
    ])
    argv = ["check"]
    if target:
        argv.append(f"--title={target}")
    if mode == "1":
        argv.append("--dry-run")
    else:
        if mode == "3":
            argv.append("--download")
        # Starting from a chapter for the whole library stays on the
        # command line (`memanga check --all` or `--from`).
        start = _ask_start_chapter(title) if target else None
        if start == "all":
            argv += ["--all", "--safe"]
        elif start is not None:
            argv += [f"--from={start}", "--safe"]
        fmt = _ask_format()
        if fmt:
            argv.append(f"--format={fmt}")
    flow.run(*argv)


def _failed(flow: _Flow) -> None:
    flow.run("failed", "list")
    _, _, retryable = cli._collect_retryable()
    if retryable and _confirm("Retry all now?"):
        flow.run("failed", "retry")


def _settings(flow: _Flow) -> None:
    flow.run("config")


def _schedule(flow: _Flow) -> None:
    choice = _choose([
        ("1", "Show status"),
        ("2", "Install or change"),
        ("3", "Remove"),
    ])
    if choice == "3":
        # `cron remove` itself does not ask.
        if not _confirm("Remove the scheduled check?"):
            raise _Back
    flow.run("cron", {"1": "status", "2": "install", "3": "remove"}[choice])


def _status(flow: _Flow) -> None:
    flow.run("status")


def _file_name_ok(name: str) -> bool:
    if name == "-":
        cli.console.print(
            "[prompt.invalid]Enter a file name. '-' (standard input or "
            "output) works only on the command line.")
        return False
    return True


def _file_arg(name: str) -> List[str]:
    """FILE as the last arguments; ``--`` keeps a name such as ``-x.json``
    from being read as an option."""
    return ["--", name] if name.startswith("-") else [name]


def _export(flow: _Flow) -> None:
    while True:
        name = _ask_text(
            f"File (Enter for {cli.DEFAULT_EXPORT_FILE}, b to go back)"
        ) or cli.DEFAULT_EXPORT_FILE
        if not _file_name_ok(name):
            continue
        # `export` overwrites without asking.
        if Path(name).exists() and not _confirm(f"Overwrite {escape(name)}?"):
            continue
        break
    flow.run("export", *_file_arg(name))


def _import(flow: _Flow) -> None:
    while True:
        name = _ask_text("File (b to go back)")
        if not name or not _file_name_ok(name):
            continue
        if not Path(name).is_file():
            cli.console.print(f"[prompt.invalid]No such file: {escape(name)}")
            continue
        break
    choice = _choose([
        ("1", "Preview: show what would change"),
        ("2", "Merge into the library"),
        ("3", "Replace the whole library"),
    ])
    # Never --yes: `import --replace` asks itself, defaulting to No.
    flags = {"1": ["--dry-run"], "2": [], "3": ["--replace"]}[choice]
    flow.run("import", *flags, *_file_arg(name))


def _help(flow: _Flow) -> None:
    lines = [
        "[bold]Help[/bold]",
        "Each entry runs a memanga command; 'memanga --help' lists every "
        "command and option.",
        "Not in this menu: search, read and unread, send, failed clear, "
        "tracker, sources, doctor, setup, path and open, watch, and edit "
        "options other than URLs and title. Run them as commands, for "
        "example 'memanga search TITLE'.",
    ]
    if os.environ.get("MEMANGA_CLI_ONLY"):
        lines.append("This menu does not show chapters; open the "
                     "downloaded files with a reader of your choice.")
    else:
        lines.append("This menu does not show chapters. Read them in the "
                     "desktop app ('memanga --gui') or open the downloaded "
                     "files.")
    lines += [
        "While this menu is open, scheduled checks, the desktop app and "
        "commands that change the library cannot start. Read-only "
        "commands such as 'memanga list' still work.",
        "At a question, b goes back. At the main menu, q or Ctrl-D quits.",
    ]
    for line in lines:
        cli.console.print(line)


# ---------------------------------------------------------------------------
# Menu
# ---------------------------------------------------------------------------

class _Entry(NamedTuple):
    key: str
    group: Optional[str]  # None: on the closing line
    label: str
    action: Optional[Callable[[_Flow], None]]  # None: quit


ENTRIES: List[_Entry] = [
    _Entry("1", "Library", "List manga", _list),
    _Entry("2", "Library", "Add manga", _add),
    _Entry("3", "Library", "Edit manga", _edit),
    _Entry("4", "Library", "Remove manga", _remove),
    _Entry("5", "Chapters", "Check for new chapters", _check),
    _Entry("6", "Chapters", "Failed downloads", _failed),
    _Entry("7", "Setup", "Settings", _settings),
    _Entry("8", "Setup", "Schedule", _schedule),
    _Entry("9", "Setup", "Status", _status),
    _Entry("e", "Backup", "Export library", _export),
    _Entry("i", "Backup", "Import library", _import),
    _Entry("?", None, "Help", _help),
    _Entry("q", None, "Quit", None),
]
_BY_KEY = {entry.key: entry for entry in ENTRIES}


def _print_menu() -> None:
    group = None
    for entry in ENTRIES:
        if entry.group is None:
            continue
        if entry.group != group:
            group = entry.group
            cli.console.print(f"[bold]{group}[/bold]")
        cli.console.print(f"  [cyan]{entry.key}[/cyan]  {entry.label}")
    closing = "        ".join(f"[cyan]{escape(e.key)}[/cyan]  {e.label}"
                               for e in ENTRIES if e.group is None)
    cli.console.print()
    cli.console.print(f"  {closing}")


def run() -> int:
    """The menu loop; returns the session's exit code."""
    console = cli.console
    console.print(f"[bold]MeManga {escape(cli.__version__)}[/bold]")
    console.print(TAGLINE)
    console.print()
    _print_menu()
    while True:
        try:
            raw = cli.console.input("Select: ")
        except EOFError:
            cli.console.print()
            return cli.EXIT_OK
        key = raw.strip().lower()
        if not key:
            _print_menu()
            continue
        entry = _BY_KEY.get(key)
        if entry is None:
            cli.console.print(
                f"Unknown choice: {escape(raw.strip())}. "
                "Enter a number or letter from the menu.")
            continue
        if entry.action is None:
            return cli.EXIT_OK
        cli.console.print()
        flow = _Flow()
        try:
            entry.action(flow)
        except _Back:
            cli.console.print(_MAYBE_CHANGED if flow.may_have_changed
                              else _NOTHING_CHANGED)
        except _Stop:
            pass
        except _InputClosed:
            cli.console.print()
            sys.stdout.flush()
            sys.stderr.write("error: input closed; stopped.\n")
            return cli.EXIT_ERROR
        cli.console.print()
        _print_menu()
