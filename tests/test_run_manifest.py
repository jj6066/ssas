import copy
import unittest
from pathlib import Path

from validate_run_manifest import load_json, validate_manifest


TEST_ROOT = Path(__file__).resolve().parent
ROOT = (
    TEST_ROOT.parent / "aerialdata"
    if TEST_ROOT.name == "tests"
    else TEST_ROOT
)
SCHEMA = load_json(ROOT / "contracts" / "run-manifest.schema.json")
EXAMPLE = load_json(ROOT / "examples" / "run-manifest.songshan13.example.json")


class RunManifestSchemaTest(unittest.TestCase):
    def test_example_is_valid(self) -> None:
        self.assertEqual(validate_manifest(EXAMPLE, SCHEMA), [])

    def test_absolute_storage_key_is_rejected(self) -> None:
        manifest = copy.deepcopy(EXAMPLE)
        manifest["artifacts"][0]["storage_key"] = "/home/worker/aerialmap.jpg"
        errors = validate_manifest(manifest, SCHEMA)
        self.assertTrue(any("storage_key" in error for error in errors), errors)

    def test_unknown_top_level_field_is_rejected(self) -> None:
        manifest = copy.deepcopy(EXAMPLE)
        manifest["local_database_path"] = "/tmp/case.db"
        errors = validate_manifest(manifest, SCHEMA)
        self.assertTrue(any("local_database_path" in error for error in errors), errors)

    def test_invalid_ratio_is_rejected(self) -> None:
        manifest = copy.deepcopy(EXAMPLE)
        manifest["record_sets"][0]["interpolation_ratio"] = 1.1
        errors = validate_manifest(manifest, SCHEMA)
        self.assertTrue(any("interpolation_ratio" in error for error in errors), errors)

    def test_bad_timestamp_is_rejected(self) -> None:
        manifest = copy.deepcopy(EXAMPLE)
        manifest["generated_at"] = "yesterday"
        errors = validate_manifest(manifest, SCHEMA)
        self.assertTrue(any("generated_at" in error for error in errors), errors)

    def test_duplicate_stage_is_rejected(self) -> None:
        manifest = copy.deepcopy(EXAMPLE)
        manifest["stages"].append(copy.deepcopy(manifest["stages"][0]))
        errors = validate_manifest(manifest, SCHEMA)
        self.assertTrue(any("duplicate name 'geocord'" in error for error in errors), errors)

    def test_aerial_replay_stage_and_video_artifact_are_valid(self) -> None:
        manifest = copy.deepcopy(EXAMPLE)
        stage = copy.deepcopy(manifest["stages"][1])
        stage.update({"name": "aerial_replay", "sequence": 7})
        manifest["stages"].append(stage)
        artifact = copy.deepcopy(manifest["artifacts"][0])
        artifact.update({
            "artifact_id": "aerial-replay-video-1",
            "type": "aerial_replay_video",
            "stage": "aerial_replay",
            "storage_key": "hls/site/run/aerial-replay.mp4",
            "mime": "video/mp4",
        })
        manifest["artifacts"].append(artifact)
        self.assertEqual(validate_manifest(manifest, SCHEMA), [])

    def test_approved_run_requires_approved_qa(self) -> None:
        manifest = copy.deepcopy(EXAMPLE)
        manifest["status"] = "approved"
        errors = validate_manifest(manifest, SCHEMA)
        self.assertTrue(any("qa" in error for error in errors), errors)


if __name__ == "__main__":
    unittest.main()
