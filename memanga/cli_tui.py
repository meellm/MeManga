"""The interactive menu: `memanga` on a terminal, or `memanga tui`.

A numbered line menu over the command handlers in :mod:`memanga.cli`.
Every action runs a `memanga` command, built with the real parser, so
the handlers see the same defaults as on the command line and the menu
adds no behavior of its own.

Each action asks all of its questions first, then runs at most one
command that may change something, and returns to the main menu.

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
import re
import sys
from pathlib import Path
from typing import (Any, Callable, Dict, List, NamedTuple, Optional, Sequence,
                    Tuple)

from rich.markup import escape
from rich.prompt import Confirm, Prompt

from . import cli
from .config import OUTPUT_FORMATS
from .scrapers import scraper_key

TAGLINE = "Track manga and download new chapters."

_NOTHING_CHANGED = "Cancelled. Nothing was changed."
_MAYBE_CHANGED = "Cancelled."

# Answers that list several values: "plan, on-hold" or "12 13 10.5".
_LIST_SEPARATORS = re.compile(r"[\s,]+")

# Email delivery "set up" means config.email_enabled: delivery mode email
# and a Kindle address. Nothing else is checked before a message is sent.
_SMTP_NOTE = "Sender, server and password are checked only when a message is sent."
_DELETE_NOTE = ("The file is deleted after a successful send "
                "(delivery.delete_after_send).")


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
        return Prompt.ask(cli._question(prompt), console=cli.console, **kwargs)
    except (EOFError, KeyboardInterrupt):
        cli.console.print()
        raise _Back from None


def _ask_text(prompt: str) -> str:
    """Free text, stripped; ``b`` (any case) goes back."""
    value = _ask(prompt).strip()
    if value.lower() == "b":
        raise _Back
    return value


class _MenuConfirm(Confirm):
    """Rich's yes/no question, where ``b`` (any case) also goes back, as at
    every other menu question. Everything else is Rich's own check."""

    def process_response(self, value: str) -> bool:
        if value.strip().lower() == "b":
            raise _Back
        return super().process_response(value)


def _confirm(prompt: str) -> bool:
    """A yes/no question that defaults to No; ``b`` goes back."""
    try:
        return _MenuConfirm.ask(cli._question(prompt), console=cli.console,
                                default=False)
    except (EOFError, KeyboardInterrupt):
        cli.console.print()
        raise _Back from None


def _ask_choice(prompt: str, keys: Sequence[str],
                default: Optional[str] = None) -> str:
    """One of ``keys`` (any case) or ``b``. Enter gives ``default``;
    without one, Enter asks again.

    Checked here rather than with Rich's ``case_sensitive``, which needs
    a newer Rich than the package requires.
    """
    kwargs = {} if default is None else {"default": default,
                                         "show_default": bool(default)}
    while True:
        answer = _ask(prompt, **kwargs).strip().lower()
        if answer == "b":
            raise _Back
        if answer == default or answer in keys:
            return answer
        cli.console.print("[prompt.invalid]Please select one of the available options")


def _choose(options: Sequence[Tuple[str, str]], default: Optional[str] = None,
            prompt: str = "Select") -> str:
    """Print numbered options plus ``b  Back``; return the chosen key.

    ``default`` is what Enter gives: an option key (only for an option
    that writes nothing), ``""`` for "keep", or None to ask again.
    """
    for key, label in options:
        cli.console.print(f"  [cyan]{key}[/cyan]  {label}")
    cli.console.print("  [cyan]b[/cyan]  Back")
    return _ask_choice(prompt, [key for key, _ in options], default)


def _ask_url(prompt: str, required: bool = False) -> str:
    """An http(s) URL, or ``""`` for Enter unless ``required``."""
    while True:
        url = _ask_text(prompt)
        if not url:
            if required:
                continue
            return ""
        if cli._is_http_url(url):
            return url
        cli.console.print("[prompt.invalid]Enter an http(s) URL.")


def _ask_days(current: Any) -> str:
    """Days before the backup is used, or ``""`` to keep ``current``."""
    while True:
        days = _ask_text("Days to wait before using the backup "
                         f"(Enter to keep {escape(str(current))}, b to go back)")
        if not days:
            return ""
        try:
            cli._non_negative_int_arg(days)
        except argparse.ArgumentTypeError as e:
            cli.console.print(f"[prompt.invalid]{escape(str(e))}")
            continue
        return days


