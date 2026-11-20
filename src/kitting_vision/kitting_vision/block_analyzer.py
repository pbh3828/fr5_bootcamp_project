"""
==============================================================================
block_analyzer.py
윗면 윤곽에서 블록의 크기, 중심, 짧은 축 방향, 기울기, 손가락 틈을 구하고,
자리 하나의 관찰 결과를 결과 코드로 바꾼다 (D08 4.2, 4.3, 5.2).

색보다 깊이로 윗면을 먼저 찾는다. 더미의 맨 위 블록만 잡을 수 있고, 옆 면의 색이
윗면 판정을 흔들지 않게 하기 위해서다 (D08 4.2). ROS 를 모르는 순수 모듈이다.

[순서] observe_slot (DetectBlock·EstimateStock 이 자리마다 부른다)
         1) 자리 중심에서 사방 roi_half_size 영역을 영상에 투영해 관심 영역으로 잡는다
         2) 영역 안 점의 z 백분위수(98)를 맨 위 높이로 본다 → 개수 (stock.py)
         3) 맨 위 높이에서 top_band 안쪽 점 중 가장 큰 덩어리를 윗면으로 본다
         4) 윗면을 XY에 투영해 최소 면적 사각형을 맞춘다 → 크기, 중심, 짧은 축
         5) 윗면에 평면을 맞춰 기울기를 구한다
         6) 색, 2x2 손잡이 여부, 손가락 틈을 본다 → 품목 코드
       judge_detect (DetectBlock 의 결과 코드, D08 5.2 표의 순서)
[사용] obs = observe_slot(scene, slot, product, cfg)
       code = judge_detect(obs, cfg.vision)
[설정] vision.yaml processing, block, guides / cell.yaml slots / products.yaml
[근거] D08 4.1~4.3, 5.2, D07 5.1 (BlockDetection), FR-301, 사례 P1~P4,
       결과 코드 101·102·201·301, 시험 VT-1·VT-3
[설계서와의 차이] (모두 제안이며 실물 시험에서 확인한다)
    1) 관심 영역을 바닥 높이와 가장 높은 더미 높이 두 곳에 투영해 합친다. D08 4.2는
       자리 중심 한 곳만 투영하지만, SHELF_VIEW_ALL 처럼 비스듬히 볼 때 높은 더미의
       윗면이 영상에서 밀려나기 때문이다. 판정에는 base_link XY가 영역 안인 점만 쓴다.
    2) 가이드(D12 5.4)를 판정에서 뺀다. 빼지 않으면 빈 자리를 1개로 센다. 그 대신
       가이드 높이 이하에서는 블록 폭 바깥의 점을 보지 않으므로, 맨 아래 단에서는
       '자리 품목보다 큰 블록'을 크기로 가리지 못한다 (가이드 사이에는 들어가지 않는다).
    3) 25×25 윗면이 1x1인지 2x2 손잡이인지는 색과 둘레 띠(바탕)를 함께 본다. 둘이
       어긋나면 모름("")으로 두어 101로 재시도하게 한다 (D08 5.2 '색을 모르는 경우'와 같은 뜻).
    4) 정사각 윗면(1x1, 2x2 손잡이)은 두 변 길이가 같아 짧은 축이 정해지지 않는다.
       자리의 yaw_deg(손가락이 닫히는 방향, D12 3.1)에 가까운 변을 고른다.
    5) 틈 검사에서 '띠 안의 점이 모두 낮은지'를 띠 안 z의 백분위수(top_percentile)로
       본다. 튀는 픽셀 하나로 102가 나오지 않게 하려는 것이다. 띠에 잰 점이 하나도
       없으면 틈이 있다고 본다 (바닥이 블록에 가려 안 보이는 경우).
==============================================================================
"""

from __future__ import annotations

import math

# dataclass: 필드 선언만으로 __init__ 등을 만들어 주는 데코레이터.
from dataclasses import dataclass
from typing import Mapping

import numpy as np

from kitting_vision import geometry, stock
from kitting_vision.codes import ResultCode
from kitting_vision.color_seg import dominant_color
from kitting_vision.config import (
    SIZE_UNITS,
    KittingVisionConfig,
    Product,
    SlotSpec,
    VisionConfig,
)
from kitting_vision.geometry import Roi, Scene

