#!/usr/bin/env python3
"""Build fixed-camera geographic mappings and the top-down aerial road image.

The implementation follows Road_Transformation.docx:

    image pixel (u, v) <-> local ground (east, north) <-> (lat, lon)

The road is assumed to be locally planar. A normalized DLT homography is
estimated from the four correspondences stored in program_info_linux. After
the aerialdata lookup table is rebuilt, the first video frame is transformed
and written to aerialmap.jpg in the same invocation.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import time
from typing import Iterator, Sequence


EARTH_RADIUS_METERS = 6_378_137.0
WGS84_FLATTENING = 1.0 / 298.257223563
DEFAULT_GRID_CENTIMETERS = 3
DEFAULT_CONFIG = Path(__file__).with_name("ini.json")
DEFAULT_DATA_DIR = Path("/home/eric/data/trans/ShixianRoadSection")
DEFAULT_DATABASE = DEFAULT_DATA_DIR / "ShixianRoadSection.db"
DEFAULT_VIDEO = Path("/home/eric/data/videos/ShixianRoadSection.mp4")
DEFAULT_ROOT_PATH = DEFAULT_DATA_DIR.parent
DEFAULT_CASE_NAME = DEFAULT_DATA_DIR.name

Point = tuple[float, float]
Matrix3 = list[list[float]]


def _even_dimension(value: int) -> int:
    """Normalize an image dimension downward for standard video encoders."""
    if value < 2:
        raise ValueError(f"影像尺寸太小，無法正規化為偶數: {value}")
    return value - value % 2


def _parse_point(value: object, *, name: str) -> Point:
    """Parse a point stored as ``[x, y]`` or the legacy ``"x,y"`` form."""
    try:
        coordinates = value.split(",") if isinstance(value, str) else value
        first, second = coordinates  # type: ignore[misc]
        return float(first), float(second)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} 不是有效的二維座標: {value!r}") from exc


@dataclass(frozen=True)
class GeoConfig:
    root_path: Path
    casename: str
    image_points: tuple[Point, Point, Point, Point]
    geographic_points: tuple[Point, Point, Point, Point]

    @property
    def case_path(self) -> Path:
        return self.root_path / "trans" / self.casename

    @property
    def database(self) -> Path:
        return self.case_path / f"{self.casename}.db"

    @property
    def videos_path(self) -> Path:
        """Directory for videos derived from this case's source video."""
        return self.case_path / "videos"

    @property
    def video(self) -> Path:
        """Original source video; derived videos belong in ``videos_path``."""
        return self.root_path / "videos" / f"{self.casename}.mp4"


def load_ini(path: str | Path = DEFAULT_CONFIG) -> GeoConfig:
    """Load and validate one fixed-camera road configuration."""
    config_path = Path(path).expanduser()
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise FileNotFoundError(f"找不到設定檔: {config_path}") from None
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"設定檔不是有效 JSON: {config_path}:{exc.lineno}:{exc.colno}"
        ) from exc
    if not isinstance(raw, dict):
        raise ValueError("ini.json 最外層必須是 JSON object")

    missing = [
        key
        for key in ("root_path", "casename", "lt", "rt", "lb", "rb", "lte", "rte", "lbe", "rbe")
        if key not in raw
    ]
    if missing:
        raise ValueError(f"ini.json 缺少參數: {', '.join(missing)}")

    root_path = Path(str(raw["root_path"])).expanduser()
    casename = str(raw["casename"]).strip()
    if not casename or Path(casename).name != casename or casename in (".", ".."):
        raise ValueError(f"casename 不是有效的單一目錄名稱: {casename!r}")

    # Homography uses clockwise polygon order: LT, RT, RB, LB.
    image_points = tuple(
        _parse_point(raw[key], name=key) for key in ("lt", "rt", "rb", "lb")
    )
    geographic_points = tuple(
        _parse_point(raw[key], name=key) for key in ("lte", "rte", "rbe", "lbe")
    )
    return GeoConfig(
        root_path=root_path,
        casename=casename,
        image_points=image_points,  # type: ignore[arg-type]
        geographic_points=geographic_points,  # type: ignore[arg-type]
    )


def _wgs84_distance(point1: Point, point2: Point) -> float:
    """Vincenty inverse distance on WGS84, returned in meters."""
    latitude1, longitude1 = map(math.radians, point1)
    latitude2, longitude2 = map(math.radians, point2)
    semi_major = EARTH_RADIUS_METERS
    semi_minor = semi_major * (1.0 - WGS84_FLATTENING)
    reduced1 = math.atan((1.0 - WGS84_FLATTENING) * math.tan(latitude1))
    reduced2 = math.atan((1.0 - WGS84_FLATTENING) * math.tan(latitude2))
    longitude_difference = longitude2 - longitude1
    longitude = longitude_difference

    for _ in range(200):
        sin_longitude = math.sin(longitude)
        cos_longitude = math.cos(longitude)
        sin_reduced1, cos_reduced1 = math.sin(reduced1), math.cos(reduced1)
        sin_reduced2, cos_reduced2 = math.sin(reduced2), math.cos(reduced2)
        sin_sigma = math.sqrt(
            (cos_reduced2 * sin_longitude) ** 2
            + (
                cos_reduced1 * sin_reduced2
                - sin_reduced1 * cos_reduced2 * cos_longitude
            )
            ** 2
        )
        if sin_sigma == 0.0:
            return 0.0
        cos_sigma = (
            sin_reduced1 * sin_reduced2
            + cos_reduced1 * cos_reduced2 * cos_longitude
        )
        sigma = math.atan2(sin_sigma, cos_sigma)
        sin_alpha = cos_reduced1 * cos_reduced2 * sin_longitude / sin_sigma
        cos_squared_alpha = 1.0 - sin_alpha * sin_alpha
        cos_double_sigma = (
            0.0
            if cos_squared_alpha == 0.0
            else cos_sigma
            - 2.0 * sin_reduced1 * sin_reduced2 / cos_squared_alpha
        )
        coefficient = (
            WGS84_FLATTENING
            / 16.0
            * cos_squared_alpha
            * (4.0 + WGS84_FLATTENING * (4.0 - 3.0 * cos_squared_alpha))
        )
        previous = longitude
        longitude = longitude_difference + (
            (1.0 - coefficient)
            * WGS84_FLATTENING
            * sin_alpha
            * (
                sigma
                + coefficient
                * sin_sigma
                * (
                    cos_double_sigma
                    + coefficient
                    * cos_sigma
                    * (-1.0 + 2.0 * cos_double_sigma**2)
                )
            )
        )
        if abs(longitude - previous) < 1e-13:
            break
    else:
        raise RuntimeError("WGS84 距離計算未收斂")

    u_squared = cos_squared_alpha * (
        (semi_major**2 - semi_minor**2) / semi_minor**2
    )
    coefficient_a = 1.0 + u_squared / 16384.0 * (
        4096.0 + u_squared * (-768.0 + u_squared * (320.0 - 175.0 * u_squared))
    )
    coefficient_b = u_squared / 1024.0 * (
        256.0 + u_squared * (-128.0 + u_squared * (74.0 - 47.0 * u_squared))
    )
    delta_sigma = coefficient_b * sin_sigma * (
        cos_double_sigma
        + coefficient_b
        / 4.0
        * (
            cos_sigma * (-1.0 + 2.0 * cos_double_sigma**2)
            - coefficient_b
            / 6.0
            * cos_double_sigma
            * (-3.0 + 4.0 * sin_sigma**2)
            * (-3.0 + 4.0 * cos_double_sigma**2)
        )
    )
    return semi_minor * coefficient_a * (sigma - delta_sigma)


def _matmul(a: Matrix3, b: Matrix3) -> Matrix3:
    return [
        [sum(a[row][k] * b[k][column] for k in range(3)) for column in range(3)]
        for row in range(3)
    ]


def _matvec(matrix: Matrix3, vector: Sequence[float]) -> list[float]:
    return [sum(matrix[row][k] * vector[k] for k in range(3)) for row in range(3)]


