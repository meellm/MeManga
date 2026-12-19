"""The browser installer's plain parts: a line's percentage and step, the
probe's answer, an error's first line."""

from __future__ import annotations

import pytest

from memanga.gui.quick.core.browser_install import (NO_DETAIL, first_line, installed_from,
                                                    percent_of, status_of)


# 1
@pytest.mark.parametrize("line, percent", [
    ("91 MiB [====================] 100% 0.0s", 100),
    ("|■■■■■■■■                | 31% of 91.3 MiB", 31),
    ("45.7%", 45),
    ("Downloading Firefox 131.0 (playwright build v1463)", None),
    ("", None),
    ("120%", 100),
])
def test_percent_of_a_line(line, percent):
    assert percent_of(line) == percent


# 2
@pytest.mark.parametrize("line, step", [
    ("Downloading Firefox 131.0 (playwright build v1463) from https://cdn.test", "Downloading Firefox…"),
    ("Downloading Chromium 130.0.6723.31 (playwright build v1140)", "Downloading Chromium…"),
    ("Extracting archive", "Extracting…"),
    ("Firefox 131.0 downloaded to /cache/firefox-1463", "Finalizing…"),
    ("chromium is already installed", "Finalizing…"),
    ("|■■■■ | 20% of 80 MiB", ""),
    ("", ""),
])
def test_status_of_a_line(line, step):
    assert status_of(line) == step


@pytest.mark.parametrize("result, installed", [
    ({"browsers": {"status": "ok", "installed": {"firefox": True, "chromium": True}}}, True),
    ({"browsers": {"status": "ok", "installed": {"firefox": True, "chromium": False}}}, False),
    ({"browsers": {"status": "ok", "installed": {}}}, False),
    ({"browsers": {"status": "playwright_missing", "installed": {}}}, False),
    ({"browsers": {"status": "error", "installed": {}}}, None),
    ({}, None),
    (None, None),
])
def test_installed_from_the_probe(result, installed):
    assert installed_from(result) is installed


def test_first_line_of_an_error():
    assert first_line("\n  exit 1: no space left\nmore") == "exit 1: no space left"
    assert first_line("") == NO_DETAIL
    assert first_line(None) == NO_DETAIL
