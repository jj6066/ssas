import unittest

from fastapi import FastAPI
from pydantic import ValidationError

from ssas_api.conflict_routes import (
    CONFLICT_POINT_TOLERANCE_M,
    ConflictQaReviewRequest,
    _conflict_zone_filter_clauses,
    _conflict_totals,
    _event_filter_clauses,
    _matches_event_filters,
    _physical_kinematics_run_id,
    _published_conflict_point,
    _predicted_collision_point,
    _qa_decision,
    _review_geometry_valid,
    _uses_predicted_collision_positions,
    _validate_conflict_point,
    register_conflict_routes,
)


def current_user():
    return {"id": "test-user"}


class ConflictRouteSchemaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = FastAPI()
        register_conflict_routes(app, None, current_user, None)
        cls.schema = app.openapi()

    def test_manual_qa_route_is_patch_and_authenticated(self):
        operation = self.schema["paths"][
            "/api/runs/{run_id}/conflicts/{event_id}/qa"
        ]["patch"]
        parameter_names = {
            parameter["name"] for parameter in operation.get("parameters", [])
        }
        self.assertNotIn("user", parameter_names)
        self.assertIn("requestBody", operation)

    def test_conflict_zone_route_is_read_only_authenticated_and_searchable(self):
        operation = self.schema["paths"][
            "/api/runs/{run_id}/conflict-zones"
        ]["get"]
        parameter_names = {
            parameter["name"] for parameter in operation.get("parameters", [])
        }
        self.assertNotIn("user", parameter_names)
        self.assertTrue(
            {
                "run_id",
                "zone_number",
                "vehicle_id",
                "geometry_kind",
                "measurement_status",
                "limit",
                "offset",
            }.issubset(parameter_names)
        )

    def test_conflict_zone_filters_include_vehicle_pair_membership(self):
        clauses, parameters = _conflict_zone_filter_clauses(
            "zone-run-id",
            zone_number=99,
            vehicle_id=113,
            geometry_kind="shared_corridor_zone",
            measurement_status="stable",
        )
        self.assertEqual(
            clauses[:4],
            [
                "zone.conflict_zone_run_id=%s",
                "zone.zone_number=%s",
                "zone.geometry_kind=%s",
                "zone.measurement_status=%s",
            ],
        )
        self.assertIn("vehicle_observation.vehicle_1_id=%s", clauses[4])
        self.assertIn("vehicle_observation.vehicle_2_id=%s", clauses[4])
        self.assertEqual(
            parameters,
            [
                "zone-run-id",
                99,
                "shared_corridor_zone",
                "stable",
                113,
                113,
            ],
        )

    def test_conflict_point_tolerance_is_one_meter(self):
        self.assertEqual(CONFLICT_POINT_TOLERANCE_M, 1.0)

    def test_conflict_point_validation_reports_versioned_tolerance(self):
        result = _validate_conflict_point({}, {}, tolerance_m=0.75)
        self.assertFalse(result["valid"])
        self.assertEqual(result["tolerance_m"], 0.75)

    def test_fhwa_predicted_position_is_not_revalidated_as_observed_point(self):
        analysis = {"parameters": {"position_semantics": "predicted_collision_position"}}
        self.assertTrue(_uses_predicted_collision_positions(analysis))
        result = _predicted_collision_point({"aerial_x": 12.5, "aerial_y": 18.0})
        self.assertIsNone(result["valid"])
        self.assertEqual((result["x"], result["y"]), (12.5, 18.0))

    def test_published_observed_geometry_takes_precedence_over_inherited_seed_semantics(self):
        analysis = {
            "parameters": {
                "position_semantics": "predicted_collision_position",
                "conflict_point_method": "observed_polyline_closest_approach_v1",
            },
        }
        self.assertFalse(_uses_predicted_collision_positions(analysis))

    def test_published_geometry_is_reused_without_api_recalculation(self):
        result = {
            "valid": True,
            "method": "observed_polyline_closest_approach_v1",
            "x": 12.5,
            "y": 18.0,
            "path_separation_m": 0.4,
            "tolerance_m": 1.0,
        }
        point = {"metadata": {"conflict_point_geometry": result}}
        self.assertEqual(_published_conflict_point(point), result)
        self.assertIsNone(_published_conflict_point({"metadata": {}}))

    def test_review_geometry_ignores_pet_geometry_validity(self):
        analysis = {
            "parameters": {
                "conflict_point_method": "observed_polyline_closest_approach_v1",
                "conflict_point_tolerance_m": 1.0,
            },
        }
        event = {
            "geometry_valid": True,
            "metadata": {
                "conflict_point_geometry": {
                    "valid": False,
                    "reason": "path_separation_exceeds_tolerance",
                    "path_separation_m": 1.2,
                },
            },
        }
        self.assertFalse(_review_geometry_valid(event, analysis))

        event["geometry_valid"] = False
        event["metadata"]["conflict_point_geometry"]["valid"] = True
        self.assertTrue(_review_geometry_valid(event, analysis))

    def test_physical_kinematics_lineage_comes_from_analysis_parameters(self):
        analysis = {
            "kinematics_run_id": None,
            "parameters": {
                "physical_kinematics_run_id": "33333333-3333-4333-8333-333333333333",
            },
        }
        self.assertEqual(
            _physical_kinematics_run_id(analysis),
            "33333333-3333-4333-8333-333333333333",
        )

    def test_default_event_filter_excludes_rejected(self):
        clauses, parameters = _event_filter_clauses(
            "analysis-id",
            severity=None,
            qa_status=None,
            encounter_type=None,
        )
        self.assertIn("event.qa_status<>'rejected'", clauses)
        self.assertEqual(parameters, ["analysis-id"])
        self.assertTrue(
            _matches_event_filters(
                {"qa_status": "approved"},
                severity=None,
                qa_status=None,
                encounter_type=None,
            )
        )
        self.assertFalse(
            _matches_event_filters(
                {"qa_status": "rejected"},
                severity=None,
                qa_status=None,
                encounter_type=None,
            )
        )

    def test_rejected_filter_explicitly_returns_rejected(self):
        clauses, parameters = _event_filter_clauses(
            "analysis-id",
            severity=None,
            qa_status="rejected",
            encounter_type=None,
        )
        self.assertIn("event.qa_status=%s", clauses)
        self.assertNotIn("event.qa_status<>'rejected'", clauses)
        self.assertEqual(parameters, ["analysis-id", "rejected"])
        self.assertTrue(
            _matches_event_filters(
                {"qa_status": "rejected"},
                severity=None,
                qa_status="rejected",
                encounter_type=None,
            )
        )

    def test_conflict_totals_keep_candidates_and_only_subtract_valid_rejections(self):
        totals = _conflict_totals([
            {"qa_status": "pending", "conflict_point": {"valid": True}},
            {"qa_status": "rejected", "conflict_point": {"valid": True}},
            {"qa_status": "rejected", "conflict_point": {"valid": False}},
            {"qa_status": "approved", "conflict_point": {"valid": False}},
        ])
        self.assertEqual(totals["candidate_total"], 4)
        self.assertEqual(totals["geometry_valid_total"], 2)
        self.assertEqual(totals["rejected_total"], 2)
        self.assertEqual(totals["rejected_valid_total"], 1)
        self.assertEqual(totals["effective_total"], 1)

    def test_qa_status_maps_to_review_decision(self):
        self.assertEqual(_qa_decision("approved"), "approved")
        self.assertEqual(_qa_decision("rejected"), "rejected")
        self.assertEqual(_qa_decision("needs_review"), "changes_requested")

    def test_pending_is_not_a_manual_decision(self):
        with self.assertRaises(ValidationError):
            ConflictQaReviewRequest(qa_status="pending")

    def test_review_note_is_bounded(self):
        with self.assertRaises(ValidationError):
            ConflictQaReviewRequest(qa_status="approved", note="x" * 1001)


if __name__ == "__main__":
    unittest.main()
