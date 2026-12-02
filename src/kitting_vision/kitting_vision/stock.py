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
[보관대 전체 세기] (12-02 문강호, vision.yaml stock.count_whole_shelf: true 일 때. 기본)
  블록이 제 자리 영역을 벗어나 다른 자리 근처에 있어도 보관대 범위 안이면 재고로 센다.
  1) 보관대 범위 = 모든 자리 영역(중심 ± roi_half_size)을 감싼 사각형 + stock.shelf_margin_mm.
  2) 보관대와 그 바깥 자리 밖 블록 찾는 띠(stray_search_margin_mm)를 한 높이 지도로 보고 블록을
     찾는다 (find_shelf_blocks). 가이드는 자리 영역 안에서만 analyze_slot 과 같은 규칙으로 뺀다.
     윗면 중심이 보관대 범위 안이면 보관대 블록, 밖이면 자리 밖 블록 후보다 (split_shelf_blocks).
  3) 블록마다 '<크기>_<색>' 이 stock.allowed_colors 에 있고 그 종류의 자리가 있으면,
     같은 종류 자리 중 가장 가까운 자리에 센다 (S5·S6 처럼 같은 종류가 둘이면 가까운 쪽).
     크기나 색을 모르는 블록은 중심이 든 자리 영역에만 센다 (예전과 같음).
     2x2 바탕(1층)은 손잡이 블록 바로 아래 덩어리라 따로 세지 않는다 (find_blocks, 예전과 같음).
     바탕 둘레를 못 봐서 손잡이가 1x1 로 읽혀도, 2x2 전용 색이고 높이가 50 mm 쯤이면
     2x2 로 고쳐 센다 (as_2x2_handle).
     허용 색이 아니거나(예: 1x1 빨강) 자리가 없는 종류(예: 2x2 파랑)는 세지 않고
     자리 밖 블록으로 알린다.
  4) 자리마다 개수·윗면 높이·기울기·벗어난 거리는 그 자리에 센 블록으로 정한다. 다른 품목이
     자리 영역 안에 있어도 그 자리를 UNKNOWN 으로 만들지 않는다 (item_matches true, detail 에 적음).
  5) 보관대 범위를 완전히 벗어난 블록(윗면 중심 기준)만 자리 밖 블록이다. 기준은 예전
     find_strays 와 같다 (크기를 알고 테이블보다 stray_min_height_mm 이상 높음,
     찾는 범위 = 자리 중심 ± stray_search_margin).
  [주의] stray_search_margin_mm 90 은 자리 중심에서 잰다. 보관대 범위
         (자리 중심 ± roi_half 40 + 여유 20) 바깥으로 약 30 mm 띠만 본다.
         더 멀리 떨어진 블록은 예전처럼 못 본다.
  [주의] 화면에 보이는 곳만 센다. 가까운 자세(SLOT_VIEW_Sn)에서는 화면 밖의 같은 종류
         블록을 못 본다.
  [주의] 블록을 셀 뿐이다. 시연 모드 집기는 여전히 SLOT_PICK_<자리> 고정 좌표로 간다
         (벗어난 거리 경고 참고).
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

import dataclasses
import math
from dataclasses import dataclass, field

import numpy as np

from kitting_vision import codes
from kitting_vision.block_analyzer import (
    GRID_RESOLUTION_M,
    Block,
    describe,
    find_blocks,
    stack_heights,
)
from kitting_vision.color_segmentation import ColorLabels
from kitting_vision.config import CAMERA_SIDES, SlotSpecification, VisionConfig
from kitting_vision.geometry import (
    FrameBundle,
    HeightMap,
    PlanarPose,
    build_height_map,
    from_local,
    rectangle_corners,
    rectangle_pixel_mask,
    to_local,
    visible_ratio,
)


@dataclass(frozen=True)
class ShelfArea:
    """보관대 범위 (base XY 의 축 정렬 사각형, 12-02 추가)."""

    #: 사각형 중심 (x, y) m
    center_xy: tuple[float, float]
    #: x 방향 반폭 (m)
    half_x: float
    #: y 방향 반폭 (m)
    half_y: float
    #: 보관대 면 높이 (m). 자리 바닥 높이의 중앙값
    floor_z: float


