"""The General tab's settings as data (S28: ST05, ST06, ST07, ST08, ST09,
MO07): loading, the directory check, the template's correction, the file
name preview and the Kindle notice. Ports the General-tab tests of
``pages/test_pages.py::TestSettingsPage`` that concern the values."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from memanga.gui.quick.core import settings_fields as sf
from memanga.gui.quick.core import settings_general as general

from .test_settings_fields import DEFAULTS, Config

TODAY = date(2026, 12, 9)


class GeneralConfig(Config):
    """The fake config with the properties the General fields read."""

    def __init__(self, data=None, home="/srv/reader"):
        base = {**DEFAULTS, "delivery": {**DEFAULTS["delivery"], "mode": "local",
                                         "naming_template": general.DEFAULT_TEMPLATE}}
        super().__init__(data if data is not None else base)
        self.home = home

    @property
    def download_dir(self):
        value = self.get("delivery.download_dir") or "~/downloads"
        return value.replace("~", self.home, 1) if value.startswith("~") else value

    @property
    def output_format(self):
        value = self.get("delivery.output_format")
        return value if value in general.FORMATS else "pdf"

    @property
    def delivery_mode(self):
        return self.get("delivery.mode", "local")

    @property
    def delivery(self):
        return SimpleNamespace(naming_template=self.get("delivery.naming_template",
                                                        general.DEFAULT_TEMPLATE))


FIELDS = {field.key: field for field in general.FIELDS}


# 5
def test_fields_load_from_the_config():
    config = GeneralConfig()
    config.set("delivery.download_dir", "~/Manga")
    config.set("gui.max_concurrent_downloads", 12)
    config.set("mangadex.data_saver", True)
    assert sf.load(config, FIELDS) == {
        "download_dir": "/srv/reader/Manga", "output_format": "pdf", "data_saver": True,
        "max_concurrent": 8, "naming_template": general.DEFAULT_TEMPLATE,
        "native_title_bar": False}
    config.set("gui.max_concurrent_downloads", 0)
    assert sf.load(config, FIELDS)["max_concurrent"] == 1
    config.set("gui.max_concurrent_downloads", "many")
    assert sf.load(config, FIELDS)["max_concurrent"] == 2
    # A format of another case is read as its lower case; an unknown one is a PDF.
    shouting = SimpleNamespace(output_format="EPUB")
    assert FIELDS["output_format"].load(shouting) == "epub"
    assert sf.typed(FIELDS["output_format"], "docx") == "pdf"


# 6
def test_directory_problem(tmp_path):
    a_file = tmp_path / "notes.txt"
    a_file.write_text("x", encoding="utf-8")
    assert general.directory_problem("") == "Choose a download directory."
    assert general.directory_problem("   ") == "Choose a download directory."
    assert general.directory_problem(str(a_file)) == (
        "This is a file, not a folder. Choose a folder.")
    assert general.directory_problem(str(tmp_path)) == ""
    assert general.directory_problem(str(tmp_path / "new" / "folder")) == ""


def test_a_folder_that_cannot_be_made_or_written_is_refused(tmp_path, monkeypatch):
    # As the first run refuses it (memanga doctor's check).
    from memanga import doctor

    a_file = tmp_path / "notes.txt"
    a_file.write_text("x", encoding="utf-8")
    under_a_file = a_file / "Manga"
    assert general.directory_access_problem(str(under_a_file)) == (
        f"Download directory does not exist and cannot be created under {a_file}")
    assert general.directory_access_problem(str(tmp_path / "new")) == ""
    monkeypatch.setattr(doctor, "_probe_writable", lambda directory: "Permission denied")
    assert general.directory_access_problem(str(tmp_path)) == (
        "Download directory is not writable: Permission denied")
    assert general.directory_access_problem(str(tmp_path / "new")) == (
        f"Download directory does not exist and cannot be created under {tmp_path}")


def test_only_a_changed_folder_is_asked_whether_it_can_be_used(tmp_path):
    # A saved folder that stopped being usable (a drive taken away) does
    # not block saving other settings; choosing one that cannot be used
    # is refused, and so is any folder when nothing saved is given.
    a_file = tmp_path / "notes.txt"
    a_file.write_text("x", encoding="utf-8")
    gone, fine = str(a_file / "Manga"), str(tmp_path / "Manga")
    fields = {"download_dir": FIELDS["download_dir"]}
    assert sf.check({"download_dir": gone}, fields, {"download_dir": gone}) == {}
    reason = f"Download directory does not exist and cannot be created under {a_file}"
    assert sf.check({"download_dir": gone}, fields, {"download_dir": fine}) == {
        "download_dir": reason}
    assert sf.check({"download_dir": gone}, fields) == {"download_dir": reason}
    assert sf.check({"download_dir": fine}, fields, {"download_dir": gone}) == {}


# 7
def test_normalise_directory_expands_the_home_mark(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    value, note = general.normalise_directory("  ~/Manga  ")
    assert Path(value) == tmp_path / "Manga" and note == ""


# 8
@pytest.mark.parametrize(("text", "saved", "replaced"), [
    ("", general.DEFAULT_TEMPLATE, True),
    ("   ", general.DEFAULT_TEMPLATE, True),
    ("{source} {date}", general.DEFAULT_TEMPLATE, True),
    (" {title} ", "{title}", False),
    ("Ch {chapter}", "Ch {chapter}", False),
    ("{title}/{chapter}", "{title}/{chapter}", False),
])
def test_normalise_template(text, saved, replaced):
    value, note = general.normalise_template(text)
    assert value == saved
    assert note == (general.TEMPLATE_REPLACED if replaced else "")


# 9
def test_preview_uses_the_sample_and_the_format():
    assert general.preview(general.DEFAULT_TEMPLATE, "pdf", TODAY) == (
        "Chainsaw Man - Chapter 0001.000.pdf")
    assert general.preview("{title}/{chapter} ({source}, {date})", "cbz", TODAY) == (
        "Chainsaw Man/0001.000 (mangadex.org, 2026-12-09).cbz")
    assert general.preview("{author} v{volume}", "epub", TODAY) == "Tatsuki Fujimoto v1.epub"
    assert general.preview("  ", "zip", TODAY) == "Chainsaw Man - Chapter 0001.000.zip"


# 10
@pytest.mark.parametrize("template", ["{unknown}", "{title", "Ch } {chapter}", "{0}"])
def test_preview_of_a_template_that_cannot_be_formatted_shows_it_raw(template):
    assert general.preview(template, "pdf", TODAY) == f"{template}.pdf"


# 11
def test_kindle_notice_only_for_email_delivery_and_refused_formats():
    assert general.kindle_notice("local", "cbz") == ""
    assert general.kindle_notice("email", "pdf") == ""
    assert general.kindle_notice("email", "epub") == ""
    assert general.kindle_notice("email", "cbz") == (
        "CBZ files can't be sent to Kindle; only PDF and EPUB can. Chapters will be saved "
        "but not sent to Kindle; choose PDF or EPUB to send them.")
    assert general.kindle_notice("email", "png").startswith(
        "Image folders (PNG) can't be sent to Kindle")


# S45 6
def test_the_system_title_bar_field_is_off_unless_set():
    config = GeneralConfig()
    assert "native_title_bar" not in config.data.get("gui", {})
    assert sf.load(config, FIELDS)["native_title_bar"] is False
    config.set("gui.native_title_bar", True)
    assert sf.load(config, FIELDS)["native_title_bar"] is True
    assert FIELDS["native_title_bar"].path == "gui.native_title_bar"


def test_register_adds_the_fields_once():
    general.register()
    general.register()
    assert all(sf.FIELDS[field.key] is field for field in general.FIELDS)
    assert {field.tab for field in general.FIELDS} == {"general"}