# ---------------- 위에서 본 윗면 모양 (D08 4.3) ----------------
#: 25×25 윗면. 1x1 이거나 2x2 의 손잡이다
SHAPE_SQUARE = "square"
#: 25×50 윗면. 1x2 다
SHAPE_RECT = "rect"
#: 어느 품목과도 맞지 않는 크기
SHAPE_UNKNOWN = ""

#: 품목 크기 → 위에서 본 윗면 모양. 2x2는 손잡이 윗면(25×25)이 보인다
TOP_SHAPE_OF_SIZE: dict[str, str] = {"1x1": SHAPE_SQUARE, "1x2": SHAPE_RECT, "2x2": SHAPE_SQUARE}


@dataclass(frozen=True)
class TopFace:
    """윗면 하나를 분석한 결과 (D08 4.2, 4.3). 좌표는 넘겨받은 점의 좌표계 그대로다."""

    #: 사각형을 맞췄는지. False 면 아래 값은 믿지 않는다
    found: bool
    #: 맨 위 높이 (m). 영역 안 z의 백분위수
    z_top: float
    #: 윗면 중심 (x, y, z), m. z는 윗면 점의 중앙값
    center: tuple[float, float, float] = (0.0, 0.0, 0.0)
    #: 맞춘 사각형의 긴 변과 짧은 변 (m)
    long_m: float = 0.0
    short_m: float = 0.0
    #: 짧은 축(그리퍼가 닫히는 방향)의 각도 (rad). 범위 -π/2 초과 ~ +π/2 이하
    grasp_yaw: float = 0.0
    #: 윗면 법선이 수직에서 기운 각도 (rad)
    tilt_rad: float = 0.0
    #: SHAPE_SQUARE | SHAPE_RECT | SHAPE_UNKNOWN
    shape: str = SHAPE_UNKNOWN
    #: 윗면 둘레에 2x2 바탕이 보이는지. 볼 점이 모자라거나 정사각 윗면이 아니면 None
    base_ring: bool | None = None
    #: 색 이름. 모르면 ""
    color: str = ""
    #: 그 색이 윗면 픽셀에서 차지한 비율 (0 ~ 1)
    color_share: float = 0.0
    #: 윗면 점 면적 ÷ 사각형 면적 (0 ~ 1). confidence 에 쓴다
    fill_ratio: float = 0.0
    #: 짧은 축 양쪽에 손가락이 들어갈 틈이 있는지
    graspable: bool = False


@dataclass(frozen=True)
class SlotObservation:
    """자리 하나를 관찰한 결과. DetectBlock 과 EstimateStock 이 함께 쓴다."""

    slot_id: str
    #: 그 자리에 있어야 할 품목 코드
    expected_item: str
    #: 영상 안의 관심 영역 (디버그 영상과 가시 비율에 쓴다)
    roi: Roi
    #: 관심 영역에서 깊이가 빈 픽셀의 비율 (0 ~ 1)
    invalid_ratio: float = 1.0
    #: 맨 위 높이 (m, base_link z). 잰 점이 없으면 None
    z_top: float | None = None
    #: 높이로 센 개수 (D08 4.4)
    count: int = 0
    #: 높이가 블록 높이의 배수와 맞는지 (나머지가 허용치 이내)
    count_ok: bool = False
    #: 자리 바닥만 보이는지 (개수 0이고 높이가 바닥과 맞음)
    floor_only: bool = False
    #: 윗면 분석 결과. 바닥만 보이거나 잰 점이 없으면 None
    top: TopFace | None = None
    #: 인식한 품목 코드. 모르면 ""
    detected_item: str = ""
    #: 인식한 품목이 expected_item 과 같은지
    matches: bool = False
    #: 윗면 중심이 자리 중심에서 어긋난 거리 (m)
    offset_m: float = 0.0
    #: 윗면이 기울었는지 (tilt_max_deg 초과)
    tilted: bool = False
    #: 인식 신뢰도 = 색 비율 × 사각형 맞춤 정도 (0 ~ 1). 기록용 (D08 4.3)
    confidence: float = 0.0


