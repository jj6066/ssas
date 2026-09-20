#!/usr/bin/env python3
"""Durably process Project Calibration conversion jobs."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import sqlite3
import sys
import tempfile
from threading import Event, Thread
import time
from typing import Any, Sequence
from uuid import UUID, uuid4

from psycopg import connect
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "backend"))
sys.path.insert(0, str(PROJECT_ROOT / "aerialdata"))

from geocord import (  # noqa: E402
    RoadTransformation,
    draw_aerialmap,
    probe_video,
    rebuild_mapping_table,
)
from ssas_api.analysis_jobs import (  # noqa: E402
    AnalysisNotReadyError,
    enqueue_project_reanalysis,
)


LEASE_SECONDS = 120
HEARTBEAT_SECONDS = 20


def _dsn() -> str:
    value = (
        os.environ.get("SSAS_WORKER_DATABASE_DSN", "").strip()
        or os.environ.get("SSAS_DATABASE_DSN", "").strip()
    )
    if not value:
        raise RuntimeError(
            "Missing required environment variable: SSAS_WORKER_DATABASE_DSN or SSAS_DATABASE_DSN"
        )
    return value


def _worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def _claim_job(
    connection,
    requested_job_id: UUID | None,
    worker_id: str | None = None,
) -> dict | None:
    worker_id = worker_id or _worker_id()
    identifier_clause = "AND id=%s" if requested_job_id else ""
    parameters: tuple[Any, ...] = (
        (requested_job_id, worker_id, LEASE_SECONDS)
        if requested_job_id
        else (worker_id, LEASE_SECONDS)
    )
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(
            f"""
            WITH candidate AS (
                SELECT id,status AS previous_status
                FROM core.calibration_job
                WHERE (
                    status='queued'
                    OR (
                        status='processing'
                        AND (lease_expires_at IS NULL OR lease_expires_at<now())
                    )
                )
                  AND attempt<max_attempts
                  {identifier_clause}
                ORDER BY queued_at
                FOR UPDATE SKIP LOCKED
                LIMIT 1
            ), claimed AS (
                UPDATE core.calibration_job AS job
                SET status='processing',attempt=job.attempt+1,worker_id=%s,
                    started_at=COALESCE(job.started_at,now()),heartbeat_at=now(),
                    lease_expires_at=now()+(%s * interval '1 second'),
                    error_summary=NULL,updated_at=now()
                FROM candidate
                WHERE job.id=candidate.id
                RETURNING job.*,candidate.previous_status
            )
            SELECT * FROM claimed
            """,
            parameters,
        )
        claimed = cursor.fetchone()
        return dict(claimed) if claimed else None


def _heartbeat(job_id: UUID, worker_id: str) -> None:
    with connect(_dsn(), row_factory=dict_row) as connection:
        with connection.transaction(), connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE core.calibration_job
                SET heartbeat_at=now(),
                    lease_expires_at=now()+(%s * interval '1 second'),
                    updated_at=now()
                WHERE id=%s AND worker_id=%s AND status='processing'
                """,
                (LEASE_SECONDS, job_id, worker_id),
            )


def _heartbeat_loop(stop: Event, job_id: UUID, worker_id: str) -> None:
    while not stop.wait(HEARTBEAT_SECONDS):
        try:
            _heartbeat(job_id, worker_id)
        except Exception as error:  # the lease expiry still allows safe recovery
            print(
                f"calibration heartbeat failed for {job_id}: {type(error).__name__}: {error}",
                file=sys.stderr,
                flush=True,
            )


