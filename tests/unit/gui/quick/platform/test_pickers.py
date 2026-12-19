"""The pickers behind one interface: the fake hands out answers and
records the calls; the native one allows one picker at a time, starts in
an existing folder and returns "" when cancelled. No test opens a native
dialog: the dialog class is replaced."""

from __future__ import annotations

from pathlib import Path

from memanga.gui.quick.platform.pickers import NativePickers, start_folder
from quick_fakes import FakePickers


class FakeDialog:
    """Records what the picker set; ``exec`` runs ``during`` (if any) and
    returns ``accept``."""

    made: list = []
    during = None
    accept = 1
    chosen = ["/chosen/folder"]

    def __init__(self, parent, title, start):
        self.parent, self.title, self.start = parent, title, start
        self.calls = []
        self.deleted = False
        FakeDialog.made.append(self)

    def __getattr__(self, name):
        def record(*args):
            self.calls.append((name, args))
        return record

    def windowHandle(self):  # noqa: N802 (Qt's name)
        return None

    def exec(self):
        if FakeDialog.during is not None:
            FakeDialog.during()
        return FakeDialog.accept

    def selectedFiles(self):  # noqa: N802 (Qt's name)
        return list(FakeDialog.chosen)

    def deleteLater(self):  # noqa: N802 (Qt's name)
        self.deleted = True


def _reset():
    FakeDialog.made = []
    FakeDialog.during = None
    FakeDialog.accept = 1
    FakeDialog.chosen = ["/chosen/folder"]


# 1
def test_fake_pickers_hand_out_answers_in_order_and_record_calls():
    pickers = FakePickers(["/a", "/b.json"])
    assert pickers.choose_folder("Folder", "/start") == "/a"
    assert pickers.open_file("Open", "/x", "JSON (*.json)") == "/b.json"
    assert pickers.save_file("Save") == ""
    assert pickers.calls == [("folder", "Folder", "/start", ""),
                             ("open", "Open", "/x", "JSON (*.json)"),
                             ("save", "Save", "", "")]


# 2
def test_the_native_picker_refuses_a_second_call_while_open(qapp):
    from PySide6.QtCore import QDir

    _reset()
    pickers = NativePickers(dialog_class=FakeDialog)
    inner = []
    FakeDialog.during = lambda: inner.append(pickers.choose_folder("Again"))
    try:
        assert pickers.choose_folder("Select") == QDir.toNativeSeparators("/chosen/folder")
        assert inner == [""]
        assert len(FakeDialog.made) == 1  # the second call built no dialog
        FakeDialog.during = None
        assert pickers.choose_folder("Select") != ""  # open again after the first closed
        made = FakeDialog.made[-1]
        assert made.deleted is True
        names = [name for name, _args in made.calls]
        assert names[:2] == ["setFileMode", "setOption"]
        assert "setWindowModality" in names
    finally:
        _reset()


# 3
def test_the_start_folder_falls_back_to_an_existing_parent(qapp, tmp_path):
    _reset()
    folder = tmp_path / "manga"
    folder.mkdir()
    pickers = NativePickers(dialog_class=FakeDialog)
    pickers.choose_folder("Select", str(folder / "not" / "there"))
    assert FakeDialog.made[-1].start == str(folder)
    pickers.choose_folder("Select", str(folder))
    assert FakeDialog.made[-1].start == str(folder)
    pickers.choose_folder("Select", "")
    assert FakeDialog.made[-1].start == str(Path.home())
    pickers.save_file("Save", str(folder / "list.json"))
    assert FakeDialog.made[-1].start == str(folder / "list.json")
    assert start_folder("   ") == str(Path.home())
    _reset()


# 4
def test_cancel_returns_an_empty_path(qapp):
    _reset()
    FakeDialog.accept = 0
    pickers = NativePickers(dialog_class=FakeDialog)
    try:
        assert pickers.choose_folder("Select") == ""
        assert pickers.open_file("Open", "", "JSON (*.json)") == ""
        assert FakeDialog.made[-1].deleted is True
        assert ("setNameFilter", ("JSON (*.json)",)) in FakeDialog.made[-1].calls
    finally:
        _reset()
