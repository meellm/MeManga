"""Tests for memanga.doctor health checks (#250).

Network and browser work is stubbed: SMTP login, crontab and Playwright
are replaced with fakes so the suite stays offline and deterministic.
"""

import errno
import json
import os
import sys
import types
from pathlib import Path

import pytest

from memanga import doctor
from memanga.emailer import EmailAuthError, EmailTimeoutError


def _run_result(returncode=0, stdout=""):
    return types.SimpleNamespace(returncode=returncode, stdout=stdout, stderr="")


class _FakeDist:
    """Stand-in for an ``importlib.metadata`` distribution."""

    def __init__(self, site, version, direct_url=None):
        self.version = version
        self._site = Path(site)
        self._path = self._site / f"memanga-{version}.dist-info"
        self._direct_url = direct_url

    def read_text(self, name):
        if name == "direct_url.json" and self._direct_url is not None:
            return json.dumps(self._direct_url)
        return None

    def locate_file(self, path):
        return self._site / path


def _use_dist(monkeypatch, dist):
    from importlib import metadata

    def fake(name):
        if dist is None:
            raise metadata.PackageNotFoundError(name)
        return dist
    monkeypatch.setattr(metadata, "distribution", fake)


class TestRuntime:
    @pytest.fixture(autouse=True)
    def _not_frozen(self, monkeypatch):
        monkeypatch.delattr(sys, "frozen", raising=False)

    def test_source_checkout_without_metadata(self, tmp_path):
        package_dir = tmp_path / "memanga"
        package_dir.mkdir()
        (tmp_path / "pyproject.toml").write_text("[project]\n")
        assert doctor._install_mode(package_dir, {"version": None}) == "source"

    def test_no_metadata_and_no_checkout_is_unknown(self, tmp_path):
        package_dir = tmp_path / "memanga"
        package_dir.mkdir()
        assert doctor._install_mode(package_dir, {"version": None}) == "unknown"

    def test_frozen_build_wins(self, monkeypatch, tmp_path):
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        (tmp_path / "pyproject.toml").write_text("[project]\n")
        info = {"version": "1.2.3", "matches": True, "editable": True}
        assert doctor._install_mode(tmp_path / "memanga", info) == "frozen"

    def test_matching_metadata_is_installed(self, monkeypatch, tmp_path):
        (tmp_path / "memanga").mkdir()
        _use_dist(monkeypatch, _FakeDist(tmp_path, "1.2.3"))
        info = doctor._distribution_info(tmp_path / "memanga")
        assert info["matches"] is True
        assert info["editable"] is None
        assert info["location"] and info["metadata_path"]
        assert doctor._install_mode(tmp_path / "memanga", info) == "installed"

    def test_editable_metadata_points_at_checkout(self, monkeypatch, tmp_path):
        checkout = tmp_path / "checkout"
        (checkout / "memanga").mkdir(parents=True)
        (checkout / "pyproject.toml").write_text("[project]\n")
        dist = _FakeDist(tmp_path / "site", "1.2.3", direct_url={
            "url": checkout.as_uri(), "dir_info": {"editable": True}})
        _use_dist(monkeypatch, dist)
        info = doctor._distribution_info(checkout / "memanga")
        assert info["matches"] is True
        assert info["editable"] is True
        assert doctor._install_mode(checkout / "memanga", info) == "editable"

    def test_unrelated_metadata_is_ignored(self, monkeypatch, tmp_path):
        checkout = tmp_path / "checkout"
        (checkout / "memanga").mkdir(parents=True)
        (checkout / "pyproject.toml").write_text("[project]\n")
        (tmp_path / "site" / "memanga").mkdir(parents=True)
        _use_dist(monkeypatch, _FakeDist(tmp_path / "site", "0.0.1"))
        info = doctor._distribution_info(checkout / "memanga")
        assert info["matches"] is False
        assert doctor._install_mode(checkout / "memanga", info) == "source"

    def test_stale_local_metadata_in_checkout_is_source(self, monkeypatch, tmp_path):
        # e.g. a leftover memanga.egg-info next to the package in a checkout
        (tmp_path / "memanga").mkdir()
        (tmp_path / "pyproject.toml").write_text("[project]\n")
        _use_dist(monkeypatch, _FakeDist(tmp_path, "1.2.3"))
        info = doctor._distribution_info(tmp_path / "memanga")
        assert info["matches"] is True
        assert doctor._install_mode(tmp_path / "memanga", info) == "source"

    def test_matching_version_mismatch_warns(self, monkeypatch, tmp_path):
        (tmp_path / "memanga").mkdir()
        monkeypatch.setattr(doctor, "__file__", str(tmp_path / "memanga" / "doctor.py"))
        _use_dist(monkeypatch, _FakeDist(tmp_path, "0.0.1"))
        result = doctor.check_runtime()
        assert result.status == doctor.WARNING
        assert "0.0.1" in result.message
        assert result.details["dist_version"] == "0.0.1"
        assert result.details["dist_matches"] is True
        assert result.details["install_mode"] == "installed"

    def test_stale_local_version_mismatch_does_not_warn(self, monkeypatch, tmp_path):
        (tmp_path / "memanga").mkdir()
        (tmp_path / "pyproject.toml").write_text("[project]\n")
        monkeypatch.setattr(doctor, "__file__", str(tmp_path / "memanga" / "doctor.py"))
        _use_dist(monkeypatch, _FakeDist(tmp_path, "0.0.1"))
        result = doctor.check_runtime()
        assert result.status == doctor.OK
        assert result.details["dist_matches"] is True
        assert result.details["install_mode"] == "source"

    def test_editable_version_mismatch_warns(self, monkeypatch, tmp_path):
        checkout = tmp_path / "checkout"
        (checkout / "memanga").mkdir(parents=True)
        (checkout / "pyproject.toml").write_text("[project]\n")
        monkeypatch.setattr(doctor, "__file__", str(checkout / "memanga" / "doctor.py"))
        _use_dist(monkeypatch, _FakeDist(tmp_path / "site", "0.0.1", direct_url={
            "url": checkout.as_uri(), "dir_info": {"editable": True}}))
        result = doctor.check_runtime()
        assert result.status == doctor.WARNING
        assert result.details["install_mode"] == "editable"

    def test_unrelated_version_mismatch_does_not_warn(self, monkeypatch, tmp_path):
        (tmp_path / "memanga").mkdir()
        _use_dist(monkeypatch, _FakeDist(tmp_path, "0.0.1"))
        result = doctor.check_runtime()
        assert result.status == doctor.OK
        assert result.details["version"] == doctor.__version__
        assert result.details["dist_version"] == "0.0.1"
        assert result.details["dist_matches"] is False
        assert result.details["install_mode"] != "installed"

    def test_no_metadata_reports_imported_code(self, monkeypatch):
        _use_dist(monkeypatch, None)
        result = doctor.check_runtime()
        assert result.status == doctor.OK
        assert result.details["version"] == doctor.__version__
        assert result.details["dist_version"] is None
        assert result.details["python_version"]
        assert result.details["package_path"]


