import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from video_hls import default_hls_playlist, publish_hls_video


class VideoHlsTest(unittest.TestCase):
    def test_default_playlist_separates_case_and_video(self) -> None:
        self.assertEqual(
            default_hls_playlist(
                "songshan13",
                Path("/case/videos/songshan13-track.mp4"),
                hls_root=Path("/hls"),
            ),
            Path("/hls/songshan13/songshan13-track/index.m3u8"),
        )

    def test_publish_uses_staging_and_creates_complete_vod(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.mp4"
            source.write_bytes(b"test")
            playlist = root / "hls" / "case" / "track" / "index.m3u8"

            def fake_run(command, **_kwargs):
                segment_pattern = Path(command[command.index("-hls_segment_filename") + 1])
                generated_playlist = Path(command[-1])
                segment = segment_pattern.parent / "segment_00000.ts"
                segment.write_bytes(b"segment")
                generated_playlist.write_text(
                    "#EXTM3U\n#EXT-X-PLAYLIST-TYPE:VOD\n"
                    "#EXTINF:1.0,\nsegment_00000.ts\n#EXT-X-ENDLIST\n",
                    encoding="utf-8",
                )
                return type("Completed", (), {"returncode": 0, "stderr": ""})()

            with patch("video_hls.shutil.which", return_value="/usr/bin/ffmpeg"), patch(
                "video_hls.subprocess.run", side_effect=fake_run
            ):
                result = publish_hls_video(source, playlist)

            self.assertTrue(playlist.is_file())
            self.assertTrue((playlist.parent / "segment_00000.ts").is_file())
            self.assertEqual(result["segments"], 1)

    def test_failed_transcode_preserves_existing_stream(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.mp4"
            source.write_bytes(b"test")
            playlist = root / "hls" / "case" / "track" / "index.m3u8"
            playlist.parent.mkdir(parents=True)
            playlist.write_text("old", encoding="utf-8")

            failed = type("Completed", (), {"returncode": 1, "stderr": "failure"})()
            with patch("video_hls.shutil.which", return_value="/usr/bin/ffmpeg"), patch(
                "video_hls.subprocess.run", return_value=failed
            ):
                with self.assertRaises(RuntimeError):
                    publish_hls_video(source, playlist, force=True)

            self.assertEqual(playlist.read_text(encoding="utf-8"), "old")


if __name__ == "__main__":
    unittest.main()
