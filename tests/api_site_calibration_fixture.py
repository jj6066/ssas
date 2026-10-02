"""Committed calibration/source-Artifact fixtures for explicitly created Sites."""

from pathlib import Path
from uuid import UUID, uuid4

from api_client import ApiTestFailure
from api_test_runtime import load_backend


def seed_calibration_fixture(site_id: str) -> dict:
    """Seed a Site just created by the API; no files or worker Jobs are created."""
    backend = load_backend()
    try:
        with backend.pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "SELECT site.casename,camera.id AS camera_id FROM core.site site "
                "JOIN core.camera camera ON camera.site_id=site.id WHERE site.id=%s",
                (UUID(site_id),),
            )
            site = cur.fetchone()
            if not site:
                raise ApiTestFailure("Created Site has no camera for the calibration fixture")
            cur.execute(
                "INSERT INTO core.calibration_version(camera_id,version) VALUES (%s,1) RETURNING id",
                (site["camera_id"],),
            )
            calibration_id = cur.fetchone()["id"]
            cur.execute(
                "INSERT INTO core.project(site_id,calibration_id,name) VALUES (%s,%s,%s) RETURNING id",
                (UUID(site_id), calibration_id, f"{Path(__file__).stem}-{uuid4().hex}"),
            )
            project_id = cur.fetchone()["id"]
            cur.execute(
                "INSERT INTO core.processing_run(project_id,calibration_id,status) "
                "VALUES (%s,%s,'qa_required') RETURNING id",
                (project_id, calibration_id),
            )
            run_id = cur.fetchone()["id"]
            cur.execute(
                "INSERT INTO storage.artifact "
                "(site_id,project_id,run_id,calibration_id,artifact_type,relative_path,available) "
                "VALUES (%s,%s,%s,%s,'calibration_aerialmap',%s,false) RETURNING id",
                (UUID(site_id), project_id, run_id, calibration_id,
                 f"{site['casename']}/{uuid4().hex}.npz"),
            )
            artifact_id = cur.fetchone()["id"]
            cur.execute(
                "INSERT INTO core.aerialdata_dataset(calibration_id,source_artifact_id,row_count) "
                "VALUES (%s,%s,1) RETURNING id",
                (calibration_id, artifact_id),
            )
            dataset_id = cur.fetchone()["id"]
            cur.execute(
                "INSERT INTO core.aerialdata(dataset_id,x,y,latitude,longitude,image_x,image_y) "
                "VALUES (%s,0,0,0,0,0,0)", (dataset_id,),
            )
        return {key: str(value) for key, value in {
            "calibration_id": calibration_id, "project_id": project_id,
            "run_id": run_id, "artifact_id": artifact_id, "dataset_id": dataset_id,
        }.items()}
    except ApiTestFailure:
        raise
    except Exception as exc:
        raise ApiTestFailure(f"Calibration fixture setup failed: {type(exc).__name__}") from None


def verify_calibration_fixture_deleted(fixture: dict) -> None:
    backend = load_backend()
    with backend.pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT EXISTS(SELECT 1 FROM core.calibration_version WHERE id=%s)
                OR EXISTS(SELECT 1 FROM core.project WHERE id=%s)
                OR EXISTS(SELECT 1 FROM core.processing_run WHERE id=%s)
                OR EXISTS(SELECT 1 FROM storage.artifact WHERE id=%s)
                OR EXISTS(SELECT 1 FROM core.aerialdata_dataset WHERE id=%s)
                OR EXISTS(SELECT 1 FROM core.aerialdata WHERE dataset_id=%s) AS remains
            """,
            tuple(UUID(fixture[key]) for key in (
                "calibration_id", "project_id", "run_id", "artifact_id", "dataset_id", "dataset_id",
            )),
        )
        if cur.fetchone()["remains"]:
            raise ApiTestFailure("Calibration/source-Artifact fixture rows remain after Site deletion")
