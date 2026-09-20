#!/usr/bin/env python3
"""Backfill missing first-frame Artifacts for uploaded Project videos.

The command is deliberately dry-run by default.  Run it with the same
database environment as the analysis worker and pass ``--apply`` only after
reviewing its candidate list.
"""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


def connection_settings() -> tuple[str, str | None]:
    dsn = os.environ.get("SSAS_WORKER_DATABASE_DSN", "").strip()
    if not dsn:
        user = os.environ.get("SSAS_LOCAL_POSTGRES_USER", "postgres").strip()
        dsn = f"dbname=ssas host=127.0.0.1 user={user}"
    return dsn, os.environ.get("SSAS_LOCAL_POSTGRES_PASSWORD")


def missing_thumbnails(connection):
    return connection.execute(
        """
        SELECT video.id AS source_artifact_id,video.site_id,video.project_id,
               video.relative_path,video.created_by
        FROM storage.artifact AS video
        WHERE video.artifact_type='project_source_video' AND video.available
          AND NOT EXISTS (
              SELECT 1 FROM storage.artifact AS thumbnail
              WHERE thumbnail.artifact_type='video_thumbnail' AND thumbnail.available
                AND thumbnail.metadata->>'source_artifact_id'=video.id::text
          )
        ORDER BY video.created_at,video.id
        """
    ).fetchall()


def make_thumbnail(video: Path, thumbnail: Path) -> bytes:
    thumbnail.parent.mkdir(parents=True, exist_ok=True)
    temporary = thumbnail.with_name(f".{thumbnail.stem}.part.jpg")
    result = subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error", "-ss", "0.04", "-i", str(video),
            "-frames:v", "1", "-q:v", "2", str(temporary),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode != 0 or not temporary.is_file():
        temporary.unlink(missing_ok=True)
        detail = result.stderr.decode("utf-8", "replace")[-1000:].strip()
        raise RuntimeError(detail or "FFmpeg 無法產生第一幀")
    temporary.replace(thumbnail)
    return thumbnail.read_bytes()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    arguments = parser.parse_args()
    dsn, password = connection_settings()
    kwargs = {"password": password} if password else {}
    with psycopg.connect(dsn, row_factory=dict_row, **kwargs) as connection:
        system = {
            row["config_key"]: row["value"]
            for row in connection.execute(
                "SELECT config_key,config_value #>> '{}' AS value FROM public._systeminfo "
                "WHERE config_key='root_path'"
            ).fetchall()
        }
        root = Path(system.get("root_path") or "/home/eric/data").resolve()
        candidates = missing_thumbnails(connection)
        for row in candidates:
            print(f"missing thumbnail: {row['source_artifact_id']} {row['relative_path']}")
        if not arguments.apply:
            print(f"dry run: {len(candidates)} missing project thumbnails")
            return 0
        for row in candidates:
            source = (root / row["relative_path"]).resolve()
            if root not in source.parents or not source.is_file():
                raise FileNotFoundError(f"來源影片不存在或超出資料根目錄: {row['relative_path']}")
            thumbnail_id = uuid4()
            thumbnail = source.parent / f"{thumbnail_id}-frame-000000.jpg"
            try:
                content = make_thumbnail(source, thumbnail)
                relative = str(thumbnail.relative_to(root))
                with connection.transaction():
                    # Recheck under the transaction to keep reruns idempotent.
                    exists = connection.execute(
                        """
                        SELECT 1 FROM storage.artifact
                        WHERE artifact_type='video_thumbnail' AND available
                          AND metadata->>'source_artifact_id'=%s
                        """,
                        (str(row["source_artifact_id"]),),
                    ).fetchone()
                    if exists:
                        thumbnail.unlink(missing_ok=True)
                        continue
                    connection.execute(
                        """
                        INSERT INTO storage.artifact (
                            id,site_id,project_id,artifact_type,stage,storage_backend,
                            relative_path,checksum_sha256,size_bytes,mime_type,
                            access_level,retention_class,metadata,created_by
                        ) VALUES (%s,%s,%s,'video_thumbnail','project_upload','local',
                                  %s,%s,%s,'image/jpeg','workspace','derived',%s,%s)
                        """,
                        (
                            thumbnail_id,row["site_id"],row["project_id"],relative,
                            hashlib.sha256(content).hexdigest(),len(content),
                            Jsonb({"source_artifact_id": str(row["source_artifact_id"]), "frame_number": 0}),
                            row["created_by"],
                        ),
                    )
                print(f"created thumbnail: {thumbnail_id}")
            except Exception:
                thumbnail.unlink(missing_ok=True)
                raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
