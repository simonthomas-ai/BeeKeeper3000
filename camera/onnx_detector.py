"""CPU ONNX detector for explicit, versioned output contracts.

Supports either normalized xyxy + separate scores/class IDs, or Ultralytics
post-NMS matrix6 output: pixel xyxy, score, class_id, or raw YOLOv8 output
that is filtered with NMS here. Raw frames stay in RAM.
"""
from __future__ import annotations

from pathlib import Path

from .contracts import Detection
from .model_manifest import ModelManifest, load_manifest
from .model_artifacts import ModelArtifactError, read_model_artifact


class DetectorError(RuntimeError):
    pass


MAX_RAW_ANCHORS = 100_000
MAX_NMS_CANDIDATES = 1_000
MAX_RAW_DETECTIONS = 100


def _iou(a, b) -> float:
    width = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = width * height
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


class OnnxDetector:
    def __init__(self, manifest: ModelManifest, *, intra_op_threads: int = 2):
        if type(intra_op_threads) is not int or not 1 <= intra_op_threads <= 8:
            raise ValueError("intra_op_threads must be between 1 and 8")
        try:
            import cv2
            import numpy as np
            import onnxruntime as ort
        except ImportError as exc:
            raise DetectorError("Install optional dependencies from camera/requirements.txt") from exc
        self.cv2 = cv2
        self.np = np
        options = ort.SessionOptions()
        options.intra_op_num_threads = intra_op_threads
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        try:
            _, model_bytes, _ = read_model_artifact(
                manifest.model_path, expected_sha256=manifest.model_sha256
            )
            self.session = ort.InferenceSession(
                model_bytes, sess_options=options, providers=["CPUExecutionProvider"]
            )
        except ModelArtifactError as exc:
            raise DetectorError(
                "ONNX model failed bounded size or load-time SHA-256 validation"
            ) from exc
        except Exception as exc:
            raise DetectorError("ONNX model could not be loaded by the CPU runtime") from exc
        inputs = {item.name for item in self.session.get_inputs()}
        outputs = {item.name for item in self.session.get_outputs()}
        if manifest.input_name not in inputs:
            raise DetectorError("ONNX graph input name does not match the model manifest")
        expected_outputs = (
            {manifest.detections_output}
            if manifest.detections_output
            else {manifest.boxes_output, manifest.scores_output, manifest.class_ids_output}
        )
        if None in expected_outputs or not expected_outputs.issubset(outputs):
            raise DetectorError("ONNX graph output names do not match the model manifest")
        self.manifest = manifest

    @classmethod
    def from_manifest(cls, path: str | Path, *, intra_op_threads: int = 2):
        return cls(load_manifest(path, verify_model=True), intra_op_threads=intra_op_threads)

    def _preprocess(self, frame):
        np, cv2, manifest = self.np, self.cv2, self.manifest
        if frame is None or not hasattr(frame, "shape") or len(frame.shape) != 3 or frame.shape[2] != 3:
            raise ValueError("frame must be a three-channel BGR image")
        if frame.shape[0] < 1 or frame.shape[1] < 1:
            raise ValueError("frame dimensions must be positive")
        if manifest.resize_mode == "stretch":
            resized = cv2.resize(frame, (manifest.width, manifest.height), interpolation=cv2.INTER_LINEAR)
        else:
            original_h, original_w = frame.shape[:2]
            ratio = min(manifest.width / original_w, manifest.height / original_h)
            resized_w = max(1, min(manifest.width, int(round(original_w * ratio))))
            resized_h = max(1, min(manifest.height, int(round(original_h * ratio))))
            scaled = cv2.resize(frame, (resized_w, resized_h), interpolation=cv2.INTER_LINEAR)
            resized = np.full((manifest.height, manifest.width, 3), 114, dtype=np.uint8)
            x_offset = (manifest.width - resized_w) // 2
            y_offset = (manifest.height - resized_h) // 2
            resized[y_offset:y_offset + resized_h, x_offset:x_offset + resized_w] = scaled
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        tensor = np.asarray(rgb, dtype=np.float32) / np.float32(255.0)
        return np.transpose(tensor, (2, 0, 1))[None, ...]

    def _decode_raw_yolov8(self, raw):
        """Decode [1, 4+C, N] (cx, cy, w, h in input pixels, C class scores).

        Applies per-class thresholds, then greedy class-aware NMS. Returns
        (x1, y1, x2, y2, score, class_id) tuples clipped to the model input.
        """
        np, manifest = self.np, self.manifest
        tensor = np.asarray(raw)
        channels = 4 + len(manifest.classes)
        if (tensor.ndim != 3 or tensor.shape[0] != 1 or tensor.shape[1] != channels
                or not 1 <= tensor.shape[2] <= MAX_RAW_ANCHORS):
            raise DetectorError(f"raw YOLOv8 output must have shape [1,{channels},N]")
        if not np.isfinite(tensor).all():
            raise DetectorError("raw YOLOv8 output contains non-finite values")
        boxes, scores = tensor[0, :4].T.astype(np.float64), tensor[0, 4:].T
        if scores.min() < 0.0 or scores.max() > 1.0:
            raise DetectorError("raw YOLOv8 class scores must be probabilities in 0..1")
        labels = scores.argmax(axis=1)
        best = scores[np.arange(len(labels)), labels]
        thresholds = np.asarray([manifest.classes[i].threshold for i in range(len(manifest.classes))])
        keep = (best >= thresholds[labels]) & (boxes[:, 2] > 0) & (boxes[:, 3] > 0)
        order = np.flatnonzero(keep)
        order = order[np.argsort(-best[order], kind="stable")][:MAX_NMS_CANDIDATES]
        half = boxes[:, 2:] / 2
        xyxy = np.concatenate([boxes[:, :2] - half, boxes[:, :2] + half], axis=1)
        xyxy[:, [0, 2]] = xyxy[:, [0, 2]].clip(0, manifest.width)
        xyxy[:, [1, 3]] = xyxy[:, [1, 3]].clip(0, manifest.height)
        order = [i for i in order if xyxy[i, 2] > xyxy[i, 0] and xyxy[i, 3] > xyxy[i, 1]]
        selected = []
        for i in order:
            if any(labels[i] == labels[j] and _iou(xyxy[i], xyxy[j]) > manifest.nms_iou for j in selected):
                continue
            selected.append(i)
            if len(selected) >= MAX_RAW_DETECTIONS:
                break
        return [(*(float(v) for v in xyxy[i]), float(best[i]), float(labels[i])) for i in selected]

    def detect(self, frame) -> list[Detection]:
        return [
            Detection(mapped.label, confidence, mapped.prey_detected)
            for _, _, confidence, mapped in self._accepted(frame)
        ]

    def detect_boxes(self, frame) -> list[tuple[int, float, tuple[float, float, float, float]]]:
        """Offline evaluation only: (class_id, confidence, xyxy in frame pixels)."""
        accepted = self._accepted(frame)
        manifest = self.manifest
        frame_h, frame_w = frame.shape[:2]
        normalized = manifest.box_format == "xyxy_normalized_post_nms"
        if manifest.resize_mode == "stretch":
            scale_x, scale_y = manifest.width / frame_w, manifest.height / frame_h
            offset_x = offset_y = 0
        else:
            ratio = min(manifest.width / frame_w, manifest.height / frame_h)
            new_w = max(1, min(manifest.width, int(round(frame_w * ratio))))
            new_h = max(1, min(manifest.height, int(round(frame_h * ratio))))
            scale_x, scale_y = new_w / frame_w, new_h / frame_h
            offset_x, offset_y = (manifest.width - new_w) // 2, (manifest.height - new_h) // 2
        results = []
        for class_id, box, confidence, _ in accepted:
            if normalized:
                box = (box[0] * manifest.width, box[1] * manifest.height,
                       box[2] * manifest.width, box[3] * manifest.height)
            x1, x2 = (min(max((v - offset_x) / scale_x, 0.0), float(frame_w)) for v in (box[0], box[2]))
            y1, y2 = (min(max((v - offset_y) / scale_y, 0.0), float(frame_h)) for v in (box[1], box[3]))
            if x2 > x1 and y2 > y1:
                results.append((class_id, confidence, (x1, y1, x2, y2)))
        return results

    def _accepted(self, frame):
        np, manifest = self.np, self.manifest
        tensor = self._preprocess(frame)
        try:
            if manifest.detections_output:
                raw = self.session.run(
                    [manifest.detections_output], {manifest.input_name: tensor}
                )[0]
            else:
                raw = self.session.run(
                    [manifest.boxes_output, manifest.scores_output, manifest.class_ids_output],
                    {manifest.input_name: tensor},
                )
        except Exception as exc:
            raise DetectorError("ONNX inference failed") from exc

        if manifest.box_format == "xywh_pixels_raw_yolov8":
            candidates = self._decode_raw_yolov8(raw)
        elif manifest.detections_output:
            rows = np.asarray(raw).squeeze()
            if rows.size == 0:
                return []
            if rows.ndim == 1:
                rows = rows.reshape(1, -1)
            if rows.ndim != 2 or rows.shape[1] != 6:
                raise DetectorError("matrix6 detections output must have shape [N,6] or [1,N,6]")
            candidates = []
            for row in rows:
                if not np.isfinite(row).all():
                    continue
                x1, y1, x2, y2, score, class_id = (float(value) for value in row)
                candidates.append((x1, y1, x2, y2, score, class_id))
        else:
            boxes, scores, class_ids = (np.asarray(item).squeeze() for item in raw)
            if boxes.size == 0:
                return []
            if boxes.ndim == 1:
                boxes = boxes.reshape(1, -1)
            if boxes.ndim != 2 or boxes.shape[1] != 4:
                raise DetectorError("boxes output must have shape [N,4] or [1,N,4]")
            scores, class_ids = scores.reshape(-1), class_ids.reshape(-1)
            if len(boxes) != len(scores) or len(boxes) != len(class_ids):
                raise DetectorError("ONNX output arrays have inconsistent lengths")
            candidates = []
            for box, score, class_id in zip(boxes, scores, class_ids):
                if not np.isfinite(box).all() or not np.isfinite(score) or not np.isfinite(class_id):
                    continue
                x1, y1, x2, y2 = (float(value) for value in box)
                candidates.append((x1, y1, x2, y2, float(score), float(class_id)))

        detections = []
        for x1, y1, x2, y2, confidence, class_id in candidates:
            if not class_id.is_integer():
                continue
            mapped = manifest.classes.get(int(class_id))
            if mapped is None or not 0.0 <= confidence <= 1.0 or confidence < mapped.threshold:
                continue
            if manifest.box_format in ("xyxy_pixels_nms_matrix6", "xywh_pixels_raw_yolov8"):
                valid_box = 0.0 <= x1 < x2 <= manifest.width and 0.0 <= y1 < y2 <= manifest.height
            else:
                valid_box = 0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0
            if not valid_box:
                continue
            detections.append((int(class_id), (x1, y1, x2, y2), confidence, mapped))
        return detections