def shelf_area(config: VisionConfig, margin_m: float | None = None) -> ShelfArea | None:
    """모든 자리 영역을 감싼 사각형 + 여유 (기본 stock.shelf_margin_m). 잰 자리가 없으면 None."""
    measured = [slot for slot in config.slots.values() if slot.measured]
    if not measured:
        return None
    half = config.processing.roi_half_size_m
    corners = np.vstack(
        [
            rectangle_corners(
                slot.center_xy_m,  # type: ignore[arg-type]
                half,
                half,
                slot.yaw_rad or 0.0,
                float(slot.floor_z_m),  # type: ignore[arg-type]
            )
            for slot in measured
        ]
    )
    margin = config.stock.shelf_margin_m if margin_m is None else margin_m
    low = corners[:, :2].min(axis=0) - margin
    high = corners[:, :2].max(axis=0) + margin
    center = (float(low[0] + high[0]) / 2.0, float(low[1] + high[1]) / 2.0)
    return ShelfArea(
        center_xy=center,
        half_x=float(high[0] - low[0]) / 2.0,
        half_y=float(high[1] - low[1]) / 2.0,
        floor_z=float(np.median([slot.floor_z_m for slot in measured])),
    )


def block_kind(block: Block) -> str:
    """블록의 '<크기>_<색>'. 크기나 색을 모르면 "" (products.yaml 에 없는 조합도 이름은 만든다)."""
    return f"{block.size}_{block.color}" if block.size and block.color else ""


def _search_box(config: VisionConfig) -> tuple[tuple[float, float], float, float, float] | None:
    """자리 밖 블록을 찾는 범위 = 잰 자리 중심들을 감싼 사각형 + stray_search_margin.

    [반환] (중심 x·y, x 반폭, y 반폭, 테이블 높이 = 자리 바닥 중앙값). 잰 자리가 없으면 None
    """
    measured = [slot for slot in config.slots.values() if slot.measured]
    if not measured:
        return None
    x_values = [slot.center_xy_m[0] for slot in measured]  # type: ignore[index]
    y_values = [slot.center_xy_m[1] for slot in measured]  # type: ignore[index]
    margin = config.stock.stray_search_margin_m
    center = ((min(x_values) + max(x_values)) / 2.0, (min(y_values) + max(y_values)) / 2.0)
    table_z = float(np.median([slot.floor_z_m for slot in measured]))
    return (
        center,
        (max(x_values) - min(x_values)) / 2.0 + margin,
        (max(y_values) - min(y_values)) / 2.0 + margin,
        table_z,
    )


def _shelf_guide_filter(config: VisionConfig, map_center: tuple[float, float]):
    """보관대 지도(yaw 0)용 가이드 빼기 함수. 가이드를 뺄 자리가 없으면 None.

    자리마다 analyze_slot 과 같은 규칙(_guide_filter)을 그 자리 영역(중심 ± roi_half_size)
    안에서만 쓴다. 가이드는 자리 영역 안에 있기 때문이다 (vision.yaml guides).
    [주의] guides.height_mm 이 0 이면 아무것도 빼지 않는다 (가이드 없는 보관대).
    """
    half = config.processing.roi_half_size_m
    rules = []
    for slot_id, slot in sorted(config.slots.items()):
        if not slot.measured:
            continue
        product = config.product_for_slot(slot_id)
        is_guide = _guide_filter(slot, product.size if product else "", config)
        if is_guide is not None:
            rules.append((slot, is_guide))
    if not rules:
        return None

    def exclude(u: np.ndarray, v: np.ndarray, z: np.ndarray) -> np.ndarray:
        xy = np.stack([map_center[0] + u, map_center[1] + v], axis=-1)
        out = np.zeros(u.shape, dtype=bool)
        for slot, is_guide in rules:
            slot_u, slot_v = to_local(xy, slot.center_xy_m, slot.yaw_rad or 0.0)  # type: ignore[arg-type]
            inside = (np.abs(slot_u) <= half) & (np.abs(slot_v) <= half)
            out |= inside & is_guide(slot_u, slot_v, z)
        return out

    return exclude


