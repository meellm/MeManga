"""Tests for the offline-aware behaviour wired into the GUI.

Covers:
  - NetworkMonitor publishes online/offline events on transitions
  - BackgroundWorker short-circuits when offline
  - OfflineBanner shows/hides on events
"""

from __future__ import annotations

import time

import pytest


# ─────────────────────────────────────────────────────────────────────
# NetworkMonitor
# ─────────────────────────────────────────────────────────────────────


class TestNetworkMonitor:
    def test_default_state_is_optimistic(self, event_bus):
        from memanga.gui.network_status import NetworkMonitor
        m = NetworkMonitor(event_bus)
        # Before any probe completes, treat the world as online so the
        # UI doesn't show the banner at startup before we even checked.
        assert m.is_online is True

    def test_offline_probe_marks_offline_and_publishes(self, event_bus, monkeypatch):
        from memanga.gui import network_status as ns
        monkeypatch.setattr(ns, "_tcp_probe", lambda *a, **k: False)
        m = ns.NetworkMonitor(event_bus)

        seen = []
        event_bus.subscribe("network_offline", lambda d: seen.append(("off", d)))
        event_bus.subscribe("network_online", lambda d: seen.append(("on", d)))

        m._probe_and_publish()
        event_bus.poll()
        assert m.is_online is False
        assert ("off", {}) in seen
        assert all(k != "on" for k, _ in seen)

    def test_recovery_publishes_online(self, event_bus, monkeypatch):
        from memanga.gui import network_status as ns
        m = ns.NetworkMonitor(event_bus)

        # Force a confirmed offline state first.
        monkeypatch.setattr(ns, "_tcp_probe", lambda *a, **k: False)
        m._probe_and_publish()
        event_bus.poll()

        # Then come back online.
        monkeypatch.setattr(ns, "_tcp_probe", lambda *a, **k: True)
        seen = []
        event_bus.subscribe("network_online", lambda d: seen.append(d))
        m._probe_and_publish()
        event_bus.poll()
        assert m.is_online is True
        assert seen == [{}]


# ─────────────────────────────────────────────────────────────────────
# Probe semantics (issue #84 — false offline on networks that block
# TCP/53 to public resolvers while normal HTTPS works)
# ─────────────────────────────────────────────────────────────────────


class TestTcpProbe:
    def _patch_connect(self, monkeypatch, exc):
        import memanga.gui.network_status as ns

        def _raise(*a, **k):
            raise exc

        monkeypatch.setattr(ns.socket, "create_connection", _raise)
        return ns

    def test_refused_connection_counts_as_online(self, monkeypatch):
        # A refusal (e.g. RST for TCP/53 on filtered networks) proves
        # the network path works — must not flip the app offline.
        ns = self._patch_connect(monkeypatch, ConnectionRefusedError())
        assert ns._tcp_probe("1.1.1.1", 53, 0.1) is True

    def test_policy_blocked_connection_counts_as_online(self, monkeypatch):
        # Windows 11 reserves DoH resolver IPs and returns WSAEACCES;
        # local policy blocks are not offline evidence either.
        ns = self._patch_connect(monkeypatch, PermissionError())
        assert ns._tcp_probe("1.1.1.1", 443, 0.1) is True

    def test_timeout_counts_as_offline(self, monkeypatch):
        import socket
        ns = self._patch_connect(monkeypatch, socket.timeout())
        assert ns._tcp_probe("1.1.1.1", 53, 0.1) is False

    def test_name_resolution_failure_counts_as_offline(self, monkeypatch):
        import socket
        ns = self._patch_connect(monkeypatch, socket.gaierror())
        assert ns._tcp_probe("cloudflare.com", 443, 0.1) is False

    def test_unreachable_network_counts_as_offline(self, monkeypatch):
        import errno
        ns = self._patch_connect(
            monkeypatch, OSError(errno.ENETUNREACH, "unreachable"))
        assert ns._tcp_probe("1.1.1.1", 53, 0.1) is False