class TestLocalPathChecks:
    def test_fresh_home_is_ok(self, config, state):
        assert doctor.check_config(config).status == doctor.OK
        assert doctor.check_state(config, state).status == doctor.OK
        assert doctor.check_download_dir(config).status == doctor.OK

    def test_invalid_yaml_fails(self, config):
        config.config_path.write_text("manga: [unclosed\n", encoding="utf-8")
        result = doctor.check_config(config)
        assert result.status == doctor.FAIL
        assert "YAML" in result.message

    def test_non_mapping_yaml_fails(self, config):
        config.config_path.write_text("- just\n- a list\n", encoding="utf-8")
        assert doctor.check_config(config).status == doctor.FAIL

    def test_invalid_setting_warns_without_its_value(self, config):
        # Issue #293.
        from memanga.config import Config
        config.config_path.write_text(
            "email:\n  smtp_port: bad-port-value\n  app_password: 987654321\n",
            encoding="utf-8")
        loaded = Config(config.config_dir, tolerate_errors=True)
        result = doctor.check_config(loaded)
        assert result.status == doctor.WARNING
        assert "email.smtp_port" in result.message
        assert "email.app_password" in result.message
        shown = repr(result.to_dict())
        assert "bad-port-value" not in shown
        assert "987654321" not in shown

    def test_section_that_is_not_a_mapping_fails(self, config):
        # Issue #293: loading it would lose the section on the next save.
        from memanga.config import Config
        config.config_path.write_text("email: oops\n", encoding="utf-8")
        loaded = Config(config.config_dir, tolerate_errors=True)
        result = doctor.check_config(loaded)
        assert result.status == doctor.FAIL
        assert "email: expected a section" in result.message

    def test_newer_config_schema_fails(self, config):
        """Issue #409: valid YAML that Config refuses to load is not OK."""
        from memanga.config import Config
        config.config_path.write_text("schema_version: 99\n", encoding="utf-8")
        loaded = Config(config.config_dir, tolerate_errors=True)
        result = doctor.check_config(loaded)
        assert result.status == doctor.FAIL
        assert "newer" in result.message
        assert "update MeManga" in result.message

    def test_newer_state_schema_fails(self, config, isolated_home):
        from memanga.state import State
        cfg_dir = isolated_home / ".config" / "memanga"
        (cfg_dir / "state.json").write_text('{"schema_version": 99}', encoding="utf-8")
        result = doctor.check_state(config, State(config_dir=cfg_dir))
        assert result.status == doctor.FAIL
        assert "newer" in result.message

    def test_corrupt_state_fails(self, config, state):
        state.state_path.write_text("{not json", encoding="utf-8")
        result = doctor.check_state(config, state)
        assert result.status == doctor.FAIL
        assert "JSON" in result.message

    def test_state_recovered_on_load_warns(self, config, isolated_home):
        from memanga.state import State
        cfg_dir = isolated_home / ".config" / "memanga"
        (cfg_dir / "state.json").write_text("{not json", encoding="utf-8")
        state = State(config_dir=cfg_dir)
        result = doctor.check_state(config, state)
        assert result.status == doctor.WARNING
        assert result.details["preserved_copy"] == str(state.preserved_path)
        assert "kept as" in result.message

    def test_failed_restore_reports_load_error_first(
            self, config, isolated_home, monkeypatch):
        """The damaged file is still in place after a failed restore;
        doctor reports State's own message, not a generic JSON error."""
        import os
        from memanga.state import State
        cfg_dir = isolated_home / ".config" / "memanga"
        (cfg_dir / "state.json.bak").write_text('{"manga": {}}', encoding="utf-8")
        (cfg_dir / "state.json").write_text("{not json", encoding="utf-8")
        real_replace = os.replace

        def replace(src, dst):
            if str(dst) == str(cfg_dir / "state.json"):
                raise OSError(28, "No space left on device")
            return real_replace(src, dst)
        monkeypatch.setattr("memanga.persist.os.replace", replace)
        state = State(config_dir=cfg_dir)

        result = doctor.check_state(config, state)
        assert result.status == doctor.FAIL
        assert result.message.startswith("State file could not be loaded:")
        assert "could not be written back" in result.message
        assert "not valid JSON" not in result.message
        assert (cfg_dir / "state.json").read_text(encoding="utf-8") == "{not json"

    def test_download_path_that_is_a_file_fails(self, config, tmp_path):
        target = tmp_path / "not-a-dir"
        target.write_text("x")
        config.set("delivery.download_dir", str(target))
        assert doctor.check_download_dir(config).status == doctor.FAIL

    def test_unwritable_download_dir_fails(self, config, tmp_path, monkeypatch):
        target = tmp_path / "dl"
        target.mkdir()
        config.set("delivery.download_dir", str(target))
        monkeypatch.setattr(doctor, "_probe_writable", lambda d: "Permission denied")
        result = doctor.check_download_dir(config)
        assert result.status == doctor.FAIL
        assert "Permission denied" in result.message

    def test_probe_leaves_nothing_behind(self, tmp_path):
        assert doctor._probe_writable(tmp_path) is None
        assert list(tmp_path.iterdir()) == []

    def test_probe_of_a_folder_that_refuses_files_stops_at_once(
            self, tmp_path, monkeypatch):
        """A refused file is never retried (old Pythons on Windows tried
        again almost without end, so doctor hung)."""
        creates = []

        def refuse(path, flags, *args, **kwargs):
            creates.append(path)
            raise PermissionError(errno.EACCES, "Permission denied", path)

        with monkeypatch.context() as m:
            m.setattr(os, "open", refuse)
            error = doctor._probe_writable(tmp_path)
        assert error == "Permission denied"
        assert len(creates) == 1
        assert list(tmp_path.iterdir()) == []


