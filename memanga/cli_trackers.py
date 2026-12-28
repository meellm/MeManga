"""`memanga tracker status | connect | disconnect | import | link | unlink | sync`.

The terminal side only: printing, prompting and reading what the user
pastes. The sign-in steps are in :mod:`memanga.trackers.auth`, the
connection rules in :mod:`memanga.trackers.accounts`, the import and
link rules in :mod:`memanga.trackers.importer` and the sync rules in
:mod:`memanga.trackers.sync`, which the desktop app shares.

`connect` and `disconnect` run with the config folder locked (main()
takes the lock for every command but `tracker status`). Nothing is
written before the provider has confirmed the account and any question
has been answered, so a sign-in that stops for any reason, Ctrl-C
included, leaves the previous connection as it was.
"""

from __future__ import annotations

import getpass
import logging
import math
import os
import sys
import time
from datetime import datetime
from typing import Any, Optional, TextIO

from rich.prompt import Confirm, Prompt

from . import cli
from .output import register_secret
from .persist import SaveError
from .search import compute_search_sources, sweep
from .trackers import accounts, auth, importer, sync
from .trackers.model import (
    ANILIST,
    MAL,
    PROVIDER_LABELS,
    PROVIDERS,
    TrackerError,
    manga_bindings,
    redirect_uri_problem,
)
from .trackers.tokens import FILE, Tokens, plaintext_token_notice

logger = logging.getLogger(__name__)

_NOTHING_CHANGED = "Nothing was changed."
_ANILIST_PROMPT = (
    "Approve MeManga in the browser, then paste the token it shows. If the "
    "page shows an error instead, paste the whole address from the address bar."
)
_MAL_PASTE_PROMPT = (
    "Approve MeManga, then copy the whole address the browser ends on (the "
    "page will not load) and paste it here."
)


def cmd_tracker(args) -> int:
    action = args.tracker_action
    if action == "status":
        return _status(args)
    if action == "connect":
        return _connect(args)
    if action == "import":
        return _import(args)
    if action == "link":
        return _link(args)
    if action == "unlink":
        return _unlink(args)
    if action == "sync":
        return _sync(args)
    return _disconnect(args)


def _fail(message: str, *, nothing_changed: bool = False) -> int:
    if nothing_changed:
        message = f"{message} {_NOTHING_CHANGED}"
    cli.err_console.print(f"[red]{cli._esc(message)}[/red]")
    return cli.EXIT_ERROR


def _warn(message: str) -> None:
    cli._diagnostic(
        logging.WARNING, f"[yellow]{cli._esc(message)}[/yellow]", "%s", message
    )


def _plural(count: int, word: str) -> str:
    """``1 day``, ``2 days``; "series" is its own plural."""
    if count == 1 or word == "series":
        return f"{count} {word}"
    return f"{count} {word}s"


# ── Status ──────────────────────────────────────────────────────────────


def _row_payload(row: accounts.ProviderStatus, counts: sync.Overview) -> dict:
    payload = {
        "provider": row.provider,
        "label": row.label,
        "connected": row.connected,
        "account": row.account,
        "auth_state": row.auth_state,
        "reason": row.reason,
        "token_store": row.token_store,
        "expires_at": accounts.iso_time(row.expires_at),
        "days_left": row.days_left,
        "client_id": "set" if row.client_id_set else "not set",
        "bound": row.bound,
        "pending": counts.pending,
        "needs_attention": counts.needs_attention,
        "failed": counts.failed,
        "ahead": counts.ahead,
        "backoff_until": accounts.iso_time(counts.backoff_until),
    }
    if row.provider == MAL:
        payload["access_expires_at"] = accounts.iso_time(row.access_expires_at)
    return payload


def _counts_text(counts: sync.Overview) -> Optional[str]:
    """ "3 updates queued · 1 needs attention · 2 ahead locally", or None."""
    parts = []
    if counts.pending:
        parts.append(f"{_plural(counts.pending, 'update')} queued")
    if counts.needs_attention:
        parts.append(f"{counts.needs_attention} needs attention")
    if counts.failed:
        parts.append(f"{counts.failed} failed")
    if counts.ahead:
        parts.append(f"{counts.ahead} ahead locally")
    return " · ".join(parts) if parts else None


def _status(args) -> int:
    rows = accounts.status(cli.config, cli.state)
    counts = sync.overview(cli.config, cli.state)
    if args.json:
        cli._print_json(
            {
                "schema_version": cli.JSON_SCHEMA_VERSION,
                "auto_sync": sync.auto_sync_enabled(cli.config),
                "trackers": [_row_payload(row, counts[row.provider]) for row in rows],
            }
        )
        return cli.EXIT_OK
    esc = cli._esc
    for row in rows:
        settings = (
            f"Client ID {'set' if row.client_id_set else 'not set'} · "
            f"{row.bound} linked series"
        )
        if not row.connected:
            cli.console.print(
                f"[bold]{esc(row.label)}[/bold]: Not connected. Run "
                f"`memanga tracker connect {row.provider}`."
            )
            cli.console.print(f"  [dim]{esc(settings)}[/dim]")
            continue
        name = row.account or "an unnamed account"
        cli.console.print(f"[bold]{esc(row.label)}[/bold]: connected as {esc(name)}")
        sign_in = f"Sign-in: {row.auth_state}"
        if row.reason:
            sign_in += f" ({row.reason})"
        if row.token_store:
            sign_in += (
                f", in the {'sign-in file' if row.token_store == FILE else 'keyring'}"
            )
        colour = "green" if row.auth_state == accounts.OK else "yellow"
        cli.console.print(f"  [{colour}]{esc(sign_in)}[/{colour}]")
        if row.auth_state == accounts.UNKNOWN:
            advice = accounts.CHECK_STORE
            cli.console.print(f"  [yellow]{advice[0].upper()}{advice[1:]}.[/yellow]")
        elif row.auth_state != accounts.OK:
            cli.console.print(
                f"  [yellow]Run `memanga tracker connect {row.provider}` to sign in again.[/yellow]"
            )
        if row.provider == MAL:
            cli.console.print("  [dim]Expiry: renews automatically[/dim]")
        elif row.expires_at is None:
            cli.console.print("  [dim]Expiry: unknown[/dim]")
        else:
            expiry = (
                f"Expires {_local_date(row.expires_at)} ({_days_text(row.days_left)})"
            )
            if row.needs_attention and row.auth_state == accounts.OK:
                cli.console.print(
                    f"  [yellow]{esc(expiry)}. Run `memanga tracker connect "
                    f"{row.provider}` before then.[/yellow]"
                )
            else:
                cli.console.print(f"  [dim]{esc(expiry)}[/dim]")
        found = counts[row.provider]
        counted = _counts_text(found)
        if counted:
            colour = "yellow" if found.needs_attention or found.failed else "dim"
            cli.console.print(
                f"  [{colour}]{esc(counted)} (run `memanga tracker sync`)[/{colour}]"
            )
        if found.backoff_until is not None:
            cli.console.print(
                f"  [yellow]{esc(sync.backoff_text(row.provider, found.backoff_until))}."
                "[/yellow]"
            )
        cli.console.print(f"  [dim]{esc(settings)}[/dim]")
    if not sync.auto_sync_enabled(cli.config):
        cli.console.print(
            "[dim]Auto-sync is off: finished chapters wait for "
            "`memanga tracker sync`.[/dim]"
        )
    return cli.EXIT_OK


