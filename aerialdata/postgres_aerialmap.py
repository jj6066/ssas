#!/usr/bin/env python3
"""Render and register a calibration aerial map from PostgreSQL aerialdata."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
from typing import Sequence
from uuid import UUID

import cv2
import numpy as np
import psycopg
from psycopg.types.json import Jsonb

from geocord import RoadTransformation


def connect(dsn: str, password: str | None):
    return psycopg.connect(dsn, **({"password": password} if password else {}))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def first_frame(path: Path) -> np.ndarray:
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            raise RuntimeError(f"OpenCV 無法開啟參考影片: {path}")
        ok, frame = capture.read()
        if not ok or frame is None:
            raise RuntimeError(f"無法讀取參考影片第一幀: {path}")
        return frame
    finally:
        capture.release()


def render_and_register(
    dsn: str,
    password: str | None,
    *,
    calibration_id: UUID,
    output: Path | None = None,
    jpeg_quality: int = 95,
    force: bool = False,
) -> dict[str, object]:
    if not 1 <= jpeg_quality <= 100:
        raise ValueError("JPEG quality 必須在 1..100")

    with connect(dsn, password) as connection:
        row = connection.execute(
            """
            SELECT calibration.camera_id,camera.site_id,site.workspace_id,
                   site.casename,calibration.version,calibration.status,
                   calibration.aerial_grid_width,calibration.aerial_grid_height,
                   calibration.grid_meters,
                   calibration.lt_image_x,calibration.lt_image_y,
                   calibration.rt_image_x,calibration.rt_image_y,
                   calibration.rb_image_x,calibration.rb_image_y,
                   calibration.lb_image_x,calibration.lb_image_y,
                   calibration.lte_latitude,calibration.lte_longitude,
                   calibration.rte_latitude,calibration.rte_longitude,
                   calibration.rbe_latitude,calibration.rbe_longitude,
                   calibration.lbe_latitude,calibration.lbe_longitude,
                   dataset.id,dataset.status,dataset.row_count,
                   source.id,source.relative_path
            FROM core.calibration_version AS calibration
            JOIN core.camera AS camera ON camera.id=calibration.camera_id
            JOIN core.site AS site ON site.id=camera.site_id
            JOIN core.aerialdata_dataset AS dataset
              ON dataset.calibration_id=calibration.id
            JOIN LATERAL (
                SELECT artifact.id,artifact.relative_path
                FROM storage.artifact AS artifact
                WHERE artifact.site_id=site.id
                  AND artifact.artifact_type='calibration_reference_video'
                  AND artifact.available
                ORDER BY artifact.created_at
                LIMIT 1
            ) AS source ON true
            WHERE calibration.id=%s
            """,
            (calibration_id,),
        ).fetchone()
        if row is None:
            raise ValueError(
                f"找不到 calibration、dataset 或參考影片: {calibration_id}"
            )
        (
            camera_id,
            site_id,
            workspace_id,
            casename,
            version,
            status,
            aerial_width,
            aerial_height,
            grid_meters,
            lt_x,
            lt_y,
            rt_x,
            rt_y,
            rb_x,
            rb_y,
            lb_x,
            lb_y,
            lte_lat,
            lte_lon,
            rte_lat,
            rte_lon,
            rbe_lat,
            rbe_lon,
            lbe_lat,
            lbe_lon,
            dataset_id,
            dataset_status,
            dataset_row_count,
            source_artifact_id,
            source_relative_path,
        ) = row
        if status != "active":
            raise ValueError(f"calibration 必須是 active，目前是 {status}")
        if dataset_status != "ready" or not dataset_row_count:
            raise ValueError("calibration 的 aerialdata dataset 尚未 ready")
        if not aerial_width or not aerial_height or not grid_meters:
            raise ValueError("calibration 缺少 aerial grid 尺寸或比例")

        root_row = connection.execute(
            """
            SELECT config_value #>> '{}'
            FROM public._systeminfo WHERE config_key='root_path'
            """
        ).fetchone()
        root_path = Path(root_row[0] if root_row and root_row[0] else "/home/eric/data")
        source_path = (root_path / source_relative_path).resolve()
        if root_path.resolve() not in source_path.parents or not source_path.is_file():
            raise FileNotFoundError(f"參考影片不存在或路徑不合法: {source_path}")

        output_path = (
            output.expanduser().resolve()
            if output is not None
            else (
                root_path
                / "trans"
                / str(casename)
                / "calibration"
                / str(calibration_id)
                / "aerialmap.jpg"
            ).resolve()
        )
        if root_path.resolve() not in output_path.parents:
            raise ValueError(f"aerialmap 輸出必須位於 root_path: {root_path}")
        if output_path.exists() and not force:
            raise FileExistsError(f"輸出已存在；如要覆蓋請加 --force: {output_path}")

        image_points = (
            (float(lt_x), float(lt_y)),
            (float(rt_x), float(rt_y)),
            (float(rb_x), float(rb_y)),
            (float(lb_x), float(lb_y)),
        )
        geographic_points = (
            (float(lte_lat), float(lte_lon)),
            (float(rte_lat), float(rte_lon)),
            (float(rbe_lat), float(rbe_lon)),
            (float(lbe_lat), float(lbe_lon)),
        )
        transformation = RoadTransformation.from_control_points(
            image_points, geographic_points
        )
        if (
            transformation.aerial_width != int(aerial_width)
            or transformation.aerial_height != int(aerial_height)
        ):
            raise RuntimeError("資料庫 calibration 尺寸與控制點重算結果不一致")

        frame = first_frame(source_path)
        frame_height, frame_width = frame.shape[:2]
        aerial_image = cv2.warpPerspective(
            frame,
            np.asarray(transformation.aerial_homography, dtype=np.float64),
            (int(aerial_width), int(aerial_height)),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(0, 0, 0),
        )
        color_sums = np.zeros(
            (int(aerial_height), int(aerial_width), 3), dtype=np.uint64
        )
        color_counts = np.zeros(
            (int(aerial_height), int(aerial_width)), dtype=np.uint32
        )
        loaded = 0
        with connection.cursor(name=f"aerialmap_{dataset_id.hex}") as cursor:
            cursor.execute(
                """
                SELECT x,y,image_x,image_y
                FROM core.aerialdata WHERE dataset_id=%s
                """,
                (dataset_id,),
            )
            while rows := cursor.fetchmany(100_000):
                coordinates = np.asarray(rows, dtype=np.int32)
                aerial_x = coordinates[:, 0]
                aerial_y = coordinates[:, 1]
                image_x = coordinates[:, 2]
                image_y = coordinates[:, 3]
                if (
                    int(aerial_x.min()) < 0
                    or int(aerial_x.max()) >= int(aerial_width)
                    or int(aerial_y.min()) < 0
                    or int(aerial_y.max()) >= int(aerial_height)
                    or int(image_x.min()) < 0
                    or int(image_x.max()) >= frame_width
                    or int(image_y.min()) < 0
                    or int(image_y.max()) >= frame_height
                ):
                    raise ValueError("PostgreSQL aerialdata 含超出圖片範圍的座標")
                colors = frame[image_y, image_x].astype(np.uint64)
                np.add.at(color_counts, (aerial_y, aerial_x), 1)
                for channel in range(3):
                    np.add.at(
                        color_sums[:, :, channel],
                        (aerial_y, aerial_x),
                        colors[:, channel],
                    )
                loaded += len(rows)
        if loaded != int(dataset_row_count):
            raise RuntimeError(
                f"aerialdata 筆數不符: metadata={dataset_row_count}, loaded={loaded}"
            )
        directly_mapped = color_counts > 0
        aerial_image[directly_mapped] = (
            color_sums[directly_mapped]
            / color_counts[directly_mapped, np.newaxis]
        ).round().clip(0, 255).astype(np.uint8)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = output_path.with_name(f".{output_path.stem}.partial.jpg")
        temporary.unlink(missing_ok=True)
        if not cv2.imwrite(
            str(temporary),
            aerial_image,
            [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality],
        ):
            raise RuntimeError(f"無法寫入 aerialmap: {temporary}")
        os.replace(temporary, output_path)
        checksum = sha256_file(output_path)
        relative_path = str(output_path.relative_to(root_path.resolve()))
        direct_pixels = int(np.count_nonzero(directly_mapped))
        metadata = {
            "original_filename": "aerialmap.jpg",
            "calibration_version": int(version),
            "source_artifact_id": str(source_artifact_id),
            "dataset_id": str(dataset_id),
            "width": int(aerial_width),
            "height": int(aerial_height),
            "grid_meters": float(grid_meters),
            "mapping_rows": loaded,
            "directly_mapped_pixels": direct_pixels,
            "generator": "postgres_aerialmap.py",
            "database": "PostgreSQL",
        }
        artifact_id = connection.execute(
            """
            INSERT INTO storage.artifact (
                site_id,calibration_id,artifact_type,stage,storage_backend,
                storage_key,relative_path,checksum_sha256,size_bytes,mime_type,
                version,access_level,metadata
            ) VALUES (
                %s,%s,'calibration_aerialmap','calibration','local',
                %s,%s,%s,%s,'image/jpeg',1,'workspace',%s
            ) RETURNING id
            """,
            (
                site_id,
                calibration_id,
                relative_path,
                relative_path,
                checksum,
                output_path.stat().st_size,
                Jsonb(metadata),
            ),
        ).fetchone()[0]
        connection.execute(
            """
            INSERT INTO audit.audit_event (
                workspace_id,actor_type,action,object_type,object_id,after_summary
            ) VALUES (%s,'migration','calibration.aerialmap_postgresql',
                      'calibration',%s,%s)
            """,
            (
                workspace_id,
                str(calibration_id),
                Jsonb(
                    {
                        "artifact_id": str(artifact_id),
                        "dataset_id": str(dataset_id),
                        "relative_path": relative_path,
                        "checksum_sha256": checksum,
                    }
                ),
            ),
        )

    return {
        "artifact_id": str(artifact_id),
        "calibration_id": str(calibration_id),
        "camera_id": str(camera_id),
        "dataset_id": str(dataset_id),
        "output": str(output_path),
        "relative_path": relative_path,
        "width": int(aerial_width),
        "height": int(aerial_height),
        "mapping_rows": loaded,
        "directly_mapped_pixels": direct_pixels,
        "checksum_sha256": checksum,
        "size_bytes": output_path.stat().st_size,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calibration-id", type=UUID, required=True)
    parser.add_argument(
        "--postgres-dsn",
        default=os.environ.get(
            "SSAS_DATABASE_DSN", "dbname=ssas user=postgres host=127.0.0.1"
        ),
    )
    parser.add_argument("--prompt-postgres-password", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--jpeg-quality", type=int, default=95)
    parser.add_argument("--force", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    password = (
        getpass.getpass("PostgreSQL password: ")
        if arguments.prompt_postgres_password
        else None
    )
    try:
        result = render_and_register(
            arguments.postgres_dsn,
            password,
            calibration_id=arguments.calibration_id,
            output=arguments.output,
            jpeg_quality=arguments.jpeg_quality,
            force=arguments.force,
        )
    except (FileExistsError, FileNotFoundError, OSError, RuntimeError, ValueError, psycopg.Error) as exc:
        print(f"錯誤: {exc}", file=os.sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