def _saved(monkeypatch, password, *, unread=False):
    """The saved app password as the checks find it; returns the
    ``prompt`` of each look."""
    asked = []

    def stored(cfg, *, prompt=True):
        asked.append(prompt)
        return password, unread

    monkeypatch.setattr(doctor, "stored_app_password", stored)
    return asked


class TestEmailAndKeyring:
    def test_email_skipped_in_local_mode(self, config):
        assert doctor.check_email(config).status == doctor.SKIP

    def test_email_mode_missing_password_fails(self, config, monkeypatch):
        config.set("delivery.mode", "email")
        config.set("email.kindle_email", "me@kindle.com")
        config.set("email.sender_email", "me@gmail.com")
        _saved(monkeypatch, "")
        result = doctor.check_email(config)
        assert result.status == doctor.FAIL
        assert "app password" in result.message
        assert result.details["app_password_set"] is False

    def test_email_mode_complete_is_ok(self, config, monkeypatch):
        config.set("delivery.mode", "email")
        config.set("email.kindle_email", "me@kindle.com")
        config.set("email.sender_email", "me@gmail.com")
        _saved(monkeypatch, "secret-pw")
        result = doctor.check_email(config)
        assert result.status == doctor.OK
        assert "secret-pw" not in repr(result.to_dict())

    @pytest.mark.parametrize("fmt, status", [
        ("pdf", doctor.OK), ("epub", doctor.OK),
        ("cbz", doctor.WARNING), ("zip", doctor.WARNING),
        ("jpg", doctor.WARNING),
    ])
    def test_email_mode_warns_on_format_kindle_rejects(
            self, config, monkeypatch, fmt, status):
        # Issue #362: chapters in these formats are saved but not sent.
        config.set("delivery.mode", "email")
        config.set("delivery.output_format", fmt)
        config.set("email.kindle_email", "me@kindle.com")
        config.set("email.sender_email", "me@gmail.com")
        _saved(monkeypatch, "secret-pw")
        result = doctor.check_email(config)
        assert result.status == status
        assert result.details["output_format"] == fmt
        if status == doctor.WARNING:
            assert "can't be sent to Kindle" in result.message
            assert "pdf or epub" in result.message

    def _unread(self, config, monkeypatch, **values):
        for key, value in {"delivery.mode": "email", "email.kindle_email": "reader@example.com",
                           "email.sender_email": "sender@example.com", **values}.items():
            config.set(key, value)
        asked = _saved(monkeypatch, "", unread=True)
        result = doctor.check_email(config)
        assert asked == [False]
        assert result.details["app_password_set"] is None
        return result

    def test_a_password_that_could_not_be_read_is_a_warning(self, config, monkeypatch):
        result = self._unread(config, monkeypatch)
        assert (result.status, result.message) == (doctor.WARNING, doctor.PASSWORD_UNREAD)

    def test_an_unread_password_is_not_among_what_is_missing(self, config, monkeypatch):
        result = self._unread(config, monkeypatch, **{"email.kindle_email": ""})
        assert result.status == doctor.FAIL
        assert result.message == ("Email delivery is missing: Kindle email. "
                                  + doctor.PASSWORD_UNREAD)

    def test_an_unread_password_and_a_refused_format_are_both_told(self, config, monkeypatch):
        result = self._unread(config, monkeypatch, **{"delivery.output_format": "cbz"})
        assert result.status == doctor.WARNING
        assert result.message.startswith(doctor.PASSWORD_UNREAD + " Chapters won't be sent: CBZ")
        assert "is configured" not in result.message

    def test_local_mode_ignores_output_format(self, config):
        config.set("delivery.output_format", "cbz")
        assert doctor.check_email(config).status == doctor.SKIP

    def test_plaintext_password_in_config_warns(self, config):
        config.set("email.app_password", "secret-pw")
        result = doctor.check_keyring(config)
        assert result.status == doctor.WARNING
        assert "secret-pw" not in repr(result.to_dict())

    def test_keyring_not_needed_for_local_delivery(self, config):
        assert doctor.check_keyring(config).status == doctor.SKIP

    def test_unusable_password_file_fails_email_check(self, config, monkeypatch,
                                                      tmp_path):
        # Issue #247: say why instead of "app password missing".
        config.set("delivery.mode", "email")
        monkeypatch.setenv("MEMANGA_SMTP_PASSWORD_FILE", str(tmp_path / "missing"))
        result = doctor.check_email(config)
        assert result.status == doctor.FAIL
        assert "MEMANGA_SMTP_PASSWORD_FILE" in result.message
        assert "cannot read" in result.message
        # Log redaction must leave the actionable message readable.
        from memanga.output import redact
        assert redact(result.message) == result.message

    def test_env_password_does_not_need_keyring(self, config, monkeypatch):
        config.set("delivery.mode", "email")
        monkeypatch.setenv("MEMANGA_SMTP_PASSWORD", "secret-pw")
        monkeypatch.setattr(doctor, "_keyring_backend", lambda: dict(
            available=False, backend="keyring.backends.fail.Keyring", plaintext=False))
        result = doctor.check_keyring(config)
        assert result.status == doctor.OK
        assert result.details["password_source"] == "MEMANGA_SMTP_PASSWORD"
        assert "secret-pw" not in repr(result.to_dict())

    @pytest.mark.parametrize("backend, expected", [
        (dict(available=True, backend="keyring.backends.SecretService.Keyring", plaintext=False), doctor.OK),
        (dict(available=False, backend="keyring.backends.fail.Keyring", plaintext=False), doctor.WARNING),
        (dict(available=True, backend="keyrings.alt.file.PlaintextKeyring", plaintext=True), doctor.WARNING),
    ])
    def test_keyring_backend_in_email_mode(self, config, monkeypatch, backend, expected):
        config.set("delivery.mode", "email")
        monkeypatch.setattr(doctor, "_keyring_backend", lambda: dict(backend))
        assert doctor.check_keyring(config).status == expected


