"""
Reader toolbar and View options: reading direction, the option
hierarchy (series, then global, then built-in), strip width and page gap,
first page alone, the toolbar built once per reader, icon zoom buttons and
the short on-screen notice.
"""

import io
import zipfile
from pathlib import Path

import pytest

PORTRAIT = (400, 600)


def _jpg(size) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, "JPEG")
    return buf.getvalue()


def _stage(app_window, tmp_path, manga, sizes, chapters=("1",),
           missing=()):
    """Downloaded chapters of *manga* (in the library), each with pages
    of *sizes*; chapters in *missing* are recorded but have no file."""
    entries = [m for m in app_window.config.get("manga", []) or []
               if m.get("title") != manga["title"]]
    app_window.config.set("manga", entries + [dict(manga)])
    title = manga["title"]
    dl = Path(app_window.config.download_dir) / title
    dl.mkdir(parents=True, exist_ok=True)
    for chapter in chapters:
        if chapter not in missing:
            out = tmp_path / f"{title}-{chapter}.cbz"
            with zipfile.ZipFile(out, "w") as zf:
                for i, size in enumerate(sizes):
                    zf.writestr(f"page{i:03d}.jpg", _jpg(size))
            (dl / f"{title} - Chapter {chapter}.cbz").write_bytes(
                out.read_bytes())
        app_window.app_state.add_downloaded_chapter(title, chapter)
    return title


def _laid_out(qtbot, reader):
    qtbot.wait(reader.RESIZE_DEBOUNCE_MS + 80)
    qtbot.waitUntil(
        lambda: (not reader._relayout_timer.isActive()
                 and reader._layout_viewport
                 == reader._layout_viewport_size()),
        timeout=5000)


def _open(app_window, qapp, qtbot, manga, chapter="1"):
    app_window.show()
    app_window.show_page("reader", manga=manga, chapter=chapter)
    qapp.processEvents()
    reader = app_window._pages["reader"]
    _laid_out(qtbot, reader)
    return reader


def _key(reader, name):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    reader.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress,
                                   getattr(Qt.Key, name),
                                   Qt.KeyboardModifier.NoModifier))


def _entry(app_window, title):
    return next(m for m in app_window.config.get("manga", [])
                if m.get("title") == title)


def _count_saves(app_window, monkeypatch):
    """Every config save from now on, as the name of the thread it ran
    on (the reader's choices are saved by the "memanga-config-save"
    worker, Config.save_later)."""
    import threading
    saves = []
    real = app_window.config.save
    monkeypatch.setattr(
        app_window.config, "save",
        lambda: saves.append(threading.current_thread().name) or real())
    return saves


def _count_save_requests(app_window, monkeypatch):
    """Every Config.save_later request from now on (one entry each)."""
    requests = []
    real = app_window.config.save_later
    monkeypatch.setattr(app_window.config, "save_later",
                        lambda: requests.append(1) or real())
    return requests


def _quiet_saves(app_window, monkeypatch):
    """Pin the save delay, write what the setup left waiting, then count
    from here: (synchronous or worker saves, save_later requests)."""
    _save_later_waits(monkeypatch)
    assert app_window.config.flush_pending()
    assert not app_window.config.save_pending
    return (_count_saves(app_window, monkeypatch),
            _count_save_requests(app_window, monkeypatch))


WRITER = "memanga-config-save"


def _save_later_waits(monkeypatch):
    """A save_later request waits (60 s) until flush_pending writes it, so
    a test sees the moment between the choice and its write."""
    from memanga import config as config_mod
    monkeypatch.setattr(config_mod, "SAVE_LATER_DELAY", 60)


def _stored_entry(config_dir, title):
    """The series' entry as a fresh Config reads it from disk."""
    from memanga.config import Config
    return next((m for m in Config(config_dir).get("manga", []) or []
                 if m.get("title") == title), {})


def _top_anchor(reader):
    from memanga.gui.pages import reader_layout as rl
    y = reader._scroll.verticalScrollBar().value()
    return rl.capture_anchor(reader._page_offsets, reader._page_heights, y)


def _same_place(reader, before, after):
    assert after.page == before.page
    height = reader._page_heights[after.page]
    assert abs(after.offset - before.offset) * height <= 1


def _x(reader, widget):
    from PySide6.QtCore import QPoint
    return widget.mapTo(reader, QPoint(0, 0)).x()


# ── Resolution (series → global → built-in) ──────────────────────────────


class TestOptionResolution:
    @pytest.mark.parametrize("option, series_key, global_key, series, "
                             "global_value, builtin, bad", [
        ("direction", "reader_direction", "reader.direction",
         "rtl", "ltr", "rtl", "up"),
        ("fit", "reader_fit", "reader.fit", "width", "height", "page",
         "stretch"),
        ("cover_alone", "reader_cover_alone", "reader.cover_alone",
         True, False, True, "yes"),
        ("strip_width", "reader_strip_width", "reader.strip_width",
         "narrow", "wide", "medium", "huge"),
        ("page_gap", "reader_page_gap", "reader.page_gap",
         "none", "small", "none", "large"),
    ])
    def test_series_then_global_then_builtin(
            self, app_window, qapp, option, series_key, global_key, series,
            global_value, builtin, bad):
        page = app_window._pages["reader"]
        cfg = app_window.config
        page._manga = {"title": "Opt Manga"}
        cfg.set("manga", [{"title": "Opt Manga", series_key: series}])
        cfg.set(global_key, global_value)
        assert page._resolve_option(option) == series
        # An invalid value at one level falls through to the next.
        cfg.set("manga", [{"title": "Opt Manga", series_key: bad}])
        assert page._resolve_option(option) == global_value
        cfg.set("manga", [{"title": "Opt Manga"}])
        assert page._resolve_option(option) == global_value
        cfg.set(global_key, bad)
        assert page._resolve_option(option) == builtin

    def test_series_not_in_library_uses_the_session_then_global(
            self, app_window, qapp):
        page = app_window._pages["reader"]
        cfg = app_window.config
        cfg.set("manga", [])
        cfg.set("reader.fit", "height")
        page._manga = {"title": "Gone"}
        page._resolve_options()
        assert page._fit == "height"
        page._store_option("fit", "width")
        assert page._resolve_option("fit") == "width"
        assert cfg.get("reader.fit") == "height"
        assert cfg.get("manga") == []
        # Another series starts without the session choices.
        page._manga = {"title": "Other"}
        page._resolve_options()
        assert page._fit == "height"
        page._manga = {"title": "Gone"}
        page._resolve_options()
        assert page._fit == "height"


# ── Direction ────────────────────────────────────────────────────────────