# ---------------- 크기와 품목 판정 (D08 4.3) ----------------
def classify_top_shape(long_m: float, short_m: float, unit_m: float, tol_m: float) -> str:
    """윗면 사각형의 두 변으로 모양을 가른다.

    [인자] unit_m: 블록 한 변 (0.025), tol_m: 허용치 (±0.005)
    [반환] 25×25면 SHAPE_SQUARE, 25×50이면 SHAPE_RECT, 그 밖은 SHAPE_UNKNOWN
    """
    if abs(short_m - unit_m) > tol_m:
        return SHAPE_UNKNOWN
    if abs(long_m - unit_m) <= tol_m:
        return SHAPE_SQUARE
    if abs(long_m - 2.0 * unit_m) <= tol_m:
        return SHAPE_RECT
    return SHAPE_UNKNOWN


def resolve_item(
    shape: str, base_ring: bool | None, color: str, products: Mapping[str, Product]
) -> str:
    """윗면 모양, 바탕 띠, 색으로 품목 코드를 정한다.

    [인자] base_ring: 윗면 둘레에 2x2 바탕이 보이는지 (모르면 None)
    [반환] 품목 코드. 정할 수 없으면 "" (모름)
    [주의] 색이 같은 1x1과 2x2가 없으므로(11/19 확정) 보통은 색과 모양만으로 정해진다.
           바탕 띠는 확인용이다. 색이 말하는 크기와 띠가 어긋나면 잘못 본 것으로 보고
           ""를 돌려준다. 그러면 DetectBlock 은 201(즉시 정지)이 아니라 101(재시도)이 된다.
    """
    if not shape or not color:
        return ""
    candidates = [
        p for p in products.values() if p.color == color and TOP_SHAPE_OF_SIZE[p.size] == shape
    ]
    if base_ring is not None:
        # 띠가 있으면 2x2만, 없으면 2x2가 아닌 것만 남긴다
        candidates = [p for p in candidates if (p.size == "2x2") == base_ring]
    if len(candidates) != 1:
        return ""
    return candidates[0].item_code


# ---------------- 윗면 분석 (D08 4.2, 4.3) ----------------
def top_height(points: np.ndarray, region: np.ndarray, percentile: float) -> float | None:
    """영역 안 점의 z 백분위수를 맨 위 높이로 돌려준다 (D08 4.2의 2). 점이 모자라면 None."""
    zs = points[..., 2][region]
    if zs.size < geometry.MIN_PLANE_POINTS:
        return None
    return float(np.percentile(zs, percentile))


def _has_base_ring(
    points: np.ndarray,
    surround: np.ndarray,
    coords: np.ndarray,
    half_inner: float,
    z_top: float,
    floor_z: float | None,
    cfg: VisionConfig,
) -> bool | None:
    """정사각 윗면 둘레의 띠가 2x2 바탕 높이(윗면 − handle_drop)에 있는지 본다.

    [인자] floor_z: 블록이 놓인 바닥의 높이 (자리 바닥, 구멍 바닥). 모르면 None
    [반환] True 바탕이 보임 / False 띠가 다른 높이임 / None 띠에 잰 점이 모자람
    [주의] 바닥에 하나 놓인 1x1도 윗면에서 25 mm 아래에 바닥이 보인다. 그래서 바탕
           높이가 바닥 높이와 같으면 바탕이 아니라 바닥으로 보고 False 를 돌려준다.
    """
    base_z = z_top - cfg.block.handle_drop_m
    if floor_z is not None and abs(base_z - floor_z) <= cfg.processing.top_band_m:
        return False
    reach = np.max(np.abs(coords), axis=-1)  # 중심에서 사각형 띠까지의 거리
    inner = half_inner + cfg.block.gap_edge_margin_m
    outer = cfg.block.unit_m - cfg.block.gap_edge_margin_m
    ring = surround & (reach >= inner) & (reach <= outer)
    if int(ring.sum()) < geometry.MIN_PLANE_POINTS:
        return None
    share = float(np.mean(np.abs(points[..., 2][ring] - base_z) <= cfg.processing.top_band_m))
    return share >= cfg.block.handle_ring_min_share