class TestCheckConnectivity:
    def test_falls_back_to_https_when_tcp53_fails(self, monkeypatch):
        from memanga.gui import network_status as ns
        calls = []

        def fake_probe(host, port, timeout):
            calls.append((host, port))
            return port == 443

        monkeypatch.setattr(ns, "_tcp_probe", fake_probe)
        assert ns._check_connectivity() is True
        assert calls[0][1] == 53          # cheap endpoint tried first
        assert calls[1][1] == 443         # then the HTTPS fallback

    def test_stops_at_first_reachable_endpoint(self, monkeypatch):
        from memanga.gui import network_status as ns
        calls = []
        monkeypatch.setattr(
            ns, "_tcp_probe",
            lambda h, p, t: calls.append((h, p)) or True)
        assert ns._check_connectivity() is True
        assert len(calls) == 1

    def test_offline_only_when_every_endpoint_fails(self, monkeypatch):
        from memanga.gui import network_status as ns
        calls = []
        monkeypatch.setattr(
            ns, "_tcp_probe",
            lambda h, p, t: bool(calls.append((h, p))))
        assert ns._check_connectivity() is False
        assert len(calls) == len(ns.PROBE_ENDPOINTS)


# ─────────────────────────────────────────────────────────────────────
# Settings: probe hosts and the on/off switch (issue #337)
# ─────────────────────────────────────────────────────────────────────


class TestConfiguredEndpoints:
    def test_default_is_builtin_list(self, config):
        from memanga.gui import network_status as ns
        assert ns.configured_endpoints(config) == ns.PROBE_ENDPOINTS

    def test_custom_hosts_replace_builtin(self, config):
        from memanga.gui import network_status as ns
        config.set("gui.network_check_hosts",
                   ["192.0.2.1:80", "[2001:db8::1]:443"])
        assert ns.configured_endpoints(config) == (
            ("192.0.2.1", 80), ("2001:db8::1", 443))

    def test_invalid_entries_skipped(self, config):
        from memanga.gui import network_status as ns
        config.set("gui.network_check_hosts",
                   ["https://example.test", "example.test:443", "nope"])
        assert ns.configured_endpoints(config) == (("example.test", 443),)

    @pytest.mark.parametrize("raw", [[], None])
    def test_unset_or_empty_uses_builtin(self, config, raw):
        from memanga.gui import network_status as ns
        config.set("gui.network_check_hosts", raw)
        assert ns.configured_endpoints(config) == ns.PROBE_ENDPOINTS
        assert ns.invalid_hosts(config) == []

    @pytest.mark.parametrize("raw", [
        ["bad"], ["https://example.test", "example.test"], "example.test:443",
    ])
    def test_no_valid_entry_probes_nothing(self, config, raw):
        # A typo in the user's own list must never send probes to the
        # built-in third-party hosts it replaced.
        from memanga.gui import network_status as ns
        config.set("gui.network_check_hosts", raw)
        assert ns.configured_endpoints(config) == ()
        assert ns.invalid_hosts(config) == (raw if isinstance(raw, list)
                                            else [raw])

    def test_invalid_hosts_lists_only_bad_entries(self, config):
        from memanga.gui import network_status as ns
        config.set("gui.network_check_hosts", ["example.test:443", "nope"])
        assert ns.invalid_hosts(config) == ["nope"]

    def test_monitor_without_endpoints_sends_nothing(self, event_bus,
                                                     monkeypatch):
        from memanga.gui import network_status as ns
        calls = []
        monkeypatch.setattr(ns, "_tcp_probe",
                            lambda *a, **k: calls.append(a) or False)
        m = ns.NetworkMonitor(event_bus, endpoints=())
        seen = []
        event_bus.subscribe("network_offline", lambda d: seen.append(d))
        m.start()
        m._probe_and_publish()
        m.force_recheck()
        time.sleep(0.2)
        event_bus.poll()
        assert m._thread is None
        assert calls == []
        assert seen == []
        assert m.is_online is True

    def test_monitor_probes_only_given_endpoints(self, event_bus, monkeypatch):
        from memanga.gui import network_status as ns
        calls = []
        monkeypatch.setattr(
            ns, "_tcp_probe",
            lambda h, p, t: bool(calls.append((h, p))))
        m = ns.NetworkMonitor(event_bus, endpoints=(("192.0.2.1", 80),))
        m._probe_and_publish()
        assert calls == [("192.0.2.1", 80)]


