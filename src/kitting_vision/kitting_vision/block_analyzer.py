"""
==============================================================================
block_analyzer.py (kitting_vision)
높이 지도에서 블록 윗면을 찾고, 크기·중심·짧은 축 방향·기울기·손가락 틈을 계산한다.

[단계] 3단계 (detect_block, estimate_stock). 5단계의 inspect_box(남는 블록)도 쓴다.
[순서] (D08 4.2 윗면 찾기, 4.3 크기와 자세)
  1) find_faces: 바닥 + block_min_height 넘게 높은 칸을 높이 띠(top_band_mm)로 나눠 덩어리를 만든다.
     남은 칸의 맨 위 높이(top_percentile)를 잡고 그 ±띠 안의 칸을 이어 덩어리로 나누고,
     그 칸을 지운 뒤 다시 한다. 덩어리 하나가 윗면 하나다. 겹친 곳은 위쪽 덩어리가 윗면이다.
  2) 윗면 점(그 칸에 든 점 중 윗면 높이 ±띠)으로 최소 면적 사각형과 평면을 맞춘다.
     이때 띠는 최대 6 mm 다 (FIT_BAND_MAX_M, 12-02).
  3) 크기: 25×25 → 1x1 (둘레 약 25 mm 아래에 바탕이 보이면 2x2 손잡이), 25×50 → 1x2.
     맞닿은 같은 높이의 블록이 한 덩어리로 보이면 기대 크기로 나눈다 (split_face).
  4) 위에서 찾은 블록 바로 아래의 낮은 덩어리(겹친 아래 블록, 2x2 바탕)는 블록으로 세지 않는다.
  5) 블록마다 색(color_segmentation), 기울기, 손가락 틈, 높이로 센 겹친 수를 정한다.
     블록 이름(item_code)은 '<크기>_<색>' 이다. products.yaml 의 item_code 가 아니다
     (S5 1x2_yellow_2 도 1x2_yellow 로 본다, 12-02).
[사용]
  height_map = build_height_map(bundle, center, yaw, half_u, half_v, GRID_RESOLUTION_M)
  blocks = find_blocks(height_map, labels, config, floor_z, bundle.shape)
[근거] D08 4.1 ~ 4.4, vision.yaml processing·block·stock, D12 5.4 (가이드), D09 (손가락 깊이)
[!] rclpy 를 import 하지 않는다 (D08 2.2).
[!] 길이 m, 각도 rad. 높이는 모두 base_link z 다.
[주의] 아래 코드 상수(GRID_RESOLUTION_M 등)는 vision.yaml 에 없는 제안값이다.
       실물 시험(VT-2, VT-3)에서 바꿔야 하면 vision.yaml 키로 옮기고 4명에게 알린다.
[설계서와의 차이]
  - 같은 높이에서 맞닿은 블록이 한 덩어리로 보일 때 기대 크기로 나누는 단계(split_face)를 더했다.
    깊이 영상에서 2 mm 보다 좁은 틈은 보이지 않기 때문이다 (제안). 1x2 두 개가 붙어 50×50 으로
    보이면 나눌 방향을 알 수 없어 크기 모름("")으로 둔다.
  - 손가락 틈 검사에서 점이 없는 칸(가려짐)은 장애물로 보지 않되, 띠 칸의 절반 넘게 점이 없으면
    틈이 없다고 본다 (GAP_MIN_COVERAGE, 제안).
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  np.ndarray: NumPy 의 n차원 배열(n-dimensional array). 같은 자료형 숫자를 표처럼 칸마다 담는다
  np: 배열 계산 패키지 NumPy 를 부르는 관례 별명 (import numpy as np)
  dtype: 배열 칸의 자료형(data type). 이름 끝 숫자는 비트 수 (uint8 은 8비트)
  uint, int, float: dtype 이름. 부호 없는 정수(uint8 은 0~255), 정수, 실수
  nan: 값 없음 표시(not a number). 깊이가 빈 픽셀처럼 잴 수 없는 칸. nanmedian 은 nan 을 뺀 중앙값
  isfinite: nan 이나 무한대가 아닌 보통 숫자인지 (is finite)
  cv2: 영상 처리 패키지 OpenCV 의 Python 모듈 이름 (판 번호와 상관없이 cv2)
  형태학 연산: dilate 는 덩어리를 부풀린다(팽창)
  connectedComponents: 이어진 픽셀 덩어리마다 번호(label)를 붙인다
  x, y, z: 3차원 좌표 성분 (m). 어느 좌표계인지는 변수 이름이나 주석에 적었다
  rclpy: ROS 2 의 Python 클라이언트 라이브러리 (ROS Client Library for Python)
  이름 끝 단위: _m 미터, _m2 제곱미터, _rad 라디안
  _: 받기만 하고 쓰지 않는 값 자리 (Python 관례)
==============================================================================
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import cv2
import numpy as np

from kitting_vision.color_segmentation import ColorLabels, majority_color
from kitting_vision.config import VisionConfig
from kitting_vision.geometry import (
    HeightMap,
    PlanarPose,
    RectangleFit,
    fit_plane,
    fit_rectangle,
    tilt_from_vertical,
    to_local,
    wrap_half_pi,
)

#: 높이 지도 칸 한 변 (m, 제안). 0.3 m 에서 픽셀 약 0.3 mm, 0.5 m 에서 약 0.9 mm (D08 7.2)
GRID_RESOLUTION_M = 0.002
#: 윗면 후보로 볼 최소 넓이 (블록 한 칸 25×25 대비, 제안). 더 작으면 옆면·잡음으로 본다
MIN_FACE_AREA_RATIO = 0.35
#: 높이 띠로 나누는 최대 횟수 (제안). 블록 4단 + 바탕 + 잡음보다 넉넉히
MAX_LAYERS = 12
#: 아래 덩어리를 '위 블록에 가려진 아래층'으로 볼 범위: 위 블록 사각형 + 이 비율 × 한 변 (제안)
UNDER_MARGIN_RATIO = 0.25
#: 크기를 모르는 아래 덩어리는 더 넓게(이 비율 × 한 변) 위 블록의 일부로 본다 (제안)
UNDER_MARGIN_UNKNOWN_RATIO = 0.75
#: 2x2 바탕 띠: 손잡이 가장자리 + 이만큼 ~ 바탕 가장자리 − 이만큼 (m, 제안)
RING_EDGE_MARGIN_M = 0.003
#: 2x2 바탕 띠에서 점이 있는 칸의 최소 비율 (제안). 이보다 적으면 2x2 로 보지 않는다
RING_MIN_COVERAGE = 0.5
#: 손가락 틈 띠에서 점이 있는 칸의 최소 비율 (제안)
GAP_MIN_COVERAGE = 0.5
#: 손가락 틈 띠에서 '너무 높은 칸'을 봐줄 최대 비율 (튀는 점, 제안)
GAP_MAX_BLOCKED_SHARE = 0.05
#: 윗면 평면·사각형을 맞출 때 쓰는 높이 띠의 상한 (m).
#  면 나누기 띠(vision.yaml top_band_mm)를 넓혀도 기울기·크기는 이 띠 안의 점으로만 잰다.
#  블록 가장자리의 번진 깊이 점이 섞이지 않게 한다.
#! [이력] 12-02 문강호 추가. top_band 6 -> 10 뒤 높이 450 전체 관찰에서
#         기울어짐 표시가 3자리 -> 6자리로 늘어나서, 맞춤 띠만 6 mm 로 되돌렸다.
FIT_BAND_MAX_M = 0.006


# ---------------- 1) 윗면 덩어리 ----------------
@dataclass
class Face:
    """높이 지도에서 찾은 윗면 하나."""

    #: 윗면 칸 (cell_count_v, cell_count_u) bool
    cells: np.ndarray
    #: 윗면 점 번호 (HeightMap.points 의 행)
    point_index: np.ndarray
    #: 윗면 높이 (m, 윗면 점 z 의 중앙값)
    top_z: float
    #: 윗면 점 XY 에 맞춘 사각형
    rectangle: RectangleFit
    #: 윗면 법선 (base, +z 쪽)
    normal: np.ndarray
    #: 법선이 수직에서 기운 각 (rad)
    tilt_rad: float
    #: 윗면 칸 넓이 ÷ 사각형 넓이 (0 ~ 1)
    fill_ratio: float


def _make_face(
    height_map: HeightMap, cells: np.ndarray, band: float, grow: bool = True
) -> Face | None:
    """칸 덩어리 → Face. 점이 너무 적거나 평면을 못 맞추면 None.

    [인자] grow: 경계 칸도 쓰려고 덩어리를 한 칸 넓혀 점을 고른다. 나눈 조각(split_face)은
           옆 조각의 점이 섞이지 않게 넓히지 않는다
    """
    cell_z = height_map.z[cells]
    top_cell = float(np.nanmedian(cell_z))
    # 높이 띠로 바닥 점을 뺀다
    if grow:
        grown = cv2.dilate(cells.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    else:
        grown = cells
    # 기울기·크기는 좁은 띠로 잰다 (면 나누기 띠 band 가 넓어도 최대 FIT_BAND_MAX_M)
    fit_band = min(band, FIT_BAND_MAX_M)
    indices = height_map.cell_points(grown, top_cell - fit_band, top_cell + fit_band)
    if len(indices) < 10:
        return None
    points = height_map.points[indices]
    rectangle = fit_rectangle(points[:, :2])
    plane = fit_plane(points)
    if rectangle is None or plane is None:
        return None
    area = float(np.count_nonzero(cells)) * height_map.resolution**2
    return Face(
        cells=cells,
        point_index=indices,
        top_z=float(np.median(points[:, 2])),
        rectangle=rectangle,
        normal=plane.normal,
        tilt_rad=tilt_from_vertical(plane.normal),
        fill_ratio=min(1.0, area / max(rectangle.area_m2, 1e-9)),
    )


def find_faces(height_map: HeightMap, floor_z: float, config: VisionConfig) -> list[Face]:
    """바닥보다 높은 칸을 높이 띠로 나눠 윗면 덩어리를 찾는다 (D08 4.2의 2·3).

    [반환] 윗면 목록, 높은 것부터
    [!] 백분위수는 np.percentile 대신 정렬해서 고른다. numpy 1.21(VM)과 2.x 의 인자 이름이 달라서다.
    """
    processing = config.processing
    band = processing.top_band_m
    occupied = np.isfinite(height_map.z) & (height_map.z > floor_z + processing.block_min_height_m)
    assigned = np.zeros_like(occupied)
    min_cells = MIN_FACE_AREA_RATIO * config.block.unit_m**2 / height_map.resolution**2
    faces: list[Face] = []
    for _ in range(MAX_LAYERS):
        candidates = occupied & ~assigned
        if np.count_nonzero(candidates) < min_cells:
            break
        values = np.sort(height_map.z[candidates])
        top = float(values[int(round(processing.top_percentile / 100.0 * (len(values) - 1)))])
        layer = candidates & (height_map.z >= top - band) & (height_map.z <= top + band)
        label_count, labels = cv2.connectedComponents(layer.astype(np.uint8), connectivity=8)
        for label in range(1, label_count):
            component = labels == label
            if np.count_nonzero(component) >= min_cells:
                face = _make_face(height_map, component, band)
                if face is not None:
                    faces.append(face)
        assigned |= layer
    faces.sort(key=lambda face: face.top_z, reverse=True)
    return faces


# ---------------- 2) 크기 ----------------
def size_class(rectangle: RectangleFit, config: VisionConfig) -> str:
    """윗면 사각형 → "1x1" | "1x2" | "base"(50×50) | "" (D08 4.3, 허용치 ±size_tolerance)."""
    unit = config.block.unit_m
    tolerance = config.block.size_tolerance_m

    def near(first: float, second: float) -> bool:
        return abs(first - second) <= tolerance

    if near(rectangle.short_m, unit) and near(rectangle.long_m, unit):
        return "1x1"
    if near(rectangle.short_m, unit) and near(rectangle.long_m, 2 * unit):
        return "1x2"
    if near(rectangle.short_m, 2 * unit) and near(rectangle.long_m, 2 * unit):
        return "base"
    return ""


def _to_local(height_map: HeightMap, rectangle: RectangleFit) -> tuple[np.ndarray, np.ndarray]:
    """칸 중심을 윗면 좌표 (along_short: 짧은 축, along_long: 긴 축) 로 바꾼다.

    [반환] (cell_count_v, cell_count_u) 꼴 배열 두 개
    """
    x, y = height_map.xy_centers()
    return to_local(np.stack([x, y], axis=-1), rectangle.center, rectangle.short_axis)


def is_2x2_handle(height_map: HeightMap, face: Face, floor_z: float, config: VisionConfig) -> bool:
    """25×25 윗면 둘레로 handle_drop 아래에 바탕이 보이면 2x2 손잡이다 (D08 4.3).

    둘레 띠 = 윗면 중심에서 (반 칸 + 여유) ~ (한 칸 − 여유) 떨어진 정사각 고리.
    [!] 바닥에 놓인 1x1 도 둘레가 25 mm 아래(= 바닥)다. 그래서 바탕 높이가 바닥보다
        block_min_height 넘게 높을 때만 2x2 로 본다 (바탕은 바닥 위에 25 mm 솟은 면).
    """
    block_rules = config.block
    along_short, along_long = _to_local(height_map, face.rectangle)
    chebyshev_distance = np.maximum(np.abs(along_short), np.abs(along_long))
    ring = (chebyshev_distance >= block_rules.unit_m / 2.0 + RING_EDGE_MARGIN_M) & (
        chebyshev_distance <= block_rules.unit_m - RING_EDGE_MARGIN_M
    )
    if not ring.any():
        return False
    z = height_map.z[ring]
    have = np.isfinite(z)
    if np.mean(have) < RING_MIN_COVERAGE:
        return False
    base_z = face.top_z - block_rules.handle_drop_m
    if base_z <= floor_z + config.processing.block_min_height_m:
        return False
    on_base = np.abs(z[have] - base_z) <= config.processing.top_band_m
    return float(np.mean(on_base)) >= block_rules.handle_ring_min_share


def split_face(
    height_map: HeightMap, face: Face, expected_size: str, config: VisionConfig
) -> list[Face]:
    """맞닿아 한 덩어리로 보인 같은 높이 블록을 기대 크기로 나눈다.

    [인자] expected_size: 그 자리 품목 크기 ("1x1" 등). 모르면 ""
    [반환] 나눈 윗면 목록. 나눌 수 없으면 [face]
    [규칙] 1x1: 짧은 변·긴 변이 각각 한 변의 정수배면 그 격자로 나눈다 (예: 25×50 → 둘)
           1x2: 짧은 변이 한 변, 긴 변이 두 변의 정수배일 때만 긴 축으로 나눈다 (25×100 → 둘)
           2x2: 손잡이로 따로 보이므로 나누지 않는다
    """
    unit = config.block.unit_m
    tolerance = config.block.size_tolerance_m
    if expected_size == "1x1":
        cell_short, cell_long = unit, unit
    elif expected_size == "1x2":
        cell_short, cell_long = unit, 2 * unit
    else:
        return [face]
    count_short = int(round(face.rectangle.short_m / cell_short))
    count_long = int(round(face.rectangle.long_m / cell_long))
    if count_short < 1 or count_long < 1 or count_short * count_long == 1:
        return [face]
    if (
        abs(face.rectangle.short_m - count_short * cell_short) > tolerance
        or abs(face.rectangle.long_m - count_long * cell_long) > tolerance
    ):
        return [face]
    if expected_size == "1x2" and count_short != 1:
        return [face]  # 나눌 방향이 둘 다 가능해 모름으로 둔다 ([설계서와의 차이])
    along_short, along_long = _to_local(height_map, face.rectangle)
    out = []
    for index_short in range(count_short):
        for index_long in range(count_long):
            start_short = (
                -face.rectangle.short_m / 2.0 + index_short * face.rectangle.short_m / count_short
            )
            start_long = (
                -face.rectangle.long_m / 2.0 + index_long * face.rectangle.long_m / count_long
            )
            sub_cells = (
                face.cells
                & (along_short >= start_short)
                & (along_short < start_short + face.rectangle.short_m / count_short)
            )
            sub_cells &= (along_long >= start_long) & (
                along_long < start_long + face.rectangle.long_m / count_long
            )
            if np.count_nonzero(sub_cells) == 0:
                continue
            piece = _make_face(height_map, sub_cells, config.processing.top_band_m, grow=False)
            if piece is not None:
                out.append(piece)
    return out or [face]


# ---------------- 3) 손가락 틈 ----------------
def gap_ok(height_map: HeightMap, face: Face, size: str, config: VisionConfig) -> bool:
    """짧은 축 양쪽 띠가 모두 손가락 깊이 이상 낮은지 (D08 4.3 손가락 틈).

    띠 = 블록 가장자리 + gap_edge_margin 에서 손가락 두께만큼, 긴 변 길이만큼.
    2x2 는 손잡이(25×25) 기준이고 깊이는 finger_depth_2x2_mm 이다.
    """
    block_rules = config.block
    depth = block_rules.finger_depth_2x2_m if size == "2x2" else block_rules.finger_depth_m
    along_short, along_long = _to_local(height_map, face.rectangle)
    half_short, half_long = face.rectangle.short_m / 2.0, face.rectangle.long_m / 2.0
    gap_start, gap_end = (
        half_short + block_rules.gap_edge_margin_m,
        half_short + block_rules.gap_edge_margin_m + block_rules.finger_thickness_m,
    )
    limit = face.top_z - depth
    for side in (1.0, -1.0):
        band = (
            (side * along_short >= gap_start)
            & (side * along_short <= gap_end)
            & (np.abs(along_long) <= half_long)
        )
        if not band.any():
            return False
        z = height_map.z[band]
        have = np.isfinite(z)
        if np.mean(have) < GAP_MIN_COVERAGE:
            return False
        if float(np.mean(z[have] > limit)) > GAP_MAX_BLOCKED_SHARE:
            return False
    return True


# ---------------- 4) 블록 ----------------
@dataclass
class Block:
    """판정을 마친 블록 하나 (위에서 보이는 윗면 하나)."""

    face: Face
    #: "1x1" | "1x2" | "2x2" | "" (모름)
    size: str
    #: 색 이름 또는 ""
    color: str
    #: 가장 많은 색의 비율
    color_share: float
    #: 블록 이름 '<크기>_<색>' (products.yaml 에 있는 크기·색 조합만). 모르면 "".
    #  품목 코드와 견줄 때는 config.block_kind_of(품목 코드) 와 견준다 (12-02)
    item_code: str
    tilted: bool
    #: 손가락 틈이 있는지
    gap: bool
    #: 잡을 수 있는지 = 크기를 알고, 기울지 않았고, 틈이 있음
    graspable: bool
    #: 높이로 센 겹친 수 (1 이면 겹치지 않음, D08 4.4)
    levels: int
    #: |높이 차 − 겹친 수 × 블록 높이| (m)
    residual_m: float
    #: 윗면 중심, z 위, x = 짧은 축 (D08 4.3 top_pose)
    pose: PlanarPose
    #: 색 비율 × 사각형 맞춤 정도 (기록용)
    confidence: float

    def label(self) -> str:
        """로그·debug_image 용 짧은 이름."""
        name = self.item_code or f"{self.size or '?'}_{self.color or '?'}"
        return f"{name} x{self.levels}" + ("" if self.graspable else " (못잡음)")


def stack_heights(config: VisionConfig) -> dict[str, float]:
    """크기 → 블록 높이 (m). products.yaml stack_height_mm 에서 (D08 4.4, 2x2 는 50)."""
    out: dict[str, float] = {}
    for product in config.products.values():
        out.setdefault(product.size, product.stack_height_m)
    return out


def _is_under(lower: Face, upper: Block, unknown: bool, unit: float) -> bool:
    """lower 덩어리가 upper 블록 바로 아래(겹친 아래층, 2x2 바탕)에 있는지."""
    ratio = UNDER_MARGIN_UNKNOWN_RATIO if unknown else UNDER_MARGIN_RATIO
    along_short, along_long = to_local(
        np.array(lower.rectangle.center),
        upper.face.rectangle.center,
        upper.face.rectangle.short_axis,
    )
    half_short = upper.face.rectangle.short_m / 2.0 + ratio * unit
    half_long = upper.face.rectangle.long_m / 2.0 + ratio * unit
    # 2x2 는 손잡이보다 바탕이 한 변 크므로 범위를 그만큼 넓힌다
    if upper.size == "2x2":
        half_short += unit / 2.0
        half_long += unit / 2.0
    return abs(float(along_short)) <= half_short and abs(float(along_long)) <= half_long


def find_blocks(
    height_map: HeightMap,
    labels: ColorLabels,
    config: VisionConfig,
    floor_z: float,
    image_shape: tuple[int, int],
    expected_size: str = "",
    gap_map: HeightMap | None = None,
) -> list[Block]:
    """높이 지도에서 위에서 보이는 블록을 모두 찾는다 (D08 4.2 ~ 4.4).

    [인자] floor_z: 블록이 놓인 면 높이 (자리 바닥, 상자 받침판 등)
           expected_size: 맞닿은 블록을 나눌 때 쓰는 기대 크기 (split_face). 모르면 ""
           gap_map: 손가락 틈을 볼 지도. 없으면 height_map. 가이드를 뺀 height_map 으로
                    윗면을 찾더라도 손가락은 가이드에 닿으므로 틈은 가이드가 있는
                    지도로 본다 (stock.py)
    [반환] 블록 목록 (높은 것부터). 아래층과 2x2 바탕은 빠져 있다
    """
    block_rules = config.block
    heights = stack_heights(config)
    known_kinds = config.known_block_kinds()
    gap_height_map = height_map if gap_map is None else gap_map
    blocks: list[Block] = []
    for raw in find_faces(height_map, floor_z, config):
        for face in split_face(height_map, raw, expected_size, config):
            kind = size_class(face.rectangle, config)
            if kind == "1x1" and is_2x2_handle(height_map, face, floor_z, config):
                kind = "2x2"
            unknown = kind in ("", "base")
            if any(
                _is_under(face, up, unknown, block_rules.unit_m)
                for up in blocks
                if up.face.top_z > face.top_z + config.processing.top_band_m
            ):
                continue  # 위 블록에 가려진 아래층이나 2x2 바탕
            size = "" if kind == "base" else kind
            mask = height_map.pixel_mask(face.point_index, image_shape)
            color, share = majority_color(labels, mask, config)
            code = f"{size}_{color}" if size and color else ""
            #! [이력] 12-02 문강호 config.products(품목 코드) -> known_kinds(크기_색).
            #         S5 1x2_yellow_2 처럼 코드에 _2 가 붙은 품목도 같은 블록 이름으로 본다
            # if code not in config.products:    # 12-02 전 (품목 코드로 견줌)
            if code not in known_kinds:
                code = ""
            stack_height = heights.get(size) or heights.get(expected_size) or block_rules.unit_m
            rise = face.top_z - floor_z
            levels = max(1, int(round(rise / stack_height)))
            tilted = face.tilt_rad > block_rules.tilt_max_rad
            gap = bool(size) and gap_ok(gap_height_map, face, size, config)
            if size in ("1x1", "2x2") and not gap:
                # 윗면이 정사각형이라 짧은 축이 어느 쪽이든 된다. 직각 방향으로도 틈을 본다
                turned = replace(
                    face,
                    rectangle=replace(
                        face.rectangle,
                        short_axis=wrap_half_pi(face.rectangle.short_axis + math.pi / 2),
                    ),
                )
                if gap_ok(gap_height_map, turned, size, config):
                    face, gap = turned, True
            blocks.append(
                Block(
                    face=face,
                    size=size,
                    color=color,
                    color_share=share,
                    item_code=code,
                    tilted=tilted,
                    gap=gap,
                    graspable=bool(size) and not tilted and gap,
                    levels=levels,
                    residual_m=abs(rise - levels * stack_height),
                    pose=PlanarPose(
                        face.rectangle.center[0],
                        face.rectangle.center[1],
                        face.top_z,
                        face.rectangle.short_axis,
                    ),
                    confidence=share * face.fill_ratio,
                )
            )
    return blocks


def describe(blocks: list[Block]) -> str:
    """블록 목록을 한 줄로 (로그용)."""
    if not blocks:
        return "블록 없음"
    parts = []
    for block in blocks:
        rectangle = block.face.rectangle
        parts.append(
            f"{block.label()} [{rectangle.short_m * 1000:.0f}×{rectangle.long_m * 1000:.0f} mm, "
            f"z {block.pose.z:.3f}, 기울기 {math.degrees(block.face.tilt_rad):.1f}°]"
        )
    return "; ".join(parts)
