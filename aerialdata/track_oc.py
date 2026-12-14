#!/usr/bin/env python3
"""Publish the run's selected road tracker. Legacy runs retain OC-SORT."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import getpass
import hashlib
import os
from pathlib import Path
import sys
import time
from typing import Sequence
from uuid import UUID

import cv2
import numpy as np
import psycopg
from psycopg.types.json import Jsonb
import torch


os.environ.setdefault("YOLO_CONFIG_DIR", "/tmp/ultralytics-config")

from ultralytics import YOLO  # noqa: E402
from geocord import (  # noqa: E402
    CameraRegistration,
    GeoConfig,
    load_ini,
    load_camera_registration,
)
from video_hls import (  # noqa: E402
    DEFAULT_HLS_ROOT,
    default_hls_playlist,
    publish_hls_video,
)
from video_overlay import DEFAULT_FONT, draw_id_badge, id_badge  # noqa: E402


DEFAULT_MODEL = "yolo26m.pt"
DEFAULT_TRACKER = str(Path(__file__).with_name("road_ocsort.yaml"))
DEFAULT_DEVICE = "0"


@dataclass(frozen=True)
class PostgresRunContext:
    """Immutable PostgreSQL identifiers and calibration scale for one run."""

    run_id: UUID
    project_id: UUID
    site_id: UUID
    calibration_id: UUID
    dataset_id: UUID
    grid_meters: float
    dataset_row_count: int
    aerial_grid_width: int
    aerial_grid_height: int
    track_attempt: int
    tracking_mode_id: int | None = None


def register_image_point(
    image_x: float,
    image_y: float,
    frame_number: int,
    registration: CameraRegistration | None,
) -> tuple[float, float]:
    """Map a raw-frame pixel into the frame-0 calibration coordinates."""
    if registration is None:
        return image_x, image_y
    matrix = np.asarray(registration.matrix_for_frame(frame_number), dtype=np.float64)
    homogeneous = matrix @ np.array((image_x, image_y, 1.0), dtype=np.float64)
    if abs(float(homogeneous[2])) < 1e-12:
        return image_x, image_y
    return (
        float(homogeneous[0] / homogeneous[2]),
        float(homogeneous[1] / homogeneous[2]),
    )


def keep_registered_boxes_on_road(
    boxes,
    road_mask: np.ndarray,
    frame_number: int,
    registration: CameraRegistration | None,
) -> int:
    """Filter raw-frame boxes using their registered bottom-centre pixels."""
    if boxes is None or len(boxes) == 0:
        return 0
    coordinates = boxes.xyxy.detach().cpu().numpy()
    keep = np.zeros(len(coordinates), dtype=bool)
    height, width = road_mask.shape
    for index, bbox in enumerate(coordinates):
        raw_x = (float(bbox[0]) + float(bbox[2])) / 2.0
        raw_y = float(bbox[3])
        reference_x, reference_y = register_image_point(
            raw_x, raw_y, frame_number, registration
        )
        image_x = int(round(reference_x))
        image_y = int(round(reference_y))
        if 0 <= image_x < width and 0 <= image_y < height:
            keep[index] = road_mask[image_y, image_x]
    removed = int((~keep).sum())
    boxes.data = boxes.data[
        torch.as_tensor(keep, dtype=torch.bool, device=boxes.data.device)
    ]
    return removed


def default_output_path(config: GeoConfig) -> Path:
    """Return the canonical case-local tracking-video path."""
    return config.videos_path / f"{config.casename}-track.mp4"


def load_postgres_aerial_coordinate_maps(
    dsn: str,
    password: str | None,
    context: PostgresRunContext,
    width: int,
    height: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Load the run-bound PostgreSQL aerialdata into dense lookup arrays."""
    aerial_x = np.full((height, width), -1, dtype=np.int32)
    aerial_y = np.full((height, width), -1, dtype=np.int32)
    latitude = np.full((height, width), np.nan, dtype=np.float64)
    longitude = np.full((height, width), np.nan, dtype=np.float64)
    loaded = 0
    with _connect_postgres(dsn, password) as connection:
        with connection.cursor(name=f"aerialdata_{context.dataset_id.hex}") as cursor:
            cursor.execute(
                """
                SELECT image_x,image_y,x,y,latitude,longitude
                FROM core.aerialdata
                WHERE dataset_id=%s
                """,
                (context.dataset_id,),
            )
            while rows := cursor.fetchmany(100_000):
                loaded += len(rows)
                values = np.asarray(rows, dtype=np.float64)
                ix = values[:, 0].astype(np.int32)
                iy = values[:, 1].astype(np.int32)
                ax = values[:, 2].astype(np.int32)
                ay = values[:, 3].astype(np.int32)
                inside = (ix >= 0) & (ix < width) & (iy >= 0) & (iy < height)
                if not bool(inside.all()):
                    raise ValueError("PostgreSQL aerialdata 含超出影片解析度的 image 座標")
                aerial_x[iy, ix] = ax
                aerial_y[iy, ix] = ay
                latitude[iy, ix] = values[:, 4]
                longitude[iy, ix] = values[:, 5]
    if loaded != context.dataset_row_count:
        raise ValueError(
            "PostgreSQL aerialdata 筆數不符: "
            f"metadata={context.dataset_row_count}, loaded={loaded}"
        )
    if loaded == 0:
        raise ValueError("PostgreSQL aerialdata dataset 沒有資料")
    if int(aerial_x.max()) >= context.aerial_grid_width:
        raise ValueError("PostgreSQL aerialdata x 超出 calibration grid width")
    if int(aerial_y.max()) >= context.aerial_grid_height:
        raise ValueError("PostgreSQL aerialdata y 超出 calibration grid height")
    return aerial_x, aerial_y, latitude, longitude


def lookup_aerial_data(
    aerial_x: np.ndarray,
    aerial_y: np.ndarray,
    latitude: np.ndarray,
    longitude: np.ndarray,
    image_x: int,
    image_y: int,
) -> tuple[int, int, float, float] | None:
    """Find the exact or nearest mapped road pixel within five pixels."""
    height, width = aerial_x.shape
    if 0 <= image_x < width and 0 <= image_y < height:
        if aerial_x[image_y, image_x] >= 0 and aerial_y[image_y, image_x] >= 0:
            return (
                int(aerial_x[image_y, image_x]),
                int(aerial_y[image_y, image_x]),
                float(latitude[image_y, image_x]),
                float(longitude[image_y, image_x]),
            )

    for radius in range(1, 6):
        x1, x2 = max(0, image_x - radius), min(width, image_x + radius + 1)
        y1, y2 = max(0, image_y - radius), min(height, image_y + radius + 1)
        if x1 >= x2 or y1 >= y2:
            continue
        valid = (aerial_x[y1:y2, x1:x2] >= 0) & (
            aerial_y[y1:y2, x1:x2] >= 0
        )
        if valid.any():
            row, column = np.argwhere(valid)[0]
            mapped_x, mapped_y = x1 + int(column), y1 + int(row)
            return (
                int(aerial_x[mapped_y, mapped_x]),
                int(aerial_y[mapped_y, mapped_x]),
                float(latitude[mapped_y, mapped_x]),
                float(longitude[mapped_y, mapped_x]),
            )
    return None