def _local_date(value: int) -> str:
    try:
        return datetime.fromtimestamp(value).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return "unknown"


def _days_text(days: Optional[int]) -> str:
    if days is None:
        return "unknown"
    if days < 0:
        return "expired"
    return f"{_plural(days, 'day')} left"


# ── Reading what the user pastes ────────────────────────────────────────


def read_hidden(
    prompt: str,
    *,
    fd: Optional[int] = None,
    out: Optional[TextIO] = None,
    limit: int = auth.MAX_INPUT,
) -> Optional[str]:
    """One line typed or pasted on the terminal, never echoed. None when
    input ended on an empty line.

    On POSIX the terminal is put in non-canonical mode with echo off, so
    a long paste is not cut at the terminal's line limit (1,024 bytes on
    macOS). Enter ends the line, backspace removes one character, Ctrl-C
    interrupts, end-of-input on an empty line cancels. Reading stops past
    ``limit`` bytes; the rest of the paste is discarded and the caller
    refuses the input as too long. The terminal settings are restored on
    every way out. Without ``termios`` (Windows) or a terminal,
    :func:`getpass.getpass` reads the line.
    """
    out = out if out is not None else sys.stderr
    if fd is None:
        try:
            fd = sys.stdin.fileno()
        except (AttributeError, ValueError, OSError):
            fd = None
    try:
        import termios
    except ImportError:
        return _getpass(prompt, out)
    if fd is None:
        return _getpass(prompt, out)
    try:
        saved = termios.tcgetattr(fd)
    except (termios.error, OSError):
        return _getpass(prompt, out)
    mode = list(saved)
    mode[6] = list(saved[6])
    mode[3] &= ~(termios.ECHO | termios.ECHONL | termios.ICANON)
    mode[3] |= termios.ISIG
    mode[6][termios.VMIN] = 1
    mode[6][termios.VTIME] = 0
    data = bytearray()
    cancelled = overflow = False
    out.write(prompt)
    out.flush()
    try:
        termios.tcsetattr(fd, termios.TCSANOW, mode)
        done = False
        while not done:
            chunk = os.read(fd, 1024)
            if not chunk:
                cancelled = not data
                break
            for byte in chunk:
                if byte in (10, 13):
                    done = True
                    break
                if byte == 4:  # Ctrl-D
                    if not data:
                        cancelled = done = True
                        break
                    continue
                if byte in (8, 127):
                    if data:
                        del data[-1]
                    continue
                data.append(byte)
                if len(data) > limit:
                    overflow = done = True
                    break
        if overflow:
            termios.tcflush(fd, termios.TCIFLUSH)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)
        out.write("\n")
        out.flush()
    if cancelled:
        return None
    text = data.decode("utf-8", "replace")
    register_secret(text)
    return text


def _getpass(prompt: str, out: TextIO) -> Optional[str]:
    try:
        text = getpass.getpass(prompt, stream=out)
    except EOFError:
        return None
    register_secret(text)
    return text


def _read_line() -> Optional[str]:
    """One line from stdin that is not a terminal; None at its end."""
    line = sys.stdin.readline(auth.MAX_INPUT + 2)
    if not line:
        return None
    register_secret(line)
    return line.rstrip("\r\n")


def _read_token_file(path: str) -> str:
    """The text of ``path`` (``-`` for stdin), at most MAX_INPUT bytes."""
    limit = auth.MAX_INPUT
    if path == "-":
        stream: Any = getattr(sys.stdin, "buffer", None)
        raw = (
            stream.read(limit + 1) if stream is not None else sys.stdin.read(limit + 1)
        )
        data = raw.encode("utf-8", "replace") if isinstance(raw, str) else raw
    else:
        try:
            with open(path, "rb") as f:
                data = f.read(limit + 1)
        except OSError as e:
            raise auth.SignInError(
                f"Could not read {path}: {e.strerror or type(e).__name__}",
                provider=ANILIST,
            ) from None
    if len(data) > limit:
        raise auth.SignInError(
            "That is too long to be a token or a sign-in address.", provider=ANILIST
        )
    text = data.decode("utf-8-sig", "replace")
    register_secret(text)
    return text


def _show_address(url: str, *, open_browser: bool) -> None:
    """Print the sign-in address and, when asked and possible, open it."""
    sys.stdout.write(f"Open this address to sign in:\n{url}\n")
    sys.stdout.flush()
    if not open_browser:
        return
    if (
        os.name == "posix"
        and sys.platform != "darwin"
        and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    ):
        # Without a desktop, Python would start a text browser in this
        # terminal; the address above is enough.
        return
    try:
        import webbrowser

        webbrowser.open(url, new=2)
    except Exception as e:
        logger.debug("Could not open a browser (%s)", type(e).__name__)


# ── Connect ─────────────────────────────────────────────────────────────


def _how_to(provider: str, problem: str, redirect_uri: str) -> int:
    label = PROVIDER_LABELS[provider]
    lines = [problem, f"To connect {label}, register a client of your own:"]
    lines += [
        f"  {n}. {step}"
        for n, step in enumerate(auth.registration_steps(provider, redirect_uri), 1)
    ]
    lines.append(f"Then run: memanga config set trackers.{provider}.client_id ID")
    sys.stderr.write("\n".join(lines) + "\n")
    return cli.EXIT_ERROR