class TestSmtp:
    def _email_config(self, config, monkeypatch, password="secret-pw"):
        config.set("email.sender_email", "me@gmail.com")
        monkeypatch.setattr(doctor, "stored_app_password", lambda cfg: (password, False))

    def test_skipped_unless_live(self, config, monkeypatch):
        def boom(*a, **k):
            raise AssertionError("must not touch the network")
        monkeypatch.setattr(doctor, "_smtp_login", boom)
        assert doctor.check_smtp(config).status == doctor.SKIP

    def test_live_login_ok(self, config, monkeypatch):
        self._email_config(config, monkeypatch)
        calls = []
        monkeypatch.setattr(doctor, "_smtp_login",
                            lambda *a, **k: calls.append((a, k)))
        result = doctor.check_smtp(config, live=True)
        assert result.status == doctor.OK
        assert calls == [(("smtp.gmail.com", 587, "me@gmail.com", "secret-pw"),
                          {"timeout": 60, "smtp_tls": "auto"})]

    def test_live_login_uses_the_tls_setting(self, config, monkeypatch):
        # Issue #366: the login is secured the way delivery is.
        self._email_config(config, monkeypatch)
        config.set("email.smtp_port", 465)
        config.set("email.smtp_tls", "implicit")
        calls = []
        monkeypatch.setattr(doctor, "_smtp_login",
                            lambda *a, **k: calls.append((a, k)))
        result = doctor.check_smtp(config, live=True)
        assert result.status == doctor.OK
        assert calls[0][0][1] == 465
        assert calls[0][1]["smtp_tls"] == "implicit"
        assert result.details["smtp_tls"] == "implicit"

    def test_smtp_login_reaches_implicit_tls(self):
        from unittest.mock import MagicMock, patch
        with patch("smtplib.SMTP_SSL", return_value=MagicMock()) as factory, \
                patch("smtplib.SMTP") as plain:
            doctor._smtp_login("smtp.example.invalid", 465,
                               "sender@example.invalid", "test-app-password",
                               timeout=5, smtp_tls="auto")
        plain.assert_not_called()
        assert factory.call_args.args == ("smtp.example.invalid", 465)

    def test_auth_failure(self, config, monkeypatch):
        self._email_config(config, monkeypatch)

        def fail(*a, **k):
            raise EmailAuthError("SMTP authentication failed")
        monkeypatch.setattr(doctor, "_smtp_login", fail)
        result = doctor.check_smtp(config, live=True)
        assert result.status == doctor.FAIL
        assert "authentication" in result.message

    def test_error_message_masks_password(self, config, monkeypatch):
        self._email_config(config, monkeypatch)

        def fail(*a, **k):
            raise OSError("connection reset while sending secret-pw")
        monkeypatch.setattr(doctor, "_smtp_login", fail)
        result = doctor.check_smtp(config, live=True)
        assert result.status == doctor.FAIL
        assert "secret-pw" not in result.message

    def test_timeout_is_configurable_and_reported(self, config, monkeypatch):
        # Issue #361: the login uses email.smtp_timeout and says it timed out.
        self._email_config(config, monkeypatch)
        config.set("email.smtp_timeout", 7)
        seen = []

        def stall(*a, timeout=None, **k):
            seen.append(timeout)
            raise EmailTimeoutError(
                "SMTP server smtp.gmail.com:587 did not respond within 7 seconds")
        monkeypatch.setattr(doctor, "_smtp_login", stall)
        result = doctor.check_smtp(config, live=True)
        assert seen == [7]
        assert result.status == doctor.FAIL
        assert "did not respond within 7 seconds" in result.message

    @pytest.mark.parametrize("unread, said", [(False, "are required"), (True, "could not be read")])
    def test_missing_credentials_fail_without_network(self, config, monkeypatch, unread, said):
        monkeypatch.setattr(doctor, "stored_app_password", lambda cfg: ("", unread))
        monkeypatch.setattr(doctor, "_smtp_login", lambda *a, **k: pytest.fail("network"))
        result = doctor.check_smtp(config, live=True)
        assert result.status == doctor.FAIL and said in result.message


class TestScheduler:
    def _line(self, python=sys.executable):
        return f"0 6 * * * cd /opt/memanga && {python} -m memanga check --auto --quiet >> /opt/memanga/memanga.log 2>&1"

    def _check(self, config, stdout="", returncode=0, system="Linux"):
        runner = lambda *a, **k: _run_result(returncode, stdout)
        return doctor.check_scheduler(config, runner=runner, system=system)

    def test_enabled_and_installed_ok(self, config):
        config.set("cron.enabled", True)
        result = self._check(config, self._line() + "\n")
        assert result.status == doctor.OK
        assert result.details["installed"] is True

    def test_nothing_configured_ok(self, config):
        assert self._check(config, "", returncode=1).status == doctor.OK

    def test_enabled_but_not_installed_warns(self, config):
        config.set("cron.enabled", True)
        result = self._check(config, "", returncode=1)
        assert result.status == doctor.WARNING
        assert "cron install" in result.message

    def test_installed_but_disabled_warns(self, config):
        assert self._check(config, self._line()).status == doctor.WARNING

    def test_invalid_time_fails(self, config):
        config.set("cron.enabled", True)
        config.set("cron.time", "25:99")
        assert self._check(config, self._line()).status == doctor.FAIL

    def test_missing_interpreter_warns(self, config):
        config.set("cron.enabled", True)
        result = self._check(config, self._line("/nonexistent/venv/bin/python3"))
        assert result.status == doctor.WARNING

    def test_duplicate_entries_warn(self, config):
        config.set("cron.enabled", True)
        line = self._line()
        assert self._check(config, f"{line}\n{line}\n").status == doctor.WARNING

    def test_wrapped_entry_is_accepted(self, config):
        """Hand-written wrappers such as flock + bash -lc stay valid."""
        config.set("cron.enabled", True)
        line = (f"0 5 * * * /usr/bin/flock -n /tmp/x.lock /bin/bash -lc "
                f"'cd /opt/memanga && {sys.executable} -m memanga check --auto --quiet'")
        assert self._check(config, line).status == doctor.OK

    def test_config_dir_entry_is_accepted(self, config):
        """#221: `cron install` under --config-dir puts the option before
        the `check` command."""
        from memanga.cron import build_cron_line
        config.set("cron.enabled", True)
        line = build_cron_line(0, 6, "/opt/memanga", sys.executable,
                               config_dir="/srv/My Manga/cfg")
        assert self._check(config, line + "\n").status == doctor.OK

    def test_managed_entries_are_reported(self, config):
        """#231: hand-written entries still count as installed, but only
        the marked one is listed as managed by `cron install`."""
        from memanga.cron import build_cron_line
        config.set("cron.enabled", True)
        managed = build_cron_line(0, 6, "/opt/memanga", sys.executable)
        result = self._check(config, f"{managed}\n")
        assert result.status == doctor.OK
        assert result.details["managed_entries"] == [managed]

        result = self._check(config, self._line())
        assert result.status == doctor.OK
        assert result.details["managed_entries"] == []

    def test_legacy_and_managed_entries_warn(self, config):
        from memanga.cron import build_cron_line
        config.set("cron.enabled", True)
        managed = build_cron_line(0, 6, "/opt/memanga", sys.executable)
        result = self._check(config, f"{self._line()}\n{managed}\n")
        assert result.status == doctor.WARNING
        assert "crontab -e" in result.message

    def test_config_dir_equals_form_is_accepted(self, config):
        config.set("cron.enabled", True)
        line = (f"0 6 * * * {sys.executable} -m memanga "
                f"--config-dir=/srv/cfg check --auto --quiet")
        assert self._check(config, line).status == doctor.OK

    def test_config_dir_without_check_warns(self, config):
        config.set("cron.enabled", True)
        line = f"0 6 * * * {sys.executable} -m memanga --config-dir /srv/cfg status"
        assert self._check(config, line).status == doctor.WARNING

    def test_crontab_unavailable(self, config):
        def missing(*a, **k):
            raise FileNotFoundError("crontab")
        assert doctor.check_scheduler(config, runner=missing, system="Linux").status == doctor.SKIP
        config.set("cron.enabled", True)
        assert doctor.check_scheduler(config, runner=missing, system="Linux").status == doctor.WARNING

    def test_windows_task_query(self, config):
        config.set("cron.enabled", True)
        calls = []

        def runner(argv, **k):
            calls.append(argv)
            return _run_result(0)
        result = doctor.check_scheduler(config, runner=runner, system="Windows")
        assert result.status == doctor.OK
        assert calls[0][:2] == ["schtasks", "/query"]

    def test_windows_task_query_decodes_with_the_console_page(
            self, config, monkeypatch):
        """A localized schtasks message must never fail to decode."""
        monkeypatch.setattr(doctor, "console_output_kwargs",
                            lambda: {"encoding": "cp857", "errors": "replace"})
        seen = []

        def runner(argv, **kwargs):
            seen.append(kwargs)
            return _run_result(1)
        doctor.check_scheduler(config, runner=runner, system="Windows")
        assert seen[0]["encoding"] == "cp857"
        assert seen[0]["errors"] == "replace"
        assert seen[0]["text"] is True


