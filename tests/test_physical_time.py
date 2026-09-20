from datetime import datetime, timezone
import json
import sqlite3
from uuid import UUID

import pytest

from physical_time import (
    TimeAnchor,
    TimeBasis,
    VerifiedSample,
    enrich_samples,
    filter_road_segment_samples,
    filter_safety_analysis_samples,
    load_sqlite_verified_samples,
    source_checksum,
    write_comparison_csv,
)


BASIS_ID = UUID("00000000-0000-0000-0000-000000000001")


def basis(*, elapsed: float = 8.0, frames: int = 5, fps: float = 1.0) -> TimeBasis:
    start = datetime(2026, 9, 11, 8, 0, tzinfo=timezone.utc)
    return TimeBasis(
        id=BASIS_ID,
        actual_start_at=start,
        actual_end_at=datetime.fromtimestamp(start.timestamp() + elapsed, timezone.utc),
        decoded_frame_count=frames,
        seconds_per_frame=elapsed / (frames - 1),
        video_declared_fps=fps,
        uncertainty_seconds=elapsed / (frames - 1),
    )


def verified(frame: int, *, vehicle: int = 7, x: float = 10.0) -> VerifiedSample:
    return VerifiedSample(
        vehicle_id=vehicle,
        frame_number=frame,
        aerial_x_m=x,
        aerial_y_m=20.0,
        source_kind="detected",
        synthetic=False,
    )


def test_uses_n_minus_one_and_maps_exact_endpoints() -> None:
    mapped = enrich_samples([verified(0), verified(4, x=14.0)], basis())
    assert mapped[0].physical_time_seconds == 0.0
    assert mapped[0].physical_timestamp == basis().actual_start_at
    assert mapped[-1].physical_time_seconds == 8.0
    assert mapped[-1].physical_timestamp == basis().actual_end_at


def test_media_and_physical_time_are_independent() -> None:
    mapped = enrich_samples(
        [verified(0), verified(1, x=11.0), verified(2, x=12.0)],
        basis(elapsed=4.0, frames=3, fps=2.0),
    )
    assert [sample.media_time_seconds for sample in mapped] == [0.0, 0.5, 1.0]
    assert [sample.physical_time_seconds for sample in mapped] == [0.0, 2.0, 4.0]


def test_piecewise_clock_anchors_preserve_non_linear_camera_time() -> None:
    start = datetime(2026, 9, 11, 8, 0, tzinfo=timezone.utc)
    anchors = (
        TimeAnchor(0, start, 0.99),
        TimeAnchor(2, datetime.fromtimestamp(start.timestamp() + 2, timezone.utc), 0.98),
        TimeAnchor(4, datetime.fromtimestamp(start.timestamp() + 8, timezone.utc), 0.99),
    )
    clock_basis = TimeBasis(
        id=BASIS_ID,
        actual_start_at=start,
        actual_end_at=datetime.fromtimestamp(start.timestamp() + 8, timezone.utc),
        decoded_frame_count=5,
        seconds_per_frame=2.0,
        mapping_kind="piecewise_clock_anchors",
        video_declared_fps=1.0,
        anchors=anchors,
    )
    mapped = enrich_samples(
        [verified(frame, x=10 + frame) for frame in range(5)],
        clock_basis,
    )
    assert [sample.physical_time_seconds for sample in mapped] == [0, 1, 2, 5, 8]
    assert [sample.media_time_seconds for sample in mapped] == [0, 1, 2, 3, 4]


def test_identity_frame_and_position_are_preserved() -> None:
    source = [verified(0), verified(1, x=11.5)]
    mapped = enrich_samples(source, basis(frames=5))
    assert [
        (sample.vehicle_id, sample.frame_number, sample.aerial_x_m, sample.aerial_y_m)
        for sample in mapped
    ] == [
        (sample.vehicle_id, sample.frame_number, sample.aerial_x_m, sample.aerial_y_m)
        for sample in source
    ]


def test_rejects_naive_or_out_of_order_inputs() -> None:
    naive = TimeBasis(
        id=BASIS_ID,
        actual_start_at=datetime(2026, 9, 11, 8, 0),
        actual_end_at=datetime(2026, 9, 11, 8, 1),
        decoded_frame_count=2,
        seconds_per_frame=60.0,
    )
    with pytest.raises(ValueError, match="時區"):
        naive.validate()
    with pytest.raises(ValueError, match="超出"):
        enrich_samples([verified(5)], basis())
    with pytest.raises(ValueError, match="嚴格遞增"):
        enrich_samples([verified(1), verified(1)], basis())


def test_rejects_inconsistent_seconds_per_frame() -> None:
    invalid = TimeBasis(
        id=BASIS_ID,
        actual_start_at=datetime(2026, 9, 11, 8, 0, tzinfo=timezone.utc),
        actual_end_at=datetime(2026, 9, 11, 8, 1, tzinfo=timezone.utc),
        decoded_frame_count=3,
        seconds_per_frame=20.0,
    )
    with pytest.raises(ValueError, match="不一致"):
        invalid.validate()


