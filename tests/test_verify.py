import unittest
from unittest.mock import MagicMock, patch
from uuid import UUID

import numpy as np

from verify import (
    Match,
    PostgresVerifyContext,
    build_parser,
    build_chains,
    find_matches,
    make_tracklet,
    motion_eligibility_reasons,
    normalize_chain,
    postgres_identity_decision,
    road_segment_y_motion_metrics,
    select_unambiguous_matches,
    split_implausible_motion,
    vehicle_direction_codes,
    write_postgres_verified_tables,
)


def row(frame: int, raw_id: int, x: int, y: int, class_id: int = 2):
    return (
        frame, class_id, x, y, 20, 30, 0.8, x + 10, y + 30,
        x, y, 25.0, 121.0, 600, 90.0, 100.0, raw_id, "d",
    )


def row_with_appearance(
    frame: int,
    raw_id: int,
    x: int,
    y: int,
    *,
    area: int,
    mean: float = 90.0,
    rms: float = 100.0,
):
    value = row(frame, raw_id, x, y)
    return value[:13] + (area, mean, rms) + value[16:]


def row_with_coordinates(
    frame: int,
    raw_id: int,
    image_x: int,
    image_y: int,
    aerial_x: int,
    aerial_y: int,
):
    value = row(frame, raw_id, image_x, image_y)
    return value[:9] + (aerial_x, aerial_y) + value[11:]


