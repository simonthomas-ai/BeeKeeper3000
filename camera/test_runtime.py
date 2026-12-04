import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from camera.contracts import Detection
from camera.outbox import SQLiteOutbox
from camera.runtime import CameraRuntimeError, LocalCameraRuntime, _capture_source
from camera.source_client import SourceClientError


class FakeCapture:
    def __init__(self, source, backend):
        self.source = source
        self.backend = backend
        self.buffer_size = None

    def set(self, prop, value):
        self.buffer_size = (prop, value)

    def isOpened(self):
        return True

    def release(self):
        pass


class FakeCV2:
    CAP_DSHOW = 700
    CAP_FFMPEG = 1900
    CAP_V4L2 = 200
    CAP_AVFOUNDATION = 1200
    CAP_ANY = 0
    CAP_PROP_BUFFERSIZE = 38
    CAP_PROP_OPEN_TIMEOUT_MSEC = 53
    CAP_PROP_READ_TIMEOUT_MSEC = 54

    def __init__(self):
        self.calls = []

    def VideoCapture(self, source, backend, params=None):
        capture = FakeCapture(source, backend)
        capture.params = params

        self.calls.append(capture)
        return capture


class FakeDetector:
    manifest = type("Manifest", (), {"inference_status": "independently_validated"})()

    def detect(self, frame):
        return [Detection("vespa_velutina_candidate", 0.91)]


class ExperimentalDetector(FakeDetector):
    manifest = type("Manifest", (), {"inference_status": "experimental"})()


class UnmanifestedDetector:
    def detect(self, frame):
        return [Detection("vespa_velutina_candidate", 0.91)]


class OfflineClient:
    def send_event(self, event):
        raise SourceClientError("offline")


