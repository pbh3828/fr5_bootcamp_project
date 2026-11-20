"""
==============================================================================
inspector.py
상자 구멍별 판정과 포장 위 남는 블록 찾기다 (D08 5.4의 3, 5.5). ROS 를 모르는 순수 모듈이다.

모든 계산은 상자 좌표계에서 한다. 원점은 상자 윗판 마커 중심, z는 위, x는 상자의
긴 변이다 (D06 2.1, D12 6.3). 그래서 윗판은 z = 0, 구멍 바닥은 z = −depth,
제대로 끼운 블록의 윗면은 z = +seated_top (10 mm)이다.

[순서] 1) box_view         : 상자가 영상에서 차지하는 영역을 잘라 상자 좌표로 바꾼다
       2) measure_hole     : 구멍 영역의 맨 위 높이와 윗면 (크기, 색)
       3) hole_occupied    : LocateBox 의 occupied (D08 5.4의 3)
       4) judge_hole       : InspectBox 의 verdict (D08 5.5 표의 순서)
       5) box_moved        : 상자가 LocateBox 때보다 움직였는지 (D08 5.5)
       6) find_extra_blocks: 포장 위 남는 블록 (Q5)
[사용] meas = measure_hole(points_box, hsv, hole, cfg.vision)
       verdict, detected = judge_hole(meas, hole, expected_product, cfg)
[설정] vision.yaml inspect, block, processing / boxes.yaml / products.yaml
[근거] D08 5.4, 5.5, D07 5.1 (HoleTarget, HoleInspection), D12 6.1~6.3,
       FR-401~404, 사례 T6·Q1~Q6, 결과 코드 204, 시험 VT-6
[설계서와의 차이] (모두 제안이며 VT-6에서 확인한다)
    1) 구멍 영역에 잰 점이 하나도 없으면 VERDICT_EMPTY 로 본다. 블록 윗면은 윗판 위로
       나와 항상 보이므로(D08 5.5), 안 보이는 것은 깊은 빈 구멍일 가능성이 높다.
    2) '윗면이 기대값보다 약 25 mm 낮음'은 '블록 반 변(12.5 mm)보다 더 낮음'으로 본다.
    3) 윗면 윤곽을 맞추지 못했거나 색을 모르는 경우는 합격으로 두지 않고 각각
       WRONG_SIZE, WRONG_COLOR 로 본다. 틀린 세트가 나가는 것보다 한 번 더 빼서
       다시 끼우는 편이 낫기 때문이다 (D08에는 이 경우가 없다).
    4) 구멍 안 높이는 입구 가장자리에서 hole_edge_margin 만큼 들인 안쪽에서만 잰다.
       비스듬히 보면 구멍 벽이 입구 안에 보이기 때문이다.
    5) 남는 블록은 구멍들을 감싼 사각형에서 extra_search_margin 만큼 넓힌 범위 안에서만
       찾는다. boxes.yaml 에 상자 바깥 크기가 없기 때문이다.
==============================================================================
"""

from __future__ import annotations

import math

# dataclass: 필드 선언만으로 __init__ 등을 만들어 주는 데코레이터.
from dataclasses import dataclass

import numpy as np

from kitting_vision import geometry, stock
from kitting_vision.block_analyzer import (
    SHAPE_UNKNOWN,
    TOP_SHAPE_OF_SIZE,
    TopFace,
    analyze_top,
    resolve_item,
    top_height,
)
from kitting_vision.codes import Verdict
from kitting_vision.config import (
    SIZE_UNITS,
    BoxSpec,
    HoleSpec,
    KittingVisionConfig,
    Product,
    VisionConfig,
)
from kitting_vision.geometry import Roi, Scene


@dataclass(frozen=True)
class HoleMeasurement:
    """구멍 하나를 잰 결과. 높이는 상자 좌표계 z (윗판 = 0)다."""

    #: 구멍 영역에 잰 점이 있는지
    has_points: bool
    #: 구멍 영역의 맨 위 높이 (m, 상자 z). 점이 없으면 0
    top_z: float = 0.0
    #: 윗면 분석 결과. 비어 있거나 점이 없으면 None
    top: TopFace | None = None


