"""``@guarded``: errors in slots are logged and shown, never raised into Qt."""

from __future__ import annotations

import logging

import pytest

from memanga.gui.quick import runtime
from memanga.gui.quick.core.guard import guarded


class _Toasts:
    def __init__(self):
        self.errors = []

    def error(self, text):
        self.errors.append(text)


@pytest.fixture(autouse=True)
def _clean():
    runtime.uninstall()
    yield
    runtime.uninstall()


def _install(toasts):
    runtime.install(runtime.Services(
        config=None, state=None, settings=object(), appearance=object(), chrome=object(),
        toasts=toasts, dialogs=object(), nav=object(), version="1.0.0"))


def _boom():
    raise ValueError("it broke\non two lines")


def test_guarded_returns_the_result():
    assert guarded(lambda a, b=0: a + b)(2, b=3) == 5


def test_guarded_logs_and_swallows_an_exception(caplog):
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        assert guarded(_boom)() is None
    (record,) = [r for r in caplog.records if r.name == "memanga.gui.quick"]
    assert "_boom" in record.getMessage()
    assert record.exc_info is not None and record.exc_info[0] is ValueError


def test_guarded_shows_an_error_toast_when_services_are_installed():
    toasts = _Toasts()
    _install(toasts)
    guarded(_boom)()
    assert toasts.errors == ["it broke on two lines"]


def test_guarded_works_without_services():
    assert guarded(_boom)() is None
    _install(None)
    assert guarded(_boom)() is None


def test_guarded_keeps_the_function_name():
    def open_series(key):
        """Opens a series."""

    wrapped = guarded(open_series)
    assert wrapped.__name__ == "open_series"
    assert wrapped.__doc__ == "Opens a series."
    assert wrapped.__wrapped__ is open_series


@pytest.mark.parametrize("kind", [KeyboardInterrupt, SystemExit])
def test_guarded_lets_interrupts_through(kind):
    def stop():
        raise kind

    with pytest.raises(kind):
        guarded(stop)()


def test_guarded_toast_text_is_redacted(monkeypatch):
    from memanga import output

    monkeypatch.setattr(output, "_secrets", set())
    toasts = _Toasts()
    _install(toasts)

    def leak():
        raise RuntimeError("login failed password=hunter22")

    guarded(leak)()
    assert toasts.errors and "hunter22" not in toasts.errors[0]