def _inverse3(matrix: Matrix3) -> Matrix3:
    a, b, c = matrix[0]
    d, e, f = matrix[1]
    g, h, i = matrix[2]
    determinant = (
        a * (e * i - f * h)
        - b * (d * i - f * g)
        + c * (d * h - e * g)
    )
    if abs(determinant) < 1e-15:
        raise ValueError("Homography 矩陣不可逆")

    inverse_determinant = 1.0 / determinant
    return [
        [
            (e * i - f * h) * inverse_determinant,
            (c * h - b * i) * inverse_determinant,
            (b * f - c * e) * inverse_determinant,
        ],
        [
            (f * g - d * i) * inverse_determinant,
            (a * i - c * g) * inverse_determinant,
            (c * d - a * f) * inverse_determinant,
        ],
        [
            (d * h - e * g) * inverse_determinant,
            (b * g - a * h) * inverse_determinant,
            (a * e - b * d) * inverse_determinant,
        ],
    ]


def _normalize_points(points: Sequence[Point]) -> tuple[list[Point], Matrix3]:
    """Hartley-normalize points to centroid zero and mean distance sqrt(2)."""
    if len(points) < 4:
        raise ValueError("Homography 至少需要四個控制點")

    center_x = sum(point[0] for point in points) / len(points)
    center_y = sum(point[1] for point in points) / len(points)
    mean_distance = sum(
        math.hypot(point[0] - center_x, point[1] - center_y)
        for point in points
    ) / len(points)
    if mean_distance < 1e-12:
        raise ValueError("控制點重合，無法計算 Homography")

    scale = math.sqrt(2.0) / mean_distance
    transform = [
        [scale, 0.0, -scale * center_x],
        [0.0, scale, -scale * center_y],
        [0.0, 0.0, 1.0],
    ]
    normalized = [
        (scale * (x - center_x), scale * (y - center_y)) for x, y in points
    ]
    return normalized, transform


def _smallest_symmetric_eigenvector(
    matrix: list[list[float]], *, tolerance: float = 1e-14, max_iterations: int = 20_000
) -> list[float]:
    """Return the smallest eigenvector of a real symmetric matrix.

    DLT normally obtains this vector through an SVD of A.  The right singular
    vectors of A are the eigenvectors of A^T A, so a Jacobi eigensolver gives
    the same required null-space vector without an external numerical package.
    """
    size = len(matrix)
    values = [row[:] for row in matrix]
    vectors = [[1.0 if row == column else 0.0 for column in range(size)] for row in range(size)]

    for _ in range(max_iterations):
        p, q = 0, 1
        largest = 0.0
        for row in range(size):
            for column in range(row + 1, size):
                candidate = abs(values[row][column])
                if candidate > largest:
                    largest = candidate
                    p, q = row, column

        diagonal_scale = max(1.0, max(abs(values[k][k]) for k in range(size)))
        if largest <= tolerance * diagonal_scale:
            break

        app = values[p][p]
        aqq = values[q][q]
        apq = values[p][q]
        angle = 0.5 * math.atan2(2.0 * apq, aqq - app)
        cosine = math.cos(angle)
        sine = math.sin(angle)

        for k in range(size):
            if k in (p, q):
                continue
            akp = values[k][p]
            akq = values[k][q]
            values[k][p] = values[p][k] = cosine * akp - sine * akq
            values[k][q] = values[q][k] = sine * akp + cosine * akq

        values[p][p] = (
            cosine * cosine * app
            - 2.0 * sine * cosine * apq
            + sine * sine * aqq
        )
        values[q][q] = (
            sine * sine * app
            + 2.0 * sine * cosine * apq
            + cosine * cosine * aqq
        )
        values[p][q] = values[q][p] = 0.0

        for k in range(size):
            vkp = vectors[k][p]
            vkq = vectors[k][q]
            vectors[k][p] = cosine * vkp - sine * vkq
            vectors[k][q] = sine * vkp + cosine * vkq
    else:
        raise RuntimeError("Jacobi 特徵值計算未收斂")

    smallest = min(range(size), key=lambda index: values[index][index])
    eigenvector = [vectors[row][smallest] for row in range(size)]
    norm = math.sqrt(sum(value * value for value in eigenvector))
    if norm < 1e-15:
        raise ValueError("無法求得 Homography 的零空間")
    return [value / norm for value in eigenvector]


def estimate_homography(image_points: Sequence[Point], ground_points: Sequence[Point]) -> Matrix3:
    """Estimate an image-to-ground homography with normalized DLT."""
    if len(image_points) != len(ground_points):
        raise ValueError("影像控制點與地面控制點數量不同")
    if len(image_points) < 4:
        raise ValueError("Homography 至少需要四組對應控制點")

    normalized_image, image_transform = _normalize_points(image_points)
    normalized_ground, ground_transform = _normalize_points(ground_points)

    design: list[list[float]] = []
    for (u, v), (x, y) in zip(normalized_image, normalized_ground):
        design.append([u, v, 1.0, 0.0, 0.0, 0.0, -x * u, -x * v, -x])
        design.append([0.0, 0.0, 0.0, u, v, 1.0, -y * u, -y * v, -y])

    normal = [[0.0] * 9 for _ in range(9)]
    for row in design:
        for i in range(9):
            for j in range(i, 9):
                normal[i][j] += row[i] * row[j]
    for i in range(9):
        for j in range(i):
            normal[i][j] = normal[j][i]

    vector = _smallest_symmetric_eigenvector(normal)
    normalized_h = [vector[0:3], vector[3:6], vector[6:9]]
    homography = _matmul(_inverse3(ground_transform), _matmul(normalized_h, image_transform))

    divisor = homography[2][2]
    if abs(divisor) < 1e-15:
        norm = math.sqrt(sum(value * value for row in homography for value in row))
        divisor = norm
    if abs(divisor) < 1e-15:
        raise ValueError("求得的 Homography 無效")
    return [[value / divisor for value in row] for row in homography]


def _apply_homography(matrix: Matrix3, x: float, y: float) -> Point:
    result = _matvec(matrix, (x, y, 1.0))
    if abs(result[2]) < 1e-12:
        raise ValueError(f"點 ({x}, {y}) 映射到無限遠")
    return result[0] / result[2], result[1] / result[2]


def _point_in_polygon(point: Point, polygon: Sequence[Point], *, tolerance: float = 1e-9) -> bool:
    """Return True for points inside or on the boundary of a polygon."""
    x, y = point
    inside = False
    previous = polygon[-1]
    for current in polygon:
        x1, y1 = previous
        x2, y2 = current

        cross = (x - x1) * (y2 - y1) - (y - y1) * (x2 - x1)
        if abs(cross) <= tolerance:
            dot = (x - x1) * (x - x2) + (y - y1) * (y - y2)
            if dot <= tolerance:
                return True

        if (y1 > y) != (y2 > y):
            intersect_x = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < intersect_x:
                inside = not inside
        previous = current
    return inside


