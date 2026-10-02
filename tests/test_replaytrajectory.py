from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from replaytrajectory import (
    infer_step_length,
    parse_lane,
    parse_xrandr_screen_geometry,
    polyline_midpoint,
    read_timesteps,
    stable_id_label,
    Timestep,
    replay,
)


class ReplayTrajectoryTest(unittest.TestCase):
    def test_gui_keeps_selected_settings_without_overriding_case_geometry(self) -> None:
        traci = MagicMock()
        traci.vehicle.getIDList.return_value = []
        settings = Path("/cases/other/gui.xml")
        with patch("replaytrajectory.import_traci", return_value=traci):
            result = replay(Path("/cases/other/network.xml"), [Timestep(0.0, ())],
                            step_length=0.2, gui=True, gui_settings=settings,
                            maximize_window=False, delay=0.0, match_threshold=100.0,
                            fcd_output=None, verbose=False)
        command = traci.start.call_args.args[0]
        self.assertEqual(command[command.index("--gui-settings-file")+1], str(settings))
        traci.gui.setBoundary.assert_not_called()
        traci.gui.setSchema.assert_not_called()
        self.assertEqual(result["steps"], 1)
        traci.close.assert_called_once()

    def test_reads_fcd_and_derives_edge_lane_and_step(self) -> None:
        xml = """<?xml version="1.0"?>
<fcd-export>
  <timestep time="0.000000">
    <vehicle id="veh_1" x="3.0" y="7.0" angle="180" type="passenger"
             speed="4.0" lane="road_down_2" pos="5.0"/>
  </timestep>
  <timestep time="0.266667"/>
</fcd-export>
"""
        with tempfile.TemporaryDirectory() as directory:
            trajectory = Path(directory) / "case.fcd.xml"
            trajectory.write_text(xml, encoding="utf-8")
            timesteps = read_timesteps(trajectory)

        self.assertEqual(len(timesteps), 2)
        self.assertAlmostEqual(infer_step_length(timesteps), 0.266667)
        state = timesteps[0].vehicles[0]
        self.assertEqual((state.edge_id, state.lane_index), ("road_down", 2))
        self.assertEqual((state.x, state.y, state.speed), (3.0, 7.0, 4.0))

    def test_lane_parser_rejects_missing_index(self) -> None:
        with self.assertRaisesRegex(ValueError, "解析"):
            parse_lane("down")

    def test_stable_id_label_removes_internal_prefix(self) -> None:
        self.assertEqual(stable_id_label("veh_123"), "123")
        self.assertEqual(stable_id_label("custom"), "custom")

    def test_polyline_midpoint_uses_distance_not_vertex_count(self) -> None:
        x, y, angle = polyline_midpoint(((0.0, 0.0), (0.0, 2.0), (0.0, 10.0)))
        self.assertAlmostEqual(x, 0.0)
        self.assertAlmostEqual(y, 5.0)
        self.assertAlmostEqual(angle, 0.0)

    def test_parses_primary_xrandr_screen_geometry(self) -> None:
        output = (
            "Screen 0: minimum 8 x 8, current 1920 x 1080, "
            "maximum 32767 x 32767\n"
            "HDMI-1 connected primary 1920x1080+0+0 (normal)\n"
        )
        self.assertEqual(
            parse_xrandr_screen_geometry(output), (1920, 1080, 0, 0)
        )
        self.assertIsNone(parse_xrandr_screen_geometry("Can't open display"))

    def test_xrandr_geometry_falls_back_to_complete_desktop(self) -> None:
        output = "Screen 0: current 3840 x 1080, maximum 32767 x 32767\n"
        self.assertEqual(
            parse_xrandr_screen_geometry(output), (3840, 1080, 0, 0)
        )


if __name__ == "__main__":
    unittest.main()