class TestSources:
    def test_no_cache_skips(self, config, state):
        assert doctor.check_sources(config, state).status == doctor.SKIP

    def test_tracked_source_in_error_warns(self, config, state):
        config.set("manga", [dict(title="A", source="good.test", url="https://good.test/a"),
                             dict(title="B", sources=[dict(source="bad.test", url="https://bad.test/b")])])
        state.update_source_health("good.test", True)
        for _ in range(3):
            state.update_source_health("bad.test", False, "boom")
        state.update_source_health("other.test", False, "x")
        result = doctor.check_sources(config, state)
        assert result.status == doctor.WARNING
        assert result.details["tracked_errors"] == ["bad.test"]
        assert result.details["cached"] == 3
        assert result.details["no_source"] == 0

    def test_counts_manga_without_a_source(self, config, state):
        config.set("manga", [dict(title="A", source="good.test", url="https://good.test/a"),
                             dict(title="B", status="plan", sources=[]),
                             dict(title="C", sources=[dict(url="")])])
        state.update_source_health("good.test", True)
        result = doctor.check_sources(config, state)
        assert result.status == doctor.OK
        assert result.details["no_source"] == 2
        assert result.details["tracked"] == ["good.test"]

    def test_untracked_errors_do_not_warn(self, config, state):
        for _ in range(3):
            state.update_source_health("other.test", False, "x")
        result = doctor.check_sources(config, state)
        assert result.status == doctor.OK
        assert result.details["error"] == 1


class TestBrowsers:
    def _installed(self, launched=None, error=None):
        return dict(installed=True, executable="/x", launched=launched, error=error)

    def test_matches_gui_required_browsers(self):
        from memanga.gui import _REQUIRED_BROWSERS
        assert doctor.REQUIRED_BROWSERS == _REQUIRED_BROWSERS

    def test_playwright_missing_fails(self, monkeypatch):
        def no_playwright(launch):
            raise ImportError("playwright")
        monkeypatch.setattr(doctor, "_probe_browsers", no_playwright)
        result = doctor.check_browsers()
        assert result.status == doctor.FAIL
        assert "not installed" in result.message

    def test_missing_browser_fails(self, monkeypatch):
        probe = dict(firefox=self._installed(),
                     chromium=dict(installed=False, executable="/y", launched=None, error=None))
        monkeypatch.setattr(doctor, "_probe_browsers", lambda launch: probe)
        result = doctor.check_browsers()
        assert result.status == doctor.FAIL
        assert "chromium" in result.message
        assert "playwright install" in result.message

    def test_installed_ok_without_launch(self, monkeypatch):
        seen = []

        def probe(launch):
            seen.append(launch)
            return dict(firefox=self._installed(), chromium=self._installed())
        monkeypatch.setattr(doctor, "_probe_browsers", probe)
        result = doctor.check_browsers()
        assert result.status == doctor.OK
        assert seen == [False]

    def test_launch_failure_fails(self, monkeypatch):
        probe = dict(firefox=self._installed(launched=True),
                     chromium=self._installed(launched=False, error="crashed"))
        monkeypatch.setattr(doctor, "_probe_browsers", lambda launch: probe)
        result = doctor.check_browsers(launch=True)
        assert result.status == doctor.FAIL
        assert result.details["browsers"]["chromium"]["error"] == "crashed"

    def test_missing_browser_points_to_setup(self, monkeypatch):
        probe = dict(firefox=dict(installed=False, executable="/y", launched=None, error=None),
                     chromium=self._installed())
        monkeypatch.setattr(doctor, "_probe_browsers", lambda launch: probe)
        assert "memanga setup" in doctor.check_browsers().message

    def test_probe_records_missing_system_libraries(self, monkeypatch, tmp_path):
        # Issue #217: the reason sits below Playwright's bare first line,
        # so the probe must read the whole error, not just `error`.
        executable = tmp_path / "browser"
        executable.write_text("")
        deps = RuntimeError(
            "BrowserType.launch: \n"
            "║ Host system is missing dependencies to run browsers. ║")

        class _Type:
            def __init__(self, error):
                self.executable_path = str(executable)
                self._error = error

            def launch(self, **kwargs):
                raise self._error

        class _PW:
            firefox = _Type(deps)
            chromium = _Type(RuntimeError("crashed"))

        class _Manager:
            def __enter__(self):
                return _PW()

            def __exit__(self, *exc):
                return False

        import playwright.sync_api as pwapi
        monkeypatch.setattr(pwapi, "sync_playwright", lambda: _Manager())
        probe = doctor._probe_browsers(launch=True)
        assert probe["firefox"]["launched"] is False
        # Only the bare first line survives in `error`.
        assert probe["firefox"]["error"].strip() == "BrowserType.launch:"
        assert probe["firefox"]["missing_dependencies"] is True
        assert probe["chromium"]["missing_dependencies"] is False

    def test_missing_system_libraries_named(self, monkeypatch):
        # Issue #217: Playwright's first line is only "BrowserType.launch:".
        broken = dict(self._installed(launched=False, error="BrowserType.launch:"),
                      missing_dependencies=True)
        probe = dict(firefox=broken, chromium=self._installed(launched=True))
        monkeypatch.setattr(doctor, "_probe_browsers", lambda launch: probe)
        result = doctor.check_browsers(launch=True)
        assert result.status == doctor.FAIL
        assert "system libraries" in result.message
        assert "memanga setup" in result.message