class TestSetEnabled:
    def test_disable_while_offline_restores_online(self, event_bus, monkeypatch):
        from memanga.gui import network_status as ns
        monkeypatch.setattr(ns, "_tcp_probe", lambda *a, **k: False)
        m = ns.NetworkMonitor(event_bus)
        m._probe_and_publish()
        event_bus.poll()
        assert m.is_online is False

        seen = []
        event_bus.subscribe("network_online", lambda d: seen.append(d))
        m.set_enabled(False)
        event_bus.poll()
        assert m.is_online is True
        assert seen == [{}]

    def test_disable_while_online_publishes_nothing(self, event_bus):
        from memanga.gui import network_status as ns
        m = ns.NetworkMonitor(event_bus)
        seen = []
        event_bus.subscribe("network_online", lambda d: seen.append(d))
        m.set_enabled(False)
        event_bus.poll()
        assert m.is_online is True
        assert seen == []

    def test_probe_finishing_after_disable_is_ignored(self, event_bus,
                                                      monkeypatch):
        from memanga.gui import network_status as ns
        m = ns.NetworkMonitor(event_bus)

        def probe_then_disabled(*a, **k):
            m.stop()  # the user turned the check off mid-probe
            return False

        monkeypatch.setattr(ns, "_tcp_probe", probe_then_disabled)
        m._probe_and_publish()
        assert m.is_online is True

    def test_quick_off_then_on_keeps_monitor_running(self, event_bus,
                                                     monkeypatch):
        from memanga.gui import network_status as ns
        monkeypatch.setattr(ns, "_tcp_probe", lambda *a, **k: True)
        m = ns.NetworkMonitor(event_bus)
        m.start()
        try:
            m.set_enabled(False)
            m.set_enabled(True)  # before the old thread noticed the stop
            assert not m._stop.is_set()
            time.sleep(0.8)  # longer than one sleep slice of the loop
            assert m._thread.is_alive()
        finally:
            m.stop()

    def test_stale_probe_cannot_publish_after_off_then_on(self, event_bus,
                                                          monkeypatch):
        # A probe that started before the user turned the check off must
        # not count once it is turned back on before the probe returns.
        from types import SimpleNamespace
        from memanga.gui import network_status as ns
        m = ns.NetworkMonitor(event_bus)
        # Pretend the monitor thread is still alive so start() only
        # re-arms it and spawns nothing: the test stays single-threaded.
        m._thread = SimpleNamespace(is_alive=lambda: True)

        def slow_probe_spanning_toggle(*a, **k):
            m.set_enabled(False)
            m.set_enabled(True)
            return False  # stale "offline" result

        monkeypatch.setattr(ns, "_tcp_probe", slow_probe_spanning_toggle)
        seen = []
        event_bus.subscribe("network_offline", lambda d: seen.append(d))
        m._probe_and_publish()
        event_bus.poll()
        assert not m._stop.is_set()  # re-enabled
        assert m.is_online is True
        assert seen == []

    def test_enable_starts_thread(self, event_bus, monkeypatch):
        from memanga.gui import network_status as ns
        monkeypatch.setattr(ns, "_tcp_probe", lambda *a, **k: True)
        m = ns.NetworkMonitor(event_bus)
        m.set_enabled(True)
        try:
            assert m._thread is not None and m._thread.is_alive()
        finally:
            m.stop()


