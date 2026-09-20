#!/usr/bin/env python3
"""Extract dense, monotonic time anchors from a fixed burned-in video clock.

The reader is trained from manually reviewed frames of the same video.  It is
deliberately separate from tracking and ID verification: its output is input
to the post-verify physical-time stage in :mod:`physical_time`.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import math
from pathlib import Path
from typing import Iterable, Sequence

import cv2
import numpy as np


@dataclass(frozen=True)
class ClockLayout:
    """Pixel cells occupied by the 14 digits in ``YYYY-MM-DD HH:MM:SS``."""

    y0: int
    y1: int
    digit_x: tuple[int, ...]
    cell_width: int = 16

    def validate(self) -> None:
        if self.y0 < 0 or self.y1 <= self.y0:
            raise ValueError("clock layout 的 y 範圍無效")
        if len(self.digit_x) != 14:
            raise ValueError("clock layout 必須有 14 個數字欄位")
        if self.cell_width <= 0 or any(x < 0 for x in self.digit_x):
            raise ValueError("clock layout 的 x／cell_width 無效")


@dataclass(frozen=True)
class LabeledClockFrame:
    frame_number: int
    physical_timestamp: datetime


@dataclass(frozen=True)
class ClockObservation:
    frame_number: int
    media_time_seconds: float
    digit_costs: tuple[dict[str, float], ...]
    min_margin: float


@dataclass(frozen=True)
class DecodedClockFrame:
    frame_number: int
    media_time_seconds: float
    physical_timestamp: datetime
    min_margin: float
    manually_labeled: bool = False


def timestamp_digits(value: datetime) -> str:
    return value.strftime("%Y%m%d%H%M%S")


def cyan_feature(cell: np.ndarray) -> np.ndarray:
    """Return a normalized feature that favors bright cyan overlay pixels."""

    if cell.ndim != 3 or cell.shape[2] != 3:
        raise ValueError("clock cell 必須是 BGR 影像")
    b, g, r = cv2.split(cell.astype(np.float32))
    cyan = np.minimum(b, g) - r
    bright = np.minimum(b, g) - 80.0
    score = np.maximum(0.0, np.minimum(cyan, bright))
    maximum = float(score.max())
    if maximum > 0:
        score /= maximum
    return score


def extract_digit_features(image: np.ndarray, layout: ClockLayout) -> tuple[np.ndarray, ...]:
    layout.validate()
    if image.ndim != 3 or image.shape[2] != 3:
        raise ValueError("video frame 必須是 BGR 影像")
    if layout.y1 > image.shape[0]:
        raise ValueError("clock layout 超出影像高度")
    output = []
    for x in layout.digit_x:
        if x + layout.cell_width > image.shape[1]:
            raise ValueError("clock layout 超出影像寬度")
        output.append(cyan_feature(image[layout.y0 : layout.y1, x : x + layout.cell_width]))
    return tuple(output)


def feature_distance(query: np.ndarray, template: np.ndarray) -> float:
    if query.shape != template.shape:
        raise ValueError("clock feature 與 template 尺寸不一致")
    weight = 0.25 + 2.0 * template
    return float(np.mean(weight * np.square(query - template)))


class PositionDigitTemplates:
    """Position-specific templates prevent background texture from biasing OCR."""

    def __init__(self, examples: dict[tuple[int, str], list[np.ndarray]]) -> None:
        if not examples:
            raise ValueError("沒有 clock template examples")
        self.examples = examples
        self.templates = {
            key: np.median(np.stack(values), axis=0)
            for key, values in examples.items()
        }

    @classmethod
    def train(
        cls,
        labeled: Iterable[tuple[datetime, Sequence[np.ndarray]]],
    ) -> "PositionDigitTemplates":
        examples: dict[tuple[int, str], list[np.ndarray]] = {}
        count = 0
        for timestamp, features in labeled:
            digits = timestamp_digits(timestamp)
            if len(features) != len(digits):
                raise ValueError("clock feature 欄位數不等於 timestamp 數字數")
            for position, (digit, feature) in enumerate(zip(digits, features, strict=True)):
                examples.setdefault((position, digit), []).append(feature)
            count += 1
        if count < 2:
            raise ValueError("clock templates 至少需要兩個人工標註 frame")
        return cls(examples)

    def costs(
        self, features: Sequence[np.ndarray]
    ) -> tuple[tuple[dict[str, float], ...], float]:
        if len(features) != 14:
            raise ValueError("clock feature 必須有 14 個數字欄位")
        output = []
        margins = []
        for position, feature in enumerate(features):
            ranked = sorted(
                (
                    feature_distance(feature, template),
                    digit,
                )
                for (candidate_position, digit), template in self.templates.items()
                if candidate_position == position
            )
            if not ranked:
                raise ValueError(f"clock position {position} 沒有 templates")
            output.append({digit: cost for cost, digit in ranked})
            if len(ranked) > 1:
                margins.append(ranked[1][0] - ranked[0][0])
        # Fixed date/hour positions may have one candidate and do not measure OCR confidence.
        min_margin = min(margins) if margins else math.inf
        return tuple(output), min_margin


def validate_leave_one_out(
    labeled: Sequence[tuple[datetime, Sequence[np.ndarray]]],
) -> None:
    """Refuse dense extraction when a reviewed frame cannot be recognized unseen."""

    if len(labeled) < 3:
        raise ValueError("leave-one-out validation 至少需要三個 labels")
    mismatches = []
    for held_out, (timestamp, features) in enumerate(labeled):
        templates = PositionDigitTemplates.train(
            item for index, item in enumerate(labeled) if index != held_out
        )
        costs, _ = templates.costs(features)
        predicted = "".join(min(position, key=position.get) for position in costs)
        expected = timestamp_digits(timestamp)
        if predicted != expected:
            mismatches.append(
                f"index={held_out} expected={expected} predicted={predicted}"
            )
    if mismatches:
        raise ValueError(
            "clock template leave-one-out validation 失敗: " + "; ".join(mismatches)
        )


def emission_cost(observation: ClockObservation, timestamp: datetime) -> float:
    total = 0.0
    for position, digit in enumerate(timestamp_digits(timestamp)):
        cost = observation.digit_costs[position].get(digit)
        if cost is None:
            return math.inf
        total += cost
    return total


def decode_monotonic_segment(
    observations: Sequence[ClockObservation],
    start_at: datetime,
    end_at: datetime,
    *,
    maximum_rate: float = 3.0,
) -> list[datetime]:
    """Viterbi-decode integer clock seconds between two reviewed endpoints."""

    if len(observations) < 2:
        raise ValueError("clock segment 至少需要兩個 observations")
    if start_at.tzinfo is None or end_at.tzinfo is None:
        raise ValueError("clock segment 時間必須包含時區")
    elapsed = int((end_at - start_at).total_seconds())
    if elapsed <= 0 or start_at + timedelta(seconds=elapsed) != end_at:
        raise ValueError("clock segment endpoints 必須是遞增的整秒")
    if maximum_rate <= 0:
        raise ValueError("maximum_rate 必須為正值")

    previous_costs = {0: emission_cost(observations[0], start_at)}
    backtrack: list[dict[int, int]] = []
    total_media = observations[-1].media_time_seconds - observations[0].media_time_seconds
    expected_rate = elapsed / total_media
    for index, observation in enumerate(observations[1:], start=1):
        media_delta = observation.media_time_seconds - observations[index - 1].media_time_seconds
        if media_delta <= 0:
            raise ValueError("clock observations 的 media time 必須嚴格遞增")
        max_step = max(1, math.ceil(media_delta * maximum_rate))
        is_last = index == len(observations) - 1
        candidate_states = (elapsed,) if is_last else range(elapsed + 1)
        current_costs: dict[int, float] = {}
        links: dict[int, int] = {}
        for state in candidate_states:
            emit = emission_cost(observation, start_at + timedelta(seconds=state))
            if not math.isfinite(emit):
                continue
            choices = []
            for prior in range(max(0, state - max_step), state + 1):
                prior_cost = previous_costs.get(prior)
                if prior_cost is None:
                    continue
                step = state - prior
                smoothness = 0.0001 * (step - expected_rate * media_delta) ** 2
                choices.append((prior_cost + emit + smoothness, prior))
            if choices:
                current_costs[state], links[state] = min(choices)
        if not current_costs:
            raise ValueError(f"clock segment 在 observation {index} 找不到單調路徑")
        previous_costs = current_costs
        backtrack.append(links)

    state = elapsed
    decoded_states = [state]
    for links in reversed(backtrack):
        state = links[state]
        decoded_states.append(state)
    decoded_states.reverse()
    return [start_at + timedelta(seconds=value) for value in decoded_states]


def read_frame(capture: cv2.VideoCapture, frame_number: int) -> np.ndarray:
    capture.set(cv2.CAP_PROP_POS_FRAMES, frame_number)
    ok, image = capture.read()
    if not ok:
        raise ValueError(f"無法讀取 frame {frame_number}")
    return image


def extract_dense_anchors(
    video: Path,
    labeled_frames: Sequence[LabeledClockFrame],
    layout: ClockLayout,
    *,
    fps: float,
    sample_interval_seconds: float = 1.0,
    maximum_rate: float = 3.0,
) -> list[DecodedClockFrame]:
    if fps <= 0 or sample_interval_seconds <= 0:
        raise ValueError("fps 與 sample interval 必須為正值")
    labels = sorted(labeled_frames, key=lambda item: item.frame_number)
    if len(labels) < 2:
        raise ValueError("至少需要兩個人工標註 clock frames")
    if any(
        right.frame_number <= left.frame_number
        or right.physical_timestamp <= left.physical_timestamp
        for left, right in zip(labels, labels[1:])
    ):
        raise ValueError("人工 clock labels 的 frame 與時間必須嚴格遞增")
    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise ValueError(f"無法開啟影片: {video}")
    try:
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if labels[0].frame_number != 0 or labels[-1].frame_number != frame_count - 1:
            raise ValueError("人工 clock labels 必須涵蓋第一與最後 decoded frame")
        labeled_features = [
            (
                label.physical_timestamp,
                extract_digit_features(read_frame(capture, label.frame_number), layout),
            )
            for label in labels
        ]
        validate_leave_one_out(labeled_features)
        templates = PositionDigitTemplates.train(labeled_features)

        output: list[DecodedClockFrame] = []
        labeled_frame_numbers = {item.frame_number for item in labels}
        for segment_index, (left, right) in enumerate(zip(labels, labels[1:])):
            start_media = left.frame_number / fps
            end_media = right.frame_number / fps
            media_values = [start_media]
            next_media = (math.floor(start_media / sample_interval_seconds) + 1) * sample_interval_seconds
            while next_media < end_media:
                media_values.append(next_media)
                next_media += sample_interval_seconds
            media_values.append(end_media)
            frame_numbers = [left.frame_number]
            frame_numbers.extend(round(value * fps) for value in media_values[1:-1])
            frame_numbers.append(right.frame_number)
            observations = []
            for frame_number, media_time in zip(frame_numbers, media_values, strict=True):
                features = extract_digit_features(read_frame(capture, frame_number), layout)
                costs, margin = templates.costs(features)
                observations.append(
                    ClockObservation(frame_number, media_time, costs, margin)
                )
            decoded = decode_monotonic_segment(
                observations,
                left.physical_timestamp,
                right.physical_timestamp,
                maximum_rate=maximum_rate,
            )
            for observation, timestamp in zip(observations, decoded, strict=True):
                if segment_index and observation.frame_number == left.frame_number:
                    continue
                output.append(
                    DecodedClockFrame(
                        frame_number=observation.frame_number,
                        media_time_seconds=observation.media_time_seconds,
                        physical_timestamp=timestamp,
                        min_margin=observation.min_margin,
                        manually_labeled=observation.frame_number in labeled_frame_numbers,
                    )
                )
    finally:
        capture.release()
    return output


def load_labeled_frames(path: Path) -> list[LabeledClockFrame]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("clock labels JSON 必須是 array")
    return [
        LabeledClockFrame(
            frame_number=int(item["frame_number"]),
            physical_timestamp=datetime.fromisoformat(item["physical_timestamp"]),
        )
        for item in raw
    ]


def write_anchor_json(path: Path, decoded: Sequence[DecodedClockFrame]) -> int:
    if len(decoded) < 2:
        raise ValueError("至少需要兩個 decoded clock frames")
    # Equal displayed seconds are clock quantization, not backward time.  Keep
    # the first occurrence so interpolation represents the slower interval.
    anchors: list[DecodedClockFrame] = []
    for index, item in enumerate(decoded):
        if anchors and item.physical_timestamp == anchors[-1].physical_timestamp:
            if index == len(decoded) - 1:
                anchors[-1] = item
            continue
        anchors.append(item)
    observation_interval_seconds = float(
        np.median(
            [
                right.media_time_seconds - left.media_time_seconds
                for left, right in zip(decoded, decoded[1:])
            ]
        )
    )
    payload = [
        {
            "frame_number": item.frame_number,
            "physical_timestamp": item.physical_timestamp.isoformat(),
            "confidence": 1.0 if item.manually_labeled else None,
            "evidence": {
                "method": "fixed_overlay_position_templates_v1",
                "media_time_seconds": item.media_time_seconds,
                "minimum_classification_margin": item.min_margin,
                "manually_labeled": item.manually_labeled,
                "classification_confidence_calibrated": item.manually_labeled,
                "monotonic_sequence_validated": True,
                "observation_interval_seconds": observation_interval_seconds,
            },
        }
        for item in anchors
    ]
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return len(payload)


def parse_layout(value: str) -> ClockLayout:
    raw = json.loads(value)
    return ClockLayout(
        y0=int(raw["y0"]),
        y1=int(raw["y1"]),
        digit_x=tuple(int(x) for x in raw["digit_x"]),
        cell_width=int(raw.get("cell_width", 16)),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="從固定燒錄時鐘產生密集物理時間 anchors")
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--labels", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--fps", required=True, type=float)
    parser.add_argument("--sample-interval-seconds", type=float, default=1.0)
    parser.add_argument("--maximum-rate", type=float, default=3.0)
    parser.add_argument("--layout", required=True, type=parse_layout)
    arguments = parser.parse_args()
    decoded = extract_dense_anchors(
        arguments.video,
        load_labeled_frames(arguments.labels),
        arguments.layout,
        fps=arguments.fps,
        sample_interval_seconds=arguments.sample_interval_seconds,
        maximum_rate=arguments.maximum_rate,
    )
    anchor_count = write_anchor_json(arguments.output, decoded)
    print(
        json.dumps(
            {
                "status": "succeeded",
                "decoded_observations": len(decoded),
                "written_anchors": anchor_count,
                "first_timestamp": decoded[0].physical_timestamp.isoformat(),
                "last_timestamp": decoded[-1].physical_timestamp.isoformat(),
                "minimum_classification_margin": min(item.min_margin for item in decoded),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
