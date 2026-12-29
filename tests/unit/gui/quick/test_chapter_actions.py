"""The chapter list's filters and row actions: the chips, download and
retry with their refusals, sending to Kindle again with its result, and
the row's main action."""

from __future__ import annotations

import pytest

from memanga.email_settings import AppPasswordReader
from memanga.gui.quick.viewmodels import chapters as chapters_module
from memanga.gui.quick.viewmodels.chapters import (KINDLE_OFF, KINDLE_SETUP, NO_MATCH,
                                                   ChaptersViewModel)
from memanga.gui.quick.viewmodels.library import OFFLINE_TOAST

from .conftest import FakeNav, email_on, read_on_a_thread

TITLE = "Berserk"


@pytest.fixture
def nav():
    made = FakeNav()
    made.page = "detail"
    return made


@pytest.fixture
def requests_made(controller):
    made = []
    controller.worker.download_chapter = lambda **kwargs: made.append(kwargs)
    return made


@pytest.fixture
def make_vm(controller, nav):
    """Berserk with 40 chapters: 40 on disk and unread, 39 being read, 38
    read, 37 partial, 36 failed, the rest only listed."""
    made = []

    def make():
        state = controller.state
        controller.config.set("manga", [{"title": TITLE}, {"title": "Claymore"}])
        state.set_available_chapters(TITLE, [
            {"number": str(n), "url": f"https://source.test/{n}", "source": "source.test"}
            for n in range(1, 41)])
        for n in ("40", "39", "38", "37"):
            state.add_downloaded_chapter(TITLE, n)
        state.mark_chapter_read(TITLE, "38")
        state.set_reading_progress(TITLE, "39")
        state.add_partial_chapter(TITLE, "37", failed_pages=[2], total_pages=20)
        state.add_failed_chapter(TITLE, "36", "source.test", "HTTP 500")
        vm = ChaptersViewModel(controller, nav)
        made.append(vm)
        vm.set_series(TITLE)
        return vm

    yield make
    for vm in made:
        vm.close()


def _handler(vm, event):
    handlers = [h for e, h in vm._subscriptions if e == event]
    assert len(handlers) == 1
    return handlers[0]


def _row(vm, num):
    return vm._model.byKey(num)


# 21
def test_chips(make_vm):
    vm = make_vm()
    chips = vm.property("chips")
    assert [c["key"] for c in chips] == ["all", "downloaded", "partial", "not_downloaded",
                                         "unread"]
    assert [c["label"] for c in chips] == ["All", "Downloaded", "Partial", "Not downloaded",
                                           "Unread"]
    assert [c["count"] for c in chips] == ["40", "4", "1", "36", "39"]
    assert [c["selected"] for c in chips] == [True, False, False, False, False]
    assert chips[1]["a11yName"] == "Downloaded, 4 chapters"
    assert chips[2]["a11yName"] == "Partial, 1 chapter"
    assert vm.property("filter") == "all"


def test_set_filter_rebuilds_from_the_cached_read(make_vm):
    vm = make_vm()
    reads = []
    original = vm._read_context
    vm._read_context = lambda *args: (reads.append(1), original(*args))[1]
    vm.setFilter("downloaded")
    assert reads == []
    assert [row[0] for row in vm._model.rows()] == ["40", "39", "38", "37"]
    assert vm.property("filter") == "downloaded"
    assert vm.property("chips")[1]["selected"] is True
    assert vm.property("hasMore") is False  # a filter shows every match
    vm.setFilter("nonsense")
    assert vm.property("filter") == "downloaded"


def test_a_filter_without_matches(make_vm, controller):
    vm = make_vm()
    controller.state.failures.clear_partial(TITLE, "37")
    vm.refresh()
    vm.setFilter("partial")
    assert vm.property("count") == 0
    assert vm.property("chips")[2]["count"] == "0"
    assert vm.property("emptyText") == NO_MATCH


def test_a_new_series_starts_with_all(make_vm, controller):
    vm = make_vm()
    vm.setFilter("unread")
    controller.state.set_available_chapters("Claymore", [{"number": "1"}])
    vm.set_series("Claymore")
    assert vm.property("filter") == "all"


# 22
def test_download_offline_is_refused(make_vm, controller, requests_made):
    vm = make_vm()
    controller.network.is_online = False
    vm.download("35")
    assert controller.toasts.shown == [(OFFLINE_TOAST, "warning")]
    assert requests_made == []


