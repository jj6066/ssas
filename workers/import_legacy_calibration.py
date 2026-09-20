#!/usr/bin/env python3
"""Import an existing JSON/SQLite/aerialmap calibration as the first active version."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import sys
from uuid import UUID, uuid4

from psycopg import connect
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "aerialdata"))

from geocord import RoadTransformation, load_ini  # noqa: E402
from calibration_job import _copy_aerialdata, _sqlite_bounds  # noqa: E402


def _checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def import_legacy(site_id: UUID, json_path: Path) -> dict:
    dsn = os.environ.get("SSAS_DATABASE_DSN", "").strip()
    if not dsn:
        raise RuntimeError("Missing required environment variable: SSAS_DATABASE_DSN")
    config = load_ini(json_path)
    transformation = RoadTransformation.from_control_points(
        config.image_points, config.geographic_points
    )
    calibration = transformation.to_dict()

    with connect(dsn, row_factory=dict_row, autocommit=True) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT site.casename, site.workspace_id, camera.id AS camera_id,
                       camera.active_calibration_id
                FROM core.site site
                JOIN core.camera camera ON camera.site_id = site.id
                WHERE site.id = %s
                """,
                (site_id,),
            )
            site = cursor.fetchone()
            if not site:
                raise RuntimeError("找不到指定 Site 或其主要攝影機")
            cursor.execute(
                "SELECT count(*) AS count FROM core.calibration_version WHERE camera_id = %s",
                (site["camera_id"],),
            )
            if cursor.fetchone()["count"]:
                raise RuntimeError("此攝影機已有 Calibration；為避免重複匯入，操作已停止")
            cursor.execute(
                """
                SELECT config_key, config_value #>> '{}' AS value
                FROM public._systeminfo
                WHERE config_key IN ('root_path', 'trans_directory')
                """
            )
            system_config = {row["config_key"]: row["value"] for row in cursor.fetchall()}

        root_path = Path(system_config.get("root_path") or "/home/eric/data").resolve()
        trans_directory = system_config.get("trans_directory") or "trans"
        source_case_directory = (root_path / trans_directory / config.casename).resolve()
        target_case_directory = (root_path / trans_directory / site["casename"]).resolve()
        if root_path not in source_case_directory.parents or root_path not in target_case_directory.parents:
            raise RuntimeError("來源或目標案例路徑超出 root_path")
        source_database = source_case_directory / f"{config.casename}.db"
        source_image = source_case_directory / "aerialmap.jpg"
        if not source_database.is_file():
            raise FileNotFoundError(f"找不到舊 aerialdata SQLite: {source_database}")
        if not source_image.is_file():
            raise FileNotFoundError(f"找不到舊 aerialmap.jpg: {source_image}")

        calibration_id = uuid4()
        dataset_id = uuid4()
        artifact_id = uuid4()
        output_directory = target_case_directory / "calibration" / str(calibration_id)
        output_directory.mkdir(parents=True, exist_ok=False)
        final_image = output_directory / "aerialmap.jpg"
        temporary_image = output_directory / ".aerialmap.jpg.partial"
        try:
            shutil.copy2(source_image, temporary_image)
            os.replace(temporary_image, final_image)
            image_checksum = _checksum(final_image)
            mapping_checksum = _checksum(source_database)
            bounds = _sqlite_bounds(source_database)
            lt, rt, rb, lb = config.image_points
            lte, rte, rbe, lbe = config.geographic_points
            image_points = {
                "lt": {"x": int(lt[0]), "y": int(lt[1])},
                "rt": {"x": int(rt[0]), "y": int(rt[1])},
                "lb": {"x": int(lb[0]), "y": int(lb[1])},
                "rb": {"x": int(rb[0]), "y": int(rb[1])},
            }
            geographic_points = {
                "lte": {"latitude": lte[0], "longitude": lte[1]},
                "rte": {"latitude": rte[0], "longitude": rte[1]},
                "lbe": {"latitude": lbe[0], "longitude": lbe[1]},
                "rbe": {"latitude": rbe[0], "longitude": rbe[1]},
            }
            relative_path = str(final_image.relative_to(root_path))

            with connection.transaction(), connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO core.calibration_version (
                        id, camera_id, version, status,
                        image_control_points, geographic_control_points,
                        lt_image_x, lt_image_y, rt_image_x, rt_image_y,
                        lb_image_x, lb_image_y, rb_image_x, rb_image_y,
                        lte_latitude, lte_longitude, rte_latitude, rte_longitude,
                        lbe_latitude, lbe_longitude, rbe_latitude, rbe_longitude,
                        homography_matrix, aerial_grid_width, aerial_grid_height,
                        grid_meters, warnings, validated_at
                    ) VALUES (
                        %s, %s, 1, 'validating', %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, '[]'::jsonb, now()
                    )
                    """,
                    (
                        calibration_id, site["camera_id"], Jsonb(image_points), Jsonb(geographic_points),
                        int(lt[0]), int(lt[1]), int(rt[0]), int(rt[1]),
                        int(lb[0]), int(lb[1]), int(rb[0]), int(rb[1]),
                        lte[0], lte[1], rte[0], rte[1], lbe[0], lbe[1], rbe[0], rbe[1],
                        Jsonb(calibration["homography_image_to_ground"]),
                        transformation.aerial_width, transformation.aerial_height,
                        transformation.grid_centimeters / 100.0,
                    ),
                )
                cursor.execute(
                    """
                    INSERT INTO core.aerialdata_dataset (
                        id, calibration_id, status, row_count,
                        image_x_min, image_x_max, image_y_min, image_y_max,
                        aerial_x_min, aerial_x_max, aerial_y_min, aerial_y_max,
                        latitude_min, latitude_max, longitude_min, longitude_max,
                        checksum_sha256, metadata
                    ) VALUES (
                        %s, %s, 'importing', 0,
                        %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s
                    )
                    """,
                    (
                        dataset_id, calibration_id,
                        bounds["image_x_min"], bounds["image_x_max"],
                        bounds["image_y_min"], bounds["image_y_max"],
                        bounds["aerial_x_min"], bounds["aerial_x_max"],
                        bounds["aerial_y_min"], bounds["aerial_y_max"],
                        bounds["latitude_min"], bounds["latitude_max"],
                        bounds["longitude_min"], bounds["longitude_max"],
                        mapping_checksum,
                        Jsonb({
                            "generator": "legacy_import",
                            "source_casename": config.casename,
                            "source_database": str(source_database.name),
                        }),
                    ),
                )
                _copy_aerialdata(cursor, dataset_id, source_database)
                cursor.execute(
                    """
                    UPDATE core.aerialdata_dataset
                    SET status = 'ready', row_count = %s, imported_at = now(), updated_at = now()
                    WHERE id = %s
                    """,
                    (bounds["row_count"], dataset_id),
                )
                cursor.execute(
                    """
                    INSERT INTO storage.artifact (
                        id, site_id, calibration_id, artifact_type, stage,
                        storage_backend, relative_path, checksum_sha256, size_bytes,
                        mime_type, access_level, retention_class, metadata
                    ) VALUES (
                        %s, %s, %s, 'calibration_aerialmap', 'legacy_import',
                        'local', %s, %s, %s, 'image/jpeg', 'workspace', 'derived', %s
                    )
                    """,
                    (
                        artifact_id, site_id, calibration_id, relative_path,
                        image_checksum, final_image.stat().st_size,
                        Jsonb({"original_filename": "aerialmap.jpg", "legacy_import": True,
                               "source_casename": config.casename,
                               "calibration_version": 1,
                               "width": transformation.aerial_width,
                               "height": transformation.aerial_height}),
                    ),
                )
                cursor.execute(
                    "UPDATE core.calibration_version SET status = 'active' WHERE id = %s",
                    (calibration_id,),
                )
                cursor.execute(
                    "UPDATE core.camera SET active_calibration_id = %s, updated_at = now() WHERE id = %s",
                    (calibration_id, site["camera_id"]),
                )
                cursor.execute(
                    """
                    INSERT INTO audit.audit_event (
                        workspace_id, actor_type, action, object_type, object_id, after_summary
                    ) VALUES (%s, 'migration', 'calibration.legacy_imported',
                              'calibration', %s, %s)
                    """,
                    (site["workspace_id"], str(calibration_id),
                     Jsonb({"version": 1, "artifact_id": str(artifact_id),
                            "row_count": bounds["row_count"]})),
                )
        except Exception:
            shutil.rmtree(output_directory, ignore_errors=True)
            raise

    return {
        "site_id": str(site_id), "calibration_id": str(calibration_id),
        "version": 1, "status": "active", "artifact_id": str(artifact_id),
        "row_count": bounds["row_count"], "source_casename": config.casename,
        "target_casename": site["casename"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="將舊 JSON/SQLite/aerialmap 匯入 PostgreSQL v1")
    parser.add_argument("--site-id", type=UUID, required=True)
    parser.add_argument("--json", type=Path, required=True)
    arguments = parser.parse_args()
    result = import_legacy(arguments.site_id, arguments.json)
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