def find_shelf_blocks(
    bundle: FrameBundle, labels: ColorLabels, config: VisionConfig, shelf: ShelfArea
) -> list[Block]:
    """보관대 범위와 그 바깥 자리 밖 블록 찾는 띠까지 한 지도에서 블록을 찾는다 (12-02 추가).

    지도 = 자리 밖 블록 찾는 범위(_search_box)와 '보관대 범위 + 블록 두 칸'을 함께 감싼 사각형.
    보관대 경계에 걸친 블록도 잘리지 않고 한 덩어리로 잡힌다. 어느 쪽에 셀지는
    split_shelf_blocks 가 블록 윗면 중심으로 정한다.
    가이드는 자리 영역 안에서만 analyze_slot 과 같은 규칙으로 뺀다 (_shelf_guide_filter).
    """
    reach = 2.0 * config.block.unit_m
    low_x = shelf.center_xy[0] - shelf.half_x - reach
    high_x = shelf.center_xy[0] + shelf.half_x + reach
    low_y = shelf.center_xy[1] - shelf.half_y - reach
    high_y = shelf.center_xy[1] + shelf.half_y + reach
    search = _search_box(config)
    if search is not None:
        (center_x, center_y), half_x, half_y, _ = search
        low_x, high_x = min(low_x, center_x - half_x), max(high_x, center_x + half_x)
        low_y, high_y = min(low_y, center_y - half_y), max(high_y, center_y + half_y)
    center = ((low_x + high_x) / 2.0, (low_y + high_y) / 2.0)
    height_map = build_height_map(
        bundle,
        center,
        0.0,
        (high_x - low_x) / 2.0,
        (high_y - low_y) / 2.0,
        GRID_RESOLUTION_M,
        _shelf_guide_filter(config, center),
    )
    return find_blocks(height_map, labels, config, shelf.floor_z, bundle.shape)


def split_shelf_blocks(blocks: list[Block], shelf: ShelfArea) -> tuple[list[Block], list[Block]]:
    """블록을 보관대 안(윗면 중심이 보관대 범위 안)과 밖으로 나눈다.

    [반환] (보관대 안, 보관대 밖). 밖 블록은 '보관대를 완전히 벗어난' 블록으로 본다 (중심 기준)
    """
    inside, outside = [], []
    for block in blocks:
        within = (
            abs(block.pose.x - shelf.center_xy[0]) <= shelf.half_x
            and abs(block.pose.y - shelf.center_xy[1]) <= shelf.half_y
        )
        (inside if within else outside).append(block)
    return inside, outside


def _in_slot_area(block: Block, slot: SlotSpecification, half: float) -> bool:
    """블록 윗면 중심이 그 자리 영역(중심 ± half) 안인지."""
    u, v = to_local(
        np.array([block.pose.x, block.pose.y]),
        slot.center_xy_m,  # type: ignore[arg-type]
        slot.yaw_rad or 0.0,
    )
    return abs(float(u)) <= half and abs(float(v)) <= half


def _touches_slot(block: Block, slot: SlotSpecification, half: float) -> bool:
    """블록 사각형이 그 자리 영역(중심 ± half)에 조금이라도 걸치는지 (사각형 위 5 × 5 점)."""
    rectangle = block.face.rectangle
    steps = np.linspace(-0.5, 0.5, 5)
    u, v = np.meshgrid(steps * rectangle.short_m, steps * rectangle.long_m)
    x, y = from_local(u.ravel(), v.ravel(), rectangle.center, rectangle.short_axis)
    slot_u, slot_v = to_local(
        np.stack([x, y], axis=-1),
        slot.center_xy_m,  # type: ignore[arg-type]
        slot.yaw_rad or 0.0,
    )
    return bool(np.any((np.abs(slot_u) <= half) & (np.abs(slot_v) <= half)))


def as_2x2_handle(block: Block, config: VisionConfig, floor_z: float) -> Block | None:
    """둘레 바탕을 못 봐서 1x1 로 읽힌 2x2 손잡이를 2x2 로 고친다. 아니면 None (12-02 추가).

    조건: 1x1 이고, 그 색이 1x1 허용 색이 아니면서 2x2 허용 색이고,
          윗면이 바닥에서 블록 1.5 칸 넘게 높다 (손잡이 윗면 = 바닥 + 50 mm. 1단 1x1 은 25 mm).
    [!] 바탕 둘레의 깊이가 비거나 가려지면 is_2x2_handle 이 손잡이를 못 알아본다
        (12-02 09:34 전체 관찰에서 실제로 있었음). 그대로 두면 '1x1 빨강'(허용 색 아님)이 되어
        세지 않고 자리 밖 블록으로 나가고, 2x2 자리는 비었다고 나온다.
    [반환] 크기 2x2, 겹친 수 = 높이 / 2x2 쌓기 높이 로 다시 센 블록
    """
    allowed = config.stock.allowed_colors
    unit = config.block.unit_m
    rise = block.pose.z - floor_z
    if (
        block.size != "1x1"
        or not block.color
        or block.color in allowed.get("1x1", ())
        or block.color not in allowed.get("2x2", ())
        or rise < 1.5 * unit
    ):
        return None
    stack_height = stack_heights(config).get("2x2") or 2.0 * unit
    levels = max(1, int(round(rise / stack_height)))
    kind = f"2x2_{block.color}"
    return dataclasses.replace(
        block,
        size="2x2",
        item_code=kind if kind in config.known_block_kinds() else "",
        levels=levels,
        residual_m=abs(rise - levels * stack_height),
    )


