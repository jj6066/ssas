from pathlib import Path
import sys
import unittest
from unittest.mock import ANY, MagicMock, Mock, patch
from uuid import uuid4


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ANALYSIS_ROOT = PROJECT_ROOT / "aerialdata"
sys.path.insert(0, str(PROJECT_ROOT / "workers"))

import full_analysis_worker as worker  # noqa: E402


class FullAnalysisWorkerEntrypointTest(unittest.TestCase):
    def test_entrypoint_resolves_the_canonical_pipeline_function(self) -> None:
        entrypoint = worker._entrypoint(ANALYSIS_ROOT)

        self.assertEqual(entrypoint.__module__, "full_analysis")
        self.assertEqual(entrypoint.__name__, "run_full_analysis")

    def test_process_job_invokes_pipeline_and_publishes_success(self) -> None:
        job = {"id": uuid4(), "run_id": uuid4(), "previous_status": "queued"}
        expected = {"run_id": str(job["run_id"]), "status": "qa_required"}
        pipeline_entrypoint = Mock(return_value=expected)
        connection = MagicMock()
        connection_context = MagicMock()
        connection_context.__enter__.return_value = connection

        with (
            patch.object(worker, "_entrypoint", return_value=pipeline_entrypoint),
            patch.object(worker, "connect", return_value=connection_context),
            patch.object(worker, "recover_interrupted") as recover_interrupted,
            patch.object(worker, "complete_job") as complete_job,
            patch.object(worker, "fail_job") as fail_job,
        ):
            succeeded = worker.process_job(
                job,
                worker_id="test-worker",
                dsn="test-dsn",
                password=None,
                analysis_root=ANALYSIS_ROOT,
                python=Path("/python"),
                hls_root=Path("/hls"),
            )

        self.assertTrue(succeeded)
        recover_interrupted.assert_called_once_with(connection, job)
        pipeline_entrypoint.assert_called_once_with(
            job["run_id"],
            analysis_root=ANALYSIS_ROOT,
            python=Path("/python"),
            hls_root=Path("/hls"),
            heartbeat=ANY,
        )
        self.assertTrue(callable(pipeline_entrypoint.call_args.kwargs["heartbeat"]))
        complete_job.assert_called_once_with(
            connection, job, "test-worker", expected
        )
        fail_job.assert_not_called()

    def test_process_job_publishes_pipeline_failure(self) -> None:
        job = {"id": uuid4(), "run_id": uuid4(), "previous_status": "queued"}
        pipeline_error = RuntimeError("pipeline failed")
        connection = MagicMock()
        connection_context = MagicMock()
        connection_context.__enter__.return_value = connection

        with (
            patch.object(
                worker,
                "_entrypoint",
                return_value=Mock(side_effect=pipeline_error),
            ),
            patch.object(worker, "connect", return_value=connection_context),
            patch.object(worker, "recover_interrupted"),
            patch.object(worker, "complete_job") as complete_job,
            patch.object(worker, "fail_job") as fail_job,
        ):
            succeeded = worker.process_job(
                job,
                worker_id="test-worker",
                dsn="test-dsn",
                password=None,
                analysis_root=ANALYSIS_ROOT,
                python=Path("/python"),
                hls_root=Path("/hls"),
            )

        self.assertFalse(succeeded)
        complete_job.assert_not_called()
        fail_job.assert_called_once_with(
            connection, job, "test-worker", pipeline_error
        )


if __name__ == "__main__":
    unittest.main()
