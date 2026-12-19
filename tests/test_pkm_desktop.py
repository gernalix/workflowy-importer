"""Offline checks for a closed Desktop during scheduled maintenance."""
import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_pkm_review import ROOTS, ZONE, sample
from workflowy_importer.credentials import CredentialError
from workflowy_importer.mcp_client import NativeMCPError, NativeUnavailable

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "tools"), *sys.path]):
    import workflowy_pkm_live as live
    import workflowy_pkm_review as review


class ScheduledDesktopTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.profile = self.root / ".config/WorkFlowy"
        self.profile.mkdir(parents=True)
        self.state = self.root / "state"
        self.state.mkdir(mode=0o700)
        self.marker = self.state / "desktop-unavailable.json"
        self.calls = 0
        self.error = NativeUnavailable("not listening")
        self.now = 1800000000

        @asynccontextmanager
        async def fake():
            self.calls += 1
            if self.error:
                raise self.error
            yield "desktop"

        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.enterContext(patch.object(live, "connect_native", fake))
        self.enterContext(patch.object(live.time, "time", side_effect=lambda: self.now))
        self.process = self.enterContext(patch.object(live.subprocess, "run"))
        self.process.return_value.returncode = 1

    def request(self, error=None):
        async def run():
            async with live.review_desktop(self.state) as client:
                self.assertEqual(client, "desktop")
                if error:
                    raise error

        asyncio.run(run())

    def test_only_a_recent_unavailable_result_can_defer_and_deadline_is_fixed(self):
        with self.assertRaises(NativeUnavailable):
            self.request()
        self.process.assert_not_called()
        self.assertEqual(live.read(self.marker), {"at": self.now})
        self.assertEqual(self.marker.stat().st_mode & 0o777, 0o600)
        stamp = self.now
        for elapsed in (1860, 3720, 5580, 7199):
            self.now = stamp + elapsed
            with self.assertRaises(live.DesktopClosed):
                self.request()
            self.assertEqual(live.read(self.marker), {"at": stamp})
        self.assertEqual(self.calls, 1)
        self.assertNotIn("-f", self.process.call_args.args[0])
        self.assertEqual(self.process.call_args.kwargs["stdout"], subprocess.DEVNULL)
        self.now = stamp + 7200
        with self.assertRaises(NativeUnavailable):
            self.request()
        self.assertEqual(self.calls, 2)
        self.assertEqual(live.read(self.marker), {"at": self.now})

    def test_running_app_resumes_at_first_attempt_and_success_clears_the_pause(self):
        with self.assertRaises(NativeUnavailable):
            self.request()
        self.process.return_value.returncode = 0
        self.error = None
        self.request()
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.calls, 2)

    def test_any_singleton_marker_including_dangling_link_allows_normal_verification(self):
        for name in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
            with self.subTest(name=name):
                self.error = NativeUnavailable()
                with self.assertRaises(NativeUnavailable):
                    self.request()
                entry = self.profile / name
                entry.symlink_to("fixture-does-not-exist")
                self.error = None
                self.request()
                entry.unlink()
        self.process.assert_not_called()

    def test_uncertain_checks_keep_the_original_path(self):
        self.error = None
        for failure in (2, 3, -9, OSError(), subprocess.TimeoutExpired("pgrep", 1)):
            with self.subTest(failure=failure):
                live.checkpoint(self.marker, {"at": self.now})
                self.process.side_effect = failure if isinstance(failure, Exception) else None
                self.process.return_value.returncode = failure
                self.request()
        self.profile.rmdir()
        live.checkpoint(self.marker, {"at": self.now})
        self.request()
        self.assertEqual(self.calls, 6)

    def test_credential_and_ambiguous_failures_are_never_suppressed_or_cached(self):
        for exc in (CredentialError(), NativeMCPError(), TimeoutError()):
            with self.subTest(error=type(exc)):
                self.error = exc
                with self.assertRaises(type(exc)):
                    self.request()
                self.assertFalse(self.marker.exists())
        self.error = None
        with self.assertRaises(NativeUnavailable):
            self.request(NativeUnavailable("after dispatch"))
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.calls, 4)

    def test_clock_rollback_invalid_data_and_symlinks_do_not_authorize_a_pause(self):
        live.checkpoint(self.marker, {"at": self.now + 1})
        self.error = None
        self.request()
        for stamp in ("unknown", True, None, {"at": self.now}):
            live.checkpoint(self.marker, {"at": stamp})
            before = self.marker.read_bytes()
            self.request()
            self.assertEqual(self.marker.read_bytes(), before)
        self.marker.unlink()
        elsewhere = self.root / "elsewhere"
        live.checkpoint(elsewhere, {"at": self.now})
        self.marker.symlink_to(elsewhere)
        self.error = NativeUnavailable()
        with self.assertRaises(NativeUnavailable):
            self.request()
        self.assertTrue(self.marker.is_symlink())
        self.assertEqual(live.read(elsewhere), {"at": self.now})
        self.process.assert_not_called()

    def test_no_attachment_requires_no_connection_or_staging_directory(self):
        with patch.object(live, "read_native", return_value=[]), \
                patch.object(live, "attachment_rows", return_value=[]):
            value = asyncio.run(live.file_evidence([], self.root, self.state,
                                                  connector=lambda: live.review_desktop(self.state)))
        self.assertIsNone(value)
        self.assertEqual(list(self.state.iterdir()), [])
        self.assertEqual(self.calls, 0)

    def test_refused_attachment_connection_leaves_no_staging_directory(self):
        with patch.object(live, "read_native", return_value=[]), \
                patch.object(live, "attachment_rows", return_value=[{}]):
            for exc in (NativeUnavailable, live.DesktopClosed):
                with self.assertRaises(exc):
                    asyncio.run(live.file_evidence([], self.root, self.state,
                                                   connector=lambda: live.review_desktop(self.state)))
        self.assertEqual(list(self.state.iterdir()), [self.marker])
        self.assertEqual(self.calls, 1)

    def test_only_direct_scheduled_hybrid_runs_get_the_guard(self):
        fields = {"INVOCATION_ID": "a" * 32, "SYSTEMD_EXEC_PID": str(os.getpid())}
        for env, hybrid, force, expected in (
                (fields, True, False, True), (fields, True, True, False),
                (fields, False, False, False), ({}, True, False, False),
                ({**fields, "SYSTEMD_EXEC_PID": "1"}, True, False, False)):
            with self.subTest(env=env, hybrid=hybrid, force=force), patch.dict(os.environ, env, clear=True):
                connector = live.desktop_connector(self.state, hybrid=hybrid, force=force)
                self.assertEqual(connector is not live.connect_native, expected)

    def test_two_due_cycles_leave_cursor_and_transaction_alone(self):
        desktop = self.root / "Downloads/Workflowy Backup"
        desktop.mkdir(parents=True)
        bindings = self.root / "bindings.json"
        live.checkpoint(bindings, ROOTS)
        rows = sample()
        args = SimpleNamespace(cache=self.root / "cache", state=self.state, desktop_root=desktop,
                               hybrid=True, zone=ZONE, bindings=bindings)
        env = {"INVOCATION_ID": "a" * 32, "SYSTEMD_EXEC_PID": str(os.getpid())}
        with patch.dict(os.environ, env), patch.object(live, "cache_input", return_value=rows), \
                patch.object(review, "cache_input", return_value=rows), \
                patch.object(live, "changes", return_value=({"day"},)), \
                patch.object(review, "changes", return_value=({"day"},)), \
                patch.object(live, "load_api_key") as key, \
                patch.object(live, "advise") as advise, patch.object(live, "apply") as write:
            for exc in (NativeUnavailable, live.DesktopClosed):
                with self.assertRaises(exc):
                    live.cycle(args)
                self.now += 1810
                self.assertFalse((self.state / "review/last.json").exists())
                self.assertFalse((self.state / "pending.json").exists())
            self.assertEqual(self.calls, 1)
            key.assert_not_called()
            advise.assert_not_called()
            write.assert_not_called()
            # A local pair can become available independently while the app stays closed.
            pair = desktop / "test"
            pair.mkdir()
            (pair / "stream.jsonl").write_text("")
            (pair / "backup.opml").write_text("")
            with patch.object(review, "read_native", return_value=[]), patch.object(review, "reconcile"):
                result = asyncio.run(review.prepare_desktop(
                    args.cache, desktop, self.state / "review", ROOTS, args.zone,
                    connector=live.desktop_connector(self.state, hybrid=True, force=False)))
            self.assertEqual(result, "already_paired")
            self.assertEqual(self.calls, 1)

    def test_a_failed_optional_checkpoint_cannot_hide_the_original_reason(self):
        for failure in (OSError(), live.RecoveryError("fixture")):
            with patch.object(live, "checkpoint", side_effect=failure):
                with self.assertRaises(NativeUnavailable):
                    self.request()
            self.assertFalse(self.marker.exists())