def assign_shelf_blocks(
    blocks: list[Block], config: VisionConfig, floor_z: float = 0.0
) -> tuple[dict[str, list[Block]], list[Block]]:
    """보관대에서 찾은 블록을 자리마다 나눈다 (모듈 머리말 [보관대 전체 세기] 3).

    [인자] floor_z: 보관대 면 높이 (손잡이만 보인 2x2 를 알아볼 때 씀, as_2x2_handle)
    [반환] (자리 이름 → 그 자리에 센 블록, 세지 않은 블록)
    """
    measured = {slot_id: slot for slot_id, slot in config.slots.items() if slot.measured}
    owners: dict[str, list[str]] = {}
    for slot_id in sorted(measured):
        product = config.product_for_slot(slot_id)
        if product is not None:
            owners.setdefault(config.block_kind_of(product.item_code), []).append(slot_id)
    allowed = config.stock.allowed_colors
    half = config.processing.roi_half_size_m
    counted: dict[str, list[Block]] = {}
    loose: list[Block] = []
    for block in blocks:
        block = as_2x2_handle(block, config, floor_z) or block
        kind = block_kind(block)
        if not kind:
            # 크기나 색을 모름: 중심이 든 자리에만 센다 (예전 자리 영역 판정과 같음)
            home = [sid for sid, slot in measured.items() if _in_slot_area(block, slot, half)]
            if home:
                counted.setdefault(home[0], []).append(block)
            else:
                loose.append(block)
            continue
        if block.color not in allowed.get(block.size, ()) or kind not in owners:
            loose.append(block)  # 허용 색이 아니거나 그 종류의 자리가 없음
            continue
        nearest = min(
            owners[kind],
            key=lambda sid: math.hypot(
                block.pose.x - measured[sid].center_xy_m[0],  # type: ignore[index]
                block.pose.y - measured[sid].center_xy_m[1],  # type: ignore[index]
            ),
        )
        counted.setdefault(nearest, []).append(block)
    return counted, loose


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
    return _count(view.blocks, config)


def _count(blocks: list[Block], config: VisionConfig) -> tuple[int, bool]:
    """블록 목록의 겹친 수 합과 '애매함' (count_blocks 와 같은 규칙)."""
    total = sum(block.levels for block in blocks)
    unsure = any(block.residual_m > config.stock.height_tolerance_m for block in blocks)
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


def stock_of_view(
    view: SlotView,
    config: VisionConfig,
    shelf_blocks: list[Block] | None = None,
    edge_explained: bool = False,
) -> SlotStockResult:
    """SlotView 하나 → 재고 한 줄 (D08 5.3).

    [인자] shelf_blocks: 보관대 전체 세기에서 이 자리에 센 블록 (assign_shelf_blocks).
           None 이면 예전처럼 자리 영역 안 블록(view.blocks)으로 센다
           edge_explained: 보관대 전체 세기에서 찾은 블록이 이 자리 영역에 걸쳐 있음.
           자리 영역 안 점이 그 블록 가장자리이므로 '윗면을 못 찾음'(UNKNOWN)으로 보지 않는다
    """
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
    blocks = view.blocks if shelf_blocks is None else shelf_blocks
    count, unsure = _count(blocks, config)
    result.count = min(count, 255)  # uint8
    half = config.processing.roi_half_size_m
    yaw = view.slot.yaw_rad if view.slot.yaw_rad is not None else 0.0
    offset_m = view.offset_m if shelf_blocks is None else _offset_out(blocks, view.slot, yaw, half)
    result.offset_mm = offset_m * 1000.0
    result.tilted = any(block.tilted for block in blocks)
    if blocks:
        result.top_height = max(block.pose.z for block in blocks)
    # 블록 이름(크기_색)과 자리 품목의 크기_색을 견준다 (12-02, S5 1x2_yellow_2 = 1x2_yellow)
    kind = config.block_kind_of(view.item_code)
    wrong = [
        block.item_code for block in view.blocks if block.item_code and block.item_code != kind
    ]
    if shelf_blocks is None:
        result.item_matches = not wrong
        result.detected_item = wrong[0] if wrong else ""
    # 보관대 전체 세기에서는 자리 영역 안의 다른 품목도 제 품목 자리에 세었으므로
    # 이 자리를 '다른 품목'(C 가 UNKNOWN 으로 둠)으로 보내지 않는다. 글로만 남긴다
    note = (
        f" / 자리 영역 안 다른 품목: {', '.join(wrong)}"
        if wrong and shelf_blocks is not None
        else ""
    )
    if unsure or (view.any_points and not view.blocks and not edge_explained):
        result.level = codes.LEVEL_UNKNOWN
        result.detail = "높이로 센 개수가 애매함" if unsure else "블록 점은 있는데 윗면을 못 찾음"
    else:
        result.level = codes.LEVEL_EMPTY if count == 0 else codes.LEVEL_OK
        result.detail = describe(blocks)
    result.detail += note
    return result


