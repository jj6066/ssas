"""Authorized read-only access to processing-run artifacts."""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from uuid import UUID

from fastapi import Depends, HTTPException
from fastapi.responses import FileResponse


# Keep downloads explicit: HLS playlists are served by the streaming endpoint,
# while these immutable files are safe to download through the authenticated API.
DOWNLOADABLE_ARTIFACT_TYPES = frozenset(
    {
        "calibration_reference_video",
        "calibration_aerialmap",
        "project_source_video",
        "video_thumbnail",
        "tracking_overlay_video",
        "analysis_report_data",
        "analysis_report_html",
        "analysis_report_docx",
        "analysis_report_pdf",
        "analysis_report_figure",
        "analysis_report_file",
        "run_manifest",
        "safety_analysis_input",
        "safety_analysis_result",
        "sumo_network_image",
        "sumo_replay_video",
        "sumo_export_bundle",
        "sumo_display_manifest",
        "vissim_simulation_bundle",
        "vissim_replay_bundle",
        "vissim_export_manifest",
    }
)

HLS_ARTIFACT_TYPES = frozenset(
    {
        "tracking_overlay_hls",
        "aerial_replay_hls",
        "sumo_replay_hls",
    }
)


def _content_url(artifact: dict) -> str | None:
    if (
        artifact["storage_backend"] == "local"
        and artifact["artifact_type"] in DOWNLOADABLE_ARTIFACT_TYPES
    ):
        return f"/api/artifacts/{artifact['id']}/content"
    return None


def _stream_path(artifact: dict) -> str | None:
    if artifact["artifact_type"] not in HLS_ARTIFACT_TYPES:
        return None
    metadata = artifact.get("metadata") or {}
    candidate = metadata.get("path_url") or artifact.get("storage_key")
    if not candidate:
        return None
    value = "/" + str(candidate).lstrip("/")
    path = PurePosixPath(value)
    if (
        len(path.parts) < 4
        or path.parts[1] != "hls"
        or ".." in path.parts
        or path.name != "index.m3u8"
    ):
        return None
    return str(path)


def _download_filename(artifact: dict) -> str:
    metadata = artifact.get("metadata") or {}
    candidate = (
        metadata.get("original_filename")
        or metadata.get("relative_name")
        or artifact.get("relative_path")
        or artifact.get("storage_key")
        or artifact["artifact_type"]
    )
    return Path(str(candidate)).name or artifact["artifact_type"]


def resolve_local_artifact(root_path: Path, relative_path: str | None) -> Path | None:
    if not relative_path:
        return None
    root_path = root_path.resolve()
    path = (root_path / relative_path).resolve()
    if path != root_path and root_path not in path.parents:
        return None
    return path


def artifact_file_response(path: Path, artifact: dict) -> FileResponse:
    checksum = artifact.get("checksum_sha256")
    headers = {}
    if checksum:
        headers = {
            "ETag": f'"{checksum}"',
            "X-Checksum-SHA256": checksum,
        }
    return FileResponse(
        path,
        media_type=artifact["mime_type"] or "application/octet-stream",
        filename=_download_filename(artifact),
        headers=headers,
    )


def fetch_run_stages(cur, run_id: UUID) -> list[dict]:
    cur.execute(
        """
        SELECT name, sequence, attempt, status, started_at, finished_at, quality_summary
        FROM core.run_stage
        WHERE run_id = %s
        ORDER BY sequence, name, attempt
        """,
        (run_id,),
    )
    return cur.fetchall()


def register_run_artifact_routes(app, pool, current_user, authorized_run) -> None:
    @app.get("/api/runs/{run_id}/artifacts")
    def list_run_artifacts(
        run_id: UUID,
        user: dict = Depends(current_user),
    ) -> list[dict]:
        with pool.connection() as conn, conn.cursor() as cur:
            authorized_run(cur, user["id"], run_id)
            cur.execute(
                """
                SELECT id,run_id,artifact_type,stage,storage_backend,storage_key,
                       relative_path,checksum_sha256,size_bytes,mime_type,version,
                       metadata,created_at
                FROM storage.artifact
                WHERE run_id=%s AND available AND stage IS DISTINCT FROM 'sumo_simulation'
                ORDER BY stage NULLS FIRST,artifact_type,version,created_at,id
                """,
                (run_id,),
            )
            artifacts = cur.fetchall()
        return [
            {
                "id": artifact["id"],
                "run_id": artifact["run_id"],
                "artifact_type": artifact["artifact_type"],
                "stage": artifact["stage"],
                "mime_type": artifact["mime_type"],
                "size_bytes": artifact["size_bytes"],
                "checksum_sha256": artifact["checksum_sha256"],
                "version": artifact["version"],
                "filename": _download_filename(artifact),
                "content_url": _content_url(artifact),
                "stream_path": _stream_path(artifact),
                "created_at": artifact["created_at"],
                **({"export_validation": {
                    "status": (artifact.get("metadata") or {}).get("validation_status", "not_validated"),
                    "native_validation": (artifact.get("metadata") or {}).get("native_validation", {}),
                    "target_versions": (artifact.get("metadata") or {}).get("target_versions", []),
                    "format_scope": (artifact.get("metadata") or {}).get("format_scope", "input_data_only"),
                }} if artifact["artifact_type"] in {
                    "vissim_simulation_bundle", "vissim_replay_bundle", "vissim_export_manifest"
                } else {}),
            }
            for artifact in artifacts
        ]

    @app.get("/api/artifacts/{artifact_id}/content")
    def artifact_content(
        artifact_id: UUID,
        user: dict = Depends(current_user),
    ):
        with pool.connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT artifact.id,artifact.artifact_type,artifact.storage_backend,
                       artifact.relative_path,artifact.storage_key,artifact.mime_type,
                       artifact.checksum_sha256,artifact.metadata
                FROM storage.artifact artifact
                JOIN core.site site ON site.id = artifact.site_id
                JOIN iam.workspace_member member ON member.workspace_id = site.workspace_id
                WHERE artifact.id=%s AND member.user_id=%s AND artifact.available
                  AND artifact.storage_backend='local'
                  AND artifact.artifact_type = ANY(%s)
                """,
                (artifact_id, user["id"], list(DOWNLOADABLE_ARTIFACT_TYPES)),
            )
            artifact = cur.fetchone()
            if not artifact and hasattr(app.state, "simulation_download"):
                return app.state.simulation_download(conn, user, artifact_id)
            if not artifact:
                raise HTTPException(
                    status_code=404,
                    detail="找不到檔案，或您沒有存取權限",
                )
            cur.execute(
                "SELECT config_value #>> '{}' AS value FROM public._systeminfo "
                "WHERE config_key='root_path'"
            )
            root_path = Path((cur.fetchone() or {}).get("value") or "/home/eric/data")

        path = resolve_local_artifact(
            root_path,
            artifact["relative_path"] or artifact["storage_key"],
        )
        if path is None or not path.is_file():
            raise HTTPException(status_code=404, detail="檔案不存在")
        return artifact_file_response(path, artifact)