@dataclass(frozen=True)
class RoadTransformation:
    """Calibration and reversible road-plane coordinate transformation."""

    latitude_origin: float
    longitude_origin: float
    homography: Matrix3
    image_polygon: tuple[Point, ...]
    image_control_points: tuple[Point, ...]
    geographic_control_points: tuple[Point, ...]
    aerial_homography: Matrix3
    aerial_bounds: tuple[int, int, int, int]
    aerial_width: int
    aerial_height: int
    physical_width_centimeters: int
    physical_height_centimeters: int
    grid_centimeters: int

    @classmethod
    def from_database(cls, database: str | Path) -> "RoadTransformation":
        database_path = Path(database).expanduser()
        if not database_path.is_file():
            raise FileNotFoundError(f"找不到資料庫: {database_path}")

        with sqlite3.connect(database_path) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT lte, rte, lbe, rbe, lt, rt, lb, rb "
                "FROM program_info_linux LIMIT 1"
            ).fetchone()
        if row is None:
            raise ValueError("program_info_linux 沒有校正資料")

        image_points = (
            _parse_point(row["lt"], name="lt"),
            _parse_point(row["rt"], name="rt"),
            _parse_point(row["rb"], name="rb"),
            _parse_point(row["lb"], name="lb"),
        )
        geographic_points = (
            _parse_point(row["lte"], name="lte"),
            _parse_point(row["rte"], name="rte"),
            _parse_point(row["rbe"], name="rbe"),
            _parse_point(row["lbe"], name="lbe"),
        )
        return cls.from_control_points(image_points, geographic_points)

    @classmethod
    def from_control_points(
        cls,
        image_points: Sequence[Point],
        geographic_points: Sequence[Point],
    ) -> "RoadTransformation":
        """Create a transformation from LT, RT, RB, LB correspondences."""
        if len(image_points) != 4 or len(geographic_points) != 4:
            raise ValueError("道路校正必須恰好包含四組控制點")
        image_points = tuple(image_points)
        geographic_points = tuple(geographic_points)

        latitude_origin = sum(point[0] for point in geographic_points) / len(geographic_points)
        longitude_origin = sum(point[1] for point in geographic_points) / len(geographic_points)
        cosine_origin = math.cos(math.radians(latitude_origin))
        ground_points = tuple(
            (
                EARTH_RADIUS_METERS * cosine_origin * math.radians(lon - longitude_origin),
                EARTH_RADIUS_METERS * math.radians(lat - latitude_origin),
            )
            for lat, lon in geographic_points
        )
        homography = estimate_homography(image_points, ground_points)

        top_width = _wgs84_distance(geographic_points[0], geographic_points[1])
        bottom_width = _wgs84_distance(geographic_points[3], geographic_points[2])
        right_height = _wgs84_distance(geographic_points[1], geographic_points[2])
        left_height = _wgs84_distance(geographic_points[0], geographic_points[3])
        physical_width_centimeters = math.ceil(max(top_width, bottom_width) * 100.0)
        physical_height_centimeters = math.ceil(max(left_height, right_height) * 100.0)
        # Keep aerialmap dimensions compatible with ordinary YUV 4:2:0 video.
        # Normalize here so aerialdata, the JPG, and every derived video share
        # exactly the same coordinate bounds.  Do not let VideoWriter silently
        # crop an odd final row or column later.
        aerial_width = _even_dimension(
            math.ceil(physical_width_centimeters / DEFAULT_GRID_CENTIMETERS) + 1
        )
        aerial_height = _even_dimension(
            math.ceil(physical_height_centimeters / DEFAULT_GRID_CENTIMETERS) + 1
        )
        minimum_x, maximum_x = 0, aerial_width - 1
        minimum_y, maximum_y = 0, aerial_height - 1
        aerial_points = (
            (float(minimum_x), float(minimum_y)),
            (float(maximum_x), float(minimum_y)),
            (float(maximum_x), float(maximum_y)),
            (float(minimum_x), float(maximum_y)),
        )
        aerial_homography = estimate_homography(image_points, aerial_points)
        return cls(
            latitude_origin=latitude_origin,
            longitude_origin=longitude_origin,
            homography=homography,
            image_polygon=image_points,
            image_control_points=image_points,
            geographic_control_points=geographic_points,
            aerial_homography=aerial_homography,
            aerial_bounds=(minimum_x, maximum_x, minimum_y, maximum_y),
            aerial_width=aerial_width,
            aerial_height=aerial_height,
            physical_width_centimeters=physical_width_centimeters,
            physical_height_centimeters=physical_height_centimeters,
            grid_centimeters=DEFAULT_GRID_CENTIMETERS,
        )

    @property
    def inverse_homography(self) -> Matrix3:
        return _inverse3(self.homography)

    def geographic_to_ground(self, latitude: float, longitude: float) -> Point:
        east = (
            EARTH_RADIUS_METERS
            * math.cos(math.radians(self.latitude_origin))
            * math.radians(longitude - self.longitude_origin)
        )
        north = EARTH_RADIUS_METERS * math.radians(latitude - self.latitude_origin)
        return east, north

    def ground_to_geographic(self, east: float, north: float) -> Point:
        latitude = self.latitude_origin + math.degrees(north / EARTH_RADIUS_METERS)
        longitude = self.longitude_origin + math.degrees(
            east
            / (
                EARTH_RADIUS_METERS
                * math.cos(math.radians(self.latitude_origin))
            )
        )
        return latitude, longitude

    def image_to_ground(self, u: float, v: float) -> Point:
        return _apply_homography(self.homography, u, v)

    def ground_to_image(self, east: float, north: float) -> Point:
        return _apply_homography(self.inverse_homography, east, north)

    def image_to_geographic(self, u: float, v: float) -> Point:
        return self.ground_to_geographic(*self.image_to_ground(u, v))

    def geographic_to_image(self, latitude: float, longitude: float) -> Point:
        return self.ground_to_image(*self.geographic_to_ground(latitude, longitude))

    def image_to_aerial(self, u: float, v: float) -> Point:
        """Map a camera pixel to floating-point aerialmap.jpg coordinates."""
        return _apply_homography(self.aerial_homography, u, v)

    def image_to_aerial_index(self, u: float, v: float) -> tuple[int, int]:
        """Map a camera pixel to the nearest valid aerialdata grid cell."""
        x, y = self.image_to_aerial(u, v)
        minimum_x, maximum_x, minimum_y, maximum_y = self.aerial_bounds
        return (
            min(maximum_x, max(minimum_x, int(round(x)))),
            min(maximum_y, max(minimum_y, int(round(y)))),
        )

    def aerial_to_image(self, x: float, y: float) -> Point:
        return _apply_homography(_inverse3(self.aerial_homography), x, y)

    def aerial_to_geographic(self, x: float, y: float) -> Point:
        """Bilinearly interpolate lat/lon from the four marked Earth corners."""
        minimum_x, maximum_x, minimum_y, maximum_y = self.aerial_bounds
        if maximum_x == minimum_x or maximum_y == minimum_y:
            raise ValueError("aerialmap 尺寸無效")
        horizontal = (x - minimum_x) / (maximum_x - minimum_x)
        vertical = (y - minimum_y) / (maximum_y - minimum_y)
        lte, rte, rbe, lbe = self.geographic_control_points

        def interpolate(index: int) -> float:
            return (
                (1.0 - horizontal) * (1.0 - vertical) * lte[index]
                + horizontal * (1.0 - vertical) * rte[index]
                + horizontal * vertical * rbe[index]
                + (1.0 - horizontal) * vertical * lbe[index]
            )

        return interpolate(0), interpolate(1)

    def contains_image_point(self, u: float, v: float) -> bool:
        return _point_in_polygon((u, v), self.image_polygon)

    def local_scale(self, u: float, v: float) -> dict[str, object]:
        """Return local metric pixel vectors, lengths and area at (u, v)."""
        center = self.image_to_ground(u, v)
        right = self.image_to_ground(u + 1.0, v)
        down = self.image_to_ground(u, v + 1.0)
        du = (right[0] - center[0], right[1] - center[1])
        dv = (down[0] - center[0], down[1] - center[1])
        return {
            "du_meters": du,
            "dv_meters": dv,
            "u_centimeters_per_pixel": 100.0 * math.hypot(*du),
            "v_centimeters_per_pixel": 100.0 * math.hypot(*dv),
            "square_centimeters_per_pixel": 10_000.0 * abs(du[0] * dv[1] - du[1] * dv[0]),
        }

    def control_errors(self) -> list[dict[str, object]]:
        errors = []
        for image, geographic in zip(self.image_control_points, self.geographic_control_points):
            expected_ground = self.geographic_to_ground(*geographic)
            mapped_ground = self.image_to_ground(*image)
            error = math.dist(expected_ground, mapped_ground)
            errors.append(
                {
                    "image": image,
                    "geographic": geographic,
                    "mapped_geographic": self.ground_to_geographic(*mapped_ground),
                    "error_meters": error,
                }
            )
        return errors

    def iter_road_pixels(self) -> Iterator[tuple[int, int]]:
        minimum_u = math.floor(min(point[0] for point in self.image_polygon))
        maximum_u = math.ceil(max(point[0] for point in self.image_polygon))
        minimum_v = math.floor(min(point[1] for point in self.image_polygon))
        maximum_v = math.ceil(max(point[1] for point in self.image_polygon))
        for v in range(minimum_v, maximum_v + 1):
            for u in range(minimum_u, maximum_u + 1):
                if self.contains_image_point(u, v):
                    yield u, v

    def to_dict(self) -> dict[str, object]:
        errors = self.control_errors()
        return {
            "model": "local tangent plane + normalized DLT homography",
            "earth_radius_meters": EARTH_RADIUS_METERS,
            "latitude_origin": self.latitude_origin,
            "longitude_origin": self.longitude_origin,
            "homography_image_to_ground": self.homography,
            "homography_ground_to_image": self.inverse_homography,
            "homography_image_to_aerial": self.aerial_homography,
            "aerial_bounds": self.aerial_bounds,
            "aerial_width": self.aerial_width,
            "aerial_height": self.aerial_height,
            "physical_width_centimeters": self.physical_width_centimeters,
            "physical_height_centimeters": self.physical_height_centimeters,
            "grid_centimeters": self.grid_centimeters,
            "image_polygon": self.image_polygon,
            "image_control_points": self.image_control_points,
            "geographic_control_points": self.geographic_control_points,
            "control_errors_meters": [item["error_meters"] for item in errors],
            "control_rmse_meters": math.sqrt(
                sum(float(item["error_meters"]) ** 2 for item in errors) / len(errors)
            ),
        }