class TestDirection:
    def test_rtl_pair_puts_the_lower_page_on_the_right(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        app_window.config.set("gui.reader_view_mode", "double")
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 5)
        reader = _open(app_window, qapp, qtbot, sample_manga)
        assert reader._direction == "rtl"  # built-in default
        # Views of 5 pages: (0), (1, 2), (3, 4). Left is forward.
        _key(reader, "Key_Left")
        assert reader._current_view() == (1, 2)
        qapp.processEvents()
        one, two = reader._page_slots[1], reader._page_slots[2]
        assert reader._page_labels == [one, two]  # page order kept
        assert _x(reader, one) > _x(reader, two)
        _key(reader, "Key_Left")
        assert reader._current_page == 3
        _key(reader, "Key_Right")
        assert reader._current_page == 1
        # Space and Page Down go forward whatever the direction.
        _key(reader, "Key_Space")
        assert reader._current_page == 3
        _key(reader, "Key_Home")
        _key(reader, "Key_PageDown")
        assert reader._current_page == 1

        reader._set_option("direction", "ltr")
        qapp.processEvents()
        one, two = reader._page_slots[1], reader._page_slots[2]
        assert reader._current_view() == (1, 2)
        assert _x(reader, one) < _x(reader, two)
        assert _entry(app_window, sample_manga["title"])[
            "reader_direction"] == "ltr"
        _key(reader, "Key_Right")
        assert reader._current_page == 3
        _key(reader, "Key_Left")
        assert reader._current_page == 1
        _key(reader, "Key_PageDown")
        assert reader._current_page == 3

    @pytest.mark.parametrize("direction, forward, backward", [
        ("rtl", "Key_Left", "Key_Right"),
        ("ltr", "Key_Right", "Key_Left"),
    ])
    def test_forward_on_the_last_view_marks_read_once(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, direction, forward, backward):
        asked = []
        monkeypatch.setattr(app_window.trackers, "chapter_finished",
                            lambda *a, **k: asked.append(a) or True)
        app_window.config.set("gui.reader_view_mode", "single")
        app_window.config.set("reader.direction", direction)
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3)
        reader = _open(app_window, qapp, qtbot, sample_manga)
        _key(reader, backward)
        assert reader._current_page == 0
        _key(reader, forward)
        assert reader._current_page == 1
        assert not app_window.app_state.is_chapter_read(title, "1")
        _key(reader, forward)
        assert reader._current_page == 2
        assert app_window.app_state.is_chapter_read(title, "1")
        _key(reader, forward)
        _key(reader, backward)
        _key(reader, forward)
        assert len(asked) == 1

    def test_continuous_ignores_the_direction(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        app_window.config.set("gui.reader_view_mode", "continuous")
        app_window.config.set("reader.direction", "rtl")
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3,
               chapters=("1", "2"))
        reader = _open(app_window, qapp, qtbot, sample_manga)
        assert reader._scroll.horizontalScrollBar().maximum() == 0
        bar = reader._scroll.verticalScrollBar()
        value = bar.value()
        # Left and Right only pan the strip, in either direction; with
        # nothing to pan they do nothing (they never change the chapter).
        for key in ("Key_Right", "Key_Left"):
            _key(reader, key)
            qapp.processEvents()
            assert str(reader._chapter) == "1"
            assert bar.value() == value
        assert not reader._hud.isVisible()  # no direction notice

    def test_paged_open_and_direction_change_show_the_notice(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        from PySide6.QtCore import Qt
        app_window.config.set("gui.reader_view_mode", "single")
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3,
               chapters=("1", "2"))
        reader = _open(app_window, qapp, qtbot, sample_manga)
        hud = reader._hud
        assert hud.focusPolicy() == Qt.FocusPolicy.NoFocus
        assert hud.testAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        reader._show_hud("Right to left")  # the open notice may have gone
        assert hud.isVisible() and hud.text() == "Right to left"
        qtbot.waitUntil(lambda: not hud.isVisible(),
                        timeout=reader.HUD_MS + 2000)
        reader._set_option("direction", "ltr")
        assert hud.isVisible() and hud.text() == "Left to right"
        # A chapter change hides it (the paged open shows it again).
        reader._set_view_mode("continuous")
        reader._go_next_chapter()
        assert str(reader._chapter) == "2"
        assert not hud.isVisible()


# ── Storage ──────────────────────────────────────────────────────────────


class TestStorage:
    def test_a_choice_writes_only_that_series_key(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        _save_later_waits(monkeypatch)
        app_window.config.set("gui.reader_view_mode", "single")
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3)
        reader = _open(app_window, qapp, qtbot, sample_manga)
        before = dict(_entry(app_window, title))
        saves = _count_saves(app_window, monkeypatch)
        reader._set_option("direction", "ltr")
        after = dict(_entry(app_window, title))
        assert after.pop("reader_direction") == "ltr"
        assert after == before
        assert app_window.config.get("reader.direction") == "rtl"
        # Not saved in the call; one save on the worker when written.
        assert saves == []
        assert app_window.config.flush_pending()
        assert saves == [WRITER]

    def test_use_as_default_writes_the_six_globals_in_one_save(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        other = {"title": "Other Manga", "reader_direction": "rtl",
                 "reader_fit": "height"}
        app_window.config.set("manga", [dict(other)])
        app_window.config.set("gui.reader_view_mode", "double")
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3)
        reader = _open(app_window, qapp, qtbot, sample_manga)
        reader._set_option("direction", "ltr")
        reader._set_option("fit", "width")
        reader._set_option("cover_alone", False)
        reader._set_option("strip_width", "wide")
        reader._set_option("page_gap", "small")
        # The five choices' own save is written first, so only the
        # default's save is counted.
        assert app_window.config.flush_pending()
        saves = _count_saves(app_window, monkeypatch)
        reader._use_as_default()
        cfg = app_window.config
        assert len(saves) == 1
        assert cfg.get("gui.reader_view_mode") == "double"
        assert cfg.get("reader.direction") == "ltr"
        assert cfg.get("reader.fit") == "width"
        assert cfg.get("reader.cover_alone") is False
        assert cfg.get("reader.strip_width") == "wide"
        assert cfg.get("reader.page_gap") == "small"
        assert _entry(app_window, "Other Manga") == other
        assert reader._hud.isVisible()
        assert reader._hud.text() == "Saved as default"

    def test_reset_removes_exactly_the_series_keys(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        manga = dict(sample_manga, reader_mode="single",
                     reader_direction="ltr", reader_fit="width",
                     reader_cover_alone=False, reader_strip_width="narrow",
                     reader_page_gap="small")
        app_window.config.set("gui.reader_view_mode", "continuous")
        app_window.config.set("reader.page_gap", "small")
        title = _stage(app_window, tmp_path, manga, [PORTRAIT] * 3)
        reader = _open(app_window, qapp, qtbot, manga)
        assert reader._view_mode == "single"
        assert reader._series_has_options()
        reader._reset_series()
        entry = _entry(app_window, title)
        from memanga.gui.pages.reader_view_modes import SERIES_KEYS
        assert len(SERIES_KEYS) == 6
        assert not any(key in entry for key in SERIES_KEYS)
        assert {key: entry.get(key) for key in sample_manga} == sample_manga
        assert reader._view_mode == "continuous"
        assert reader._direction == "rtl"
        assert reader._fit == "page"
        assert reader._cover_alone is True
        assert reader._strip_width == "medium"
        assert reader._page_gap == "small"  # the global value
        # The layout switch is not stored for the series.
        assert "reader_mode" not in entry
        assert app_window.config.get("gui.reader_view_mode") == "continuous"
        assert not reader._series_has_options()
        assert reader._hud.text() == "Reset to default"
        assert not app_window.app_state.is_chapter_read(title, "1")

    def test_series_not_in_library_keeps_choices_for_the_session(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        app_window.config.set("gui.reader_view_mode", "single")
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3,
               chapters=("1", "2"))
        other = {"title": "Other Manga", "url": "https://mock.test/o",
                 "source": "mock.test"}
        _stage(app_window, tmp_path, other, [PORTRAIT] * 3)
        reader = _open(app_window, qapp, qtbot, sample_manga)
        cfg = app_window.config
        cfg.set("manga", [])  # removed mid-read
        reader._set_option("fit", "width")
        assert reader._fit == "width"
        assert cfg.get("manga") == []
        assert cfg.get("reader.fit") != "width"
        reader._go_next_chapter()
        assert str(reader._chapter) == "2"
        assert reader._fit == "width"
        app_window.show_page("reader", manga=other, chapter="1")
        qapp.processEvents()
        assert reader._fit == "page"
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        qapp.processEvents()
        assert reader._fit == "page"

    @pytest.mark.parametrize("choice", ["layout", "option"])
    def test_a_choice_is_set_at_once_and_written_off_the_gui_thread(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, choice):
        _save_later_waits(monkeypatch)
        app_window.config.set("gui.reader_view_mode", "continuous")
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3)
        reader = _open(app_window, qapp, qtbot, sample_manga)
        saves = _count_saves(app_window, monkeypatch)
        if choice == "layout":
            reader._choose_layout("single")
            key, value = "reader_mode", "single"
            assert reader._view_mode == "single"
        else:
            reader._set_option("page_gap", "small")
            key, value = "reader_page_gap", "small"
            assert reader._page_gap == "small"
        assert _entry(app_window, title)[key] == value
        assert saves == []
        assert app_window.config.save_pending
        assert _stored_entry(app_window.config.config_dir, title).get(
            key) is None
        assert app_window.config.flush_pending()
        assert saves == [WRITER]
        assert _stored_entry(app_window.config.config_dir,
                             title)[key] == value

    def test_a_series_not_in_the_config_writes_the_global_layout_later(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from memanga.config import Config
        _save_later_waits(monkeypatch)
        app_window.config.set("gui.reader_view_mode", "continuous")
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3)
        reader = _open(app_window, qapp, qtbot, sample_manga)
        cfg = app_window.config
        cfg.set("manga", [])  # removed mid-read
        saves = _count_saves(app_window, monkeypatch)
        reader._choose_layout("single")
        assert reader._view_mode == "single"
        assert cfg.get("gui.reader_view_mode") == "single"
        assert saves == []
        assert cfg.flush_pending()
        assert saves == [WRITER]
        assert Config(cfg.config_dir).get("gui.reader_view_mode") == "single"


