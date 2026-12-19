"""The Sources page's grid of every supported source, without Qt: which
entries the filter shows, a tile's texts, and the texts around the grid
(the language choices, the line under the grid, the empty text)."""

from __future__ import annotations

from ..core import source_list
from . import detail_facts

ALL = "all"
UNKNOWN = "unknown"
ADULT_MARK = "18+"
IN_LIBRARY = "In your library"
LINK_ONLY = "Add by link only"
ADULT_NOTE = ("Sources that serve adult content are listed separately and stay off until "
              "you switch them on.")
SHOW_ADULT = "Show adult sources"
HIDE_ADULT = "Hide adult sources"
NO_LANGUAGE_MATCH = "No sources in this language."


def shown(entries: list[dict], query: str, language: str, show_adult: bool) -> list[dict]:
    """The entries the grid shows, in catalogue order, the adult ones (when
    shown) as their own block after all others."""
    matching = [e for e in entries if source_list.matches(e, query, language)]
    others = [e for e in matching if not e["adult"]]
    return others + ([e for e in matching if e["adult"]] if show_adult else [])


def tile(entry: dict) -> tuple:
    """A row of the grid: (domain, subText, on, canToggle, adult, a11yName)."""
    parts = [entry["languageLabel"]]
    if not entry["searchable"]:
        parts.append(LINK_ONLY)
    else:
        if entry["adult"]:
            parts.append(ADULT_MARK)
        if entry["inLibrary"]:
            parts.append(IN_LIBRARY)
    sub = detail_facts.SEP.join(parts)
    return (entry["domain"], sub, bool(entry["on"] and entry["searchable"]),
            entry["searchable"], entry["adult"], f"{entry['domain']}, {sub}")


def language_choices(entries: list[dict], show_adult: bool) -> list[dict]:
    """[{value, label, count}]: "All languages" first, then each language
    by name, then "Unknown" when there is one. Counts are of every entry
    (adult ones only while shown), whatever the text filter."""
    counted = [e for e in entries if show_adult or not e["adult"]]
    labels: dict[str, str] = {}
    counts: dict[str, int] = {}
    unknown = 0
    for entry in counted:
        code = entry["language"]
        if not code:
            unknown += 1
            continue
        labels[code] = entry["languageLabel"]
        counts[code] = counts.get(code, 0) + 1
    choices = [{"value": ALL, "label": "All languages", "count": len(counted)}]
    for code in sorted(labels, key=lambda c: (labels[c].lower(), c)):
        choices.append({"value": code, "label": labels[code], "count": counts[code]})
    if unknown:
        choices.append({"value": UNKNOWN, "label": source_list.UNKNOWN, "count": unknown})
    return choices


def language_label(choices: list[dict], language: str) -> str:
    """The pill's word for ``language``: "All", or the language's name."""
    if language == ALL:
        return "All"
    for choice in choices:
        if choice["value"] == language:
            return choice["label"]
    return source_list.UNKNOWN if language == UNKNOWN else "All"


def grid_values(entries: list[dict], rows: list[dict], query: str, language: str,
                show_adult: bool) -> dict:
    """The texts around the grid for the ``rows`` shown."""
    has_adult = any(e["adult"] for e in entries)
    total = len(entries) if show_adult else sum(1 for e in entries if not e["adult"])
    text = f"Showing {len(rows)} of {total} sources."
    if has_adult:
        text = f"{text} {ADULT_NOTE}"
    empty = ""
    if not rows and entries:
        if str(query or "").strip():
            empty = f'No source matches "{str(query).strip()}".'
        elif language != ALL:
            empty = NO_LANGUAGE_MATCH
    choices = language_choices(entries, show_adult)
    return {
        "languageChoices": choices,
        "languageLabel": language_label(choices, language),
        "adultCount": sum(1 for e in entries
                          if e["adult"] and source_list.matches(e, query, language)),
        "adultLink": (HIDE_ADULT if show_adult else SHOW_ADULT) if has_adult else "",
        "shownText": text,
        "supportedEmptyText": empty,
    }
