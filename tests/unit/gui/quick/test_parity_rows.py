"""The feature record in ``parity_rows.py`` is complete and points at real
tests: every row of the interface has a test or a reason it has none, and
every named test exists. The reader has no tolerance for loss: each of its
rows has a test of its logic and one of its view or view model.

The files are read with ``ast``; nothing is imported from them."""

from __future__ import annotations

import ast
from functools import cache
from pathlib import Path

import pytest

from .parity_rows import ROWS

ROOT = Path(__file__).resolve().parents[4]
QUICK = "tests/unit/gui/quick/"
QML = "tests/qml/"

# Every row, written out. A row leaves only with its feature.
FIXED_IDS = (
    "SH01 SH02 SH03 SH04 SH05 SH06 SH07 SH08 SH09 SH10 SH11 SH12 SH13 SH14 SH15 SH16 "
    "SH17 SH18 SH19 SH20 SH21 SH22 SH23 SH24 SH25 SH26 SH27 SH28 SH29 SH30 SH31 "
    "FR01 FR02 FR03 FR04 FR05 FR06 FR07 FR08 FR09 "
    "LB01 LB02 LB03 LB04 LB05 LB06 LB07 LB08 LB09 LB10 LB11 LB12 LB13 LB14 LB15 LB16 LB17 "
    "DT01 DT02 DT03 DT04 DT05 DT06 DT07 DT08 DT09 DT10 DT11 DT12 DT13 DT14 DT15 DT16 "
    "DT17 DT18 DT19 DT20 DT21 DT22 DT23 DT24 DT25 DT26 DT27 DT28 DT29 "
    "DG01 DG02 DG03 DG04 DG05 "
    "SR01 SR02 SR03 SR04 SR05 SR06 SR07 SR08 SR09 "
    "DL01 DL02 DL03 DL04 DL05 DL06 DL07 DL08 DL09 DL10 DL11 DL12 "
    "SO01 SO02 SO03 SO04 SO05 SO06 SO07 "
    "NT01 NT02 NT03 NT04 "
    "ST01 ST02 ST03 ST04 ST05 ST06 ST07 ST08 ST09 ST10 ST11 ST12 ST13 ST14 ST15 ST16 "
    "ST17 ST18 ST19 ST20 ST21 ST22 ST23 ST24 ST25 ST26 ST27 ST28 ST29 ST30 ST31 "
    "TR01 TR02 TR03 TR04 TR05 TR06 TR07 TR08 TR09 "
    "RD01 RD02 RD03 RD04 RD05 RD06 RD07 RD08 RD09 RD10 RD11 RD12 RD13 RD14 RD15 RD16 "
    "RD17 RD18 RD19 RD20 RD21 RD22 RD23 RD24 RD25 RD26 RD27 RD28 RD29 RD30 RD31 RD32 "
    "RD33 RD34 RD35 RD36 RD37 RD38 RD39 RD40 RD41 RD42 RD43 RD44 RD45 RD46 RD47 RD48 "
    "RD49 RD50 RD51 RD52 RD53 RD54 RD55 RD56 RD57 RD58 RD59 RD60 "
    "KB01 KB02 KB03 KB04 KB05 KB06 "
    "A11Y01 A11Y02 A11Y03 A11Y04 A11Y05 "
    "TH01 TH02 TH03 "
    "MO01 MO02 MO03 MO04 MO05 MO06 MO07 MO08"
).split()

# Rows that may give a reason instead of tests: the ones dropped or never
# a feature, and the two start-up rows whose code runs before any window.
MAY_GIVE_A_REASON = {"SH30", "SH31", "LB09", "DL12", "SO07", "RD60", "FR01", "FR07"}


def _tests():
    for row, value in ROWS.items():
        if not isinstance(value, str):
            for node in value:
                yield row, node


@cache
def _defined(path: str) -> frozenset[str]:
    """``name`` and ``Class::name`` of every function in the file."""
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.ClassDef):
            names.update(f"{node.name}::{item.name}" for item in node.body
                         if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)))
    return frozenset(names)


def _is_view_test(node: str) -> bool:
    path = node.split("::", 1)[0]
    return path.startswith(QML) or path.rsplit("/", 1)[-1].endswith("_vm.py")


def test_every_row_is_there_and_no_other():
    assert len(FIXED_IDS) == 245
    assert len(set(FIXED_IDS)) == 245
    assert list(ROWS) == FIXED_IDS


def test_the_record_names_no_planning_document():
    text = (ROOT / QUICK / "parity_rows.py").read_text(encoding="utf-8").lower()
    for word in ("design", "matrix", "slice"):
        assert word not in text


@pytest.mark.parametrize("row", FIXED_IDS)
def test_a_row_has_tests_or_an_allowed_reason(row):
    value = ROWS[row]
    if isinstance(value, str):
        assert value.strip()
        assert row in MAY_GIVE_A_REASON
    else:
        assert isinstance(value, tuple) and value
        assert len(set(value)) == len(value)


def test_every_named_test_exists():
    missing = []
    for row, node in _tests():
        path, _, name = node.partition("::")
        if not path.startswith("tests/") or not path.endswith(".py") or not name:
            missing.append(f"{row}: {node}")
        elif not (ROOT / path).is_file() or name not in _defined(path):
            missing.append(f"{row}: {node}")
        elif not name.rsplit("::", 1)[-1].startswith("test_"):
            missing.append(f"{row}: {node}")
    assert missing == []


def test_every_reader_row_is_tested_at_both_levels():
    gaps = []
    for row in FIXED_IDS:
        if not row.startswith("RD"):
            continue
        nodes = ROWS[row]
        if isinstance(nodes, str):
            gaps.append(f"{row}: a reason")
            continue
        if not any(node.startswith(QUICK) for node in nodes):
            gaps.append(f"{row}: no logic test")
        if row != "RD60" and not any(_is_view_test(node) for node in nodes):
            gaps.append(f"{row}: no view or view-model test")
    assert gaps == []