def _choose_status(prompt: str, current: Optional[str] = None) -> Optional[str]:
    """A status from ``cli.VALID_STATUSES``, or None for Enter."""
    options = [(str(i), status + (" (current)" if status == current else ""))
               for i, status in enumerate(cli.VALID_STATUSES, 1)]
    key = _choose(options, default="", prompt=prompt)
    return cli.VALID_STATUSES[int(key) - 1] if key else None


def _pick_manga(flow: _Flow, prompt: str, allow_all: bool = False):
    """Show the list and ask for one manga.

    Returns ``("#N", entry)`` with the manga's config entry, or
    ``(None, None)`` when ``allow_all`` and the answer was blank. A title
    that matches nothing or several manga asks again.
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
        return f"#{index + 1}", found


_PICK_PROMPT = "Manga (#N or title, b to go back)"


def _takes_part(entry: Dict[str, Any]) -> bool:
    """Whether this manga takes part in Kindle delivery (its own toggle,
    else email.kindle_scope), whether or not delivery is set up."""
    return cli.manga_sends_to_kindle(entry, cli.kindle_scope(cli.config))


def _kindle_note(entry: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """What a download run will try to email, or None when nothing is.

    Describes the settings only: whether a message goes out is known only
    when the command tries to send it.
    """
    if not cli.config.email_enabled:
        return None
    if entry is not None and not _takes_part(entry):
        return None
    which = ("each saved chapter" if entry is not None else
             "each saved chapter of manga with Kindle delivery on")
    note = (f"Email delivery is set up: MeManga tries to email {which} to the "
            "Kindle address (sender, server and password are checked only "
            "then). A failed send waits under Send to Kindle.")
    if cli.config.delivery.delete_after_send:
        note += f" {_DELETE_NOTE}"
    return note


def _print_kindle_note(entry: Optional[Dict[str, Any]] = None) -> None:
    note = _kindle_note(entry)
    if note:
        cli.console.print(note)


def _kindle_address() -> str:
    """The Kindle address, masked and escaped for display."""
    return escape(str(cli._mask_email(cli.config.get("email.kindle_email"))))


def _tracked_index(title: str) -> Optional[int]:
    """List index of the tracked manga a record title belongs to (case
    ignored, as the record commands match), or None."""
    key = title.casefold()
    for i, manga in enumerate(cli.config.get("manga", [])):
        if manga["title"].casefold() == key:
            return i
    return None


def _record_target(title: str) -> str:
    """``#N`` for a tracked manga, else the exact record title."""
    index = _tracked_index(title)
    return title if index is None else f"#{index + 1}"


def _pick_recorded(titles: Sequence[str], none_text: str) -> Optional[str]:
    """Scope over the titles that have records: the only one without a
    question, else None for all or the title the answer resolves to (with
    the record commands' own resolver). ``none_text`` is printed, with the
    title, for a manga that has no records; then it asks again."""
    if len(titles) == 1:
        return titles[0]
    keys = {t.casefold() for t in titles}
    while True:
        answer = _ask_text("Manga (#N or title, Enter for all listed, b to go back)")
        if not answer:
            return None
        title, error = cli._resolve_failed_target(answer, recorded=set(titles))
        if error is not None:
            continue
        if title.casefold() not in keys:
            cli.console.print(none_text.format(title=escape(title)))
            continue
        return title


def _in_scope(records: Dict[str, Any], title: Optional[str]) -> Dict[str, Any]:
    """The records of ``title`` (case ignored, as the commands filter), or
    all of them for None."""
    if title is None:
        return records
    key = title.casefold()
    return {t: chapters for t, chapters in records.items() if t.casefold() == key}


def _plural(count: int, noun: str) -> str:
    """``1 chapter``, ``2 chapters``; "manga" is its own plural."""
    if count == 1 or noun == "manga":
        return f"{count} {noun}"
    return f"{count} {noun}s"


# ---------------------------------------------------------------------------
# Library
# ---------------------------------------------------------------------------

def _list(flow: _Flow) -> None:
    if not cli.config.get("manga", []):
        flow.run("list")  # prints its own "no manga" line
        return
    statuses = ", ".join(cli.VALID_STATUSES)
    while True:
        answer = _ask_text(f"Status (Enter for all; {statuses}; b to go back)")
        words = list(dict.fromkeys(
            w for w in _LIST_SEPARATORS.split(answer.lower()) if w))
        unknown = [w for w in words if w not in cli.VALID_STATUSES]
        if not unknown:
            break
        cli.console.print(f"[prompt.invalid]Unknown status: {escape(unknown[0])}. "
                          f"Use one of: {statuses}.")
    flow.run("list", *[f"--status={w}" for w in words])


