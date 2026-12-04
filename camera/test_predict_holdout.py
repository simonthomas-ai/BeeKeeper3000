import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from camera.model_manifest import ModelClass
from camera.onnx_detector import OnnxDetector
from camera.predict_holdout import confusion, predict


class PredictHoldoutTests(unittest.TestCase):
    def test_letterbox_boxes_are_mapped_back_to_frame_pixels(self):
        detector = OnnxDetector.__new__(OnnxDetector)
        detector.manifest = SimpleNamespace(
            width=640, height=640, resize_mode="letterbox", box_format="xywh_pixels_raw_yolov8")
        mapped = ModelClass("vvel", 0.5, False)
        detector._accepted = lambda frame: [(3, (100, 180, 200, 280), 0.9, mapped)]
        result = detector.detect_boxes(np.zeros((480, 640, 3), dtype=np.uint8))
        self.assertEqual(result, [(3, 0.9, (100.0, 100.0, 200.0, 200.0))])

    def test_confusion_counts_hits_mixups_misses_and_false_alarms(self):
        box = lambda x: (x, 0, x + 10, 10)
        records = [{
            "ground_truth": [{"class_id": c, "box": box(x)} for c, x in ((3, 0), (1, 100), (3, 200))],
            "predictions": [{"class_id": c, "box": box(x), "confidence": 0.9}
                            for c, x in ((3, 0), (3, 100), (0, 300))],
        }]
        got = {(r["wahr"], r["erkannt"]): r["anzahl"] for r in confusion(records)}
        self.assertEqual(got, {(3, 3): 1, (1, 3): 1, (3, "uebersehen"): 1, ("nichts_da", 0): 1})

    def test_predict_rejects_changed_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "a.jpg").write_bytes(b"x")
            row = {"image_id": "a.jpg", "image_sha256": hashlib.sha256(b"y").hexdigest()}
            with self.assertRaisesRegex(ValueError, "mismatch"):
                list(predict([row], Path(tmp), None, None))


if __name__ == "__main__":
    unittest.main()
