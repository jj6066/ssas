#!/usr/bin/env python3
"""Publish immutable physical-time trajectories after ID verification.

Tracking and verification remain frame/position operations.  This stage reads
their stable vehicle IDs and metric positions, then adds a confirmed physical
time basis without modifying either source table.
"""

from __future__ import annotations

import argparse
from bisect import bisect_right
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cached_property
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import statistics
from typing import Iterable
from uuid import UUID

from psycopg import connect
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

@dataclass(frozen=True)
class TimeAnchor:
    frame_number: int
    physical_timestamp: datetime
    confidence: float | None = None
    evidence: dict[str, object] | None = None


@dataclass(frozen=True)
class TimeBasis:
    id: UUID
    actual_start_at: datetime
    actual_end_at: datetime
    decoded_frame_count: int
    seconds_per_frame: float
    mapping_kind: str = "linear_interval"
    video_declared_fps: float | None = None
    uncertainty_seconds: float = 0.0
    anchors: tuple[TimeAnchor, ...] = ()

    def validate(self) -> None:
        if self.actual_start_at.tzinfo is None or self.actual_end_at.tzinfo is None:
            raise ValueError("物理時間起訖必須包含時區")
        if self.actual_end_at <= self.actual_start_at:
            raise ValueError("物理時間結束必須晚於開始")
        if self.decoded_frame_count < 2:
            raise ValueError("decoded_frame_count 必須至少為 2")
        if not math.isfinite(self.seconds_per_frame) or self.seconds_per_frame <= 0:
            raise ValueError("seconds_per_frame 必須為正值")
        expected = self.elapsed_seconds / (self.decoded_frame_count - 1)
        if not math.isclose(self.seconds_per_frame, expected, rel_tol=1e-9, abs_tol=1e-9):
            raise ValueError("seconds_per_frame 與起訖時間及 decoded_frame_count 不一致")
        if self.video_declared_fps is not None and self.video_declared_fps <= 0:
            raise ValueError("video_declared_fps 必須為正值")
        if self.uncertainty_seconds < 0:
            raise ValueError("uncertainty_seconds 不可為負值")
        if self.mapping_kind not in {"linear_interval", "piecewise_clock_anchors"}:
            raise ValueError("不支援的 mapping_kind")
        if self.mapping_kind == "linear_interval":
            if self.anchors:
                raise ValueError("linear_interval 不可包含 clock anchors")
            return
        if len(self.anchors) < 2:
            raise ValueError("piecewise_clock_anchors 至少需要兩個 anchors")
        previous: TimeAnchor | None = None
        for anchor in self.anchors:
            if anchor.physical_timestamp.tzinfo is None:
                raise ValueError("clock anchor 必須包含時區")
            if anchor.confidence is not None and not 0 <= anchor.confidence <= 1:
                raise ValueError("clock anchor confidence 必須在 [0,1]")
            if previous and (
                anchor.frame_number <= previous.frame_number
                or anchor.physical_timestamp <= previous.physical_timestamp
            ):
                raise ValueError("clock anchors 的 frame 與時間必須嚴格遞增")
            previous = anchor
        if self.anchors[0].frame_number != 0:
            raise ValueError("第一個 clock anchor 必須是 frame 0")
        if self.anchors[-1].frame_number != self.decoded_frame_count - 1:
            raise ValueError("最後 clock anchor 必須是最後一個 decoded frame")
        if self.anchors[0].physical_timestamp != self.actual_start_at:
            raise ValueError("第一個 clock anchor 必須等於 actual_start_at")
        if self.anchors[-1].physical_timestamp != self.actual_end_at:
            raise ValueError("最後 clock anchor 必須等於 actual_end_at")

    @property
    def elapsed_seconds(self) -> float:
        return (self.actual_end_at - self.actual_start_at).total_seconds()

    @cached_property
    def anchor_frames(self) -> tuple[int, ...]:
        return tuple(anchor.frame_number for anchor in self.anchors)

    def map_frame(self, frame_number: int) -> tuple[float | None, float, datetime]:
        self.validate()
        return self._map_validated_frame(frame_number)

    def _map_validated_frame(
        self, frame_number: int
    ) -> tuple[float | None, float, datetime]:
        if frame_number < 0 or frame_number >= self.decoded_frame_count:
            raise ValueError(
                f"frame_number {frame_number} 超出 0..{self.decoded_frame_count - 1}"
            )
        if self.mapping_kind == "linear_interval":
            physical = frame_number * self.seconds_per_frame
            timestamp = self.actual_start_at + timedelta(seconds=physical)
        else:
            right_index = min(
                bisect_right(self.anchor_frames, frame_number),
                len(self.anchors) - 1,
            )
            left_index = max(0, right_index - 1)
            left = self.anchors[left_index]
            right = self.anchors[right_index]
            if left.frame_number == right.frame_number:
                timestamp = left.physical_timestamp
            else:
                fraction = (frame_number - left.frame_number) / (
                    right.frame_number - left.frame_number
                )
                segment_seconds = (
                    right.physical_timestamp - left.physical_timestamp
                ).total_seconds()
                timestamp = left.physical_timestamp + timedelta(
                    seconds=fraction * segment_seconds
                )
            physical = (timestamp - self.actual_start_at).total_seconds()
        media = (
            frame_number / self.video_declared_fps
            if self.video_declared_fps is not None
            else None
        )
        return media, physical, timestamp