def _add(flow: _Flow) -> None:
    choice = _choose([
        ("1", "Search sources by title"),
        ("2", "Enter a URL"),
    ])
    if choice == "2":
        flow.run("add", "--interactive")
        return
    _search(flow)


def _search(flow: _Flow) -> None:
    query = ""
    while not query:
        query = _ask_text("Title to search for (b to go back)")
    while True:
        source = _ask_text("Source (Enter for all enabled sources, or a domain "
                           "such as mangadex.org; b to go back)")
        # The registry lookup `search --source` uses, without importing or
        # starting a scraper.
        if not source or scraper_key(source) is not None:
            break
        cli.console.print(f"[prompt.invalid]Unknown source: {escape(source)}. "
                          "Run 'memanga sources' to see supported sources.")
    status = _choose_status(
        "Status for a manga you add (Enter for reading, b to go back)")
    argv = ["search"]
    if source:
        argv.append(f"--source={source}")
    if status:
        argv.append(f"--status={status}")
    cli.console.print("[dim]Searching contacts the sources. Ctrl-C stops it "
                      "and closes the menu.[/dim]")
    before = len(cli.config.get("manga", []))
    # The handler shows the results and asks which one to add.
    flow.run(*argv, "--", query)
    if len(cli.config.get("manga", [])) <= before:
        cli.console.print("No manga was added.")


def _summary(target: str, entry: Dict[str, Any]) -> Dict[str, Any]:
    """Print the manga's current settings; return its `list` entry."""
    n = int(target[1:])
    info = next(e for e in cli._list_entries() if e["n"] == n)
    kindle = "on" if info["send_to_kindle"] else "off"
    origin = ("set for this manga" if "send_to_kindle" in entry
              else "follows email.kindle_scope")
    if info["backup_count"]:
        days = entry.get("fallback_delay_days", cli.DEFAULT_FALLBACK_DELAY_DAYS)
        unit = "day" if days == 1 else "days"
        backups = f"{info['backup_count']}, used after {escape(str(days))} {unit}"
    else:
        backups = "none"
    cli.console.print()
    cli.console.print(f"[bold]{escape(info['title'])}[/bold]")
    cli.console.print(f"  Status: {escape(info['status'])}    "
                      f"Download mode: {escape(info['mode'])}")
    inactive = ("" if cli.config.email_enabled
                else "; inactive, email delivery is off")
    cli.console.print(f"  Kindle: {kindle} ({origin}){inactive}")
    cli.console.print(f"  Source: {escape(info['source'] or 'none')}    "
                      f"Backups: {backups}")
    return info


def _edit_title_url(entry, info) -> List[str]:
    url = _ask_url("New primary URL (Enter to keep, b to go back)")
    title = _ask_text("New title (Enter to keep, b to go back)")
    flags = [f"--url={url}"] if url else []
    if title:
        flags.append(f"--title={title}")
    return flags


def _edit_status(entry, info) -> List[str]:
    cli.console.print("Only manga with status reading are included when all "
                      "manga are checked.")
    status = _choose_status("Status (Enter to keep, b to go back)",
                            current=info["status"])
    return [f"--status={status}"] if status else []


def _edit_mode(entry, info) -> List[str]:
    cli.console.print("Applies when all manga are checked; a check of this "
                      "manga alone ignores it. A preview never downloads.")
    modes = ("auto", "manual")
    key = _choose([
        ("1", "auto: a download run downloads new chapters"
              + (" (current)" if info["mode"] == "auto" else "")),
        ("2", "manual: new chapters are only listed, unless the check asks "
              "for each chapter"
              + (" (current)" if info["mode"] == "manual" else "")),
    ], default="", prompt="Download mode (Enter to keep, b to go back)")
    return [f"--mode={modes[int(key) - 1]}"] if key else []


def _edit_kindle(entry, info) -> List[str]:
    if not cli.config.email_enabled:
        cli.console.print("Email delivery is off; this applies once it is "
                          "turned on in Settings.")
    key = _choose([("1", "On"), ("2", "Off")], default="",
                  prompt="Kindle delivery (Enter to keep, b to go back)")
    return {"": [], "1": ["--kindle"], "2": ["--no-kindle"]}[key]