@dataclass
class StockResult:
    """estimate_stock 의 결과."""

    code: int
    slots: list[SlotStockResult] = field(default_factory=list)
    #: 자리 밖 블록의 윗면 자세
    strays: list[PlanarPose] = field(default_factory=list)
    detail: str = ""
    #: 보관대 전체 세기에서 쓴 보관대 범위 (debug_image 에 그림). 예전 방식이면 None (12-02)
    shelf: ShelfArea | None = None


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
    # 보관대 전체 세기 (12-02): 보관대 어디에 있든 크기·허용 색으로 그 품목 자리에 센다
    shelf = shelf_area(config) if config.stock.count_whole_shelf else None
    out.shelf = shelf
    counted: dict[str, list[Block]] = {}
    loose: list[Block] = []
    outside: list[Block] = []
    if shelf is not None:
        inside, outside = split_shelf_blocks(
            find_shelf_blocks(bundle, labels, config, shelf), shelf
        )
        counted, loose = assign_shelf_blocks(inside, config, shelf.floor_z)
    # 보관대 전체 세기에서 찾은 블록 전부 (자리 영역에 걸친 가장자리 점을 설명하는 데 쓴다)
    found = [block for blocks in counted.values() for block in blocks] + loose + outside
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
        view = analyze_slot(bundle, labels, config, slot)
        shelf_blocks = counted.get(slot_id, []) if shelf is not None else None
        edge_explained = shelf is not None and any(
            _touches_slot(block, slot, half) for block in found
        )
        out.slots.append(stock_of_view(view, config, shelf_blocks, edge_explained))
    if shelf is None:
        out.strays = find_strays(bundle, labels, config)
        out.detail = f"자리 {len(out.slots)}개, 자리 밖 블록 {len(out.strays)}개"
        return out
    # 보관대를 완전히 벗어난 블록(윗면 중심이 보관대 범위 밖) = 자리 밖 블록 (예전과 같은 기준:
    # 크기를 알고 테이블보다 stray_min_height 이상 높음). 찾는 범위는 예전 그대로 _search_box
    stray_min = shelf.floor_z + config.stock.stray_min_height_m
    gone = [block for block in outside if block.size and block.pose.z >= stray_min]
    # 보관대 안에 있지만 세지 않은 블록(허용 색이 아니거나 자리가 없는 종류)도 자리 밖 블록으로
    # 알린다 (C 는 경고만 하고 치우지 않음). 크기를 모르는 덩어리는 알리지 않는다
    named = [block for block in loose if block.size and block.pose.z >= stray_min]
    out.strays = [block.pose for block in gone + named]
    out.detail = (
        f"자리 {len(out.slots)}개, 보관대 밖 블록 {len(gone)}개, "
        f"보관대 안 세지 않은 블록 {len(named)}개"
    )
    if named:
        out.detail += " (" + ", ".join(block_kind(block) or block.size for block in named) + ")"
    return out


def find_strays(bundle: FrameBundle, labels: ColorLabels, config: VisionConfig) -> list[PlanarPose]:
    """자리 영역 밖에서 테이블보다 stray_min_height 이상 높은 블록 크기의 덩어리 (D08 5.3).

    찾는 범위 = 잰 자리 중심들을 감싼 사각형 + stray_search_margin. 테이블 높이 = 자리 바닥 중앙값.
    [주의] stock.count_whole_shelf: false 일 때만 쓴다. true 이면 estimate_stock 이
           find_shelf_blocks 한 번으로 보관대 안과 밖을 함께 본다 (12-02)
    """
    search = _search_box(config)
    if search is None:
        return []
    center, half_x, half_y, table_z = search
    height_map = build_height_map(bundle, center, 0.0, half_x, half_y, STRAY_GRID_RESOLUTION_M)
    half = config.processing.roi_half_size_m
    in_slot = np.zeros_like(height_map.z, dtype=bool)
    for slot in config.slots.values():
        if slot.measured:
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