class TestRunnerAndReport:
    def test_selection_keeps_canonical_order(self, config, state):
        results = doctor.run_checks(config, state, only={"state", "config"})
        assert [r.name for r in results] == ["config", "state"]

    def test_crashing_check_becomes_fail(self, config, state, monkeypatch):
        def boom(c, s):
            raise RuntimeError("kaboom")
        monkeypatch.setattr(doctor, "check_config", boom)
        results = doctor.run_checks(config, state, only={"config"})
        assert results[0].status == doctor.FAIL
        assert "kaboom" in results[0].message

    def test_report_shape_and_exit_codes(self):
        results = [
            doctor.CheckResult("config", doctor.OK, "fine"),
            doctor.CheckResult("smtp", doctor.SKIP, "not run"),
            doctor.CheckResult("scheduler", doctor.WARNING, "hmm"),
        ]
        report = doctor.build_report(results)
        assert report["schema_version"] == doctor.SCHEMA_VERSION
        assert report["status"] == doctor.WARNING
        assert report["summary"] == dict(ok=1, warning=1, fail=0, skip=1)
        assert report["checks"][0] == dict(name="config", status="ok", message="fine", details={})
        assert doctor.exit_code(results) == 0
        assert doctor.exit_code(results, strict=True) == 1
        results.append(doctor.CheckResult("browsers", doctor.FAIL, "missing"))
        assert doctor.exit_code(results) == 1

    def test_all_skipped_is_ok(self):
        results = [doctor.CheckResult("smtp", doctor.SKIP, "not run")]
        assert doctor.overall_status(results) == doctor.OK


