"""The Sources page's facts, without Qt: the sources the library uses (the
widget page's ``_render_active_new`` rule), the count line's numbers, and
excluding a source from search (``sources.disabled``, the widget's
``_on_toggle``)."""

from __future__ import annotations

import logging
from typing import Any, Iterable

from .text_fold import fold

logger = logging.getLogger("memanga.gui.quick")


def _domain(item: Any) -> str:
    from ....downloader.sources import _extract_source

    if isinstance(item, dict):
        return str(item.get("source") or _extract_source(str(item.get("url") or "")) or "")
    if isinstance(item, str) and item:
        return str(_extract_source(item) or "")
    return ""


def library_sources(config: Any) -> dict[str, list[str]]:
    """Every source a series in the library uses: domain -> the titles
    using it (each title once per domain), by domain."""
    used: dict[str, list[str]] = {}
    for manga in config.get("manga", []) or []:
        if not isinstance(manga, dict):
            continue
        title = str(manga.get("title") or "")
        sources = manga.get("sources")
        # An empty list falls back to the legacy field, as in the widget.
        domains = ([_domain(s) for s in sources] if isinstance(sources, list) and sources
                   else [str(manga.get("source") or "")])
        for domain in domains:
            if domain and title not in used.setdefault(domain, []):
                used[domain].append(title)
    return dict(sorted(used.items()))


def counts(config: Any, catalog: Iterable[Any]) -> tuple[int, int, int]:
    """(scrapers, domains, sources a search sweeps now)."""
    from ....downloader.sources import get_supported_sources
    from ....search import compute_search_sources

    return (len(list(catalog)), len(get_supported_sources()),
            len(compute_search_sources(config) or []))


def count_line(config: Any, catalog: Iterable[Any]) -> str:
    """"246 scrapers / 311 domains · 14 included in search"."""
    scrapers, domains, searched = counts(config, catalog)
    return f"{scrapers} scrapers / {domains} domains · {searched} included in search"


def disabled(config: Any) -> set[str]:
    """The domains excluded from search: the saved list and the domains
    that follow one on it."""
    from ....scrapers.catalog import effective_disabled

    value = config.get("sources.disabled")
    return effective_disabled(value) if isinstance(value, list) else set()


def set_excluded(config: Any, domains: list[str], excluded: bool) -> BaseException | None:
    """Exclude ``domains`` from search (or include them again) and save.
    The first change writes the default selection first. On a failure the
    old list is put back and the error returned."""
    from .source_defaults import seed_default_sources_if_first_launch

    if config.get("sources.disabled") is None:
        try:
            seed_default_sources_if_first_launch(config)
        except Exception as error:
            logger.warning("Could not write the default source selection", exc_info=error)
            return error
    old = config.get("sources.disabled")
    current = disabled(config)
    wanted = current | set(domains) if excluded else current - set(domains)
    try:
        config.set("sources.disabled", sorted(wanted))
        config.save()
    except Exception as error:
        logger.warning("Could not save the source selection", exc_info=error)
        config.set("sources.disabled", old)
        return error
    return None


# ── all supported sources (one entry per scraper) ───────────────────

ADULT_FLAG = "sources.adult_default_off"
UNKNOWN = "Unknown"


def host(domain: Any) -> str:
    """``domain`` in lower case without a leading "www."."""
    name = str(domain or "").strip().lower()
    return name[4:] if name.startswith("www.") else name


def entries(catalog: Iterable[Any], config: Any, languages: Any,
            library: Any) -> list[dict]:
    """One entry per scraper, in catalogue order: its main domain, every
    domain it serves, its language (code and label), whether it serves
    adult content, whether a search can use it, whether the library uses
    it and whether search includes it now (any of its domains enabled;
    the default set while no selection was ever saved)."""
    from ..seams.languages import label_for

    saved = config.get("sources.disabled") is not None
    off = disabled(config)
    used = {host(domain) for domain in library or ()}
    made = []
    for info in catalog:
        domains = list(dict.fromkeys(str(d) for d in (info.domain,
                                                       *(getattr(info, "aliases", ()) or ()))
                                     if d))
        if not domains:
            continue
        code = languages.language_of(domains[0]) if languages is not None else ""
        made.append({
            "domain": domains[0], "domains": domains,
            "language": code, "languageLabel": label_for(code) if code else UNKNOWN,
            "adult": bool(getattr(info, "nsfw", False)),
            "searchable": bool(getattr(info, "searchable", True)),
            "inLibrary": any(host(d) in used for d in domains),
            "on": (any(d not in off for d in domains) if saved
                   else bool(getattr(info, "default_enabled", True))),
        })
    return made


def matches(entry: dict, query: str, language: str) -> bool:
    """Whether ``entry`` passes the filter: ``query`` (ignoring case and
    accents, ``text_fold``) in one of its domains, and ``language``
    "all", its code, or "unknown" for an entry without one."""
    text = fold(str(query or "").strip())
    if text and not any(text in fold(host(d)) for d in entry["domains"]):
        return False
    if language in ("", "all"):
        return True
    if language == "unknown":
        return entry["language"] == ""
    return entry["language"] == language


def adult_off_once(config: Any, made: list[dict]) -> BaseException | None:
    """Switch every adult source off, once (``ADULT_FLAG``): they stay off
    until the user switches them on. A failed save leaves the flag unset
    and the selection as it was; it is tried again at the next start."""
    from .source_defaults import seed_default_sources_if_first_launch

    if config.get(ADULT_FLAG):
        return None
    adult = [d for entry in made if entry["adult"] for d in entry["domains"]]
    if config.get("sources.disabled") is None:
        try:
            seed_default_sources_if_first_launch(config)
        except Exception as error:
            logger.warning("Could not write the default source selection", exc_info=error)
            return error
    old, old_flag = config.get("sources.disabled"), config.get(ADULT_FLAG)
    try:
        config.set("sources.disabled", sorted(disabled(config) | set(adult)))
        config.set(ADULT_FLAG, True)
        config.save()
    except Exception as error:
        logger.warning("Could not switch the adult sources off", exc_info=error)
        config.set("sources.disabled", old)
        config.set(ADULT_FLAG, old_flag)
        return error
    return None