def _connect_postgres(dsn: str, password: str | None = None):
    keyword_arguments = {"password": password} if password is not None else {}
    return psycopg.connect(dsn, **keyword_arguments)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def register_postgres_tracking_media(
    dsn: str,
    context: PostgresRunContext,
    output: Path,
    result: dict[str, object],
    *,
    data_root: Path,
    hls_result: dict[str, object] | None,
    password: str | None = None,
) -> None:
    """Register a run's tracking MP4 and optional browser HLS playlist."""
    output = output.resolve()
    data_root = data_root.resolve()
    try:
        output_key = str(output.relative_to(data_root))
    except ValueError:
        output_key = str(output)
    media: dict[str, object] = {
        "mp4": {
            "path": str(output),
            "storage_key": output_key,
            "width": result["width"],
            "height": result["height"],
            "fps": result["fps"],
            "frame_count": result["frames"],
        }
    }
    artifacts = [
        {
            "artifact_type": "tracking_overlay_video",
            "storage_key": output_key,
            "relative_path": output_key,
            "checksum": _sha256_file(output),
            "size": output.stat().st_size,
            "mime_type": "video/mp4",
            "metadata": media["mp4"],
        }
    ]
    if hls_result is not None:
        playlist = Path(str(hls_result["playlist"])).resolve()
        hls_url = str(hls_result["url"])
        hls_key = hls_url.lstrip("/")
        media["hls"] = {
            "playlist": str(playlist),
            "path_url": hls_url,
            "stream_port": 8088,
            "segments": int(hls_result["segments"]),
            "segment_seconds": float(hls_result["segment_seconds"]),
        }
        artifacts.append(
            {
                "artifact_type": "tracking_overlay_hls",
                "storage_key": hls_key,
                "relative_path": hls_key,
                "checksum": _sha256_file(playlist),
                "size": playlist.stat().st_size,
                "mime_type": "application/vnd.apple.mpegurl",
                "metadata": media["hls"],
            }
        )

    with _connect_postgres(dsn, password) as connection:
        with connection.cursor() as cursor:
            for artifact in artifacts:
                cursor.execute(
                    """
                    INSERT INTO storage.artifact (
                        site_id,project_id,run_id,calibration_id,artifact_type,stage,
                        storage_backend,storage_key,relative_path,checksum_sha256,
                        size_bytes,mime_type,version,access_level,metadata
                    )
                    SELECT %s,%s,%s,%s,%s,'track_oc','local',%s,%s,%s,%s,%s,
                           COALESCE(max(version),0)+1,'workspace',%s
                    FROM storage.artifact
                    WHERE storage_backend='local' AND storage_key=%s
                    """,
                    (
                        context.site_id,
                        context.project_id,
                        context.run_id,
                        context.calibration_id,
                        artifact["artifact_type"],
                        artifact["storage_key"],
                        artifact["relative_path"],
                        artifact["checksum"],
                        artifact["size"],
                        artifact["mime_type"],
                        Jsonb(artifact["metadata"]),
                        artifact["storage_key"],
                    ),
                )
            cursor.execute(
                """
                UPDATE core.processing_run
                SET parameters=parameters || %s
                WHERE id=%s
                """,
                (Jsonb({"tracking_media": media}), context.run_id),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("找不到 tracking media 的 processing_run")


def prepare_postgres_tracking_run(
    dsn: str,
    run_id: UUID,
    *,
    password: str | None = None,
) -> PostgresRunContext:
    """Validate a new run and mark its track_oc stage as running."""
    with _connect_postgres(dsn, password) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT run.project_id, project.site_id,
                       run.calibration_id, run.status, calibration.status,
                       calibration.grid_meters, calibration.aerial_grid_width,
                       calibration.aerial_grid_height,
                       dataset.id, dataset.status, dataset.row_count,
                       dataset.aerial_x_min,dataset.aerial_x_max,
                       dataset.aerial_y_min,dataset.aerial_y_max,
                       project.calibration_id, run.parameters->'tracking_mode_id',
                       run.tracker_name
                FROM core.processing_run AS run
                JOIN core.project AS project ON project.id=run.project_id
                JOIN core.calibration_version AS calibration
                  ON calibration.id = run.calibration_id
                JOIN core.aerialdata_dataset AS dataset
                  ON dataset.calibration_id = calibration.id
                WHERE run.id = %s
                FOR UPDATE OF run
                """,
                (run_id,),
            )
            row = cursor.fetchone()
            if row is None:
                raise ValueError(
                    f"processing_run 不存在或沒有 aerialdata dataset: {run_id}"
                )
            (
                project_id,
                site_id,
                calibration_id,
                run_status,
                calibration_status,
                grid_meters,
                aerial_grid_width,
                aerial_grid_height,
                dataset_id,
                dataset_status,
                row_count,
                aerial_x_min,
                aerial_x_max,
                aerial_y_min,
                aerial_y_max,
                project_calibration_id,
                tracking_mode_id,
                tracker_name,
            ) = row
            if tracking_mode_id is not None:
                from camera_tracking import config_name
                if config_name(tracking_mode_id) != tracker_name:
                    raise ValueError("Tracking mode and saved tracker configuration disagree")
            elif tracker_name and tracker_name.startswith("camera_tracking/"):
                raise ValueError("Missing tracking_mode_id for camera tracker")
            if run_status not in {"queued", "processing"}:
                raise ValueError(
                    f"processing_run {run_id} 必須是 queued/processing，目前是 {run_status}"
                )
            if project_calibration_id != calibration_id:
                raise ValueError("project 與 processing_run 的 calibration_id 不一致")
            if calibration_status != "active":
                raise ValueError(
                    f"processing_run calibration 必須是 active，目前是 {calibration_status}"
                )
            if dataset_status != "ready":
                raise ValueError(
                    f"processing_run {run_id} 的 aerialdata dataset 不是 ready"
                )
            if grid_meters is None or float(grid_meters) <= 0.0:
                raise ValueError(
                    f"processing_run {run_id} 的 calibration 缺少 grid_meters"
                )
            if not aerial_grid_width or not aerial_grid_height:
                raise ValueError("processing_run calibration 缺少 aerial grid 尺寸")
            if (
                aerial_x_min != 0
                or aerial_y_min != 0
                or int(aerial_x_max) != int(aerial_grid_width) - 1
                or int(aerial_y_max) != int(aerial_grid_height) - 1
            ):
                raise ValueError("aerialdata dataset 範圍與 calibration grid 尺寸不一致")
            cursor.execute(
                "SELECT count(*) FROM tracking.carlist WHERE run_id = %s",
                (run_id,),
            )
            existing_rows = int(cursor.fetchone()[0])
            if existing_rows:
                raise ValueError(
                    f"processing_run {run_id} 已有 {existing_rows} 筆 raw track samples；"
                    "重跑必須建立新的 run_id"
                )
            cursor.execute(
                """
                SELECT COALESCE(max(attempt),0),
                       count(*) FILTER (WHERE status IN ('running','succeeded'))
                FROM core.run_stage
                WHERE run_id = %s AND name = 'track_oc'
                """,
                (run_id,),
            )
            previous_attempt, active_attempts = cursor.fetchone()
            if int(active_attempts):
                raise ValueError(
                    f"processing_run {run_id} 已有 running/succeeded track_oc stage"
                )
            track_attempt = int(previous_attempt) + 1
            cursor.execute(
                """
                UPDATE core.processing_run
                SET status = 'processing', started_at = COALESCE(started_at, now()),
                    error_summary = NULL
                WHERE id = %s
                """,
                (run_id,),
            )
            cursor.execute(
                """
                INSERT INTO core.run_stage
                    (run_id, name, sequence, attempt, status, started_at)
                VALUES (%s, 'track_oc', 0, %s, 'running', now())
                """,
                (run_id, track_attempt),
            )
    return PostgresRunContext(
        run_id=run_id,
        project_id=project_id,
        site_id=site_id,
        calibration_id=calibration_id,
        dataset_id=dataset_id,
        grid_meters=float(grid_meters),
        dataset_row_count=int(row_count),
        aerial_grid_width=int(aerial_grid_width),
        aerial_grid_height=int(aerial_grid_height),
        track_attempt=track_attempt,
        tracking_mode_id=tracking_mode_id,
    )


def postgres_raw_sample(
    run_id: UUID,
    row: tuple[object, ...],
    *,
    fps: float,
    grid_meters: float,
) -> tuple[object, ...]:
    """Map one tracker observation to the shared carlist source fields.

    The name is retained only for the focused compatibility test; no
    ``raw_track_sample`` row is created.
    """
    frame_number = int(row[0])
    confidence = float(row[6])
    aerial_grid_x = int(row[9])
    aerial_grid_y = int(row[10])
    latitude = float(row[11])
    longitude = float(row[12])
    has_geographic_position = (
        np.isfinite(latitude)
        and np.isfinite(longitude)
        and not (latitude == 0.0 and longitude == 0.0)
    )
    geographic_position = (
        f"SRID=4326;POINT({longitude:.15g} {latitude:.15g})"
        if has_geographic_position
        else None
    )
    aerial_x_m = aerial_grid_x * grid_meters if has_geographic_position else None
    aerial_y_m = aerial_grid_y * grid_meters if has_geographic_position else None
    source_data = {
        "source": "track_oc",
        "synthetic": confidence <= 0.0,
        "aerial_grid_x": aerial_grid_x if has_geographic_position else None,
        "aerial_grid_y": aerial_grid_y if has_geographic_position else None,
        "bbox_area_px": int(row[13]),
        "pixel_mean": float(row[14]),
        "pixel_rms": float(row[15]),
        "direction": str(row[17]),
    }
    left = float(row[2])
    top = float(row[3])
    return (
        run_id,
        int(row[16]),
        frame_number,
        frame_number / fps,
        int(row[1]),
        confidence,
        left,
        top,
        left + float(row[4]),
        top + float(row[5]),
        float(row[7]),
        float(row[8]),
        aerial_x_m,
        aerial_y_m,
        geographic_position,
        source_data,
    )


def postgres_carlist_sample(
    run_id: UUID, row: tuple[object, ...], *, fps: float, grid_meters: float
) -> tuple[object, ...]:
    raw = postgres_raw_sample(run_id, row, fps=fps, grid_meters=grid_meters)
    (_, raw_track_id, frameid, image_time_seconds, classid, confidence,
     bbox_left, bbox_top, bbox_right, bbox_bottom, bottom_x_px, bottom_y_px,
     bottom_x_m, bottom_y_m, _geographic_position, _source_data) = raw
    latitude, longitude = float(row[11]), float(row[12])
    if not (np.isfinite(latitude) and np.isfinite(longitude)) or (latitude == 0.0 and longitude == 0.0):
        latitude = longitude = None
    return (
        run_id, frameid, image_time_seconds, classid, confidence,
        bbox_left, bbox_top, bbox_right - bbox_left, bbox_bottom - bbox_top,
        bottom_x_px, bottom_y_px, bottom_x_m, bottom_y_m, latitude, longitude,
        raw_track_id, "interpolated" if confidence <= 0.0 else "detected",
    )


def write_postgres_raw_track_samples(
    dsn: str,
    context: PostgresRunContext,
    rows: list[tuple[object, ...]],
    *,
    fps: float,
    interpolated_rows: int,
    password: str | None = None,
) -> None:
    """Atomically COPY a completed tracking result into PostgreSQL."""
    if not rows:
        raise ValueError("沒有 raw track samples 可寫入 PostgreSQL")
    with _connect_postgres(dsn, password) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT status FROM core.processing_run WHERE id = %s FOR UPDATE",
                (context.run_id,),
            )
            status_row = cursor.fetchone()
            if status_row is None:
                raise ValueError(f"processing_run 不存在: {context.run_id}")
            if status_row[0] != "processing":
                raise ValueError(
                    f"processing_run {context.run_id} 必須是 processing，"
                    f"目前是 {status_row[0]}"
                )
            cursor.execute(
                "SELECT count(*) FROM tracking.carlist WHERE run_id = %s",
                (context.run_id,),
            )
            existing_rows = int(cursor.fetchone()[0])
            if existing_rows:
                raise ValueError(
                    f"processing_run {context.run_id} 已有 {existing_rows} 筆 carlist observations"
                )
            with cursor.copy(
                """
                COPY tracking.carlist (
                    run_id,frameid,image_time_seconds,classid,confidence,
                    bbox_left,bbox_top,bbox_width,bbox_height,
                    bottom_center_x_px,bottom_center_y_px,
                    bottom_center_x_m,bottom_center_y_m,latitude,longitude,
                    raw_track_id,source_kind
                ) FROM STDIN
                """
            ) as copy:
                for source_row in rows:
                    values = postgres_carlist_sample(
                        context.run_id,
                        source_row,
                        fps=fps,
                        grid_meters=context.grid_meters,
                    )
                    copy.write_row(values)
            cursor.execute(
                "SELECT count(*) FROM tracking.carlist WHERE run_id = %s",
                (context.run_id,),
            )
            inserted_rows = int(cursor.fetchone()[0])
            if inserted_rows != len(rows):
                raise RuntimeError(
                    f"carlist 筆數不符: expected={len(rows)}, "
                    f"actual={inserted_rows}"
                )
            cursor.execute(
                """
                UPDATE core.run_stage
                SET status = 'succeeded', finished_at = now(),
                    quality_summary = %s
                WHERE run_id = %s AND name = 'track_oc' AND attempt = %s
                """,
                (
                    Jsonb(
                        {
                            "tracking_mode_id": context.tracking_mode_id,
                            "carlist_observations": inserted_rows,
                            "detected_observations": len(rows) - interpolated_rows,
                            "interpolated_observations": interpolated_rows,
                        }
                    ),
                    context.run_id,
                    context.track_attempt,
                ),
            )


def mark_postgres_tracking_run_failed(
    dsn: str,
    run_id: UUID,
    error: Exception,
    *,
    password: str | None = None,
) -> None:
    """Record a tracking failure without masking the original exception."""
    summary = str(error).strip()[:2000] or type(error).__name__
    with _connect_postgres(dsn, password) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE core.processing_run
                SET status = 'failed', finished_at = now(), error_summary = %s
                WHERE id = %s AND status = 'processing'
                """,
                (summary, run_id),
            )
            cursor.execute(
                """
                UPDATE core.run_stage
                SET status = 'failed', finished_at = now(), error = %s
                WHERE run_id = %s AND name = 'track_oc' AND status = 'running'
                """,
                (Jsonb({"message": summary, "type": type(error).__name__}), run_id),
            )


