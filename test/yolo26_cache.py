"""Run the reference cache builders with a local YOLO26 detector adapter.

All association, ROI merging, crop-border filtering and OSNet code remain
in the supplied reference package. This adapter does not import the SSAS API.
"""
import argparse
import json
from pathlib import Path
import runpy
import sys


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--device", required=True)
    parser.add_argument("--imgsz", type=int, required=True)
    parser.add_argument("--runtime-dir", type=Path, required=True)
    parser.add_argument("--onnx-site", type=Path, required=True)
    parser.add_argument("stage", choices=("extract_cache", "extend_far_roi_cache"))
    args, remaining = parser.parse_known_args()
    if not args.model.is_file():
        parser.error("Model must be an existing local file")
    # Append only: retain the established analysis Torch/NumPy/OpenCV packages.
    sys.path.append(str(args.onnx_site.resolve()))
    sys.path.insert(0, str(args.runtime_dir.resolve()))
    import numpy as np
    from ultralytics import YOLO
    import onnx_models

    class Detector:
        def __init__(self):
            self.model = YOLO(str(args.model.resolve()))

        def detect(self, bgr, confidence, classes):
            prediction = self.model.predict(
                bgr, device=args.device, imgsz=args.imgsz, conf=confidence,
                classes=list(classes), verbose=False,
            )[0]
            rows = prediction.boxes.data.detach().cpu().numpy().astype(np.float32)
            return rows[(rows[:, 2] - rows[:, 0] > 1) & (rows[:, 3] - rows[:, 1] > 1)]

    onnx_models.Detector = Detector
    sys.argv = [args.stage + ".py", *remaining]
    runpy.run_path(str(args.runtime_dir / (args.stage + ".py")), run_name="__main__")
    if args.stage == "extend_far_roi_cache":
        output = Path(remaining[remaining.index("--output") + 1])
        manifest = json.loads(output.with_suffix(".json").read_text())
        manifest["detector"] = "Ultralytics YOLO26; explicit reference class-wise merge NMS"
        manifest["model"] = str(args.model.resolve())
        manifest["imgsz"] = args.imgsz
        manifest["device"] = args.device
        output.with_suffix(".json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
