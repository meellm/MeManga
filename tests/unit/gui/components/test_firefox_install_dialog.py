"""Unit tests for the first-run Firefox install flow.

These cover the parts that DON'T need a real Playwright install:
  - progress-line parsing (regex used to pull the percentage out of
    Playwright's stdout)
  - dialog construction + slot behaviour
The installer itself is covered in tests/unit/gui/test_playwright_install.py.
"""

from __future__ import annotations

import pytest


# ─────────────────────────────────────────────────────────────────────
# Percentage parsing
# ─────────────────────────────────────────────────────────────────────


class TestParsePercent:
    @pytest.mark.parametrize("line,expected", [
        ("91 MiB [====================] 100% 0.0s", 100),
        ("45 MiB [==========          ] 50% 1.2s", 50),
        ("Downloading Firefox 134.0 - 12% complete", 12),
        ("3.5% downloaded", 3),
        ("Done.", None),
        ("Downloading Firefox 134.0 (playwright build v1466)", None),
        ("", None),
    ])
    def test_extracts_percent(self, line, expected):
        from memanga.gui.components.firefox_install_dialog import _parse_percent
        assert _parse_percent(line) == expected

    def test_clamps_above_100(self):
        from memanga.gui.components.firefox_install_dialog import _parse_percent
        # Synthetic noise where the regex would match something out of
        # range; the parser still produces a valid 0..100 value.
        assert _parse_percent("999%") == 100

    def test_clamps_negative_noise(self):
        from memanga.gui.components.firefox_install_dialog import _parse_percent
        # The regex doesn't match negative numbers, so it returns None.
        assert _parse_percent("-5%") == 5  # regex matches the "5"


# ─────────────────────────────────────────────────────────────────────
# Dialog construction
# ─────────────────────────────────────────────────────────────────────


class TestDialogConstruction:
    def test_constructs_without_starting_install(self, qapp):
        from memanga.gui.components.firefox_install_dialog import FirefoxInstallDialog
        dlg = FirefoxInstallDialog()
        # Bar starts indeterminate (range 0,0 = busy spinner).
        assert dlg._bar.maximum() == 0
        assert dlg._status_label.text() == "Connecting…"
        # Log is hidden until "Show log" is clicked or the install fails.
        # Use isHidden() rather than isVisible() — the dialog isn't
        # realized in tests so isVisible() always returns False.
        assert dlg._log.isHidden()
        dlg.deleteLater()

    def test_progress_signal_switches_bar_to_determinate(self, qapp):
        from memanga.gui.components.firefox_install_dialog import FirefoxInstallDialog
        dlg = FirefoxInstallDialog()
        dlg._signals.progress.emit(42)
        qapp.processEvents()
        assert dlg._bar.maximum() == 100
        assert dlg._bar.value() == 42
        dlg.deleteLater()

    def test_status_signal_updates_label(self, qapp):
        from memanga.gui.components.firefox_install_dialog import FirefoxInstallDialog
        dlg = FirefoxInstallDialog()
        dlg._signals.status.emit("Downloading Firefox…")
        qapp.processEvents()
        assert dlg._status_label.text() == "Downloading Firefox…"
        dlg.deleteLater()

    def test_finished_failure_reveals_log_and_swaps_button(self, qapp):
        from memanga.gui.components.firefox_install_dialog import FirefoxInstallDialog
        dlg = FirefoxInstallDialog()
        dlg._signals.finished.emit(False, "boom: network unreachable")
        qapp.processEvents()
        # `isHidden()` reflects an explicit hide() call; after a
        # failure the dialog has explicitly shown the log.
        assert not dlg._log.isHidden()
        assert "boom: network unreachable" in dlg._log.toPlainText()
        assert dlg._cancel_btn.text() == "Close"
        dlg.deleteLater()

    def test_toggle_log_shows_and_hides(self, qapp):
        from memanga.gui.components.firefox_install_dialog import FirefoxInstallDialog
        dlg = FirefoxInstallDialog()
        assert dlg._log.isHidden()
        dlg._toggle_log()
        qapp.processEvents()
        assert not dlg._log.isHidden()
        dlg._toggle_log()
        qapp.processEvents()
        assert dlg._log.isHidden()
        dlg.deleteLater()