def _edit_backup(entry, info) -> List[str]:
    count = info["backup_count"]
    days = entry.get("fallback_delay_days", cli.DEFAULT_FALLBACK_DELAY_DAYS)
    options = [("1", "Replace backup URL" if count else "Set backup URL")]
    if count:
        options += [
            ("2", "Change the waiting days"),
            ("3", "Remove backup" if count == 1 else f"Remove all {count} backups"),
        ]
    key = _choose(options)
    if key == "1":
        if count > 1:
            cli.console.print(f"Replaces the first of {count}; the others are kept.")
        url = _ask_url("Backup URL (b to go back)", required=True)
        new_days = _ask_days(days)
        flags = [f"--backup={url}"]
        if new_days:
            flags.append(f"--fallback-days={new_days}")
        return flags
    if key == "2":
        new_days = _ask_days(days)
        return [f"--fallback-days={new_days}"] if new_days else []
    title = escape(entry["title"])
    question = (f"Remove the backup source of [cyan]{title}[/cyan]?" if count == 1
                else f"Remove all {count} backup sources of [cyan]{title}[/cyan]?")
    if not _confirm(question):
        raise _Back
    return ["--no-backup"]


_EDIT_GROUPS: List[Tuple[str, str, Callable[..., List[str]]]] = [
    ("1", "Title and primary URL", _edit_title_url),
    ("2", "Status", _edit_status),
    ("3", "Download mode", _edit_mode),
    ("4", "Kindle delivery", _edit_kindle),
    ("5", "Backup source", _edit_backup),
]


def _edit(flow: _Flow) -> None:
    target, entry = _pick_manga(flow, _PICK_PROMPT)
    info = _summary(target, entry)
    key = _choose([(k, label) for k, label, _ in _EDIT_GROUPS])
    ask = next(func for k, _, func in _EDIT_GROUPS if k == key)
    flags = ask(entry, info)
    if not flags:
        cli.console.print("Nothing to change.")
        return
    flow.run("edit", target, *flags)


def _remove(flow: _Flow) -> None:
    target, _ = _pick_manga(flow, _PICK_PROMPT)
    # The handler asks to confirm, then about history and files.
    flow.run("remove", target)


def _path(flow: _Flow) -> None:
    target, _ = _pick_manga(flow, _PICK_PROMPT)
    flow.run("path", target)


# ---------------------------------------------------------------------------
# Chapters
# ---------------------------------------------------------------------------

def _ask_start_chapter() -> Optional[str]:
    """``None`` for new chapters only, ``"all"``, or a validated number."""
    while True:
        answer = _ask_text(
            "Start from chapter (Enter for new chapters only, \"all\" for "
            "every chapter, or a number; b to go back)")
        if not answer:
            return None
        if answer.lower() == "all":
            return "all"
        try:
            cli._chapter_bound_arg(answer)
        except argparse.ArgumentTypeError as e:
            cli.console.print(f"[prompt.invalid]{escape(str(e))}")
            continue
        return answer


def _ask_stop_chapter(start: Optional[str]) -> Optional[str]:
    """``None`` for no limit, or a validated number not below a numeric
    ``start`` (the range rule `check` applies after parsing)."""
    while True:
        answer = _ask_text("Stop at chapter (Enter for no limit, or a number; "
                           "b to go back)")
        if not answer:
            return None
        try:
            stop = cli._chapter_bound_arg(answer)
        except argparse.ArgumentTypeError as e:
            cli.console.print(f"[prompt.invalid]{escape(str(e))}")
            continue
        if start not in (None, "all") and stop < cli._chapter_bound_arg(start):
            cli.console.print(
                f"[prompt.invalid]Stop chapter {escape(answer)} is below start "
                f"chapter {escape(start)}; the range must run from low to high.")
            continue
        return answer


def _ask_bounds(title: str, downloads: bool) -> Tuple[Optional[str], Optional[str]]:
    """Start and stop chapter for one manga. A download of every chapter
    (start "all" or 0) is confirmed after both; No asks the start again."""
    while True:
        start = _ask_start_chapter()
        stop = _ask_stop_chapter(start)
        every = start == "all" or (start is not None
                                   and cli._chapter_bound_arg(start) == 0)
        if downloads and every:
            limit = f" up to {escape(stop)}" if stop is not None else ""
            if not _confirm(f"Download every chapter of "
                            f"[cyan]{escape(title)}[/cyan]{limit}?"):
                continue
        return start, stop


