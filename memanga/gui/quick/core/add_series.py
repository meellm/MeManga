"""Adding a series by its address or by a pick found by its name: the
address rule, the title the address suggests, why a title cannot be
used, the checks of a draft, the library entry and its write.

The entry shapes and the title rule are the widget Add Manga dialog's
(``pages/add_manga.py``). The address is judged by the application's one
rule (``source_url_issue``, shared with ``memanga add`` and the tracker
import), stricter than the widget's host test. No Qt.
"""

from __future__ import annotations

import math
import re
from typing import Any
from urllib.parse import urlsplit

STATUSES = ("reading", "plan", "on-hold")
DEFAULT_DELAY = 2
MAX_DELAY = 99
UNTITLED = "Untitled"
NO_TITLE = "Type the title: this link does not include one."
EMPTY, OK, UNSUPPORTED, INVALID = "empty", "ok", "unsupported", "invalid"
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
_DIGITS = re.compile(r"[0-9]+")
_HEX = re.compile(r"[0-9a-f]{16,}", re.I)


def judge_url(text: str) -> tuple[str, str]:
    """``(state, host)``: ("empty", ""), ("ok", host), ("unsupported",
    host) or ("invalid", "")."""
    from ....downloader.sources import source_host, source_url_issue

    text = str(text or "").strip()
    if not text:
        return EMPTY, ""
    issue = source_url_issue(text)
    if issue is None:
        return OK, source_host(text) or ""
    if issue[0] == "source_unsupported":
        return UNSUPPORTED, source_host(text) or ""
    return INVALID, ""


def is_identifier(segment: str) -> bool:
    """Whether a path segment is an identifier, not a name: a UUID, only
    digits, or at least 16 hexadecimal characters."""
    return bool(_UUID.fullmatch(segment) or _DIGITS.fullmatch(segment)
                or _HEX.fullmatch(segment))


def derive_title(url: str) -> str:
    """The widget's title for an address without one: the last path
    segment, "-" as spaces, in title case; else "Untitled". "" when that
    segment is an identifier (``is_identifier``): the address names no
    title and the user types one."""
    try:
        last = urlsplit(str(url or "").strip()).path.rstrip("/").split("/")[-1]
    except ValueError:
        return UNTITLED
    if is_identifier(last):
        return ""
    return last.replace("-", " ").title() or UNTITLED


def _bare(url) -> str:
    return str(url or "").strip().rstrip("/")


def _addresses(entry: dict) -> set[str]:
    found = {_bare(entry.get("url"))}
    for source in entry.get("sources") or []:
        found.add(_bare(source.get("url") if isinstance(source, dict) else source))
    found.discard("")
    return found


def title_problem(config: Any, title: str, url: str, ignore: str = "") -> str:
    """Why ``title`` at ``url`` cannot be added ("" when it can): the
    address already followed, the same title in any case, or a title that
    shares a download folder with one in the library. The series titled
    ``ignore`` (the one being edited) is left out."""
    from ....downloader import _download_folder_key

    library = [m for m in (config.get("manga", []) or [])
               if isinstance(m, dict) and not (ignore and m.get("title") == ignore)]
    address = _bare(url)
    if address:
        for entry in library:
            if address in _addresses(entry):
                return (f"This address is already in your library as "
                        f"'{entry.get('title', '')}'.")
    title = str(title or "").strip()
    for entry in library:
        if str(entry.get("title", "")).lower() == title.lower():
            return f"'{entry.get('title', '')}' is already in your library."
    key = _download_folder_key(title)
    for entry in library:
        if _download_folder_key(str(entry.get("title", ""))) == key:
            return (f"'{entry.get('title', '')}' already uses this download folder; "
                    "pick another title")
    return ""


def library_titles(config: Any) -> list[str]:
    """The titles in the library, in its order."""
    manga = config.get("manga", []) if config is not None else []
    return [str(m.get("title") or "") for m in manga or [] if isinstance(m, dict)]


def judge_link(config: Any, draft: dict) -> dict:
    """The checks of a link draft (url, title, backupOn, backupUrl):
    urlState, host, shownTitle, titleProblem, backupProblem, canAdd."""
    state, host = judge_url(draft["url"])
    ok = state == OK
    typed = draft["title"].strip()
    effective = typed or (derive_title(draft["url"]) if ok else "")
    problem = ""
    if ok and not effective:
        problem = NO_TITLE
    elif config is not None and effective:
        problem = title_problem(config, effective, draft["url"] if ok else "")
    backup = ""
    if draft["backupOn"] and draft["backupUrl"].strip():
        backup = backup_problem(draft["url"], draft["backupUrl"])
    return {"urlState": state, "host": host, "shownTitle": effective if ok else "",
            "titleProblem": problem, "backupProblem": backup,
            "canAdd": ok and not problem and not backup}


def judge_pick(config: Any, picked: dict | None) -> dict:
    """The checks of a series found by name (``None`` before a pick):
    titleProblem and canAdd."""
    problem = ""
    if picked is not None and config is not None:
        problem = title_problem(config, picked["title"], picked["url"])
    return {"titleProblem": problem, "canAdd": picked is not None and not problem}


def backup_problem(primary: str, backup: str) -> str:
    """Why ``backup`` cannot be the backup address of ``primary`` ("" when
    it can)."""
    state, _host = judge_url(backup)
    if state == UNSUPPORTED:
        return "No scraper for this site yet."
    if state != OK:
        return "Enter the full address, starting with https://."
    if _bare(backup) == _bare(primary):
        return "The backup must be a different address."
    return ""


def chapter_value(chapter: str) -> str:
    """``chapter`` when it is a finite number of at least 0, else ""."""
    text = str(chapter or "").strip()
    try:
        number = float(text)
    except ValueError:
        return ""
    return text if math.isfinite(number) and number >= 0 else ""


def build_entry(*, title: str, url: str, status: str, backup_url: str = "",
                delay: int = DEFAULT_DELAY, chapter: str = "") -> dict:
    """The widget's two entry shapes: with a backup, a ``sources`` list and
    the fallback delay; without, ``source`` and ``url``. The source key is
    the address's host."""
    from ....downloader.sources import source_host

    url = str(url).strip()
    status = status if status in STATUSES else "reading"
    backup_url = str(backup_url or "").strip()
    if backup_url:
        try:
            delay = max(0, min(MAX_DELAY, int(delay)))
        except (TypeError, ValueError):
            delay = DEFAULT_DELAY
        entry = {
            "title": title,
            "status": status,
            "mode": "manual",
            "fallback_delay_days": delay,
            "sources": [
                {"url": url, "source": source_host(url) or ""},
                {"url": backup_url, "source": source_host(backup_url) or ""},
            ],
        }
    else:
        entry = {
            "title": title,
            "status": status,
            "mode": "manual",
            "source": source_host(url) or "",
            "url": url,
        }
    threshold = chapter_value(chapter)
    if threshold:
        entry["external_threshold"] = threshold
    return entry


def add_entry(config: Any, entry: dict) -> BaseException | None:
    """Append ``entry`` to the library and save. On a failure the list in
    memory is put back and the error returned."""
    old = config.get("manga", []) or []
    try:
        config.set("manga", [*old, entry])
        config.save()
    except Exception as error:
        config.set("manga", old)
        return error
    return None