class RuntimeTests(unittest.TestCase):
    def test_linux_local_camera_uses_v4l2(self):
        fake = FakeCV2()
        with patch.dict(sys.modules, {"cv2": fake}), patch("camera.runtime.sys.platform", "linux"):
            _capture_source("0")
        self.assertEqual(fake.calls[0].source, 0)
        self.assertEqual(fake.calls[0].backend, fake.CAP_V4L2)
        self.assertEqual(fake.calls[0].buffer_size, (fake.CAP_PROP_BUFFERSIZE, 1))

    def test_linux_video_device_path_uses_v4l2(self):
        fake = FakeCV2()
        with patch.dict(sys.modules, {"cv2": fake}), patch("camera.runtime.sys.platform", "linux"):
            _capture_source("/dev/video0")
        self.assertEqual(fake.calls[0].source, "/dev/video0")
        self.assertEqual(fake.calls[0].backend, fake.CAP_V4L2)

    def test_network_camera_uses_ffmpeg(self):
        fake = FakeCV2()
        with patch.dict(sys.modules, {"cv2": fake}), patch("camera.runtime.sys.platform", "linux"):
            _capture_source("rtsp://127.0.0.1:554/stream")
        self.assertEqual(fake.calls[0].backend, fake.CAP_FFMPEG)

    def test_network_camera_uses_bounded_open_and_read_timeouts(self):
        fake = FakeCV2()
        with patch.dict(sys.modules, {"cv2": fake}), patch("camera.runtime.sys.platform", "linux"):
            _capture_source("rtsp://127.0.0.1:554/stream")
        self.assertEqual(fake.calls[0].backend, fake.CAP_FFMPEG)
        self.assertEqual(fake.calls[0].params, [
            fake.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000,
            fake.CAP_PROP_READ_TIMEOUT_MSEC, 5000,
        ])

    def test_windows_local_camera_uses_directshow(self):
        fake = FakeCV2()
        with patch.dict(sys.modules, {"cv2": fake}), patch("camera.runtime.sys.platform", "win32"):
            _capture_source("0")
        self.assertEqual(fake.calls[0].source, 0)
        self.assertEqual(fake.calls[0].backend, fake.CAP_DSHOW)

    def test_self_asserted_independent_status_is_rejected_before_it_can_queue_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = SQLiteOutbox(str(Path(tmp) / "outbox.sqlite3"))
            with self.assertRaisesRegex(CameraRuntimeError, "trusted evaluator attestation"):
                LocalCameraRuntime(
                    detector=FakeDetector(), outbox=box, client=OfflineClient(),
                    station_id="station-01", source="0",
                )
            self.assertEqual(box.count(), 0)

    def test_unmanifested_detector_is_rejected_before_it_can_queue_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(CameraRuntimeError, "reviewed model manifest"):
                LocalCameraRuntime(
                    detector=UnmanifestedDetector(),
                    outbox=SQLiteOutbox(str(Path(tmp) / "outbox.sqlite3")),
                    client=OfflineClient(), station_id="station-01", source="0",
                )

    def test_drain_only_runtime_cannot_process_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = LocalCameraRuntime(
                detector=None,
                outbox=SQLiteOutbox(str(Path(tmp) / "outbox.sqlite3")),
                client=OfflineClient(), station_id="station-01", source="0",
            )
            with self.assertRaisesRegex(CameraRuntimeError, "drain-only"):
                runtime.process_frame(object())

    def test_experimental_model_requires_explicit_shadow_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(CameraRuntimeError, "explicit --shadow"):
                LocalCameraRuntime(
                    detector=ExperimentalDetector(),
                    outbox=SQLiteOutbox(str(Path(tmp) / "outbox.sqlite3")),
                    client=OfflineClient(), station_id="station-01", source="0",
                )

    def test_shadow_stats_print_totals_only_and_require_shadow(self):
        class Detector(ExperimentalDetector):
            def detect(self, frame):
                return [Detection("vvel", 0.9), Detection("vvel", 0.8), Detection("amel", 0.9)]

        with tempfile.TemporaryDirectory() as tmp:
            box = SQLiteOutbox(str(Path(tmp) / "outbox.sqlite3"))
            options = dict(detector=Detector(), outbox=box, client=OfflineClient(),
                           station_id="station-01", source="0")
            runtime = LocalCameraRuntime(**options, shadow_mode=True, shadow_stats=True)
            with patch("builtins.print") as printed:
                runtime.process_frame(object())
                printed.assert_not_called()
                runtime.print_shadow_stats()
            self.assertEqual(printed.call_args.args[0],
                             "SHADOW (unvalidated) frames=1 candidates: amel=1, vvel=2")
            self.assertEqual(box.pending(10), [])
            with self.assertRaisesRegex(CameraRuntimeError, "--shadow"):
                LocalCameraRuntime(**options, shadow_stats=True)

    def test_shadow_mode_discards_detections_without_queueing_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = SQLiteOutbox(str(Path(tmp) / "outbox.sqlite3"))
            box.enqueue({
                "id": "pending-event",
                "observed_at": "2026-11-20T00:00:00Z",
                "station_id": "station-01",
                "species": "previous_candidate",
                "confidence": 0.8,
                "prey_detected": False,
                "origin": "camera",
            })
            runtime = LocalCameraRuntime(
                detector=ExperimentalDetector(), outbox=box, client=OfflineClient(),
                station_id="station-01", source="0", shadow_mode=True,
            )
            self.assertEqual(runtime.process_frame(object(), now_epoch=1000), 1)
            self.assertEqual(box.count(), 1)
            self.assertEqual(runtime.drain_outbox(), 0)
            self.assertEqual(box.count(), 1)

    def test_self_asserted_independent_status_is_rejected_even_in_shadow_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = SQLiteOutbox(str(Path(tmp) / "outbox.sqlite3"))
            with self.assertRaisesRegex(CameraRuntimeError, "trusted evaluator attestation"):
                LocalCameraRuntime(
                    detector=FakeDetector(), outbox=box, client=OfflineClient(),
                    station_id="station-01", source="0", shadow_mode=True,
                )
            self.assertEqual(box.count(), 0)

    def test_outbox_cooldown_survives_database_reopen(self):
        event = {
            "id": "event-001",
            "observed_at": "2026-11-27T00:00:00Z",
            "station_id": "station-01",
            "species": "vespa_velutina_candidate",
            "confidence": 0.91,
            "prey_detected": False,
            "origin": "camera",
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "outbox.sqlite3")
            first = SQLiteOutbox(path)
            self.assertTrue(first.enqueue_if_due(event, cooldown_seconds=30, now_epoch=2000))
            second_event = dict(event, id="event-002")
            self.assertFalse(first.enqueue_if_due(second_event, cooldown_seconds=30, now_epoch=2029))
            reopened = SQLiteOutbox(path)
            third_event = dict(event, id="event-003")
            self.assertTrue(reopened.enqueue_if_due(third_event, cooldown_seconds=30, now_epoch=2030))
            self.assertEqual(reopened.count(), 2)

    def test_drain_only_runtime_preserves_pending_events_when_offline(self):
        event = {
            "id": "event-pending",
            "observed_at": "2026-11-27T00:00:00Z",
            "station_id": "station-01",
            "species": "vespa_velutina_candidate",
            "confidence": 0.91,
            "prey_detected": False,
            "origin": "camera",
        }
        with tempfile.TemporaryDirectory() as tmp:
            box = SQLiteOutbox(str(Path(tmp) / "outbox.sqlite3"))
            box.enqueue(event)
            runtime = LocalCameraRuntime(
                detector=None, outbox=box, client=OfflineClient(),
                station_id="station-01", source="0",
            )
            with self.assertRaises(SourceClientError):
                runtime.drain_outbox()
            self.assertEqual(box.count(), 1)


if __name__ == "__main__":
    unittest.main()
