from __future__ import annotations

import math
import unittest

from ssas_api.analysis_jobs import (
    METRIC_REGISTRY_VERSION,
    PIPELINE_VERSION,
    parse_ffprobe,
)


class AnalysisJobMetadataTests(unittest.TestCase):
    def test_new_jobs_select_the_geometry_first_pipeline(self) -> None:
        self.assertEqual(PIPELINE_VERSION, "full-analysis-v3-qualified-conflict-zones")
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
