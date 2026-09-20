import csv
from unittest.mock import Mock
from uuid import uuid4

import pytest

from fhwa_ttc import read_normalized_csv
from publish_fhwa_ttc import METHOD as TTC_METHOD, publish as publish_ttc
from safety_lineage import (
    metric_version_for_summary,
    physical_lineage,
    require_matching_physical_lineage,
)


def _write_physical_csv(path):
    fields = (
        "vehicle_id", "frame_number", "physical_time_seconds", "class_id",
        "bottom_center_x_m", "bottom_center_y_m", "center_x_m", "center_y_m",
        "speed_mps", "safety_heading_rad", "input_adapter",
        "time_basis_id", "physical_track_run_id", "physical_kinematics_run_id",
        "time_source_kind", "actual_start_at", "actual_end_at", "seconds_per_frame",
        "time_uncertainty_seconds", "media_fps", "media_duration_seconds",
    )
    lineage = {
        "input_adapter": "postgres_physical_kinematics_csv_v1",
        "time_basis_id": "11111111-1111-4111-8111-111111111111",
        "physical_track_run_id": "22222222-2222-4222-8222-222222222222",
        "physical_kinematics_run_id": "33333333-3333-4333-8333-333333333333",
        "time_source_kind": "burned_in_video_clock",
        "actual_start_at": "2022-07-29 12:58:08+08",
        "actual_end_at": "2022-07-29 13:58:07+08",
        "seconds_per_frame": "0.2677",
        "time_uncertainty_seconds": "1",
        "media_fps": "3.75",
        "media_duration_seconds": "3584.8",
    }
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for frame, time_value, y, speed in ((10, 1.0, 10.0, 4.0), (11, 1.3, 11.2, 5.0)):
            writer.writerow(
                {
                    "vehicle_id": 7,
                    "frame_number": frame,
                    "physical_time_seconds": time_value,
                    "class_id": 2,
                    "bottom_center_x_m": 5.0,
                    "bottom_center_y_m": y,
                    "center_x_m": 5.0,
                    "center_y_m": y - 2.25,
                    "speed_mps": speed,
                    "safety_heading_rad": 1.5707963267948966,
                    **lineage,
                }
            )


def test_physical_kinematics_csv_preserves_speed_and_lineage(tmp_path):
    path = tmp_path / "physical.csv"
    _write_physical_csv(path)
    tracks, metadata = read_normalized_csv(path, fps=99.0, grid_meters=99.0)
    assert len(tracks) == 1
    assert [point.speed_mps for point in tracks[0].points] == [4.0, 5.0]
    assert [point.time_seconds for point in tracks[0].points] == [1.0, 1.3]
    assert [(point.x_m, point.y_m) for point in tracks[0].points] == [
        (5.0, 7.75),
        (5.0, 8.95),
    ]
    assert metadata["source_anchor"] == "registered_detection_box_bottom_center"
    assert metadata["centre_reference_model"] == "stable_heading_front_or_rear_half_length_v3"
    assert metadata["position_reference_model"] == "canonical_vehicle_pose_v3"
    assert metadata["obb_reference_point"] == "vehicle_center"
    assert metadata["input_adapter"] == "postgres_physical_kinematics_csv_v1"
    assert metadata["physical_kinematics_run_id"] == "33333333-3333-4333-8333-333333333333"
    assert metadata["frame_interval_seconds"] == pytest.approx(0.3)


def test_physical_metric_version_and_required_lineage():
    summary = {
        "parameters": {
            "track_adapter": {
                "input_adapter": "postgres_physical_kinematics_csv_v1",
                "time_basis_id": "11111111-1111-4111-8111-111111111111",
                "physical_track_run_id": "22222222-2222-4222-8222-222222222222",
                "physical_kinematics_run_id": "33333333-3333-4333-8333-333333333333",
                "time_source_kind": "burned_in_video_clock",
                "actual_start_at": "start",
                "actual_end_at": "end",
                "seconds_per_frame": 0.25,
                "time_uncertainty_seconds": 1.0,
            }
        }
    }
    assert physical_lineage(summary)["time_basis_id"].startswith("1111")
    assert metric_version_for_summary(summary, "metric-v2") == "metric-v2-physical-time-v1"


def test_ttc_publisher_rejects_normalized_track_input(tmp_path):
    result_dir = tmp_path / "ttc"
    result_dir.mkdir()
    (result_dir / "summary.json").write_text(
        '{"method":"' + TTC_METHOD + '","parameters":'
        '{"input_adapter":"postgres_normalized_track_sample_csv_v1"}}',
        encoding="utf-8",
    )
    (result_dir / "events.json").write_text("[]", encoding="utf-8")
    (result_dir / "samples.json").write_text("[]", encoding="utf-8")

    with pytest.raises(ValueError, match="persisted physical vehicle-pose lineage"):
        publish_ttc(Mock(), uuid4(), result_dir, dry_run=True)


def test_matching_physical_lineage_rejects_different_kinematics_run():
    first = {
        "input_adapter": "postgres_physical_kinematics_csv_v1",
        "time_basis_id": "11111111-1111-4111-8111-111111111111",
        "physical_track_run_id": "22222222-2222-4222-8222-222222222222",
        "physical_kinematics_run_id": "33333333-3333-4333-8333-333333333333",
        "time_source_kind": "burned_in_video_clock",
        "actual_start_at": "start",
        "actual_end_at": "end",
        "seconds_per_frame": 0.25,
        "time_uncertainty_seconds": 1.0,
    }
    second = first | {
        "physical_kinematics_run_id": "44444444-4444-4444-8444-444444444444"
    }

    with pytest.raises(ValueError, match="different physical lineage"):
        require_matching_physical_lineage(first, second)
