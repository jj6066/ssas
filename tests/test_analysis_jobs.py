from __future__ import annotations

import math
import unittest
from uuid import uuid4

from ssas_api.analysis_jobs import (
    METRIC_REGISTRY_VERSION,
    PIPELINE_VERSION,
    VideoMetadata,
    create_project_upload,
    parse_ffprobe,
)


class AnalysisJobMetadataTests(unittest.TestCase):
    def test_project_upload_selects_active_camera_with_qualified_columns(self) -> None:
        camera_id = uuid4()
        calibration_id = uuid4()
        calibration_etag = uuid4()

        class Cursor:
            statements: list[tuple[str, tuple]] = []

            def execute(self, statement, parameters=()):
                self.statements.append((statement, parameters))
                return self

            def fetchone(self):
                return {
                    "id": camera_id,
                    "calibration_id": calibration_id,
                    "etag": calibration_etag,
                    "calibration_status": "active",
                }

        cursor = Cursor()
        created = create_project_upload(
            cursor,
            site_id=uuid4(),
            video_artifact_id=uuid4(),
            original_filename="songshan12.mp4",
            checksum_sha256="0" * 64,
            size_bytes=100,
            mime_type="video/mp4",
            video=VideoMetadata(
                width=1920,
                height=1080,
                fps=3.75,
                frame_count=13443,
                duration_seconds=3584.8,
            ),
            created_by=uuid4(),
        )

        camera_query = cursor.statements[0][0]
        self.assertIn("camera.site_id=%s AND camera.status='active'", camera_query)
        self.assertNotIn("WHERE site_id=%s AND status='active'", camera_query)
        self.assertEqual(created.calibration_id, calibration_id)
        self.assertEqual(created.calibration_status, "active")
        self.assertFalse(
            any("INSERT INTO core.calibration_version" in statement for statement, _ in cursor.statements)
        )

    def test_first_project_upload_creates_the_camera_draft_calibration(self) -> None:
        camera_id = uuid4()
        calibration_id = uuid4()
        calibration_etag = uuid4()

        class Cursor:
            statements: list[tuple[str, tuple]] = []
            fetches = [
                {
                    "id": camera_id,
                    "calibration_id": None,
                    "etag": None,
                    "calibration_status": None,
                },
                {"id": calibration_id, "etag": calibration_etag, "status": "draft"},
            ]

            def execute(self, statement, parameters=()):
                self.statements.append((statement, parameters))
                return self

            def fetchone(self):
                return self.fetches.pop(0)

        cursor = Cursor()
        created = create_project_upload(
            cursor,
            site_id=uuid4(),
            video_artifact_id=uuid4(),
            original_filename="first-video.mp4",
            checksum_sha256="0" * 64,
            size_bytes=100,
            mime_type="video/mp4",
            video=VideoMetadata(
                width=1920,
                height=1080,
                fps=3.75,
                frame_count=13443,
                duration_seconds=3584.8,
            ),
            created_by=uuid4(),
        )

        self.assertEqual(created.calibration_id, calibration_id)
        self.assertEqual(created.calibration_status, "draft")
        self.assertEqual(created.calibration_etag, calibration_etag)
        self.assertTrue(
            any("INSERT INTO core.calibration_version" in statement for statement, _ in cursor.statements)
        )
        self.assertTrue(
            any("UPDATE core.camera" in statement for statement, _ in cursor.statements)
        )

    def test_new_jobs_select_the_current_physical_pipeline(self) -> None:
        self.assertEqual(PIPELINE_VERSION, "full-analysis-v4-physical-no-sumo")
        self.assertEqual(
            METRIC_REGISTRY_VERSION, "2026-09-13-qualified-conflict-zones-v1"
        )

    def test_parse_ffprobe_uses_exact_stream_metadata(self) -> None:
        metadata = parse_ffprobe(
            {
                "streams": [
                    {
                        "codec_type": "video",
                        "width": 1920,
                        "height": 1080,
                        "avg_frame_rate": "30000/1001",
                        "nb_frames": "179000",
                        "duration": "5973.301667",
                        "tags": {"creation_time": "2022-07-29T04:58:08Z"},
                    }
                ],
                "format": {"duration": "5974.0"},
            }
        )
        self.assertEqual(metadata.width, 1920)
        self.assertEqual(metadata.height, 1080)
        self.assertTrue(math.isclose(metadata.fps, 30000 / 1001))
        self.assertEqual(metadata.frame_count, 179000)
        self.assertEqual(metadata.duration_seconds, 5973.301667)
        self.assertIsNotNone(metadata.captured_at)
        self.assertEqual(metadata.time_source, "container_creation_time")

    def test_parse_ffprobe_derives_frame_count_when_container_omits_it(self) -> None:
        metadata = parse_ffprobe(
            {
                "streams": [
                    {
                        "codec_type": "video",
                        "width": 640,
                        "height": 360,
                        "r_frame_rate": "25/1",
                    }
                ],
                "format": {"duration": "2.4"},
            }
        )
        self.assertEqual(metadata.frame_count, 60)
        self.assertEqual(metadata.time_source, "video_duration_only")

    def test_parse_ffprobe_rejects_unusable_video(self) -> None:
        payloads = [
            {},
            {"streams": [{"codec_type": "audio"}], "format": {"duration": 1}},
            {
                "streams": [
                    {
                        "codec_type": "video",
                        "width": 0,
                        "height": 360,
                        "avg_frame_rate": "25/1",
                        "duration": 1,
                    }
                ]
            },
        ]
        for payload in payloads:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                parse_ffprobe(payload)


if __name__ == "__main__":
    unittest.main()