def _finger_gap_ok(
    points: np.ndarray,
    surround: np.ndarray,
    coords: np.ndarray,
    half_grasp: float,
    half_across: float,
    z_top: float,
    finger_depth: float,
    cfg: VisionConfig,
) -> bool:
    """짧은 축 양쪽 띠에 손가락이 들어갈 틈이 있는지 본다 (D08 4.3 '손가락 틈').

    [인자] coords: 윗면 중심 기준 (잡는 축, 그와 직각) 좌표 (h, w, 2)
           half_grasp, half_across: 블록의 잡는 축·직각 방향 반쪽 크기 (m)
           finger_depth: 띠 안의 점이 윗면보다 이만큼 이상 낮아야 한다 (m)
    """
    start = half_grasp + cfg.block.gap_edge_margin_m
    end = start + cfg.block.finger_thickness_m
    along, across = coords[..., 0], coords[..., 1]
    z = points[..., 2]
    for sign in (1.0, -1.0):
        strip = surround & (along * sign >= start) & (along * sign <= end)
        strip &= np.abs(across) <= half_across
        if not strip.any():
            continue  # 잰 점이 없는 띠는 틈이 있다고 본다 (머리말 [설계서와의 차이] 5)
        # TODO(A): [실측 필요] 백분위수 대신 '모두'로 볼지 실물 깊이 잡음을 보고 정한다
        if float(np.percentile(z[strip], cfg.processing.top_percentile)) > z_top - finger_depth:
            return False
    return True


def analyze_top(
    points: np.ndarray,
    hsv: np.ndarray,
    region: np.ndarray,
    surround: np.ndarray,
    cfg: VisionConfig,
    prefer_yaw: float | None = None,
    floor_z: float | None = None,
    use_cv: bool = True,
) -> TopFace | None:
    """영역에서 윗면을 찾아 크기, 중심, 짧은 축, 기울기, 색, 틈을 구한다.

    [호출] observe_slot (자리), inspector.measure_hole (구멍), inspector.find_extra_blocks
    [인자] points: (h, w, 3) 점. z가 위를 향하는 좌표계 (base_link 또는 상자 좌표)
           hsv: (h, w, 3) points 와 픽셀이 맞는 HSV 영상
           region: 윗면을 찾을 픽셀 (h, w) bool. 잰 점만 True 여야 한다
           surround: 둘레 띠와 틈 검사에 쓸 픽셀. region 보다 넓게 준다
           prefer_yaw: 정사각 윗면에서 고를 축의 기준 방향 (rad). 없으면 0에 가까운 쪽
           floor_z: 블록이 놓인 바닥의 높이 (m). 2x2 바탕과 바닥을 가리는 데 쓴다
    [반환] TopFace. 영역에 잰 점이 모자라면 None, 사각형을 못 맞추면 found=False
    """
    z_top = top_height(points, region, cfg.processing.top_percentile)
    if z_top is None:
        return None
    # 3) 맨 위 높이에서 top_band 안쪽 점 가운데 가장 큰 덩어리
    z = points[..., 2]
    top = geometry.largest_component(region & (z >= z_top - cfg.processing.top_band_m), use_cv)
    top_points = points[top]
    # 4) XY에 투영해 최소 면적 사각형
    rect = geometry.min_area_rect(top_points[:, :2]) if top_points.shape[0] else None
    if rect is None:
        return TopFace(found=False, z_top=z_top)
    # 5) 평면을 맞춰 기울기
    plane = geometry.fit_plane(top_points)
    tilt = geometry.tilt_from_normal(plane[1]) if plane is not None else 0.0

    shape = classify_top_shape(
        rect.long_m, rect.short_m, cfg.block.unit_m, cfg.block.size_tolerance_m
    )
    # 잡는 축(그리퍼가 닫히는 방향)을 고른다. 직사각형은 짧은 축, 정사각형은 기준에 가까운 변
    short_axis = geometry.wrap_half_pi(rect.long_angle + math.pi / 2.0)
    grasp_yaw, half_grasp, half_across = short_axis, rect.short_m / 2.0, rect.long_m / 2.0
    if shape == SHAPE_SQUARE:
        reference = 0.0 if prefer_yaw is None else prefer_yaw
        if geometry.axis_angle_diff(rect.long_angle, reference) < geometry.axis_angle_diff(
            short_axis, reference
        ):
            grasp_yaw, half_grasp, half_across = rect.long_angle, half_across, half_grasp

    coords = geometry.rect_coords(points[..., :2], rect.center_xy, grasp_yaw)
    base_ring = None
    if shape == SHAPE_SQUARE:
        base_ring = _has_base_ring(points, surround, coords, rect.long_m / 2.0, z_top, floor_z, cfg)
    # 2x2 손잡이는 더 깊이 잡는다 (D09 grip_depth 15 mm)
    finger_depth = cfg.block.finger_depth_2x2_m if base_ring else cfg.block.finger_depth_m
    graspable = _finger_gap_ok(
        points, surround, coords, half_grasp, half_across, z_top, finger_depth, cfg
    )

    # 색은 윗면을 가장자리에서 줄인 영역에서 본다 (D08 4.1). 다 없어지면 줄이기 전 영역을 쓴다
    inner = geometry.erode(top, cfg.processing.edge_erode_px)
    color, share = dominant_color(
        hsv[inner if inner.any() else top], cfg.colors.ranges, cfg.block.color_min_share
    )
    fill = min(1.0, geometry.pixel_area(points, top) / rect.area) if rect.area > 0 else 0.0
    return TopFace(
        found=True,
        z_top=z_top,
        center=(rect.center_xy[0], rect.center_xy[1], float(np.median(top_points[:, 2]))),
        long_m=rect.long_m,
        short_m=rect.short_m,
        grasp_yaw=grasp_yaw,
        tilt_rad=tilt,
        shape=shape,
        base_ring=base_ring,
        color=color,
        color_share=share,
        fill_ratio=fill,
        graspable=graspable,
    )


