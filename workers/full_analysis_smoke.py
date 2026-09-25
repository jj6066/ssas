#!/usr/bin/env python3
"""Rollback-only integration check for Project creation and database grants."""

from __future__ import annotations

import os
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from ssas_api.analysis_jobs import VideoMetadata, create_project_upload


def main() -> int:
    explicit_dsn = os.environ.get("SSAS_DATABASE_DSN", "").strip()
    if explicit_dsn:
        connection = psycopg.connect(explicit_dsn, row_factory=dict_row)
    else:
        user = os.environ["SSAS_LOCAL_POSTGRES_USER"]
        password = os.environ["SSAS_LOCAL_POSTGRES_PASSWORD"]
        connection = psycopg.connect(
            f"dbname=ssas host=127.0.0.1 user={user}",
            password=password,
            row_factory=dict_row,
        )
    try:
        with connection.cursor() as cursor:
            source = cursor.execute(
                """
                SELECT site.id AS site_id,member.user_id
                FROM core.site AS site
                JOIN core.camera AS camera ON camera.site_id=site.id
                JOIN iam.workspace_member AS member
                  ON member.workspace_id=site.workspace_id
                ORDER BY site.created_at LIMIT 1
                """
            ).fetchone()
            if not source:
                raise RuntimeError("no analysis-ready site fixture")
            artifact_id = uuid4()
            cursor.execute(
                """
                INSERT INTO storage.artifact (
                    id,site_id,artifact_type,stage,storage_backend,storage_key,
                    relative_path,checksum_sha256,size_bytes,mime_type,
                    access_level,retention_class,metadata,created_by
                ) VALUES (%s,%s,'project_source_video','project_upload','local',
                          %s,%s,%s,100,'video/mp4','workspace','source','{}',%s)
                """,
                (
                    artifact_id,
                    source["site_id"],
                    f"tests/{artifact_id}.mp4",
                    f"tests/{artifact_id}.mp4",
                    "0" * 64,
                    source["user_id"],
                ),
            )
            cursor.execute("SET LOCAL ROLE ssas_api")
            project = create_project_upload(
                cursor,
                site_id=source["site_id"],
                video_artifact_id=artifact_id,
                original_filename="fixture.mp4",
                checksum_sha256="0" * 64,
                size_bytes=100,
                mime_type="video/mp4",
                video=VideoMetadata(
                    width=640,
                    height=360,
                    fps=25.0,
                    frame_count=250,
                    duration_seconds=10.0,
                ),
                created_by=source["user_id"],
            )
            cursor.execute(
                "UPDATE storage.artifact SET project_id=%s WHERE id=%s",
                (project.project_id, artifact_id),
            )
            row = cursor.execute(
                """
                SELECT project.status AS project_status,
                       calibration.id AS calibration_id,
                       calibration.version,calibration.status AS calibration_status,
                       calibration.project_id AS calibration_project_id,
                       video.width,video.frame_count
                FROM core.project AS project
                JOIN core.calibration_version AS calibration
                  ON calibration.id=project.calibration_id
                JOIN core.video_asset AS video ON video.project_id=project.id
                WHERE project.id=%s
                """,
                (project.project_id,),
            ).fetchone()
            expected = {
                "project_status": "draft",
                "calibration_id": project.calibration_id,
                "version": 1,
                "calibration_status": "active",
                "calibration_project_id": None,
                "width": 640,
                "frame_count": 250,
            }
            if row != expected:
                raise AssertionError(f"unexpected enqueue state: {row!r}")
        connection.rollback()
    finally:
        connection.close()
    print("Project/Camera Calibration transaction and ssas_api grants passed; fixture rolled back")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