class TestAbout:
    """Settings → About summary (#343): an allowlist with no paths,
    names or error text, safe to paste into a bug report."""

    BASICS_KEYS = {"version", "build", "install_mode", "frozen", "python", "os",
                   "machine", "qt", "playwright"}

    def _info(self, **overrides):
        info = {
            "version": "1.2.3", "install_mode": "frozen", "frozen": True,
            "python": "3.12.1 (CPython)", "os": "Linux-6.1-x86_64-with-glibc2.36",
            "machine": "x86_64", "qt": "6.7.2 (PySide6 6.7.2)",
            "playwright": "1.48.0",
            "keyring": {"available": True, "plaintext": False,
                        "backend": "keyring.backends.SecretService.Keyring"},
            "browsers": {"status": "ok",
                         "installed": {"firefox": True, "chromium": False}},
        }
        info.update(overrides)
        return info

    def test_basics_are_allowlisted_and_pathless(self, monkeypatch):
        monkeypatch.delattr(sys, "frozen", raising=False)
        basics = doctor.about_basics()
        assert set(basics) == self.BASICS_KEYS
        from memanga import __version__
        assert basics["version"] == __version__
        assert basics["frozen"] is False
        package_dir = str(Path(doctor.__file__).resolve().parent)
        for value in basics.values():
            text = str(value)
            assert sys.executable not in text
            assert package_dir not in text
            assert str(Path.home()) not in text

    def test_basics_report_frozen_build(self, monkeypatch):
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        basics = doctor.about_basics()
        assert basics["frozen"] is True
        assert basics["install_mode"] == "frozen"

    def _frozen(self, monkeypatch, tmp_path, content=None):
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
        if content is not None:
            (tmp_path / doctor.BUILD_INFO_FILE).write_text(content, encoding="utf-8")

    def test_a_source_run_has_no_build(self, monkeypatch, tmp_path):
        monkeypatch.delattr(sys, "frozen", raising=False)
        monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
        (tmp_path / doctor.BUILD_INFO_FILE).write_text(
            '{"commit": "c9c75aa1b2c3", "built": "2026-12-11"}', encoding="utf-8")
        assert doctor.build_info() == {}
        assert doctor.about_basics()["build"] is None
        assert "Build" not in dict(doctor.about_rows(doctor.about_basics()))

    def test_a_packaged_build_names_its_commit_and_date(self, monkeypatch, tmp_path):
        self._frozen(monkeypatch, tmp_path,
                     '{"commit": "c9c75aa1b2c3", "built": "2026-12-11"}')
        assert doctor.build_info() == {"commit": "c9c75aa1b2c3", "built": "2026-12-11"}
        assert doctor.about_basics()["build"] == "c9c75aa1b2c3 · 2026-12-11"

    def test_a_build_without_a_commit_shows_its_date(self, monkeypatch, tmp_path):
        self._frozen(monkeypatch, tmp_path, '{"built": "2026-12-11"}')
        assert doctor.about_basics()["build"] == "2026-12-11"

    @pytest.mark.parametrize("content", [
        None,  # no file
        "{not json",
        "[1, 2]",
        '{"commit": "/home/alice/repo", "built": "yesterday"}',
        '{"commit": 42, "built": null}',
    ])
    def test_a_missing_or_broken_build_file_gives_nothing(self, monkeypatch, tmp_path,
                                                          content):
        self._frozen(monkeypatch, tmp_path, content)
        assert doctor.build_info() == {}
        assert doctor.about_basics()["build"] is None

    def test_a_frozen_run_without_its_folder_gives_nothing(self, monkeypatch):
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.delattr(sys, "_MEIPASS", raising=False)
        assert doctor.build_info() == {}

    def test_the_build_row_follows_the_version(self):
        info = self._info(build="c9c75aa1b2c3 · 2026-12-11")
        rows = doctor.about_rows(info)
        assert [label for label, _value in rows[:3]] == ["MeManga", "Build", "Install"]
        assert rows[1] == ("Build", "c9c75aa1b2c3 · 2026-12-11")
        assert doctor.format_about(info).splitlines()[:3] == [
            "MeManga: 1.2.3",
            "Build: c9c75aa1b2c3 · 2026-12-11",
            "Install: packaged app",
        ]
        assert "Build" not in dict(doctor.about_rows(self._info(build=None)))

    def test_checks_drop_paths_and_error_text(self, monkeypatch):
        monkeypatch.setattr(doctor, "_keyring_backend", lambda: dict(
            available=False, backend=None, plaintext=False,
            error="cannot open /home/alice/.local/share/keyrings"))
        monkeypatch.setattr(doctor, "_probe_browsers", lambda launch: dict(
            firefox=dict(installed=True, executable="/home/alice/ms-playwright/ff",
                         launched=None, error=None),
            chromium=dict(installed=False, executable=None, launched=None,
                          error="missing at /home/alice/ms-playwright")))
        checks = doctor.about_checks()
        assert checks == {
            "keyring": {"available": False, "backend": None, "plaintext": False},
            "browsers": {"status": "ok",
                         "installed": {"firefox": True, "chromium": False}},
        }

    def test_checks_never_raise(self, monkeypatch):
        def no_playwright(launch):
            raise ImportError("playwright")

        def broken_keyring():
            raise RuntimeError("/home/alice boom")
        monkeypatch.setattr(doctor, "_probe_browsers", no_playwright)
        monkeypatch.setattr(doctor, "_keyring_backend", broken_keyring)
        checks = doctor.about_checks()
        assert checks["browsers"] == {"status": "playwright_missing", "installed": {}}
        assert checks["keyring"] == {"available": False, "backend": None,
                                     "plaintext": False}

        def driver_crash(launch):
            raise RuntimeError("driver died in /home/alice/app")
        monkeypatch.setattr(doctor, "_probe_browsers", driver_crash)
        assert doctor.about_checks()["browsers"] == {"status": "error", "installed": {}}

    def test_format_lists_every_row(self):
        assert doctor.format_about(self._info()).splitlines() == [
            "MeManga: 1.2.3",
            "Install: packaged app",
            "Frozen: yes",
            "Python: 3.12.1 (CPython)",
            "OS: Linux-6.1-x86_64-with-glibc2.36",
            "Architecture: x86_64",
            "Qt: 6.7.2 (PySide6 6.7.2)",
            "Playwright: 1.48.0",
            "Browsers: firefox installed, chromium missing",
            "Keyring: keyring.backends.SecretService.Keyring (available)",
        ]

    def test_rows_before_checks_finish(self):
        info = self._info()
        del info["keyring"], info["browsers"]
        rows = dict(doctor.about_rows(info))
        assert rows["Browsers"] == doctor.CHECKING
        assert rows["Keyring"] == doctor.CHECKING
        assert dict(doctor.about_rows({}))["MeManga"] == "unknown"

    @pytest.mark.parametrize("browsers, expected", [
        ({"status": "playwright_missing", "installed": {}}, "Playwright is not installed"),
        ({"status": "error", "installed": {}}, "could not be checked"),
    ])
    def test_browser_failures(self, browsers, expected):
        assert dict(doctor.about_rows(self._info(browsers=browsers)))["Browsers"] == expected

    @pytest.mark.parametrize("keyring_info, expected", [
        ({"available": False, "backend": "keyring.backends.fail.Keyring",
          "plaintext": False}, "keyring.backends.fail.Keyring (unavailable)"),
        ({"available": True, "backend": "keyrings.alt.file.PlaintextKeyring",
          "plaintext": True}, "keyrings.alt.file.PlaintextKeyring (plain text file)"),
        ({"available": False, "backend": None, "plaintext": False}, "none (unavailable)"),
    ])
    def test_keyring_states(self, keyring_info, expected):
        assert dict(doctor.about_rows(self._info(keyring=keyring_info)))["Keyring"] == expected

    def test_missing_optional_packages(self):
        rows = dict(doctor.about_rows(self._info(qt=None, playwright=None,
                                                 install_mode="source", frozen=False)))
        assert rows["Qt"] == "not installed"
        assert rows["Playwright"] == "not installed"
        assert rows["Install"] == "source checkout"
        assert rows["Frozen"] == "no"

    FAKE = "memanga_about_fake_package"

    def _no_metadata(self, monkeypatch):
        from importlib import metadata

        def missing(name):
            raise metadata.PackageNotFoundError(name)
        monkeypatch.setattr(metadata, "version", missing)

    def _fake_package(self, monkeypatch, repo_version=None, dunder=None):
        """A package without metadata; each version is set when given."""
        package = types.ModuleType(self.FAKE)
        if dunder is not None:
            package.__version__ = dunder
        monkeypatch.setitem(sys.modules, self.FAKE, package)
        if repo_version is not None:
            module = types.ModuleType(f"{self.FAKE}._repo_version")
            module.version = repo_version
            monkeypatch.setitem(sys.modules, f"{self.FAKE}._repo_version", module)

    def test_the_metadata_version_comes_first(self, monkeypatch):
        import importlib
        from importlib import metadata
        monkeypatch.setattr(metadata, "version", lambda name: "9.9.9")

        def no_import(name, *args):
            raise AssertionError(f"imported {name}")
        monkeypatch.setattr(importlib, "import_module", no_import)
        assert doctor._package_version("playwright") == "9.9.9"

    def test_a_package_without_metadata_names_its_own_version(self, monkeypatch):
        # A packaged build carries Playwright without its dist-info.
        self._no_metadata(monkeypatch)
        self._fake_package(monkeypatch, repo_version="1.2.3", dunder="0.0.1")
        assert doctor._package_version(self.FAKE) == "1.2.3"

    def test_the_dunder_version_is_the_last_resort(self, monkeypatch):
        self._no_metadata(monkeypatch)
        self._fake_package(monkeypatch, dunder="4.5.6")
        assert doctor._package_version(self.FAKE) == "4.5.6"

    @pytest.mark.parametrize("repo_version, dunder", [
        (None, None),
        (123, None),
        ("", ""),
        (None, ("1", "0")),
    ])
    def test_no_usable_version_is_none(self, monkeypatch, repo_version, dunder):
        self._no_metadata(monkeypatch)
        self._fake_package(monkeypatch, repo_version=repo_version, dunder=dunder)
        assert doctor._package_version(self.FAKE) is None

    def test_an_absent_package_is_not_installed(self, monkeypatch):
        self._no_metadata(monkeypatch)
        monkeypatch.delitem(sys.modules, self.FAKE, raising=False)
        assert doctor._package_version(self.FAKE) is None
        rows = dict(doctor.about_rows(self._info(
            playwright=doctor._package_version(self.FAKE))))
        assert rows["Playwright"] == "not installed"

    def test_format_redacts_as_a_safety_net(self):
        home = str(Path.home())
        text = doctor.format_about(self._info(os=f"{home}/odd", machine="me@example.com"))
        assert home not in text
        assert "me@example.com" not in text