def test_source_checksum_detects_position_or_identity_changes() -> None:
    original = [verified(0), verified(1, x=11.0)]
    same = [verified(0), verified(1, x=11.0)]
    changed_position = [verified(0), verified(1, x=11.1)]
    changed_identity = [verified(0), verified(1, vehicle=8, x=11.0)]
    assert source_checksum(original) == source_checksum(same)
    assert source_checksum(original) != source_checksum(changed_position)
    assert source_checksum(original) != source_checksum(changed_identity)


def test_physical_publication_filters_by_ordered_y_quarter_only() -> None:
    samples = []
    for vehicle, ys, xs in (
        (1, [0.0, 5.0, 10.0, 15.0, 18.9], [0.0] * 5),
        (2, [10.0] * 5, [0.0, 10.0, 20.0, 30.0, 40.0]),
    ):
        samples.extend(
            VerifiedSample(vehicle, frame, x, y, "detected", False)
            for frame, (x, y) in enumerate(zip(xs, ys))
        )
    filtered, audit = filter_road_segment_samples(
        samples, road_axis_length_meters=75.6, endpoint_window=1
    )
    assert {sample.vehicle_id for sample in filtered} == {1}
    assert audit["accepted_vehicles"] == 1
    assert audit["rejected_vehicles"] == 1
    assert audit["required_progress_meters"] == pytest.approx(18.9)


def test_physical_publication_ignores_synthetic_endpoint_motion() -> None:
    samples = [
        VerifiedSample(1, 0, 0.0, 0.0, "detected", False),
        VerifiedSample(1, 1, 0.0, 2.0, "detected", False),
        VerifiedSample(1, 2, 0.0, 30.0, "interpolated", True),
    ]
    filtered, audit = filter_road_segment_samples(
        samples, road_axis_length_meters=75.6, endpoint_window=1
    )
    assert filtered == []
    assert audit["rejected_vehicles"] == 1


def test_safety_track_candidates_use_two_dimensional_progress() -> None:
    samples = []
    for vehicle, coordinates in (
        (1, [(0.0, 10.0), (2.0, 10.0), (4.0, 10.0), (6.0, 10.0), (8.0, 10.0)]),
        (2, [(5.0, 5.0)] * 5),
    ):
        samples.extend(
            VerifiedSample(vehicle, frame, x, y, "detected", False)
            for frame, (x, y) in enumerate(coordinates)
        )
    filtered, audit = filter_safety_analysis_samples(samples, endpoint_window=1)
    assert {sample.vehicle_id for sample in filtered} == {1}
    assert audit["policy"] == "safety-analysis-two-dimensional-track-candidate-v1"
    assert audit["accepted_vehicles"] == 1
    assert audit["rejection_reason_counts"] == {
        "insufficient_two_dimensional_progress": 1
    }


def test_safety_track_candidates_ignore_synthetic_endpoint_motion() -> None:
    samples = [
        VerifiedSample(1, 0, 0.0, 0.0, "detected", False),
        VerifiedSample(1, 1, 0.3, 0.0, "detected", False),
        VerifiedSample(1, 2, 0.6, 0.0, "detected", False),
        VerifiedSample(1, 3, 0.9, 0.0, "detected", False),
        VerifiedSample(1, 4, 30.0, 0.0, "interpolated", True),
    ]
    filtered, audit = filter_safety_analysis_samples(samples, endpoint_window=1)
    assert filtered == []
    assert audit["rejection_reason_counts"] == {
        "insufficient_two_dimensional_progress": 1,
        "too_few_detected_observations": 1,
    }


def test_sqlite_verify_output_comparison_preserves_ids_and_converts_grid(tmp_path) -> None:
    database = tmp_path / "case.db"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE carlist1 (id INTEGER,flag INTEGER,aer_x REAL,aer_y REAL,confidence REAL)"
        )
        connection.execute(
            "CREATE TABLE carlist1_sources (id INTEGER,flag INTEGER,synthetic INTEGER)"
        )
        connection.execute("CREATE TABLE carlist1_meta (key TEXT PRIMARY KEY,value TEXT)")
        connection.executemany(
            "INSERT INTO carlist1 VALUES (?,?,?,?,?)",
            [(0, 7, 100.0, 200.0, 0.9), (1, 7, 110.0, 200.0, 0.0)],
        )
        connection.executemany(
            "INSERT INTO carlist1_sources VALUES (?,?,?)", [(0, 7, 0), (1, 7, 1)]
        )
        connection.executemany(
            "INSERT INTO carlist1_meta VALUES (?,?)",
            [("grid_meters", json.dumps(0.03)), ("fps", json.dumps(1.0))],
        )
    verified_samples, fps = load_sqlite_verified_samples(database)
    assert fps == 1.0
    assert [sample.vehicle_id for sample in verified_samples] == [7, 7]
    assert [sample.aerial_x_m for sample in verified_samples] == [3.0, 3.3]
    assert [sample.synthetic for sample in verified_samples] == [False, True]
    mapped = enrich_samples(verified_samples, basis())
    output = tmp_path / "comparison.csv"
    assert write_comparison_csv(output, mapped) == 2
    text = output.read_text(encoding="utf-8")
    assert "media_time_seconds,physical_time_seconds" in text
    assert "7,1,3.300000000,6.000000000" in text
