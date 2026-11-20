"""
==============================================================================
stock.py
더미 높이로 개수를 세고, 자리별 재고 단계(EMPTY, UNKNOWN)와 자리 밖 블록을 정한다
(D08 4.4, 5.3). ROS 를 모르는 순수 모듈이다.

개수 = round((맨 위 높이 − 자리 바닥 높이) ÷ 블록 높이). 블록 높이는 products.yaml 의
stack_height_mm (1x1·1x2는 25, 손잡이 2x2는 50)이고 자리 바닥 높이는 cell.yaml 값이다
(11/18 확정). A는 개수와 LEVEL_EMPTY·LEVEL_UNKNOWN 만 정하고, warn_at·critical_at 에
따른 경고 단계는 C가 계산한다.

[순서] 1) count_from_height      : 높이 → (개수, 높이가 배수와 맞는지)
       2) slot_level             : 가시 비율·깊이 유효 비율·개수 → LEVEL_*
       3) stock_from_observation : 자리 관찰 결과 → SlotStock 에 넣을 값
       4) find_stray_blocks      : 모든 자리 영역 밖의 블록 크기 덩어리
[사용] result = stock_from_observation(obs, product, cfg.vision)
[설정] vision.yaml stock, processing.roi_half_size_mm / products.yaml / cell.yaml slots
[근거] D08 4.4, 5.3, D07 5.1 (SlotStock), FR-201~206, 사례 P1, 시험 VT-2
[설계서와의 차이] (모두 제안)
    1) 개수가 capacity 보다 많거나, 맨 위 블록의 품목을 알아보지 못하면 LEVEL_UNKNOWN 으로
       돌려준다. D08 5.3에는 없는 조건이다. C가 그 자리만 SLOT_VIEW 로 다시 보게 된다.
    2) 자리 밖 블록은 자리 중심들을 감싼 사각형에서 stray_search_margin 만큼 넓힌 범위
       안에서만 찾는다. D08 5.3은 범위를 정하지 않았고, 정하지 않으면 테이블 밖의 물건까지
       블록으로 볼 수 있다.
==============================================================================
"""

from __future__ import annotations

import math

# dataclass: 필드 선언만으로 __init__ 등을 만들어 주는 데코레이터.
from dataclasses import dataclass

# TYPE_CHECKING: 타입 검사 때만 참인 값. block_analyzer 가 이 파일을 import 하므로,
# 실행할 때 서로 import 하지 않도록 타입 이름만 빌려 온다.
from typing import TYPE_CHECKING, Sequence

import numpy as np

from kitting_vision import geometry
from kitting_vision.codes import StockLevel
from kitting_vision.config import Product, SlotSpec, VisionConfig
from kitting_vision.geometry import Pose3, Scene

if TYPE_CHECKING:
    from kitting_vision.block_analyzer import SlotObservation

#: 자리별 관찰 자세 이름의 앞부분. 뒤에 slot_id 가 붙는다 (D07 7절 GoPose)
SLOT_VIEW_PREFIX = "SLOT_VIEW_"


@dataclass(frozen=True)
class SlotStockResult:
    """SlotStock 메시지에 넣을 값 (D07 5.1). 시각과 source 는 node.py 가 채운다."""

    slot_id: str
    item_code: str
    #: 남은 개수. level 이 UNKNOWN 이면 믿지 않는다
    count: int
    capacity: int
    #: StockLevel 값. A는 OK, EMPTY, UNKNOWN 만 쓴다
    level: int
    #: 맨 위 높이 (m, base_link z). 못 쟀으면 0
    top_height_m: float
    #: 맨 위 블록이 그 자리 품목과 같은지. 알아보지 못했으면 True 로 둔다
    item_matches: bool
    #: 다를 때 인식한 품목 코드. 같으면 ""
    detected_item: str
    #: 자리 중심에서 어긋난 거리 (mm, 사람이 읽는 값이라 mm 예외, D07 2절)
    offset_mm: float
    tilted: bool


