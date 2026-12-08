"""Issue #177 — Asura Scans was unticked in the curated default set
while its search was broken, so every install seeded before the fix
has ``asurascans.com`` written into ``sources.disabled``. Putting the
domain back into ``DEFAULT_ENABLED_SOURCES`` only helps fresh installs;
upgrading users need the stale entry removed once.

Ported from the widget tests of the same names
(`tests/unit/gui/test_app_source_recuration.py`).
"""

from __future__ import annotations

import pytest

from memanga.gui.quick import launch
from memanga.gui.quick.core.source_defaults import (
    RECURATED_SOURCES, RECURATION_FLAG, recurate_fixed_sources,
    seed_default_sources_if_first_launch)


class TestRecurateFixedSources:
    def test_seeded_config_gets_asura_back(self, config):
        config.set("sources.first_run_seeded", True)
        config.set("sources.disabled", ["asurascans.com", "mgeko.cc"])

        recurate_fixed_sources(config)

        assert config.get("sources.disabled") == ["mgeko.cc"]
        assert config.get(RECURATION_FLAG) is True

    def test_other_disabled_sources_are_untouched(self, config):
        # The repair is a targeted removal, not a re-seed: a user who
        # unticked half the catalogue keeps their selection.
        disabled = ["asuracomic.net", "asurascans.com", "asuratoon.com",
                    "mangadex.org", "mgeko.cc"]
        config.set("sources.first_run_seeded", True)
        config.set("sources.disabled", list(disabled))

        recurate_fixed_sources(config)

        assert config.get("sources.disabled") == [
            "asuracomic.net", "asuratoon.com", "mangadex.org", "mgeko.cc"]

    def test_retired_aliases_stay_disabled(self, config):
        # Only the canonical domain is curated — the aliases are served
        # by the same scraper and must not rejoin the search sweep.
        config.set("sources.first_run_seeded", True)
        config.set("sources.disabled", ["asuracomic.net", "asuratoon.com"])

        recurate_fixed_sources(config)

        assert config.get("sources.disabled") == [
            "asuracomic.net", "asuratoon.com"]

    def test_runs_only_once(self, config):
        config.set("sources.first_run_seeded", True)
        config.set("sources.disabled", ["asurascans.com"])
        recurate_fixed_sources(config)

        # User deliberately unticks Asura again — the next launch must
        # honour that instead of overriding it forever.
        config.set("sources.disabled", ["asurascans.com"])
        recurate_fixed_sources(config)

        assert config.get("sources.disabled") == ["asurascans.com"]

    def test_flag_is_set_even_when_nothing_to_remove(self, config):
        config.set("sources.first_run_seeded", True)
        config.set("sources.disabled", ["mgeko.cc"])

        recurate_fixed_sources(config)

        assert config.get(RECURATION_FLAG) is True
        assert config.get("sources.disabled") == ["mgeko.cc"]

    def test_unseeded_config_is_left_alone(self, config):
        # Pre-seeding installs ran everything-on; whatever they disabled
        # was a deliberate choice, and seeding keeps a saved list.
        config.set("sources.disabled", ["asurascans.com"])

        recurate_fixed_sources(config)

        assert config.get("sources.disabled") == ["asurascans.com"]
        assert config.get(RECURATION_FLAG) is True

    def test_change_is_persisted(self, config):
        config.set("sources.first_run_seeded", True)
        config.set("sources.disabled", ["asurascans.com", "mgeko.cc"])

        recurate_fixed_sources(config)

        from memanga.config import Config
        reloaded = Config()
        assert reloaded.get("sources.disabled") == ["mgeko.cc"]
        assert reloaded.get(RECURATION_FLAG) is True


def _ticked(config):
    """Search sources left enabled: template sites are never disabled
    and never searched, so they are not part of the selection."""
    from memanga.scrapers import SCRAPERS
    from memanga.scrapers.registry import TEMPLATE_SCRAPERS
    disabled = set(config.get("sources.disabled"))
    return {d for d in SCRAPERS
            if d not in disabled and d not in TEMPLATE_SCRAPERS}