def interpolate_carlist_gaps(
    rows: list[tuple[object, ...]],
    *,
    max_gap: int,
    registration: CameraRegistration | None = None,
) -> tuple[list[tuple[object, ...]], int]:
    """Fill short internal gaps of an already-resolved stable track.

    Synthetic observations use confidence 0.0 so downstream consumers can
    distinguish interpolation from a detector observation.
    """
    by_track: dict[int, list[tuple[object, ...]]] = {}
    for row in rows:
        by_track.setdefault(int(row[16]), []).append(row)

    filled = list(rows)
    inserted = 0
    for stable_id, track_rows in by_track.items():
        track_rows.sort(key=lambda row: int(row[0]))
        for start, end in zip(track_rows, track_rows[1:]):
            start_frame = int(start[0])
            end_frame = int(end[0])
            missing = end_frame - start_frame - 1
            if missing <= 0 or missing > max_gap:
                continue
            if (
                registration is not None
                and start_frame < registration.stable_from_frame < end_frame
            ):
                # Raw boxes on the two sides of this boundary belong to two
                # different camera views and cannot be linearly interpolated.
                continue

            frame_span = end_frame - start_frame
            longitudinal_delta = float(end[10]) - float(start[10])
            per_frame_longitudinal = longitudinal_delta / frame_span
            if abs(per_frame_longitudinal) < 0.5:
                direction = ""
            elif per_frame_longitudinal < 0.0:
                direction = "u"
            else:
                direction = "d"

            for offset in range(1, frame_span):
                alpha = offset / frame_span

                def lerp(index: int) -> float:
                    return float(start[index]) + alpha * (
                        float(end[index]) - float(start[index])
                    )

                left = int(round(lerp(2)))
                top = int(round(lerp(3)))
                width = max(1, int(round(lerp(4))))
                height = max(1, int(round(lerp(5))))
                class_id = int(start[1] if alpha < 0.5 else end[1])
                filled.append(
                    (
                        start_frame + offset,
                        class_id,
                        left,
                        top,
                        width,
                        height,
                        0.0,
                        left + width // 2,
                        top + height,
                        int(round(lerp(9))),
                        int(round(lerp(10))),
                        lerp(11),
                        lerp(12),
                        width * height,
                        lerp(14),
                        lerp(15),
                        stable_id,
                        direction,
                    )
                )
                inserted += 1

    filled.sort(key=lambda row: (int(row[0]), int(row[16])))
    return filled, inserted