@dataclass(frozen=True)
class VerifiedSample:
    vehicle_id: int
    frame_number: int
    aerial_x_m: float
    aerial_y_m: float
    source_kind: str
    synthetic: bool


@dataclass(frozen=True)
class PhysicalSample:
    vehicle_id: int
    frame_number: int
    media_time_seconds: float | None
    physical_time_seconds: float
    physical_timestamp: datetime
    aerial_x_m: float
    aerial_y_m: float
    source_kind: str
    synthetic: bool


def enrich_samples(
    samples: Iterable[VerifiedSample], basis: TimeBasis
) -> list[PhysicalSample]:
    basis.validate()
    output: list[PhysicalSample] = []
    previous_by_vehicle: dict[int, tuple[int, float]] = {}
    for sample in samples:
        if not math.isfinite(sample.aerial_x_m) or not math.isfinite(sample.aerial_y_m):
            raise ValueError(
                f"vehicle={sample.vehicle_id} frame={sample.frame_number} 道路座標無效"
            )
        media, physical, timestamp = basis._map_validated_frame(sample.frame_number)
        previous = previous_by_vehicle.get(sample.vehicle_id)
        if previous and (
            sample.frame_number <= previous[0] or physical <= previous[1]
        ):
            raise ValueError(f"vehicle={sample.vehicle_id} 的 frame／物理時間不是嚴格遞增")
        previous_by_vehicle[sample.vehicle_id] = (sample.frame_number, physical)
        output.append(
            PhysicalSample(
                vehicle_id=sample.vehicle_id,
                frame_number=sample.frame_number,
                media_time_seconds=media,
                physical_time_seconds=physical,
                physical_timestamp=timestamp,
                aerial_x_m=sample.aerial_x_m,
                aerial_y_m=sample.aerial_y_m,
                source_kind=sample.source_kind,
                synthetic=sample.synthetic,
            )
        )
    if not output:
        raise ValueError("verified trajectory 沒有資料")
    return output


def source_checksum(samples: Iterable[VerifiedSample]) -> str:
    digest = hashlib.sha256()
    count = 0
    for sample in samples:
        digest.update(
            (
                f"{sample.vehicle_id},{sample.frame_number},"
                f"{sample.aerial_x_m:.12g},{sample.aerial_y_m:.12g},"
                f"{sample.source_kind},{int(sample.synthetic)}\n"
            ).encode("utf-8")
        )
        count += 1
    if count == 0:
        raise ValueError("verified trajectory 沒有資料")
    return digest.hexdigest()