class TestTrackers:
    """The `trackers` check is local and never shows an account name, id
    or token."""

    NAME = "sentinel-account-name"
    TOKEN = "sentinel-access-token-4242"

    class _Keyring:
        def __init__(self):
            self.values = {}
            self.ops = []

        def get_password(self, service, key):
            self.ops.append("get")
            return self.values.get((service, key))

        def set_password(self, service, key, value):
            self.ops.append("set")
            self.values[(service, key)] = value

        def delete_password(self, service, key):
            self.ops.append("delete")
            self.values.pop((service, key), None)

    def _connect(self, state, keyring, provider="anilist", expires_at=None):
        from memanga.trackers.tokens import Tokens, TokenStore
        state.trackers.connect_account(provider, 424242, self.NAME, auth_state="ok",
                                       expires_at=expires_at, token_store="keyring")
        cid = state.trackers.get_account(provider)["connection_id"]
        TokenStore(state.config_dir, keyring=keyring).save(provider, cid, Tokens(self.TOKEN))

    def _check(self, config, state, keyring):
        from memanga.trackers.tokens import TokenStore
        return doctor.check_trackers(config, state, TokenStore(state.config_dir, keyring=keyring))

    def _text(self, result):
        return json.dumps(result.to_dict())

    def test_nothing_connected_is_skipped(self, config, state):
        result = self._check(config, state, self._Keyring())
        assert result.status == doctor.SKIP and result.message == "No tracker connected"

    def test_healthy_connection_shows_no_identity(self, config, state):
        keyring = self._Keyring()
        self._connect(state, keyring, expires_at=4_000_000_000)
        keyring.ops.clear()
        result = self._check(config, state, keyring)
        assert result.status == doctor.OK and result.message == "Connected: AniList"
        assert result.details["anilist"]["auth_state"] == "ok"
        assert result.details["anilist"]["token_store"] == "keyring"
        for secret in (self.NAME, self.TOKEN, "424242"):
            assert secret not in self._text(result)
        assert set(keyring.ops) <= {"get"}

    def test_missing_sign_in_warns_with_the_command(self, config, state):
        keyring = self._Keyring()
        self._connect(state, keyring, "mal")
        keyring.values.clear()
        result = self._check(config, state, keyring)
        assert result.status == doctor.WARNING
        assert "MyAnimeList: sign-in not found" in result.message
        assert "memanga tracker connect mal" in result.message
        assert self.NAME not in self._text(result)

    def test_expiring_anilist_sign_in_warns(self, config, state):
        import time
        keyring = self._Keyring()
        self._connect(state, keyring, expires_at=int(time.time()) + 5 * 86400 + 60)
        result = self._check(config, state, keyring)
        assert result.status == doctor.WARNING
        assert "expires in 5 days" in result.message

    def test_sign_in_expiring_in_one_day_says_day(self, config, state):
        import time
        keyring = self._Keyring()
        self._connect(state, keyring, expires_at=int(time.time()) + 1 * 86400 + 60)
        result = self._check(config, state, keyring)
        assert result.status == doctor.WARNING
        assert "expires in 1 day;" in result.message
        assert "1 days" not in result.message

    def test_an_unreadable_token_store_warns_without_detail(self, config, state):
        keyring = self._Keyring()
        self._connect(state, keyring)

        def broken(service, key):
            raise RuntimeError(f"backend detail {self.TOKEN}")
        keyring.get_password = broken
        result = self._check(config, state, keyring)
        assert result.status == doctor.WARNING
        assert "token store unavailable; make sure that the system keyring is unlocked" in result.message
        assert "tracker connect" not in result.message
        assert self.TOKEN not in self._text(result)

    def _sync_state(self, config, state, keyring, *marks):
        config.set("manga", [{"title": t, "trackers": {"anilist": {"id": n}}}
                             for n, t in enumerate("ABCD", 1)])
        self._connect(state, keyring, expires_at=4_000_000_000)
        for title, mark in zip("ABCD", marks):
            state.trackers.set_pending(title, "anilist", "ABCD".index(title) + 1, mark)

    def test_queued_ahead_and_back_off_are_reported_not_warned(self, config, state):
        keyring = self._Keyring()
        self._sync_state(config, state, keyring, {"state": "pending", "attempts": 0},
                         {"state": "retrying", "attempts": 2})
        state.trackers.update_account("anilist", backoff_until=4_000_000_000,
                                      backoff_kind="rate")
        result = self._check(config, state, keyring)
        assert result.status == doctor.OK
        details = result.details["anilist"]
        assert (details["pending"], details["needs_attention"], details["failed"]) == (2, 0, 0)
        assert details["backoff_until"] is not None

    def test_updates_that_need_attention_or_failed_warn(self, config, state):
        keyring = self._Keyring()
        self._sync_state(config, state, keyring,
                         {"state": "needs_attention", "last_error": "not_on_list"},
                         {"state": "failed", "last_error": "refused"})
        result = self._check(config, state, keyring)
        assert result.status == doctor.WARNING
        assert "AniList: 2 updates need attention; run 'memanga tracker sync'" in result.message
        assert (result.details["anilist"]["needs_attention"],
                result.details["anilist"]["failed"]) == (1, 1)
        for secret in (self.NAME, self.TOKEN, "424242"):
            assert secret not in self._text(result)

    def test_trackers_is_a_selectable_check(self, config, state):
        results = doctor.run_checks(config, state, only={"trackers"})
        assert [r.name for r in results] == ["trackers"]
        assert results[0].status == doctor.SKIP
