"""The Sources page's facts, without Qt: the sources the library uses (the
widget page's ``_render_active_new`` rule), the count line's numbers, and
excluding a source from search (``sources.disabled``, the widget's
``_on_toggle``)."""

from __future__ import annotations

import logging
from typing import Any, Iterable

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
    """The domains excluded from search."""
    value = config.get("sources.disabled")
    return {str(d) for d in value} if isinstance(value, list) else set()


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