class TestAppNetworkCheckSetting:
    def _make_app(self, config):
        from memanga.gui.app import MeMangaApp
        return MeMangaApp(config=config)

    def test_disabled_check_never_starts_monitor(self, qapp, theme, config,
                                                 monkeypatch):
        from memanga.gui import network_status as ns
        calls = []
        monkeypatch.setattr(ns, "_tcp_probe",
                            lambda *a, **k: calls.append(a) or True)
        config.set("gui.network_check", False)
        w = self._make_app(config)
        try:
            assert w.network._thread is None
            assert w.network.is_online is True
            time.sleep(0.2)
            assert calls == []
        finally:
            w.worker.shutdown()
            w.close()

    def test_default_starts_monitor_with_configured_hosts(
            self, qapp, theme, config, monkeypatch):
        from memanga.gui import network_status as ns
        monkeypatch.setattr(ns, "_tcp_probe", lambda *a, **k: True)
        config.set("gui.network_check_hosts", ["192.0.2.1:80"])
        w = self._make_app(config)
        try:
            assert w.network._thread is not None
            assert w.network._endpoints == (("192.0.2.1", 80),)
        finally:
            w.worker.shutdown()
            w.close()

    def test_all_invalid_hosts_probe_nothing_and_say_so(
            self, qapp, theme, config, monkeypatch):
        from PySide6.QtWidgets import QLabel
        from memanga.gui import network_status as ns
        calls = []
        monkeypatch.setattr(ns, "_tcp_probe",
                            lambda *a, **k: calls.append(a) or True)
        config.set("gui.network_check_hosts", ["https://router.test"])
        w = self._make_app(config)
        try:
            assert w.network._endpoints == ()
            assert w.network._thread is None
            time.sleep(0.2)
            assert calls == []
            page = w._pages["settings"]
            texts = " ".join(l.text() for l in page.findChildren(QLabel))
            assert "no valid host" in texts
            assert "https://router.test" in texts
            assert "1.1.1.1:53" not in texts
        finally:
            w.worker.shutdown()
            w.close()


# ─────────────────────────────────────────────────────────────────────
# BackgroundWorker offline gates
# ─────────────────────────────────────────────────────────────────────


class _FakeMonitor:
    """Stand-in for NetworkMonitor whose `is_online` is controllable."""
    def __init__(self, online: bool):
        self._online = online

    @property
    def is_online(self):
        return self._online


class TestWorkerOfflineGates:
    def test_check_updates_offline_publishes_error_and_completes(self, event_bus):
        from memanga.gui.workers import BackgroundWorker
        w = BackgroundWorker(event_bus)
        w.network = _FakeMonitor(online=False)

        errors, completes = [], []
        event_bus.subscribe("check_error", lambda d: errors.append(d))
        event_bus.subscribe("check_complete", lambda d: completes.append(d))

        w.check_updates([{"title": "X", "source": "mock.test", "url": "u"}],
                          state=None, config=None)
        event_bus.poll()
        assert errors and errors[0]["title"] == "Offline"
        # errors=1: nothing was checked, so no "No new chapters" outcome.
        # A plain check: neither a download request nor a retry.
        assert completes == [{"results": [], "errors": 1,
                              "queue_all": False, "retry_failed": False}]

    def test_search_offline_short_circuits(self, event_bus):
        from memanga.gui.workers import BackgroundWorker
        w = BackgroundWorker(event_bus)
        w.network = _FakeMonitor(online=False)

        started, complete = [], []
        event_bus.subscribe("search_started", lambda d: started.append(d))
        event_bus.subscribe("search_complete", lambda d: complete.append(d))
        w.search_manga("piece", ["mangadex.org", "mangapill.com"])
        event_bus.poll()
        # Offline events carry seq=-1 so the UI knows they don't
        # correspond to any real search generation.
        assert len(started) == 1
        assert started[0]["query"] == "piece"
        assert started[0]["total_sources"] == 0
        assert complete and complete[0].get("offline") is True

    def test_download_chapter_offline_publishes_error(self, event_bus):
        from memanga.gui.workers import BackgroundWorker
        import types
        w = BackgroundWorker(event_bus)
        w.network = _FakeMonitor(online=False)

        errors = []
        event_bus.subscribe("download_error", lambda d: errors.append(d))
        chapter = types.SimpleNamespace(number="1", url="u")
        w.download_chapter({"title": "X"}, chapter, "/tmp", "pdf", state=None)
        event_bus.poll()
        assert errors and errors[0].get("offline") is True
        assert "Offline" in errors[0]["error"]

    def test_fetch_cover_offline_marks_failed(self, event_bus):
        from memanga.gui.workers import BackgroundWorker
        w = BackgroundWorker(event_bus)
        w.network = _FakeMonitor(online=False)

        class _Cache:
            failed = []
            def mark_failed(self, url): self.failed.append(url)
            def save_to_disk(self, url, content): raise AssertionError("not called")
        cache = _Cache()
        loaded = []
        event_bus.subscribe("cover_loaded", lambda d: loaded.append(d))
        w.fetch_cover("https://x/c.jpg", cache=cache)
        event_bus.poll()
        assert "https://x/c.jpg" in cache.failed
        assert loaded[0].get("offline") is True

    def test_ping_sources_offline_short_circuits(self, event_bus):
        from memanga.gui.workers import BackgroundWorker
        w = BackgroundWorker(event_bus)
        w.network = _FakeMonitor(online=False)

        updated = []
        event_bus.subscribe("sources_health_updated", lambda d: updated.append(d))
        w.ping_sources(["mangadex.org"], state=None)
        event_bus.poll()
        assert updated and updated[0].get("offline") is True

    def test_worker_without_monitor_stays_online(self, event_bus):
        """No monitor wired → treat as online (back-compat for tests
        that don't set up a NetworkMonitor)."""
        from memanga.gui.workers import BackgroundWorker
        w = BackgroundWorker(event_bus)
        assert w.network is None
        assert w._is_offline() is False