def _load_job_input(connection, job: dict) -> dict:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT site.casename,site.workspace_id,calibration.version,
                   calibration.etag AS current_etag,
                   calibration.lt_image_x,calibration.lt_image_y,
                   calibration.rt_image_x,calibration.rt_image_y,
                   calibration.lb_image_x,calibration.lb_image_y,
                   calibration.rb_image_x,calibration.rb_image_y,
                   calibration.lte_latitude,calibration.lte_longitude,
                   calibration.rte_latitude,calibration.rte_longitude,
                   calibration.lbe_latitude,calibration.lbe_longitude,
                   calibration.rbe_latitude,calibration.rbe_longitude,
                   artifact.relative_path AS video_relative_path,
                   artifact.artifact_type AS video_artifact_type
            FROM core.calibration_job AS job
            JOIN core.site AS site ON site.id=job.site_id
            JOIN core.calibration_version AS calibration
              ON calibration.id=job.calibration_id
            JOIN storage.artifact AS artifact
              ON artifact.id=job.reference_video_artifact_id
            WHERE job.id=%s AND artifact.available
              AND artifact.artifact_type IN (
                  'project_source_video','calibration_reference_video'
              )
            """,
            (job["id"],),
        )
        values = cursor.fetchone()
        if not values:
            raise RuntimeError("Calibration 工作的 Project、版本或來源影片不存在")
        cursor.execute(
            """
            SELECT config_key,config_value #>> '{}' AS value
            FROM public._systeminfo
            WHERE config_key IN ('root_path','trans_directory')
            """
        )
        system_config = {row["config_key"]: row["value"] for row in cursor.fetchall()}

    result = {**values, **system_config}
    if job.get("project_id"):
        snapshot = job.get("input_snapshot")
        if not isinstance(snapshot, dict):
            raise RuntimeError("Project Calibration 工作缺少不可變輸入快照")
        if job.get("base_etag") != values["current_etag"]:
            raise RuntimeError("Calibration ETag 已變更；拒絕發布過期工作")
        result.update(snapshot)
    return result


def _safe_storage_path(root_path: Path, relative_path: str) -> Path:
    path = (root_path / relative_path).resolve()
    if root_path != path and root_path not in path.parents:
        raise RuntimeError("Artifact 儲存路徑超出 root_path")
    return path


def _transformation_from_values(values: dict) -> RoadTransformation:
    """Build the road transform in LT, RT, RB, LB clockwise order."""
    image_points = tuple(
        (float(values[f"{corner}_image_x"]), float(values[f"{corner}_image_y"]))
        for corner in ("lt", "rt", "rb", "lb")
    )
    geographic_points = tuple(
        (
            float(values[f"{corner}_latitude"]),
            float(values[f"{corner}_longitude"]),
        )
        for corner in ("lte", "rte", "rbe", "lbe")
    )
    return RoadTransformation.from_control_points(image_points, geographic_points)


def _sqlite_bounds(database: Path) -> dict:
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            """
            SELECT count(*),min(x),max(x),min(y),max(y),
                   min(image_x),max(image_x),min(image_y),max(image_y),
                   min(lat),max(lat),min(lon),max(lon)
            FROM aerialdata
            """
        ).fetchone()
    return {
        "row_count": row[0],
        "aerial_x_min": row[1],
        "aerial_x_max": row[2],
        "aerial_y_min": row[3],
        "aerial_y_max": row[4],
        "image_x_min": row[5],
        "image_x_max": row[6],
        "image_y_min": row[7],
        "image_y_max": row[8],
        "latitude_min": row[9],
        "latitude_max": row[10],
        "longitude_min": row[11],
        "longitude_max": row[12],
    }


def _copy_aerialdata(cursor, dataset_id: UUID, database: Path) -> None:
    with sqlite3.connect(database) as source:
        source_cursor = source.execute(
            "SELECT x,y,lat,lon,image_x,image_y FROM aerialdata ORDER BY image_y,image_x"
        )
        with cursor.copy(
            """
            COPY core.aerialdata
                (dataset_id,x,y,latitude,longitude,image_x,image_y)
            FROM STDIN
            """
        ) as copy:
            while rows := source_cursor.fetchmany(20_000):
                for row in rows:
                    copy.write_row((dataset_id, *row))


def _point_update_parameters(values: dict) -> tuple[Any, ...]:
    return (
        Jsonb(values["image_control_points"]),
        Jsonb(values["geographic_control_points"]),
        *(
            values[key]
            for key in (
                "lt_image_x",
                "lt_image_y",
                "rt_image_x",
                "rt_image_y",
                "lb_image_x",
                "lb_image_y",
                "rb_image_x",
                "rb_image_y",
                "lte_latitude",
                "lte_longitude",
                "rte_latitude",
                "rte_longitude",
                "lbe_latitude",
                "lbe_longitude",
                "rbe_latitude",
                "rbe_longitude",
            )
        ),
    )


def _publish_result(
    connection,
    job: dict,
    values: dict,
    transformation: RoadTransformation,
    mapping_database: Path,
    generated_image: Path,
    staged_image: Path,
) -> dict[str, Any]:
    calibration = transformation.to_dict()
    bounds = _sqlite_bounds(mapping_database)
    image_bytes = generated_image.read_bytes()
    image_checksum = hashlib.sha256(image_bytes).hexdigest()
    mapping_checksum = hashlib.sha256(mapping_database.read_bytes()).hexdigest()
    staged_image.parent.mkdir(parents=True, exist_ok=True)
    os.replace(generated_image, staged_image)
    relative_path = str(staged_image.relative_to(Path(values["root_path"]).resolve()))
    old_image: Path | None = None
    artifact_id: UUID | None = None
    analysis = None
    target_etag = uuid4() if job.get("project_id") else None

    try:
        with connection.transaction(), connection.cursor() as cursor:
            current_job = cursor.execute(
                """
                SELECT status,worker_id
                FROM core.calibration_job
                WHERE id=%s
                FOR UPDATE
                """,
                (job["id"],),
            ).fetchone()
            if not current_job or current_job["status"] != "processing":
                raise RuntimeError("Calibration Worker 已失去工作 lease")
            if current_job["worker_id"] != job["worker_id"]:
                raise RuntimeError("Calibration Worker 已被另一個執行個體取代")

            current_calibration = cursor.execute(
                """
                SELECT etag,project_id
                FROM core.calibration_version
                WHERE id=%s
                FOR UPDATE
                """,
                (job["calibration_id"],),
            ).fetchone()
            if not current_calibration:
                raise RuntimeError("Calibration v1 不存在")
            if job.get("project_id") and current_calibration["etag"] != job.get("base_etag"):
                raise RuntimeError("Calibration ETag 已變更；拒絕發布過期工作")

            dataset = cursor.execute(
                """
                SELECT id
                FROM core.aerialdata_dataset
                WHERE calibration_id=%s
                FOR UPDATE
                """,
                (job["calibration_id"],),
            ).fetchone()
            if dataset:
                dataset_id = dataset["id"]
                cursor.execute("DELETE FROM core.aerialdata WHERE dataset_id=%s", (dataset_id,))
                cursor.execute(
                    """
                    UPDATE core.aerialdata_dataset
                    SET status='importing',row_count=0,
                        image_x_min=%s,image_x_max=%s,image_y_min=%s,image_y_max=%s,
                        aerial_x_min=%s,aerial_x_max=%s,aerial_y_min=%s,aerial_y_max=%s,
                        latitude_min=%s,latitude_max=%s,
                        longitude_min=%s,longitude_max=%s,
                        checksum_sha256=%s,source_artifact_id=%s,
                        metadata=%s,imported_at=NULL,updated_at=now()
                    WHERE id=%s
                    """,
                    (
                        bounds["image_x_min"],
                        bounds["image_x_max"],
                        bounds["image_y_min"],
                        bounds["image_y_max"],
                        bounds["aerial_x_min"],
                        bounds["aerial_x_max"],
                        bounds["aerial_y_min"],
                        bounds["aerial_y_max"],
                        bounds["latitude_min"],
                        bounds["latitude_max"],
                        bounds["longitude_min"],
                        bounds["longitude_max"],
                        mapping_checksum,
                        job["reference_video_artifact_id"],
                        Jsonb({"generator": "geocord", "schema_version": 1}),
                        dataset_id,
                    ),
                )
            else:
                dataset_id = uuid4()
                cursor.execute(
                    """
                    INSERT INTO core.aerialdata_dataset (
                        id,calibration_id,status,row_count,
                        image_x_min,image_x_max,image_y_min,image_y_max,
                        aerial_x_min,aerial_x_max,aerial_y_min,aerial_y_max,
                        latitude_min,latitude_max,longitude_min,longitude_max,
                        checksum_sha256,source_artifact_id,metadata,imported_at
                    ) VALUES (
                        %s,%s,'importing',0,%s,%s,%s,%s,%s,%s,%s,%s,
                        %s,%s,%s,%s,%s,%s,%s,NULL
                    )
                    """,
                    (
                        dataset_id,
                        job["calibration_id"],
                        bounds["image_x_min"],
                        bounds["image_x_max"],
                        bounds["image_y_min"],
                        bounds["image_y_max"],
                        bounds["aerial_x_min"],
                        bounds["aerial_x_max"],
                        bounds["aerial_y_min"],
                        bounds["aerial_y_max"],
                        bounds["latitude_min"],
                        bounds["latitude_max"],
                        bounds["longitude_min"],
                        bounds["longitude_max"],
                        mapping_checksum,
                        job["reference_video_artifact_id"],
                        Jsonb({"generator": "geocord", "schema_version": 1}),
                    ),
                )
            _copy_aerialdata(cursor, dataset_id, mapping_database)
            cursor.execute(
                """
                UPDATE core.aerialdata_dataset
                SET status='ready',row_count=%s,imported_at=now(),updated_at=now()
                WHERE id=%s
                """,
                (bounds["row_count"], dataset_id),
            )

            artifact = cursor.execute(
                """
                SELECT id,relative_path
                FROM storage.artifact
                WHERE calibration_id=%s
                  AND artifact_type='calibration_aerialmap' AND available
                ORDER BY created_at DESC,id DESC
                LIMIT 1
                FOR UPDATE
                """,
                (job["calibration_id"],),
            ).fetchone()
            artifact_metadata = Jsonb(
                {
                    "original_filename": staged_image.name,
                    "source_artifact_id": str(job["reference_video_artifact_id"]),
                    "calibration_version": 1,
                    "calibration_etag": str(target_etag or job.get("base_etag") or "legacy"),
                    "width": transformation.aerial_width,
                    "height": transformation.aerial_height,
                }
            )
            if artifact:
                artifact_id = artifact["id"]
                if artifact.get("relative_path"):
                    old_image = _safe_storage_path(
                        Path(values["root_path"]).resolve(),artifact["relative_path"]
                    )
                cursor.execute(
                    """
                    UPDATE storage.artifact
                    SET project_id=%s,relative_path=%s,storage_key=NULL,
                        checksum_sha256=%s,size_bytes=%s,mime_type='image/jpeg',
                        version=1,available=true,metadata=%s,updated_at=now()
                    WHERE id=%s
                    """,
                    (
                        job.get("project_id"),
                        relative_path,
                        image_checksum,
                        len(image_bytes),
                        artifact_metadata,
                        artifact_id,
                    ),
                )
            else:
                artifact_id = uuid4()
                cursor.execute(
                    """
                    INSERT INTO storage.artifact (
                        id,site_id,project_id,calibration_id,artifact_type,stage,
                        storage_backend,relative_path,checksum_sha256,size_bytes,
                        mime_type,version,access_level,retention_class,metadata,created_by
                    ) VALUES (
                        %s,%s,%s,%s,'calibration_aerialmap','geocord','local',
                        %s,%s,%s,'image/jpeg',1,'workspace','derived',%s,%s
                    )
                    """,
                    (
                        artifact_id,
                        job["site_id"],
                        job.get("project_id"),
                        job["calibration_id"],
                        relative_path,
                        image_checksum,
                        len(image_bytes),
                        artifact_metadata,
                        job["created_by"],
                    ),
                )

            if job.get("project_id"):
                cursor.execute(
                    """
                    UPDATE core.calibration_version
                    SET status='active',image_control_points=%s,
                        geographic_control_points=%s,
                        lt_image_x=%s,lt_image_y=%s,rt_image_x=%s,rt_image_y=%s,
                        lb_image_x=%s,lb_image_y=%s,rb_image_x=%s,rb_image_y=%s,
                        lte_latitude=%s,lte_longitude=%s,
                        rte_latitude=%s,rte_longitude=%s,
                        lbe_latitude=%s,lbe_longitude=%s,
                        rbe_latitude=%s,rbe_longitude=%s,
                        homography_matrix=%s,aerial_grid_width=%s,
                        aerial_grid_height=%s,grid_meters=%s,warnings='[]'::jsonb,
                        validated_at=now(),etag=%s,updated_at=now(),
                        version=1,supersedes_id=NULL
                    WHERE id=%s AND project_id=%s AND etag=%s
                    RETURNING etag
                    """,
                    (
                        *_point_update_parameters(values),
                        Jsonb(calibration["homography_image_to_ground"]),
                        transformation.aerial_width,
                        transformation.aerial_height,
                        transformation.grid_centimeters / 100.0,
                        target_etag,
                        job["calibration_id"],
                        job["project_id"],
                        job["base_etag"],
                    ),
                )
                updated = cursor.fetchone()
                if not updated:
                    raise RuntimeError("Calibration ETag 已變更；發布已回滾")
                published_etag = updated["etag"]
            else:
                cursor.execute(
                    """
                    UPDATE core.calibration_version
                    SET status='active',homography_matrix=%s,
                        aerial_grid_width=%s,aerial_grid_height=%s,grid_meters=%s,
                        warnings='[]'::jsonb,validated_at=now(),updated_at=now()
                    WHERE id=%s
                    RETURNING etag
                    """,
                    (
                        Jsonb(calibration["homography_image_to_ground"]),
                        transformation.aerial_width,
                        transformation.aerial_height,
                        transformation.grid_centimeters / 100.0,
                        job["calibration_id"],
                    ),
                )
                published_etag = cursor.fetchone()["etag"]
                cursor.execute(
                    """
                    UPDATE core.camera
                    SET active_calibration_id=%s,updated_at=now()
                    WHERE id=%s
                    """,
                    (job["calibration_id"], job["camera_id"]),
                )

            cursor.execute(
                """
                INSERT INTO core.road_geometry (
                    calibration_id,site_id,direction_definition,source,metadata
                ) VALUES (
                    %s,%s,'lb_rb_to_lt_rt_is_up','calibration_stage',
                    '{"recognition_status":"needs_lane_recognition"}'::jsonb
                )
                ON CONFLICT (calibration_id) DO UPDATE
                SET site_id=excluded.site_id,updated_at=now()
                """,
                (job["calibration_id"], job["site_id"]),
            )

            if job.get("project_id"):
                analysis_snapshot = {
                    "image_control_points": values["image_control_points"],
                    "geographic_control_points": values["geographic_control_points"],
                    "homography_image_to_ground": calibration[
                        "homography_image_to_ground"
                    ],
                    "aerial_grid_width": transformation.aerial_width,
                    "aerial_grid_height": transformation.aerial_height,
                    "grid_meters": transformation.grid_centimeters / 100.0,
                }
                analysis = enqueue_project_reanalysis(
                    cursor,
                    project_id=job["project_id"],
                    created_by=job["created_by"],
                    calibration_etag=published_etag,
                    calibration_snapshot=analysis_snapshot,
                )

            cursor.execute(
                """
                UPDATE core.calibration_job
                SET status='completed',output_artifact_id=%s,
                    analysis_job_id=%s,run_id=%s,
                    finished_at=now(),lease_expires_at=NULL,heartbeat_at=now(),
                    updated_at=now(),error_summary=NULL
                WHERE id=%s AND worker_id=%s AND status='processing'
                """,
                (
                    artifact_id,
                    analysis.job_id if analysis else None,
                    analysis.run_id if analysis else None,
                    job["id"],
                    job["worker_id"],
                ),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("Calibration Worker 已失去工作 lease")
            cursor.execute(
                """
                INSERT INTO audit.audit_event (
                    workspace_id,actor_user_id,actor_type,action,
                    object_type,object_id,after_summary
                ) VALUES (%s,%s,'worker','calibration.activated',
                          'calibration',%s,%s)
                """,
                (
                    values["workspace_id"],
                    job["created_by"],
                    str(job["calibration_id"]),
                    Jsonb(
                        {
                            "project_id": (
                                str(job["project_id"]) if job.get("project_id") else None
                            ),
                            "job_id": str(job["id"]),
                            "version": 1,
                            "etag": str(published_etag),
                            "artifact_id": str(artifact_id),
                            "row_count": bounds["row_count"],
                            "analysis_job_id": (
                                str(analysis.job_id) if analysis else None
                            ),
                        }
                    ),
                ),
            )
    except Exception:
        staged_image.unlink(missing_ok=True)
        raise

    if old_image and old_image != staged_image:
        old_relative_path = str(old_image.relative_to(Path(values["root_path"]).resolve()))
        still_referenced = connection.execute(
            """
            SELECT EXISTS (
                SELECT 1 FROM storage.artifact
                WHERE relative_path=%s AND available
            ) AS value
            """,
            (old_relative_path,),
        ).fetchone()["value"]
        if not still_referenced:
            old_image.unlink(missing_ok=True)
    return {
        "artifact_id": artifact_id,
        "etag": published_etag,
        "analysis_job_id": analysis.job_id if analysis else None,
        "run_id": analysis.run_id if analysis else None,
    }


def _fail_job(connection, job: dict, error: Exception) -> None:
    message = f"{type(error).__name__}: {error}"[:4000]
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE core.calibration_job
            SET status='failed',error_summary=%s,finished_at=now(),
                lease_expires_at=NULL,heartbeat_at=now(),updated_at=now()
            WHERE id=%s AND worker_id=%s AND status='processing'
            """,
            (message, job["id"], job.get("worker_id")),
        )
        if job.get("project_id"):
            return
        previous = job.get("previous_calibration")
        if job.get("operation") == "replace" and previous:
            cursor.execute(
                """
                UPDATE core.calibration_version SET
                    status='active',warnings=%s,
                    image_control_points=%s,geographic_control_points=%s,
                    lt_image_x=%s,lt_image_y=%s,rt_image_x=%s,rt_image_y=%s,
                    lb_image_x=%s,lb_image_y=%s,rb_image_x=%s,rb_image_y=%s,
                    lte_latitude=%s,lte_longitude=%s,
                    rte_latitude=%s,rte_longitude=%s,
                    lbe_latitude=%s,lbe_longitude=%s,
                    rbe_latitude=%s,rbe_longitude=%s
                WHERE id=%s
                """,
                (
                    Jsonb([message]),
                    Jsonb(previous["image_control_points"]),
                    Jsonb(previous["geographic_control_points"]),
                    *(
                        previous[key]
                        for key in (
                            "lt_image_x",
                            "lt_image_y",
                            "rt_image_x",
                            "rt_image_y",
                            "lb_image_x",
                            "lb_image_y",
                            "rb_image_x",
                            "rb_image_y",
                            "lte_latitude",
                            "lte_longitude",
                            "rte_latitude",
                            "rte_longitude",
                            "lbe_latitude",
                            "lbe_longitude",
                            "rbe_latitude",
                            "rbe_longitude",
                        )
                    ),
                    job["calibration_id"],
                ),
            )
        else:
            cursor.execute(
                """
                UPDATE core.calibration_version
                SET status='rejected',warnings=%s
                WHERE id=%s
                """,
                (Jsonb([message]), job["calibration_id"]),
            )


