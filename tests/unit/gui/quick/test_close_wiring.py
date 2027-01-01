"""The close flow in the run: the services build it over the
window's close and the reader's save point, the teardown hands
"Close without saving" to the reader, and a failed last save is told in
a message box (faked here) with the text the user's answer chose."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from memanga import keyring_access
from memanga.gui.quick import launch
from memanga.gui.quick.core.close import CloseFlow, last_save_text

VIEW_MODELS = ("shell", "library", "search", "downloads", "scraper_updates", "sources",
               "add_manga", "edit_series", "remove_series", "detail", "reader",
               "notifications", "error_details", "first_run", "browser_install",
               "tracker_import", "tracker_accounts", "settings_page")


@pytest.fixture
def no_threads(monkeypatch):
    """Nothing here may start a thread."""
    from memanga.gui.network_status import NetworkMonitor
    from memanga.gui.tracker_service import TrackerService

    def refuse(*_args, **_kwargs):
        pytest.fail("build_backend starts nothing")

    monkeypatch.setattr(NetworkMonitor, "start", refuse)
    monkeypatch.setattr(TrackerService, "request_drain", refuse)


def _close_all(services):
    for name in VIEW_MODELS:
        getattr(services, name).close()
    services.controller.shutdown()


def test_the_services_build_the_flow_over_the_window_and_the_reader(qapp, config, state,
                                                                     qsettings, no_threads):
    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        flow = services.close_flow
        assert isinstance(flow, CloseFlow)
        assert flow._controller is services.controller
        assert flow._dialogs is services.dialogs
        assert flow._close_window == services.chrome.close
        assert flow._save_reading_position == services.reader.save_reading_position
        assert flow._stop_work == (services.seams.read_online.stop_all,
                                   keyring_access.stop_waiting)
        assert flow.property("state") == "idle"
    finally:
        _close_all(services)


def test_the_flow_reads_the_settings_page_s_draft_and_opens_the_page(qapp, config, state,
                                                                     qsettings, no_threads):
    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        flow, page = services.close_flow, services.settings_page
        assert flow._settings_draft_dirty() is False
        page.set("click_zones", not page.values["click_zones"])
        assert flow._settings_draft_dirty() is True
        assert flow.request() is False
        assert flow.property("state") == "asking_draft"
        assert (flow._open_settings.func, flow._open_settings.args) == (
            services.nav.openSettings, ("",))
    finally:
        _close_all(services)


def test_without_a_backend_there_is_no_flow(qapp, config, state, qsettings):
    services = launch.build_services(config, state, qsettings)
    assert services.close_flow is None


def test_the_facade_shows_the_flow():
    from memanga.gui.quick.facade import App

    assert App.staticMetaObject.indexOfProperty("closeFlow") >= 0


def test_the_reader_saves_the_open_chapters_place_only(qapp, config, state, qsettings,
                                                      no_threads, monkeypatch):
    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        reader = services.reader
        saved = []
        monkeypatch.setattr(reader._session, "save_position", lambda: saved.append(1))
        reader.save_reading_position()
        assert saved == []
        reader._inside = True
        reader.save_reading_position()
        assert saved == [1]
        reader._inside = False
    finally:
        _close_all(services)


def test_the_teardown_hands_the_answer_to_the_reader(qapp, config, state, qsettings,
                                                    no_threads, monkeypatch):
    services = launch.build_services(config, state, qsettings, backend=True)
    handed = []
    monkeypatch.setattr(services.reader, "_finish_removals",
                        lambda left_unsaved=False: handed.append(left_unsaved))
    launch.close_services(services, state_left_unsaved=True)
    assert handed == [True]
    assert services.controller.closing is True


def test_close_services_closes_each_view_model_then_the_controller():
    order = []

    def closer(name):
        def close(**kwargs):
            order.append((name, kwargs))
        return SimpleNamespace(close=close)

    services = SimpleNamespace(**{name: closer(name) for name in VIEW_MODELS})
    services.controller = SimpleNamespace(shutdown=lambda: order.append(("controller", {})))
    services.place_keeper = SimpleNamespace(flush=lambda: order.append(("window place", {})))
    launch.close_services(services, state_left_unsaved=True)
    assert [name for name, _ in order] == ["window place", *VIEW_MODELS, "controller"]
    assert dict(order)["reader"] == {"state_left_unsaved": True}
    order.clear()
    services.place_keeper = None  # the window was never made
    launch.close_services(services)
    assert [name for name, _ in order] == [*VIEW_MODELS, "controller"]
    assert dict(order)["reader"] == {"state_left_unsaved": False}


def test_no_chapter_goes_to_the_trash_after_close_without_saving():
    from memanga.gui.quick.viewmodels.reader_chapters import ReaderChaptersMixin

    finished, flushes = [], []
    removals = SimpleNamespace(waiting=True, finish=lambda saved: finished.append(saved))
    state = SimpleNamespace(load_error=None, flush_pending=lambda _timeout: flushes.append(1) or True)
    me = SimpleNamespace(_controller=SimpleNamespace(state=state),
                         _session=SimpleNamespace(removals=removals))
    ReaderChaptersMixin._finish_removals(me, left_unsaved=True)
    assert (finished, flushes) == ([False], [])
    ReaderChaptersMixin._finish_removals(me)
    assert (finished, flushes) == ([False, True], [1])


def _ended(failed, left_unsaved, remove_after_read=False, late=0):
    controller = SimpleNamespace(
        last_save_failed=failed, state=SimpleNamespace(state_path="state.json"),
        config=SimpleNamespace(reader_remove_after_read=remove_after_read),
        batches=SimpleNamespace(saved_while_closing=[object()] * late))
    return SimpleNamespace(controller=controller,
                           close_flow=SimpleNamespace(state_left_unsaved=left_unsaved))


@pytest.mark.parametrize("left_unsaved", [False, True])
def test_a_failed_last_save_is_told_with_the_chosen_text(left_unsaved):
    from memanga.gui import trash

    shown = []
    services = _ended(True, left_unsaved, remove_after_read=True, late=1)
    text = launch.tell_last_save_failure(services, lambda *args: shown.append(args))
    expected = last_save_text("state.json", left_unsaved=left_unsaved, remove_after_read=True,
                              trash_name=trash.trash_name(), late=1)
    assert text == expected
    assert shown == [(None, "MeManga", expected)]


def test_nothing_is_told_after_a_good_last_save_or_without_a_backend():
    shown = []
    assert launch.tell_last_save_failure(_ended(False, True), shown.append) == ""
    assert launch.tell_last_save_failure(SimpleNamespace(controller=None, close_flow=None),
                                         shown.append) == ""
    assert shown == []


def test_a_message_that_cannot_be_shown_is_logged(caplog):
    def broken(*args):
        raise RuntimeError("no display")

    assert launch.tell_last_save_failure(_ended(True, False), broken) == ""
    assert "The failed last save could not be told" in caplog.text
