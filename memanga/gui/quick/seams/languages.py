"""The language of a search source, for the Search page's language filter.

A source's language is its scraper's ``content_language`` (the primary
subtag, "pt-BR" is "pt"). Only where a scraper names none, the widget
Sources page's domain rule fills in Spanish (".es", "comics.es") and
Japanese (its Japanese hosts, ".jp"); everything else is unknown. A
source of unknown language may carry several, so a filter never drops it.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Iterable

logger = logging.getLogger("memanga.gui.quick")

NAMES = {"en": "English", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian",
         "pt": "Portuguese", "tr": "Turkish", "ru": "Russian", "id": "Indonesian",
         "vi": "Vietnamese", "th": "Thai", "ar": "Arabic", "ja": "Japanese", "ko": "Korean",
         "zh": "Chinese"}
# The widget Sources page's Japanese hosts.
JP_HOSTS = {"mangago.me", "mangamonk.com", "tortugaceviri.com"}


def label_for(code: str) -> str:
    """The English name of ``code``, else the code in upper case."""
    code = str(code or "")
    return NAMES.get(code, code.upper())


def primary(code) -> str:
    """The primary subtag of a BCP 47 tag, in lower case; "" for none."""
    if not isinstance(code, str):
        return ""
    return code.strip().split("-", 1)[0].lower()


def by_domain(domain: str) -> str:
    """The domain rule: "es", "ja" or "" (unknown)."""
    name = str(domain or "").lower()
    if name.endswith(".es") or "comics.es" in name:
        return "es"
    if name in JP_HOSTS or name.endswith(".jp"):
        return "ja"
    return ""


def host(domain) -> str:
    """``domain`` in lower case without a leading "www."."""
    name = str(domain or "").strip().lower()
    return name[4:] if name.startswith("www.") else name


def _catalog() -> list:
    from ....scrapers.catalog import source_catalog

    return source_catalog()


class Languages:
    """The languages of the sources. ``catalog`` returns objects with
    ``domain``, ``language`` and optionally ``aliases`` (default: the
    scrapers' catalogue), read once at the first question."""

    available = True
    reason = ""

    def __init__(self, catalog: Callable[[], Iterable[Any]] | None = None) -> None:
        self._catalog = catalog if catalog is not None else _catalog
        self._codes: dict[str, str] | None = None

    def _table(self) -> dict[str, str]:
        if self._codes is None:
            codes: dict[str, str] = {}
            try:
                for info in self._catalog():
                    code = primary(getattr(info, "language", None))
                    for domain in (getattr(info, "domain", ""),
                                   *(getattr(info, "aliases", ()) or ())):
                        if host(domain):
                            codes[host(domain)] = code
            except Exception:
                logger.exception("The source languages could not be read; all are unknown")
                codes = {}
            self._codes = codes
        return self._codes

    def language_of(self, domain: str) -> str:
        """``domain``'s language code; "" when unknown."""
        name = host(domain)
        code = self._table().get(name, "")
        return code or by_domain(name)

    def languages(self, domains) -> list[tuple[str, str]]:
        """The (code, label) of every language ``domains`` have, by label."""
        codes = {self.language_of(domain) for domain in domains or ()}
        codes.discard("")
        return sorted(((code, label_for(code)) for code in codes),
                      key=lambda pair: (pair[1].lower(), pair[0]))

    def filter(self, domains, codes) -> list[str]:
        """``domains`` of the languages ``codes`` or of unknown language, in
        their order; all of them when ``codes`` is empty."""
        domains = list(domains or ())
        wanted = {str(code) for code in codes or ()}
        if not wanted:
            return domains
        kept = []
        for domain in domains:
            code = self.language_of(domain)
            if not code or code in wanted:
                kept.append(domain)
        return kept


class FakeLanguages(Languages):
    """A fixed ``{domain: code}`` table and nothing else (tests): no
    catalogue and no domain rule."""

    def __init__(self, table: dict[str, str]) -> None:
        super().__init__(catalog=lambda: ())
        self._codes = {host(domain): primary(code) for domain, code in table.items()}

    def language_of(self, domain: str) -> str:
        return self._table().get(host(domain), "")