def box_iou(first: np.ndarray, second: np.ndarray) -> float:
    left = max(float(first[0]), float(second[0]))
    top = max(float(first[1]), float(second[1]))
    right = min(float(first[2]), float(second[2]))
    bottom = min(float(first[3]), float(second[3]))
    intersection = max(0.0, right - left) * max(0.0, bottom - top)
    first_area = max(0.0, float(first[2] - first[0])) * max(
        0.0, float(first[3] - first[1])
    )
    second_area = max(0.0, float(second[2] - second[0])) * max(
        0.0, float(second[3] - second[1])
    )
    union = first_area + second_area - intersection
    return intersection / union if union > 0 else 0.0


def box_containment(first: np.ndarray, second: np.ndarray) -> float:
    """Return intersection divided by the smaller box area."""
    left = max(float(first[0]), float(second[0]))
    top = max(float(first[1]), float(second[1]))
    right = min(float(first[2]), float(second[2]))
    bottom = min(float(first[3]), float(second[3]))
    intersection = max(0.0, right - left) * max(0.0, bottom - top)
    first_area = max(0.0, float(first[2] - first[0])) * max(
        0.0, float(first[3] - first[1])
    )
    second_area = max(0.0, float(second[2] - second[0])) * max(
        0.0, float(second[3] - second[1])
    )
    smaller_area = min(first_area, second_area)
    return intersection / smaller_area if smaller_area > 0 else 0.0


@dataclass
class StableTrack:
    stable_id: int
    bbox: np.ndarray
    ground: np.ndarray
    last_frame: int
    velocity: np.ndarray = field(default_factory=lambda: np.zeros(2, dtype=float))
    stopped_frames: int = 0
    raw_ids: set[int] = field(default_factory=set)
    class_id: int | None = None


def compatible_track_classes(first: int | None, second: int | None) -> bool:
    """Return whether two COCO classes may describe the same road user."""
    if first is None or second is None or first == second:
        return True
    # Detectors commonly alternate among car/bus/truck for the same large
    # vehicle, and among bicycle/motorcycle for a powered two-wheeler.  A
    # person must never be merged into either vehicle group.
    return ({first, second} <= {2, 5, 7}) or ({first, second} <= {1, 3})