def _anilist_sign_in(args, client_id: str) -> accounts.Verified:
    url = auth.anilist_authorize_url(client_id)
    _show_address(url, open_browser=args.token_file is None and not args.no_browser)
    if args.token_file is not None:
        text = _read_token_file(args.token_file)
    else:
        cli.err_console.print(cli._esc(_ANILIST_PROMPT))
        text = read_hidden("Token (hidden): ")
        if text is None:
            raise auth.SignInCancelled("Cancelled.", provider=ANILIST)
    token = auth.extract_anilist_token(text)
    return accounts.verify(ANILIST, Tokens(token))


def _mal_sign_in(args, client_id: str, redirect_uri: str) -> accounts.Verified:
    from .trackers import mal

    sign_in = auth.begin_mal(client_id, redirect_uri)
    if args.paste:
        _show_address(sign_in.url, open_browser=not args.no_browser)
        if cli._stdin_is_tty():
            cli.err_console.print(cli._esc(_MAL_PASTE_PROMPT))
            text = read_hidden("Address (hidden): ")
        else:
            text = _read_line()
        if text is None:
            raise auth.SignInCancelled("Cancelled.", provider=MAL)
        code = auth.parse_mal_redirect(text, sign_in)
    else:
        try:
            listener = auth.LoopbackListener(sign_in).__enter__()
        except auth.ListenerUnavailable as e:
            if e.in_use:
                raise auth.SignInError(
                    f"Port {e.port} is in use. Close the program using it, or "
                    "run again with --paste.",
                    provider=MAL,
                ) from None
            raise auth.SignInError(
                f"Could not listen on port {e.port}. Run again with --paste.",
                provider=MAL,
            ) from None
        try:
            _show_address(sign_in.url, open_browser=not args.no_browser)
            minutes = int(auth.LISTEN_TIMEOUT // 60)
            cli.err_console.print(
                f"[dim]Waiting for the browser to come back (up to {minutes} "
                "minutes). Press Ctrl-C to stop.[/dim]"
            )
            code = listener.wait(auth.LISTEN_TIMEOUT)
        finally:
            listener.close()
    grant = mal.exchange_code(client_id, code, sign_in.verifier, sign_in.redirect_uri)
    expires_at = None if grant.expires_in is None else time.time() + grant.expires_in
    return accounts.verify(MAL, grant.tokens, expires_at=expires_at)


def _confirm(question: str) -> bool:
    return Confirm.ask(cli._question(cli._esc(question)), default=False)


def _connect(args) -> int:
    provider = args.provider
    label = PROVIDER_LABELS[provider]
    client_id = accounts.client_id_for(cli.config, provider)
    redirect_uri = accounts.mal_redirect_uri(cli.config) if provider == MAL else ""
    problem = auth.client_id_problem(provider, client_id)
    if problem is not None:
        if client_id:
            return _fail(problem, nothing_changed=True)
        return _how_to(provider, problem, redirect_uri)
    if provider == MAL and redirect_uri_problem(redirect_uri) is not None:
        return _fail(
            "trackers.mal.redirect_uri is not a loopback address "
            "(http://localhost:PORT/PATH).",
            nothing_changed=True,
        )
    if provider == ANILIST and args.token_file is None and not cli._stdin_is_tty():
        return _fail(
            "There is no terminal to paste the AniList token into. Use "
            "--token-file FILE, or --token-file - to read it from stdin.",
            nothing_changed=True,
        )
    try:
        if provider == ANILIST:
            verified = _anilist_sign_in(args, client_id)
        else:
            verified = _mal_sign_in(args, client_id, redirect_uri)
    except TrackerError as e:
        return _fail(str(e), nothing_changed=True)

    plan = accounts.plan_connect(cli.state, provider, verified.account)
    if plan.kind == accounts.SWITCH and not args.yes:
        old = plan.old_name or "another account"
        if not cli._stdin_is_tty():
            return cli._non_interactive_error(
                f"{label} is connected as {old}; nothing was changed. Run "
                f"again with --yes to switch to {plan.new_name}."
            )
        dropped = (
            f" {_plural(plan.pending, 'queued update')} will be dropped."
            if plan.pending
            else ""
        )
        if not _confirm(
            f"{label} is connected as {old}. Switch to {plan.new_name}? Saved "
            f"sync details for {plan.snapshots} series will be rebuilt.{dropped}"
        ):
            cli.console.print(_NOTHING_CHANGED)
            return cli.EXIT_OK
    try:
        result = accounts.commit_connect(
            cli.state.config_dir, cli.state, provider, verified, plan
        )
    except TrackerError as e:
        return _fail(str(e))

    verb = "Reconnected to" if result.kind == accounts.SAME else "Connected to"
    cli.console.print(
        f"[green]{verb} {cli._esc(label)} as {cli._esc(verified.account.name)}.[/green]"
    )
    cli.console.print(
        f"Finished chapters will be sent to {label} and may appear in your "
        "public activity there."
    )
    if provider == ANILIST and verified.expires_at is not None:
        cli.console.print(
            f"[dim]This sign-in expires on {_local_date(verified.expires_at)}; "
            "connect again before then.[/dim]"
        )
    if result.token_store == FILE:
        _warn(plaintext_token_notice(result.token_file))
    for warning in result.warnings:
        _warn(warning)
    return cli.EXIT_OK


# ── Disconnect ──────────────────────────────────────────────────────────


def _disconnect(args) -> int:
    provider = args.provider
    label = PROVIDER_LABELS[provider]
    block = cli.state.trackers.get_account(provider)
    links = len(accounts.bound_titles(cli.config, provider))
    unlink = args.forget_links and links > 0
    if block is None and not unlink:
        cli.console.print(f"{label} is not connected.")
        return cli.EXIT_OK
    if block is not None:
        name = block["account"].get("name")
        question = (
            f"Disconnect {label}"
            + (f" ({name})" if isinstance(name, str) and name else "")
            + "? The sign-in and saved sync details are removed from this computer."
        )
        if unlink:
            question += f" {_plural(links, 'series link')} will be removed too."
    else:
        question = f"{label} is not connected. Remove {_plural(links, 'series link')}?"
    if not args.yes:
        if not cli._stdin_is_tty():
            return cli._non_interactive_error(
                f"disconnecting {label} needs confirmation; nothing was changed. "
                "Run again with --yes."
            )
        if not _confirm(question):
            cli.console.print(_NOTHING_CHANGED)
            return cli.EXIT_OK
    try:
        result = accounts.disconnect(
            cli.config, cli.state, provider, forget_links=args.forget_links
        )
    except TrackerError as e:
        return _fail(str(e))
    links_text = _plural(result.links, "link") + (
        " removed." if result.links_removed else " kept."
    )
    if result.connected:
        cli.console.print(
            f"[green]Disconnected from {cli._esc(label)}.[/green] Removed sync "
            f"details for {result.snapshots} series. {links_text}"
        )
        if result.pending:
            cli.console.print(f"Dropped {_plural(result.pending, 'queued update')}.")
        for warning in result.warnings:
            _warn(warning)
        cli.console.print(
            f"To revoke access, remove MeManga in your {label} account settings."
        )
    else:
        cli.console.print(f"{label} is not connected. {links_text}")
    return cli.EXIT_OK


# ── Import ──────────────────────────────────────────────────────────────

_MATCH_LABELS = {
    importer.NEW: "New",
    importer.SUGGESTED: "Suggested link",
    importer.LINKED: "Already imported",
    importer.NEEDS_CHOICE: "Needs choice",
    importer.TITLE_IN_USE: "Title in use",
    importer.SKIPPED: "Skipped",
}
# Titles a row's source search tries, at most.
_SEARCH_QUERIES = 3
_SEARCH_LIMIT = 5


def _counts_line(plan: importer.Plan) -> str:
    counts = plan.counts()
    return " · ".join(f"{_MATCH_LABELS[m]} {counts[m]}" for m in importer.MATCHES)


def _totals_line(plan: importer.Plan) -> str:
    totals = plan.totals()
    return (
        f"Add {totals.add} · link {totals.link} · auto-download {totals.auto_download}"
    )


def _row_title(row: importer.Row) -> str:
    if row.match == importer.LINKED:
        return row.candidates[0]
    if row.link_to is not None:
        return row.link_to
    if row.new_title is not None:
        return row.new_title
    if row.candidates:
        return row.candidates[0]
    return row.titles[0] if row.titles else row.key


def _row_progress(row: importer.Row) -> str:
    text = str(row.progress)
    local = row.candidates[0] if row.match == importer.LINKED else row.link_to
    if local is not None:
        here = cli.state.library.get_progress(local)
        text += f" · here: {here if here is not None else 0}"
    return text


def _row_status(row: importer.Row) -> str:
    if row.match in (importer.SKIPPED, importer.LINKED) or row.link_to is not None:
        return "—"
    return row.status or "—"


def _preview(plan: importer.Plan) -> None:
    esc = cli._esc
    cli.console.print(esc(_counts_line(plan)))
    if not plan.rows:
        cli.console.print("[dim]The fetched lists have no series.[/dim]")
        return
    table = cli._table(show_lines=False)
    table.add_column("#", style="dim", justify="right")
    table.add_column("✓", justify="center")
    table.add_column("Title", style="cyan")
    table.add_column("Trackers")
    table.add_column("Match")
    table.add_column("Status")
    table.add_column("Progress", justify="right")
    table.add_column("Source")
    table.add_column("Auto", justify="center")
    for n, row in enumerate(plan.rows, 1):
        chips = "\n".join(
            f"{PROVIDER_LABELS[p]} {row.remote[p].status}" for p in row.providers
        )
        match = _MATCH_LABELS[row.match]
        if row.note:
            match += f"\n[dim]{esc(row.note)}[/dim]"
        table.add_row(
            str(n),
            "✓" if row.select else "",
            esc(_row_title(row)),
            esc(chips),
            match,
            esc(_row_status(row)),
            esc(_row_progress(row)),
            esc(row.source_url or "none"),
            "on" if row.auto_download else "off",
        )
    cli.console.print(table)


def _plan_payload(plan: importer.Plan) -> dict:
    totals = plan.totals()
    return {
        "schema_version": cli.JSON_SCHEMA_VERSION,
        "counts": plan.counts(),
        "totals": {
            "add": totals.add,
            "link": totals.link,
            "auto_download": totals.auto_download,
            "refresh": totals.refresh,
        },
        "plan": plan.to_dict(),
    }


def _ask(question: str, default: str = "") -> str:
    return Prompt.ask(
        cli._question(cli._esc(question)), default=default, show_default=False
    )


def _choose_source(plan: importer.Plan, row: importer.Row) -> bool:
    """Ask for one row's source. Returns False when the user asked to stop."""
    title = row.new_title or row.key
    queries: list = []
    for text in (title, *row.titles):
        if text not in queries:
            queries.append(text)
    queries = queries[:_SEARCH_QUERIES]
    tried = 0
    while True:
        choice = (
            _ask(
                f"Source for '{title}': [s]earch, paste a [u]rl, [n]one, s[t]op "
                "asking (Enter: none)"
            )
            .strip()
            .lower()
        )
        if choice in ("", "n", "none"):
            return True
        if choice in ("t", "stop"):
            return False
        if choice in ("u", "url"):
            url = _ask("Source address (Enter: none)").strip()
            if not url:
                continue
            try:
                plan.set_source(row.key, url)
            except importer.PlanError as e:
                _warn(str(e))
                continue
            return True
        if choice not in ("s", "search"):
            continue
        while True:
            if tried >= len(queries):
                _warn("No other title to search for.")
                break
            query = queries[tried]
            tried += 1
            sources = compute_search_sources(cli.config)
            if not sources:
                _warn("No searchable sources are enabled.")
                return True
            cli.console.print(
                f'Searching {len(sources)} sources for [cyan]"{cli._esc(query)}"[/cyan]...'
            )
            try:
                results, _failures = sweep(query, sources, limit=_SEARCH_LIMIT)
            except Exception as e:
                _warn(f"The search failed ({type(e).__name__}); the row has no source.")
                return True
            if not results:
                cli.console.print("[dim]No results.[/dim]")
                more = tried < len(queries)
                if not more:
                    break
                again = _ask("Try another title? [y]es / Enter: no").strip().lower()
                if again not in ("y", "yes"):
                    break
                continue
            for n, result in enumerate(results, 1):
                cli.console.print(
                    f"  {n}. {cli._esc(result.title)} [dim]({cli._esc(result.source)})[/dim]"
                )
            pick = (
                _ask("Number to use it, [a] another title, Enter: none").strip().lower()
            )
            if pick == "a":
                continue
            if pick.isascii() and pick.isdigit() and 1 <= int(pick) <= len(results):
                try:
                    plan.set_source(row.key, results[int(pick) - 1].url)
                except importer.PlanError as e:
                    _warn(str(e))
                    break
                return True
            return True


def _parse_numbers(text: str, limit: int) -> Optional[list]:
    picked = []
    for part in text.replace(" ", ",").split(","):
        if not part:
            continue
        if not (part.isascii() and part.isdigit()) or not 1 <= int(part) <= limit:
            return None
        if int(part) not in picked:
            picked.append(int(part))
    return picked


def _choose(plan: importer.Plan) -> bool:
    """The interactive choices (G8). False when the user declined."""
    reading = plan.reading_rows()
    if reading and _confirm(
        f"Choose sources now for the {_plural(len(reading), 'reading row')}?"
    ):
        for row in reading:
            if not _choose_source(plan, row):
                break
    eligible = [r for r in plan.rows if r.creates and plan.can_auto_download(r.key)]
    if eligible:
        cli.console.print("These can download new chapters automatically:")
        for n, row in enumerate(eligible, 1):
            title = row.new_title or row.key
            cli.console.print(
                f"  {n}. {cli._esc(title)} [dim](chapters after {row.progress} "
                "count as new; a large first batch is held until you run "
                f"`memanga check {cli._esc(cli._quoted_title(title))} --download "
                "--force-suspicious`)[/dim]"
            )
        while True:
            answer = _ask("Auto-download which of these? (numbers, Enter: none)")
            picked = _parse_numbers(answer.strip(), len(eligible))
            if picked is not None:
                break
            _warn("Give numbers from the list, separated by commas.")
        for n in picked:
            plan.set_auto_download(eligible[n - 1].key, True)
    return _confirm(f"{_totals_line(plan)}. Apply?")


def _apply(plan: importer.Plan) -> int:
    try:
        result = importer.apply_plan(plan, cli.config, cli.state)
    except TrackerError as e:
        return _fail(str(e))
    except OSError as e:
        return _fail(
            f"Could not save the library ({e.strerror or type(e).__name__}).",
            nothing_changed=True,
        )
    cli.console.print(
        f"[green]Added {len(result.added)} · linked {len(result.linked)} · "
        f"auto-download {len(result.auto_download)} · refreshed "
        f"{result.refreshed}.[/green]"
    )
    cli.console.print("Nothing was sent to the trackers.")
    if result.ahead:
        them = "it" if result.ahead == 1 else "them"
        cli.console.print(
            f"{_plural(result.ahead, 'series')} {'is' if result.ahead == 1 else 'are'} "
            f"ahead locally of a tracker; nothing was sent for {them}. Run "
            f"`memanga tracker sync` to send {them}."
        )
    return cli.EXIT_OK


def _import_file(args) -> int:
    try:
        plan = importer.read_plan_file(args.apply)
        importer.check_plan(plan, cli.config, cli.state)
    except TrackerError as e:
        return _fail(str(e))
    if args.dry_run:
        if args.json:
            cli._print_json(_plan_payload(plan))
        else:
            _preview(plan)
            cli.console.print(
                cli._esc(f"{_totals_line(plan)}. Dry run: nothing was changed.")
            )
        return cli.EXIT_OK
    _preview(plan)
    if not args.yes:
        if not cli._stdin_is_tty():
            return cli._non_interactive_error(
                "applying a plan needs confirmation; nothing was changed. Run "
                "again with --yes."
            )
        if not _confirm(f"{_totals_line(plan)}. Apply?"):
            cli.console.print(_NOTHING_CHANGED)
            return cli.EXIT_OK
    return _apply(plan)


def _import(args) -> int:
    if args.apply is not None:
        return _import_file(args)
    if args.provider is not None:
        providers = [args.provider]
        if cli.state.trackers.get_account(args.provider) is None:
            return _fail(
                f"{PROVIDER_LABELS[args.provider]} is not connected. Run "
                f"`memanga tracker connect {args.provider}` first.",
                nothing_changed=True,
            )
    else:
        providers = [
            p for p in PROVIDERS if cli.state.trackers.get_account(p) is not None
        ]
        if not providers:
            return _fail(
                "No tracker is connected. Run `memanga tracker connect anilist` "
                "or `memanga tracker connect mal` first.",
                nothing_changed=True,
            )
    if not args.json:
        names = " and ".join(PROVIDER_LABELS[p] for p in providers)
        cli.err_console.print(f"[dim]Reading your list on {cli._esc(names)}...[/dim]")
    try:
        fetched = importer.fetch_lists(cli.config, cli.state, providers)
    except TrackerError as e:
        return _fail(str(e))
    for warning in fetched.warnings:
        _warn(warning)
    plan = importer.build_plan(
        cli.config, cli.state, fetched, prefer=args.prefer, statuses=args.status
    )
    if args.dry_run:
        if args.json:
            cli._print_json(_plan_payload(plan))
        else:
            _preview(plan)
            cli.console.print(
                cli._esc(f"{_totals_line(plan)}. Dry run: nothing was changed.")
            )
        return cli.EXIT_OK
    if args.plan_out is not None:
        try:
            importer.write_plan_file(args.plan_out, plan)
        except TrackerError as e:
            return _fail(str(e))
        cli.console.print(cli._esc(_counts_line(plan)))
        cli.console.print(
            f"Wrote the plan to {cli._esc(args.plan_out)}. Nothing was imported. "
            "Edit it, then run `memanga tracker import --apply FILE`."
        )
        return cli.EXIT_OK
    _preview(plan)
    if not args.yes:
        if not cli._stdin_is_tty():
            return cli._non_interactive_error(
                "importing needs confirmation; nothing was changed. Run again "
                "with --yes, or use --plan-out FILE and --apply FILE --yes."
            )
        try:
            accepted = _choose(plan)
        except EOFError:
            accepted = False
        if not accepted:
            cli.console.print(_NOTHING_CHANGED)
            return cli.EXIT_OK
    return _apply(plan)


# ── Link and unlink ─────────────────────────────────────────────────────


def _target_title(target: str) -> Optional[str]:
    found, _index, candidates = cli._find_manga(
        target, cli.config.get("manga", []) or []
    )
    if found is None:
        cli._target_error(target, candidates)
        return None
    return found["title"]


def _link(args) -> int:
    provider = args.provider
    label = PROVIDER_LABELS[provider]
    title = _target_title(args.target)
    if title is None:
        return cli.EXIT_ERROR
    try:
        media_id = importer.parse_media_ref(provider, args.ref)
    except ValueError as e:
        return _fail(str(e), nothing_changed=True)
    try:
        result = importer.link(
            cli.config, cli.state, title, provider, media_id, replace=args.replace
        )
    except importer.LinkConflict as e:
        message = str(e)
        if e.existing_id is not None:
            message += " Run again with --replace to replace it."
        return _fail(message, nothing_changed=True)
    except TrackerError as e:
        return _fail(str(e))
    except OSError as e:
        return _fail(
            f"Could not save the library ({e.strerror or type(e).__name__}).",
            nothing_changed=True,
        )
    esc = cli._esc
    if not result.changed:
        cli.console.print(f"'{esc(title)}' is already linked to {label} {media_id}.")
        return cli.EXIT_OK
    replaced = f" (was {result.replaced})" if result.replaced is not None else ""
    cli.console.print(
        f"[green]Linked '{esc(title)}' to {label} {media_id}{replaced}.[/green]"
    )
    cli.console.print(f"Nothing was sent to {label}, and the id was not checked there.")
    return cli.EXIT_OK


def _unlink(args) -> int:
    provider = args.provider
    label = PROVIDER_LABELS[provider]
    title = _target_title(args.target)
    if title is None:
        return cli.EXIT_ERROR
    try:
        removed = importer.unlink(cli.config, cli.state, title, provider)
    except TrackerError as e:
        return _fail(str(e))
    except OSError as e:
        return _fail(
            f"Could not save the library ({e.strerror or type(e).__name__}).",
            nothing_changed=True,
        )
    esc = cli._esc
    if not removed:
        cli.console.print(f"'{esc(title)}' is not linked to {label}.")
        return cli.EXIT_OK
    cli.console.print(f"[green]Unlinked '{esc(title)}' from {label}.[/green]")
    cli.console.print(f"Nothing was sent; the entry stays on your {label} list.")
    return cli.EXIT_OK


# ── Sync ────────────────────────────────────────────────────────────────

_TAG_TEXT = {
    sync.TAG_QUEUED: "queued",
    sync.TAG_AHEAD: "ahead",
    sync.TAG_AFTER_PULL: "after the pull",
    sync.TAG_NEW: "new on your list",
}


def _held_text(row: sync.SyncRow) -> str:
    """The held row's line in the preview, and its question on a terminal:
    everything confirming it does."""
    label = PROVIDER_LABELS[row.provider]
    n = row.send
    if row.kind == sync.LAST_CHAPTER:
        if row.remote is None:
            return (
                f"{row.title}: not on your {label} list, and chapter {n} is its "
                f"last chapter. If it is added, {label} may mark it Completed and "
                f"set the volumes read to the full count. Add it as Reading at {n}?"
            )
        return (
            f"{row.title}: chapter {n} is the last chapter on {label}. If it is "
            f"sent, {label} marks the series Completed and sets your volumes read "
            "there to the full count, replacing the number you have. Send it?"
        )
    if row.kind == sync.ADD_AGAIN:
        if sync.needs_last_chapter_consent(row):
            return (
                f"{row.title}: no longer on your {label} list. Chapter {n} is its "
                f"last chapter: {label} may mark it Completed and set the volumes "
                f"read to the full count. Add it again as Reading at {n}?"
            )
        return (
            f"{row.title}: no longer on your {label} list; add it again as "
            f"Reading at {n}?"
        )
    if row.kind == sync.RESUME:
        return (
            f"{row.title}: dropped on {label}, Reading here; mark it as reading there?"
        )
    return (
        f"{row.title}: being re-read on {label} (chapter {row.remote}); send "
        f"chapter {n}?"
    )


def _push_text(row: sync.SyncRow) -> str:
    label = PROVIDER_LABELS[row.provider]
    remote = "not listed" if row.remote is None else str(row.remote)
    text = f"{row.title}: {label} {remote} → {row.send}"
    if row.status_to is not None:
        text += f", {row.status_from or 'new'} → {row.status_to}"
    if row.tag is not None:
        text += f" ({_TAG_TEXT[row.tag]})"
    if row.at_total:
        text += " (last chapter; the status is left to you)"
    return text


def _print_sync_plan(plan: sync.SyncPlan) -> None:
    esc = cli._esc
    if plan.pull:
        cli.console.print("Raise the progress here:")
        for row in plan.pull:
            cli.console.print(
                f"  {esc(row.title)}: here {row.local} → {row.send} "
                f"({esc(PROVIDER_LABELS[row.provider])})"
            )
    if plan.push:
        cli.console.print("Send to the trackers:")
        for row in plan.push:
            cli.console.print(f"  {esc(_push_text(row))}")
    if plan.held:
        cli.console.print("Held, each asked on its own (--yes skips these):")
        for row in plan.held:
            cli.console.print(f"  {esc(_held_text(row))}")
    for note in plan.notes:
        _warn(note.text)
    if plan.empty and plan.read:
        cli.console.print("Nothing to send or raise.")


def _sync_row_payload(row: sync.SyncRow) -> dict:
    return {
        "title": row.title,
        "provider": row.provider,
        "kind": row.kind,
        "local": row.local,
        "remote": row.remote,
        "send": row.send,
        "status_from": row.status_from,
        "status_to": row.status_to,
        "tag": row.tag,
        "at_total": row.at_total,
        "also_changes": (
            ["status", "volumes"] if sync.needs_last_chapter_consent(row) else []
        ),
    }


def _sync_payload(plan: sync.SyncPlan) -> dict:
    return {
        "schema_version": cli.JSON_SCHEMA_VERSION,
        "pull": [_sync_row_payload(r) for r in plan.pull],
        "push": [_sync_row_payload(r) for r in plan.push],
        "held": [_sync_row_payload(r) for r in plan.held],
        "notes": [
            {"provider": n.provider, "title": n.title, "text": n.text}
            for n in plan.notes
        ],
    }


_NEEDS_INCLUDE_HELD = (sync.ADD_AGAIN, sync.RESUME, sync.REREAD)


def _names(titles: list) -> str:
    return ", ".join(dict.fromkeys(titles))


def _sync_answers(args, plan: sync.SyncPlan):
    """``(pull, push, held rows)`` as the user answered; --yes answers the
    first two. Under --yes a held row is applied only when every flag it
    needs was given: --include-held for adding back, resuming and re-read
    progress, --complete-and-set-volumes for a last chapter to AniList. On
    a terminal each held row is one question naming all it does. A
    ``resume`` row is the status that goes with a progress push, so it is
    neither asked nor applied when the push was declined."""
    pull = bool(plan.pull) and (
        args.yes
        or _confirm(f"Raise the progress here for {_plural(len(plan.pull), 'series')}?")
    )
    pushes = [r for r in plan.push if pull or not r.after_pull]
    push = bool(pushes) and (
        args.yes or _confirm(f"Send {_plural(len(pushes), 'update')}?")
    )
    candidates = [
        r
        for r in plan.held
        if (pull or not r.after_pull) and (push or r.kind != sync.RESUME)
    ]
    held = []
    if args.yes:
        include = bool(getattr(args, "include_held", False))
        complete = bool(getattr(args, "complete_and_set_volumes", False))
        for_include: list = []
        for_complete: list = []
        for row in candidates:
            wants_include = row.kind in _NEEDS_INCLUDE_HELD
            wants_complete = sync.needs_last_chapter_consent(row)
            if (include or not wants_include) and (complete or not wants_complete):
                held.append(row)
                continue
            if wants_include and not include:
                for_include.append(row.title)
            if wants_complete and not complete:
                for_complete.append(row.title)
        skipped = len(candidates) - len(held)
        if skipped:
            parts = []
            if for_include:
                parts.append(f"add --include-held for {_names(for_include)}")
            if for_complete:
                parts.append(
                    "add --complete-and-set-volumes for the last chapter of "
                    f"{_names(for_complete)}"
                )
            parts.append("or answer each on a terminal")
            advice = "; ".join(parts)
            cli.console.print(
                cli._esc(
                    f"Held, not applied: {_plural(skipped, 'update')}. "
                    f"{advice[0].upper()}{advice[1:]}."
                )
            )
    else:
        held = [r for r in candidates if _confirm(_held_text(r))]
    return pull, push, held, pushes


_RESULT_TEXT = {
    sync.UP_TO_DATE: "already up to date",
    sync.ABSENT: "no longer on your list; not sent. Run `memanga tracker sync` "
    "on a terminal to add it again",
    sync.DROPPED_MARK: "nothing to send",
}


def _status_words(status: Optional[str]) -> str:
    """The line's ending for a status MeManga sent; it only sends Reading."""
    return "" if status is None else " Now Reading there."


def _completion_words(pair: sync.PairResult) -> Optional[str]:
    """The ending of a sent update's line. None when the provider marked
    the series Completed without the user's last-chapter consent: the
    caller prints that as a warning."""
    label = PROVIDER_LABELS[pair.provider]
    if pair.completed_there:
        if pair.confirmed_last:
            return (
                f" {label} marked it Completed and sets the volumes read with "
                "that, as shown before you confirmed."
            )
        return None
    if not pair.at_total:
        # An add already says "as Reading".
        return "" if pair.outcome == sync.ADDED else _status_words(pair.status)
    if pair.confirmed_last:
        return " That is the last chapter there."
    return (
        " That is the last chapter there. MeManga does not mark it Completed "
        f"on {label}, because {label} then also changes the volumes read; set "
        "it there yourself when you want."
    )


def _print_pair(pair: sync.PairResult, *, auto: bool = False) -> None:
    """One series on one tracker after a drain, in one line. ``auto`` is
    the wording after ``memanga read``: a pair that waits says so and the
    re-read line names the command that sends it."""
    esc = cli._esc
    label = PROVIDER_LABELS[pair.provider]
    head = f"{label}: {pair.title}"
    if pair.outcome in (sync.SENT, sync.ADDED):
        did = (
            f"chapter {pair.progress} sent."
            if pair.outcome == sync.SENT
            else f"added at chapter {pair.progress} as Reading."
        )
        words = _completion_words(pair)
        if words is None:
            _warn(
                f"{head} {did} {label} marked it Completed by itself and may "
                "have changed the volumes read there."
            )
        else:
            cli.console.print(f"[green]{esc(head)} {did}{esc(words)}[/green]")
    elif pair.outcome == sync.HELD_LAST:
        if pair.reason == sync.LAST_CHAPTER_CHANGED:
            _warn(
                f"{head} not sent: the last chapter changed since the preview. "
                "Run it again."
            )
        else:
            _warn(
                f"{head} not sent: chapter {pair.progress} is the last chapter "
                f"there, and {label} would mark the series Completed and set the "
                f'volumes read. Run memanga tracker sync "{pair.title}" to '
                "confirm it."
            )
    elif pair.outcome == sync.REREADING:
        if pair.at_total:
            cli.console.print(
                f"{esc(head)}: being re-read there and at its last chapter; not "
                f"sent. Finish the re-read on {esc(label)}."
            )
        elif auto:
            cli.console.print(
                f"{esc(head)}: being re-read there; not sent. Run memanga tracker "
                f'sync "{esc(pair.title)}" to send it.'
            )
        else:
            cli.console.print(f"{esc(head)}: being re-read there; not sent.")
    elif pair.outcome in _RESULT_TEXT:
        cli.console.print(f"{esc(head)}: {esc(_RESULT_TEXT[pair.outcome])}.")
    elif pair.outcome == sync.QUEUED:
        _warn(f"{head}: not sent ({pair.reason}); it will be tried again.")
    elif pair.outcome == sync.NEEDS_ATTENTION:
        _warn(f"{head}: not sent ({pair.reason}); automatic tries have stopped.")
    elif pair.outcome == sync.WAITING and auto:
        cli.console.print(f"{esc(head)}: queued ({esc(pair.reason or 'waiting')}).")
    else:
        _warn(f"{head}: not sent ({pair.reason or pair.outcome}).")


def _print_sync_result(result: sync.SyncResult) -> None:
    esc = cli._esc
    for row in result.pulled:
        cli.console.print(
            f"[green]{esc(row.title)}: progress here raised to {row.send}.[/green]"
        )
    for pair in result.drained.pairs:
        _print_pair(pair)
    for note in result.drained.notes:
        _warn(note.text)


# ── After `memanga read` and `memanga check` ────────────────────────────
# Both hooks drain in the automatic mode only: they never pass a resume,
# re-read or last-chapter consent. A tracker failure never changes the
# command's exit code; a failed local save still does (SaveError passes).

_AUTO_SYNC_OFF = (
    "Tracker update queued; auto-sync is off. Send it with memanga tracker sync."
)
# Outcomes counted as "not sent" in the check line.
_NOT_SENT = frozenset(
    {
        sync.HELD_LAST,
        sync.REREADING,
        sync.ABSENT,
        sync.FAILED,
        sync.OUT_OF_RANGE_RESULT,
        sync.NEEDS_ATTENTION,
    }
)


def _internal_error(error: BaseException, what: str) -> None:
    name = type(error).__name__
    logger.warning("%s (internal error: %s)", what, name)
    _warn(f"{what} (internal error: {name}); it stays queued.")


def mark_after_read(title: str, labels: list) -> list:
    """Mark the trackers the chapters ``labels``, just marked read in
    ``title``, put the series ahead of. In memory; the caller's save writes
    the read set and the marks together. Never raises: a fault here must
    not lose the read set."""
    try:
        return sync.mark_finished(cli.config, cli.state, title, labels)
    except Exception as e:
        name = type(e).__name__
        logger.warning("Tracker update not queued (internal error: %s)", name)
        _warn(f"Tracker update not queued (internal error: {name}).")
        return []


def _drain(**kwargs: Any) -> Optional[sync.DrainResult]:
    try:
        return sync.drain(cli.config, cli.state, sync.AUTO, **kwargs)
    except SaveError:
        raise
    except Exception as e:
        _internal_error(e, "Tracker update not sent")
        return None


def send_after_read(title: str, marked: list) -> None:
    """Send this series' due marks, today's and older ones, within the
    read budget, and print one line per pair. With auto-sync off nothing
    is sent."""
    if not sync.auto_sync_enabled(cli.config):
        if marked:
            cli.console.print(cli._esc(_AUTO_SYNC_OFF))
        return
    result = _drain(
        pairs=[(title, provider) for provider in PROVIDERS], limits=sync.READ_LIMITS
    )
    if result is None:
        return
    for pair in result.pairs:
        _print_pair(pair, auto=True)


def check_line(result: sync.DrainResult) -> Optional[str]:
    """The one line after ``memanga check``, or None when there is nothing
    to say (nothing was due). Marks that are simply not due are not
    counted."""
    stopped = {(note.provider, note.text) for note in result.notes}
    sent = queued = not_sent = 0
    for pair in result.pairs:
        if pair.outcome in (sync.SENT, sync.ADDED):
            sent += 1
        elif pair.outcome == sync.QUEUED or (
            pair.outcome == sync.WAITING and (pair.provider, pair.reason) in stopped
        ):
            queued += 1
        elif pair.outcome in _NOT_SENT:
            not_sent += 1
    if not (sent or queued or not_sent):
        return None
    line = f"Tracker updates: {sent} sent, {queued} queued"
    if not_sent:
        return f"{line}, {not_sent} not sent; run memanga tracker status."
    return f"{line}."


def send_after_check() -> None:
    """Send every due mark within the check budget; one line, then each
    provider note once. Creates no mark. With auto-sync off nothing is
    sent and nothing printed."""
    if not sync.auto_sync_enabled(cli.config):
        return
    result = _drain(limits=sync.CHECK_LIMITS)
    if result is None:
        return
    line = check_line(result)
    if line is None:
        return
    cli.console.print(line, markup=False)
    for text in dict.fromkeys(note.text for note in result.notes):
        _warn(text)


def _sync(args) -> int:
    if not args.dry_run and not args.yes and not cli._stdin_is_tty():
        return cli._non_interactive_error(
            "syncing needs confirmation; nothing was changed. Run again with "
            "--yes, or with --dry-run to preview."
        )
    target = None
    if args.target is not None:
        target = _target_title(args.target)
        if target is None:
            return cli.EXIT_ERROR
    connected = [p for p in PROVIDERS if cli.state.trackers.get_account(p) is not None]
    if args.provider is not None:
        if args.provider not in connected:
            return _fail(
                f"{PROVIDER_LABELS[args.provider]} is not connected. Run "
                f"`memanga tracker connect {args.provider}` first.",
                nothing_changed=True,
            )
        scope = [args.provider]
    else:
        scope = connected
    if not scope:
        return _fail(
            "No tracker is connected. Run `memanga tracker connect anilist` or "
            "`memanga tracker connect mal` first.",
            nothing_changed=True,
        )
    if target is not None:
        entry = next(
            m for m in cli.config.get("manga", []) or [] if m.get("title") == target
        )
        linked = manga_bindings(entry)
        scope = [p for p in scope if p in linked]
        if not scope:
            which = (
                PROVIDER_LABELS[args.provider]
                if args.provider
                else "a connected tracker"
            )
            return _fail(
                f"'{target}' is not linked to {which}. Run `memanga tracker link "
                f"{cli._quoted_title(target)} PROVIDER ID_OR_URL` first.",
                nothing_changed=True,
            )
    if not args.json:
        names = " and ".join(PROVIDER_LABELS[p] for p in scope)
        cli.err_console.print(f"[dim]Reading {cli._esc(names)}...[/dim]")
    plan = sync.preview(cli.config, cli.state, target=target, providers=scope)
    nothing_read = not plan.read and bool(plan.failed)
    if args.dry_run:
        if args.json:
            cli._print_json(_sync_payload(plan))
        else:
            _print_sync_plan(plan)
            cli.console.print("Dry run: nothing was sent or changed.")
        return cli.EXIT_ERROR if nothing_read else cli.EXIT_OK
    _print_sync_plan(plan)
    if nothing_read:
        return cli.EXIT_ERROR
    if plan.empty:
        sync.apply(cli.config, cli.state, plan, pull=False, push=False)
        return cli.EXIT_OK
    try:
        pull, push, held, pushes = _sync_answers(args, plan)
    except EOFError:
        pull = push = False
        held = []
        pushes = []
    if not (pull or push or held):
        cli.console.print(_NOTHING_CHANGED)
        return cli.EXIT_OK
    sending = (pushes if push else []) + held
    seconds = sync.estimate_seconds(sending)
    if seconds > 60:
        cli.console.print(
            f"[dim]Sending {_plural(len(sending), 'update')} takes about "
            f"{math.ceil(seconds / 60)} minutes at the trackers' limits.[/dim]"
        )
    result = sync.apply(cli.config, cli.state, plan, pull=pull, push=push, held=held)
    _print_sync_result(result)
    done = {
        (p.title, p.provider) for p in result.drained.pairs if p.outcome in sync.DONE
    }
    if any(pair not in done for pair in result.confirmed):
        return cli.EXIT_PARTIAL
    return cli.EXIT_OK
