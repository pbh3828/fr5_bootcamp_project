"""
==============================================================================
stock.py (kitting_vision)
자리 하나를 보고 블록을 찾고(analyze_slot), 개수·LEVEL 을 정하고(estimate_stock),
집을 블록 하나를 고른다(detect_block). 자리 밖 블록도 찾는다(find_strays).

[단계] 3단계 (detect_block, estimate_stock)
[순서] analyze_slot (자리 하나)
  1) 자리 영역 = 자리 중심에서 사방 roi_half_size_mm, 방향은 cell.yaml yaw_deg (모르면 base 축).
  2) 영역이 화면 안에 든 비율(visible)과, 바닥 높이로 투영한 영역의 빈 깊이 비율(invalid)을 센다.
  3) 영역보다 손가락 틈 띠만큼 넓은 높이 지도를 만들고, 가이드 점을 뺀다 (D12 5.4).
     손가락 틈은 가이드를 빼지 않은 지도로 본다 (손가락은 가이드에 닿는다).
  4) find_blocks 로 블록을 찾고, 중심이 자리 영역 안인 것만 그 자리 블록으로 둔다.
[판정] detect_block (D08 5.2 표, 위에서부터 먼저 맞는 줄)
  1 빈 깊이 > max_invalid_depth_ratio → 101      2 블록 점 없음 → 301
  3 크기·색을 아는 블록 없음 → 101              4 다른 품목이 보임 → 201
  5 그 품목이 모두 기울었거나 틈 없음 → 102      6 그 외 → OK
[판정] estimate_stock (D08 5.3, 4.4)
  - 영역 90 % 이상이 화면 안이고 깊이 유효 80 % 이상일 때만 센다. 아니면 LEVEL_UNKNOWN.
  - 개수 = 블록마다 겹친 수의 합. 나머지 > height_tolerance 면 LEVEL_UNKNOWN. 0 이면 LEVEL_EMPTY.
  - A 는 LEVEL_OK / EMPTY / UNKNOWN 만 정한다. 경고 단계는 C 가 계산한다 (D08 4.4).
[근거] D08 4.2 ~ 4.4, 5.2, 5.3, D12 5.4 (가이드), EstimateStock.srv, DetectBlock.srv, SlotStock.msg
[!] rclpy 를 import 하지 않는다 (D08 2.2). 결과는 순수 자료형이고 node.py 가 메시지로 옮긴다.
[주의] 가이드 빼기: 가이드는 손가락이 닿지 않는 두 면(자리 yaw 와 직각인 v 방향)에 있다.
       v 반폭 (블록 v 길이 / 2 + inner_margin) 밖이면서 바닥 + guides.height 이하인 점을
       윗면 찾기에서 뺀다.
       그래서 가이드 밖으로 밀려난 낮은 블록(1단)도 함께 지워진다.
[설계서와의 차이]
  - offset_mm 은 '블록 사각형 모서리가 자리 영역(roi_half_size_mm 사각형)을 벗어난
    최대 거리'로 정했다 (SlotStock.msg '자리 경계를 벗어난 블록의 최대 거리', 제안).
  - slot_ids 가 비면 화면에 조금이라도 보이는 자리만 돌려준다 (EstimateStock.srv '그 자세에서 보이는
    모든 자리'). 일부만 보이는 자리는 LEVEL_UNKNOWN 이다.
  - 색을 모르는 블록("")은 다른 품목으로 보지 않는다 (D08 5.2, 재시도로 보냄).
  - 다른 품목 판정은 item_code 가 아니라 '<크기>_<색>'으로 한다 (config.block_kind_of, 12-02).
    S5 1x2_yellow_2 와 S6 1x2_yellow 는 같은 노랑 1x2 블록이다 (PREMIUM 9구멍 마일스톤).
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  np.ndarray: NumPy 의 n차원 배열(n-dimensional array). 같은 자료형 숫자를 표처럼 칸마다 담는다
  np: 배열 계산 패키지 NumPy 를 부르는 관례 별명 (import numpy as np)
  dtype: 배열 칸의 자료형(data type). 이름 끝 숫자는 비트 수 (uint8 은 8비트)
  uint, int, float: dtype 이름. 부호 없는 정수(uint8 은 0~255), 정수, 실수
  isfinite: nan 이나 무한대가 아닌 보통 숫자인지 (is finite)
  math.hypot: 원점까지 거리 √(x² + y²) (hypotenuse, 빗변)
  x, y, z: 3차원 좌표 성분 (m). 어느 좌표계인지는 변수 이름이나 주석에 적었다
  u, v: 2차원 좌표 성분. 영상에서는 픽셀 열·행 번호, 높이 지도에서는 지도 가로·세로 (m)
  yaw: z 축(위쪽) 둘레 회전각 (rad). 위에서 내려다볼 때 반시계 방향이 +
  rclpy: ROS 2 의 Python 클라이언트 라이브러리 (ROS Client Library for Python)
  ROI: 관심 영역(region of interest). 영상이나 지도에서 실제로 살펴보는 부분
  ID, _id: 식별 번호(identifier). 예: slot_id 자리 이름(S1 등)
  이름 끝 단위: _m 미터, _mm 밀리미터, _rad 라디안
  공유 yaml 키를 따른 짧은 이름: warn 경고(warning)
  _: 받기만 하고 쓰지 않는 값 자리 (Python 관례)
==============================================================================
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from kitting_vision import codes
from kitting_vision.block_analyzer import GRID_RESOLUTION_M, Block, describe, find_blocks
from kitting_vision.color_segmentation import ColorLabels
from kitting_vision.config import CAMERA_SIDES, SlotSpecification, VisionConfig
from kitting_vision.geometry import (
    FrameBundle,
    HeightMap,
    PlanarPose,
    build_height_map,
    rectangle_corners,
    rectangle_pixel_mask,
    to_local,
    visible_ratio,
)

#: 자리 밖 블록 지도의 칸 크기 (m, 제안). 테이블 전체라 자리보다 굵게
STRAY_GRID_RESOLUTION_M = 0.003


# ---------------- 자리 하나 보기 ----------------
@dataclass
class SlotView:
    """자리 하나를 본 결과 (판정 전)."""

    slot: SlotSpecification
    #: 그 자리 품목 코드 (products.yaml). 없으면 ""
    item_code: str
    #: 그 자리 품목 크기. 없으면 ""
    item_size: str
    #: 자리 영역이 화면 안에 든 비율 (0 ~ 1)
    visible: float
    #: 자리 영역(영상 투영)에서 깊이가 빈 픽셀 비율 (0 ~ 1)
    invalid: float
    #: 자리 영역 안에 바닥보다 높은 점(블록 점)이 있는지
    any_points: bool
    #: 중심이 자리 영역 안인 블록 (높은 것부터)
    blocks: list[Block] = field(default_factory=list)
    #: 블록이 자리 영역을 벗어난 최대 거리 (m)
    offset_m: float = 0.0
    #: 쓴 높이 지도 (debug, 시험)
    height_map: HeightMap | None = None
    #: 가이드를 지웠는지 (yaw 를 알 때만)
    guides_removed: bool = False


def _guide_filter(slot: SlotSpecification, item_size: str, config: VisionConfig):
    """가이드 점을 고르는 함수를 만든다 (D12 5.4, vision.yaml guides). 뺄 수 없으면 None.

    [반환] 함수 (u, v, z) → bool. 지도 좌표 (u = 자리 yaw 방향) 에서
           |v| > 블록 v 길이 / 2 + inner_margin 이면서 바닥 + guides.height 이하인 점
    """
    guide_rules = config.guides
    if guide_rules.height_m <= 0.0 or slot.yaw_rad is None or slot.floor_z_m is None:
        return None
    length_v = config.block.unit_m if item_size == "1x1" else 2.0 * config.block.unit_m
    inner_half = length_v / 2.0 + guide_rules.inner_margin_m
    top = slot.floor_z_m + guide_rules.height_m

    def is_guide(u: np.ndarray, v: np.ndarray, z: np.ndarray) -> np.ndarray:
        return (np.abs(v) > inner_half) & (z <= top)

    return is_guide


def _offset_out(blocks: list[Block], slot: SlotSpecification, yaw: float, half: float) -> float:
    """블록 사각형 모서리가 자리 영역 사각형 밖으로 나간 최대 거리 (m)."""
    worst = 0.0
    for block in blocks:
        rectangle = block.face.rectangle
        corners = rectangle_corners(
            rectangle.center,
            rectangle.short_m / 2.0,
            rectangle.long_m / 2.0,
            rectangle.short_axis,
            0.0,
        )
        u, v = to_local(corners[:, :2], slot.center_xy_m, yaw)
        out = max(float(np.max(np.abs(u))) - half, float(np.max(np.abs(v))) - half, 0.0)
        worst = max(worst, out)
    return worst


def analyze_slot(
    bundle: FrameBundle, labels: ColorLabels, config: VisionConfig, slot: SlotSpecification
) -> SlotView:
    """자리 하나의 블록을 찾는다 (D08 4.2의 1 ~ 3).

    [주의] slot.measured 가 False(cell.yaml null)이면 부르지 않는다 (node.py 가 206 으로 답함).
    """
    product = config.product_for_slot(slot.slot_id)
    item_code = product.item_code if product else ""
    item_size = product.size if product else ""
    half = config.processing.roi_half_size_m
    yaw = slot.yaw_rad if slot.yaw_rad is not None else 0.0
    center = slot.center_xy_m
    floor_z = slot.floor_z_m
    assert center is not None and floor_z is not None  # measured 를 확인하고 부른다

    visible = visible_ratio(bundle, center, half, half, yaw, floor_z)
    roi_pixels = rectangle_pixel_mask(bundle, center, half, half, yaw, floor_z)
    pixel_count = int(np.count_nonzero(roi_pixels))
    invalid = 1.0 if pixel_count == 0 else float(np.mean(~bundle.valid_mask()[roi_pixels]))

    block_rules = config.block
    # 손가락 틈 띠까지 보이도록 영역을 넓힌 지도 (블록 한 변 + 틈 띠)
    margin = block_rules.unit_m + block_rules.gap_edge_margin_m + block_rules.finger_thickness_m
    guide = _guide_filter(slot, item_size, config)
    height_map = build_height_map(
        bundle, center, yaw, half + margin, half + margin, GRID_RESOLUTION_M, guide
    )
    # 손가락 틈은 가이드가 있는 그대로 본다 (손가락은 가이드에 닿는다)
    raw = (
        height_map
        if guide is None
        else build_height_map(bundle, center, yaw, half + margin, half + margin, GRID_RESOLUTION_M)
    )
    inside = height_map.rectangle_mask(center, half, half, yaw)
    any_points = bool(
        np.any(
            np.isfinite(height_map.z)
            & inside
            & (height_map.z > floor_z + config.processing.block_min_height_m)
        )
    )
    found = find_blocks(height_map, labels, config, floor_z, bundle.shape, item_size, raw)
    blocks_in_slot = []
    for block in found:
        u, v = to_local(np.array([block.pose.x, block.pose.y]), center, yaw)
        if abs(float(u)) <= half and abs(float(v)) <= half:
            blocks_in_slot.append(block)
    return SlotView(
        slot=slot,
        item_code=item_code,
        item_size=item_size,
        visible=visible,
        invalid=invalid,
        any_points=any_points,
        blocks=blocks_in_slot,
        offset_m=_offset_out(blocks_in_slot, slot, yaw, half),
        height_map=height_map,
        guides_removed=guide is not None,
    )


def count_blocks(view: SlotView, config: VisionConfig) -> tuple[int, bool]:
    """자리 안 개수와 '애매함' (D08 4.4).

    [반환] (개수, 애매하면 True). 애매함 = 어느 블록의 높이 나머지가 height_tolerance 를 넘음
    """
    total = sum(block.levels for block in view.blocks)
    unsure = any(block.residual_m > config.stock.height_tolerance_m for block in view.blocks)
    return total, unsure


# ---------------- 재고 측정 (D08 5.3) ----------------
@dataclass
class SlotStockResult:
    """자리 하나의 재고 (SlotStock.msg 로 옮긴다)."""

    slot_id: str
    item_code: str
    capacity: int
    level: int
    count: int = 0
    #: 가장 높은 블록 윗면 (m). 비었으면 자리 바닥
    top_height: float = 0.0
    item_matches: bool = True
    detected_item: str = ""
    offset_mm: float = 0.0
    tilted: bool = False
    #: 로그용 설명
    detail: str = ""


def stock_of_view(view: SlotView, config: VisionConfig) -> SlotStockResult:
    """SlotView 하나 → 재고 한 줄 (D08 5.3)."""
    product = config.products.get(view.item_code)
    result = SlotStockResult(
        slot_id=view.slot.slot_id,
        item_code=view.item_code,
        capacity=product.capacity if product else 0,
        level=codes.LEVEL_UNKNOWN,
        top_height=float(view.slot.floor_z_m or 0.0),
    )
    stock_rules = config.stock
    if (
        view.visible < stock_rules.min_visible_ratio
        or (1.0 - view.invalid) < stock_rules.min_valid_depth_ratio
    ):
        result.detail = (
            f"보이는 비율 {view.visible:.2f}, 유효 깊이 {1.0 - view.invalid:.2f} → UNKNOWN"
        )
        return result
    count, unsure = count_blocks(view, config)
    result.count = min(count, 255)  # uint8
    result.offset_mm = view.offset_m * 1000.0
    result.tilted = any(block.tilted for block in view.blocks)
    if view.blocks:
        result.top_height = max(block.pose.z for block in view.blocks)
    # 블록 이름(크기_색)과 자리 품목의 크기_색을 견준다 (12-02, S5 1x2_yellow_2 = 1x2_yellow)
    # 12-02 전 (품목 코드로 견줌):
    # wrong = [
    #     block.item_code
    #     for block in view.blocks
    #     if block.item_code and block.item_code != view.item_code
    # ]
    kind = config.block_kind_of(view.item_code)
    wrong = [
        block.item_code for block in view.blocks if block.item_code and block.item_code != kind
    ]
    result.item_matches = not wrong
    result.detected_item = wrong[0] if wrong else ""
    if unsure or (view.any_points and not view.blocks):
        result.level = codes.LEVEL_UNKNOWN
        result.detail = "높이로 센 개수가 애매함" if unsure else "블록 점은 있는데 윗면을 못 찾음"
    else:
        result.level = codes.LEVEL_EMPTY if count == 0 else codes.LEVEL_OK
        result.detail = describe(view.blocks)
    return result


@dataclass
class StockResult:
    """estimate_stock 의 결과."""

    code: int
    slots: list[SlotStockResult] = field(default_factory=list)
    #: 자리 밖 블록의 윗면 자세
    strays: list[PlanarPose] = field(default_factory=list)
    detail: str = ""


def estimate_stock(
    bundle: FrameBundle, labels: ColorLabels, config: VisionConfig, slot_ids: list[str]
) -> StockResult:
    """관찰 자세 하나에서 자리별 재고를 잰다 (D08 5.3).

    [인자] slot_ids: 잴 자리. 비면 화면에 조금이라도 보이는 모든 자리
    [반환] code OK. 설정에 없거나 cell.yaml 값이 null 인 자리는 LEVEL_UNKNOWN 으로 넣는다
    """
    out = StockResult(code=codes.OK)
    ids = list(slot_ids) if slot_ids else sorted(config.slots)
    half = config.processing.roi_half_size_m
    for slot_id in ids:
        slot = config.slots.get(slot_id)
        product = config.product_for_slot(slot_id)
        if slot is None or not slot.measured:
            if slot_ids:  # 직접 물은 자리만 '모름'으로 돌려준다
                out.slots.append(
                    SlotStockResult(
                        slot_id,
                        product.item_code if product else "",
                        product.capacity if product else 0,
                        codes.LEVEL_UNKNOWN,
                        detail="cell.yaml 에 자리 값이 없음",
                    )
                )
            continue
        yaw = slot.yaw_rad if slot.yaw_rad is not None else 0.0
        assert slot.center_xy_m is not None and slot.floor_z_m is not None
        if (
            not slot_ids
            and visible_ratio(bundle, slot.center_xy_m, half, half, yaw, slot.floor_z_m) <= 0.0
        ):
            continue  # 화면 밖 자리는 빼고 돌려준다
        out.slots.append(stock_of_view(analyze_slot(bundle, labels, config, slot), config))
    out.strays = find_strays(bundle, labels, config)
    out.detail = f"자리 {len(out.slots)}개, 자리 밖 블록 {len(out.strays)}개"
    return out


def find_strays(bundle: FrameBundle, labels: ColorLabels, config: VisionConfig) -> list[PlanarPose]:
    """자리 영역 밖에서 테이블보다 stray_min_height 이상 높은 블록 크기의 덩어리 (D08 5.3).

    찾는 범위 = 잰 자리 중심들을 감싼 사각형 + stray_search_margin. 테이블 높이 = 자리 바닥 중앙값.
    """
    measured = [slot for slot in config.slots.values() if slot.measured]
    if not measured:
        return []
    x_values = [slot.center_xy_m[0] for slot in measured]  # type: ignore[index]
    y_values = [slot.center_xy_m[1] for slot in measured]  # type: ignore[index]
    table_z = float(np.median([slot.floor_z_m for slot in measured]))
    margin = config.stock.stray_search_margin_m
    center = ((min(x_values) + max(x_values)) / 2.0, (min(y_values) + max(y_values)) / 2.0)
    height_map = build_height_map(
        bundle,
        center,
        0.0,
        (max(x_values) - min(x_values)) / 2.0 + margin,
        (max(y_values) - min(y_values)) / 2.0 + margin,
        STRAY_GRID_RESOLUTION_M,
    )
    half = config.processing.roi_half_size_m
    in_slot = np.zeros_like(height_map.z, dtype=bool)
    for slot in measured:
        in_slot |= height_map.rectangle_mask(slot.center_xy_m, half, half, slot.yaw_rad or 0.0)  # type: ignore[arg-type]
    height_map.z[in_slot] = table_z  # 자리 안은 이 판정에서 보지 않는다
    out = []
    for block in find_blocks(height_map, labels, config, table_z, bundle.shape):
        if block.size and block.pose.z >= table_z + config.stock.stray_min_height_m:
            out.append(block.pose)
    return out


# ---------------- 자리 관찰 (D08 5.2) ----------------
@dataclass
class DetectResult:
    """detect_block 의 결과 (BlockDetection.msg 로 옮긴다)."""

    code: int
    found: bool = False
    matches: bool = False
    detected_item: str = ""
    #: 고른 블록 (OK 일 때)
    chosen: Block | None = None
    #: 자리 안 개수 (D08 4.4)
    count_estimate: int = 0
    detail: str = ""
    view: SlotView | None = None


def choose_block(candidates: list[Block], slot: SlotSpecification, band: float) -> Block:
    """집을 블록 하나를 고른다 (D08 4.2 끝 문단).

    가장 높은 것, 높이가 band 안으로 같으면 자리 바깥쪽(camera_side)에 가까운 것.
    camera_side 를 모르면 자리 중심에 가까운 것.
    """
    top = max(candidate.pose.z for candidate in candidates)
    tied = [candidate for candidate in candidates if candidate.pose.z >= top - band]
    center_x, center_y = slot.center_xy_m  # type: ignore[misc]
    if slot.camera_side in CAMERA_SIDES:
        side_x, side_y = CAMERA_SIDES[slot.camera_side]
        return max(
            tied,
            key=lambda candidate: (
                (candidate.pose.x - center_x) * side_x + (candidate.pose.y - center_y) * side_y
            ),
        )
    return min(
        tied,
        key=lambda candidate: math.hypot(candidate.pose.x - center_x, candidate.pose.y - center_y),
    )


def detect_block(
    bundle: FrameBundle,
    labels: ColorLabels,
    config: VisionConfig,
    slot_id: str,
    expected_item: str,
) -> DetectResult:
    """자리 위에서 다시 보고 집을 블록 하나를 고른다 (D08 5.2).

    [인자] expected_item: 비면 그 자리 품목 (products.yaml)
    [반환] DetectResult. 자리 값이 없으면 NODE_TIMEOUT(206) (node.py 와 같은 '준비 안 됨')
    """
    slot = config.slots.get(slot_id)
    if slot is None:
        return DetectResult(codes.BLOCK_NOT_FOUND, detail=f"설정에 없는 자리 {slot_id}")
    if not slot.measured:
        return DetectResult(codes.NODE_TIMEOUT, detail=f"cell.yaml 자리 {slot_id} 값이 null")
    view = analyze_slot(bundle, labels, config, slot)
    expected = expected_item or view.item_code
    result = DetectResult(code=codes.OK, view=view)
    result.count_estimate, _ = count_blocks(view, config)

    # 1) 빈 깊이가 많음 (P3)
    if view.invalid > config.processing.max_invalid_depth_ratio:
        result.code = codes.BLOCK_NOT_FOUND
        result.detail = (
            f"빈 깊이 {view.invalid:.0%} (기준 {config.processing.max_invalid_depth_ratio:.0%})"
        )
        return result
    # 2) 바닥만 보임 (P1)
    if not view.any_points:
        result.code = codes.OUT_OF_STOCK
        result.count_estimate = 0
        result.detail = "자리 바닥만 보임"
        return result
    # 3) 크기·색을 아는 블록이 없음 (P3). 색 모름("")도 여기
    known = [block for block in view.blocks if block.item_code]
    if not known:
        result.code = codes.BLOCK_NOT_FOUND
        result.detail = f"품목을 알 수 있는 윗면 없음: {describe(view.blocks)}"
        return result
    result.found = True
    # 4) 다른 품목 (P2). 블록 이름(크기_색)과 기대 품목의 크기_색을 견준다.
    #! [이력] 12-02 문강호 item_code 비교 -> 크기_색 비교 (S5 1x2_yellow_2 가 201 이 되지 않게).
    #         맞으면 detected_item 은 C 가 보낸 기대 품목 코드 그대로 돌려준다 (C 가 그 값과 견줌)
    # wrong = [block for block in known if block.item_code != expected]    # 12-02 전
    expected_kind = config.block_kind_of(expected)
    wrong = [block for block in known if block.item_code != expected_kind]
    if wrong:
        result.code = codes.SLOT_STOCK_MISMATCH
        result.detected_item = wrong[0].item_code
        result.detail = f"{expected} 자리에 {wrong[0].item_code}: {describe(view.blocks)}"
        return result
    result.matches = True
    result.detected_item = expected
    # 5) 모두 기울었거나 틈 없음 (P4)
    graspable_blocks = [block for block in known if block.graspable]
    if not graspable_blocks:
        result.code = codes.BLOCK_NOT_GRASPABLE
        result.detail = f"잡을 수 있는 블록 없음: {describe(view.blocks)}"
        return result
    # 6) 정상
    result.chosen = choose_block(graspable_blocks, slot, config.processing.top_band_m)
    if view.offset_m > config.block.offset_warn_m:
        result.detail = f"자리 경계를 {view.offset_m * 1000:.0f} mm 벗어난 블록 있음. "
    result.detail += f"고름 {result.chosen.label()}: {describe(view.blocks)}"
    return result
