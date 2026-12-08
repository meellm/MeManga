"""The background side of a run as the launcher builds it."""

from __future__ import annotations

import pytest

from memanga.gui.quick import launch
from memanga.gui.quick.core.toasts import Toasts

FIELDS = ("events", "worker", "network", "trackers", "tasks", "controller")


@pytest.fixture
def no_threads(monkeypatch):
    """Nothing here may start a thread."""
    from memanga.gui.network_status import NetworkMonitor
    from memanga.gui.tracker_service import TrackerService

    def refuse(*_args, **_kwargs):
        pytest.fail("build_backend starts nothing")

    monkeypatch.setattr(NetworkMonitor, "start", refuse)
    monkeypatch.setattr(TrackerService, "request_drain", refuse)


def test_build_backend_wiring(qapp, config, state, no_threads):
    config.set("gui.max_concurrent_downloads", 4)
    toasts = Toasts()
    controller = launch.build_backend(config, state, toasts)
    try:
        assert controller.worker.network is controller.network
        assert controller.worker.max_concurrent_downloads == 4
        assert controller.toasts is toasts
        assert controller.tasks is not None
        assert controller.pump.running() is False
        assert controller.network._thread is None
        assert controller.trackers._thread is None
    finally:
        controller.shutdown()


def test_tracker_service_follows_the_controller(qapp, config, state, no_threads,
                                                isolated_home):
    from memanga.config import Config
    from memanga.state import State

    controller = launch.build_backend(config, state, Toasts())
    try:
        trackers = controller.trackers
        assert trackers._get_config() is config
        assert trackers._get_state() is state
        assert trackers._network() is controller.network
        controller.config = Config(config_dir=isolated_home / "other")
        controller.state = State(config_dir=isolated_home / "other")
        assert trackers._get_config() is controller.config
        assert trackers._get_state() is controller.state
    finally:
        controller.config, controller.state = config, state
        controller.shutdown()


def test_a_bad_check_host_is_logged(qapp, config, state, no_threads, caplog):
    config.set("gui.network_check_hosts", ["example.com:443", "not a host"])
    with caplog.at_level("WARNING", logger="memanga.gui.quick"):
        controller = launch.build_backend(config, state, Toasts())
    controller.shutdown()
    assert any("gui.network_check_hosts" in r.getMessage() for r in caplog.records)


def test_build_services_without_backend_leaves_the_fields_empty(qapp, config, state,
                                                                 qsettings):
    services = launch.build_services(config, state, qsettings)
    assert all(getattr(services, name) is None for name in FIELDS)


def test_build_services_with_backend_fills_them(qapp, config, state, qsettings, no_threads):
    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        assert all(getattr(services, name) is not None for name in FIELDS)
        controller = services.controller
        assert services.tasks is controller.tasks
        assert services.events is controller.events
        assert services.worker is controller.worker
        assert services.network is controller.network
        assert services.trackers is controller.trackers
        assert controller.toasts is services.toasts
    finally:
        services.controller.shutdown()


def test_build_services_gives_a_shell_view_model_without_a_backend(qapp, config, state,
                                                                    qsettings):
    from memanga.gui.quick.viewmodels.shell import ShellViewModel

    services = launch.build_services(config, state, qsettings)
    assert isinstance(services.shell, ShellViewModel)
    assert services.shell.property("statusText") == "Caught up · auto-check off"


def test_build_services_gives_a_shell_view_model_on_the_backend(qapp, config, state,
                                                                 qsettings, no_threads):
    from memanga.gui.quick.viewmodels.shell import ShellViewModel

    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        assert isinstance(services.shell, ShellViewModel)
        assert services.shell._controller is services.controller
    finally:
        services.shell.close()
        services.controller.shutdown()