class VerifyMatchingTest(unittest.TestCase):
    def test_vehicle_direction_uses_whole_track_and_frame_order(self) -> None:
        # The last raw fragment briefly reverses; the verified vehicle still
        # travels upward overall. Input order and local fragment labels cannot
        # change that classification.
        self.assertEqual(
            vehicle_direction_codes([
                (1, 20, 10.0), (2, 20, 60.0), (1, 10, 8.0),
                (1, 0, 70.0), (2, 0, 5.0),
            ]),
            {1: 0, 2: 1},
        )

    def test_vehicle_direction_leaves_unobserved_and_zero_motion_unknown(self) -> None:
        self.assertEqual(
            vehicle_direction_codes([
                (1, 0, 10.0), (1, 20, 10.0), (2, 0, None),
                (2, 20, float("nan")), (3, 0, 15.0),
                (-1, 0, 10.0), (-1, 20, 20.0),
            ]),
            {1: None, 2: None, 3: None},
        )

    def test_postgres_writer_persists_direction_for_merged_and_inserted_rows(self) -> None:
        context = PostgresVerifyContext(UUID(int=1), 4.0, 0.03, 2520, 1)
        rows = [row(0, 1, 100, 100), row(2, 1, 100, 50)]
        sources = [(0, 1, 10, 0, 0), (2, 1, 20, 0, 1)]
        mappings = [
            (10, 0, 0, 0, 1, "accepted", None, None, None, "", {}),
            (20, 0, 2, 2, 1, "merged", 10, 0, 0.1, "", {}),
        ]
        tracks = [(1, 2, 0, 2, 2, 1, 1, 0.5, 1.5, 0.0, 1.5, 2, 1.0)]
        connection = MagicMock()
        cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
        cursor.fetchone.side_effect = [("processing",), (1, 2)]

        def execute(query, parameters=()):
            self.assertEqual(query.count("%s"), len(parameters))
            cursor.rowcount = 1
            if "SET flag=%s,direction=%s" in query and parameters[-1] == 2:
                cursor.rowcount = 0  # A generated observation needs INSERT.

        cursor.execute.side_effect = execute
        with patch("verify._connect_postgres", return_value=connection):
            write_postgres_verified_tables(
                "unused", context, rows, sources, mappings, tracks, {}
            )
        updates = [
            call.args[1] for call in cursor.execute.call_args_list
            if "SET flag=%s,direction=%s" in call.args[0]
        ]
        self.assertEqual([value[1] for value in updates], [0, 0])
        insert = next(
            call for call in cursor.execute.call_args_list
            if "INSERT INTO tracking.carlist" in call.args[0]
        )
        self.assertEqual(insert.args[1][-3:], (1, 0, "interpolated"))
        self.assertTrue(any(
            "SET flag=-1,direction=NULL" in call.args[0]
            for call in cursor.execute.call_args_list
        ))

    def test_road_segment_policy_defaults_are_versioned_inputs(self) -> None:
        arguments = build_parser().parse_args(
            ["--run-id", "00000000-0000-0000-0000-000000000001"]
        )
        self.assertEqual(arguments.minimum_range_meters, 0.0)
        self.assertEqual(arguments.minimum_road_fraction, 0.25)
        self.assertEqual(arguments.motion_endpoint_window, 5)

    def test_road_segment_filter_uses_y_axis_even_when_x_motion_is_large(self) -> None:
        metrics = road_segment_y_motion_metrics(
            np.asarray(((0.0, 0.0), (1000.0, 100.0))),
            grid_meters=0.03,
            aerial_height=2520,
            minimum_range_meters=0.0,
            minimum_road_fraction=0.25,
        )
        self.assertEqual(metrics["motion_axis"], "y")
        self.assertAlmostEqual(metrics["road_axis_length_meters"], 75.6)
        self.assertAlmostEqual(metrics["required_range_meters"], 18.9)
        self.assertAlmostEqual(metrics["longitudinal_progress_meters"], 3.0)
        self.assertAlmostEqual(metrics["x_range_meters_qa_only"], 30.0)

    def test_road_segment_filter_keeps_lane_change_with_y_progress(self) -> None:
        metrics = road_segment_y_motion_metrics(
            np.asarray(
                (
                    (0.0, 0.0), (10.0, 1.0), (20.0, 2.0),
                    (100.0, 700.0), (120.0, 701.0), (140.0, 702.0),
                )
            ),
            grid_meters=0.03,
            aerial_height=2520,
            minimum_range_meters=0.0,
            minimum_road_fraction=0.25,
        )
        self.assertGreater(metrics["longitudinal_progress_meters"], 18.9)
        self.assertGreater(metrics["lateral_endpoint_shift_meters_qa_only"], 3.0)

    def test_road_segment_filter_does_not_count_middle_y_excursion(self) -> None:
        metrics = road_segment_y_motion_metrics(
            np.asarray(
                (
                    (0.0, 0.0), (0.0, 1.0), (0.0, 1000.0),
                    (0.0, 2.0), (0.0, 1.0), (0.0, 0.0),
                )
            ),
            grid_meters=0.03,
            aerial_height=2520,
            minimum_range_meters=0.0,
            minimum_road_fraction=0.25,
        )
        self.assertLess(metrics["longitudinal_progress_meters"], 0.1)
        self.assertAlmostEqual(metrics["y_range_meters_qa_only"], 30.0)

    def test_motion_filter_rejects_less_than_quarter_road_length(self) -> None:
        self.assertEqual(
            motion_eligibility_reasons(
                longitudinal_progress_meters=17.49,
                road_axis_length_meters=70.0,
                minimum_range_meters=0.0,
                minimum_road_fraction=0.25,
            ),
            ["insufficient_road_coverage"],
        )

    def test_motion_filter_accepts_exactly_quarter_road_length(self) -> None:
        self.assertEqual(
            motion_eligibility_reasons(
                longitudinal_progress_meters=17.5,
                road_axis_length_meters=70.0,
                minimum_range_meters=0.0,
                minimum_road_fraction=0.25,
            ),
            [],
        )

    def test_motion_filter_uses_exact_quarter_for_short_calibration_axis(self) -> None:
        self.assertEqual(
            motion_eligibility_reasons(
                longitudinal_progress_meters=1.99,
                road_axis_length_meters=8.0,
                minimum_range_meters=0.0,
                minimum_road_fraction=0.25,
            ),
            ["insufficient_road_coverage"],
        )

    def test_matching_reconsiders_candidate_after_blocker_is_selected(self) -> None:
        first = make_tracklet(10, [row(0, 10, 100, 100), row(1, 10, 100, 110)])
        middle = make_tracklet(20, [row(2, 20, 100, 120), row(3, 20, 100, 130)])
        last = make_tracklet(30, [row(4, 30, 100, 140), row(5, 30, 100, 150)])

        selected = select_unambiguous_matches(
            [Match(0, 1, 0.10), Match(0, 2, 0.25), Match(1, 2, 0.30)],
            [first, middle, last],
        )

        self.assertEqual(
            [(match.predecessor, match.successor) for match in selected],
            [(0, 1), (1, 2)],
        )

    def test_teleport_splits_reused_raw_id(self) -> None:
        rows = [
            row(0, 10, 100, 100),
            row(1, 10, 105, 105),
            row(2, 10, 700, 900),
            row(3, 10, 705, 905),
        ]
        segments = split_implausible_motion(
            rows, fps=4.0, maximum_speed_mps=30.0
        )

        self.assertEqual([[int(item[0]) for item in part] for part in segments], [[0, 1], [2, 3]])

    def test_continuation_is_merged_and_gap_is_interpolated(self) -> None:
        first = make_tracklet(
            10, [row(frame, 10, 100, 100 + 10 * frame) for frame in range(0, 6)]
        )
        second = make_tracklet(
            20, [row(frame, 20, 100, 100 + 10 * frame) for frame in range(8, 14)]
        )
        matches = find_matches(
            [first, second], fps=4.0, max_gap_frames=12, aerial_height=1000
        )
        chains, _ = build_chains([first, second], matches)

        self.assertEqual(chains, [[0, 1]])
        normalized, sources = normalize_chain(
            chains[0], [first, second], 1, max_gap_frames=12
        )
        self.assertEqual([int(item[0]) for item in normalized], list(range(14)))
        synthetic = [item for item in normalized if float(item[6]) == 0.0]
        self.assertEqual([int(item[0]) for item in synthetic], [6, 7])
        self.assertEqual(sum(source[4] for source in sources), 2)

    def test_matching_compares_only_the_handoff_endpoints(self) -> None:
        first = make_tracklet(
            10,
            [
                row_with_appearance(
                    frame,
                    10,
                    100,
                    200 + 10 * frame,
                    area=10000 if frame < 8 else 600,
                )
                for frame in range(20)
            ],
        )
        second = make_tracklet(
            20,
            [
                row_with_appearance(
                    frame,
                    20,
                    100,
                    200 + 10 * frame,
                    area=550 if frame < 30 else 100,
                )
                for frame in range(22, 42)
            ],
        )

        matches = find_matches(
            [first, second], fps=4.0, max_gap_frames=12, aerial_height=1000
        )

        self.assertEqual(len(matches), 1)
        self.assertEqual((matches[0].predecessor, matches[0].successor), (0, 1))

    def test_single_frame_position_outlier_does_not_break_vehicle_chain(self) -> None:
        rows = [
            row_with_appearance(
                frame,
                27,
                100,
                200 + 10 * frame,
                area=8000 if frame < 4 else 600,
            )
            for frame in range(12)
        ]
        rows.append(row_with_appearance(12, 27, 100, 700, area=2000))
        rows.extend(
            row_with_appearance(frame, 27, 100, 200 + 10 * frame, area=550)
            for frame in range(13, 23)
        )
        segments = split_implausible_motion(
            rows, fps=18.0, maximum_speed_mps=30.0
        )
        tracklets = [
            make_tracklet(27, segment, segment_id)
            for segment_id, segment in enumerate(segments)
        ]

        matches = find_matches(
            tracklets, fps=18.0, max_gap_frames=72, aerial_height=1000
        )
        chains, _ = build_chains(tracklets, matches)

        self.assertEqual(
            [[tracklets[index].segment_id for index in chain] for chain in chains],
            [[0, 2], [1]],
        )

    def test_same_raw_continuation_has_narrow_prediction_allowance(self) -> None:
        first = make_tracklet(
            10,
            [row(frame, 10, 100, 200 + 10 * frame) for frame in range(6)],
            segment_id=0,
        )
        same_raw = make_tracklet(
            10,
            [row(frame, 10, 100, 360 + 10 * (frame - 6)) for frame in range(6, 12)],
            segment_id=1,
        )
        different_raw = make_tracklet(
            20,
            [row(frame, 20, 100, 360 + 10 * (frame - 6)) for frame in range(6, 12)],
        )

        same_raw_matches = find_matches(
            [first, same_raw], fps=18.0, max_gap_frames=72, aerial_height=1000
        )
        different_raw_matches = find_matches(
            [first, different_raw],
            fps=18.0,
            max_gap_frames=72,
            aerial_height=1000,
        )

        self.assertEqual(len(same_raw_matches), 1)
        self.assertEqual(different_raw_matches, [])

    def test_same_raw_sequence_is_preferred_over_neighbouring_track(self) -> None:
        first = make_tracklet(
            10,
            [row(frame, 10, 100, 200 + 10 * frame) for frame in range(6)],
            segment_id=0,
        )
        same_raw = make_tracklet(
            10,
            [row(frame, 10, 100, 265 + 10 * (frame - 6)) for frame in range(6, 12)],
            segment_id=1,
        )
        closer_other_track = make_tracklet(
            20,
            [row(frame, 20, 100, 260 + 10 * (frame - 6)) for frame in range(6, 12)],
        )

        matches = find_matches(
            [first, same_raw, closer_other_track],
            fps=4.0,
            max_gap_frames=12,
            aerial_height=1000,
        )

        self.assertEqual(len(matches), 1)
        self.assertEqual((matches[0].predecessor, matches[0].successor), (0, 1))

    def test_clearly_better_id_switch_beats_same_raw_priority(self) -> None:
        same_raw_predecessor = make_tracklet(
            20,
            [row(frame, 20, 100, 150 + 5 * frame) for frame in range(6)],
            segment_id=0,
        )
        better_predecessor = make_tracklet(
            10,
            [row(frame, 10, 100, 200 + 10 * frame) for frame in range(6)],
        )
        successor = make_tracklet(
            20,
            [row(frame, 20, 100, 260 + 10 * (frame - 6)) for frame in range(6, 12)],
            segment_id=1,
        )

        matches = find_matches(
            [same_raw_predecessor, better_predecessor, successor],
            fps=4.0,
            max_gap_frames=12,
            aerial_height=1000,
        )

        self.assertEqual(len(matches), 1)
        self.assertEqual((matches[0].predecessor, matches[0].successor), (1, 2))

    def test_short_image_continuation_survives_aerial_noise(self) -> None:
        first = make_tracklet(
            10,
            [
                row_with_coordinates(
                    frame, 10, 100 + frame, 200, 100, 200 + 10 * frame
                )
                for frame in range(6)
            ],
            segment_id=0,
        )
        second = make_tracklet(
            20,
            [
                row_with_coordinates(
                    frame,
                    20,
                    100 + frame,
                    200,
                    100,
                    400 - 10 * (frame - 6),
                )
                for frame in range(6, 12)
            ],
        )

        matches = find_matches(
            [first, second], fps=18.0, max_gap_frames=72, aerial_height=1000
        )

        self.assertEqual(len(matches), 1)
        self.assertEqual((matches[0].predecessor, matches[0].successor), (0, 1))

    def test_aligned_motion_gets_limited_prediction_allowance(self) -> None:
        first = make_tracklet(
            10,
            [row(frame, 10, 100, 200 + 13 * frame) for frame in range(6)],
        )
        aligned = make_tracklet(
            20,
            [row(frame, 20, 100, 355 + 13 * (frame - 6)) for frame in range(6, 12)],
        )

        matches = find_matches(
            [first, aligned], fps=18.0, max_gap_frames=72, aerial_height=1000
        )

        self.assertEqual(len(matches), 1)

    def test_same_raw_alternatives_do_not_create_false_ambiguity(self) -> None:
        first = make_tracklet(
            10,
            [row(frame, 10, 100, 200 + 10 * frame) for frame in range(6)],
        )
        successor_a = make_tracklet(
            20,
            [row(frame, 20, 100, 200 + 10 * frame) for frame in range(8, 14)],
            segment_id=0,
        )
        successor_b = make_tracklet(
            20,
            [row(frame, 20, 100, 202 + 10 * frame) for frame in range(8, 14)],
            segment_id=1,
        )

        matches = find_matches(
            [first, successor_a, successor_b],
            fps=4.0,
            max_gap_frames=12,
            aerial_height=1000,
        )

        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].predecessor, 0)

    def test_opposite_direction_is_not_merged(self) -> None:
        first = make_tracklet(
            10, [row(frame, 10, 100, 100 + 10 * frame) for frame in range(0, 6)]
        )
        second = make_tracklet(
            20, [row(frame, 20, 100, 300 - 10 * frame) for frame in range(8, 14)]
        )
        matches = find_matches(
            [first, second], fps=4.0, max_gap_frames=12, aerial_height=1000
        )
        self.assertEqual(matches, [])

    def test_postgres_identity_decision_mapping(self) -> None:
        self.assertEqual(postgres_identity_decision("accepted", 1), "kept")
        self.assertEqual(postgres_identity_decision("accepted", 2), "split")
        self.assertEqual(postgres_identity_decision("merged", 2), "merged")
        self.assertEqual(postgres_identity_decision("rejected", 1), "rejected")


if __name__ == "__main__":
    unittest.main()
