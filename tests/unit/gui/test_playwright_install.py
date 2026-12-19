"""The Playwright browser install the desktop app runs.

Covers the parts that don't need a real Playwright install: the
streaming subprocess runner's success, failure and cancel paths and the
install strategies.
"""

from __future__ import annotations


# ─────────────────────────────────────────────────────────────────────
# Streaming installer
# ─────────────────────────────────────────────────────────────────────


class TestStreamingInstaller:
    """Cover the streaming runner without actually launching Playwright.

    We stub `_resolve_install_strategies` to return a synthetic argv
    pointing at a tiny Python one-liner, so the test owns exactly what
    the subprocess will print.
    """

    def _stub_strategies(self, monkeypatch, argvs):
        from memanga import gui as gui_pkg
        monkeypatch.setattr(
            gui_pkg, "_resolve_install_strategies",
            lambda: iter(argvs),
        )

    def test_success_path_calls_on_line_and_returns_ok(self, monkeypatch):
        from memanga.gui import _install_playwright_browsers_stream
        import sys
        argv = [
            sys.executable, "-c",
            "import sys; print('Downloading Firefox 134.0'); "
            "print('50 MiB [==========] 100% 0.0s'); "
            "print('Firefox 134.0 downloaded to /tmp/x'); sys.exit(0)",
        ]
        self._stub_strategies(monkeypatch, [("test", argv)])
        seen: list[str] = []
        ok, err = _install_playwright_browsers_stream(
            on_line=seen.append,
            cancelled=lambda: False,
        )
        assert ok is True
        assert err == ""
        joined = "".join(seen)
        assert "Downloading Firefox" in joined
        assert "100%" in joined
        assert "downloaded to" in joined

    def test_failure_returns_error_text_with_label(self, monkeypatch):
        from memanga.gui import _install_playwright_browsers_stream
        import sys
        argv = [
            sys.executable, "-c",
            "import sys; sys.stderr.write('connection refused\\n'); sys.exit(7)",
        ]
        self._stub_strategies(monkeypatch, [("only", argv)])
        ok, err = _install_playwright_browsers_stream(
            on_line=lambda _l: None,
            cancelled=lambda: False,
        )
        assert ok is False
        assert "only" in err
        assert "exit 7" in err
        assert "connection refused" in err

    def test_cancel_kills_subprocess_and_returns_cancelled(self, monkeypatch):
        from memanga.gui import _install_playwright_browsers_stream
        import sys
        # Loop that prints a line then sleeps, repeatedly. We cancel
        # after the first line is delivered.
        argv = [
            sys.executable, "-c",
            "import time, sys\n"
            "for i in range(100):\n"
            "    print(f'line {i}', flush=True)\n"
            "    time.sleep(0.1)\n",
        ]
        self._stub_strategies(monkeypatch, [("loop", argv)])

        state = {"n": 0}

        def on_line(line):
            state["n"] += 1

        def cancelled():
            return state["n"] >= 1

        ok, err = _install_playwright_browsers_stream(
            on_line=on_line, cancelled=cancelled,
        )
        assert ok is False
        assert err == "cancelled by user"

    def test_falls_through_to_next_strategy_on_failure(self, monkeypatch):
        from memanga.gui import _install_playwright_browsers_stream
        import sys
        bad = [sys.executable, "-c", "import sys; sys.exit(1)"]
        good = [sys.executable, "-c",
                "print('Firefox installed'); import sys; sys.exit(0)"]
        self._stub_strategies(monkeypatch, [("bad", bad), ("good", good)])
        ok, err = _install_playwright_browsers_stream(
            on_line=lambda _l: None,
            cancelled=lambda: False,
        )
        assert ok is True
        assert err == ""

    def test_returns_unknown_when_no_strategies(self, monkeypatch):
        from memanga.gui import _install_playwright_browsers_stream
        self._stub_strategies(monkeypatch, [])
        ok, err = _install_playwright_browsers_stream(
            on_line=lambda _l: None,
            cancelled=lambda: False,
        )
        assert ok is False
        assert "no install strategy available" in err


class TestResolveInstallStrategies:
    def test_every_strategy_installs_firefox_and_chromium(self):
        from memanga import gui as gui_pkg

        strategies = [
            (label, argv) for label, argv in gui_pkg._resolve_install_strategies()
            if not isinstance(argv, gui_pkg._ImportError)
        ]
        assert strategies
        for label, argv in strategies:
            idx = argv.index("install")
            assert argv[idx + 1:] == ["firefox", "chromium"], label