class StableIdPostprocessor:
    """Repair tracker ID fragmentation using fixed-camera road coordinates."""

    def __init__(
        self,
        aerial_x: np.ndarray,
        aerial_y: np.ndarray,
        *,
        registration: CameraRegistration | None = None,
        hold_frames: int = 12,
        moving_hold_frames: int = 6,
    ) -> None:
        self.aerial_x = aerial_x
        self.aerial_y = aerial_y
        self.registration = registration
        self.hold_frames = hold_frames
        self.moving_hold_frames = min(moving_hold_frames, hold_frames)
        self.next_id = 1
        self.tracks: dict[int, StableTrack] = {}
        self.raw_to_stable: dict[int, int] = {}
        self.id_aliases: dict[int, int] = {}

        valid = (aerial_x >= 0) & (aerial_y >= 0)
        if valid.any():
            self.ground_y_min = float(aerial_y[valid].min())
            self.ground_y_max = float(aerial_y[valid].max())
        else:
            self.ground_y_min = 0.0
            self.ground_y_max = 0.0
        self.exit_margin = max(30.0, (self.ground_y_max - self.ground_y_min) * 0.04)

    def resolve_id(self, stable_id: int) -> int:
        """Resolve stable-ID aliases created by duplicate-track merging."""
        path: list[int] = []
        while stable_id in self.id_aliases:
            path.append(stable_id)
            stable_id = self.id_aliases[stable_id]
        for alias in path:
            self.id_aliases[alias] = stable_id
        return stable_id

    def _merge_stable_ids(self, duplicate_id: int, canonical_id: int) -> None:
        duplicate_id = self.resolve_id(duplicate_id)
        canonical_id = self.resolve_id(canonical_id)
        if duplicate_id == canonical_id:
            return
        duplicate = self.tracks.pop(duplicate_id, None)
        canonical = self.tracks.get(canonical_id)
        if duplicate is not None and canonical is not None:
            canonical.raw_ids.update(duplicate.raw_ids)
        self.id_aliases[duplicate_id] = canonical_id
        self.raw_to_stable = {
            raw_id: canonical_id if self.resolve_id(stable_id) == duplicate_id else self.resolve_id(stable_id)
            for raw_id, stable_id in self.raw_to_stable.items()
        }

    def deduplicate(
        self,
        boxes: np.ndarray,
        raw_ids: list[int],
        confidences: list[float],
        frame_id: int = 0,
        class_ids: list[int] | None = None,
    ) -> tuple[list[int], list[tuple[int, int]]]:
        """Remove two tracker outputs that describe the same physical object."""
        grounds = [self._ground_point(box, frame_id) for box in boxes]
        order = sorted(
            range(len(boxes)),
            key=lambda index: (
                raw_ids[index] in self.raw_to_stable,
                confidences[index],
            ),
            reverse=True,
        )
        kept: list[int] = []
        aliases: list[tuple[int, int]] = []
        for index in order:
            duplicate_of: int | None = None
            for selected in kept:
                if class_ids is not None and not compatible_track_classes(
                    class_ids[index], class_ids[selected]
                ):
                    continue
                overlap = box_iou(boxes[index], boxes[selected])
                containment = box_containment(boxes[index], boxes[selected])
                ground_distance = float("inf")
                if grounds[index] is not None and grounds[selected] is not None:
                    ground_distance = float(np.linalg.norm(grounds[index] - grounds[selected]))
                if (
                    overlap >= 0.85
                    or containment >= 0.70
                    or (overlap >= 0.30 and ground_distance <= 10.0)
                ):
                    duplicate_of = selected
                    break
            if duplicate_of is None:
                kept.append(index)
            else:
                aliases.append((raw_ids[index], raw_ids[duplicate_of]))
        kept.sort()
        return kept, aliases

    def register_duplicate_aliases(self, aliases: list[tuple[int, int]]) -> None:
        """Route future duplicate raw IDs to one live stable ID.

        Do not alias the historical stable IDs.  Two different vehicles may
        overlap for one frame; retroactively merging their complete histories
        creates an impossible teleporting trajectory.
        """
        for duplicate_raw, canonical_raw in aliases:
            canonical_id = self.raw_to_stable.get(canonical_raw)
            if canonical_id is None:
                continue
            canonical_id = self.resolve_id(canonical_id)
            duplicate_id = self.raw_to_stable.get(duplicate_raw)
            if duplicate_id is not None:
                duplicate_id = self.resolve_id(duplicate_id)
                if duplicate_id != canonical_id:
                    duplicate = self.tracks.get(duplicate_id)
                    canonical = self.tracks.get(canonical_id)
                    if duplicate is not None and canonical is not None:
                        canonical.raw_ids.update(duplicate.raw_ids)
            self.raw_to_stable[duplicate_raw] = canonical_id

    def _moving_out_of_road(self, record: StableTrack) -> bool:
        y = float(record.ground[1])
        vy = float(record.velocity[1])
        return (
            y <= self.ground_y_min + self.exit_margin and vy < -2.0
        ) or (
            y >= self.ground_y_max - self.exit_margin and vy > 2.0
        )

    def _ground_point(
        self, bbox: np.ndarray, frame_id: int = 0
    ) -> np.ndarray | None:
        height, width = self.aerial_x.shape
        raw_x = (float(bbox[0]) + float(bbox[2])) / 2.0
        raw_y = float(bbox[3])
        reference_x, reference_y = register_image_point(
            raw_x, raw_y, frame_id, self.registration
        )
        ix = int(round(reference_x))
        iy = int(round(reference_y))
        if not (0 <= ix < width and 0 <= iy < height):
            return None
        ax = int(self.aerial_x[iy, ix])
        ay = int(self.aerial_y[iy, ix])
        if ax >= 0 and ay >= 0:
            return np.array((ax, ay), dtype=float)

        # Kalman-smoothed boxes can move a few pixels outside the exact mask.
        for radius in range(1, 6):
            x1, x2 = max(0, ix - radius), min(width, ix + radius + 1)
            y1, y2 = max(0, iy - radius), min(height, iy + radius + 1)
            valid = (self.aerial_x[y1:y2, x1:x2] >= 0) & (
                self.aerial_y[y1:y2, x1:x2] >= 0
            )
            if valid.any():
                row, column = np.argwhere(valid)[0]
                return np.array(
                    (
                        self.aerial_x[y1 + row, x1 + column],
                        self.aerial_y[y1 + row, x1 + column],
                    ),
                    dtype=float,
                )
        return None

    def _cost(
        self,
        record: StableTrack,
        bbox: np.ndarray,
        ground: np.ndarray,
        raw_id: int,
        frame_id: int,
        class_id: int | None = None,
    ) -> float | None:
        if not compatible_track_classes(record.class_id, class_id):
            return None
        gap = max(1, frame_id - record.last_frame)
        if gap > self.hold_frames:
            return None
        if record.stopped_frames < 5 and gap > self.moving_hold_frames:
            return None
        predicted = record.ground + record.velocity * min(gap, 12)
        lateral = abs(float(ground[0] - predicted[0]))
        longitudinal = abs(float(ground[1] - predicted[1]))

        # aerialdata uses a 3 cm grid. Keep matches in the same lane and allow
        # more longitudinal movement as the observation gap grows.
        lateral_gate = 75.0 + min(gap, 30) * 1.5
        longitudinal_gate = 90.0 + min(gap, 30) * 28.0
        if record.stopped_frames >= 5:
            lateral_gate = min(lateral_gate, 45.0)
            longitudinal_gate = min(longitudinal_gate, 65.0 + gap * 8.0)
        overlap = box_iou(record.bbox, bbox)
        containment = box_containment(record.bbox, bbox)

        # Detectors often alternate between a whole-truck box and a box for
        # its cab or cargo body. Permit that short, strongly-contained box
        # transition without relaxing matching after a longer occlusion.
        component_transition = gap <= 2 and containment >= 0.70
        if component_transition:
            lateral_gate = max(lateral_gate, 180.0)
            longitudinal_gate = max(longitudinal_gate, 240.0)
        if lateral > lateral_gate or longitudinal > longitudinal_gate:
            return None
        if (
            gap <= 2
            and overlap < 0.02
            and not component_transition
            and longitudinal > 100.0
        ):
            return None

        cost = (
            2.2 * lateral / lateral_gate
            + longitudinal / longitudinal_gate
            + 0.45 * (1.0 - overlap)
        )
        if raw_id in record.raw_ids:
            cost -= 0.65
        if component_transition:
            cost -= 0.55 * containment
        return cost

    def update(
        self,
        boxes: np.ndarray,
        raw_ids: list[int],
        frame_id: int,
        class_ids: list[int] | None = None,
    ) -> list[int | None]:
        if class_ids is None:
            class_ids = [None] * len(raw_ids)  # type: ignore[list-item]
        stale = [
            stable_id
            for stable_id, record in self.tracks.items()
            if frame_id - record.last_frame > (
                self.hold_frames
                if record.stopped_frames >= 5
                else self.moving_hold_frames
            )
        ]
        for stable_id in stale:
            del self.tracks[stable_id]
        self.raw_to_stable = {
            raw_id: stable_id
            for raw_id, stable_id in self.raw_to_stable.items()
            if stable_id in self.tracks
        }

        grounds = [self._ground_point(box, frame_id) for box in boxes]
        assignments: dict[int, int] = {}
        used_stable_ids: set[int] = set()
        candidates: list[tuple[float, int, int]] = []

        # A live raw tracker ID owns its stable ID before spatial recovery is
        # attempted. This prevents nearby stopped vehicles from stealing IDs.
        for detection_index, (bbox, ground, raw_id, class_id) in enumerate(
            zip(boxes, grounds, raw_ids, class_ids)
        ):
            stable_id = self.raw_to_stable.get(raw_id)
            if stable_id is None or ground is None:
                continue
            stable_id = self.resolve_id(stable_id)
            record = self.tracks.get(stable_id)
            if record is None or stable_id in used_stable_ids:
                continue
            if self._cost(record, bbox, ground, raw_id, frame_id, class_id) is None:
                continue
            assignments[detection_index] = stable_id
            used_stable_ids.add(stable_id)

        for detection_index, (bbox, ground, raw_id, class_id) in enumerate(
            zip(boxes, grounds, raw_ids, class_ids)
        ):
            if detection_index in assignments:
                continue
            if ground is None:
                continue
            for stable_id, record in self.tracks.items():
                stable_id = self.resolve_id(stable_id)
                if stable_id in used_stable_ids:
                    continue
                cost = self._cost(
                    record, bbox, ground, raw_id, frame_id, class_id
                )
                if cost is not None:
                    candidates.append((cost, detection_index, stable_id))

        # If two stopped/nearby tracks are almost equally plausible, omit the
        # observation. Missing a few frames is safer than an identity switch.
        by_detection: dict[int, list[float]] = {}
        for cost, detection_index, _ in candidates:
            by_detection.setdefault(detection_index, []).append(cost)
        ambiguous = {
            detection_index
            for detection_index, costs in by_detection.items()
            if len(costs) >= 2 and sorted(costs)[1] - sorted(costs)[0] < 0.18
        }

        # Global lowest-cost greedy matching prevents a stable ID from being
        # assigned to two detections in a dense stopped queue.
        for _, detection_index, stable_id in sorted(candidates):
            if (
                detection_index in ambiguous
                or detection_index in assignments
                or stable_id in used_stable_ids
            ):
                continue
            assignments[detection_index] = stable_id
            used_stable_ids.add(stable_id)

        stable_ids: list[int | None] = []
        for detection_index, (bbox, ground, raw_id, class_id) in enumerate(
            zip(boxes, grounds, raw_ids, class_ids)
        ):
            stable_id = assignments.get(detection_index)
            if stable_id is None:
                if detection_index in ambiguous or ground is None:
                    stable_ids.append(None)
                    continue
                stable_id = self.next_id
                self.next_id += 1
                effective_ground = (
                    ground
                    if ground is not None
                    else np.array(
                        ((bbox[0] + bbox[2]) / 2.0, bbox[3]), dtype=float
                    )
                )
                self.tracks[stable_id] = StableTrack(
                    stable_id=stable_id,
                    bbox=bbox.copy(),
                    ground=effective_ground.copy(),
                    last_frame=frame_id,
                    class_id=class_id,
                )
            else:
                record = self.tracks[stable_id]
                effective_ground = ground if ground is not None else record.ground
                gap = max(1, frame_id - record.last_frame)
                measured_velocity = (effective_ground - record.ground) / gap
                speed = float(np.linalg.norm(measured_velocity))
                if speed < 2.0:
                    record.stopped_frames += 1
                    measured_velocity[:] = 0.0
                else:
                    record.stopped_frames = 0
                record.velocity = 0.75 * record.velocity + 0.25 * measured_velocity
                record.bbox = bbox.copy()
                record.ground = effective_ground.copy()
                record.last_frame = frame_id
                if record.class_id is None:
                    record.class_id = class_id

            record = self.tracks[stable_id]
            record.raw_ids.add(raw_id)
            if len(record.raw_ids) > 8:
                record.raw_ids = {raw_id}
            self.raw_to_stable[raw_id] = stable_id
            stable_ids.append(stable_id)

        # Once a vehicle is moving through lt-rt or lb-rb and is no longer
        # observed, retire it immediately so a later entrant cannot reuse it.
        assigned_now = {stable_id for stable_id in stable_ids if stable_id is not None}
        exiting = [
            stable_id
            for stable_id, record in self.tracks.items()
            if stable_id not in assigned_now
            and record.last_frame < frame_id
            and self._moving_out_of_road(record)
        ]
        for stable_id in exiting:
            del self.tracks[stable_id]
        if exiting:
            exiting_set = set(exiting)
            self.raw_to_stable = {
                raw_id: stable_id
                for raw_id, stable_id in self.raw_to_stable.items()
                if self.resolve_id(stable_id) not in exiting_set
            }
        return stable_ids