def _ask_format() -> Optional[str]:
    """``None`` for the configured format, else one of OUTPUT_FORMATS."""
    configured = cli.config.output_format
    choice = _ask_choice(
        f"Format: {', '.join(OUTPUT_FORMATS)} "
        f"(Enter for {escape(str(configured))}, b to go back)",
        OUTPUT_FORMATS, "")
    return choice or None


def _check(flow: _Flow) -> None:
    target, entry = _pick_manga(
        flow, "Manga (#N or title, Enter for all reading manga, b to go back)",
        allow_all=True)
    mode = _choose([
        ("1", "Preview: list new chapters, download nothing"),
        ("2", "Download, ask for each chapter"),
        ("3", "Download all new chapters"),
    ], default="1")
    downloads = mode != "1"
    argv = ["check"]
    if target:
        argv.append(f"--title={target}")
    if mode == "1":
        argv.append("--dry-run")
    elif mode == "3":
        argv.append("--download")
    # Bounds for the whole library stay on the command line
    # (`memanga check --all`, `--from`, `--to`).
    start, stop = _ask_bounds(entry["title"], downloads) if target else (None, None)
    if start == "all":
        argv.append("--all")
    elif start is not None:
        argv.append(f"--from={start}")
    if stop is not None:
        argv.append(f"--to={stop}")
    if downloads:
        if start is not None:
            argv.append("--safe")
        fmt = _ask_format()
        if fmt:
            argv.append(f"--format={fmt}")
        _print_kindle_note(entry)
    flow.run(*argv)


def _failed(flow: _Flow) -> None:
    flow.run("failed", "list")
    _, _, retryable = cli._collect_retryable()
    if not retryable:
        return  # the command printed that nothing is recorded
    title = _pick_recorded(sorted(retryable),
                           "No failed or partial chapters recorded for {title}.")
    scope = _in_scope(retryable, title)
    chapters = sum(len(c) for c in scope.values())
    # `failed retry` finds the manga by its exact title; records of any
    # other title are reported as not found and stay on the list, so the
    # question counts only the records it will retry.
    tracked = {m["title"] for m in cli.config.get("manga", [])}
    retry_scope = {t: c for t, c in scope.items() if t in tracked}
    retried = sum(len(c) for c in retry_scope.values())
    unretryable = chapters - retried
    what = (f"{_plural(retried, 'chapter')} of {escape(title)}" if title
            else f"{_plural(retried, 'chapter')} of "
                 f"{_plural(len(retry_scope), 'manga')}")
    options = [("2", "Clear: forget these records")]
    if unretryable == chapters:
        cli.console.print(
            f"{escape(title)} is no longer in the library; its records can "
            "only be cleared." if title else
            "These manga are no longer in the library; their records can "
            "only be cleared.")
    else:
        options.insert(0, ("1", "Retry: download these chapters again"))
    key = _choose(options)
    flags = [f"--title={_record_target(title)}"] if title else []
    if key == "1":
        cli.console.print("Retrying contacts the sources. Ctrl-C stops it and "
                          "closes the menu.")
        if unretryable:
            cli.console.print(
                f"Not retried, kept on the list: {_plural(unretryable, 'chapter')} "
                "of manga no longer in the library.")
        index = _tracked_index(title) if title else None
        _print_kindle_note(cli.config.get("manga", [])[index]
                           if index is not None else None)
        if not _confirm(f"Retry {what}?"):
            raise _Back
        flow.run("failed", "retry", *flags)
        return
    cli.console.print(
        "Clearing only removes these records. No file is deleted and nothing "
        "is downloaded; history and read marks are kept.")
    records = f"all {_plural(chapters, 'record')} of {_plural(len(scope), 'manga')}"
    if not _confirm(f"Clear {_plural(chapters, 'record')} of {escape(title)}?"
                    if title else f"Clear {records}?"):
        raise _Back
    flow.run("failed", "clear", *flags)