# ---------------- 자리 하나 관찰 (D08 4.2~4.4) ----------------
def slot_roi(scene: Scene, slot: SlotSpec, product: Product, cfg: VisionConfig) -> Roi:
    """자리의 관심 영역을 영상에 투영한다 (D08 4.2의 1).

    [!] slot.measured 가 True 일 때만 부른다 (중심과 바닥 높이가 있어야 한다).
    """
    assert slot.center_xy_m is not None and slot.floor_z_m is not None
    prism = geometry.square_prism(
        slot.center_xy_m,
        cfg.processing.roi_half_size_m,
        slot.floor_z_m,
        slot.floor_z_m + product.capacity * product.stack_height_m,
    )
    return geometry.project_bbox(prism, scene.intr, geometry.invert_transform(scene.T_base_cam))


def _guide_mask(
    points: np.ndarray, slot: SlotSpec, product: Product, cfg: VisionConfig
) -> np.ndarray:
    """가이드로 보고 판정에서 뺄 픽셀을 고른다 (D12 5.4).

    가이드는 손가락이 닫히는 방향과 직각인 두 면에 있고 높이가 guides.height 이하다.
    그래서 '블록 폭 + 여유보다 바깥'이면서 '가이드 높이 이하'인 점을 뺀다.
    자리의 yaw 를 모르면 아무것도 빼지 않는다.
    """
    if slot.yaw_rad is None or cfg.guides.height_m <= 0:
        return np.zeros(points.shape[:2], dtype=bool)
    assert slot.center_xy_m is not None and slot.floor_z_m is not None
    coords = geometry.rect_coords(points[..., :2], slot.center_xy_m, slot.yaw_rad)
    half_across = SIZE_UNITS[product.size][1] * cfg.block.unit_m / 2.0
    outside = np.abs(coords[..., 1]) > half_across + cfg.guides.inner_margin_m
    low = points[..., 2] <= slot.floor_z_m + cfg.guides.height_m + cfg.processing.top_band_m
    return outside & low