def test_download_of_a_chapter_in_the_queue(make_vm, controller, requests_made):
    vm = make_vm()
    controller.worker.is_pending = lambda task_id: task_id == f"{TITLE}:35"
    vm.download("35")
    assert controller.toasts.shown == [("Chapter 35 is already in the queue", "info")]
    assert requests_made == []


def test_download_queues_and_marks_the_row_at_once(make_vm, controller, requests_made):
    vm = make_vm()
    vm.toggleAll()
    vm.download("35")
    (request,) = requests_made
    assert request["chapter"].number == "35"
    assert request["explicit"] is True
    assert (_row(vm, "35")["action"], _row(vm, "35")["busyText"]) == ("busy", "Queued")
    assert controller.toasts.shown == [("Queued Chapter 35", "info")]


def test_download_of_a_chapter_of_the_backup(make_vm, controller, requests_made):
    vm = make_vm()
    controller.state.set_available_chapters(TITLE, None, [
        {"number": "41", "url": "https://b.test/41", "source": "b.test",
         "source_url": "https://b.test/m", "is_backup": True}], ["https://b.test/m"])
    vm.refresh()
    vm.download("41")
    (request,) = requests_made
    chapter = request["chapter"]
    assert (chapter.number, chapter.url, chapter.source, chapter.is_backup) == (
        "41", "https://b.test/41", "b.test", True)


def test_retry_of_a_partial_and_a_failed_chapter(make_vm, controller, requests_made):
    vm = make_vm()
    vm.toggleAll()
    vm.retry("37")
    vm.retry("36")
    assert [r["chapter"].number for r in requests_made] == ["37", "36"]
    assert controller.toasts.shown == [("Retrying partial Chapter 37", "info"),
                                       ("Queued Chapter 36", "info")]
    assert _row(vm, "36")["kind"] == "queued"


def test_actions_a_row_does_not_offer_do_nothing(make_vm, controller, requests_made):
    vm = make_vm()
    vm.download("40")  # on disk
    vm.retry("35")  # nothing to retry
    vm.download("999")  # not a chapter of the series
    assert requests_made == []
    assert controller.toasts.shown == []


def test_a_request_that_cannot_be_made_says_why(make_vm, controller, requests_made):
    vm = make_vm()
    controller.state.set_available_chapters(TITLE, [{"number": "50"}])
    vm.refresh()
    vm.download("50")
    assert requests_made == []
    assert controller.toasts.shown == [("Chapter URL missing — re-run Check Updates", "error")]


# 23
@pytest.fixture
def undelivered(controller):
    controller.state.failures.add_undelivered(TITLE, "40", "Berserk 40.epub", "SMTP refused")


@pytest.fixture
def kindle(monkeypatch):
    """Kindle delivery as the test sets it; send_pending records."""
    setup = {"sends": True, "settings": "kindle settings"}
    monkeypatch.setattr(chapters_module, "manga_sends_to_kindle",
                        lambda manga, scope: setup["sends"])
    monkeypatch.setattr(chapters_module, "kindle_delivery_settings",
                        lambda config, manga=None, **options: setup["settings"])
    return setup


@pytest.fixture
def sent(controller):
    made = []
    controller.worker.send_pending = lambda *args, **kwargs: made.append((args, kwargs))
    return made


def test_send_refusals(make_vm, controller, undelivered, kindle, sent):
    vm = make_vm()
    assert _row(vm, "40")["send"] == "send"
    kindle["sends"] = False
    vm.send("40")
    kindle["sends"] = True
    kindle["settings"] = None
    vm.send("40")
    assert controller.toasts.shown == [(KINDLE_OFF, "error"), (KINDLE_SETUP, "error")]
    assert sent == []
    assert _row(vm, "40")["send"] == "send"


def test_send_marks_the_row_and_asks_the_worker(make_vm, controller, undelivered, kindle,
                                                sent):
    vm = make_vm()
    vm.send("40")
    ((args, kwargs),) = sent
    assert args == ({"title": TITLE}, "40", controller.state, "kindle settings")
    reader = kwargs.pop("app_password")
    assert isinstance(reader, AppPasswordReader)
    assert reader.config is controller.config
    assert kwargs == {"delete_after_send": controller.config.delivery.delete_after_send}
    assert _row(vm, "40")["send"] == "sending"
    assert controller.toasts.shown == [("Sending Chapter 40 to Kindle", "info")]
    vm.send("40")  # already sending
    assert len(sent) == 1