# ---------------- 개수와 단계 (D08 4.4) ----------------
def count_from_height(height_m: float, stack_height_m: float, tol_m: float) -> tuple[int, bool]:
    """더미 높이로 개수를 센다.

    [인자] height_m: 맨 위 높이 − 자리 바닥 높이 (m)
           stack_height_m: 블록 하나의 높이 (m). 2x2는 손잡이까지 0.05
           tol_m: 나머지 허용치 (vision.yaml height_tolerance_mm, 6 mm)
    [반환] (개수, 높이가 개수 × 블록 높이와 허용치 이내로 맞는지)
           두 번째 값이 False 면 LEVEL_UNKNOWN 으로 돌려준다
    """
    # round()는 0.5를 짝수 쪽으로 보내므로 쓰지 않는다. 항상 0.5에서 올린다
    count = max(0, int(math.floor(height_m / stack_height_m + 0.5)))
    return count, abs(height_m - count * stack_height_m) <= tol_m


def slot_level(
    count: int,
    count_ok: bool,
    capacity: int,
    visible_ratio: float,
    valid_ratio: float,
    cfg: VisionConfig,
) -> int:
    """자리 하나의 재고 단계를 정한다 (D08 4.4, 5.3).

    [반환] StockLevel.UNKNOWN : 화면에 90% 미만 들어옴, 깊이 유효 80% 미만,
                                높이가 배수와 안 맞음, 개수가 capacity 초과
           StockLevel.EMPTY   : 0개
           StockLevel.OK      : 그 외 (WARN·CRITICAL 은 C가 계산한다)
    """
    if visible_ratio < cfg.stock.min_visible_ratio or valid_ratio < cfg.stock.min_valid_depth_ratio:
        return int(StockLevel.UNKNOWN)
    if not count_ok or count > capacity:
        return int(StockLevel.UNKNOWN)
    if count == 0:
        return int(StockLevel.EMPTY)
    return int(StockLevel.OK)


def stock_from_observation(
    obs: SlotObservation, product: Product, cfg: VisionConfig
) -> SlotStockResult:
    """자리 관찰 결과를 SlotStock 에 넣을 값으로 바꾼다.

    [호출] node.py 의 EstimateStock 콜백 (자리마다 한 번)
    [주의] 맨 위 블록의 품목을 알아보지 못한 경우(색 모름 등)는 '다른 품목'으로 보지 않고
           LEVEL_UNKNOWN 으로 돌려준다 (D08 5.2의 재시도 원칙을 재고에도 적용, 제안).
    """
    level = slot_level(
        obs.count,
        obs.count_ok and obs.z_top is not None,
        product.capacity,
        obs.roi.visible_ratio,
        1.0 - obs.invalid_ratio,
        cfg,
    )
    identified = bool(obs.detected_item)
    if level == StockLevel.OK and not identified:
        level = int(StockLevel.UNKNOWN)
    mismatch = identified and not obs.matches
    return SlotStockResult(
        slot_id=obs.slot_id,
        item_code=product.item_code,
        count=min(obs.count, 255),
        capacity=product.capacity,
        level=level,
        top_height_m=0.0 if obs.z_top is None else obs.z_top,
        item_matches=not mismatch,
        detected_item=obs.detected_item if mismatch else "",
        offset_mm=obs.offset_m * 1000.0,
        tilted=obs.tilted,
    )


def unknown_stock(slot_id: str, product: Product | None) -> SlotStockResult:
    """잴 수 없는 자리(cell.yaml 에 없거나 실측 전)의 결과를 만든다. 단계는 UNKNOWN."""
    return SlotStockResult(
        slot_id=slot_id,
        item_code="" if product is None else product.item_code,
        count=0,
        capacity=0 if product is None else product.capacity,
        level=int(StockLevel.UNKNOWN),
        top_height_m=0.0,
        item_matches=True,
        detected_item="",
        offset_mm=0.0,
        tilted=False,
    )


def slots_for_view(view_name: str, slot_ids: Sequence[str], known: Sequence[str]) -> list[str]:
    """이 관찰 자세에서 잴 자리를 정한다 (D07 6.1 EstimateStock).

    [인자] view_name: "SHELF_VIEW_ALL" 또는 "SLOT_VIEW_<slot_id>"
           slot_ids: 요청이 준 자리. 비어 있으면 그 자세에서 보이는 모든 자리
           known: cell.yaml 에 있는 자리 이름
    [반환] 자리 이름 목록. SLOT_VIEW_Sn 이면 [Sn], 그 밖의 자세면 known 전체
    """
    if slot_ids:
        return list(slot_ids)
    if view_name.startswith(SLOT_VIEW_PREFIX):
        return [view_name[len(SLOT_VIEW_PREFIX) :]]
    return sorted(known)


