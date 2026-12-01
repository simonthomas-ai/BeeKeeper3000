import json
import os
import sqlite3
import stat
import tempfile
from contextlib import closing
import sys
import threading
import types
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from station_doctor import Report, _is_loopback_url, _request, _version, check_bridge_config, check_model, check_storage_paths, parse_args


class StationDoctorTests(unittest.TestCase):
    def test_report_fails_only_on_fail_status(self):
        report = Report()
        report.add("python", "PASS", "ok")
        report.add("camera", "WARN", "not configured")
        self.assertFalse(report.failed)
        report.add("source", "FAIL", "offline")
        self.assertTrue(report.failed)

    def test_json_report_has_machine_readable_status(self):
        report = Report()
        report.add("node", "PASS", "ok")
        self.assertEqual(report.checks[0].status, "PASS")
        self.assertEqual(json.loads(json.dumps({
            "checks": [item.__dict__ for item in report.checks]
        }))["checks"][0]["name"], "node")

    def test_only_literal_loopback_addresses_are_allowed(self):
        self.assertTrue(_is_loopback_url("http://127.0.0.1:8787/api/events"))
        self.assertTrue(_is_loopback_url("http://127.0.0.2:8787/api/events"))
        self.assertTrue(_is_loopback_url("http://[::1]:8787/api/events"))
        self.assertFalse(_is_loopback_url("http://localhost:8787/api/events"))
        self.assertFalse(_is_loopback_url("http://station.local:8787/api/events"))
        self.assertFalse(_is_loopback_url("http://192.168.1.10:8787/api/events"))
        self.assertFalse(_is_loopback_url("http://user:secret@127.0.0.1:8787/api/events"))
        self.assertFalse(_is_loopback_url("file:///etc/passwd"))
        self.assertFalse(_is_loopback_url("http://"))

    def test_http_request_does_not_follow_redirects(self):
        requested_paths = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requested_paths.append(self.path)
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{server.server_port}/redirected")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            status, _ = _request(f"http://127.0.0.1:{server.server_port}/start")
            self.assertEqual(status, 302)
            self.assertEqual(requested_paths, ["/start"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_cursor_fallback_is_blocked(self):
        report = Report()
        with mock.patch.dict("os.environ", {"BRIDGE_REQUIRE_CURSOR": "false"}):
            check_bridge_config(report)
        self.assertEqual(report.checks[0].status, "FAIL")

    def test_cursor_requirement_missing_is_warning(self):
        report = Report()
        with unittest.mock.patch.dict("os.environ", {}, clear=True):
            check_bridge_config(report)
        self.assertEqual(report.checks[0].status, "WARN")

    def test_python_version_parser_handles_missing(self):
        with mock.patch("station_doctor.shutil.which", return_value=None):
            self.assertIsNone(_version("node"))

    def test_no_model_flag_ignores_manifest_argument_and_environment(self):
        report = Report()
        with mock.patch.dict("os.environ", {"BEEKEEPER_MODEL_MANIFEST": "private-model.json"}):
            check_model(report, Path("."), "explicit-model.json", no_model=True)

        self.assertEqual(len(report.checks), 1)
        self.assertEqual(report.checks[0].name, "Camera model manifest")
        self.assertEqual(report.checks[0].status, "WARN")
        self.assertIn("--no-model", report.checks[0].detail)
        self.assertIn("no model file is read or executed", report.checks[0].detail)

    def test_parse_args_accepts_no_model(self):
        args = parse_args(["--no-model"])
        self.assertTrue(args.no_model)

    def test_model_check_runs_and_discards_local_synthetic_inference(self):
        manifest = types.SimpleNamespace(width=320, height=240)
        fake_numpy = types.SimpleNamespace(uint8="uint8", zeros=mock.Mock(return_value="synthetic-frame"))
        fake_runtime = types.SimpleNamespace(get_available_providers=lambda: ["CPUExecutionProvider"])
        report = Report()
        with mock.patch.dict(sys.modules, {"numpy": fake_numpy, "onnxruntime": fake_runtime}):
            with mock.patch("camera.model_manifest.load_manifest", return_value=manifest), \
                 mock.patch("camera.onnx_detector.OnnxDetector") as detector_type:
                check_model(report, Path("."), "local-manifest.json")

        detector_type.assert_called_once_with(manifest, intra_op_threads=2)
        detector_type.return_value.detect.assert_called_once_with("synthetic-frame")
        fake_numpy.zeros.assert_called_once_with((240, 320, 3), dtype="uint8")
        self.assertEqual(
            [(item.name, item.status) for item in report.checks],
            [
                ("Camera model manifest", "PASS"),
                ("ONNX Runtime CPU", "PASS"),
                ("ONNX CPU inference smoke test", "PASS"),
            ],
        )

    def test_model_check_fails_when_synthetic_inference_fails(self):
        manifest = types.SimpleNamespace(width=320, height=240)
        fake_numpy = types.SimpleNamespace(uint8="uint8", zeros=mock.Mock(return_value="synthetic-frame"))
        fake_runtime = types.SimpleNamespace(get_available_providers=lambda: ["CPUExecutionProvider"])
        report = Report()
        with mock.patch.dict(sys.modules, {"numpy": fake_numpy, "onnxruntime": fake_runtime}):
            with mock.patch("camera.model_manifest.load_manifest", return_value=manifest), \
                 mock.patch("camera.onnx_detector.OnnxDetector") as detector_type:
                detector_type.return_value.detect.side_effect = ValueError("private local detail")
                check_model(report, Path("."), "local-manifest.json")

        self.assertTrue(report.failed)
        self.assertEqual(report.checks[-1].name, "ONNX CPU inference smoke test")
        self.assertEqual(report.checks[-1].status, "FAIL")
        self.assertNotIn("private local detail", report.checks[-1].detail)


    def test_storage_preflight_warns_when_paths_are_not_configured(self):
        report = Report()
        root = Path(__file__).resolve().parents[1]
        with mock.patch.dict("os.environ", {}, clear=True):
            check_storage_paths(report, root)
        self.assertEqual([item.status for item in report.checks], ["WARN", "WARN", "WARN"])
        self.assertTrue(all("no path or database was inspected" in item.detail for item in report.checks))

    def test_storage_preflight_checks_regular_private_databases_without_changing_bytes(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temporary:
            root = Path(temporary)
            if os.name == "posix":
                os.chmod(root, 0o700)
            source = root / "source.sqlite3"
            monitor = root / "monitor.sqlite3"
            camera = root / "camera.sqlite3"
            for database in (source, monitor, camera):
                with closing(sqlite3.connect(database)) as connection:
                    with connection:
                        connection.execute("CREATE TABLE probe (value TEXT)")
            before = {path: path.read_bytes() for path in (source, monitor, camera)}
            environment = {
                "HORNET3000_EVENT_DB": str(source),
                "VESPAGUARD_INGEST_DB": str(monitor),
                "BEEKEEPER_CAMERA_OUTBOX": str(camera),
            }
            report = Report()
            with mock.patch.dict("os.environ", environment, clear=True):
                check_storage_paths(report, Path(__file__).resolve().parents[1])
            expected = "PASS" if os.name == "posix" else "FAIL"
            self.assertEqual([item.status for item in report.checks], [expected, expected, expected])
            if os.name == "nt":
                self.assertTrue(report.failed)
                self.assertTrue(all("NTFS ACLs were not inspected" in item.detail for item in report.checks))
            else:
                self.assertFalse(report.failed)
            self.assertEqual({path: path.read_bytes() for path in (source, monitor, camera)}, before)
            self.assertTrue(all(str(root) not in item.detail for item in report.checks))

    def test_storage_preflight_rejects_hard_linked_database_without_disclosing_path(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temporary:
            root = Path(temporary)
            if os.name == "posix":
                os.chmod(root, 0o700)
            source = root / "source.sqlite3"
            with closing(sqlite3.connect(source)) as connection:
                with connection:
                    connection.execute("CREATE TABLE probe (value TEXT)")
            alias = root / "alias.sqlite3"
            try:
                os.link(source, alias)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"hard-link creation unavailable: {type(exc).__name__}")
            report = Report()
            with mock.patch.dict("os.environ", {"HORNET3000_EVENT_DB": str(alias)}, clear=True):
                check_storage_paths(report, Path(__file__).resolve().parents[1])
            self.assertEqual(report.checks[0].status, "FAIL")
            self.assertNotIn(str(alias), report.checks[0].detail)
            self.assertIn("UnsafeBackupPath", report.checks[0].detail)

    def test_storage_preflight_rejects_hard_linked_monitor_receiver_database(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temporary:
            root = Path(temporary)
            if os.name == "posix":
                os.chmod(root, 0o700)
            target = root / "monitor.sqlite3"
            with closing(sqlite3.connect(target)) as connection:
                with connection:
                    connection.execute("CREATE TABLE probe (value TEXT)")
            alias = root / "monitor-alias.sqlite3"
            try:
                os.link(target, alias)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"hard-link creation unavailable: {type(exc).__name__}")
            report = Report()
            with mock.patch.dict("os.environ", {"VESPAGUARD_INGEST_DB": str(alias)}, clear=True):
                check_storage_paths(report, Path(__file__).resolve().parents[1])
            self.assertEqual(report.checks[1].status, "FAIL")
            self.assertNotIn(str(alias), report.checks[1].detail)
            self.assertIn("UnsafeBackupPath", report.checks[1].detail)

    @unittest.skipUnless(os.name == "posix", "POSIX directory modes are not available")
    def test_storage_preflight_rejects_group_or_world_writable_ancestor(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temporary:
            root = Path(temporary)
            os.chmod(root, 0o700)
            shared = root / "shared"
            shared.mkdir()
            private = shared / "private"
            private.mkdir(mode=0o700)
            os.chmod(private, 0o700)
            source = private / "source.sqlite3"
            with closing(sqlite3.connect(source)) as connection:
                with connection:
                    connection.execute("CREATE TABLE probe (value TEXT)")
            report = Report()
            original_lstat = Path.lstat
            def simulated_group_writable(path):
                details = original_lstat(path)
                if path == shared:
                    mode = stat.S_IFDIR | stat.S_IRWXU | stat.S_IWGRP | stat.S_IXGRP
                    return os.stat_result((mode, *details[1:]))
                return details
            with mock.patch.object(Path, "lstat", autospec=True, side_effect=simulated_group_writable):
                with mock.patch.dict("os.environ", {"HORNET3000_EVENT_DB": str(source)}, clear=True):
                    check_storage_paths(report, Path(__file__).resolve().parents[1])
            self.assertEqual(report.checks[0].status, "FAIL")
            self.assertIn("UnsafeBackupPath", report.checks[0].detail)
            self.assertNotIn(str(source), report.checks[0].detail)

    @unittest.skipUnless(os.name == "posix", "POSIX directory modes are not available")
    def test_storage_preflight_rejects_group_or_world_accessible_directory(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temporary:
            root = Path(temporary)
            source = root / "source.sqlite3"
            with sqlite3.connect(source) as connection:
                connection.execute("CREATE TABLE probe (value TEXT)")
            report = Report()
            original_lstat = Path.lstat
            def simulated_group_readable(path):
                details = original_lstat(path)
                if path == root:
                    mode = stat.S_IFDIR | stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP
                    return os.stat_result((mode, *details[1:]))
                return details
            with mock.patch.object(Path, "lstat", autospec=True, side_effect=simulated_group_readable):
                with mock.patch.dict("os.environ", {"HORNET3000_EVENT_DB": str(source)}, clear=True):
                    check_storage_paths(report, Path(__file__).resolve().parents[1])
            self.assertEqual(report.checks[0].status, "FAIL")
            self.assertIn("PermissionError", report.checks[0].detail)
            self.assertNotIn(str(source), report.checks[0].detail)


if __name__ == "__main__":
    unittest.main()
