"""Markers for the desktop GUI unit tests.

Every test under ``tests/unit/gui`` is marked ``gui`` automatically so
contributors can run the non-GUI suite with ``pytest -m "not gui"`` or
select only GUI unit tests with ``pytest -m gui``. The default run and
CI shards keep running these tests as before.
"""

from __future__ import annotations

from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def pytest_collection_modifyitems(config, items):
    for item in items:
        if Path(item.path).resolve().is_relative_to(HERE):
            item.add_marker(pytest.mark.gui)
