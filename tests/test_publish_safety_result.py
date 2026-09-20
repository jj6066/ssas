from pathlib import Path
import inspect
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from publish_safety_result import PUBLISHABLE_RUN_STATUSES, publish_result
from publish_fhwa_pet import publish as publish_pet
from conflict_geometry import publish_geometry


class SafetyPublisherDispatchTest(unittest.TestCase):
    def test_processing_runs_are_publishable_before_final_qa_state(self) -> None:
        self.assertEqual(
            PUBLISHABLE_RUN_STATUSES,
            frozenset({"processing", "qa_required", "approved"}),
        )

    def test_ttc_dispatch_disables_dry_run_for_pipeline_publication(self) -> None:
        connection = Mock()
        run_id = uuid4()
        result_dir = Path("/result")
        module = Mock()
        module.publish.return_value = {"status": "succeeded"}

        with patch("publish_safety_result.importlib.import_module", return_value=module):
            result = publish_result(connection, "ttc", run_id, result_dir)

        self.assertEqual(result, {"status": "succeeded"})
        module.publish.assert_called_once_with(
            connection, run_id, result_dir, dry_run=False
        )

    def test_unknown_metric_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "不支援"):
            publish_result(Mock(), "unknown", uuid4(), Path("/result"))

    def test_later_metrics_do_not_update_existing_ttc_values(self) -> None:
        self.assertNotIn(
            "UPDATE analysis.conflict_metric_value",
            inspect.getsource(publish_pet),
        )

    def test_geometry_updates_the_current_conflict_result_in_place(self) -> None:
        source = inspect.getsource(publish_geometry)
        self.assertIn("supersedes_id", source)
        self.assertIn('prior["id"]', source)
        self.assertIn("UPDATE analysis.conflict_event", source)
        self.assertNotIn("INSERT INTO analysis.conflict_event", source)


if __name__ == "__main__":
    unittest.main()
