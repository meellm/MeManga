"""The sources a config starts with, and the one-time repair of sources
curated back in after shipping disabled.

Ported from the widget interface's window (same bodies); both interfaces
run them at start, before anything reads the source list.
"""

from __future__ import annotations

from typing import Any

# Sources that were curated back in after shipping disabled. Adding
# a domain to DEFAULT_ENABLED_SOURCES only helps fresh installs:
# everyone seeded on an earlier launch already has it written into
# `sources.disabled`, so it stays unticked forever without a repair.
# Asura Scans was skipped while its search was broken and curated
# again once it was fixed (issue #177).
RECURATED_SOURCES = ("asurascans.com",)

# Bump the suffix if another source ever needs the same treatment;
# the old key stays set so an earlier repair never runs twice.
RECURATION_FLAG = "sources.recurated_asura"


def recurate_fixed_sources(config: Any) -> None:
    """Drop newly re-curated sources from an existing config's
    `sources.disabled` list, once.

    Runs only for configs already marked `sources.first_run_seeded`
    — a fresh install gets the current curated set from seeding and
    needs no repair. Guarded by its own durable key so a user who
    deliberately unticks the source again keeps it unticked.
    """
    if config.get(RECURATION_FLAG):
        return

    if config.get("sources.first_run_seeded"):
        disabled = config.get("sources.disabled", []) or []
        kept = [d for d in disabled if d not in RECURATED_SOURCES]
        if len(kept) != len(disabled):
            config.set("sources.disabled", kept)

    # Set the flag even when there was nothing to remove, so the
    # repair is genuinely one-shot.
    config.set(RECURATION_FLAG, True)
    config.save()


def seed_default_sources_if_first_launch(config: Any) -> None:
    """Pre-tick only the curated `DEFAULT_ENABLED_SOURCES` set on a
    fresh install.

    Without this, a brand-new user opens the app and every supported
    source is enabled — so the first multi-source search probes
    100+ sites and takes minutes. Seeding ships with a curated
    working subset enabled and leaves the long tail disabled but
    toggleable from the Sources tab.

    Guarded by `sources.first_run_seeded` so we ONLY run once,
    ever. Existing users with their own selection (or veteran
    users who liked the everything-on default) never get their
    config overwritten by a future re-launch. A `sources.disabled`
    list saved before the first launch is a selection too, so it
    is kept and only the flag is set.
    """
    if config.get("sources.first_run_seeded"):
        return
    if config.get("sources.disabled") is not None:
        config.set("sources.first_run_seeded", True)
        config.save()
        return
    try:
        # Slow imports: kept off this module's import path.
        from ....scrapers import (
            SCRAPERS, DEFAULT_ENABLED_SOURCES,
        )
        from ....scrapers.registry import TEMPLATE_SCRAPERS
    except Exception:
        # If anything goes wrong loading the curated list, just
        # mark seeded so we don't keep retrying forever — the
        # app stays in the "everything enabled" legacy mode.
        config.set("sources.first_run_seeded", True)
        config.save()
        return

    # We disable everything that isn't in DEFAULT_ENABLED_SOURCES,
    # but we also keep TEMPLATE single-manga sites enabled. Those
    # are excluded from the multi-source search sweep anyway and
    # users add them by URL — disabling them would only show
    # confusing red dots all over the Sources tab for sources
    # the user never sees in search.
    enabled = set(DEFAULT_ENABLED_SOURCES)
    template_domains = set(TEMPLATE_SCRAPERS.keys())
    disabled = sorted(
        d for d in SCRAPERS.keys()
        if d not in enabled and d not in template_domains
    )
    config.set("sources.disabled", disabled)
    config.set("sources.first_run_seeded", True)
    config.save()
