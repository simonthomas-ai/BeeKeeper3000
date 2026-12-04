"""Add model predictions to annotated held-out images and count confusions.

Offline only: no camera, outbox, API or network. The model manifest gate
(hash, license and dataset review) applies unchanged.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from .evaluate_detections import _iou, load_records
from .onnx_detector import OnnxDetector

MAX_IMAGE_BYTES = 32 * 1024 * 1024


def confusion(records, *, iou_threshold=0.5, confidence_threshold=0.25):
    """Class-independent one-to-one box matching, best overlap first."""
    counts = Counter()
    for row in records:
        truth = row["ground_truth"]
        preds = [p for p in row["predictions"] if p["confidence"] >= confidence_threshold]
        pairs = sorted(
            ((_iou(t["box"], p["box"]), i, j) for i, t in enumerate(truth) for j, p in enumerate(preds)),
            reverse=True,
        )
        used_truth, used_preds = set(), set()
        for overlap, i, j in pairs:
            if overlap >= iou_threshold and i not in used_truth and j not in used_preds:
                used_truth.add(i)
                used_preds.add(j)
                counts[(truth[i]["class_id"], preds[j]["class_id"])] += 1
        counts.update((t["class_id"], "uebersehen") for i, t in enumerate(truth) if i not in used_truth)
        counts.update(("nichts_da", p["class_id"]) for j, p in enumerate(preds) if j not in used_preds)
    return [
        {"wahr": wahr, "erkannt": erkannt, "anzahl": number}
        for (wahr, erkannt), number in sorted(counts.items(), key=str)
    ]


def predict(rows, image_root: Path, detector, decode):
    root = image_root.resolve(strict=True)
    for row in rows:
        path = (root / row["image_id"]).resolve(strict=True)
        path.relative_to(root)
        if path.stat().st_size > MAX_IMAGE_BYTES:
            raise ValueError(f"image too large: {row['image_id']}")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != row["image_sha256"]:
            raise ValueError(f"image SHA-256 mismatch: {row['image_id']}")
        frame = decode(data)
        if frame is None:
            raise ValueError(f"image cannot be decoded: {row['image_id']}")
        row["predictions"] = [
            {"class_id": cid, "confidence": conf, "bbox_xyxy": list(box)}
            for cid, conf, box in detector.detect_boxes(frame)
        ]
        yield row


def main(argv=None):
    parser = argparse.ArgumentParser(description="Predict on annotated held-out images")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--annotations", required=True, help="JSONL; image_id is the path below --images")
    parser.add_argument("--images", required=True)
    parser.add_argument("--output", required=True, help="new JSONL file with predictions")
    parser.add_argument("--confusion", required=True, help="new JSON file with confusion counts")
    args = parser.parse_args(argv)
    try:
        import cv2
        import numpy as np

        load_records(args.annotations)  # validate before touching the model
        rows = [json.loads(line) for line in Path(args.annotations).read_text("utf-8").splitlines() if line.strip()]
        detector = OnnxDetector.from_manifest(args.manifest)
        decode = lambda data: cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        done = list(predict(rows, Path(args.images), detector, decode))
        with open(args.output, "x", encoding="utf-8") as handle:
            handle.writelines(json.dumps(row) + "\n" for row in done)
        records, _ = load_records(args.output)
        with open(args.confusion, "x", encoding="utf-8") as handle:
            json.dump(confusion(records), handle, indent=2)
    except Exception as exc:
        print(f"prediction failed: {exc}", file=sys.stderr)
        return 2
    print(f"predicted {len(done)} images")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
