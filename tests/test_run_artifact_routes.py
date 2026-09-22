from datetime import datetime, timezone
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from fastapi import FastAPI, HTTPException


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from ssas_api.run_artifacts import (  # noqa: E402
    _stream_path,
    artifact_file_response,
    fetch_run_stages,
    register_run_artifact_routes,
    resolve_local_artifact,
)


class FakeCursor:
    def __init__(self, *, artifacts=None, artifact=None, root_path=None):
        self.artifacts = artifacts or []
        self.artifact = artifact
        self.root_path = root_path
        self.query = ""

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def execute(self, query, parameters=None):
        self.query = " ".join(query.split())
        self.parameters = parameters

    def fetchone(self):
        if "public._systeminfo" in self.query:
            return {"value": str(self.root_path)}
        return self.artifact

    def fetchall(self):
        return self.artifacts


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def cursor(self):
        return self._cursor


class FakePool:
    def __init__(self, cursor):
        self._connection = FakeConnection(cursor)

    def connection(self):
        return self._connection


def current_user():
    return {"id": "user-1"}


class RunArtifactRouteTest(unittest.TestCase):
    def _app(self, cursor, *, authorize=True):
        app = FastAPI()

        def authorized_run(_cur, _user_id, _run_id):
            if not authorize:
                raise HTTPException(status_code=404, detail="not found")
            return {"id": _run_id}

        register_run_artifact_routes(
            app, FakePool(cursor), current_user, authorized_run
        )
        return app

    @staticmethod
    def _endpoint(app, path):
        return next(route.endpoint for route in app.routes if route.path == path)

    def test_list_returns_contract_and_download_url(self):
        run_id = uuid4()
        artifact_id = uuid4()
        created_at = datetime(2026, 9, 10, tzinfo=timezone.utc)
        cursor = FakeCursor(
            artifacts=[
                {
                    "id": artifact_id,
                    "run_id": run_id,
                    "artifact_type": "analysis_report_pdf",
                    "stage": "report_artifacts",
                    "storage_backend": "local",
                    "storage_key": "trans/site/report.pdf",
                    "relative_path": "trans/site/report.pdf",
                    "checksum_sha256": "a" * 64,
                    "size_bytes": 42,
                    "mime_type": "application/pdf",
                    "version": 2,
                    "metadata": {"relative_name": "reports/safety-report.pdf"},
                    "created_at": created_at,
                }
            ]
        )

        endpoint = self._endpoint(
            self._app(cursor), "/api/runs/{run_id}/artifacts"
        )
        response = endpoint(run_id, {"id": "user-1"})

        self.assertEqual(
            response,
            [
                {
                    "id": artifact_id,
                    "run_id": run_id,
                    "artifact_type": "analysis_report_pdf",
                    "stage": "report_artifacts",
                    "mime_type": "application/pdf",
                    "size_bytes": 42,
                    "checksum_sha256": "a" * 64,
                    "version": 2,
                    "filename": "safety-report.pdf",
                    "content_url": f"/api/artifacts/{artifact_id}/content",
                    "stream_path": None,
                    "created_at": created_at,
                }
            ],
        )

    def test_hls_stream_path_comes_from_registered_artifact_metadata(self):
        for artifact_type in ("tracking_overlay_hls", "aerial_replay_hls"):
            with self.subTest(artifact_type=artifact_type):
                artifact = {
                    "artifact_type": artifact_type,
                    "storage_key": "hls/site/run/tracking/index.m3u8",
                    "metadata": {"path_url": "/hls/case/video/index.m3u8"},
                }

                self.assertEqual(_stream_path(artifact), "/hls/case/video/index.m3u8")

    def test_hls_stream_path_rejects_non_hls_and_traversal(self):
        self.assertIsNone(_stream_path({
            "artifact_type": "tracking_overlay_video",
            "storage_key": "trans/site/video.mp4",
            "metadata": {},
        }))
        self.assertIsNone(_stream_path({
            "artifact_type": "tracking_overlay_hls",
            "storage_key": "hls/../private/index.m3u8",
            "metadata": {},
        }))

    def test_cross_workspace_run_is_hidden(self):
        endpoint = self._endpoint(
            self._app(FakeCursor(), authorize=False),
            "/api/runs/{run_id}/artifacts",
        )
        with self.assertRaises(HTTPException) as raised:
            endpoint(uuid4(), {"id": "user-1"})
        self.assertEqual(raised.exception.status_code, 404)

    def test_unavailable_or_unauthorized_artifact_is_hidden(self):
        endpoint = self._endpoint(
            self._app(FakeCursor(artifact=None)),
            "/api/artifacts/{artifact_id}/content",
        )
        with self.assertRaises(HTTPException) as raised:
            endpoint(uuid4(), {"id": "user-1"})
        self.assertEqual(raised.exception.status_code, 404)

    def test_content_preserves_mime_and_filename(self):
        response = artifact_file_response(
            Path("/tmp/report.pdf"),
            {
                "artifact_type": "analysis_report_pdf",
                "mime_type": "application/pdf",
                "checksum_sha256": "b" * 64,
                "metadata": {"original_filename": "audit.pdf"},
            },
        )

        self.assertEqual(response.media_type, "application/pdf")
        self.assertIn("audit.pdf", response.headers["content-disposition"])
        self.assertEqual(response.headers["x-checksum-sha256"], "b" * 64)
        self.assertEqual(response.headers["etag"], f'"{"b" * 64}"')

    def test_authorized_local_artifact_builds_file_response(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            report = root / "trans" / "site" / "report.pdf"
            report.parent.mkdir(parents=True)
            report.write_bytes(b"pdf-data")
            cursor = FakeCursor(
                artifact={
                    "id": uuid4(),
                    "artifact_type": "analysis_report_pdf",
                    "storage_backend": "local",
                    "relative_path": "trans/site/report.pdf",
                    "storage_key": "trans/site/report.pdf",
                    "mime_type": "application/pdf",
                    "checksum_sha256": "c" * 64,
                    "metadata": {"original_filename": "workspace-audit.pdf"},
                },
                root_path=root,
            )
            endpoint = self._endpoint(
                self._app(cursor), "/api/artifacts/{artifact_id}/content"
            )

            response = endpoint(uuid4(), {"id": "user-1"})

            self.assertEqual(Path(response.path), report)
            self.assertEqual(response.media_type, "application/pdf")
            self.assertIn("workspace-audit.pdf", response.headers["content-disposition"])

    def test_path_cannot_escape_storage_root(self):
        root = Path("/srv/data")
        self.assertIsNone(resolve_local_artifact(root, "../secret"))

    def test_stage_history_includes_attempt(self):
        run_id = uuid4()
        cursor = FakeCursor(
            artifacts=[{"name": "tracking", "attempt": 1}, {"name": "tracking", "attempt": 2}]
        )

        stages = fetch_run_stages(cursor, run_id)

        self.assertEqual([stage["attempt"] for stage in stages], [1, 2])
        self.assertIn("attempt", cursor.query)
        self.assertEqual(cursor.parameters, (run_id,))


if __name__ == "__main__":
    unittest.main()
