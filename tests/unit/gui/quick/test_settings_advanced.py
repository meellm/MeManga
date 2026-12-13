"""The Advanced tab's settings as data (S31: ST18, ST20, ST21, ST22):
loading, the refused time, threshold and command, the hints and the
names of the scheduler's answers. Ports the value tests of the widget's
scheduled-check, network, partial and post-processing groups in
``pages/test_pages.py::TestSettingsPage``."""

from __future__ import annotations

import pytest

from memanga.cron import ScheduleResult, ScheduleStatus
from memanga.gui.network_status import PROBE_ENDPOINTS
from memanga.gui.quick.core import settings_advanced as advanced
from memanga.gui.quick.core import settings_fields as sf

from .test_settings_fields import Config

FIELDS = {field.key: field for field in advanced.FIELDS}


def _draft(config=None, **changes):
    draft = sf.load(config or Config(), FIELDS)
    draft.update(changes)
    return draft


# 8
def test_fields_load_from_the_config():
    config = Config()
    assert sf.load(config, FIELDS) == {
        "cron_enabled": False, "cron_time": "06:00", "network_check": True,
        "cover_fallback": True, "search_counts": True, "partial_enabled": True,
        "partial_threshold": 5, "post_enabled": False, "post_command": "", "post_fail": False,
        "cover_cache_max_mb": 200}
    config.set("cron.time", 1080)  # an unquoted 18:00 in YAML
    config.set("cron.enabled", "yes")  # not a real switch
    config.set("partial_chapters.threshold_percent", 7.6)
    config.set("delivery.post_processing", {"enabled": True, "command": "notify {title}",
                                            "fail_on_error": True})
    config.set("gui.network_check", False)
    loaded = sf.load(config, FIELDS)
    assert (loaded["cron_time"], loaded["cron_enabled"], loaded["partial_threshold"]) == (
        "18:00", False, 8)
    assert (loaded["post_enabled"], loaded["post_command"], loaded["post_fail"]) == (
        True, "notify {title}", True)
    assert loaded["network_check"] is False
    config.set("partial_chapters.threshold_percent", "lots")
    assert sf.load(config, FIELDS)["partial_threshold"] == 5
    config.set("partial_chapters.threshold_percent", 250)
    assert sf.load(config, FIELDS)["partial_threshold"] == 5


# 9
def test_a_bad_time_refuses_the_save_only_while_enabled():
    assert sf.check(_draft(cron_time="25:00"), FIELDS) == {}
    assert sf.check(_draft(cron_enabled=True, cron_time="25:00"), FIELDS) == {
        "cron_time": advanced.BAD_TIME}
    assert sf.check(_draft(cron_enabled=True, cron_time=""), FIELDS) == {
        "cron_time": advanced.BAD_TIME}
    assert sf.check(_draft(cron_enabled=True, cron_time=" 7:05 "), FIELDS) == {}


def test_the_time_is_written_as_hh_mm():
    config = Config()
    values, notes = sf.prepare(_draft(cron_enabled=True, cron_time=" 7:05 "), FIELDS)
    assert notes == []
    sf.write(config, values, FIELDS)
    assert (config.get("cron.enabled"), config.get("cron.time")) == (True, "07:05")


# 30 (S32: the value part)
def test_the_cache_limit_loads_held_to_its_range_and_refuses_out_of_range():
    config = Config()
    config.set("gui.cover_cache_max_mb", 5)
    assert sf.load(config, FIELDS)["cover_cache_max_mb"] == advanced.CACHE_LOW
    config.set("gui.cover_cache_max_mb", "big")
    assert sf.load(config, FIELDS)["cover_cache_max_mb"] == advanced.CACHE_DEFAULT
    assert sf.check(_draft(cover_cache_max_mb="500"), FIELDS) == {}
    assert sf.check(_draft(cover_cache_max_mb=advanced.CACHE_HIGH + 1), FIELDS) == {
        "cover_cache_max_mb": advanced.BAD_CACHE_LIMIT}
    assert sf.check(_draft(cover_cache_max_mb="9"), FIELDS) == {
        "cover_cache_max_mb": advanced.BAD_CACHE_LIMIT}
    assert sf.check(_draft(cover_cache_max_mb="lots"), FIELDS) == {
        "cover_cache_max_mb": sf.NOT_A_NUMBER}
    values, _notes = sf.prepare(_draft(cover_cache_max_mb=" 750 "), FIELDS)
    sf.write(config, values, FIELDS)
    assert config.get("gui.cover_cache_max_mb") == 750


