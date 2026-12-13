"""Writes to one series' config entry: saved, or put back in memory when
the save fails."""

from __future__ import annotations

from memanga.gui.quick.core.entries import write_entry


def _entry(config, title):
    return next(m for m in config.get("manga") if m["title"] == title)


# 1
def test_values_are_set_and_saved(config, monkeypatch):
    config.set("manga", [{"title": "Alpha", "status": "plan"}])
    saves = []
    monkeypatch.setattr(config, "save", lambda: saves.append(1))
    assert write_entry(config, "Alpha", {"status": "reading", "mode": "manual"}) is None
    assert _entry(config, "Alpha") == {"title": "Alpha", "status": "reading", "mode": "manual"}
    assert saves == [1]


# 2
def test_a_failed_save_puts_the_old_values_back(config, monkeypatch):
    config.set("manga", [{"title": "Alpha", "status": "plan"}])

    def fail():
        raise OSError("disk full")

    monkeypatch.setattr(config, "save", fail)
    error = write_entry(config, "Alpha", {"status": "reading", "send_to_kindle": True})
    assert isinstance(error, OSError)
    # The key that did not exist before is removed again.
    assert _entry(config, "Alpha") == {"title": "Alpha", "status": "plan"}


# 3
def test_an_unknown_title_is_a_lookup_error(config, monkeypatch):
    config.set("manga", [{"title": "Alpha"}])
    saves = []
    monkeypatch.setattr(config, "save", lambda: saves.append(1))
    error = write_entry(config, "Beta", {"status": "reading"})
    assert isinstance(error, LookupError)
    assert saves == []
    assert _entry(config, "Alpha") == {"title": "Alpha"}