def observe_slot(
    scene: Scene,
    slot: SlotSpec,
    product: Product,
    cfg: KittingVisionConfig,
    expected_item: str = "",
    use_cv: bool = True,
) -> SlotObservation:
    """자리 하나에 D08 4.2~4.4의 처리를 한다.

    [호출] node.py 의 DetectBlock 과 EstimateStock 콜백 (자리마다 한 번)
    [인자] slot: cell.yaml 의 자리. measured 여야 한다
           product: 그 자리에 두는 품목 (products.yaml). 블록 높이와 최대 개수를 쓴다
           expected_item: 요청이 준 품목 코드. 비우면 product.item_code
    [반환] SlotObservation. 판정은 judge_detect 와 stock.stock_from_observation 이 한다
    """
    v = cfg.vision
    expected = expected_item or product.item_code
    assert slot.center_xy_m is not None and slot.floor_z_m is not None
    # 1) 관심 영역
    roi = slot_roi(scene, slot, product, v)
    if roi.empty:
        return SlotObservation(slot.slot_id, expected, roi)
    points = scene.points[roi.v0 : roi.v1, roi.u0 : roi.u1]
    hsv = scene.hsv[roi.v0 : roi.v1, roi.u0 : roi.u1]
    valid = np.isfinite(points[..., 2])
    invalid_ratio = 1.0 - float(valid.mean())

    cx, cy = slot.center_xy_m
    half = v.processing.roi_half_size_m
    in_square = (np.abs(points[..., 0] - cx) <= half) & (np.abs(points[..., 1] - cy) <= half)
    region = valid & in_square & ~_guide_mask(points, slot, product, v)

    # 2) 맨 위 높이와 개수 (D08 4.4)
    z_top = top_height(points, region, v.processing.top_percentile)
    if z_top is None:
        return SlotObservation(slot.slot_id, expected, roi, invalid_ratio)
    count, count_ok = stock.count_from_height(
        z_top - slot.floor_z_m, product.stack_height_m, v.stock.height_tolerance_m
    )
    if count == 0 and count_ok:
        return SlotObservation(
            slot.slot_id, expected, roi, invalid_ratio, z_top, 0, True, floor_only=True
        )

    # 3)~6) 윗면 분석
    top = analyze_top(points, hsv, region, valid, v, slot.yaw_rad, slot.floor_z_m, use_cv=use_cv)
    if top is None or not top.found:
        return SlotObservation(slot.slot_id, expected, roi, invalid_ratio, z_top, count, count_ok)
    detected = resolve_item(top.shape, top.base_ring, top.color, cfg.products)
    return SlotObservation(
        slot_id=slot.slot_id,
        expected_item=expected,
        roi=roi,
        invalid_ratio=invalid_ratio,
        z_top=z_top,
        count=count,
        count_ok=count_ok,
        top=top,
        detected_item=detected,
        matches=detected == expected,
        offset_m=math.hypot(top.center[0] - cx, top.center[1] - cy),
        tilted=top.tilt_rad > v.block.tilt_max_rad,
        confidence=top.color_share * top.fill_ratio,
    )


# ---------------- DetectBlock 결과 코드 (D08 5.2) ----------------
def judge_detect(obs: SlotObservation, cfg: VisionConfig) -> int:
    """관찰 결과를 D08 5.2 표의 순서로 판정한다. 먼저 맞는 줄의 코드를 돌려준다.

    [호출] node.py 의 DetectBlock 콜백
    [반환] 결과 코드 숫자
        1) 깊이가 빈 픽셀이 관심 영역의 30% 넘음            → 101 BLOCK_NOT_FOUND (P3)
        2) 자리 바닥 높이만 보임 (개수 0)                   → 301 OUT_OF_STOCK (P1)
        3) 윗면을 못 찾음, 크기가 어느 품목과도 안 맞음,
           색을 모름("")                                    → 101 BLOCK_NOT_FOUND (P3)
        4) 윗면 색이나 크기가 그 자리 품목과 다름           → 201 SLOT_STOCK_MISMATCH (P2)
        5) 기울었거나 손가락 틈이 없음                      → 102 BLOCK_NOT_GRASPABLE (P4)
        6) 그 외                                            → 0 OK
    [주의] 색을 모르는 경우를 3)으로 보는 것은 제안이다. 한 번 잘못 본 것으로 즉시
           정지(201)하지 않고 재시도하게 하려는 것이다 (D08 5.2).
    """
    if obs.roi.empty or obs.invalid_ratio > cfg.processing.max_invalid_depth_ratio:
        return int(ResultCode.BLOCK_NOT_FOUND)
    if obs.floor_only:
        return int(ResultCode.OUT_OF_STOCK)
    top = obs.top
    if top is None or not top.found or top.shape == SHAPE_UNKNOWN or not obs.detected_item:
        return int(ResultCode.BLOCK_NOT_FOUND)
    if not obs.matches:
        return int(ResultCode.SLOT_STOCK_MISMATCH)
    if obs.tilted or not top.graspable:
        return int(ResultCode.BLOCK_NOT_GRASPABLE)
    return int(ResultCode.OK)