class TestFreshInstallUnaffected:
    def test_seeding_ticks_exactly_the_default_selection(self, config):
        # Repair runs before seeding on every launch; on a fresh config
        # it must be a no-op that doesn't disturb the default selection.
        from memanga.scrapers import DEFAULT_ENABLED_SOURCES
        from memanga.search import compute_search_sources
        recurate_fixed_sources(config)
        seed_default_sources_if_first_launch(config)

        assert _ticked(config) == {
            "mangadex.org", "mangapark.cc", "mangafire.to",
            "mangabuddy.com", "weebcentral.com"}
        assert config.get("sources.first_run_seeded") is True
        # The Search page and `memanga search` sweep those same five.
        assert sorted(compute_search_sources(config)) == sorted(
            DEFAULT_ENABLED_SOURCES)
        # Sources outside the selection, and aliases, are seeded disabled.
        disabled = config.get("sources.disabled")
        for domain in ("mangapill.com", "asurascans.com",
                       "asuracomic.net", "asuratoon.com"):
            assert domain in disabled

    @pytest.mark.parametrize("saved", [
        [],
        ["mangadex.org", "mgeko.cc"],
    ])
    def test_seeding_keeps_a_list_saved_before_first_launch(
            self, config, saved):
        # A list written before the desktop app ever ran (by hand, or by
        # a pre-seeding install) is a selection; an empty one means
        # everything ticked. Seeding must not replace either.
        config.set("sources.disabled", list(saved))

        seed_default_sources_if_first_launch(config)

        assert config.get("sources.disabled") == saved
        assert config.get("sources.first_run_seeded") is True

    def test_seeding_keeps_everything_disabled(self, config):
        from memanga.scrapers import SCRAPERS
        everything = sorted(SCRAPERS)
        config.set("sources.disabled", list(everything))

        seed_default_sources_if_first_launch(config)

        assert config.get("sources.disabled") == everything

    def test_seeded_selection_survives_a_new_default_set(self, config):
        # A config seeded by an earlier release keeps the sources it was
        # given, and any edits, when the default selection changes.
        from memanga.scrapers import SCRAPERS
        from memanga.scrapers.registry import TEMPLATE_SCRAPERS
        kept = {"mangadex.org", "mangapill.com", "mangakatana.com",
                "comix.to"}
        disabled = sorted(d for d in SCRAPERS
                          if d not in kept and d not in TEMPLATE_SCRAPERS)
        config.set("sources.first_run_seeded", True)
        config.set("sources.disabled", list(disabled))

        recurate_fixed_sources(config)
        seed_default_sources_if_first_launch(config)

        # The one-time Asura repair still applies; nothing else moves.
        assert _ticked(config) == kept | {"asurascans.com"}

    def test_second_launch_keeps_the_seeded_selection(self, config):
        # Every launch runs the repair, then seeding. On a fresh install
        # the repair sets its flag before anything is seeded, so the next
        # launch must not tick Asura Scans, which seeding left disabled.
        recurate_fixed_sources(config)
        seed_default_sources_if_first_launch(config)
        before = list(config.get("sources.disabled"))
        assert "asurascans.com" in before

        recurate_fixed_sources(config)
        seed_default_sources_if_first_launch(config)

        assert config.get("sources.disabled") == before

    def test_second_launch_keeps_the_users_changes(self, config):
        recurate_fixed_sources(config)
        seed_default_sources_if_first_launch(config)
        # The user unticks one default and ticks a source outside them.
        disabled = set(config.get("sources.disabled"))
        disabled.add("mangadex.org")
        disabled.discard("mangapill.com")
        config.set("sources.disabled", sorted(disabled))

        recurate_fixed_sources(config)
        seed_default_sources_if_first_launch(config)

        assert _ticked(config) == {
            "mangapark.cc", "mangafire.to", "mangabuddy.com",
            "weebcentral.com", "mangapill.com"}


# ── added here ──────────────────────────────────────────────────────

def test_constants_match_the_widget_interface():
    # Removed with the widget interface.
    from memanga.gui.app import MeMangaApp

    assert RECURATED_SOURCES == MeMangaApp._RECURATED_SOURCES
    assert RECURATION_FLAG == MeMangaApp._RECURATION_FLAG


def test_build_backend_repairs_then_seeds(qapp, config, state, monkeypatch):
    from memanga.gui.quick.core.toasts import Toasts

    order = []
    monkeypatch.setattr(launch, "recurate_fixed_sources",
                        lambda cfg: order.append(("repair", cfg)))
    monkeypatch.setattr(launch, "seed_default_sources_if_first_launch",
                        lambda cfg: order.append(("seed", cfg)))
    real_bus = launch.EventBus

    def bus():
        order.append(("bus", None))
        return real_bus()

    monkeypatch.setattr(launch, "EventBus", bus)
    controller = launch.build_backend(config, state, Toasts())
    try:
        assert order == [("repair", config), ("seed", config), ("bus", None)]
    finally:
        controller.shutdown()