def filter_safety_analysis_samples(
    samples: Iterable[VerifiedSample],
    *,
    minimum_detected_observations: int = 5,
    minimum_observed_progress_meters: float = 1.0,
    endpoint_window: int = 10,
) -> tuple[list[VerifiedSample], dict[str, object]]:
    """Keep two-dimensional tracks that can support a physical body pose.

    Road-axis coverage is a traffic-counting rule, not a safety-geometry rule.
    A turning or cross-street vehicle can be a valid safety trajectory without
    traversing one quarter of image Y.  This gate therefore uses only detected
    observations and robust two-dimensional endpoint progress.  Class, pose,
    continuity, and dimension stability are assessed after physical
    kinematics is available.
    """
    if minimum_detected_observations < 2:
        raise ValueError("minimum_detected_observations 必須至少為 2")
    if minimum_observed_progress_meters <= 0:
        raise ValueError("minimum_observed_progress_meters 必須大於 0")
    if endpoint_window < 1:
        raise ValueError("endpoint_window 必須至少為 1")
    all_samples = list(samples)
    by_vehicle: dict[int, list[VerifiedSample]] = {}
    for sample in all_samples:
        by_vehicle.setdefault(sample.vehicle_id, []).append(sample)
    accepted_ids: set[int] = set()
    rejection_reasons: dict[int, tuple[str, ...]] = {}
    progress_by_vehicle: dict[int, float] = {}
    for vehicle_id, track in by_vehicle.items():
        detected = sorted(
            (sample for sample in track if not sample.synthetic),
            key=lambda sample: sample.frame_number,
        )
        if len(detected) >= 2:
            window = min(endpoint_window, max(1, len(detected) // 4))
            start_x = statistics.median(
                sample.aerial_x_m for sample in detected[:window]
            )
            start_y = statistics.median(
                sample.aerial_y_m for sample in detected[:window]
            )
            end_x = statistics.median(
                sample.aerial_x_m for sample in detected[-window:]
            )
            end_y = statistics.median(
                sample.aerial_y_m for sample in detected[-window:]
            )
            progress = math.hypot(end_x - start_x, end_y - start_y)
        else:
            progress = 0.0
        progress_by_vehicle[vehicle_id] = progress
        reasons: list[str] = []
        if len(track) < 5:
            reasons.append("too_few_samples_for_physical_kinematics")
        if len(detected) < minimum_detected_observations:
            reasons.append("too_few_detected_observations")
        if progress < minimum_observed_progress_meters:
            reasons.append("insufficient_two_dimensional_progress")
        if not reasons:
            accepted_ids.add(vehicle_id)
        else:
            rejection_reasons[vehicle_id] = tuple(reasons)
    filtered = [sample for sample in all_samples if sample.vehicle_id in accepted_ids]
    reason_counts: dict[str, int] = {}
    for reasons in rejection_reasons.values():
        for reason in reasons:
            reason_counts[reason] = reason_counts.get(reason, 0) + 1
    return filtered, {
        "policy": "safety-analysis-two-dimensional-track-candidate-v1",
        "motion_axis": "two_dimensional",
        "minimum_detected_observations": minimum_detected_observations,
        "minimum_observed_progress_meters": minimum_observed_progress_meters,
        "endpoint_window": endpoint_window,
        "input_vehicles": len(by_vehicle),
        "accepted_vehicles": len(accepted_ids),
        "rejected_vehicles": len(rejection_reasons),
        "rejection_reason_counts": dict(sorted(reason_counts.items())),
        "observed_progress_meters": {
            "minimum": min(progress_by_vehicle.values()) if progress_by_vehicle else None,
            "median": statistics.median(progress_by_vehicle.values())
            if progress_by_vehicle else None,
            "maximum": max(progress_by_vehicle.values()) if progress_by_vehicle else None,
        },
    }


def filter_road_segment_samples(
    samples: Iterable[VerifiedSample],
    *,
    road_axis_length_meters: float,
    minimum_road_fraction: float = 0.25,
    endpoint_window: int = 5,
) -> tuple[list[VerifiedSample], dict[str, object]]:
    """Legacy traffic-counting filter retained for explicit callers only."""
    if road_axis_length_meters <= 0:
        raise ValueError("road_axis_length_meters 必須為正值")
    if not 0 < minimum_road_fraction <= 1:
        raise ValueError("minimum_road_fraction 必須在 (0,1]")
    if endpoint_window < 1:
        raise ValueError("endpoint_window 必須至少為 1")
    all_samples = list(samples)
    by_vehicle: dict[int, list[VerifiedSample]] = {}
    for sample in all_samples:
        by_vehicle.setdefault(sample.vehicle_id, []).append(sample)
    accepted_ids: set[int] = set()
    rejected_ids: list[int] = []
    for vehicle_id, track in by_vehicle.items():
        detected = sorted(
            (sample for sample in track if not sample.synthetic),
            key=lambda sample: sample.frame_number,
        )
        if detected:
            window = min(endpoint_window, max(1, len(detected) // 2))
            start_y = statistics.median(sample.aerial_y_m for sample in detected[:window])
            end_y = statistics.median(sample.aerial_y_m for sample in detected[-window:])
            progress = abs(end_y - start_y)
        else:
            progress = 0.0
        required = road_axis_length_meters * minimum_road_fraction
        if progress >= required:
            accepted_ids.add(vehicle_id)
        else:
            rejected_ids.append(vehicle_id)
    filtered = [sample for sample in all_samples if sample.vehicle_id in accepted_ids]
    return filtered, {
        "policy": "road-segment-y-quarter-v1",
        "motion_axis": "y",
        "road_axis_length_meters": road_axis_length_meters,
        "minimum_road_fraction": minimum_road_fraction,
        "required_progress_meters": road_axis_length_meters * minimum_road_fraction,
        "endpoint_window": endpoint_window,
        "input_vehicles": len(by_vehicle),
        "accepted_vehicles": len(accepted_ids),
        "rejected_vehicles": len(rejected_ids),
    }


def _sqlite_meta(connection: sqlite3.Connection, key: str) -> object:
    row = connection.execute(
        "SELECT value FROM carlist1_meta WHERE key=?", (key,)
    ).fetchone()
    if not row:
        raise ValueError(f"carlist1_meta 缺少 {key}")
    return json.loads(str(row[0]))


def load_sqlite_verified_samples(database: Path) -> tuple[list[VerifiedSample], float]:
    with sqlite3.connect(database) as connection:
        tables = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if not {"carlist1", "carlist1_meta"}.issubset(tables):
            raise ValueError("SQLite 缺少 verify 輸出的 carlist1/carlist1_meta")
        grid_meters = float(_sqlite_meta(connection, "grid_meters"))
        fps = float(_sqlite_meta(connection, "fps"))
        if grid_meters <= 0 or fps <= 0:
            raise ValueError("verify metadata 的 grid_meters/fps 必須為正值")
        if "carlist1_sources" in tables:
            rows = connection.execute(
                """
                SELECT c.flag,c.id,c.aer_x,c.aer_y,c.confidence,
                       COALESCE(s.synthetic,0)
                FROM carlist1 AS c
                LEFT JOIN carlist1_sources AS s ON s.flag=c.flag AND s.id=c.id
                ORDER BY c.flag,c.id
                """
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT flag,id,aer_x,aer_y,confidence,0
                FROM carlist1 ORDER BY flag,id
                """
            ).fetchall()
    samples = []
    for vehicle_id, frame, x, y, confidence, synthetic in rows:
        if x is None or y is None:
            raise ValueError(f"vehicle={vehicle_id} frame={frame} 道路座標為空")
        is_synthetic = bool(synthetic) or float(confidence) <= 0
        samples.append(
            VerifiedSample(
                vehicle_id=int(vehicle_id),
                frame_number=int(frame),
                aerial_x_m=float(x) * grid_meters,
                aerial_y_m=float(y) * grid_meters,
                source_kind="interpolated" if is_synthetic else "detected",
                synthetic=is_synthetic,
            )
        )
    return samples, fps


def write_comparison_csv(output: Path, samples: Iterable[PhysicalSample]) -> int:
    count = 0
    with output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            (
                "vehicle_id", "frame_number", "aerial_x_m", "aerial_y_m",
                "media_time_seconds", "physical_time_seconds",
                "physical_timestamp", "time_delta_seconds",
                "source_kind", "synthetic",
            )
        )
        for sample in samples:
            delta = (
                sample.physical_time_seconds - sample.media_time_seconds
                if sample.media_time_seconds is not None
                else None
            )
            writer.writerow(
                (
                    sample.vehicle_id, sample.frame_number,
                    f"{sample.aerial_x_m:.9f}", f"{sample.aerial_y_m:.9f}",
                    sample.media_time_seconds, sample.physical_time_seconds,
                    sample.physical_timestamp.isoformat(), delta,
                    sample.source_kind, int(sample.synthetic),
                )
            )
            count += 1
    return count


def load_anchors(path: Path | None) -> tuple[TimeAnchor, ...]:
    if path is None:
        return ()
    raw_anchors = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw_anchors, list):
        raise ValueError("anchors JSON 必須是 array")
    return tuple(
        TimeAnchor(
            frame_number=int(item["frame_number"]),
            physical_timestamp=datetime.fromisoformat(item["physical_timestamp"]),
            confidence=(
                float(item["confidence"])
                if item.get("confidence") is not None
                else None
            ),
            evidence=item.get("evidence") or {},
        )
        for item in raw_anchors
    )


def _load_basis(connection, run_id: UUID, basis_id: UUID) -> TimeBasis:
    row = connection.execute(
        """
        SELECT basis.id,basis.actual_start_at,basis.actual_end_at,
               basis.decoded_frame_count,basis.seconds_per_frame,
               basis.mapping_kind,basis.video_declared_fps,basis.uncertainty_seconds
        FROM core.video_time_basis AS basis
        JOIN core.video_asset AS video ON video.id=basis.video_asset_id
        JOIN core.processing_run AS run ON run.project_id=video.project_id
        WHERE run.id=%s AND basis.id=%s AND basis.status='confirmed'
          AND basis.video_checksum_sha256=video.checksum_sha256
        """,
        (run_id, basis_id),
    ).fetchone()
    if not row:
        raise ValueError("Run 沒有相符且已確認的影片物理時間基準")
    anchors = connection.execute(
        """
        SELECT frame_number,physical_timestamp,confidence,evidence
        FROM core.video_time_anchor
        WHERE time_basis_id=%s ORDER BY frame_number
        """,
        (basis_id,),
    ).fetchall()
    basis = TimeBasis(
        **row,
        anchors=tuple(TimeAnchor(**anchor) for anchor in anchors),
    )
    basis.validate()
    return basis


def _load_verified_samples(connection, run_id: UUID) -> list[VerifiedSample]:
    rows = connection.execute(
        """
        SELECT sample.vehicle_id,sample.frame_number,
               sample.aerial_x_m,sample.aerial_y_m,sample.source_kind,
               CASE
                 WHEN count(source.raw_track_id)=0 THEN sample.source_kind='interpolated'
                 ELSE bool_and(source.synthetic)
               END AS synthetic
        FROM tracking.normalized_track_sample AS sample
        LEFT JOIN tracking.track_sample_source AS source
          ON source.run_id=sample.run_id
         AND source.vehicle_id=sample.vehicle_id
         AND source.frame_number=sample.frame_number
        WHERE sample.run_id=%s
        GROUP BY sample.vehicle_id,sample.frame_number,
                 sample.aerial_x_m,sample.aerial_y_m,sample.source_kind
        ORDER BY sample.vehicle_id,sample.frame_number
        """,
        (run_id,),
    ).fetchall()
    return [VerifiedSample(**row) for row in rows]


def _load_road_axis_length(connection, run_id: UUID) -> float:
    row = connection.execute(
        """
        SELECT calibration.aerial_grid_height * calibration.grid_meters AS road_length_m
        FROM core.processing_run AS run
        JOIN core.calibration_version AS calibration ON calibration.id=run.calibration_id
        WHERE run.id=%s
        """,
        (run_id,),
    ).fetchone()
    if not row or row["road_length_m"] is None or float(row["road_length_m"]) <= 0:
        raise ValueError("Run 缺少有效的校正 Y 軸路長")
    return float(row["road_length_m"])


def create_confirmed_time_basis(
    dsn: str,
    video_asset_id: UUID,
    *,
    actual_start_at: datetime,
    actual_end_at: datetime,
    decoded_frame_count: int,
    source_kind: str,
    confirmed_by: UUID,
    uncertainty_seconds: float = 0.0,
    supersedes_id: UUID | None = None,
    anchors: tuple[TimeAnchor, ...] = (),
) -> dict[str, object]:
    if source_kind not in {
        "burned_in_video_clock",
        "user_supplied_capture_interval",
    }:
        raise ValueError("不支援的 time-basis source_kind")
    with connect(dsn, row_factory=dict_row) as connection:
        video = connection.execute(
            """
            SELECT checksum_sha256,fps,duration_seconds
            FROM core.video_asset WHERE id=%s
            """,
            (video_asset_id,),
        ).fetchone()
        if not video or not video["checksum_sha256"]:
            raise ValueError("影片不存在或缺少 SHA-256")
        elapsed = (actual_end_at - actual_start_at).total_seconds()
        if decoded_frame_count < 2:
            raise ValueError("decoded_frame_count 必須至少為 2")
        mapping_kind = (
            "piecewise_clock_anchors"
            if source_kind == "burned_in_video_clock"
            else "linear_interval"
        )
        temporary = TimeBasis(
            id=UUID(int=0),
            actual_start_at=actual_start_at,
            actual_end_at=actual_end_at,
            decoded_frame_count=decoded_frame_count,
            seconds_per_frame=elapsed / (decoded_frame_count - 1),
            mapping_kind=mapping_kind,
            video_declared_fps=(float(video["fps"]) if video["fps"] else None),
            uncertainty_seconds=uncertainty_seconds,
            anchors=anchors,
        )
        temporary.validate()
        duration = (
            float(video["duration_seconds"])
            if video["duration_seconds"]
            else None
        )
        ratio = elapsed / duration if duration else None
        with connection.transaction():
            current = connection.execute(
                """
                SELECT id FROM core.video_time_basis
                WHERE video_asset_id=%s AND status='confirmed'
                FOR UPDATE
                """,
                (video_asset_id,),
            ).fetchone()
            if current:
                if supersedes_id != current["id"]:
                    raise ValueError(
                        "影片已有 confirmed time basis；必須明確指定 supersedes_id"
                    )
                connection.execute(
                    "UPDATE core.video_time_basis SET status='superseded' WHERE id=%s",
                    (supersedes_id,),
                )
            elif supersedes_id is not None:
                raise ValueError("指定的 supersedes_id 不是目前 confirmed time basis")
            version = connection.execute(
                "SELECT COALESCE(max(version),0)+1 AS version "
                "FROM core.video_time_basis WHERE video_asset_id=%s",
                (video_asset_id,),
            ).fetchone()["version"]
            row = connection.execute(
                """
                INSERT INTO core.video_time_basis (
                    video_asset_id,version,supersedes_id,status,source_kind,mapping_kind,
                    video_checksum_sha256,actual_start_at,actual_end_at,
                    actual_elapsed_seconds,decoded_frame_count,seconds_per_frame,
                    container_duration_seconds,video_declared_fps,time_scale_ratio,
                    uncertainty_seconds,confirmed_by,confirmed_at
                ) VALUES (
                    %s,%s,%s,'confirmed',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,now()
                ) RETURNING id,version
                """,
                (
                    video_asset_id,version,supersedes_id,source_kind,mapping_kind,
                    video["checksum_sha256"],actual_start_at,actual_end_at,
                    elapsed,decoded_frame_count,temporary.seconds_per_frame,
                    duration,video["fps"],ratio,uncertainty_seconds,confirmed_by,
                ),
            ).fetchone()
            if anchors:
                with connection.cursor() as cursor:
                    cursor.executemany(
                        """
                        INSERT INTO core.video_time_anchor (
                            time_basis_id,frame_number,physical_timestamp,confidence,evidence
                        ) VALUES (%s,%s,%s,%s,%s)
                        """,
                        [
                            (
                                row["id"],anchor.frame_number,anchor.physical_timestamp,
                                anchor.confidence,Jsonb(anchor.evidence or {}),
                            )
                            for anchor in anchors
                        ],
                    )
        return {
            "status": "confirmed",
            "time_basis_id": str(row["id"]),
            "version": int(row["version"]),
            "actual_elapsed_seconds": elapsed,
            "seconds_per_frame": temporary.seconds_per_frame,
            "time_scale_ratio": ratio,
            "mapping_kind": mapping_kind,
            "anchor_count": len(anchors),
        }


def publish_physical_tracks(
    dsn: str,
    run_id: UUID,
    basis_id: UUID,
    *,
    minimum_detected_observations: int = 5,
    minimum_observed_progress_meters: float = 1.0,
    endpoint_window: int = 10,
    replace: bool = False,
    dry_run: bool = False,
) -> dict[str, object]:
    with connect(dsn, row_factory=dict_row) as connection:
        basis = _load_basis(connection, run_id, basis_id)
        all_verified = _load_verified_samples(connection, run_id)
        verified, eligibility = filter_safety_analysis_samples(
            all_verified,
            minimum_detected_observations=minimum_detected_observations,
            minimum_observed_progress_meters=minimum_observed_progress_meters,
            endpoint_window=endpoint_window,
        )
        checksum = source_checksum(verified)
        physical = enrich_samples(verified, basis)
        vehicles = len({sample.vehicle_id for sample in physical})
        summary = {
            "samples": len(physical),
            "vehicles": vehicles,
            "first_physical_time_seconds": min(s.physical_time_seconds for s in physical),
            "last_physical_time_seconds": max(s.physical_time_seconds for s in physical),
            "actual_elapsed_seconds": basis.elapsed_seconds,
            "seconds_per_frame": basis.seconds_per_frame,
            "mapping_kind": basis.mapping_kind,
            "source_checksum_sha256": checksum,
            "eligibility": eligibility,
        }
        if dry_run:
            connection.rollback()
            return {"status": "dry_run", **summary}

        with connection.transaction():
            existing = connection.execute(
                "SELECT id,status FROM tracking.physical_track_run "
                "WHERE run_id=%s AND time_basis_id=%s "
                "ORDER BY version DESC LIMIT 1",
                (run_id, basis_id),
            ).fetchone()
            if existing and not replace:
                raise ValueError(
                    f"此 Run/time basis 已發布 physical tracks: {existing['id']} "
                    f"({existing['status']})；重算必須明確使用 replace"
                )
            if existing and existing["status"] == "running":
                raise ValueError("此 Run/time basis 已有 running physical-track publication")
            version = connection.execute(
                "SELECT COALESCE(max(version),0)+1 AS version "
                "FROM tracking.physical_track_run WHERE run_id=%s",
                (run_id,),
            ).fetchone()["version"]
            publication = connection.execute(
                """
                INSERT INTO tracking.physical_track_run (
                    run_id,time_basis_id,version,status,source_checksum_sha256,parameters
                ) VALUES (%s,%s,%s,'running',%s,%s)
                RETURNING id
                """,
                (
                    run_id,
                    basis_id,
                    version,
                    checksum,
                    Jsonb({
                        "mapping": basis.mapping_kind,
                        "interval_denominator": "decoded_frame_count_minus_one",
                        "media_time_method": "frame_over_video_declared_fps",
                        "publication_semantics": "versioned_source_replacement",
                        "eligibility": eligibility,
                    }),
                ),
            ).fetchone()
            publication_id = publication["id"]
            with connection.cursor().copy(
                """
                COPY tracking.physical_track_sample (
                    physical_track_run_id,run_id,time_basis_id,vehicle_id,frame_number,
                    media_time_seconds,physical_time_seconds,physical_timestamp,
                    aerial_x_m,aerial_y_m,source_kind,synthetic
                ) FROM STDIN
                """
            ) as copy:
                for sample in physical:
                    copy.write_row(
                        (
                            publication_id,run_id,basis_id,sample.vehicle_id,
                            sample.frame_number,sample.media_time_seconds,
                            sample.physical_time_seconds,sample.physical_timestamp,
                            sample.aerial_x_m,sample.aerial_y_m,
                            sample.source_kind,sample.synthetic,
                        )
                    )
            connection.execute(
                """
                UPDATE tracking.physical_track_run
                SET status='succeeded',summary=%s,finished_at=now()
                WHERE id=%s
                """,
                (Jsonb(summary), publication_id),
            )
        return {
            "status": "succeeded",
            "physical_track_run_id": str(publication_id),
            "version": int(version),
            **summary,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="管理物理時間基準並發布 post-verify 軌跡")
    parser.add_argument("--dsn", default=os.environ.get("SSAS_DATABASE_DSN"))
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-basis")
    create.add_argument("--video-asset-id", required=True, type=UUID)
    create.add_argument("--actual-start-at", required=True, type=datetime.fromisoformat)
    create.add_argument("--actual-end-at", required=True, type=datetime.fromisoformat)
    create.add_argument("--decoded-frame-count", required=True, type=int)
    create.add_argument(
        "--source-kind",
        required=True,
        choices=("burned_in_video_clock", "user_supplied_capture_interval"),
    )
    create.add_argument("--confirmed-by", required=True, type=UUID)
    create.add_argument("--uncertainty-seconds", type=float, default=0.0)
    create.add_argument("--supersedes-id", type=UUID)
    create.add_argument(
        "--anchors-json",
        type=Path,
        help="burned-in clock anchors JSON array: frame_number, physical_timestamp, confidence, evidence",
    )
    publish = commands.add_parser("publish")
    publish.add_argument("--run-id", required=True, type=UUID)
    publish.add_argument("--time-basis-id", required=True, type=UUID)
    publish.add_argument("--minimum-detected-observations", type=int, default=5)
    publish.add_argument("--minimum-observed-progress-meters", type=float, default=1.0)
    publish.add_argument("--motion-endpoint-window", type=int, default=10)
    publish.add_argument("--replace", action="store_true")
    publish.add_argument("--dry-run", action="store_true")
    compare = commands.add_parser("compare-sqlite")
    compare.add_argument("--database", required=True, type=Path)
    compare.add_argument("--actual-start-at", required=True, type=datetime.fromisoformat)
    compare.add_argument("--actual-end-at", required=True, type=datetime.fromisoformat)
    compare.add_argument("--decoded-frame-count", required=True, type=int)
    compare.add_argument("--anchors-json", type=Path)
    compare.add_argument("--output", required=True, type=Path)
    arguments = parser.parse_args()
    if arguments.command != "compare-sqlite" and not arguments.dsn:
        parser.error("需要 --dsn 或 SSAS_DATABASE_DSN")
    if arguments.command == "create-basis":
        anchors = load_anchors(arguments.anchors_json)
        result = create_confirmed_time_basis(
            arguments.dsn,
            arguments.video_asset_id,
            actual_start_at=arguments.actual_start_at,
            actual_end_at=arguments.actual_end_at,
            decoded_frame_count=arguments.decoded_frame_count,
            source_kind=arguments.source_kind,
            confirmed_by=arguments.confirmed_by,
            uncertainty_seconds=arguments.uncertainty_seconds,
            supersedes_id=arguments.supersedes_id,
            anchors=anchors,
        )
    elif arguments.command == "publish":
        result = publish_physical_tracks(
            arguments.dsn,
            arguments.run_id,
            arguments.time_basis_id,
            minimum_detected_observations=arguments.minimum_detected_observations,
            minimum_observed_progress_meters=(
                arguments.minimum_observed_progress_meters
            ),
            endpoint_window=arguments.motion_endpoint_window,
            replace=arguments.replace,
            dry_run=arguments.dry_run,
        )
    else:
        verified, fps = load_sqlite_verified_samples(arguments.database)
        anchors = load_anchors(arguments.anchors_json)
        elapsed = (arguments.actual_end_at - arguments.actual_start_at).total_seconds()
        basis = TimeBasis(
            id=UUID(int=0),
            actual_start_at=arguments.actual_start_at,
            actual_end_at=arguments.actual_end_at,
            decoded_frame_count=arguments.decoded_frame_count,
            seconds_per_frame=elapsed / (arguments.decoded_frame_count - 1),
            mapping_kind=("piecewise_clock_anchors" if anchors else "linear_interval"),
            video_declared_fps=fps,
            uncertainty_seconds=1.0 if anchors else elapsed / (arguments.decoded_frame_count - 1),
            anchors=anchors,
        )
        physical = enrich_samples(verified, basis)
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        written = write_comparison_csv(arguments.output, physical)
        deltas = [
            sample.physical_time_seconds - sample.media_time_seconds
            for sample in physical
            if sample.media_time_seconds is not None
        ]
        result = {
            "status": "comparison_written",
            "output": str(arguments.output),
            "samples": written,
            "vehicles": len({sample.vehicle_id for sample in physical}),
            "mapping_kind": basis.mapping_kind,
            "source_checksum_sha256": source_checksum(verified),
            "minimum_time_delta_seconds": min(deltas) if deltas else None,
            "maximum_time_delta_seconds": max(deltas) if deltas else None,
        }
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