def test_send_again_reads_no_keyring(make_vm, controller, undelivered, sent,
                                    keyring_reads):
    email_on(controller.config)
    vm = make_vm()
    vm.send("40")
    assert keyring_reads == []
    ((args, kwargs),) = sent
    assert args[3].app_password is None
    read_on_a_thread(kwargs["app_password"], keyring_reads)


@pytest.mark.parametrize("delivered", [True, False])
def test_resend_results(make_vm, controller, undelivered, kindle, sent, delivered):
    vm = make_vm()
    vm.send("40")
    controller.toasts.shown.clear()
    if delivered:
        controller.state.failures.clear_undelivered(TITLE, "40")
    _handler(vm, "kindle_resend_done")({"title": TITLE, "chapter": "40", "sent": delivered})
    if delivered:
        assert controller.toasts.shown == [("Sent Chapter 40 to Kindle", "success")]
        assert _row(vm, "40")["send"] == ""
    else:
        assert controller.toasts.shown == [
            ("Chapter 40 was not sent — see Notifications", "error")]
        assert _row(vm, "40")["send"] == "send"
    assert vm._resends == set()


def test_a_result_not_asked_from_this_page_does_nothing(make_vm, controller, undelivered):
    vm = make_vm()
    _handler(vm, "kindle_resend_done")({"title": TITLE, "chapter": "40", "sent": True})
    assert controller.toasts.shown == []


def test_a_resend_finishing_after_the_page_changed(make_vm, controller, undelivered, kindle,
                                                   sent):
    vm = make_vm()
    vm.send("40")
    controller.toasts.shown.clear()
    controller.state.set_available_chapters("Claymore", [{"number": "1"}])
    vm.set_series("Claymore")
    assert vm._resends == {(TITLE, "40")}
    _handler(vm, "kindle_resend_done")({"title": TITLE, "chapter": "40", "sent": True})
    assert vm._resends == set()
    assert controller.toasts.shown == []


# 24
def test_activate_runs_the_rows_main_action(make_vm, controller, nav, requests_made):
    vm = make_vm()
    vm.toggleAll()
    vm.activate("39")  # current: continue
    vm.activate("40")  # open
    assert nav.calls == [("openReader", TITLE, "39"), ("openReader", TITLE, "40")]
    vm.activate("35")  # download
    vm.activate("36")  # retry
    vm.activate("37")  # retry partial
    assert [r["chapter"].number for r in requests_made] == ["35", "36", "37"]
    vm.activate("35")  # busy now: nothing
    assert len(requests_made) == 3
    assert len(nav.calls) == 2


def test_the_menu_runs_the_rows_actions(make_vm, controller, nav, requests_made, undelivered,
                                        kindle, sent):
    vm = make_vm()
    assert [item["id"] for item in vm.menuFor("40")] == ["open", "markRead", "markPrevious",
                                                         "send"]
    vm.act("40", "open")
    assert nav.calls == [("openReader", TITLE, "40")]
    vm.act("35", "download")
    vm.act("36", "retry")
    assert [r["chapter"].number for r in requests_made] == ["35", "36"]
    vm.act("40", "send")
    assert [args[1] for args, _kwargs in sent] == ["40"]


def test_the_menu_of_nothing(make_vm, controller, nav, requests_made):
    vm = make_vm()
    assert vm.menuFor("999") == []
    vm.act("999", "markRead")  # not a chapter of the series
    vm.act("40", "nonsense")
    vm.act("40", "")
    assert (nav.calls, requests_made, controller.toasts.shown) == ([], [], [])
    assert controller.state.get_read_chapters(TITLE) == ["38"]


def test_the_menus_download_is_off_while_offline(make_vm, controller, requests_made):
    vm = make_vm()
    controller.network.is_online = False
    assert [(i["id"], i["enabled"]) for i in vm.menuFor("35")][-1] == ("download", False)
    vm.act("35", "download")  # went offline while the menu was open
    assert controller.toasts.shown == [(OFFLINE_TOAST, "warning")]
    assert requests_made == []
