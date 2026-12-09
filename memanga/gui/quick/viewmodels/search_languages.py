"""The Search page's language filter: the languages the searchable
sources have, the ones ticked (kept in the interface settings under
``search/languages``) and the sources a search then asks: those of a
ticked language and every source of unknown language. Codes ticked that
no source has any more stay stored but are neither listed nor counted.

A mixin of :class:`search.SearchViewModel`, which provides ``_announce``.
Without a languages seam there is no filter and no list.
"""

from __future__ import annotations

import logging
from typing import Any

from ..seams.languages import label_for

logger = logging.getLogger("memanga.gui.quick")

LANGUAGES_KEY = "search/languages"
ALL = "All"


def read_choice(settings: Any) -> list[str]:
    """The stored codes; [] when unset or malformed."""
    if settings is None:
        return []
    try:
        value = settings.value(LANGUAGES_KEY, [])
    except Exception:
        logger.exception("The search languages could not be read")
        return []
    if isinstance(value, str):
        value = [value] if value else []
    if not isinstance(value, (list, tuple)):
        return []
    codes = []
    for code in value:
        if isinstance(code, str) and code and code not in codes:
            codes.append(code)
    return codes


def summary(labels: list[str]) -> str:
    """"All", one or two labels, else how many."""
    if not labels:
        return ALL
    if len(labels) <= 2:
        return ", ".join(labels)
    return f"{len(labels)} languages"


class SearchLanguagesMixin:
    """The language part of the search view-model."""

    def _languages_init(self, seams: Any, settings: Any) -> None:
        self._seam = getattr(seams, "languages", None) if seams is not None else None
        self._settings = settings
        self._ticked = read_choice(settings)
        # (code, label) of every language the searchable sources have.
        self._present: list[tuple[str, str]] = []

    def _language_values(self) -> tuple:
        """(available, summary, accessible name, rows, any ticked)."""
        ticked = self._shown_ticked()
        labels = [label for code, label in self._present if code in ticked]
        text = summary(labels)
        rows = [{"code": code, "label": label, "ticked": code in ticked}
                for code, label in self._present]
        return (self._seam is not None, text, f"Language, {text}. Opens the language list.",
                rows, bool(labels))

    def _shown_ticked(self) -> set[str]:
        present = {code for code, _label in self._present}
        return {code for code in self._ticked if code in present}

    def _read_languages(self, domains) -> None:
        """The languages of ``domains`` (the searchable sources)."""
        if self._seam is None:
            self._present = []
            return
        self._present = list(self._seam.languages(domains))

    def _searched(self, domains: list[str]) -> list[str]:
        """The sources a search asks: ``domains`` narrowed by the ticked
        languages that are listed."""
        if self._seam is None:
            return list(domains)
        self._read_languages(domains)
        ticked = self._shown_ticked()
        return self._seam.filter(domains, sorted(ticked)) if ticked else list(domains)

    def _language_label(self, source: str) -> str:
        if self._seam is None:
            return ""
        code = self._seam.language_of(source)
        return label_for(code) if code else ""

    def _toggle_language(self, code: str) -> None:
        code = str(code or "")
        if not code or self._seam is None:
            return
        if code in self._ticked:
            self._ticked.remove(code)
        else:
            self._ticked.append(code)
        self._store_languages()

    def _clear_languages(self) -> None:
        if not self._ticked:
            return
        self._ticked = []
        self._store_languages()

    def _store_languages(self) -> None:
        settings = self._settings
        if settings is None:
            return
        try:
            settings.setValue(LANGUAGES_KEY, list(self._ticked))
            settings.sync()
        except Exception:
            logger.exception("The search languages could not be stored")