def run_one(
    requested_job_id: UUID | None = None,
    *,
    worker_id: str | None = None,
) -> dict | None:
    worker_id = worker_id or _worker_id()
    with connect(_dsn(), row_factory=dict_row, autocommit=True) as connection:
        job = _claim_job(connection, requested_job_id, worker_id)
        if not job:
            return None
        work_directory: Path | None = None
        heartbeat_stop = Event()
        heartbeat_thread = Thread(
            target=_heartbeat_loop,
            args=(heartbeat_stop, job["id"], worker_id),
            daemon=True,
        )
        heartbeat_thread.start()
        try:
            values = _load_job_input(connection, job)
            root_path = Path(values.get("root_path") or "/home/eric/data").resolve()
            trans_directory = values.get("trans_directory") or "trans"
            video_path = _safe_storage_path(root_path, values["video_relative_path"])
            if not video_path.is_file():
                raise FileNotFoundError(f"找不到來源影片: {video_path}")
            transformation = _transformation_from_values(values)
            metadata = probe_video(video_path)
            if metadata is None:
                raise RuntimeError("校正工作需要 OpenCV 才能讀取來源影片")
            output_directory = _safe_storage_path(
                root_path,
                str(
                    Path(trans_directory)
                    / values["casename"]
                    / "calibration"
                    / str(job["calibration_id"])
                ),
            )
            output_directory.mkdir(parents=True, exist_ok=True)
            work_directory = Path(tempfile.mkdtemp(prefix=".geocord-", dir=output_directory))
            mapping_database = work_directory / "mapping.db"
            generated_image = work_directory / "aerialmap.jpg"
            rebuild_mapping_table(
                transformation,
                mapping_database,
                image_width=int(metadata["width"]),
                image_height=int(metadata["height"]),
            )
            draw_aerialmap(transformation, mapping_database, video_path, generated_image)
            staged_image = output_directory / f"aerialmap-{job['id']}.jpg"
            published = _publish_result(
                connection,
                job,
                values,
                transformation,
                mapping_database,
                generated_image,
                staged_image,
            )
            return {
                "job_id": str(job["id"]),
                "project_id": str(job["project_id"]) if job.get("project_id") else None,
                "calibration_id": str(job["calibration_id"]),
                "artifact_id": str(published["artifact_id"]),
                "etag": str(published["etag"]),
                "analysis_job_id": (
                    str(published["analysis_job_id"])
                    if published["analysis_job_id"]
                    else None
                ),
                "run_id": str(published["run_id"]) if published["run_id"] else None,
                "status": "completed",
            }
        except Exception as error:
            _fail_job(connection, job, error)
            raise
        finally:
            heartbeat_stop.set()
            heartbeat_thread.join(timeout=2)
            if work_directory is not None:
                shutil.rmtree(work_directory, ignore_errors=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job-id", type=UUID)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--poll-seconds", type=float, default=2.0)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    if arguments.poll_seconds <= 0 or arguments.poll_seconds > 60:
        print("--poll-seconds 必須介於 0 與 60 秒", file=sys.stderr)
        return 2
    worker_id = _worker_id()
    stop = False

    def request_stop(_signum: int, _frame: Any) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    while not stop:
        try:
            result = run_one(arguments.job_id, worker_id=worker_id)
        except Exception as error:
            print(
                f"calibration job failed: {type(error).__name__}: {error}",
                file=sys.stderr,
                flush=True,
            )
            if arguments.once or arguments.job_id:
                return 1
            continue
        if result is None:
            if arguments.once or arguments.job_id:
                return 0
            time.sleep(arguments.poll_seconds)
            continue
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if arguments.once or arguments.job_id:
            return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