class TestPendingSaveOnClose:
    """A reader choice still waiting to be written is written when the
    window closes or the data is reloaded. When that write fails the
    window stays open and working and says so, and closing again
    retries; a reload keeps the config it could not write."""

    @staticmethod
    def _waiting_choice(app_window, qapp, qtbot, tmp_path, sample_manga,
                        monkeypatch):
        _save_later_waits(monkeypatch)
        app_window.config.set("gui.reader_view_mode", "continuous")
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3)
        reader = _open(app_window, qapp, qtbot, sample_manga)
        reader._choose_layout("single")
        assert app_window.config.save_pending
        return title, reader

    @staticmethod
    def _failing_writes(monkeypatch):
        """Every config write fails from now on; returns the real one."""
        from memanga import config as config_mod
        real = config_mod.atomic_write_text

        def fail(*args, **kwargs):
            raise OSError(28, "No space left on device")
        monkeypatch.setattr(config_mod, "atomic_write_text", fail)
        return real

    @staticmethod
    def _restore_writes(monkeypatch, real):
        from memanga import config as config_mod
        monkeypatch.setattr(config_mod, "atomic_write_text", real)

    @staticmethod
    def _hung_writes(monkeypatch):
        """Every config write waits inside the call until ``release`` is
        set; returns (entered, release). The caller releases it."""
        import threading
        from memanga import config as config_mod
        real = config_mod.atomic_write_text
        entered, release = threading.Event(), threading.Event()

        def hang(*args, **kwargs):
            entered.set()
            assert release.wait(60), "the hung write was never released"
            return real(*args, **kwargs)
        monkeypatch.setattr(config_mod, "atomic_write_text", hang)
        return entered, release

    @staticmethod
    def _still_running(app_window, reader):
        """Nothing of the close was done: the window works on."""
        assert app_window.isVisible()
        assert not reader._autosave_closed
        assert app_window._flush_timer.isActive()
        assert not app_window.trackers._closed
        assert not getattr(app_window.worker, "_shutdown", False)

    @staticmethod
    def _warnings(monkeypatch):
        """The window's warnings and close questions, recorded instead of
        shown; every close question is answered "Keep MeManga open"."""
        from memanga.gui import app as app_mod
        shown = []

        class _Box:
            @staticmethod
            def warning(*args):
                shown.append(args)
        monkeypatch.setattr(app_mod, "QMessageBox", _Box)
        monkeypatch.setattr(app_mod, "ask_close_without_saving",
                            lambda *args: shown.append(args) or False)
        return shown

    def test_close_writes_the_waiting_choice(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        shown = self._warnings(monkeypatch)
        title, reader = self._waiting_choice(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        assert app_window.close()
        assert not app_window.isVisible()
        assert shown == []
        assert not app_window.config.save_pending
        assert app_window.config._writer is None
        assert reader._autosave_closed  # the close went on as before
        assert _stored_entry(app_window.config.config_dir,
                             title)["reader_mode"] == "single"

    def test_a_failed_write_keeps_the_window_open_and_close_retries(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        shown = self._warnings(monkeypatch)
        title, reader = self._waiting_choice(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        real = self._failing_writes(monkeypatch)
        assert not app_window.close()
        assert app_window.isVisible()
        assert len(shown) == 1
        parent, heading, text = shown[0]
        assert parent is app_window and heading == "MeManga"
        assert str(app_window.config.config_path) in text
        assert "close MeManga again" in text
        assert "single" not in text and "No space" not in text
        # Nothing was stopped: the window works on, the choice waits.
        assert app_window.config.save_pending
        assert app_window.config._writer is None
        assert not reader._autosave_closed
        assert app_window._flush_timer.isActive()
        assert reader._view_mode == "single"

        self._restore_writes(monkeypatch, real)
        assert app_window.close()
        assert not app_window.isVisible()
        assert len(shown) == 1
        assert reader._autosave_closed
        assert _stored_entry(app_window.config.config_dir,
                             title)["reader_mode"] == "single"

    def test_a_hung_write_keeps_the_window_open_and_close_retries(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        import time
        shown = self._warnings(monkeypatch)
        title, reader = self._waiting_choice(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        config = app_window.config
        entered, release = self._hung_writes(monkeypatch)
        try:
            start = time.monotonic()
            assert not app_window.close()
            waited = time.monotonic() - start
            # The flush waited its whole bound for the write, no longer.
            assert entered.is_set()
            assert 4.5 <= waited < 30
            assert len(shown) == 1
            assert str(config.config_path) in shown[0][2]
            self._still_running(app_window, reader)
            assert app_window.config is config
            assert config.save_pending
            assert config._writer is not None  # still in its write
            assert reader._view_mode == "single"
        finally:
            release.set()
        assert app_window.close()
        assert not app_window.isVisible()
        assert len(shown) == 1
        assert not config.save_pending and config._writer is None
        assert _stored_entry(config.config_dir,
                             title)["reader_mode"] == "single"

    def test_reload_keeps_the_objects_while_a_write_hangs(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        import time
        title, reader = self._waiting_choice(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        old, state = app_window.config, app_window.app_state
        entered, release = self._hung_writes(monkeypatch)
        try:
            start = time.monotonic()
            assert app_window.reload_data() is False
            waited = time.monotonic() - start
            assert entered.is_set()
            assert 4.5 <= waited < 30
            assert app_window.config is old and app_window.app_state is state
            assert old.save_pending
            assert old._writer is not None  # still in its write
            self._still_running(app_window, reader)
        finally:
            release.set()
        assert app_window.reload_data() is True
        assert app_window.config is not old
        assert not old.save_pending and old._writer is None
        assert _entry(app_window, title)["reader_mode"] == "single"

    def test_reload_writes_the_waiting_choice_first(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        title, _reader = self._waiting_choice(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        old = app_window.config
        assert app_window.reload_data() is True
        assert app_window.config is not old
        assert not old.save_pending and old._writer is None
        assert _entry(app_window, title)["reader_mode"] == "single"

    def test_reload_keeps_the_config_when_the_write_fails(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        title, _reader = self._waiting_choice(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        old, state = app_window.config, app_window.app_state
        real = self._failing_writes(monkeypatch)
        assert app_window.reload_data() is False
        assert app_window.config is old and app_window.app_state is state
        assert old.save_pending and old._writer is None
        self._restore_writes(monkeypatch, real)
        assert app_window.reload_data() is True
        assert app_window.config is not old
        assert _entry(app_window, title)["reader_mode"] == "single"


# ── Strip width, page gap, first page alone ──────────────────────────────


class TestStripOptions:
    def _wide_strip(self, app_window, qapp, qtbot, tmp_path, manga):
        app_window.config.set("gui.reader_view_mode", "continuous")
        title = _stage(app_window, tmp_path, manga, [(1600, 2400)] * 6)
        app_window.resize(2000, 900)
        reader = _open(app_window, qapp, qtbot, manga)
        assert reader._layout_viewport[0] - 40 > 1200, \
            "test needs a viewport wider than the Wide preset"
        bar = reader._scroll.verticalScrollBar()
        start = reader._page_offsets[2] + reader._page_heights[2] // 3
        bar.setValue(start)
        return reader, title

    def test_presets_set_the_column_and_keep_the_place(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, title = self._wide_strip(app_window, qapp, qtbot, tmp_path,
                                         sample_manga)
        assert reader._strip_column() == 900  # Medium, the default
        window = reader._layout_viewport[0] - 40
        for preset, column in (("narrow", 720), ("wide", 1200),
                               ("window", window), ("medium", 900)):
            before = _top_anchor(reader)
            reader._set_option("strip_width", preset)
            assert reader._strip_column() == column
            # Pages shrink to the column, never grow past their width.
            assert reader._page_targets[0][0] == min(1600, column)
            qapp.processEvents()
            _same_place(reader, before, _top_anchor(reader))
        assert not app_window.app_state.is_chapter_read(title, "1")
        assert reader._pending_removal is None

    def test_gap_puts_space_between_pages_and_keeps_the_place(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, title = self._wide_strip(app_window, qapp, qtbot, tmp_path,
                                         sample_manga)
        offsets, heights = reader._page_offsets, reader._page_heights
        assert offsets[1] == offsets[0] + heights[0]  # None: no seam
        for gap, pixels in (("small", 8), ("none", 0)):
            before = _top_anchor(reader)
            reader._set_option("page_gap", gap)
            assert reader._image_layout.spacing() == pixels
            offsets, heights = reader._page_offsets, reader._page_heights
            assert offsets[1] - (offsets[0] + heights[0]) == pixels
            qapp.processEvents()
            first, second = reader._page_slots[0], reader._page_slots[1]
            assert second.y() - (first.y() + first.height()) == pixels
            # Offsets are read again after the events (no stale list).
            _same_place(reader, before, _top_anchor(reader))
        assert not app_window.app_state.is_chapter_read(title, "1")

    def test_f_does_not_change_the_strip(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        # F is fullscreen in every layout: the key itself changes no
        # column or page target (the window's resize is laid out later,
        # through the usual relayout). F again leaves.
        from PySide6.QtCore import Qt
        reader, _title = self._wide_strip(app_window, qapp, qtbot, tmp_path,
                                          sample_manga)
        column = reader._strip_column()
        targets = dict(reader._page_targets)
        _key(reader, "Key_F")
        assert reader._strip_column() == column
        assert reader._page_targets == targets
        assert reader._fullscreen
        assert app_window.windowState() & Qt.WindowState.WindowFullScreen
        _key(reader, "Key_F")
        assert not reader._fullscreen
        assert not (app_window.windowState()
                    & Qt.WindowState.WindowFullScreen)

    def test_first_page_alone_keeps_the_view_start(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        app_window.config.set("gui.reader_view_mode", "double")
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 6)
        reader = _open(app_window, qapp, qtbot, sample_manga)
        assert reader._views[:2] == [(0, 0), (1, 2)]
        reader._go_to_page(3)
        assert reader._current_view() == (3, 4)
        reader._set_option("cover_alone", False)
        assert reader._current_page == 3
        assert reader._current_view()[0] == 3
        assert _entry(app_window, title)["reader_cover_alone"] is False
        reader._set_option("cover_alone", True)
        assert reader._current_view()[0] == 3
        assert not app_window.app_state.is_chapter_read(title, "1")


# ── Chrome built once ────────────────────────────────────────────────────


def _chrome_parts(reader):
    return [reader._chrome, reader._top_bar, reader._bottom_bar,
            reader._body_slot, reader._back_btn, reader._prev_btn,
            reader._next_btn, reader._view_btn, reader._zoom_out_btn,
            reader._zoom_in_btn, reader._fullscreen_btn,
            reader._zoom_label, reader._page_indicator,
            reader._progress_track, reader._credit_label,
            *(btn for btn, _icon in reader._mode_btns.values())]


class TestStableChrome:
    def test_chapter_change_keeps_the_chrome_and_replaces_the_body(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        app_window.config.set("gui.reader_view_mode", "continuous")
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 6,
               chapters=("1", "2"))
        reader = _open(app_window, qapp, qtbot, sample_manga)
        parts = _chrome_parts(reader)
        old_body = reader._content
        assert not reader._prev_btn.isVisibleTo(reader)
        assert reader._next_btn.isVisibleTo(reader)
        viewport = reader._layout_viewport

        reader._go_next_chapter()
        # Before any event is processed: the new body alone fills the
        # slot and was laid out for the whole of it.
        assert all(a is b for a, b in zip(_chrome_parts(reader), parts))
        assert reader._content is not old_body
        assert reader._body_layout.indexOf(old_body) == -1
        assert reader._body_layout.count() == 1
        assert old_body.isHidden()
        assert reader._scroll.height() == reader._body_slot.height()
        assert reader._layout_viewport == reader._layout_viewport_size()
        assert reader._layout_viewport == viewport
        assert "Chapter 2" in reader._title_label.text()
        assert reader._prev_btn.isVisibleTo(reader)
        assert not reader._next_btn.isVisibleTo(reader)

        # Leaving and opening again keeps the chrome and the first size.
        app_window.show_page("detail", manga=sample_manga)
        qapp.processEvents()
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        assert reader._layout_viewport == viewport
        assert reader._scroll.height() == reader._body_slot.height()
        assert all(a is b for a, b in zip(_chrome_parts(reader), parts))

    def test_chapter_that_cannot_open_keeps_the_toolbar(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        from PySide6.QtWidgets import QLabel
        app_window.config.set("gui.reader_view_mode", "continuous")
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3,
               chapters=("1", "2", "3"), missing=("2",))
        reader = _open(app_window, qapp, qtbot, sample_manga)
        parts = _chrome_parts(reader)
        reader._go_next_chapter()
        assert str(reader._chapter) == "2"
        assert reader._images == []
        assert all(a is b for a, b in zip(_chrome_parts(reader), parts))
        texts = [lbl.text() for lbl in reader._content.findChildren(QLabel)]
        assert any("Could not load chapter 2" in t for t in texts)
        for btn, _icon in reader._mode_btns.values():
            assert not btn.isEnabled()
        assert not reader._view_btn.isEnabled()
        assert not reader._zoom_out_btn.isEnabled()
        assert not reader._zoom_in_btn.isEnabled()
        assert reader._page_indicator.text() == "— / —"
        assert reader._progress_track.value() == 0
        for btn in (reader._back_btn, reader._prev_btn, reader._next_btn):
            assert btn.isEnabled() and btn.isVisibleTo(reader)

        reader._next_btn.click()
        assert str(reader._chapter) == "3"
        assert reader._images
        for btn, _icon in reader._mode_btns.values():
            assert btn.isEnabled()
        assert reader._view_btn.isEnabled()
        assert reader._zoom_out_btn.isEnabled()

        reader._go_prev_chapter()
        assert str(reader._chapter) == "2"
        reader._prev_btn.click()
        assert str(reader._chapter) == "1"
        reader._back_btn.click()
        qapp.processEvents()
        assert app_window._current_page == "detail"


# ── Toolbar controls ─────────────────────────────────────────────────────


class TestToolbarControls:
    def test_zoom_buttons_are_icons_disabled_at_the_ends(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        from memanga.gui.pages import reader_layout as rl
        app_window.config.set("gui.reader_view_mode", "single")
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3)
        reader = _open(app_window, qapp, qtbot, sample_manga)
        zoom_out, zoom_in = reader._zoom_out_btn, reader._zoom_in_btn
        for btn, name in ((zoom_out, "Zoom out"), (zoom_in, "Zoom in")):
            assert not btn.icon().isNull()
            assert btn.accessibleName() == name
            assert btn.text() == ""
            assert btn.toolTip()
            assert btn.isEnabled()
        assert reader._zoom_label.accessibleName() == "Zoom"
        reader._apply_zoom(rl.ZOOM_LADDER[0])
        assert not zoom_out.isEnabled() and zoom_in.isEnabled()
        reader._apply_zoom(rl.ZOOM_LADDER[-1])
        assert zoom_out.isEnabled() and not zoom_in.isEnabled()
        reader._reset_zoom()
        assert zoom_out.isEnabled() and zoom_in.isEnabled()

    def test_zoom_in_stops_at_the_strip_height_limit(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from memanga.gui.pages import reader_layout as rl
        app_window.config.set("gui.reader_view_mode", "continuous")
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3)
        reader = _open(app_window, qapp, qtbot, sample_manga)
        # A strip so long that 150 % is the highest rung within the limit.
        monkeypatch.setattr(rl, "max_strip_zoom",
                            lambda sizes, column, gap=0: 1.5)
        assert reader._zoom_top() == pytest.approx(1.5)
        reader._apply_zoom(1.5)
        assert reader._zoom_level == pytest.approx(1.5)
        assert not reader._zoom_in_btn.isEnabled()
        assert reader._zoom_out_btn.isEnabled()

    def test_layout_buttons_are_checkable_and_one_is_checked(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        app_window.config.set("gui.reader_view_mode", "continuous")
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3)
        reader = _open(app_window, qapp, qtbot, sample_manga)
        buttons = {mode: btn for mode, (btn, _i) in reader._mode_btns.items()}
        assert all(btn.isCheckable() for btn in buttons.values())
        assert [m for m, b in buttons.items() if b.isChecked()] == [
            "continuous"]
        buttons["single"].click()
        assert reader._view_mode == "single"
        assert [m for m, b in buttons.items() if b.isChecked()] == ["single"]
        buttons["single"].click()  # the current one stays checked
        assert [m for m, b in buttons.items() if b.isChecked()] == ["single"]

    def test_controls_take_focus_from_tab_only_in_order(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        from PySide6.QtCore import Qt
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3,
               chapters=("1", "2"))
        reader = _open(app_window, qapp, qtbot, sample_manga)
        order = [reader._back_btn, reader._prev_btn, reader._next_btn,
                 *(btn for btn, _icon in reader._mode_btns.values()),
                 reader._view_btn, reader._zoom_out_btn, reader._zoom_in_btn,
                 reader._fullscreen_btn]
        for control in order:
            assert control.focusPolicy() == Qt.FocusPolicy.TabFocus
            assert control.accessibleName() or control.text()
        assert reader._view_btn.accessibleName() == "View options"
        seen, widget = [], order[0]
        for _ in range(1000):
            if widget in order and widget not in seen:
                seen.append(widget)
                if len(seen) == len(order):
                    break
            widget = widget.nextInFocusChain()
        assert seen == order
        # The page area follows the toolbar.
        assert reader._chrome.isAncestorOf(reader._content)


# ── View options menu ────────────────────────────────────────────────────


def _headings(menu):
    """The menu's section titles: disabled widget actions with a label."""
    from PySide6.QtWidgets import QWidgetAction
    return [a for a in menu.actions()
            if isinstance(a, QWidgetAction) and not a.isEnabled()]


def _sections(menu):
    return [a.text() for a in _headings(menu)]


def _with_menu_open(qtbot, reader, open_menu, in_menu):
    """Open the View options menu with *open_menu* (a menu opened this
    way runs until it is closed) and run *in_menu(menu)* inside it,
    which must close it. A guard closes a menu still open after 3 s, so
    a failure never blocks the run, and that counts as a failure.
    Returns what was seen: shown, closed by in_menu, guard used."""
    from PySide6.QtCore import QTimer
    menu = reader._view_menu
    seen = {"ran": False, "shown": False, "closed": False, "guard": False}

    def inside():
        seen["ran"] = True
        seen["shown"] = menu.isVisible()
        if seen["shown"]:
            in_menu(menu)
            seen["closed"] = not menu.isVisible()

    def guard():
        if menu.isVisible():
            seen["guard"] = True
            menu.close()

    guard_timer = QTimer()
    guard_timer.setSingleShot(True)
    guard_timer.timeout.connect(guard)
    guard_timer.start(3000)
    QTimer.singleShot(100, inside)
    open_menu()
    qtbot.waitUntil(lambda: seen["ran"], timeout=2000)
    guard_timer.stop()
    return seen


def _esc(menu):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    QTest.keyClick(menu, Qt.Key.Key_Escape)


def _activate(app_window, qtbot):
    from PySide6.QtWidgets import QApplication
    app_window.activateWindow()
    qtbot.waitUntil(lambda: QApplication.activeWindow() is app_window,
                    timeout=5000)


def _focus(qtbot, widget):
    from PySide6.QtCore import Qt
    widget.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(widget.hasFocus, timeout=2000)


def _focused():
    from PySide6.QtWidgets import QApplication
    return QApplication.focusWidget()


def _press(widget, key, modifier=None):
    """A real key press and release on *widget*, through the app (event
    filters included)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    QTest.keyClick(widget, getattr(Qt.Key, key),
                   modifier or Qt.KeyboardModifier.NoModifier)


def _checked(menu):
    return [a.text() for a in menu.actions() if a.isChecked()]


def _action(menu, text):
    return next(a for a in menu.actions() if a.text() == text)


class TestViewMenu:
    def test_sections_follow_the_layout(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        app_window.config.set("gui.reader_view_mode", "continuous")
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3)
        reader = _open(app_window, qapp, qtbot, sample_manga)
        menu = reader._view_menu
        reader._fill_view_menu()
        assert _sections(menu) == ["Strip width", "Page gap"]
        assert _checked(menu) == ["Medium", "None"]
        texts = [a.text() for a in menu.actions()]
        assert texts[-2:] == ["Use as default for all series",
                              "Reset this series"]
        assert not _action(menu, "Reset this series").isEnabled()

        reader._set_view_mode("single")
        reader._fill_view_menu()
        assert _sections(menu) == ["Direction", "Fit"]
        assert _checked(menu) == ["Right to left", "Page\tB"]
        assert _action(menu, "Reset this series").isEnabled()

        reader._set_view_mode("double")
        reader._fill_view_menu()
        assert _sections(menu) == ["Direction", "Fit", "Spreads"]
        assert _checked(menu) == ["Right to left", "Page\tB",
                                  "First page alone"]

    def test_choosing_an_item_applies_it(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        app_window.config.set("gui.reader_view_mode", "continuous")
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3)
        reader = _open(app_window, qapp, qtbot, sample_manga)
        reader._fill_view_menu()
        _action(reader._view_menu, "Narrow").trigger()
        assert reader._strip_width == "narrow"
        assert _entry(app_window, title)["reader_strip_width"] == "narrow"
        reader._fill_view_menu()
        assert _checked(reader._view_menu) == ["Narrow", "None"]

    def test_esc_closes_only_the_menu(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3)
        reader = _open(app_window, qapp, qtbot, sample_manga)
        seen = _with_menu_open(qtbot, reader, reader._view_btn.showMenu,
                               _esc)
        # Esc itself closed it, not the guard.
        assert seen == {"ran": True, "shown": True, "closed": True,
                        "guard": False}
        assert not reader._view_menu.isVisible()
        assert app_window._current_page == "reader"


# ── Theme ────────────────────────────────────────────────────────────────


class TestChromeTheme:
    def test_theme_change_retints_without_a_rebuild(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, theme):
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3)
        reader = _open(app_window, qapp, qtbot, sample_manga)
        parts = _chrome_parts(reader)
        icons = [b.icon().cacheKey() for b in (
            reader._zoom_in_btn, reader._zoom_out_btn, reader._view_btn)]
        target = "light" if theme.current_theme() != "light" else "dark"
        theme.set_theme(target)
        assert all(a is b for a, b in zip(_chrome_parts(reader), parts))
        assert [b.icon().cacheKey() for b in (
            reader._zoom_in_btn, reader._zoom_out_btn,
            reader._view_btn)] != icons
        assert not any(key == new for key, new in zip(icons, [
            b.icon().cacheKey() for b in (
                reader._zoom_in_btn, reader._zoom_out_btn,
                reader._view_btn)]))
        assert theme.tokens()["surfaces.bg_1"] in reader._top_bar.styleSheet()


# ── Toolbar keyboard (live repair: Return/Enter, arrows, layout buttons) ──


def _toolbar(reader):
    """The ten controls in their Tab order."""
    return [reader._back_btn, reader._prev_btn, reader._next_btn,
            *(btn for btn, _icon in reader._mode_btns.values()),
            reader._view_btn, reader._zoom_out_btn, reader._zoom_in_btn,
            reader._fullscreen_btn]


def _last_top(reader):
    """The top bar's last control: the page area follows it in the Tab
    order."""
    return reader._toolbar_controls[-1]


def _checked_modes(reader):
    return [mode for mode, (btn, _i) in reader._mode_btns.items()
            if btn.isChecked()]


def _open_middle(app_window, qapp, qtbot, tmp_path, manga, mode, pages=7):
    """Chapter 2 of 3 (so Prev and Next both show), window active."""
    app_window.config.set("gui.reader_view_mode", mode)
    _stage(app_window, tmp_path, manga, [PORTRAIT] * pages,
           chapters=("1", "2", "3"))
    reader = _open(app_window, qapp, qtbot, manga, chapter="2")
    _activate(app_window, qtbot)
    return reader


class TestToolbarKeyboard:
    @pytest.mark.parametrize("checked", ["continuous", "single", "double"])
    def test_tab_visits_every_control_once_in_order(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, checked):
        # R1, R11: real Tab presses, with each layout checked; after a
        # layout button has had focus all three are still Tab stops.
        from PySide6.QtCore import Qt
        reader = _open_middle(app_window, qapp, qtbot, tmp_path,
                              sample_manga, checked)
        assert _checked_modes(reader) == [checked]
        order = _toolbar(reader)
        _focus(qtbot, order[0])
        seen = [_focused()]
        for _ in range(len(order) - 1):
            _press(_focused(), "Key_Tab")
            seen.append(_focused())
        assert seen == order
        for btn, _icon in reader._mode_btns.values():
            assert btn.focusPolicy() == Qt.FocusPolicy.TabFocus
        # Shift+Tab walks back the same way.
        for expected in reversed(order[:-1]):
            _press(_focused(), "Key_Backtab",
                   Qt.KeyboardModifier.ShiftModifier)
            assert _focused() is expected

    def test_arrows_on_a_layout_button_read_and_change_nothing(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # R2, F5: Left forward (rtl), Right back; focus, checked button,
        # layout and stored settings unchanged.
        reader = _open_middle(app_window, qapp, qtbot, tmp_path,
                              sample_manga, "double")
        title = sample_manga["title"]
        saves, requests = _quiet_saves(app_window, monkeypatch)
        for mode, (btn, _icon) in reader._mode_btns.items():
            _key(reader, "Key_Home")
            _focus(qtbot, btn)
            _press(btn, "Key_Left")
            assert reader._current_page == 1, mode
            _press(btn, "Key_Left")
            assert reader._current_page == 3, mode
            _press(btn, "Key_Right")
            assert reader._current_page == 1, mode
            assert _focused() is btn
            assert reader._view_mode == "double"
            assert _checked_modes(reader) == ["double"]
        assert "reader_mode" not in _entry(app_window, title)
        # Nothing saved now and nothing asked to be saved later.
        assert saves == [] and requests == []
        assert not app_window.config.save_pending

    def test_up_down_on_a_layout_button_scroll_the_strip(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader = _open_middle(app_window, qapp, qtbot, tmp_path,
                              sample_manga, "continuous", pages=8)
        bar = reader._scroll.verticalScrollBar()
        assert bar.maximum() > 0, "test needs a scrollable strip"
        saves, requests = _quiet_saves(app_window, monkeypatch)
        for mode, (btn, _icon) in reader._mode_btns.items():
            bar.setValue(0)
            _focus(qtbot, btn)
            _press(btn, "Key_Down")
            assert bar.value() > 0, mode
            _press(btn, "Key_Up")
            assert bar.value() == 0, mode
            assert _focused() is btn
            assert reader._view_mode == "continuous"
            assert _checked_modes(reader) == ["continuous"]
        assert str(reader._chapter) == "2"
        # Nothing saved now and nothing asked to be saved later.
        assert saves == [] and requests == []
        assert not app_window.config.save_pending

    @pytest.mark.parametrize("key, modifier", [
        ("Key_Return", None), ("Key_Enter", "KeypadModifier"),
        ("Key_Space", None)])
    def test_return_enter_and_space_open_view_options(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, key,
            modifier):
        # R3
        from PySide6.QtCore import Qt
        reader = _open_middle(app_window, qapp, qtbot, tmp_path,
                              sample_manga, "double")
        view = reader._view_btn
        _focus(qtbot, view)
        mod = getattr(Qt.KeyboardModifier, modifier) if modifier else None
        seen = _with_menu_open(qtbot, reader,
                               lambda: _press(view, key, mod), _esc)
        assert seen == {"ran": True, "shown": True, "closed": True,
                        "guard": False}
        assert _focused() is view

    def test_auto_repeated_return_does_not_open_the_menu(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtWidgets import QApplication
        reader = _open_middle(app_window, qapp, qtbot, tmp_path,
                              sample_manga, "double")
        view = reader._view_btn
        _focus(qtbot, view)

        def repeated():
            QApplication.sendEvent(view, QKeyEvent(
                QEvent.Type.KeyPress, Qt.Key.Key_Return,
                Qt.KeyboardModifier.NoModifier, "\r", True))

        seen = _with_menu_open(qtbot, reader, repeated, _esc)
        assert seen["shown"] is False and seen["guard"] is False

    def test_after_the_menu_focus_is_back_and_arrows_read(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        # R4 / revised L3.7: open with Return, Esc; open again, choose
        # with the keyboard; arrows turn pages from the button at once.
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        reader = _open_middle(app_window, qapp, qtbot, tmp_path,
                              sample_manga, "double")
        view = reader._view_btn
        _focus(qtbot, view)
        seen = _with_menu_open(qtbot, reader,
                               lambda: _press(view, "Key_Return"), _esc)
        assert seen["closed"] and not seen["guard"]
        assert app_window._current_page == "reader"
        assert _focused() is view
        _press(view, "Key_Left")  # right to left: forward
        assert reader._current_page == 1

        def choose_left_to_right(menu):
            # Direction heading, "Right to left", "Left to right".
            QTest.keyClick(menu, Qt.Key.Key_Down)
            QTest.keyClick(menu, Qt.Key.Key_Down)
            assert menu.activeAction().text() == "Left to right"
            QTest.keyClick(menu, Qt.Key.Key_Return)

        seen = _with_menu_open(qtbot, reader,
                               lambda: _press(view, "Key_Return"),
                               choose_left_to_right)
        assert seen["closed"] and not seen["guard"]
        assert reader._direction == "ltr"
        assert _focused() is view
        _press(view, "Key_Right")  # left to right: forward
        assert reader._current_page == 3
        # A second Space opens it again; a second Esc (outside the
        # menu) leaves to the series.
        seen = _with_menu_open(qtbot, reader,
                               lambda: _press(view, "Key_Space"), _esc)
        assert seen["closed"] and not seen["guard"]
        _press(_focused(), "Key_Escape")
        assert app_window._current_page == "detail"

    def test_menu_opened_by_mouse_leaves_focus_on_the_page(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        reader = _open_middle(app_window, qapp, qtbot, tmp_path,
                              sample_manga, "double")
        _focus(qtbot, reader)
        seen = _with_menu_open(
            qtbot, reader,
            lambda: QTest.mouseClick(reader._view_btn,
                                     Qt.MouseButton.LeftButton),
            _esc)
        assert seen["shown"] and seen["closed"] and not seen["guard"]
        assert _focused() is reader

    def test_space_and_return_choose_a_layout_once(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # R5
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        reader = _open_middle(app_window, qapp, qtbot, tmp_path,
                              sample_manga, "continuous")
        title = sample_manga["title"]
        buttons = {m: b for m, (b, _i) in reader._mode_btns.items()}
        saves, requests = _quiet_saves(app_window, monkeypatch)
        _focus(qtbot, buttons["single"])
        _press(buttons["single"], "Key_Space")
        assert reader._view_mode == "single"
        assert _entry(app_window, title)["reader_mode"] == "single"
        # One request to save, nothing written in the key press.
        assert len(requests) == 1 and saves == []
        assert _checked_modes(reader) == ["single"]
        _focus(qtbot, buttons["double"])
        _press(buttons["double"], "Key_Return")
        assert reader._view_mode == "double"
        assert _entry(app_window, title)["reader_mode"] == "double"
        assert len(requests) == 2 and saves == []
        assert _checked_modes(reader) == ["double"]
        # The current layout again: nothing changes, it stays checked.
        _press(buttons["double"], "Key_Return")
        _press(buttons["double"], "Key_Space")
        QTest.mouseClick(buttons["double"], Qt.MouseButton.LeftButton)
        assert reader._view_mode == "double"
        assert len(requests) == 2 and saves == []
        assert _checked_modes(reader) == ["double"]
        # Written once, on the worker, with the last choice.
        assert app_window.config.flush_pending()
        assert saves == [WRITER]
        assert _stored_entry(app_window.config.config_dir,
                             title)["reader_mode"] == "double"

    def test_return_activates_each_control_like_a_click(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        # R6
        reader = _open_middle(app_window, qapp, qtbot, tmp_path,
                              sample_manga, "single")
        _focus(qtbot, reader._zoom_in_btn)
        _press(reader._zoom_in_btn, "Key_Return")
        assert reader._zoom_level == pytest.approx(1.10)
        _focus(qtbot, reader._zoom_out_btn)
        _press(reader._zoom_out_btn, "Key_Return")
        assert reader._zoom_level == pytest.approx(1.0)
        _focus(qtbot, reader._next_btn)
        _press(reader._next_btn, "Key_Return")
        assert str(reader._chapter) == "3"
        _focus(qtbot, reader._prev_btn)
        _press(reader._prev_btn, "Key_Return")
        assert str(reader._chapter) == "2"
        _focus(qtbot, reader._back_btn)
        _press(reader._back_btn, "Key_Return")
        qapp.processEvents()
        assert app_window._current_page == "detail"

    def test_text_buttons_keep_their_size_with_the_focus_ring(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        # R10: the ring must not grow a button and move the bar.
        from memanga.gui import focus
        reader = _open_middle(app_window, qapp, qtbot, tmp_path,
                              sample_manga, "single")
        for btn in (reader._back_btn, reader._prev_btn, reader._next_btn):
            focus._set_focus_visible(btn, "false")
            plain = btn.sizeHint()
            _focus(qtbot, btn)
            focus._set_focus_visible(btn, "true")
            assert btn.sizeHint() == plain, btn.text()
            focus._set_focus_visible(btn, "false")


class TestMenuHeadings:
    @pytest.mark.parametrize("mode, titles", [
        ("continuous", ["Strip width", "Page gap"]),
        ("single", ["Direction", "Fit"]),
        ("double", ["Direction", "Fit", "Spreads"]),
    ])
    def test_headings_are_readable_and_never_chosen(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, mode,
            titles, theme):
        # R7
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor
        from PySide6.QtTest import QTest
        reader = _open_middle(app_window, qapp, qtbot, tmp_path,
                              sample_manga, mode)
        view = reader._view_btn
        _focus(qtbot, view)
        found = {}

        def inspect(menu):
            headings = _headings(menu)
            found["titles"] = [a.text() for a in headings]
            text_colour = QColor(theme.tokens()["text.t_2"])
            background = QColor(theme.tokens()["surfaces.bg_1"])
            found["visible"] = []
            for action in headings:
                label = action.defaultWidget()
                # The label really paints its text in the heading colour.
                image = label.grab().toImage()
                near_text = False
                for y in range(image.height()):
                    for x in range(image.width()):
                        pixel = QColor(image.pixel(x, y))
                        if (abs(pixel.red() - text_colour.red())
                                + abs(pixel.green() - text_colour.green())
                                + abs(pixel.blue() - text_colour.blue())
                                < 60):
                            near_text = True
                            break
                    if near_text:
                        break
                found["visible"].append(
                    label.isVisible() and bool(label.text()) and near_text
                    and label.height() > 9)
            assert text_colour.name() != background.name()
            choosable = [a for a in menu.actions()
                         if not a.isSeparator() and a.isEnabled()]
            found["first"] = None
            found["active"] = []
            for _ in range(len(choosable) + 2):
                QTest.keyClick(menu, Qt.Key.Key_Down)
                active = menu.activeAction()
                if found["first"] is None:
                    found["first"] = active
                found["active"].append(active)
            for _ in range(len(choosable) + 2):
                QTest.keyClick(menu, Qt.Key.Key_Up)
                found["active"].append(menu.activeAction())
            found["choosable"] = choosable
            QTest.keyClick(menu, Qt.Key.Key_Escape)

        seen = _with_menu_open(qtbot, reader,
                               lambda: _press(view, "Key_Return"), inspect)
        assert seen["closed"] and not seen["guard"]
        assert found["titles"] == titles
        assert all(found["visible"])
        headings = set(map(id, _headings(reader._view_menu)))
        assert not any(id(a) in headings for a in found["active"])
        assert found["first"] is found["choosable"][0]


# ── Compact toolbar (F1, F4) ─────────────────────────────────────────────


def _xs(reader):
    # The top bar's controls, then the bottom bar's page field, slider
    # and percentage (the page count lives in the bottom bar).
    controls = [reader._prev_btn, reader._next_btn,
                *(btn for btn, _icon in reader._mode_btns.values()),
                reader._view_btn, reader._zoom_out_btn, reader._zoom_in_btn,
                reader._fullscreen_btn, reader._zoom_label,
                reader._page_indicator,
                reader._progress_track, reader._progress_pct]
    return [_x(reader, w) for w in controls]


class TestCompactToolbar:
    def test_number_slots_do_not_move_the_controls(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        # R8
        app_window.config.set("gui.reader_view_mode", "double")
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 7,
               chapters=("1",))
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 40,
               chapters=("2",))
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT],
               chapters=("3",), missing=("3",))
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3,
               chapters=("4",))
        reader = _open(app_window, qapp, qtbot, sample_manga)
        zoom, pages = reader._zoom_label, reader._page_indicator
        zoom_w, pages_w = zoom.width(), pages.width()
        start = _xs(reader)

        def same():
            qapp.processEvents()
            assert zoom.width() == zoom_w
            assert pages.width() == pages_w
            assert _xs(reader) == start

        assert pages.text() == "1 / 7"
        _key(reader, "Key_Left")
        assert pages.text() == "2–3 / 7"
        same()
        for level in (0.5, 4.0, 1.0):
            reader._apply_zoom(level)
            same()
        for text in ("— / —", "1 / 7", "38–39 / 40", "118–119 / 120"):
            pages.setText(text)
            same()
        reader._go_next_chapter()
        assert str(reader._chapter) == "2" and len(reader._images) == 40
        same()
        reader._go_next_chapter()
        assert str(reader._chapter) == "3" and reader._images == []
        assert pages.text() == "— / —"
        same()
        reader._go_next_chapter()
        assert str(reader._chapter) == "4"
        same()

    @pytest.mark.parametrize("window", [900, 1000])
    def test_narrow_window_keeps_every_control_whole(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, window):
        # R9: the reader's width at the app's narrowest windows.
        reader = _open_middle(app_window, qapp, qtbot, tmp_path,
                              sample_manga, "double")
        _key(reader, "Key_Left")  # "2–3 / 7"
        app_window.resize(window, app_window.height())
        _laid_out(qtbot, reader)
        qapp.processEvents()
        sidebar = app_window._sidebar.width()
        assert app_window.width() == window
        assert reader.width() <= window - sidebar
        top = reader._top_bar
        # Diagnostic only: each item's minimum width, in bar order.
        layout = top.layout()
        items = []
        for i in range(layout.count()):
            item = layout.itemAt(i)
            widget = item.widget()
            if widget is None:
                name = "gap"
            elif widget is reader._title_label:
                name = "title"
            else:
                name = widget.accessibleName() or widget.text()
            items.append(f"{name}={item.minimumSize().width()}")
        margins = layout.contentsMargins()
        assert top.minimumSizeHint().width() <= reader.width(), (
            f"margins={margins.left()}+{margins.right()} "
            + ", ".join(items))
        inner = top.layout().contentsRect()  # inside the bar's margins
        controls = _toolbar(reader) + [reader._zoom_label]
        for control in controls:
            assert control.isVisible()
            assert control.width() >= control.sizeHint().width(), \
                control.accessibleName() or control.text()
            geometry = control.geometry()
            assert geometry.left() >= inner.left()
            assert geometry.right() <= inner.right()
        ordered = [reader._back_btn, reader._title_label, *controls[1:3],
                   *controls[3:6], reader._view_btn, reader._zoom_out_btn,
                   reader._zoom_label, reader._zoom_in_btn,
                   reader._fullscreen_btn]
        for left, right in zip(ordered, ordered[1:]):
            assert left.geometry().right() < right.geometry().left()
        assert reader._zoom_label.text() == "100%"
        # The bottom bar: slider, page field (full slot), percentage,
        # whole and in order inside its margins.
        bottom = reader._bottom_bar
        inner = bottom.layout().contentsRect()
        field = reader._page_field
        for control in (reader._progress_track, field,
                        reader._progress_pct):
            assert control.isVisible()
            geometry = control.geometry()
            assert geometry.left() >= inner.left()
            assert geometry.right() <= inner.right()
        assert reader._progress_track.width() > 0
        assert reader._page_indicator.width() >= \
            reader._page_indicator.sizeHint().width()
        assert reader._progress_track.geometry().right() < \
            field.geometry().left()
        assert field.geometry().right() < \
            reader._progress_pct.geometry().left()
        assert reader._page_indicator.text() == "2–3 / 7"