def _read(flow: _Flow) -> None:
    target, entry = _pick_manga(flow, _PICK_PROMPT)
    key = _choose([
        ("1", "Mark chapters read"),
        ("2", "Mark chapters unread"),
    ])
    mark_read = key == "1"
    command = "read" if mark_read else "unread"
    title = escape(entry["title"])
    cli.console.print("Read marks are the per-chapter marks the desktop app "
                      "shows. They do not change the manga's status or its "
                      "downloads.")
    if mark_read and cli.manga_bindings(entry):
        # `read` queues the tracker update and sends it in the same command
        # unless trackers.auto_sync is off; it prints what happened.
        cli.console.print("This manga is linked to a tracker: chapters newly "
                          "marked read are queued for it, and sent now unless "
                          "trackers.auto_sync is off.")
    every = ("every downloaded chapter" if mark_read
             else "every chapter marked read")
    while True:
        answer = _ask_text(f"Chapters to mark {command} (numbers such as 12 13 "
                           f"10.5, or \"all\" for {every}; b to go back)")
        tokens = [t for t in _LIST_SEPARATORS.split(answer) if t]
        if not tokens:
            continue
        if any(t.startswith("-") for t in tokens):
            cli.console.print("[prompt.invalid]Chapter labels cannot start with '-'.")
            continue
        if len(tokens) == 1 and tokens[0].lower() == "all":
            question = (f"Mark every downloaded chapter of [cyan]{title}[/cyan] read?"
                        if mark_read else
                        f"Mark every read chapter of [cyan]{title}[/cyan] unread?")
            if not _confirm(question):
                continue
            flow.run(command, target, "--all")
            return
        flow.run(command, target, *tokens)
        return


def _email_off_reason() -> Optional[str]:
    """Why email delivery is not set up, or None when it is."""
    if cli.config.email_enabled:
        return None
    mode = cli.config.delivery_mode
    if mode != "email":
        return f"Email delivery is off: the delivery mode is {escape(str(mode))}."
    return "Email delivery is off: no Kindle address is set."


def _send_status(pending: Dict[str, Any]) -> bool:
    """Print whether email delivery is set up and what is waiting; return
    whether sending can be offered."""
    reason = _email_off_reason()
    enabled = reason is None
    if enabled:
        cli.console.print(f"Email delivery is set up, to {_kindle_address()}. "
                          f"{_SMTP_NOTE}")
    else:
        cli.console.print(reason)
        cli.console.print("Sending is unavailable. Set it up in Settings.")
    if pending:
        count = sum(len(c) for c in pending.values())
        cli.console.print(f"Waiting to be sent: {_plural(count, 'chapter')} of "
                          f"{_plural(len(pending), 'manga')}.")
    else:
        cli.console.print("No chapters are waiting to be sent.")
    return enabled


def _send_waiting(flow: _Flow, pending: Dict[str, Any], send: bool) -> None:
    """Forget (``send`` False) or send the chapters waiting to be sent."""
    if not pending:
        cli.console.print("No chapters are waiting to be sent.")
        return
    flow.run("send", "--pending", "--list")
    title = _pick_recorded(sorted(pending),
                           "No chapters of {title} are waiting to be sent.")
    scope = _in_scope(pending, title)
    count = _plural(sum(len(c) for c in scope.values()), "waiting chapter")
    target = _file_arg(_record_target(title)) if title else []
    if not send:
        cli.console.print("Forgetting removes these chapters from the waiting "
                          "list. Nothing is sent and no file is deleted.")
        if not _confirm(f"Forget {count} of {escape(title)}?"
                        if title else f"Forget all {count}?"):
            raise _Back
        flow.run("send", "--pending", "--clear", *target)
        return
    cli.console.print(f"MeManga tries to email each listed chapter to "
                      f"{_kindle_address()}. Chapters that fail, or whose manga "
                      "does not take part in Kindle delivery, stay on the list.")
    if cli.config.delivery.delete_after_send:
        cli.console.print(_DELETE_NOTE)
    if not _confirm(f"Send {count} to Kindle now?"):
        raise _Back
    flow.run("send", "--pending", *target)


def _send_downloaded(flow: _Flow) -> None:
    """Send downloaded chapters of one manga, after a preview or a yes."""
    target, entry = _pick_manga(flow, _PICK_PROMPT)
    title = escape(entry["title"])
    if not _takes_part(entry):
        cli.console.print(f"Kindle delivery is off for {title}. Turn it on "
                          "under Edit manga, Kindle delivery.")
        return
    while True:
        answer = _ask_text("Chapters to send (numbers such as 12 13 10.5; "
                           "b to go back)")
        tokens = [t for t in _LIST_SEPARATORS.split(answer) if t]
        if not tokens:
            continue
        if any(t.startswith("-") for t in tokens):
            cli.console.print("[prompt.invalid]Chapter labels cannot start with '-'.")
            continue
        break
    key = _choose([
        ("1", "Preview: show what would be sent, send nothing"),
        ("2", "Send"),
    ], default="1")
    if key == "1":
        flow.run("send", target, *tokens, "--dry-run")
        return
    cli.console.print(f"MeManga tries to email each chapter with a PDF or EPUB "
                      f"file to {_kindle_address()}, even if it was sent before. "
                      "A failed send goes to the waiting list.")
    if cli.config.delivery.delete_after_send:
        cli.console.print(_DELETE_NOTE)
    cli.console.print("For several chapters the command asks once more.")
    if not _confirm("Send to Kindle now?"):
        raise _Back
    flow.run("send", target, *tokens)


