import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from camera.onnx_detector import DetectorError, OnnxDetector
from camera.model_manifest import ModelClass


class FakeSession:
    def __init__(self, outputs, input_names=("images",), output_names=None):
        self.values = outputs
        self.input_names = input_names
        self.output_names = output_names or tuple(outputs.keys())
        self.feed = None

    def get_inputs(self):
        return [SimpleNamespace(name=name) for name in self.input_names]

    def get_outputs(self):
        return [SimpleNamespace(name=name) for name in self.output_names]

    def run(self, names, feed):
        self.feed = feed
        return [self.values[name] for name in names]


class OnnxDetectorTests(unittest.TestCase):
    def make_detector(self, outputs, *, matrix=False, input_names=("images",), output_names=None):
        session = FakeSession(outputs, input_names=input_names, output_names=output_names)
        model_bytes = b"verified model snapshot"
        model_sha256 = "a" * 64
        captured = {}

        def create_session(*args, **kwargs):
            captured["args"] = args
            captured["kwargs"] = kwargs
            return session

        ort = types.SimpleNamespace(
            SessionOptions=lambda: SimpleNamespace(
                intra_op_num_threads=0, inter_op_num_threads=0, execution_mode=None
            ),
            ExecutionMode=SimpleNamespace(ORT_SEQUENTIAL=1),
            InferenceSession=create_session,
        )
        manifest = SimpleNamespace(
            model_path=Path("fake.onnx"),
            model_sha256=model_sha256,
            input_name="images",
            detections_output="output0" if matrix else None,
            boxes_output=None if matrix else "boxes",
            scores_output=None if matrix else "scores",
            class_ids_output=None if matrix else "class_ids",
            width=640, height=640, resize_mode="stretch",
            box_format="xyxy_pixels_nms_matrix6" if matrix else "xyxy_normalized_post_nms",
            classes={
                0: ModelClass("vespa_velutina_candidate", 0.8, False),
                1: ModelClass("vespa_crabro_candidate", 0.75, False),
            },
        )
        with patch.dict(sys.modules, {"onnxruntime": ort}):
            with patch(
                "camera.onnx_detector.read_model_artifact",
                return_value=(Path("fake.onnx"), model_bytes, model_sha256),
            ) as read_artifact:
                detector = OnnxDetector(manifest)
        read_artifact.assert_called_once_with(
            manifest.model_path, expected_sha256=manifest.model_sha256
        )
        self.assertEqual(captured["args"][0], model_bytes)
        return detector, session

    def test_normalized_outputs_filter_unknown_low_score_and_invalid_boxes(self):
        detector, session = self.make_detector({
            "boxes": np.asarray([
                [0.1, 0.1, 0.5, 0.5],
                [0.1, 0.1, 0.5, 0.5],
                [0.7, 0.7, 0.6, 0.8],
                [np.nan, 0.1, 0.5, 0.5],
                [0.1, 0.1, 0.5, 0.5],
            ], dtype=np.float32),
            "scores": np.asarray([0.95, 0.2, 0.99, 0.99, 0.99], dtype=np.float32),
            "class_ids": np.asarray([0, 0, 0, 0, 99], dtype=np.float32),
        })
        result = detector.detect(np.zeros((80, 100, 3), dtype=np.uint8))
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].species, "vespa_velutina_candidate")
        self.assertEqual(session.feed["images"].shape, (1, 3, 640, 640))

    def test_matrix6_pixel_outputs_are_decoded(self):
        detector, _ = self.make_detector({
            "output0": np.asarray([[10, 20, 100, 120, 0.9, 1]], dtype=np.float32)
        }, matrix=True)
        result = detector.detect(np.zeros((100, 100, 3), dtype=np.uint8))
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].species, "vespa_crabro_candidate")

    def test_matrix6_rejects_wrong_shape(self):
        detector, _ = self.make_detector({"output0": np.asarray([[1, 2, 3, 4, 0.9]], dtype=np.float32)}, matrix=True)
        with self.assertRaises(DetectorError):
            detector.detect(np.zeros((100, 100, 3), dtype=np.uint8))

    def test_matrix6_rejects_raw_yolov8_tensor_shape(self):
        # The Hornet3000 candidate emits raw [1, 9, 8400] logits without NMS.
        # It must never be accepted as BeeKeeper's post-NMS matrix6 contract.
        detector, _ = self.make_detector({
            "output0": np.zeros((1, 9, 8400), dtype=np.float32)
        }, matrix=True)
        with self.assertRaisesRegex(DetectorError, "matrix6 detections output must have shape"):
            detector.detect(np.zeros((100, 100, 3), dtype=np.uint8))

    def test_rejects_graph_input_name_mismatch(self):
        with self.assertRaises(DetectorError):
            self.make_detector({
                "boxes": np.zeros((1, 4), dtype=np.float32),
                "scores": np.zeros((1,), dtype=np.float32),
                "class_ids": np.zeros((1,), dtype=np.float32),
            }, input_names=("wrong",))

    def test_rejects_bad_frame_shape(self):
        detector, _ = self.make_detector({
            "boxes": np.zeros((0, 4), dtype=np.float32),
            "scores": np.zeros((0,), dtype=np.float32),
            "class_ids": np.zeros((0,), dtype=np.float32),
        })
        with self.assertRaises(ValueError):
            detector.detect(np.zeros((10, 10), dtype=np.uint8))

    def make_raw(self, rows):
        tensor = np.zeros((1, 9, 20), dtype=np.float32)
        for index, (box, class_id, score) in enumerate(rows):
            tensor[0, :4, index] = box
            tensor[0, 4 + class_id, index] = score
        detector, _ = self.make_detector({"output0": tensor}, matrix=True)
        detector.manifest.box_format = "xywh_pixels_raw_yolov8"
        detector.manifest.nms_iou = 0.45
        detector.manifest.classes = {
            i: ModelClass(name, 0.5, False)
            for i, name in enumerate(("amel", "vcra", "vespsp", "vvel", "vzon"))
        }
        return detector, tensor

    def detect_raw(self, rows):
        return self.make_raw(rows)[0].detect(np.zeros((100, 100, 3), dtype=np.uint8))

    def test_raw_yolov8_maps_class_three_to_velutina_not_class_zero(self):
        result = self.detect_raw([((100, 100, 40, 40), 3, 0.9), ((400, 400, 40, 40), 0, 0.8)])
        self.assertEqual([d.species for d in result], ["vvel", "amel"])

    def test_raw_yolov8_nms_is_class_aware_and_applies_threshold(self):
        result = self.detect_raw([
            ((100, 100, 40, 40), 3, 0.9),
            ((101, 101, 40, 40), 3, 0.8),
            ((100, 100, 40, 40), 1, 0.7),
            ((300, 300, 40, 40), 3, 0.4),
            ((900, 900, 10, 10), 3, 0.9),
        ])
        self.assertEqual([d.species for d in result], ["vvel", "vcra"])

    def test_raw_yolov8_rejects_wrong_class_count_and_bad_values(self):
        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        detector, tensor = self.make_raw([])
        del detector.manifest.classes[4]
        with self.assertRaisesRegex(DetectorError, "must have shape"):
            detector.detect(frame)
        for bad in (np.nan, 1.5):
            detector, tensor = self.make_raw([])
            tensor[0, 4, 0] = bad
            with self.assertRaises(DetectorError):
                detector.detect(frame)


if __name__ == "__main__":
    unittest.main()