@dataclass(frozen=True)
class CameraRegistration:
    """Map the stable video view back to the calibrated reference frame."""

    reference_frame: int
    stable_from_frame: int
    stable_to_reference: Matrix3
    feature_matches: int
    inliers: int
    reprojection_rmse_pixels: float

    def matrix_for_frame(self, frame_number: int) -> Matrix3:
        if frame_number < self.stable_from_frame:
            return [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        return self.stable_to_reference

    def to_dict(self) -> dict[str, object]:
        return {
            "reference_frame": self.reference_frame,
            "stable_from_frame": self.stable_from_frame,
            "stable_to_reference": self.stable_to_reference,
            "feature_matches": self.feature_matches,
            "inliers": self.inliers,
            "reprojection_rmse_pixels": self.reprojection_rmse_pixels,
        }


def estimate_camera_registration(
    video: str | Path,
    transformation: RoadTransformation,
    *,
    reference_frame: int = 0,
    stable_from_frame: int = 1,
    ratio_threshold: float = 0.7,
    ransac_threshold: float = 1.5,
) -> CameraRegistration:
    """Estimate stable-view -> reference-view homography from static features."""
    try:
        import cv2  # type: ignore[import-not-found]
        import numpy as np  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("相機畫面校正需要 OpenCV (cv2) 和 NumPy") from exc
    if reference_frame < 0 or stable_from_frame <= reference_frame:
        raise ValueError("stable_from_frame 必須大於 reference_frame")

    capture = cv2.VideoCapture(str(Path(video).expanduser()))
    if not capture.isOpened():
        raise RuntimeError(f"OpenCV 無法開啟影片: {video}")

    def read_at(frame_number: int):
        capture.set(cv2.CAP_PROP_POS_FRAMES, frame_number)
        ok, frame = capture.read()
        if not ok or frame is None:
            raise RuntimeError(f"無法讀取 registration frame {frame_number}")
        return frame

    try:
        reference = read_at(reference_frame)
        stable = read_at(stable_from_frame)
    finally:
        capture.release()
    if reference.shape != stable.shape:
        raise RuntimeError("registration 兩幀尺寸不同")

    height, width = reference.shape[:2]
    mask = np.zeros((height, width), dtype=np.uint8)
    polygon = np.rint(
        np.asarray(transformation.image_polygon, dtype=np.float64)
    ).astype(np.int32)
    polygon[:, 0] = np.clip(polygon[:, 0], 0, width - 1)
    polygon[:, 1] = np.clip(polygon[:, 1], 0, height - 1)
    cv2.fillPoly(mask, [polygon], 255)

    detector = cv2.SIFT_create(nfeatures=6_000)
    reference_keypoints, reference_descriptors = detector.detectAndCompute(
        cv2.cvtColor(reference, cv2.COLOR_BGR2GRAY), mask
    )
    stable_keypoints, stable_descriptors = detector.detectAndCompute(
        cv2.cvtColor(stable, cv2.COLOR_BGR2GRAY), mask
    )
    if reference_descriptors is None or stable_descriptors is None:
        raise RuntimeError("registration 找不到足夠的靜態特徵")

    pairs = cv2.BFMatcher(cv2.NORM_L2).knnMatch(
        stable_descriptors, reference_descriptors, k=2
    )
    matches = [first for first, second in pairs if first.distance < ratio_threshold * second.distance]
    if len(matches) < 50:
        raise RuntimeError(f"registration 特徵配對不足: {len(matches)}")
    source = np.float32(
        [stable_keypoints[match.queryIdx].pt for match in matches]
    )
    target = np.float32(
        [reference_keypoints[match.trainIdx].pt for match in matches]
    )
    matrix, inlier_mask = cv2.findHomography(
        source,
        target,
        cv2.RANSAC,
        ransac_threshold,
        maxIters=10_000,
        confidence=0.999,
    )
    if matrix is None or inlier_mask is None:
        raise RuntimeError("registration homography 計算失敗")
    inliers = inlier_mask.ravel().astype(bool)
    inlier_count = int(np.count_nonzero(inliers))
    if inlier_count < 40 or inlier_count / len(matches) < 0.5:
        raise RuntimeError(
            f"registration inlier 不足: {inlier_count}/{len(matches)}"
        )
    projected = cv2.perspectiveTransform(
        source[inliers].reshape((-1, 1, 2)), matrix
    ).reshape((-1, 2))
    rmse = float(
        np.sqrt(np.mean(np.sum((projected - target[inliers]) ** 2, axis=1)))
    )
    matrix = matrix / matrix[2, 2]
    return CameraRegistration(
        reference_frame=reference_frame,
        stable_from_frame=stable_from_frame,
        stable_to_reference=[
            [float(value) for value in row] for row in matrix.tolist()
        ],
        feature_matches=len(matches),
        inliers=inlier_count,
        reprojection_rmse_pixels=rmse,
    )


def save_camera_registration(
    registration: CameraRegistration,
    output: str | Path,
) -> Path:
    output_path = Path(output).expanduser()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_name(f".{output_path.name}.partial")
    temporary.write_text(
        json.dumps(registration.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, output_path)
    return output_path


def load_camera_registration(input_path: str | Path) -> CameraRegistration:
    """Load and validate a saved stable-view -> reference-view homography."""
    path = Path(input_path).expanduser()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        matrix = raw["stable_to_reference"]
        if (
            not isinstance(matrix, list)
            or len(matrix) != 3
            or any(not isinstance(row, list) or len(row) != 3 for row in matrix)
        ):
            raise ValueError("stable_to_reference 必須是 3x3 matrix")
        normalized = [[float(value) for value in row] for row in matrix]
        if not all(math.isfinite(value) for row in normalized for value in row):
            raise ValueError("stable_to_reference 含非有限數值")
        if abs(normalized[2][2]) < 1e-12:
            raise ValueError("stable_to_reference matrix 無法正規化")
        scale = normalized[2][2]
        normalized = [[value / scale for value in row] for row in normalized]
        registration = CameraRegistration(
            reference_frame=int(raw["reference_frame"]),
            stable_from_frame=int(raw["stable_from_frame"]),
            stable_to_reference=normalized,
            feature_matches=int(raw["feature_matches"]),
            inliers=int(raw["inliers"]),
            reprojection_rmse_pixels=float(raw["reprojection_rmse_pixels"]),
        )
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError(f"registration JSON 無效: {path}: {exc}") from exc
    if registration.reference_frame < 0:
        raise ValueError("registration reference_frame 不可小於 0")
    if registration.stable_from_frame <= registration.reference_frame:
        raise ValueError("registration stable_from_frame 必須大於 reference_frame")
    return registration


def _quoted_identifier(identifier: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", identifier):
        raise ValueError(f"不安全的 SQLite table 名稱: {identifier!r}")
    return f'"{identifier}"'


def _format_point(point: Point) -> str:
    return ",".join(f"{coordinate:.15g}" for coordinate in point)


def prepare_case_database(
    config: GeoConfig,
    *,
    replace_existing: bool = False,
) -> bool:
    """Create a case DB, optionally replacing an existing DB from template.db.

    Returns True for a newly created case directory and False for a rerun.
    Sibling artifacts such as ``checks/`` and ``sumo/`` are preserved. The
    database is prepared at a temporary path and atomically replaces any old
    case database only after the copy and cleanup both succeed.  Callers that
    only need to ensure a tracking case exists must leave ``replace_existing``
    false so the geocoding tables are not erased.
    """
    case_path = config.case_path
    database = config.database
    new_case = not case_path.exists()
    if case_path.exists():
        if not case_path.is_dir():
            raise ValueError(f"案例路徑存在但不是目錄: {case_path}")
        if not replace_existing:
            if not database.is_file():
                raise FileNotFoundError(f"既有案例缺少資料庫: {database}")
            return False

    template = config.root_path / "trans" / "template.db"
    if not template.is_file():
        raise FileNotFoundError(f"新案例缺少資料庫範本: {template}")

    if new_case:
        case_path.mkdir(parents=False)
    temporary = case_path / f".{config.casename}.db.partial"
    try:
        temporary.unlink(missing_ok=True)
        shutil.copy2(template, temporary)
        with sqlite3.connect(temporary) as connection:
            existing_tables = {
                str(row[0])
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            dynamic_tables = (
                "Frames",
                "aerialdata",
                "carlist",
                "carlist1",
                "carlist2",
                "car_detail",
                "bike_detail",
                "cars_direction",
                "obj_detail",
                "reid",
                "project_info",
            )
            connection.execute("PRAGMA foreign_keys=OFF")
            connection.execute("BEGIN IMMEDIATE")
            for table in dynamic_tables:
                if table in existing_tables:
                    connection.execute(f"DELETE FROM {_quoted_identifier(table)}")
            for table in (
                "carlist1_sources",
                "carlist1_id_map",
                "carlist1_tracks",
                "carlist1_meta",
                "kinematics_samples",
                "kinematics_tracks",
                "kinematics_runs",
            ):
                if table in existing_tables:
                    connection.execute(f"DROP TABLE {_quoted_identifier(table)}")
        os.replace(temporary, database)
    except Exception:
        temporary.unlink(missing_ok=True)
        if new_case:
            try:
                case_path.rmdir()
            except OSError:
                pass
        raise
    return new_case


def save_program_info(config: GeoConfig, database: str | Path) -> None:
    """Persist ini.json fields plus the fixed font in program_info_linux."""
    database_path = Path(database).expanduser()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    expected_columns = (
        "root_path",
        "casename",
        "lte",
        "rte",
        "lbe",
        "rbe",
        "lt",
        "rt",
        "lb",
        "rb",
        "fontname",
    )
    lt, rt, rb, lb = config.image_points
    lte, rte, rbe, lbe = config.geographic_points
    values = {
        "root_path": str(config.root_path),
        "casename": config.casename,
        "lt": _format_point(lt),
        "rt": _format_point(rt),
        "lb": _format_point(lb),
        "rb": _format_point(rb),
        "lte": _format_point(lte),
        "rte": _format_point(rte),
        "lbe": _format_point(lbe),
        "rbe": _format_point(rbe),
        "fontname": "verdana.ttf",
    }

    with sqlite3.connect(database_path) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS program_info_linux ("
            "root_path TEXT, casename TEXT, "
            "lte TEXT, rte TEXT, lbe TEXT, rbe TEXT, "
            "lt TEXT, rt TEXT, lb TEXT, rb TEXT, fontname TEXT)"
        )
        columns = tuple(
            row[1] for row in connection.execute("PRAGMA table_info(program_info_linux)")
        )
        if columns != expected_columns:
            raise ValueError(
                "program_info_linux 欄位必須依序為 "
                f"{expected_columns}，目前是 {columns}"
            )
        rowids = [
            row[0]
            for row in connection.execute(
                "SELECT rowid FROM program_info_linux ORDER BY rowid"
            )
        ]
        if len(rowids) > 1:
            raise ValueError(
                "program_info_linux 必須只有一筆路段設定，"
                f"目前有 {len(rowids)} 筆"
            )
        if rowids:
            assignments = ", ".join(f'"{name}"=?' for name in expected_columns)
            connection.execute(
                f"UPDATE program_info_linux SET {assignments} WHERE rowid=?",
                [values[name] for name in expected_columns] + [rowids[0]],
            )
        else:
            quoted_columns = ",".join(f'"{name}"' for name in expected_columns)
            placeholders = ",".join("?" for _ in expected_columns)
            connection.execute(
                f"INSERT INTO program_info_linux ({quoted_columns}) "
                f"VALUES ({placeholders})",
                [values[name] for name in expected_columns],
            )


def rebuild_mapping_table(
    transformation: RoadTransformation,
    database: str | Path,
    *,
    target_table: str = "aerialdata",
    batch_size: int = 10_000,
    image_width: int | None = None,
    image_height: int | None = None,
) -> int:
    """Atomically replace the camera-pixel mapping table.

    x/y are integer coordinates in aerialmap.jpg.  Latitude/longitude are
    bilinearly interpolated from lte/rte/lbe/rbe.  image_x/image_y are the
    unique integer pixels inside the fixed-camera road polygon.
    """
    database_path = Path(database).expanduser()
    target = _quoted_identifier(target_table)
    expected_columns = ("x", "y", "lat", "lon", "image_x", "image_y")
    unique_index = _quoted_identifier(f"idx_{target_table}_image_xy")
    aerial_index = _quoted_identifier(f"idx_{target_table}_aerial_xy")

    connection = sqlite3.connect(database_path)
    try:
        target_columns = tuple(
            row[1] for row in connection.execute(f"PRAGMA table_info({target})")
        )
        if not target_columns:
            connection.execute(
                f"CREATE TABLE {target} ("
                "x INTEGER NOT NULL, y INTEGER NOT NULL, "
                "lat REAL NOT NULL, lon REAL NOT NULL, "
                "image_x INTEGER NOT NULL, image_y INTEGER NOT NULL, "
                "PRIMARY KEY(image_x,image_y))"
            )
            target_columns = expected_columns
        if target_columns != expected_columns:
            raise ValueError(
                f"{target_table} 欄位必須依序為 {expected_columns}，目前是 {target_columns}"
            )

        connection.execute("BEGIN IMMEDIATE")
        connection.execute(f"DELETE FROM {target}")
        connection.execute(
            f"CREATE UNIQUE INDEX IF NOT EXISTS {unique_index} "
            f"ON {target}(image_x,image_y)"
        )
        connection.execute(
            f"CREATE INDEX IF NOT EXISTS {aerial_index} ON {target}(x,y)"
        )

        insert_mapping = (
            f"INSERT INTO {target}(x,y,lat,lon,image_x,image_y) VALUES(?,?,?,?,?,?)"
        )
        batch: list[tuple[int, int, float, float, int, int]] = []
        pixel_count = 0
        for image_x, image_y in transformation.iter_road_pixels():
            if image_width is not None and not 0 <= image_x < image_width:
                continue
            if image_height is not None and not 0 <= image_y < image_height:
                continue
            aerial_x, aerial_y = transformation.image_to_aerial_index(image_x, image_y)
            latitude, longitude = transformation.aerial_to_geographic(
                aerial_x, aerial_y
            )
            batch.append(
                (aerial_x, aerial_y, latitude, longitude, image_x, image_y)
            )
            pixel_count += 1
            if len(batch) >= batch_size:
                connection.executemany(insert_mapping, batch)
                batch.clear()
        if batch:
            connection.executemany(insert_mapping, batch)

        inserted_count = connection.execute(f"SELECT count(*) FROM {target}").fetchone()[0]
        if inserted_count != pixel_count:
            raise RuntimeError(
                f"映射不完整: 道路像素 {pixel_count}，寫入 {inserted_count}"
            )
        connection.commit()
        return inserted_count
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def refresh_carlist_geocoding(
    database: str | Path,
    *,
    mapping_table: str = "aerialdata",
    search_radius: int = 5,
) -> dict[str, int] | None:
    """Refresh existing carlist aerial coordinates after mapping is rebuilt.

    This uses the same exact-then-nearest lookup order as track_oc. ``None``
    means the database has no carlist table; an empty carlist returns zeros.
    """
    if search_radius < 0:
        raise ValueError("search_radius 不可小於 0")
    database_path = Path(database).expanduser()
    mapping = _quoted_identifier(mapping_table)
    required = {"ct_x", "ct_y", "aer_x", "aer_y", "lat_ct", "lon_ct"}

    with sqlite3.connect(database_path) as connection:
        table_exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='carlist'"
        ).fetchone()
        if table_exists is None:
            return None
        columns = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(carlist)")
        }
        missing = required - columns
        if missing:
            raise ValueError(f"carlist 缺少欄位: {', '.join(sorted(missing))}")

        rows = connection.execute(
            f"SELECT c.rowid,c.ct_x,c.ct_y,m.x,m.y,m.lat,m.lon "
            f"FROM carlist AS c LEFT JOIN {mapping} AS m "
            "ON m.image_x=c.ct_x AND m.image_y=c.ct_y"
        ).fetchall()
        updates: list[tuple[int, int, float, float, int]] = []
        exact = 0
        nearest = 0
        unavailable = 0
        for rowid, image_x, image_y, x, y, latitude, longitude in rows:
            if x is not None:
                exact += 1
                match = (x, y, latitude, longitude)
            else:
                match = None
                for radius in range(1, search_radius + 1):
                    match = connection.execute(
                        f"SELECT x,y,lat,lon FROM {mapping} "
                        "WHERE image_x BETWEEN ? AND ? "
                        "AND image_y BETWEEN ? AND ? "
                        "ORDER BY image_y,image_x LIMIT 1",
                        (
                            int(image_x) - radius,
                            int(image_x) + radius,
                            int(image_y) - radius,
                            int(image_y) + radius,
                        ),
                    ).fetchone()
                    if match is not None:
                        nearest += 1
                        break
                if match is None:
                    unavailable += 1
                    match = (0, 0, 0.0, 0.0)
            updates.append(
                (int(match[0]), int(match[1]), float(match[2]), float(match[3]), rowid)
            )

        connection.executemany(
            "UPDATE carlist SET aer_x=?,aer_y=?,lat_ct=?,lon_ct=? WHERE rowid=?",
            updates,
        )
        connection.commit()
    return {
        "rows": len(rows),
        "exact": exact,
        "nearest": nearest,
        "unavailable": unavailable,
    }


def export_mapping_table_csv(
    database: str | Path,
    table: str,
    output: str | Path,
) -> int:
    """Export the six-column SQLite mapping table without recomputation."""
    database_path = Path(database).expanduser()
    output_path = Path(output).expanduser()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    quoted_table = _quoted_identifier(table)
    count = 0
    with sqlite3.connect(database_path) as connection, output_path.open(
        "w", newline="", encoding="utf-8"
    ) as stream:
        writer = csv.writer(stream)
        writer.writerow(("x", "y", "lat", "lon", "image_x", "image_y"))
        for row in connection.execute(
            f"SELECT x,y,lat,lon,image_x,image_y FROM {quoted_table} "
            "ORDER BY image_y,image_x"
        ):
            writer.writerow(row)
            count += 1
    return count


def probe_video(video: str | Path) -> dict[str, float | int] | None:
    """Read video metadata when OpenCV is available.

    Video decoding is not required for a fixed-camera homography, so OpenCV
    remains optional.  Returning None means only that metadata probing was
    skipped; calibration and coordinate conversion are unaffected.
    """
    try:
        import cv2  # type: ignore[import-not-found]
    except ImportError:
        return None

    capture = cv2.VideoCapture(str(Path(video).expanduser()))
    try:
        if not capture.isOpened():
            raise ValueError(f"無法開啟影片: {video}")
        return {
            "width": int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
            "height": int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
            "fps": float(capture.get(cv2.CAP_PROP_FPS)),
            "frame_count": int(capture.get(cv2.CAP_PROP_FRAME_COUNT)),
        }
    finally:
        capture.release()


def read_first_frame(video: str | Path):
    """Decode the first video frame and return it with basic metadata."""
    try:
        import cv2  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("產生 aerialmap.jpg 需要 OpenCV (cv2)") from exc

    video_path = Path(video).expanduser()
    if not video_path.is_file():
        raise FileNotFoundError(f"找不到影片: {video_path}")
    capture = cv2.VideoCapture(str(video_path))
    try:
        if not capture.isOpened():
            raise RuntimeError(f"OpenCV 無法開啟影片: {video_path}")
        metadata: dict[str, float | int] = {
            "width": int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
            "height": int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
            "fps": float(capture.get(cv2.CAP_PROP_FPS)),
            "frame_count": int(capture.get(cv2.CAP_PROP_FRAME_COUNT)),
        }
        ok, frame = capture.read()
        if not ok or frame is None:
            raise RuntimeError(f"無法讀取影片第一幀: {video_path}")
        return frame, metadata
    finally:
        capture.release()


def draw_aerialmap(
    transformation: RoadTransformation,
    database: str | Path,
    video: str | Path,
    output: str | Path,
    *,
    table: str = "aerialdata",
    jpeg_quality: int = 95,
    batch_size: int = 50_000,
) -> dict[str, int | float | str]:
    """Render aerialmap.jpg from the first frame and the generated mapping."""
    try:
        import cv2  # type: ignore[import-not-found]
        import numpy as np  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("產生 aerialmap.jpg 需要 OpenCV (cv2) 和 NumPy") from exc

    database_path = Path(database).expanduser()
    output_path = Path(output).expanduser()
    if not database_path.is_file():
        raise FileNotFoundError(f"找不到資料庫: {database_path}")
    quoted_table = _quoted_identifier(table)

    frame, video_metadata = read_first_frame(video)
    frame_height, frame_width = frame.shape[:2]
    aerial_width = transformation.aerial_width
    aerial_height = transformation.aerial_height
    if frame_width != video_metadata["width"] or frame_height != video_metadata["height"]:
        raise RuntimeError("第一幀尺寸與影片中繼資料不一致")

    # OpenCV performs inverse sampling, filling gaps left by rounded forward
    # mappings. Exact aerialdata mappings below then replace those pixels.
    homography = np.asarray(transformation.aerial_homography, dtype=np.float64)
    aerial_image = cv2.warpPerspective(
        frame,
        homography,
        (aerial_width, aerial_height),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0),
    )
    color_sums = np.zeros((aerial_height, aerial_width, 3), dtype=np.uint64)
    color_counts = np.zeros((aerial_height, aerial_width), dtype=np.uint32)
    input_rows = 0

    with sqlite3.connect(database_path) as connection:
        bounds = connection.execute(
            f"SELECT min(x),max(x),min(y),max(y),"
            f"min(image_x),max(image_x),min(image_y),max(image_y),count(*) "
            f"FROM {quoted_table}"
        ).fetchone()
        if bounds is None or bounds[-1] == 0:
            raise ValueError(f"{table} 沒有映射資料")
        min_x, max_x, min_y, max_y, min_ix, max_ix, min_iy, max_iy, _ = bounds
        if min_x < 0 or max_x >= aerial_width or min_y < 0 or max_y >= aerial_height:
            raise ValueError(
                f"{table} 的 aerial 座標超出 {aerial_width}x{aerial_height}: "
                f"x={min_x}..{max_x}, y={min_y}..{max_y}"
            )
        if min_ix < 0 or max_ix >= frame_width or min_iy < 0 or max_iy >= frame_height:
            raise ValueError(
                f"{table} 的相機座標超出 {frame_width}x{frame_height}: "
                f"x={min_ix}..{max_ix}, y={min_iy}..{max_iy}"
            )

        cursor = connection.execute(
            f"SELECT x,y,image_x,image_y FROM {quoted_table}"
        )
        while True:
            rows = cursor.fetchmany(batch_size)
            if not rows:
                break
            coordinates = np.asarray(rows, dtype=np.int32)
            aerial_x = coordinates[:, 0]
            aerial_y = coordinates[:, 1]
            image_x = coordinates[:, 2]
            image_y = coordinates[:, 3]
            colors = frame[image_y, image_x].astype(np.uint64)
            np.add.at(color_counts, (aerial_y, aerial_x), 1)
            for channel in range(3):
                np.add.at(
                    color_sums[:, :, channel],
                    (aerial_y, aerial_x),
                    colors[:, channel],
                )
            input_rows += len(rows)

    directly_mapped = color_counts > 0
    aerial_image[directly_mapped] = (
        color_sums[directly_mapped]
        / color_counts[directly_mapped, np.newaxis]
    ).round().clip(0, 255).astype(np.uint8)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    backup = output_path.with_name(f"{output_path.stem}.backup{output_path.suffix}")
    if output_path.is_file() and not backup.exists():
        shutil.copy2(output_path, backup)
    if not cv2.imwrite(
        str(output_path),
        aerial_image,
        [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality],
    ):
        raise RuntimeError(f"無法寫入圖片: {output_path}")

    directly_mapped_pixels = int(np.count_nonzero(directly_mapped))
    return {
        "output": str(output_path),
        "backup": str(backup) if backup.exists() else "",
        "aerial_width": aerial_width,
        "aerial_height": aerial_height,
        "mapping_rows": input_rows,
        "directly_mapped_pixels": directly_mapped_pixels,
        "duplicate_mappings": input_rows - directly_mapped_pixels,
        "homography_filled_pixels": (
            aerial_width * aerial_height - directly_mapped_pixels
        ),
    }


def draw_registered_aerial_video(
    transformation: RoadTransformation,
    registration: CameraRegistration,
    video: str | Path,
    output: str | Path,
    *,
    codec: str = "mp4v",
    max_frames: int | None = None,
    force: bool = False,
) -> dict[str, int | float | str]:
    """Warp every source frame into the frame-0 aerial coordinate system."""
    try:
        import cv2  # type: ignore[import-not-found]
        import numpy as np  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("逐幀 aerial 影片需要 OpenCV (cv2) 和 NumPy") from exc
    if len(codec) != 4:
        raise ValueError("codec 必須是四個字元，例如 mp4v")
    if max_frames is not None and max_frames < 1:
        raise ValueError("max_frames 必須大於 0")

    video_path = Path(video).expanduser()
    output_path = Path(output).expanduser()
    if not video_path.is_file():
        raise FileNotFoundError(f"找不到影片: {video_path}")
    if output_path.exists() and not force:
        raise FileExistsError(f"輸出已存在；如要覆蓋請加 --force: {output_path}")

    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise RuntimeError(f"OpenCV 無法開啟影片: {video_path}")
    fps = float(capture.get(cv2.CAP_PROP_FPS))
    total_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    if fps <= 0 or total_frames <= 0:
        capture.release()
        raise RuntimeError(f"影片資訊無效: fps={fps}, frames={total_frames}")
    target_frames = min(total_frames, max_frames) if max_frames else total_frames

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_name(
        f".{output_path.stem}.partial{output_path.suffix}"
    )
    temporary.unlink(missing_ok=True)
    writer = cv2.VideoWriter(
        str(temporary),
        cv2.VideoWriter_fourcc(*codec),
        fps,
        (transformation.aerial_width, transformation.aerial_height),
    )
    if not writer.isOpened():
        capture.release()
        raise RuntimeError(f"無法建立輸出影片: {temporary}")

    aerial = np.asarray(transformation.aerial_homography, dtype=np.float64)
    registered_aerial = aerial @ np.asarray(
        registration.stable_to_reference, dtype=np.float64
    )
    written = 0
    started = time.monotonic()
    completed = False
    try:
        while written < target_frames:
            ok, frame = capture.read()
            if not ok or frame is None:
                break
            matrix = (
                aerial
                if written < registration.stable_from_frame
                else registered_aerial
            )
            warped = cv2.warpPerspective(
                frame,
                matrix,
                (transformation.aerial_width, transformation.aerial_height),
                flags=cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_CONSTANT,
                borderValue=(0, 0, 0),
            )
            writer.write(warped)
            written += 1
            if written == 1 or written % 250 == 0:
                elapsed = max(time.monotonic() - started, 1e-9)
                print(
                    f"\rDrawing registered aerial {written}/{target_frames} "
                    f"({written / elapsed:.2f} fps)",
                    end="",
                    flush=True,
                )
        completed = written == target_frames and written > 0
    finally:
        capture.release()
        writer.release()
        print()

    if not completed:
        temporary.unlink(missing_ok=True)
        raise RuntimeError("逐幀 aerial 場景影片沒有完整產生")
    os.replace(temporary, output_path)
    return {
        "input": str(video_path),
        "output": str(output_path),
        "width": transformation.aerial_width,
        "height": transformation.aerial_height,
        "fps": fps,
        "frames": written,
        "elapsed_seconds": time.monotonic() - started,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="建立道路像素經緯度對照表，並由影片第一幀產生 aerialmap.jpg",
    )
    parser.add_argument(
        "--json",
        type=Path,
        required=True,
        help="本次路段的 JSON 設定檔",
    )
    parser.add_argument("--pixel", nargs=2, type=float, metavar=("U", "V"), help="查詢影像像素的經緯度")
    parser.add_argument(
        "--geographic",
        nargs=2,
        type=float,
        metavar=("LAT", "LON"),
        help="反向查詢經緯度的影像像素",
    )
    parser.add_argument("--export-csv", type=Path, help="將重建後的結果表匯出成 CSV")
    parser.add_argument(
        "--calibration-json",
        type=Path,
        help="另將計算後的完整校正參數輸出為 JSON",
    )
    parser.add_argument("--target-table", default="aerialdata", help="每次清空並重建的結果表")
    parser.add_argument("--no-write", action="store_true", help="只計算／查詢，不重建資料表")
    parser.add_argument(
        "--no-refresh-carlist",
        action="store_true",
        help="重建 aerialdata 時先不更新 carlist 的動態幀座標",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="aerialmap JPG；預設為資料庫同目錄/aerialmap.jpg",
    )
    parser.add_argument(
        "--jpeg-quality", type=int, default=95, choices=range(1, 101)
    )
    parser.add_argument(
        "--no-draw",
        action="store_true",
        help="重建 aerialdata，但不產生 aerialmap.jpg",
    )
    parser.add_argument(
        "--aerial-video",
        type=Path,
        help="將原始影片每一幀校正後轉成 aerial 場景影片",
    )
    parser.add_argument(
        "--registration-json",
        type=Path,
        help="相機 registration JSON；預設為案例目錄/camera_registration.json",
    )
    parser.add_argument(
        "--stable-from-frame",
        type=int,
        default=1,
        help="從此幀開始套用相機 registration；songshan13 為 1",
    )
    parser.add_argument("--aerial-video-max-frames", type=int)
    parser.add_argument("--aerial-video-codec", default="mp4v")
    parser.add_argument("--force-aerial-video", action="store_true")
    parser.add_argument("--strict-video", action="store_true", help="影片不存在時視為錯誤")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _build_parser().parse_args(argv)
    try:
        config = load_ini(arguments.json)
        transformation = RoadTransformation.from_control_points(
            config.image_points,
            config.geographic_points,
        )
    except (FileNotFoundError, OSError, ValueError, RuntimeError) as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2

    database = config.database
    video = config.video
    print(f"設定檔: {arguments.json.expanduser()}")
    print(f"案例: {config.casename}")
    print(f"案例目錄: {config.case_path}")

    drawing_requested = (
        (not arguments.no_write and not arguments.no_draw)
        or arguments.aerial_video is not None
    )
    video_metadata: dict[str, float | int] | None = None
    if not video.is_file():
        message = f"找不到影片（座標校正仍可使用）: {video}"
        if arguments.strict_video or drawing_requested:
            print(f"錯誤: {message}", file=sys.stderr)
            return 2
        print(f"警告: {message}", file=sys.stderr)
    else:
        print(f"影片: {video}")
        try:
            video_metadata = probe_video(video)
        except ValueError as exc:
            print(f"錯誤: {exc}", file=sys.stderr)
            return 2
        if video_metadata is not None:
            print(
                "影片資訊: "
                f"{video_metadata['width']}x{video_metadata['height']}, "
                f"{video_metadata['fps']:.6g} fps, "
                f"{video_metadata['frame_count']} frames"
            )
            width = int(video_metadata["width"])
            height = int(video_metadata["height"])
            outside = [
                point
                for point in transformation.image_control_points
                if not (0 <= point[0] < width and 0 <= point[1] < height)
            ]
            if outside:
                print(f"警告: 標定點超出影片畫面: {outside}", file=sys.stderr)

    calibration = transformation.to_dict()
    print(f"資料庫: {database}")
    print(
        "局部原點: "
        f"({transformation.latitude_origin:.12f}, "
        f"{transformation.longitude_origin:.12f})"
    )
    print("影像到地面的 Homography:")
    for row in transformation.homography:
        print("  " + " ".join(f"{value: .12g}" for value in row))
    print(f"四點回投 RMSE: {calibration['control_rmse_meters']:.9g} m")
    print(
        "aerialmap: "
        f"{transformation.aerial_width}x{transformation.aerial_height} pixels, "
        f"實體上限 {transformation.physical_width_centimeters}x"
        f"{transformation.physical_height_centimeters} cm, "
        f"grid={transformation.grid_centimeters} cm"
    )
    print("影像到衛星圖 x/y 的 Homography:")
    for row in transformation.aerial_homography:
        print("  " + " ".join(f"{value: .12g}" for value in row))

    if arguments.pixel:
        u, v = arguments.pixel
        model_latitude, model_longitude = transformation.image_to_geographic(u, v)
        east, north = transformation.image_to_ground(u, v)
        aerial_x, aerial_y = transformation.image_to_aerial_index(u, v)
        latitude, longitude = transformation.aerial_to_geographic(aerial_x, aerial_y)
        scale = transformation.local_scale(u, v)
        print(
            f"像素 ({u:g}, {v:g}) -> "
            f"aerialdata lat/lon ({latitude:.12f}, {longitude:.12f}), "
            f"ground ({east:.6f}, {north:.6f}) m"
        )
        print(f"衛星圖座標: ({aerial_x}, {aerial_y})")
        print(
            "地面 Homography 未取整估計: "
            f"({model_latitude:.12f}, {model_longitude:.12f})"
        )
        print(
            "局部尺度: "
            f"u={scale['u_centimeters_per_pixel']:.6f} cm/px, "
            f"v={scale['v_centimeters_per_pixel']:.6f} cm/px, "
            f"area={scale['square_centimeters_per_pixel']:.6f} cm²/px"
        )
        print(f"位於標定道路內: {transformation.contains_image_point(u, v)}")

    if arguments.geographic:
        latitude, longitude = arguments.geographic
        u, v = transformation.geographic_to_image(latitude, longitude)
        print(f"lat/lon ({latitude:.12f}, {longitude:.12f}) -> 像素 ({u:.6f}, {v:.6f})")
        print(f"位於標定道路內: {transformation.contains_image_point(u, v)}")

    # Initialize a new project before writing any optional artifact beneath
    # its case directory.  Otherwise --calibration-json can create the
    # directory first and make prepare_case_database() mistake it for a broken
    # existing project.
    new_case: bool | None = None
    if not arguments.no_write:
        try:
            new_case = prepare_case_database(config, replace_existing=True)
        except (sqlite3.Error, OSError, ValueError, RuntimeError) as exc:
            print(f"案例初始化失敗: {exc}", file=sys.stderr)
            return 2

    if arguments.calibration_json:
        output = arguments.calibration_json.expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(calibration, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已寫入校正參數: {output}")

    if not arguments.no_write:
        try:
            if new_case:
                print(f"已建立新案例目錄: {config.case_path}")
                print(
                    "已從 template.db 建立案例資料庫: "
                    f"{database}"
                )
            else:
                print(f"既有案例重跑，已從 template.db 重建資料庫: {database}")
            save_program_info(config, database)
            print("已保存人工標定資料: program_info_linux")
            count = rebuild_mapping_table(
                transformation,
                database,
                target_table=arguments.target_table,
                image_width=(
                    int(video_metadata["width"])
                    if video_metadata is not None
                    else None
                ),
                image_height=(
                    int(video_metadata["height"])
                    if video_metadata is not None
                    else None
                ),
            )
            refreshed = (
                None
                if arguments.no_refresh_carlist
                else refresh_carlist_geocoding(
                    database,
                    mapping_table=arguments.target_table,
                )
            )
        except (sqlite3.Error, OSError, ValueError, RuntimeError) as exc:
            print(f"寫入失敗，資料庫已 rollback: {exc}", file=sys.stderr)
            return 2
        print(
            f"已先清空再寫入 {arguments.target_table}: {count} 筆 "
            "(x,y,lat,lon,image_x,image_y)"
        )
        if refreshed is not None and refreshed["rows"]:
            print(
                "已同步 carlist aerial 座標: "
                f"{refreshed['rows']} 筆，exact={refreshed['exact']}，"
                f"nearest={refreshed['nearest']}，"
                f"unavailable={refreshed['unavailable']}"
            )
        elif arguments.no_refresh_carlist:
            print("依 --no-refresh-carlist 略過 carlist geocoding；新資料庫 carlist 為空")

        if not arguments.no_draw:
            aerialmap_output = (
                arguments.output.expanduser()
                if arguments.output is not None
                else database.parent / "aerialmap.jpg"
            )
            try:
                draw_result = draw_aerialmap(
                    transformation,
                    database,
                    video,
                    aerialmap_output,
                    table=arguments.target_table,
                    jpeg_quality=arguments.jpeg_quality,
                )
            except (FileNotFoundError, OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
                print(f"aerialmap 產生失敗: {exc}", file=sys.stderr)
                return 2
            print(
                f"已產生 aerialmap: {draw_result['aerial_width']}x"
                f"{draw_result['aerial_height']}, "
                f"直接映射 {draw_result['directly_mapped_pixels']} pixels, "
                f"重複映射 {draw_result['duplicate_mappings']} pixels"
            )
            if draw_result["backup"]:
                print(f"舊圖備份: {draw_result['backup']}")
            print(f"aerialmap 輸出: {draw_result['output']}")

    if arguments.aerial_video is not None:
        try:
            registration = estimate_camera_registration(
                video,
                transformation,
                reference_frame=0,
                stable_from_frame=arguments.stable_from_frame,
            )
            registration_output = (
                arguments.registration_json.expanduser()
                if arguments.registration_json is not None
                else config.case_path / "camera_registration.json"
            )
            save_camera_registration(registration, registration_output)
            aerial_video_result = draw_registered_aerial_video(
                transformation,
                registration,
                video,
                arguments.aerial_video,
                codec=arguments.aerial_video_codec,
                max_frames=arguments.aerial_video_max_frames,
                force=arguments.force_aerial_video,
            )
        except (
            FileExistsError,
            FileNotFoundError,
            OSError,
            RuntimeError,
            ValueError,
        ) as exc:
            print(f"逐幀 aerial 場景影片失敗: {exc}", file=sys.stderr)
            return 2
        print(
            "相機 registration: "
            f"matches={registration.feature_matches}，"
            f"inliers={registration.inliers}，"
            f"RMSE={registration.reprojection_rmse_pixels:.6g} px"
        )
        print(f"registration 輸出: {registration_output}")
        print(
            "逐幀 aerial 場景影片: "
            f"{aerial_video_result['width']}x{aerial_video_result['height']}，"
            f"fps={aerial_video_result['fps']:.6g}，"
            f"frames={aerial_video_result['frames']}"
        )
        print(f"逐幀 aerial 輸出: {aerial_video_result['output']}")

    if arguments.export_csv:
        try:
            count = export_mapping_table_csv(
                database,
                arguments.target_table,
                arguments.export_csv,
            )
        except (sqlite3.Error, OSError, ValueError) as exc:
            print(f"CSV 匯出失敗: {exc}", file=sys.stderr)
            return 2
        print(f"已匯出 {count} 筆結果: {arguments.export_csv.expanduser()}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