def _send(flow: _Flow) -> None:
    pending = cli.state.failures.get_all_undelivered()
    enabled = _send_status(pending)
    options = [
        ("1", "Show chapters waiting to be sent"),
        ("2", "Forget waiting chapters"),
    ]
    if enabled:
        options += [
            ("3", "Send waiting chapters"),
            ("4", "Send downloaded chapters of a manga"),
        ]
    key = _choose(options, default="1")
    if key == "1":
        flow.run("send", "--pending", "--list")
    elif key == "4":
        _send_downloaded(flow)
    else:
        _send_waiting(flow, pending, send=key == "3")


# ---------------------------------------------------------------------------
# Setup and backup
# ---------------------------------------------------------------------------

def _smtp_address() -> str:
    """``server:port`` from the settings, escaped. Reads no password."""
    email = cli.EmailSettings.from_config(cli.config, resolve_password=False)
    return escape(f"{email.smtp_server}:{email.smtp_port}")


def _settings(flow: _Flow) -> None:
    reason = _email_off_reason()
    if reason is None:
        cli.console.print(f"Email delivery is set up, to {_kindle_address()}. "
                          "Options 3 and 4 test the sender, server and password.")
    else:
        cli.console.print(reason)
        cli.console.print("Email tests are not offered until email delivery "
                          "is set up (option 2).")
    cli.console.print("[dim]Other settings: 'memanga config set KEY VALUE'; "
                      "'memanga config set --help' lists the keys.[/dim]")
    options = [("1", "Show settings"), ("2", "Change settings (guided)")]
    if reason is None:
        options += [("3", "Test the email login"),
                    ("4", "Send a test PDF to the Kindle address")]
    key = _choose(options, default="1")
    if key == "1":
        flow.run("config", "show")
    elif key == "2":
        cli.console.print("Enter keeps a value that is shown. Settings are "
                          "saved at the end, also when nothing changed.")
        cli.console.print("Ctrl-C or Ctrl-D stops it and closes the menu without "
                          "saving, except a new app password: it is stored at "
                          "once and can save the answers given before it.")
        flow.run("config")
    elif key == "3":
        server = _smtp_address()
        cli.console.print(f"The login test connects to {server} and signs in "
                          "with the sender address and the app password. No "
                          "message is sent.")
        if not _confirm(f"Log in to {server} now?"):
            raise _Back
        flow.run("config", "email", "--test")
    else:
        cli.console.print(f"MeManga tries to email a small test PDF to "
                          f"{_kindle_address()} through {_smtp_address()}.")
        cli.console.print("Acceptance by the mail server does not prove it "
                          "reached the Kindle; the command says how to check.")
        if not _confirm("Send the test PDF now?"):
            raise _Back
        flow.run("config", "email", "--send-test")


def _diagnostics(flow: _Flow) -> None:
    cli.console.print("Local checks contact no server, start no browser and "
                      "change no setting. They read the schedule, look up the "
                      "app password (in email mode) and where tracker sign-ins "
                      "are kept, and test folders with a temporary empty file.")
    cli.console.print("The email login test is under Settings.")
    key = _choose([
        ("1", "Run local checks"),
        ("2", "Run local checks and start the browsers"),
        ("3", "First-run setup"),
    ], default="1")
    if key == "1":
        flow.run("doctor")
        return
    if key == "2":
        cli.console.print("Firefox and Chromium are started without a window on "
                          "an empty local page; no site is contacted. This can "
                          "take a minute.")
        flow.run("doctor", "--launch-browsers")
        return
    cli.console.print("Setup creates the config file and the download folder if "
                      "they are missing, then starts Firefox and Chromium once "
                      "to check that they work. It installs no system packages.")
    choice = _choose([
        ("1", "Run setup, download nothing"),
        ("2", "Run setup and download missing browsers"),
    ])
    if choice == "1":
        flow.run("setup", "--no-install-browsers")
        return
    folder = escape(os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
                    or "Playwright's default browser folder")
    cli.console.print("Missing Firefox and Chromium builds are downloaded "
                      f"(several hundred MB) to {folder}. If none is missing, "
                      "nothing is downloaded.")
    cli.console.print("This can take up to 30 minutes. Ctrl-C stops it and "
                      "closes the menu.")
    if not _confirm("Run setup and download missing browsers now?"):
        raise _Back
    flow.run("setup", "--install-browsers")


