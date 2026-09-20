import unittest

from candidate_descriptions import build_description
from ssas_api.conflict_description import refresh_qa_lines


def _event() -> dict:
    return {
        "severity": "critical",
        "critical_time_seconds": 491.733333,
        "ego_vehicle_id": 87,
        "foe_vehicle_id": 84,
        "qa_status": "needs_review",
        "ttc_resolution_seconds": 0.1,
        "quality_flags": ["ttc_below_method_resolution"],
        "ttc_source": {
            "physical_gap_m": 0.07,
            "closing_speed_mps": 1.281,
        },
        "metrics": {
            "TTC": {"value": 0.0546448},
            "SGAP": {"value": 0.07},
            "TGAP": {"value": 0.0546448},
            "DRAC": {"value": 11.72115},
            "MDRAC": {"value": 11.65266},
            "BR": {"value": 1.353748},
        },
        "pet": {"applicability": "geometry_invalid", "pet_seconds": None},
        "ppet": {
            "applicability": "geometry_invalid",
            "minimum_ppet_seconds": None,
        },
        "geometry": {
            "valid": False,
            "minimum_path_separation_m": 7.013909,
            "tolerance_m": 1.0,
        },
    }


class CandidateDescriptionTest(unittest.TestCase):
    def test_build_description_is_short_deterministic_and_affirmative(self):
        description = build_description(_event())
        self.assertEqual(len(description.splitlines()), 9)
        self.assertIn("TTC 按照 0.070 ÷ 1.281 計算，結果為 0.055 秒。", description)
        self.assertIn("SGAP 0.070 m＝前車車尾位置－後車車頭位置", description)
        self.assertIn("TGAP 0.055 秒＝SGAP÷後車速度", description)
        self.assertIn("DRAC 11.721 m/s²＝接近速度²÷(2×SGAP)", description)
        self.assertIn("BR 1.354 m/s²＝速度下降量÷時間", description)
        self.assertIn("PET 對本事件不適用", description)
        self.assertIn("最近距離為 7.014 m", description)
        self.assertTrue(description.endswith("本事件不屬於最終有效衝突。"))
        self.assertTrue(all(word not in description for word in ("可能", "疑似", "推測")))

    def test_qa_refresh_only_replaces_qa_and_conclusion_lines(self):
        original = build_description(_event())
        refreshed = refresh_qa_lines(
            original,
            geometry_valid=False,
            qa_status="rejected",
        )
        self.assertIn("TTC 按照 0.070 ÷ 1.281 計算", refreshed)
        self.assertIn("人工審查已排除本事件。", refreshed)
        self.assertNotIn("品質旗標要求人工複核", refreshed)
        self.assertTrue(refreshed.endswith("本事件不屬於最終有效衝突。"))

    def test_geometry_valid_non_rejected_event_is_effective(self):
        event = _event()
        event["geometry"] = {
            "valid": True,
            "path_separation_m": 0.25,
            "tolerance_m": 1.0,
        }
        event["qa_status"] = "approved"
        description = build_description(event)
        self.assertIn("本事件通過 conflict-point 幾何驗證。", description)
        self.assertTrue(description.endswith("本事件屬於最終有效衝突。"))


if __name__ == "__main__":
    unittest.main()
