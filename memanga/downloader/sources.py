"""Source configuration: which sites a manga is tracked on and how their
scrapers are set up."""

import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse, urlsplit

# Re-exported: ChapterWithSource lives with the chapter model now.
from ..chapters import ChapterWithSource  # noqa: F401
from ..scrapers import list_supported_sources

MAX_SOURCE_URL = 2048
_HOST_LABEL = re.compile(r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?")


def _configure_mangadex(scraper, state=None, config_dir=None):
    """Apply the user's MangaDex choices to this scraper instance, read
    from the config folder of ``state`` when given, else ``config_dir``,
    else the default folder."""
    from ..config import Config
    from ..scrapers.mangadex import MangaDexScraper, removed_group_ids

    if isinstance(scraper, MangaDexScraper):
        config = Config(config_dir=state.config_dir if state else config_dir)
        scraper.data_saver = bool(config.get("mangadex.data_saver", False))
        scraper.removed_group_ids = removed_group_ids(config)


def _extract_source(url: str) -> str:
    """Extract source domain from URL."""
    parsed = urlparse(url)
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    return netloc


def source_name(item: Any) -> str:
    """The domain of an item of a series' ``sources``: the one saved with
    it, else the host of its address, as ``memanga add --backup`` saves the
    address alone. "" for anything else."""
    if isinstance(item, str):
        return _extract_source(item)
    if not isinstance(item, dict):
        return ""
    return str(item.get("source") or _extract_source(str(item.get("url") or "")))


def _get_sources_from_manga(manga: Dict[str, Any]) -> List[Dict[str, str]]:
    """
    Get list of sources from manga config.
    Supports both old format (single source) and new format (sources array).
    
    Returns: List of dicts with 'source' and 'url' keys
    """
    # New format: sources array
    if "sources" in manga:
        sources = []
        for s in manga["sources"]:
            if isinstance(s, dict):
                url = s.get("url", "")
                if not url:
                    # Skip blank-URL entries — they'd crash downstream
                    # in get_chapters("") with no useful error.
                    continue
                sources.append({"source": source_name(s), "url": url})
            elif isinstance(s, str):
                if not s:
                    continue
                # Just a URL string
                sources.append({"source": source_name(s), "url": s})
        return sources
    
    # Old format: single source/url
    return [{
        "source": manga.get("source", ""),
        "url": manga.get("url", ""),
    }]


def manga_has_source(manga: Dict[str, Any]) -> bool:
    """False for an entry saved without a source: a ``sources`` list with
    no usable URL, such as ``sources: []``. Library checks skip it.

    The legacy single ``source``/``url`` form always counts as having a
    source, so a broken legacy entry still reports its error.
    """
    if "sources" not in manga:
        return True
    return bool(_get_sources_from_manga(manga))


def get_supported_sources() -> List[str]:
    """Get list of supported source domains."""
    return list_supported_sources()


# ── The address rule of a series' source ────────────────────────────────
# One rule for the tracker import (CLI and app) and for the app's source
# choices. Pure: no request, no file and no Qt.


def _has_control(text: str) -> bool:
    return any(unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in text)


def source_host(url: str) -> Optional[str]:
    """The source key of ``url`` (host, lowercase, without ``www.``), or
    None when it is not a plain http(s) address."""
    if len(url) > MAX_SOURCE_URL or any(c.isspace() for c in url) or _has_control(url):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or "@" in parts.netloc:
        return None
    if port is not None or ":" in parts.netloc.rsplit("]", 1)[-1]:
        return None
    host = (parts.hostname or "").rstrip(".")
    try:
        host = host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return None
    if not host or len(host) > 253:
        return None
    if not all(_HOST_LABEL.fullmatch(label) for label in host.split(".")):
        return None
    return host[4:] if host.startswith("www.") else host


def source_url_issue(value: Any) -> Optional[Tuple[str, str]]:
    """Why ``value`` cannot be a series' source address, as ``(code,
    text)``, or None: an http(s) address of at most 2048 characters without
    user info, port, spaces or control characters, on a supported source
    (the rule of ``memanga add`` without ``--force``).

    Codes: ``source_type`` (not text), ``source_address`` (not a plain
    http(s) address), ``source_unsupported`` (not on a supported source).
    """
    if not isinstance(value, str):
        return "source_type", "the source address must be text"
    host = source_host(value)
    if host is None:
        return "source_address", "the source address is not a plain http(s) address"
    if not any(host == s or host.endswith("." + s) for s in list_supported_sources()):
        return "source_unsupported", "the source address is not on a supported source"
    return None