@dataclass(frozen=True)
class ExtraBlock:
    """포장 위에 남은 블록 하나 (Q5). 좌표는 상자 좌표계다."""

    #: 윗면 중심 (x, y, z), m
    center: tuple[float, float, float]
    #: 짧은 축 방향 (rad, 상자 좌표)
    yaw: float
    #: 위에서 집을 수 있는지 (기울지 않았고 손가락 틈이 있음)
    graspable: bool


# ---------------- 구멍 영역 (D12 6.1) ----------------
def hole_half_sizes(hole: HoleSpec, cfg: VisionConfig) -> tuple[float, float]:
    """구멍 입구의 반쪽 크기 (손가락 축 방향, 그와 직각 방향)를 돌려준다 (m).

    구멍은 블록보다 hole_clearance 만큼 크다. 1x1은 27×27, 1x2는 27×52, 2x2는 52×52 mm.
    """
    units_a, units_b = SIZE_UNITS[hole.hole_size]
    clearance = cfg.inspect.hole_clearance_m
    return (
        (units_a * cfg.block.unit_m + clearance) / 2.0,
        (units_b * cfg.block.unit_m + clearance) / 2.0,
    )


def hole_mask(
    points_box: np.ndarray, hole: HoleSpec, cfg: VisionConfig, shrink: float = 0.0
) -> np.ndarray:
    """상자 좌표의 점 가운데 XY가 구멍 입구 안에 드는 픽셀을 고른다. NaN 은 False.

    [인자] shrink: 입구 가장자리에서 안쪽으로 들이는 거리 (m). 0이면 입구 전체
    """
    coords = geometry.rect_coords(points_box[..., :2], hole.xy_m, hole.yaw_rad)
    half_a, half_b = hole_half_sizes(hole, cfg)
    return (np.abs(coords[..., 0]) <= half_a - shrink) & (np.abs(coords[..., 1]) <= half_b - shrink)


def _box_bounds(box: BoxSpec, margin: float) -> tuple[float, float, float, float]:
    """구멍 중심들을 감싼 사각형을 margin 만큼 넓힌 범위 (x_min, x_max, y_min, y_max)."""
    xs = [h.xy_m[0] for h in box.holes]
    ys = [h.xy_m[1] for h in box.holes]
    return min(xs) - margin, max(xs) + margin, min(ys) - margin, max(ys) + margin


def box_roi(scene: Scene, t_base_box: np.ndarray, box: BoxSpec, cfg: VisionConfig) -> Roi:
    """상자가 영상에서 차지하는 영역을 구한다. 그 안의 점만 상자 좌표로 바꿔 쓴다."""
    x0, x1, y0, y1 = _box_bounds(box, cfg.inspect.extra_search_margin_m)
    z_low = -max(h.depth_m for h in box.holes)
    z_high = 2.0 * cfg.block.unit_m  # 윗판 위에 블록 하나가 더 얹힌 높이까지
    corners_box = np.array(
        [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z_low, z_high)], dtype=float
    )
    corners_base = geometry.transform_points(t_base_box, corners_box)
    return geometry.project_bbox(
        corners_base, scene.intr, geometry.invert_transform(scene.T_base_cam)
    )


def box_view(
    scene: Scene, t_base_box: np.ndarray, box: BoxSpec, cfg: VisionConfig
) -> tuple[np.ndarray, np.ndarray, Roi]:
    """상자 영역만 잘라 상자 좌표의 점과 HSV 영상을 돌려준다.

    [호출] node.py 의 LocateBox 와 InspectBox 콜백 (마커 자세를 잰 직후)
    [인자] t_base_box: base_link 에서 본 상자 마커 (4×4)
    [반환] (상자 좌표의 점 (h, w, 3), HSV (h, w, 3), 영상에서의 영역).
           상자가 화면 밖이면 h = w = 0 인 빈 배열
    """
    roi = box_roi(scene, t_base_box, box, cfg)
    points = scene.points[roi.v0 : roi.v1, roi.u0 : roi.u1]
    hsv = scene.hsv[roi.v0 : roi.v1, roi.u0 : roi.u1]
    return geometry.transform_points(geometry.invert_transform(t_base_box), points), hsv, roi