# 10
def test_threshold_range():
    assert sf.check(_draft(partial_threshold="0"), FIELDS) == {}
    assert sf.check(_draft(partial_threshold=100), FIELDS) == {}
    assert sf.check(_draft(partial_threshold="101"), FIELDS) == {
        "partial_threshold": advanced.BAD_THRESHOLD}
    assert sf.check(_draft(partial_threshold=-1), FIELDS) == {
        "partial_threshold": advanced.BAD_THRESHOLD}
    assert sf.check(_draft(partial_threshold="half"), FIELDS) == {
        "partial_threshold": sf.NOT_A_NUMBER}


# 11
def test_an_empty_command_refuses_the_save_only_while_enabled():
    assert sf.check(_draft(post_command="  "), FIELDS) == {}
    assert sf.check(_draft(post_enabled=True, post_command="  "), FIELDS) == {
        "post_command": advanced.NO_COMMAND}
    config = Config()
    values, _notes = sf.prepare(_draft(post_enabled=True, post_command=" notify {title} ",
                                       post_fail=True, partial_threshold="12"), FIELDS)
    sf.write(config, values, FIELDS)
    assert config.get("delivery.post_processing") == {
        "enabled": True, "command": "notify {title}", "fail_on_error": True}
    assert config.get("partial_chapters.threshold_percent") == 12


# 12
def test_schedule_hints():
    assert advanced.schedule_hint(True) == (
        "Checks your library every day at this time, also while MeManga is closed.")
    assert advanced.schedule_hint(False).startswith(
        "Checks your library every day at this time while MeManga is open.")
    assert "cannot" not in advanced.schedule_hint(False) + advanced.schedule_hint(True)


def test_network_hint():
    config = Config()
    hosts = ", ".join(f"{host}:{port}" for host, port in PROBE_ENDPOINTS)
    assert advanced.network_hint(config) == (
        "Shows an offline banner and pauses checks while offline. Every 30 seconds a "
        f"connection is opened (no data sent) to the first reachable of {hosts}. Your own "
        "hosts can be set with gui.network_check_hosts in config.yaml (used after a restart).")
    config.set("gui.network_check_hosts", ["probe.example:443", "broken"])
    text = advanced.network_hint(config)
    assert "first reachable of probe.example:443." in text
    assert "Ignored entries that are not host:port: broken." in text
    config.set("gui.network_check_hosts", ["broken"])
    text = advanced.network_hint(config)
    assert advanced.NETWORK_NONE in text
    assert "broken" in text


# 13
@pytest.mark.parametrize(("windows", "names"), [
    (False, {"installed": "Cron installed", "none": "No cron found",
             "unreadable": "Could not read the crontab; nothing changed",
             "set": "Cron: daily at 18:00", "setup": "Cron setup failed",
             "removed": "Cron removed", "gone": "No managed cron found",
             "removal": "Cron removal failed"}),
    (True, {"installed": "Task installed", "none": "No task found",
            "unreadable": "Could not read the scheduled tasks; nothing changed",
            "set": "Task: daily at 18:00", "setup": "Task setup failed",
            "removed": "Task removed", "gone": "No scheduled task found",
            "removal": "Task removal failed"}),
])
def test_schedule_texts(windows, names):
    def result(status, unmanaged=()):
        return ScheduleResult(status=status, windows=windows, unmanaged=unmanaged)

    text = advanced.schedule_text
    assert text(result(ScheduleStatus.INSTALLED), "status") == (names["installed"], "accent")
    assert text(result(ScheduleStatus.NOT_FOUND), "status") == (names["none"], "amber")
    assert text(result(ScheduleStatus.UNREADABLE), "status") == (
        "The schedule could not be read", "red")
    assert text(result(ScheduleStatus.INSTALLED, ("old line",)), "status") == (
        names["installed"] + advanced.UNMANAGED_STATUS, "amber")
    assert text(result(ScheduleStatus.NOT_FOUND, ("old line",)), "status") == (
        names["none"] + advanced.UNMANAGED_STATUS, "amber")
    assert text(result(ScheduleStatus.INSTALLED), "install", "18:00") == (names["set"],
                                                                          "accent")
    assert text(result(ScheduleStatus.INSTALLED, ("old line",)), "install", "18:00") == (
        advanced.UNMANAGED_INSTALL, "amber")
    for action in ("install", "remove"):
        assert text(result(ScheduleStatus.UNREADABLE), action) == (names["unreadable"], "red")
    assert text(result(ScheduleStatus.FAILED), "install") == (names["setup"], "red")
    assert text(result(ScheduleStatus.UNSUPPORTED), "install") == (names["setup"], "red")
    assert text(result(ScheduleStatus.REMOVED), "remove") == (names["removed"], "accent")
    assert text(result(ScheduleStatus.NOT_FOUND), "remove") == (names["gone"], "ink3")
    assert text(result(ScheduleStatus.FAILED), "remove") == (names["removal"], "red")