# ---------------- 자리 밖 블록 (D08 5.3) ----------------
def is_block_sized(long_m: float, short_m: float, unit_m: float, tol_m: float) -> bool:
    """덩어리의 두 변이 블록 크기(한 변 25 ~ 50 mm, ± 허용치) 안인지 본다."""
    low, high = unit_m - tol_m, 2.0 * unit_m + tol_m
    return low <= short_m <= high and low <= long_m <= high


def blobs_above(
    points: np.ndarray, mask: np.ndarray, cfg: VisionConfig, use_cv: bool = True
) -> list[tuple[np.ndarray, geometry.RectFit, float]]:
    """마스크에서 블록 크기에 맞는 덩어리를 찾는다.

    [호출] find_stray_blocks (자리 밖 블록), inspector.find_extra_blocks (포장 위 남는 블록)
    [반환] (덩어리 마스크, 맞춘 사각형, 맨 위 높이) 목록
    """
    labels, count = geometry.label_components(mask, use_cv)
    if count == 0:
        return []
    sizes = np.bincount(labels.ravel(), minlength=count + 1)
    found: list[tuple[np.ndarray, geometry.RectFit, float]] = []
    for index in range(1, count + 1):
        if sizes[index] < geometry.MIN_PLANE_POINTS:
            continue  # 깊이 잡음으로 생긴 작은 점 무리
        blob = labels == index
        blob_points = points[blob]
        rect = geometry.min_area_rect(blob_points[:, :2])
        if rect is None:
            continue
        if not is_block_sized(
            rect.long_m, rect.short_m, cfg.block.unit_m, cfg.block.size_tolerance_m
        ):
            continue
        z_top = float(np.percentile(blob_points[:, 2], cfg.processing.top_percentile))
        found.append((blob, rect, z_top))
    return found


def find_stray_blocks(
    scene: Scene, slots: Sequence[SlotSpec], cfg: VisionConfig, use_cv: bool = True
) -> list[Pose3]:
    """모든 자리 영역 밖에서 테이블보다 높은 블록 크기 덩어리를 찾는다 (D08 5.3).

    [호출] node.py 의 EstimateStock 콜백 (요청마다 한 번)
    [인자] slots: 실측된 자리 전체 (요청한 자리만이 아니라 cell.yaml 의 모든 자리)
    [반환] 덩어리마다 윗면 중심 자세 (base_link). x는 짧은 축 방향. 없으면 빈 목록
    [주의] 테이블 높이는 자리 바닥 높이들의 중앙값으로 본다 (보관 판 하나에 모든 자리가 있다).
    """
    measured = [s for s in slots if s.measured]
    if not measured:
        return []
    centers = np.array([s.center_xy_m for s in measured], dtype=float)
    table_z = float(np.median([s.floor_z_m for s in measured]))
    half = cfg.processing.roi_half_size_m
    margin = cfg.stock.stray_search_margin_m

    x, y, z = scene.points[..., 0], scene.points[..., 1], scene.points[..., 2]
    mask = scene.valid & (z > table_z + cfg.stock.stray_min_height_m)
    mask &= (x >= centers[:, 0].min() - margin) & (x <= centers[:, 0].max() + margin)
    mask &= (y >= centers[:, 1].min() - margin) & (y <= centers[:, 1].max() + margin)
    for cx, cy in centers:
        mask &= ~((np.abs(x - cx) <= half) & (np.abs(y - cy) <= half))

    poses: list[Pose3] = []
    for _, rect, z_top in blobs_above(scene.points, mask, cfg, use_cv):
        yaw = geometry.wrap_half_pi(rect.long_angle + math.pi / 2.0)
        poses.append(geometry.pose_xyz_yaw(rect.center_xy[0], rect.center_xy[1], z_top, yaw))
    return poses