# ---------------- 구멍 하나 (D08 5.4의 3, 5.5) ----------------
def measure_hole(
    points_box: np.ndarray,
    hsv: np.ndarray,
    hole: HoleSpec,
    cfg: VisionConfig,
    use_cv: bool = True,
) -> HoleMeasurement:
    """구멍 영역의 맨 위 높이를 재고, 비어 있지 않으면 윗면을 분석한다.

    [호출] node.py 의 LocateBox (occupied) 와 InspectBox (verdict) 콜백
    [인자] points_box: (h, w, 3) 상자 좌표의 점. hsv: 픽셀이 맞는 HSV 영상
    """
    valid = np.isfinite(points_box[..., 2])
    footprint = valid & hole_mask(points_box, hole, cfg)
    # 1) 높이는 가장자리를 들인 안쪽에서만 잰다. 구멍 벽과 윗판 가장자리의 번진 픽셀이
    #    '구멍 안의 높은 점'으로 잡히면 빈 구멍을 찬 구멍으로 보게 된다
    # TODO(A): [실측 필요] hole_edge_margin_mm 은 실물 상자 영상의 가장자리 번짐을 보고 맞춘다
    interior = valid & hole_mask(points_box, hole, cfg, cfg.inspect.hole_edge_margin_m)
    top_z = top_height(points_box, interior, cfg.processing.top_percentile)
    if top_z is None:
        return HoleMeasurement(has_points=False)
    if top_z <= -hole.depth_m + cfg.inspect.empty_margin_m:
        return HoleMeasurement(True, top_z)  # 바닥만 보인다. 윗면은 분석하지 않는다
    # 2) 윗면 윤곽은 입구 전체에서 본다. 다만 1)에서 잰 높이보다 위의 점(벽, 윗판)은 뺀다
    region = footprint & (points_box[..., 2] <= top_z + cfg.processing.top_band_m)
    top = analyze_top(
        points_box, hsv, region, footprint, cfg, hole.yaw_rad, -hole.depth_m, use_cv=use_cv
    )
    return HoleMeasurement(True, top_z, top)


def hole_occupied(meas: HoleMeasurement, hole: HoleSpec, cfg: VisionConfig) -> bool:
    """구멍 바닥보다 occupied_min_height 넘게 높은 점이 있는지 (D08 5.4의 3, T6).

    [주의] 잰 점이 없으면 False 다 (깊은 빈 구멍은 깊이가 비기 쉽다).
    """
    return meas.has_points and meas.top_z > -hole.depth_m + cfg.inspect.occupied_min_height_m


def judge_hole(
    meas: HoleMeasurement,
    hole: HoleSpec,
    expected: Product | None,
    cfg: KittingVisionConfig,
) -> tuple[int, str]:
    """구멍 하나를 D08 5.5 표의 순서로 판정한다. 먼저 맞는 줄의 판정을 돌려준다.

    [호출] node.py 의 InspectBox 콜백 (expected 의 구멍마다)
    [인자] expected: 주문한 품목. products.yaml 에 없는 코드면 None
    [반환] (Verdict 값, 인식한 품목 코드 — 비었거나 모르면 "")
        1) 구멍 안 높이가 구멍 바닥 + empty_margin 이하        → EMPTY (Q4)
        2) 윗면 윤곽이 구멍 크기와 다름, 또는 윗면이 기대값보다
           블록 반 변 넘게 낮음 (2x2 구멍에 1x1·1x2)           → WRONG_SIZE (Q2)
        3) 윗면 높이가 기대값보다 seat_tolerance 넘게 높음     → NOT_SEATED (Q3)
        4) 윗면 색이 주문 색과 다름                            → WRONG_COLOR (Q1)
        5) 그 외                                               → OK
    [주의] A는 판정만 준다. 결과 코드(107, 108, 109, 203)는 C가 정한다 (D07 5.1).
    """
    v = cfg.vision
    # 1) 빈 구멍
    if not meas.has_points or meas.top_z <= -hole.depth_m + v.inspect.empty_margin_m:
        return int(Verdict.EMPTY), ""

    top = meas.top
    found = top is not None and top.found
    shape = top.shape if found else SHAPE_UNKNOWN
    # 바탕 띠는 2x2 구멍에서만 본다. 다른 구멍에서는 구멍 바닥이 바탕 높이로 보일 수 있다
    ring = top.base_ring if found and hole.hole_size == "2x2" else None
    detected = resolve_item(shape, ring, top.color, cfg.products) if found else ""

    # 2) 다른 크기
    expected_shape = TOP_SHAPE_OF_SIZE[hole.hole_size]
    if shape != SHAPE_UNKNOWN and shape != expected_shape:
        return int(Verdict.WRONG_SIZE), detected
    if hole.seated_top_m - meas.top_z > v.block.unit_m / 2.0:
        return int(Verdict.WRONG_SIZE), detected
    if ring is False:
        return int(Verdict.WRONG_SIZE), detected
    # 3) 덜 끼움
    if meas.top_z > hole.seated_top_m + v.inspect.seat_tolerance_m:
        return int(Verdict.NOT_SEATED), detected
    if shape == SHAPE_UNKNOWN:
        return int(Verdict.WRONG_SIZE), detected  # 윤곽을 못 맞춤 (머리말 차이 3)
    # 4) 다른 색 (색을 모르는 경우도 여기로 온다)
    if expected is None or top.color != expected.color:
        return int(Verdict.WRONG_COLOR), detected
    return int(Verdict.OK), detected


