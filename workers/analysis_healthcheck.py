#!/usr/bin/env python3
"""Validate the integrated aerialdata analysis runtime without changing data."""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import os
from pathlib import Path
import shutil
import sys


REQUIRED_MODULES = (
    "cv2",
    "numpy",
    "scipy",
    "torch",
    "torchvision",
    "ultralytics",
    "shapely",
    "pandas",
    "PIL",
    "folium",
    "bokeh",
    "geographiclib",
    "matplotlib",
    "jsonschema",
    "pytest",
    "publish_safety_result",
    "camera_tracking.low",
    "camera_tracking.appearance",
    "camera_tracking.retrack",
    "camera_tracking.high",
)
REQUIRED_COMMANDS = (
    "ffmpeg",
    "ffprobe",
    "sumo",
    "netconvert",
    "libreoffice",
    "pdfinfo",
    "pdftoppm",
)
REQUIRED_FILES = (
    "geocord.py",
    "track.py",
    "track_oc.py",
    "verified_tracking_video.py",
    "kinematics.py",
    "verify.py",
    "replaytrajectory.py",
    "full_analysis.py",
    "physical_time.py",
    "physical_kinematics.py",
    "safety_track_qualification.py",
    "vehicle_pose.py",
    "conflict_zones.py",
    "conflict_geometry.py",
    "report_artifacts.py",
    "traffic_analysis.py",
    "fhwa_ttc.py",
    "fhwa_pet.py",
    "fhwa_ppet.py",
    "video_sgap.py",
    "video_tgap.py",
    "fhwa_drac.py",
    "fhwa_mdrac.py",
    "video_br.py",
    "publish_safety_result.py",
    "publish_fhwa_ttc.py",
    "publish_fhwa_pet.py",
    "publish_fhwa_ppet.py",
    "publish_video_sgap.py",
    "publish_video_tgap.py",
    "publish_fhwa_drac.py",
    "publish_fhwa_mdrac.py",
    "publish_video_br.py",
    "rebuild_physical_safety.py",
    "rebuild_ttc_conflict.py",
    "video_hls.py",
    "aerial_replay.py",
    "sumo_display_export.py",
    "vissim_export.py",
    "sumo_runtime.py",
    "sumo_native_display.py",
    "automatic_sumo_network.py",
    "validate_run_manifest.py",
    "contracts/run-manifest.schema.json",
    "road_bytetrack.yaml",
    "road_ocsort.yaml",
    "camera_tracking/low.json",
    "camera_tracking/high.json",
    "camera_tracking/osnet_x1_0_msmt17.pth",
    "yolo26m.pt",
)
REQUIRED_WORKER_ENTRYPOINTS = (
    "archive_maintenance.py",
    "calibration_job.py",
    "full_analysis_worker.py",
)


def _load_entrypoint(path: Path) -> None:
    module_name = f"_ssas_healthcheck_{path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"無法建立 module spec: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--analysis-root",
        type=Path,
        default=Path("/var/www/ssas/aerialdata"),
    )
    parser.add_argument(
        "--data-root",
        type=Path,
        default=Path("/home/eric/data/trans"),
    )
    parser.add_argument(
        "--worker-root",
        type=Path,
        default=Path("/var/www/ssas/workers"),
    )
    arguments = parser.parse_args()

    failures: list[str] = []
    sys.path.insert(0, str(arguments.analysis_root))
    for module_name in REQUIRED_MODULES:
        try:
            importlib.import_module(module_name)
        except Exception as exc:  # report every missing/broken runtime module
            failures.append(f"module {module_name}: {type(exc).__name__}: {exc}")

    for command in REQUIRED_COMMANDS:
        if shutil.which(command) is None:
            failures.append(f"command not found: {command}")

    try:
        from sumo_runtime import sumo_environment
        sumo_environment()
        from sumo_native_display import native_runtime
        native_runtime()
    except Exception as exc:
        failures.append(f"SUMO local schemas: {type(exc).__name__}: {exc}")

    if os.environ.get("SSAS_ROAD_RENDER_CONFIG"):
        try:
            from transformers import Sam3Model, Sam3Processor
            from road_semantic_renderer import read_config
            config = read_config(Path(os.environ["SSAS_ROAD_RENDER_CONFIG"]))
            if not Path(config["model_path"]).is_dir():
                raise FileNotFoundError("Configured SAM3 model directory is missing")
        except Exception as exc:
            failures.append(f"SUMO model runtime: {type(exc).__name__}: {exc}")

    for relative_path in REQUIRED_FILES:
        path = arguments.analysis_root / relative_path
        if not path.is_file():
            failures.append(f"file not found: {path}")

    for relative_path in REQUIRED_WORKER_ENTRYPOINTS:
        path = arguments.worker_root / relative_path
        if not path.is_file():
            failures.append(f"file not found: {path}")
            continue
        try:
            _load_entrypoint(path)
        except Exception as exc:
            failures.append(
                f"entrypoint {path}: {type(exc).__name__}: {exc}"
            )

    if not arguments.data_root.is_dir():
        failures.append(f"data root not found: {arguments.data_root}")

    if failures:
        print("aerialdata runtime check failed:", file=sys.stderr)
        for failure in failures:
            print(f"- {failure}", file=sys.stderr)
        return 1

    print(f"analysis root: {arguments.analysis_root}")
    print(f"data root: {arguments.data_root}")
    print(f"python: {sys.executable}")
    print("aerialdata runtime check passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