# ─────────────────────────────────────────────────────────────────────
# OfflineBanner
# ─────────────────────────────────────────────────────────────────────


class TestOfflineBanner:
    def test_starts_hidden(self, qapp, theme):
        from memanga.gui.components.offline_banner import OfflineBanner
        b = OfflineBanner(None)
        assert b.isHidden()

    def test_shows_on_offline_event(self, qapp, theme, event_bus):
        from memanga.gui.components.offline_banner import OfflineBanner
        b = OfflineBanner(None, events=event_bus)
        event_bus.publish("network_offline", {})
        event_bus.poll()
        assert not b.isHidden()

    def test_hides_on_online_event(self, qapp, theme, event_bus):
        from memanga.gui.components.offline_banner import OfflineBanner
        b = OfflineBanner(None, events=event_bus)
        b.set_online(False)
        assert not b.isHidden()
        event_bus.publish("network_online", {})
        event_bus.poll()
        assert b.isHidden()

    def test_retry_button_invokes_callback(self, qapp, theme):
        from memanga.gui.components.offline_banner import OfflineBanner
        called = []
        b = OfflineBanner(None, on_retry=lambda: called.append(1))
        b._retry_btn.click()
        assert called == [1]

    def test_suppressed_hides_and_release_shows_the_current_state(
            self, qapp, theme, event_bus):
        # The reader's fullscreen suppresses the banner; releasing it
        # shows the online state as it is then, also when it changed
        # while suppressed.
        from memanga.gui.components.offline_banner import OfflineBanner
        b = OfflineBanner(None, events=event_bus)
        b.set_online(False)
        assert not b.isHidden()
        b.set_suppressed(True)
        assert b.isHidden()
        b.set_suppressed(False)
        assert not b.isHidden()  # still offline
        b.set_suppressed(True)
        event_bus.publish("network_online", {})
        event_bus.poll()
        assert b.isHidden()
        b.set_suppressed(False)
        assert b.isHidden()  # online by now
        b.set_suppressed(True)
        event_bus.publish("network_offline", {})
        event_bus.poll()
        assert b.isHidden()  # offline, but suppressed
        b.set_suppressed(False)
        assert not b.isHidden()