def draw_tracking_frame(
    frame: np.ndarray,
    raw_data: torch.Tensor,
    tracked_coordinates: np.ndarray,
    stable_ids: list[int | None],
) -> np.ndarray:
    """Draw unmatched detections once and confirmed tracks once."""
    annotated = frame.copy()
    raw_boxes = (
        raw_data[:, :4].detach().cpu().numpy()
        if len(raw_data)
        else np.empty((0, 4), dtype=float)
    )
    # Gray boxes are detector-only observations that do not yet have an ID.
    for raw_box in raw_boxes:
        if any(box_iou(raw_box, tracked) >= 0.45 for tracked in tracked_coordinates):
            continue
        x1, y1, x2, y2 = np.rint(raw_box).astype(int)
        cv2.rectangle(annotated, (x1, y1), (x2, y2), (160, 160, 160), 1)

    height, width = frame.shape[:2]
    for xyxy, stable_id in zip(tracked_coordinates, stable_ids):
        if stable_id is None:
            continue
        x1, y1, x2, y2 = np.rint(xyxy).astype(int)
        x1 = max(0, min(x1, width - 1))
        x2 = max(0, min(x2, width - 1))
        y1 = max(0, min(y1, height - 1))
        y2 = max(0, min(y2, height - 1))
        cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 255, 0), 2)
        label = str(stable_id)
        badge = id_badge(label, 30, str(DEFAULT_FONT))
        badge_height, _ = badge.shape[:2]
        draw_id_badge(
            annotated,
            label,
            left=x1,
            top=y1 - badge_height - 4,
            font_size=30,
            font_path=DEFAULT_FONT,
        )
    return annotated


