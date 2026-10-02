import unittest
import hashlib
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch
from uuid import uuid4

from full_analysis import (
    CONFLICT_POINT_GEOMETRY_ORDER,
    CONFLICT_POINT_METHOD,
    Pipeline,
    SAFETY_ANALYSIS_METHODS,
    has_current_conflict_point_policy,
    run_full_analysis,
    load_pipeline_context,
)
from fhwa_drac import METHOD as DRAC_METHOD
from fhwa_mdrac import METHOD as MDRAC_METHOD
from fhwa_pet import METHOD as PET_METHOD
from fhwa_ppet import METHOD as PPET_METHOD
from fhwa_ttc import METHOD as TTC_METHOD
from video_br import METHOD as BR_METHOD
from video_sgap import METHOD as SGAP_METHOD
from video_tgap import METHOD as TGAP_METHOD


class FullAnalysisEntrypointTest(unittest.TestCase):
    def test_missing_system_path_fails_instead_of_using_another_data_directory(self):
        calibration_id = uuid4()
        row = {"project_calibration_id":calibration_id,"calibration_id":calibration_id,
               "aerialmap_relative_path":"maps/other.jpg"}
        for missing in ("root_path","trans_directory"):
            with self.subTest(missing=missing):
                connection = MagicMock()
                configuration = [{"config_key":key,"value":value} for key,value in
                                 (("root_path","/another/data"),("trans_directory","cases"))
                                 if key != missing]
                connection.execute.side_effect = [
                    SimpleNamespace(fetchone=lambda: row),
                    SimpleNamespace(fetchall=lambda: configuration)]
                with self.assertRaisesRegex(ValueError,missing):
                    load_pipeline_context(connection,uuid4(),analysis_root=Path("/analysis"))

    def test_media_replacement_keeps_existing_artifact_id_and_updates_checksum(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / "tracking.mp4"
            content = b"verified media replacement"
            video.write_bytes(content)
            pipeline = object.__new__(Pipeline)
            pipeline.run_id = uuid4()
            pipeline.context = SimpleNamespace(data_root=root)
            connection = MagicMock()
            artifact_id = uuid4()
            connection.execute.return_value.fetchone.return_value = {"id":artifact_id}
            result = pipeline._register_artifact(
                connection,video,"tracking_overlay_video","track_oc",
                metadata={"id_source":"flag","valid_only":True},replace_current=True)
            self.assertEqual(result,artifact_id)
            self.assertEqual(connection.execute.call_count,2)
            update_query,values = connection.execute.call_args.args
            self.assertIn("UPDATE storage.artifact",update_query)
            self.assertEqual(values[0],hashlib.sha256(content).hexdigest())
            self.assertEqual(values[1],len(content))
            self.assertEqual(values[-1],artifact_id)

    def test_verified_video_runs_after_verify_even_when_verify_already_complete(self):
        pipeline = object.__new__(Pipeline)
        pipeline.run_id = uuid4()
        pipeline.stage_complete = Mock(return_value=False)
        calls = []
        pipeline.python_command = Mock(side_effect=lambda *args: calls.append(args[0]))
        pipeline.verified_tracking_video = Mock(side_effect=lambda: calls.append("render"))
        pipeline.verify_tracks()
        self.assertEqual(calls, ["verify.py", "render"])
        calls.clear()
        pipeline.stage_complete.return_value = True
        pipeline.verify_tracks()
        self.assertEqual(calls, ["render"])

    def test_audit_accepts_zone_independent_conflict_point_policy(self) -> None:
        self.assertTrue(
            has_current_conflict_point_policy(
                {
                    "conflict_point_method": CONFLICT_POINT_METHOD,
                    "coordinate_reference": "canonical_vehicle_pose_v3",
                    "conflict_point_tolerance_m": 1.0,
                    "conflict_zone_dependency": False,
                    "geometry_calculation_order": CONFLICT_POINT_GEOMETRY_ORDER,
                }
            )
        )

    def test_audit_rejects_conflict_zone_dependent_policy(self) -> None:
        self.assertFalse(
            has_current_conflict_point_policy(
                {
                    "conflict_point_method": CONFLICT_POINT_METHOD,
                    "coordinate_reference": "canonical_vehicle_pose_v3",
                    "conflict_point_tolerance_m": 1.0,
                    "conflict_zone_dependency": True,
                    "geometry_calculation_order": CONFLICT_POINT_GEOMETRY_ORDER,
                }
            )
        )

    def test_run_full_analysis_constructs_and_runs_one_pipeline(self) -> None:
        run_id = uuid4()
        analysis_root = Path("/analysis")
        python = Path("/python")
        hls_root = Path("/hls")
        heartbeat = Mock()
        expected = {"run_id": str(run_id), "status": "qa_required"}

        with patch("full_analysis.Pipeline") as pipeline_class:
            pipeline_class.return_value.run.return_value = expected
            result = run_full_analysis(
                run_id,
                analysis_root=analysis_root,
                python=python,
                hls_root=hls_root,
                heartbeat=heartbeat,
            )

        pipeline_class.assert_called_once_with(
            run_id,
            analysis_root=analysis_root,
            python=python,
            hls_root=hls_root,
            heartbeat=heartbeat,
        )
        pipeline_class.return_value.run.assert_called_once_with()
        self.assertIs(result, expected)


class AutomaticTimeBasisTest(unittest.TestCase):
    def _pipeline(self, *, captured_at):
        pipeline = object.__new__(Pipeline)
        pipeline.dsn = "test-dsn"
        pipeline.password = None
        pipeline.context = SimpleNamespace(
            video_asset_id=uuid4(),
            created_by=uuid4(),
            frame_count=301,
            duration_seconds=10.0,
            fps=30.0,
            captured_at=captured_at,
            uploaded_at=datetime(2026, 9, 15, 3, 0, tzinfo=timezone.utc),
        )
        return pipeline

    def test_creates_capture_metadata_basis_when_absent(self) -> None:
        pipeline = self._pipeline(
            captured_at=datetime(2026, 9, 15, 2, 0, tzinfo=timezone.utc)
        )
        connection = MagicMock()
        transaction = MagicMock()
        transaction.__enter__.return_value = None
        transaction.__exit__.return_value = None
        connection.transaction.return_value = transaction
        connection.execute.side_effect = [
            SimpleNamespace(fetchone=Mock(return_value={"locked": 1})),
            SimpleNamespace(fetchone=Mock(return_value=None)),
            SimpleNamespace(fetchone=Mock(return_value={"version": 1})),
            SimpleNamespace(fetchone=Mock(return_value={
                "id": uuid4(),
                "source_kind": "container_capture_interval",
                "mapping_kind": "linear_interval",
            })),
        ]
        context = MagicMock()
        context.__enter__.return_value = connection

        with patch("full_analysis._connect", return_value=context):
            result = pipeline._ensure_container_time_basis()

        self.assertEqual(result["source_kind"], "container_capture_interval")
        insert_args = connection.execute.call_args_list[-1].args[1]
        self.assertEqual(insert_args[2], "container_capture_interval")
        self.assertEqual(insert_args[3], pipeline.context.captured_at)
        self.assertEqual(insert_args[4], pipeline.context.captured_at.replace(second=10))

    def test_uses_upload_origin_when_capture_metadata_is_absent(self) -> None:
        pipeline = self._pipeline(captured_at=None)
        connection = MagicMock()
        transaction = MagicMock()
        transaction.__enter__.return_value = None
        transaction.__exit__.return_value = None
        connection.transaction.return_value = transaction
        current = {"id": uuid4(), "source_kind": "container_upload_interval", "mapping_kind": "linear_interval"}
        connection.execute.side_effect = [
            SimpleNamespace(fetchone=Mock(return_value={"locked": 1})),
            SimpleNamespace(fetchone=Mock(return_value=current)),
        ]
        context = MagicMock()
        context.__enter__.return_value = connection

        with patch("full_analysis._connect", return_value=context):
            result = pipeline._ensure_container_time_basis()

        self.assertEqual(result, current)
        self.assertEqual(connection.execute.call_count, 2)


class FullAnalysisManifestHelpersTest(unittest.TestCase):
    def test_artifact_types_are_mapped_to_manifest_contract(self) -> None:
        self.assertEqual(
            Pipeline._manifest_artifact_type("tracking_overlay_video"),
            "tracking_video",
        )
        self.assertEqual(
            Pipeline._manifest_artifact_type("analysis_report_pdf"),
            "report_pdf",
        )
        self.assertEqual(
            Pipeline._manifest_artifact_type("analysis_report_docx"),
            "other",
        )

    def test_pipeline_stages_are_mapped_to_manifest_contract(self) -> None:
        self.assertEqual(Pipeline._manifest_artifact_stage("project_upload"), "upload")
        self.assertEqual(Pipeline._manifest_artifact_stage("physical_kinematics"), "kinematics")
        self.assertEqual(Pipeline._manifest_artifact_stage("conflict_geometry"), "conflicts")
        self.assertEqual(Pipeline._manifest_artifact_stage("report_artifacts"), "report")

    def test_manifest_timestamp_is_timezone_aware(self) -> None:
        value = Pipeline._manifest_time(
            datetime(2026, 9, 9, 1, 2, 3, tzinfo=timezone.utc)
        )
        self.assertEqual(value, "2026-09-09T01:02:03+00:00")


class FullAnalysisSafetyPipelineTest(unittest.TestCase):
    def pipeline(self) -> Pipeline:
        value = object.__new__(Pipeline)
        value.run_id = uuid4()
        value.context = SimpleNamespace(fps=25.0, grid_meters=0.03)
        value.safety_directory = Path("/run/safety/fhwa-video-obb-v1")
        value.normalized_csv = value.safety_directory / "normalized-tracks.csv"
        value.physical_kinematics_csv = (
            value.safety_directory / "physical-kinematics.csv"
        )
        value.conflict_zone_directory = value.safety_directory / "conflict-zones"
        value.force_new_safety_versions = True
        value.dsn = "test-dsn"
        value.password = None
        value.stage_complete = Mock(return_value=False)
        value._export_normalized_tracks = Mock()
        value._export_physical_kinematics = Mock(
            return_value={
                "time_basis_id": "11111111-1111-4111-8111-111111111111",
                "physical_track_run_id": "22222222-2222-4222-8222-222222222222",
                "physical_kinematics_run_id": "33333333-3333-4333-8333-333333333333",
            }
        )
        value._compute_safety_result = Mock()
        value._publish_safety_result = Mock()
        value._current_conflict_matches_physical_source = Mock(return_value=True)
        value._current_zone_matches_physical_source = Mock(return_value=True)
        value._current_conflict_policy_available = Mock(return_value=True)
        value._current_metric_available = Mock(return_value=True)
        value.python_command = Mock()
        return value

    def test_method_registry_matches_the_selected_calculators(self) -> None:
        self.assertEqual(
            {key: value[1] for key, value in SAFETY_ANALYSIS_METHODS.items()},
            {
                "ttc": TTC_METHOD,
                "pet": PET_METHOD,
                "ppet": PPET_METHOD,
                "sgap": SGAP_METHOD,
                "tgap": TGAP_METHOD,
                "drac": DRAC_METHOD,
                "mdrac": MDRAC_METHOD,
                "br": BR_METHOD,
            },
        )

    def test_ttc_entry_uses_vehicle_center_results_then_geometry(self) -> None:
        pipeline = self.pipeline()
        connection = Mock()
        connection.execute.return_value.fetchone.return_value = {"total": 3}
        context = MagicMock()
        context.__enter__.return_value = connection

        with patch("full_analysis._connect", return_value=context):
            total = pipeline.ttc_and_geometry()

        self.assertEqual(total, 3)
        self.assertEqual(
            pipeline._compute_safety_result.call_args.args[:2],
            ("fhwa_ttc.py", pipeline.safety_directory / "ttc"),
        )
        self.assertEqual(
            pipeline._compute_safety_result.call_args.args[3:5],
            ("--normalized-csv", pipeline.physical_kinematics_csv),
        )
        pipeline._export_physical_kinematics.assert_called_once_with()
        pipeline._export_normalized_tracks.assert_not_called()
        pipeline._publish_safety_result.assert_called_once_with(
            "ttc", pipeline.safety_directory / "ttc"
        )
        self.assertEqual(
            pipeline.python_command.call_args_list[0].args,
            (
                "conflict_zones.py",
                "--run-id",
                str(pipeline.run_id),
                "--output-dir",
                pipeline.conflict_zone_directory,
                "--spatial-tolerance",
                "1.0",
            ),
        )
        self.assertEqual(
            pipeline.python_command.call_args_list[1].args,
            (
                "conflict_geometry.py",
                "--run-id",
                str(pipeline.run_id),
                "--tolerance",
                "1.0",
            ),
        )

    def test_resumed_pipeline_restores_durable_safety_audit_inputs(self) -> None:
        pipeline = self.pipeline()

        pipeline._ensure_safety_audit_inputs()

        pipeline._export_normalized_tracks.assert_called_once_with()
        pipeline._export_physical_kinematics.assert_called_once_with()

    def test_completed_legacy_candidate_is_recomputed_from_physical_source(self) -> None:
        pipeline = self.pipeline()
        pipeline.force_new_safety_versions = False
        pipeline.stage_complete.return_value = True
        pipeline._current_conflict_matches_physical_source.return_value = False
        connection = Mock()
        connection.execute.return_value.fetchone.return_value = {"total": 2}
        context = MagicMock()
        context.__enter__.return_value = connection

        with patch("full_analysis._connect", return_value=context):
            total = pipeline.ttc_and_geometry()

        self.assertEqual(total, 2)
        pipeline._compute_safety_result.assert_called_once()
        pipeline._publish_safety_result.assert_called_once_with(
            "ttc", pipeline.safety_directory / "ttc"
        )

    def test_remaining_metrics_use_latest_video_obb_dependency_order(self) -> None:
        pipeline = self.pipeline()
        pipeline._latest_conflict_version = Mock(return_value=6)

        pipeline.remaining_metrics()

        self.assertEqual(
            [call.args[0] for call in pipeline._compute_safety_result.call_args_list],
            [
                "video_sgap.py",
                "video_tgap.py",
                "fhwa_drac.py",
                "fhwa_mdrac.py",
                "video_br.py",
            ],
        )
        self.assertEqual(
            [call.args[0] for call in pipeline._publish_safety_result.call_args_list],
            ["sgap", "tgap", "drac", "mdrac", "br"],
        )
        calls = {
            call.args[0]: call
            for call in pipeline._compute_safety_result.call_args_list
        }
        for metric in (
            "video_sgap.py", "video_tgap.py", "fhwa_drac.py",
            "fhwa_mdrac.py", "video_br.py",
        ):
            source_index = calls[metric].args.index("--normalized-csv") + 1
            self.assertEqual(
                calls[metric].args[source_index],
                pipeline.physical_kinematics_csv,
            )
        pipeline._export_physical_kinematics.assert_called_once_with()
        pipeline._export_normalized_tracks.assert_not_called()
        self.assertIn("--sgap-result-dir", calls["fhwa_drac.py"].args)
        self.assertIn("--sgap-result-dir", calls["fhwa_mdrac.py"].args)
        for call in pipeline._compute_safety_result.call_args_list:
            if call.args[0] != "video_tgap.py":
                self.assertIn("--source-conflict-version", call.args)
                self.assertIn("6", call.args)

    def test_pet_and_ppet_use_the_same_physical_pose_source(self) -> None:
        pipeline = self.pipeline()
        pipeline._latest_conflict_version = Mock(return_value=1)

        pipeline.pet_and_ppet(40)

        calls = {
            call.args[0]: call
            for call in pipeline._compute_safety_result.call_args_list
        }
        pet_source_index = calls["fhwa_pet.py"].args.index("--normalized-csv") + 1
        ppet_source_index = calls["fhwa_ppet.py"].args.index("--normalized-csv") + 1
        self.assertEqual(
            calls["fhwa_pet.py"].args[pet_source_index],
            pipeline.physical_kinematics_csv,
        )
        self.assertEqual(
            calls["fhwa_ppet.py"].args[ppet_source_index],
            pipeline.physical_kinematics_csv,
        )
        pipeline._export_physical_kinematics.assert_called_once_with()
        pipeline._export_normalized_tracks.assert_not_called()


if __name__ == "__main__":
    unittest.main()