def _sources(flow: _Flow) -> None:
    while True:
        query = _ask_text("Domain contains (Enter for all sources, b to go back)")
        if query.startswith("-") or any(c.isspace() for c in query):
            cli.console.print("[prompt.invalid]Enter part of a domain, such as "
                              "mangadex.")
            continue
        break
    key = _choose([
        ("1", "All"),
        ("2", "Included in search"),
        ("3", "Not searched"),
        ("4", "With a saved warning or error"),
    ], default="1")
    flags = {"1": [], "2": ["--search=included"], "3": ["--search=not-searched"],
             "4": ["--health=warning", "--health=error"]}[key]
    flow.run("sources", *flags, *([query] if query else []))


def _trackers(flow: _Flow) -> None:
    # A saved connection record, as `tracker sync` checks; whether its
    # sign-in still works is known only when the tracker is contacted.
    connected = [p for p in cli.PROVIDERS
                 if cli.state.trackers.get_account(p) is not None]
    if not connected:
        cli.console.print("No tracker is connected. Connect one on the command "
                          "line; see 'memanga tracker --help'.")
        flow.run("tracker", "status")
        return
    key = _choose([
        ("1", "Show connections"),
        ("2", "Preview a sync"),
    ], default="1")
    if key == "1":
        flow.run("tracker", "status")
        return
    cli.console.print("The preview reads your tracker lists over the network "
                      "with the saved sign-in. It sends no progress and changes "
                      "no series.")
    cli.console.print("It may renew a MyAnimeList sign-in, or record that a "
                      "sign-in has expired or a tracker asked to wait. Ctrl-C "
                      "stops it and closes the menu.")
    cli.console.print("To send progress, run 'memanga tracker sync' on the "
                      "command line.")
    flow.run("tracker", "sync", "--dry-run")


def _schedule(flow: _Flow) -> None:
    choice = _choose([
        ("1", "Show status"),
        ("2", "Install or change"),
        ("3", "Remove"),
    ], default="1")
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
    ], default="1")
    # Never --yes: `import --replace` asks itself, defaulting to No.
    flags = {"1": ["--dry-run"], "2": [], "3": ["--replace"]}[choice]
    flow.run("import", *flags, *_file_arg(name))


def _help(flow: _Flow) -> None:
    lines = [
        "[bold]Help[/bold]",
        "Each entry runs a memanga command; 'memanga --help' lists every "
        "command and option.",
        "Not in this menu: connecting trackers and sending progress to them, "
        "single settings ('memanga config set'), open, watch, and list "
        "sorting. Run them as commands, for "
        "example 'memanga open TITLE'.",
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
        "most other memanga commands cannot start. Read-only commands such "
        "as 'memanga list' and 'memanga status' still work.",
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
    _Entry("p", "Library", "Show download folder", _path),
    _Entry("5", "Chapters", "Check for new chapters", _check),
    _Entry("6", "Chapters", "Failed downloads", _failed),
    _Entry("r", "Chapters", "Mark chapters read or unread", _read),
    _Entry("s", "Chapters", "Send to Kindle", _send),
    _Entry("7", "Setup", "Settings", _settings),
    _Entry("8", "Setup", "Schedule", _schedule),
    _Entry("9", "Setup", "Status", _status),
    _Entry("d", "Setup", "Diagnostics and setup", _diagnostics),
    _Entry("o", "Setup", "Sources", _sources),
    _Entry("t", "Setup", "Trackers", _trackers),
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
            # As on the command line (cli._run_main): keep what the
            # command had marked before the input ended.
            cli._flush_state_on_interrupt()
            cli.console.print()
            sys.stdout.flush()
            sys.stderr.write(cli.INPUT_CLOSED_MESSAGE + "\n")
            return cli.EXIT_ERROR
        cli.console.print()
        _print_menu()
