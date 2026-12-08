"""The composition root: one set of services at a time."""

from __future__ import annotations

import pytest

from memanga.gui.quick import runtime


@pytest.fixture(autouse=True)
def _clean():
    runtime.uninstall()
    yield
    runtime.uninstall()


def _services(version="1.0.0"):
    return runtime.Services(config=None, state=None, settings=object(),
                            appearance=object(), chrome=object(), toasts=object(),
                            dialogs=object(), nav=object(), version=version)


def test_services_before_install_is_an_error():
    with pytest.raises(RuntimeError, match="not installed"):
        runtime.services()


def test_install_then_services_returns_it():
    services = _services()
    runtime.install(services)
    assert runtime.services() is services


def test_second_install_is_an_error():
    first = _services("1")
    runtime.install(first)
    with pytest.raises(RuntimeError):
        runtime.install(_services("2"))
    assert runtime.services() is first


def test_uninstall_is_idempotent():
    runtime.install(_services())
    runtime.uninstall()
    runtime.uninstall()
    with pytest.raises(RuntimeError):
        runtime.services()


def test_background_fields_default_to_none():
    services = _services()
    assert [services.events, services.worker, services.network, services.trackers,
            services.tasks, services.controller] == [None] * 6


def test_shell_defaults_to_none():
    assert _services().shell is None


def test_library_defaults_to_none():
    assert _services().library is None


def test_detail_defaults_to_none():
    assert _services().detail is None


def test_reader_defaults_to_none():
    assert _services().reader is None
