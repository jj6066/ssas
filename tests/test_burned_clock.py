from datetime import datetime, timedelta, timezone
import json

import numpy as np
import pytest

from aerialdata.burned_clock import (
    ClockObservation,
    DecodedClockFrame,
    PositionDigitTemplates,
    decode_monotonic_segment,
    timestamp_digits,
    validate_leave_one_out,
    write_anchor_json,
)


TAIPEI = timezone(timedelta(hours=8))


def _features(value: datetime) -> tuple[np.ndarray, ...]:
    return tuple(
        np.full((3, 3), int(digit) / 10.0, dtype=np.float32)
        for digit in timestamp_digits(value)
    )


def _observation(frame: int, media: float, intended: datetime) -> ClockObservation:
    costs = []
    for digit in timestamp_digits(intended):
        position = {str(candidate): 1.0 for candidate in range(10)}
        position[digit] = 0.0
        costs.append(position)
    return ClockObservation(frame, media, tuple(costs), 1.0)


def test_position_templates_classify_unseen_repeated_glyphs() -> None:
    values = [
        datetime(2022, 7, 29, 12, 58, 8, tzinfo=TAIPEI),
        datetime(2022, 7, 29, 13, 21, 14, tzinfo=TAIPEI),
        datetime(2022, 7, 29, 13, 44, 35, tzinfo=TAIPEI),
    ]
    labeled = [(value, _features(value)) for value in values]
    templates = PositionDigitTemplates.train(labeled)
    costs, margin = templates.costs(_features(values[1]))
    assert "".join(min(item, key=item.get) for item in costs) == timestamp_digits(values[1])
    assert margin > 0


def test_leave_one_out_rejects_unrecognized_reviewed_frame() -> None:
    value = datetime(2022, 7, 29, 13, 21, 14, tzinfo=TAIPEI)
    labeled = [(value + timedelta(seconds=i), _features(value + timedelta(seconds=i))) for i in range(3)]
    broken = list(labeled)
    altered = list(broken[1][1])
    altered[-1] = np.full((3, 3), 0.9, dtype=np.float32)
    broken[1] = (broken[1][0], tuple(altered))
    with pytest.raises(ValueError, match="leave-one-out"):
        validate_leave_one_out(broken)


def test_viterbi_repairs_nonmonotonic_direct_ocr() -> None:
    start = datetime(2022, 7, 29, 13, 44, 39, tzinfo=TAIPEI)
    observations = [
        _observation(0, 0.0, start),
        _observation(4, 1.0, start + timedelta(seconds=10)),  # OCR favors 49
        _observation(8, 2.0, start + timedelta(seconds=2)),
        _observation(12, 3.0, start + timedelta(seconds=3)),
    ]
    decoded = decode_monotonic_segment(
        observations,
        start,
        start + timedelta(seconds=3),
        maximum_rate=3.0,
    )
    assert decoded == [start + timedelta(seconds=i) for i in range(4)]


def test_viterbi_preserves_variable_rate_and_endpoints() -> None:
    start = datetime(2022, 7, 29, 12, 0, 0, tzinfo=TAIPEI)
    intended_offsets = (0, 0, 2, 3, 5)
    observations = [
        _observation(index * 4, float(index), start + timedelta(seconds=offset))
        for index, offset in enumerate(intended_offsets)
    ]
    decoded = decode_monotonic_segment(
        observations,
        start,
        start + timedelta(seconds=5),
    )
    assert decoded == [start + timedelta(seconds=value) for value in intended_offsets]


def test_anchor_writer_drops_equal_clock_seconds(tmp_path) -> None:
    start = datetime(2022, 7, 29, 12, 0, 0, tzinfo=TAIPEI)
    decoded = [
        DecodedClockFrame(0, 0.0, start, 0.2, True),
        DecodedClockFrame(4, 1.0, start, 0.1, False),
        DecodedClockFrame(8, 2.0, start + timedelta(seconds=1), 0.2, False),
    ]
    output = tmp_path / "anchors.json"
    assert write_anchor_json(output, decoded) == 2
    payload = json.loads(output.read_text())
    assert [item["frame_number"] for item in payload] == [0, 8]
    assert payload[0]["confidence"] == 1.0
    assert payload[-1]["confidence"] is None
    assert not payload[-1]["evidence"]["classification_confidence_calibrated"]


def test_anchor_writer_keeps_last_frame_when_final_second_repeats(tmp_path) -> None:
    start = datetime(2022, 7, 29, 12, 0, 0, tzinfo=TAIPEI)
    decoded = [
        DecodedClockFrame(0, 0.0, start, 0.2, True),
        DecodedClockFrame(4, 1.0, start + timedelta(seconds=1), 0.2, False),
        DecodedClockFrame(6, 1.5, start + timedelta(seconds=1), 0.2, True),
    ]
    output = tmp_path / "anchors.json"
    assert write_anchor_json(output, decoded) == 2
    payload = json.loads(output.read_text())
    assert [item["frame_number"] for item in payload] == [0, 6]
    assert payload[-1]["confidence"] == 1.0
