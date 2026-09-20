#!/usr/bin/env python3
"""Create a calibration and aerial lookup dataset directly in PostgreSQL."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
from typing import Sequence
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from geocord import RoadTransformation, load_ini


def connect(dsn: str, password: str | None):
    return psycopg.connect(dsn, **({"password": password} if password else {}))


def create_calibration(
    dsn: str,
    password: str | None,
    *,
    site_id: UUID,
    config_path: Path,
) -> dict[str, object]:
    config = load_ini(config_path)
    transformation = RoadTransformation.from_control_points(
        config.image_points, config.geographic_points
    )
    lt, rt, rb, lb = config.image_points
    lte, rte, rbe, lbe = config.geographic_points
    image_points = {
        "lt": {"x": int(lt[0]), "y": int(lt[1])},
        "rt": {"x": int(rt[0]), "y": int(rt[1])},
        "rb": {"x": int(rb[0]), "y": int(rb[1])},
        "lb": {"x": int(lb[0]), "y": int(lb[1])},
    }
    geographic_points = {
        "lte": {"latitude": lte[0], "longitude": lte[1]},
        "rte": {"latitude": rte[0], "longitude": rte[1]},
        "rbe": {"latitude": rbe[0], "longitude": rbe[1]},
        "lbe": {"latitude": lbe[0], "longitude": lbe[1]},
    }

    with connect(dsn, password) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT camera.id,site.workspace_id,
                       camera.resolution_width,camera.resolution_height
                FROM core.site AS site
                JOIN core.camera AS camera ON camera.site_id=site.id
                WHERE site.id=%s
                FOR UPDATE OF camera
                """,
                (site_id,),
            )
            row = cursor.fetchone()
            if row is None:
                raise ValueError(f"site 沒有 camera: {site_id}")
            camera_id, workspace_id, image_width, image_height = row
            if not image_width or not image_height:
                raise ValueError("camera 缺少 resolution_width/resolution_height")
            cursor.execute(
                "SELECT COALESCE(max(version),0)+1 FROM core.calibration_version WHERE camera_id=%s",
                (camera_id,),
            )
            version = int(cursor.fetchone()[0])
            if int(version) != 4:
                raise ValueError(f"預期建立 v4，但下一版本是 v{version}")
            cursor.execute(
                """
                INSERT INTO core.calibration_version (
                    camera_id,version,status,image_control_points,
                    geographic_control_points,
                    lt_image_x,lt_image_y,lb_image_x,lb_image_y,
                    rt_image_x,rt_image_y,rb_image_x,rb_image_y,
                    lte_latitude,lte_longitude,lbe_latitude,lbe_longitude,
                    rte_latitude,rte_longitude,rbe_latitude,rbe_longitude,
                    homography_matrix,aerial_grid_width,aerial_grid_height,
                    grid_meters,warnings,validated_at
                ) VALUES (
                    %s,%s,'draft',%s,%s,
                    %s,%s,%s,%s,%s,%s,%s,%s,
                    %s,%s,%s,%s,%s,%s,%s,%s,
                    %s,%s,%s,%s,%s,now()
                ) RETURNING id
                """,
                (
                    camera_id,
                    version,
                    Jsonb(image_points),
                    Jsonb(geographic_points),
                    int(lt[0]), int(lt[1]), int(lb[0]), int(lb[1]),
                    int(rt[0]), int(rt[1]), int(rb[0]), int(rb[1]),
                    lte[0], lte[1], lbe[0], lbe[1],
                    rte[0], rte[1], rbe[0], rbe[1],
                    Jsonb(transformation.homography),
                    transformation.aerial_width,
                    transformation.aerial_height,
                    transformation.grid_centimeters / 100.0,
                    Jsonb([]),
                ),
            )
            calibration_id = cursor.fetchone()[0]
            cursor.execute(
                """
                INSERT INTO core.aerialdata_dataset
                    (calibration_id,status,metadata)
                VALUES (%s,'importing',%s) RETURNING id
                """,
                (
                    calibration_id,
                    Jsonb(
                        {
                            "generator": "postgres_calibration.py",
                            "schema_version": 2,
                            "coordinate_source": "calibration control points",
                            "database": "PostgreSQL",
                        }
                    ),
                ),
            )
            dataset_id = cursor.fetchone()[0]

            digest = hashlib.sha256()
            count = 0
            image_x_min = image_y_min = aerial_x_min = aerial_y_min = None
            image_x_max = image_y_max = aerial_x_max = aerial_y_max = None
            latitude_min = longitude_min = float("inf")
            latitude_max = longitude_max = float("-inf")
            with cursor.copy(
                """
                COPY core.aerialdata
                    (dataset_id,x,y,latitude,longitude,image_x,image_y)
                FROM STDIN
                """
            ) as copy:
                for image_x, image_y in transformation.iter_road_pixels():
                    if not (0 <= image_x < int(image_width) and 0 <= image_y < int(image_height)):
                        continue
                    aerial_x, aerial_y = transformation.image_to_aerial_index(
                        image_x, image_y
                    )
                    latitude, longitude = transformation.aerial_to_geographic(
                        aerial_x, aerial_y
                    )
                    values = (
                        dataset_id,
                        aerial_x,
                        aerial_y,
                        latitude,
                        longitude,
                        image_x,
                        image_y,
                    )
                    copy.write_row(values)
                    digest.update(
                        f"{image_x}\t{image_y}\t{aerial_x}\t{aerial_y}\t"
                        f"{latitude:.12f}\t{longitude:.12f}\n".encode()
                    )
                    count += 1
                    image_x_min = image_x if image_x_min is None else min(image_x_min, image_x)
                    image_x_max = image_x if image_x_max is None else max(image_x_max, image_x)
                    image_y_min = image_y if image_y_min is None else min(image_y_min, image_y)
                    image_y_max = image_y if image_y_max is None else max(image_y_max, image_y)
                    aerial_x_min = aerial_x if aerial_x_min is None else min(aerial_x_min, aerial_x)
                    aerial_x_max = aerial_x if aerial_x_max is None else max(aerial_x_max, aerial_x)
                    aerial_y_min = aerial_y if aerial_y_min is None else min(aerial_y_min, aerial_y)
                    aerial_y_max = aerial_y if aerial_y_max is None else max(aerial_y_max, aerial_y)
                    latitude_min = min(latitude_min, latitude)
                    latitude_max = max(latitude_max, latitude)
                    longitude_min = min(longitude_min, longitude)
                    longitude_max = max(longitude_max, longitude)
            if count == 0:
                raise RuntimeError("沒有產生 aerialdata")
            cursor.execute(
                """
                UPDATE core.aerialdata_dataset
                SET status='ready',row_count=%s,
                    image_x_min=%s,image_x_max=%s,image_y_min=%s,image_y_max=%s,
                    aerial_x_min=%s,aerial_x_max=%s,aerial_y_min=%s,aerial_y_max=%s,
                    latitude_min=%s,latitude_max=%s,
                    longitude_min=%s,longitude_max=%s,
                    checksum_sha256=%s,imported_at=now(),updated_at=now()
                WHERE id=%s
                """,
                (
                    count,
                    image_x_min, image_x_max, image_y_min, image_y_max,
                    aerial_x_min, aerial_x_max, aerial_y_min, aerial_y_max,
                    latitude_min, latitude_max, longitude_min, longitude_max,
                    digest.hexdigest(), dataset_id,
                ),
            )
            cursor.execute(
                """
                UPDATE core.calibration_version
                SET status='superseded'
                WHERE camera_id=%s AND status='active' AND id<>%s
                """,
                (camera_id, calibration_id),
            )
            cursor.execute(
                """
                UPDATE core.calibration_version
                SET status='active',approved_at=now()
                WHERE id=%s
                """,
                (calibration_id,),
            )
            cursor.execute(
                "UPDATE core.camera SET active_calibration_id=%s,updated_at=now() WHERE id=%s",
                (calibration_id, camera_id),
            )
            cursor.execute(
                """
                INSERT INTO audit.audit_event
                    (workspace_id,actor_type,action,object_type,object_id,after_summary)
                VALUES (%s,'migration','calibration.create_postgresql','calibration',%s,%s)
                """,
                (
                    workspace_id,
                    str(calibration_id),
                    Jsonb(
                        {
                            "version": int(version),
                            "dataset_id": str(dataset_id),
                            "row_count": count,
                            "aerial_grid_width": transformation.aerial_width,
                            "aerial_grid_height": transformation.aerial_height,
                        }
                    ),
                ),
            )
    return {
        "calibration_id": str(calibration_id),
        "version": int(version),
        "dataset_id": str(dataset_id),
        "row_count": count,
        "aerial_grid_width": transformation.aerial_width,
        "aerial_grid_height": transformation.aerial_height,
        "grid_meters": transformation.grid_centimeters / 100.0,
        "checksum_sha256": digest.hexdigest(),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--site-id", type=UUID, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument(
        "--postgres-dsn",
        default=os.environ.get("SSAS_DATABASE_DSN", "dbname=ssas user=postgres host=127.0.0.1"),
    )
    parser.add_argument("--prompt-postgres-password", action="store_true")
    args = parser.parse_args(argv)
    password = getpass.getpass("PostgreSQL password: ") if args.prompt_postgres_password else None
    try:
        result = create_calibration(
            args.postgres_dsn,
            password,
            site_id=args.site_id,
            config_path=args.config,
        )
    except (OSError, RuntimeError, ValueError, psycopg.Error) as exc:
        print(f"錯誤: {exc}", file=os.sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