def track_video(
    video: Path,
    output: Path,
    *,
    postgres_dsn: str,
    postgres_password: str | None,
    run_context: PostgresRunContext,
    registration: CameraRegistration | None,
    model_name: str,
    tracker: str,
    device: str,
    confidence: float,
    iou: float,
    codec: str,
    max_frames: int | None,
    force: bool,
    image_points: Sequence[tuple[float, float]] | None = None,
) -> dict[str, int | float | str]:
    if not video.is_file():
        raise FileNotFoundError(f"找不到輸入影片: {video}")
    if video.resolve() == output.resolve():
        raise ValueError("輸入影片與輸出影片不能是同一個檔案")
    if output.exists() and not force:
        raise FileExistsError(f"輸出已存在；如要覆蓋請加 --force: {output}")
    if len(codec) != 4:
        raise ValueError("codec 必須是四個字元，例如 mp4v")

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.stem}.partial{output.suffix}")
    if temporary.exists():
        temporary.unlink()

    model = YOLO(model_name)
    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise RuntimeError(f"OpenCV 無法開啟影片: {video}")

    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = float(capture.get(cv2.CAP_PROP_FPS))
    total_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    if width <= 0 or height <= 0 or fps <= 0:
        capture.release()
        raise RuntimeError(
            f"影片資訊無效: width={width}, height={height}, fps={fps}"
        )

    stride = int(model.model.stride.max().item())
    inference_size = (
        ((height + stride - 1) // stride) * stride,
        ((width + stride - 1) // stride) * stride,
    )
    aerial_x, aerial_y, latitude, longitude = load_postgres_aerial_coordinate_maps(
        postgres_dsn,
        postgres_password,
        run_context,
        width,
        height,
    )
    road_mask = (aerial_x >= 0) & (aerial_y >= 0)
    road_pixels = int(road_mask.sum())
    started = time.monotonic()
    offline = None
    if run_context.tracking_mode_id is not None:
        from camera_tracking import RoadRegion, config_name, track

        capture.release()
        region = RoadRegion(image_points, road_mask, registration)
        tracker = config_name(run_context.tracking_mode_id)
        print(f"Run tracker {tracker}", flush=True)
        offline, inference_size = track(
            run_context.tracking_mode_id, model, video, max_frames, fps, region, device
        )
        # Render the final IDs after all association passes have finished.
        capture = cv2.VideoCapture(str(video))
    else:
        stable_id_postprocessor = StableIdPostprocessor(
            aerial_x,
            aerial_y,
            registration=registration,
            hold_frames=max(3, round(fps * 3.0)),
            moving_hold_frames=max(2, round(fps * 1.5)),
        )

    captured_detections: list[torch.Tensor] = []
    ignored_boxes = 0 if offline is None else region.ignored
    current_frame_number = 0

    def retain_and_capture_detections(predictor) -> None:
        """Filter before OC-SORT, while retaining boxes for rendering."""
        nonlocal ignored_boxes
        captured_detections.clear()
        for prediction_result in predictor.results:
            ignored_boxes += keep_registered_boxes_on_road(
                prediction_result.boxes,
                road_mask,
                current_frame_number,
                registration,
            )
            captured_detections.append(
                prediction_result.boxes.data.detach().clone()
            )

    if offline is None:
        # Registered before Ultralytics installs its tracker callback.
        model.add_callback(
            "on_predict_postprocess_end", retain_and_capture_detections
        )

    writer = cv2.VideoWriter(
        str(temporary),
        cv2.VideoWriter_fourcc(*codec),
        fps,
        (width, height),
    )
    if not writer.isOpened():
        capture.release()
        raise RuntimeError(f"無法建立輸出影片，codec={codec}: {temporary}")

    frames_processed = 0
    detection_boxes = 0
    confirmed_track_boxes = 0
    unique_ids: set[int] = set()
    frames_with_detections = 0
    carlist_rows: list[tuple[object, ...]] = []
    missing_geographic_points = 0
    completed = False

    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                completed = True
                break
            if max_frames is not None and frames_processed >= max_frames:
                completed = True
                break

            current_frame_number = frames_processed

            if offline is not None:
                rows = offline[frames_processed]
                raw_data = torch.from_numpy(np.asarray([d.box for d in rows]).reshape(-1, 4))
                assigned = [d for d in rows if d.identity is not None]
                coordinates = np.asarray([d.box for d in assigned]).reshape(-1, 4)
                stable_ids = [d.identity for d in assigned]
                class_ids = [d.class_id for d in assigned]
                confidences = [d.confidence for d in assigned]
            else:
                result = model.track(
                    source=frame,
                    persist=True,
                    tracker=tracker,
                    conf=confidence,
                    iou=iou,
                    imgsz=inference_size,
                    agnostic_nms=True,
                    device=device,
                    verbose=False,
                )[0]

                raw_data = captured_detections[0]

                tracked_boxes = result.boxes
                coordinates = np.empty((0, 4), dtype=float)
                stable_ids: list[int | None] = []
                if (
                    tracked_boxes is not None
                    and tracked_boxes.is_track
                    and tracked_boxes.id is not None
                ):
                    all_raw_ids = tracked_boxes.id.int().cpu().tolist()
                    all_coordinates = tracked_boxes.xyxy.detach().cpu().numpy()
                    all_class_ids = tracked_boxes.cls.int().cpu().tolist()
                    all_confidences = tracked_boxes.conf.detach().cpu().tolist()
                    keep_indices, duplicate_aliases = stable_id_postprocessor.deduplicate(
                        all_coordinates,
                        all_raw_ids,
                        all_confidences,
                        frames_processed,
                        all_class_ids,
                    )
                    coordinates = all_coordinates[keep_indices]
                    raw_ids = [all_raw_ids[index] for index in keep_indices]
                    class_ids = [all_class_ids[index] for index in keep_indices]
                    confidences = [all_confidences[index] for index in keep_indices]
                    stable_ids = stable_id_postprocessor.update(
                        coordinates, raw_ids, frames_processed, class_ids
                    )
                    stable_id_postprocessor.register_duplicate_aliases(duplicate_aliases)
                    stable_ids = [
                        stable_id_postprocessor.resolve_id(stable_id)
                        if stable_id is not None
                        else None
                        for stable_id in stable_ids
                    ]
            detection_boxes += len(raw_data)
            if len(raw_data):
                frames_with_detections += 1
            if stable_ids:
                confirmed_track_boxes += sum(
                    stable_id is not None for stable_id in stable_ids
                )
                unique_ids.update(
                    stable_id for stable_id in stable_ids if stable_id is not None
                )
                for bbox, class_id, detection_confidence, stable_id in zip(
                    coordinates, class_ids, confidences, stable_ids
                ):
                    if stable_id is None:
                        continue
                    left, top, right, bottom = np.rint(bbox).astype(int)
                    left = int(max(0, min(left, width - 1)))
                    right = int(max(0, min(right, width)))
                    top = int(max(0, min(top, height - 1)))
                    bottom = int(max(0, min(bottom, height)))
                    box_width = int(max(0, right - left))
                    box_height = int(max(0, bottom - top))
                    if box_width == 0 or box_height == 0:
                        continue

                    center_x = max(
                        0, min(width - 1, int(round((left + right) / 2.0)))
                    )
                    center_y = max(0, min(height - 1, bottom))
                    reference_x, reference_y = register_image_point(
                        center_x,
                        center_y,
                        frames_processed,
                        registration,
                    )
                    geographic = lookup_aerial_data(
                        aerial_x,
                        aerial_y,
                        latitude,
                        longitude,
                        int(round(reference_x)),
                        int(round(reference_y)),
                    )
                    if geographic is None:
                        aer_x_value, aer_y_value = 0, 0
                        latitude_value, longitude_value = 0.0, 0.0
                        missing_geographic_points += 1
                    else:
                        (
                            aer_x_value,
                            aer_y_value,
                            latitude_value,
                            longitude_value,
                        ) = geographic

                    crop = frame[top:bottom, left:right].astype(np.float64)
                    pixel_mean = float(np.mean(crop))
                    pixel_rms = float(np.sqrt(np.mean(np.square(crop))))
                    direction = ""
                    if offline is None:
                        record = stable_id_postprocessor.tracks[stable_id]
                        longitudinal_velocity = float(record.velocity[1])
                        if record.stopped_frames >= 5 or abs(longitudinal_velocity) < 0.5:
                            direction = ""
                        elif longitudinal_velocity < 0.0:
                            direction = "u"
                        else:
                            direction = "d"

                    carlist_rows.append(
                        (
                            frames_processed,
                            int(class_id),
                            left,
                            top,
                            box_width,
                            box_height,
                            float(detection_confidence),
                            center_x,
                            center_y,
                            aer_x_value,
                            aer_y_value,
                            latitude_value,
                            longitude_value,
                            box_width * box_height,
                            pixel_mean,
                            pixel_rms,
                            stable_id,
                            direction,
                        )
                    )

            annotated = draw_tracking_frame(
                frame, raw_data, coordinates, stable_ids
            )

            writer.write(annotated)
            frames_processed += 1

            if frames_processed == 1 or frames_processed % 100 == 0:
                elapsed = max(time.monotonic() - started, 1e-9)
                speed = frames_processed / elapsed
                target = min(total_frames, max_frames) if max_frames else total_frames
                print(
                    f"\rTracking {frames_processed}/{target} frames "
                    f"({speed:.2f} fps)",
                    end="",
                    flush=True,
                )
    finally:
        capture.release()
        writer.release()
        print()

    if not completed or frames_processed == 0:
        raise RuntimeError("影片處理未完成或沒有讀到任何 frame")

    if offline is not None:
        if frames_processed != len(offline):
            raise RuntimeError("Tracking and overlay frame counts differ")
        carlist_rows.sort(key=lambda row: (row[0], row[16]))
        interpolated_rows = 0
    else:
        # Duplicate raw tracks can be recognized only after both have accumulated
        # history. Resolve those aliases retroactively, and retain one row per
        # physical vehicle per frame (the higher-confidence observation).
        resolved_rows: dict[tuple[int, int], tuple[object, ...]] = {}
        for row in carlist_rows:
            stable_id = stable_id_postprocessor.resolve_id(int(row[16]))
            resolved = row[:16] + (stable_id,) + row[17:]
            key = (int(resolved[0]), stable_id)
            previous = resolved_rows.get(key)
            if previous is None or float(resolved[6]) > float(previous[6]):
                resolved_rows[key] = resolved
        carlist_rows = sorted(resolved_rows.values(), key=lambda row: (row[0], row[16]))
        carlist_rows, interpolated_rows = interpolate_carlist_gaps(
            carlist_rows,
            max_gap=stable_id_postprocessor.hold_frames,
            registration=registration,
        )
    unique_ids = {int(row[16]) for row in carlist_rows}

    write_postgres_raw_track_samples(
        postgres_dsn,
        run_context,
        carlist_rows,
        fps=fps,
        interpolated_rows=interpolated_rows,
        password=postgres_password,
    )
    os.replace(temporary, output)
    elapsed = time.monotonic() - started
    return {
        "input": str(video),
        "output": str(output),
        "mapping_source": "PostgreSQL core.aerialdata",
        "aerialdata_dataset_id": str(run_context.dataset_id),
        "calibration_id": str(run_context.calibration_id),
        "registration": "none" if registration is None else "enabled",
        "road_pixels": road_pixels,
        "model": model_name,
        "tracker": tracker,
        "device": device,
        "width": width,
        "height": height,
        "inference_size": str(inference_size),
        "fps": fps,
        "frames": frames_processed,
        "frames_with_detections": frames_with_detections,
        "detection_boxes": detection_boxes,
        "confirmed_track_boxes": confirmed_track_boxes,
        "unique_ids": len(unique_ids),
        "carlist_observation_rows": len(carlist_rows),
        "interpolated_rows": interpolated_rows,
        "missing_geographic_points": missing_geographic_points,
        "ignored_boxes": ignored_boxes,
        "elapsed_seconds": elapsed,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="依分析任務的跟蹤模式建立軌跡及影片"
    )
    parser.add_argument(
        "--json",
        type=Path,
        required=True,
        help="本次路段的 JSON 設定檔",
    )
    parser.add_argument(
        "--run-id",
        type=UUID,
        required=True,
        help="接收 raw track samples 的 core.processing_run UUID",
    )
    parser.add_argument(
        "--postgres-dsn",
        default=os.getenv("SSAS_DATABASE_DSN"),
        help="PostgreSQL DSN；預設讀取 SSAS_DATABASE_DSN",
    )
    parser.add_argument(
        "--prompt-postgres-password",
        action="store_true",
        help="從終端安全提示讀取 PostgreSQL 密碼，不放入命令列",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="預設為案例目錄/videos/<casename>-track.mp4",
    )
    parser.add_argument(
        "--video",
        type=Path,
        help="覆寫 ini.json 的固定來源影片路徑；供上傳後的 processing run 使用",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--tracker", default=DEFAULT_TRACKER)
    parser.add_argument(
        "--device",
        default=DEFAULT_DEVICE,
        help="Ultralytics device，例如 0 或 cpu（預設: 0）",
    )
    parser.add_argument("--conf", type=float, default=0.10)
    parser.add_argument("--iou", type=float, default=0.45)
    parser.add_argument("--codec", default="mp4v")
    parser.add_argument(
        "--registration-json",
        type=Path,
        help="相機 registration JSON；預設為案例目錄/camera_registration.json",
    )
    parser.add_argument(
        "--no-registration",
        action="store_true",
        help="停用逐幀座標 registration（僅供相機完全固定的案例）",
    )
    parser.add_argument("--max-frames", type=int)
    parser.add_argument("--force", action="store_true")
    parser.add_argument(
        "--hls-output",
        type=Path,
        help=(
            "HLS index.m3u8；預設為 "
            "/var/lib/nginx/hls/<casename>/<video-stem>/index.m3u8"
        ),
    )
    parser.add_argument(
        "--hls-root",
        type=Path,
        default=DEFAULT_HLS_ROOT,
        help="預設 HLS 根目錄",
    )
    parser.add_argument(
        "--hls-segment-seconds",
        type=float,
        default=10.0,
        metavar="SECONDS",
    )
    parser.add_argument(
        "--no-hls",
        action="store_true",
        help="只產生 MP4，不發布網站用 HLS",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    if not arguments.postgres_dsn:
        print(
            "錯誤: 缺少 PostgreSQL DSN；請設定 SSAS_DATABASE_DSN "
            "或使用 --postgres-dsn",
            file=sys.stderr,
        )
        return 2
    postgres_password = (
        getpass.getpass("PostgreSQL password: ")
        if arguments.prompt_postgres_password
        else None
    )
    try:
        config = load_ini(arguments.json)
    except (FileNotFoundError, OSError, ValueError) as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2

    video = arguments.video.expanduser() if arguments.video is not None else config.video
    output = (
        arguments.output.expanduser()
        if arguments.output is not None
        else default_output_path(config)
    )
    registration_path = (
        arguments.registration_json.expanduser()
        if arguments.registration_json is not None
        else config.case_path / "camera_registration.json"
    )

    print(f"設定檔: {arguments.json.expanduser()}")
    print(f"案例: {config.casename}")
    print("校正來源: PostgreSQL core.calibration_version/core.aerialdata")
    print(f"PostgreSQL processing_run: {arguments.run_id}")

    registration: CameraRegistration | None = None
    if not arguments.no_registration:
        if registration_path.is_file():
            try:
                registration = load_camera_registration(registration_path)
            except (OSError, ValueError) as exc:
                print(f"錯誤: {exc}", file=sys.stderr)
                return 2
            print(
                f"相機 registration: {registration_path}，"
                f"frame {registration.stable_from_frame}+ -> "
                f"frame {registration.reference_frame}"
            )
        elif arguments.registration_json is not None:
            print(f"錯誤: 找不到 registration JSON: {registration_path}", file=sys.stderr)
            return 2
        else:
            print("相機 registration: 無（找不到案例 registration JSON）")

    run_prepared = False
    try:
        run_context = prepare_postgres_tracking_run(
            arguments.postgres_dsn,
            arguments.run_id,
            password=postgres_password,
        )
        run_prepared = True
        print(
            f"PostgreSQL calibration={run_context.calibration_id}，"
            f"dataset={run_context.dataset_id}，"
            f"grid={run_context.grid_meters:.6g} m"
        )
        result = track_video(
            video,
            output,
            postgres_dsn=arguments.postgres_dsn,
            postgres_password=postgres_password,
            run_context=run_context,
            registration=registration,
            image_points=config.image_points,
            model_name=arguments.model,
            tracker=arguments.tracker,
            device=arguments.device,
            confidence=arguments.conf,
            iou=arguments.iou,
            codec=arguments.codec,
            max_frames=arguments.max_frames,
            force=arguments.force,
        )
    except Exception as exc:
        if run_prepared:
            try:
                mark_postgres_tracking_run_failed(
                    arguments.postgres_dsn,
                    arguments.run_id,
                    exc,
                    password=postgres_password,
                )
            except Exception as status_exc:
                print(
                    f"警告: 無法記錄 processing_run 失敗狀態: {status_exc}",
                    file=sys.stderr,
                )
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2

    print(f"輸入: {result['input']}")
    print(f"輸出: {result['output']}")
    print(
        f"模型: {result['model']}，tracker={result['tracker']}，"
        f"device={result['device']}"
    )
    print(
        f"影片: {result['width']}x{result['height']}, "
        f"{result['fps']:.6g} fps, {result['frames']} frames，"
        f"推論尺寸={result['inference_size']}"
    )
    print(
        f"YOLO 框={result['detection_boxes']}，"
        f"確認 ID 框={result['confirmed_track_boxes']}，"
        f"唯一 ID={result['unique_ids']}，"
        f"路外忽略={result['ignored_boxes']}"
    )
    print(
        f"PostgreSQL carlist 寫入={result['carlist_observation_rows']} 筆，"
        f"其中插值={result['interpolated_rows']} 筆，"
        f"無地理座標={result['missing_geographic_points']} 筆"
    )
    hls_result: dict[str, object] | None = None
    if not arguments.no_hls:
        hls_output = (
            arguments.hls_output.expanduser()
            if arguments.hls_output is not None
            else default_hls_playlist(
                config.casename,
                output,
                hls_root=arguments.hls_root.expanduser(),
            )
        )
        try:
            hls_result = publish_hls_video(
                output,
                hls_output,
                segment_seconds=arguments.hls_segment_seconds,
                force=arguments.force,
            )
        except (FileExistsError, FileNotFoundError, OSError, RuntimeError, ValueError) as exc:
            print(
                f"錯誤: tracking MP4 已完成，但 HLS 發布失敗: {exc}",
                file=sys.stderr,
            )
            return 2
        print(
            f"HLS: {hls_result['playlist']}，"
            f"segments={hls_result['segments']}，"
            f"URL={hls_result['url']}"
        )
    try:
        register_postgres_tracking_media(
            arguments.postgres_dsn,
            run_context,
            output,
            result,
            data_root=config.root_path,
            hls_result=hls_result,
            password=postgres_password,
        )
    except (OSError, RuntimeError, psycopg.Error, ValueError) as exc:
        print(f"錯誤: tracking 資料已完成，但媒體登記失敗: {exc}", file=sys.stderr)
        return 2
    print(f"耗時: {result['elapsed_seconds']:.2f} 秒")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
