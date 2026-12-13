"""What the first run asks, in order (S43: FR04, FR05, FR06): the two
notices, the download folder of a new library, the browser components."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from memanga.gui.quick.core import first_run as steps
from memanga.gui.quick.core.browser_install import SKIP_KEY
from memanga.gui.quick.core.download_location import CONFIRMED_KEY


class Config:
    def __init__(self, values=None, notice=None):
        self.values = dict(values or {})
        self.validation_notice = notice

    def get(self, key, default=None):
        return self.values.get(key, default)


# 1
@pytest.mark.parametrize("recovery", [None, "The state was restored from a backup."])
@pytest.mark.parametrize("validation", [None, "Some settings are not valid."])
@pytest.mark.parametrize("values, folder", [
    ({}, True),
    ({"manga": []}, True),
    ({"manga": [{"title": "Dandadan"}]}, False),
    ({CONFIRMED_KEY: True}, False),
])
def test_the_plan_holds_what_applies_in_order(recovery, validation, values, folder):
    config = Config(values, validation)
    state = SimpleNamespace(recovery_notice=recovery)

    plan = steps.plan(config, state)

    expected = ([steps.RECOVERY] if recovery else []) + ([steps.VALIDATION] if validation else [])
    expected += [steps.FOLDER] if folder else []
    assert plan == expected + [steps.BROWSERS]


def test_the_plan_without_config_or_state():
    assert steps.plan(None, None) == [steps.BROWSERS]


def test_notice_texts():
    config = Config(notice="Some settings are not valid.")
    state = SimpleNamespace(recovery_notice="Restored.")
    assert steps.notice_text(config, state, steps.RECOVERY) == "Restored."
    assert steps.notice_text(config, state, steps.VALIDATION) == "Some settings are not valid."
    assert steps.notice_text(config, state, steps.FOLDER) == ""
    assert steps.notice_text(None, None, steps.RECOVERY) == ""


@pytest.mark.parametrize("installed, skipped, asked", [
    (False, False, True),
    (False, True, False),
    (True, False, False),
    (None, False, False),
])
def test_the_browser_question_is_asked_when_known_missing_and_not_skipped(
        installed, skipped, asked):
    config = Config({SKIP_KEY: skipped})
    assert steps.should_ask_browsers(config, installed) is asked
    assert steps.should_ask_browsers(None, installed) is (installed is False)


def test_the_failure_detail_is_cut_as_the_widget_cuts_it():
    assert steps.failure_detail("  boom\n") == "boom"
    assert steps.failure_detail("") == "unknown error"
    assert steps.failure_detail(None) == "unknown error"
    assert len(steps.failure_detail("x" * 5000)) == steps.DETAIL_CHARS == 1200


def test_the_texts_are_the_widget_texts():
    # The question the earlier interface asked, kept as its text.
    assert steps.BROWSER_PROMPT_TEXT == (
        "Some sources need Firefox and Chromium browser components to load their pages.\n\n"
        "Download them now? (about 250 MB, needs internet)\n\n"
        "If you skip, MeManga opens right away. Sources that don't need a browser, such "
        "as MangaDex, work as usual; sources that do need one will fail until the "
        "components are installed. You can install them later in Settings → Advanced.")
    assert steps.FAILED_TEXT.startswith("Browser installation failed.\n\n")
    assert steps.FAILED_TEXT.endswith("playwright install firefox chromium")
    assert "--- details ---" not in steps.FAILED_TEXT