# ---------------- 상자 움직임 (D08 5.5) ----------------
def box_moved(t_ref: np.ndarray, t_now: np.ndarray, cfg: VisionConfig) -> bool:
    """상자 마커가 LocateBox 때보다 3 mm 또는 2도 넘게 움직였는지 본다.

    [인자] t_ref: LocateBox 때의 T_base_box, t_now: 지금 잰 T_base_box (4×4)
    [반환] True 면 node.py 가 204 BOX_PROBLEM 으로 응답한다 (Q6)
    """
    distance = float(np.linalg.norm(t_now[:3, 3] - t_ref[:3, 3]))
    angle = geometry.rotation_angle(t_ref[:3, :3], t_now[:3, :3])
    return distance > cfg.inspect.box_move_tolerance_m or angle > cfg.inspect.box_move_tolerance_rad


# ---------------- 포장 위 남는 블록 (D08 5.5, Q5) ----------------
def find_extra_blocks(
    points_box: np.ndarray,
    hsv: np.ndarray,
    box: BoxSpec,
    cfg: VisionConfig,
    use_cv: bool = True,
) -> list[ExtraBlock]:
    """상자 윗면보다 extra_min_height 넘게 높은 덩어리 중 구멍 영역 밖에 있는 것을 찾는다.

    [호출] node.py 의 InspectBox 콜백 (요청마다 한 번)
    [반환] ExtraBlock 목록 (상자 좌표). 없으면 빈 목록
    [주의] '상자 윗면'은 제대로 끼운 블록의 윗면 높이(seated_top, 테두리와 같은 50 mm)로
           본다 (D12 6.1). 구멍 영역 안의 높은 덩어리는 덜 끼운 블록이라 여기서 뺀다.
    """
    valid = np.isfinite(points_box[..., 2])
    x, y, z = points_box[..., 0], points_box[..., 1], points_box[..., 2]
    x0, x1, y0, y1 = _box_bounds(box, cfg.inspect.extra_search_margin_m)
    box_top = max(h.seated_top_m for h in box.holes)
    mask = valid & (z > box_top + cfg.inspect.extra_min_height_m)
    mask &= (x >= x0) & (x <= x1) & (y >= y0) & (y <= y1)

    extras: list[ExtraBlock] = []
    for blob, rect, z_top in stock.blobs_above(points_box, mask, cfg, use_cv):
        center = np.array([rect.center_xy], dtype=float)
        if any(bool(hole_mask(center, hole, cfg)[0]) for hole in box.holes):
            continue  # 구멍 위에 있다. 그 구멍의 NOT_SEATED 판정이 맡는다
        # 윗판(z = 0)에 놓인 1x1을 2x2 손잡이로 보지 않도록 바닥 높이를 알려 준다
        top = analyze_top(points_box, hsv, blob, valid, cfg, floor_z=0.0, use_cv=use_cv)
        if top is None or not top.found:
            yaw = geometry.wrap_half_pi(rect.long_angle + math.pi / 2.0)
            extras.append(ExtraBlock((rect.center_xy[0], rect.center_xy[1], z_top), yaw, False))
            continue
        graspable = top.graspable and top.tilt_rad <= cfg.block.tilt_max_rad
        extras.append(ExtraBlock(top.center, top.grasp_yaw, graspable))
    return extras
