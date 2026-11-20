"""
==============================================================================
test_stock.py
개수 추정과 재고 단계(stock.py)의 단위 시험이다 (VT-2의 pytest 부분). ROS 없이 돌아간다.

[사용] cd src/kitting_vision && python3 -m pytest test/test_stock.py -q
[근거] D08 4.4 (개수, 나머지 6 mm), 5.3 (가시 90%, 깊이 유효 80%, 자리 밖 블록),
       9절 VT-2, D07 5.1 (SlotStock)
==============================================================================
"""

import numpy as np
import pytest
from synth import Camera, Patch, block_patches, guide_patches, render

from kitting_vision import block_analyzer as ba
from kitting_vision import stock
from kitting_vision.codes import StockLevel as L

#: (품목, 개수) 조합: 1x1·1x2는 0~4단, 2x2는 0~2단 (D08 9절 VT-2)
STACKS = [(item, n) for item in ("1x1_yellow", "1x2_purple") for n in range(5)] + [
    ("2x2_red", n) for n in range(3)
]


def _slot_scene(cfg, item_code, patches, cam_offset=(0.0, 0.0)):
    """품목의 자리 위에서 본 장면과 그 자리, 품목을 돌려준다."""
    product = cfg.products[item_code]
    slot = cfg.slots[product.slot_id]
    patches = patches + guide_patches(product.size, slot.center_xy_m, slot.floor_z_m)
    center = (slot.center_xy_m[0] + cam_offset[0], slot.center_xy_m[1] + cam_offset[1])
    scene = render(Camera(center, slot.floor_z_m + 0.35), patches, slot.floor_z_m)
    return scene, slot, product


def _stock(cfg, item_code, patches, cam_offset=(0.0, 0.0)):
    """자리를 관찰해 SlotStock 에 넣을 값을 만든다 (EstimateStock 과 같은 순서)."""
    scene, slot, product = _slot_scene(cfg, item_code, patches, cam_offset)
    obs = ba.observe_slot(scene, slot, product, cfg)
    return stock.stock_from_observation(obs, product, cfg.vision)


# ---------------- 개수 (D08 4.4) ----------------
# @pytest.mark.parametrize: 같은 시험을 값만 바꿔 여러 번 돌린다.
@pytest.mark.parametrize(
    "height_mm, stack_mm, count, ok",
    [
        (0, 25, 0, True),
        (2, 25, 0, True),  # 바닥 근처 잡음
        (25, 25, 1, True),
        (52, 25, 2, True),
        (100, 25, 4, True),
        (50, 50, 1, True),  # 2x2는 50 mm에 1개
        (100, 50, 2, True),  # 2x2는 100 mm에 2개 (V8)
        (38, 25, 2, False),  # 반 개를 넘으면 올린다. 나머지 12 mm > 6 mm
        (32, 25, 1, False),  # 나머지 7 mm > 6 mm
        (31, 25, 1, True),  # 나머지 6 mm 는 허용
        (25, 50, 1, False),  # 2x2 자리에 25 mm: 나머지 25 mm
        (-3, 25, 0, True),  # 바닥보다 조금 낮게 재인 경우
    ],
)
def test_vt2_count_from_height(height_mm, stack_mm, count, ok):
    """VT-2: 개수 = round(높이 ÷ 블록 높이), 나머지가 6 mm 를 넘으면 맞지 않음."""
    assert stock.count_from_height(height_mm / 1000, stack_mm / 1000, 0.006) == (count, ok)


@pytest.mark.parametrize("item_code, count", STACKS)
def test_vt2_stack_counts_from_scene(cfg, item_code, count):
    """VT-2: 자리마다 0~4단(2x2는 0~2단)을 그려 개수와 단계가 모두 맞는지 본다."""
    product = cfg.products[item_code]
    slot = cfg.slots[product.slot_id]
    patches = block_patches(product.size, product.color, slot.center_xy_m, slot.floor_z_m, count)
    result = _stock(cfg, item_code, patches)
    assert result.count == count
    assert result.level == (L.EMPTY if count == 0 else L.OK)
    assert result.capacity == product.capacity and result.item_code == item_code
    assert result.item_matches and result.detected_item == ""
    assert result.top_height_m == pytest.approx(
        slot.floor_z_m + count * product.stack_height_m, abs=0.003
    )


# ---------------- 단계 (D08 4.4, 5.3) ----------------
def test_slot_level_rules(cfg):
    """A는 EMPTY 와 UNKNOWN 만 정한다. 나머지는 OK 로 두고 C가 경고 단계를 계산한다."""
    v = cfg.vision
    assert stock.slot_level(0, True, 4, 1.0, 1.0, v) == L.EMPTY
    assert stock.slot_level(1, True, 4, 1.0, 1.0, v) == L.OK  # warn_at 이하여도 OK
    assert stock.slot_level(2, False, 4, 1.0, 1.0, v) == L.UNKNOWN  # 높이가 배수와 안 맞음
    assert stock.slot_level(5, True, 4, 1.0, 1.0, v) == L.UNKNOWN  # capacity 초과
    assert stock.slot_level(2, True, 4, 0.89, 1.0, v) == L.UNKNOWN  # 화면에 90% 미만
    assert stock.slot_level(2, True, 4, 0.90, 0.80, v) == L.OK  # 경계값은 잰다
    assert stock.slot_level(2, True, 4, 1.0, 0.79, v) == L.UNKNOWN  # 깊이 유효 80% 미만


def test_height_between_blocks_is_unknown(cfg):
    """높이가 블록 높이의 배수에서 10 mm 벗어나면 LEVEL_UNKNOWN 이다 (D08 4.4)."""
    slot = cfg.slots[cfg.products["1x2_purple"].slot_id]
    odd = [Patch(slot.center_xy_m, (0.025, 0.05), slot.floor_z_m + 0.060, "purple")]
    assert _stock(cfg, "1x2_purple", odd).level == L.UNKNOWN


def test_partly_visible_slot_is_unknown(cfg):
    """자리 영역이 화면에 90% 미만 들어오면 LEVEL_UNKNOWN 이다. C가 SLOT_VIEW 로 다시 본다."""
    product = cfg.products["1x1_yellow"]
    slot = cfg.slots[product.slot_id]
    patches = block_patches("1x1", "yellow", slot.center_xy_m, slot.floor_z_m, 2)
    result = _stock(cfg, "1x1_yellow", patches, cam_offset=(0.06, 0.0))
    assert result.level == L.UNKNOWN


def test_invalid_depth_slot_is_unknown(cfg):
    """자리 영역의 깊이 유효 픽셀이 80% 미만이면 LEVEL_UNKNOWN 이다 (D08 5.3)."""
    product = cfg.products["1x1_yellow"]
    slot = cfg.slots[product.slot_id]
    scene, slot, product = _slot_scene(
        cfg, "1x1_yellow", block_patches("1x1", "yellow", slot.center_xy_m, slot.floor_z_m, 2)
    )
    roi = ba.slot_roi(scene, slot, product, cfg.vision)
    scene.points[roi.v0 : roi.v0 + int((roi.v1 - roi.v0) * 0.25)] = np.nan
    obs = ba.observe_slot(scene, slot, product, cfg)
    assert stock.stock_from_observation(obs, product, cfg.vision).level == L.UNKNOWN


def test_other_item_on_top_is_reported(cfg):
    """맨 위 블록이 다른 품목이면 item_matches=false 와 detected_item 을 돌려준다."""
    slot = cfg.slots[cfg.products["1x1_yellow"].slot_id]
    patches = block_patches("1x1", "orange", slot.center_xy_m, slot.floor_z_m, 2)
    result = _stock(cfg, "1x1_yellow", patches)
    assert not result.item_matches and result.detected_item == "1x1_orange"
    assert result.count == 2 and result.level == L.OK


def test_unidentified_top_is_unknown_not_mismatch(cfg):
    """색을 모르는 블록은 '다른 품목'으로 보지 않고 LEVEL_UNKNOWN 으로 돌려준다 (제안)."""
    slot = cfg.slots[cfg.products["1x1_yellow"].slot_id]
    patches = block_patches("1x1", "gray", slot.center_xy_m, slot.floor_z_m, 2)
    result = _stock(cfg, "1x1_yellow", patches)
    assert result.level == L.UNKNOWN and result.item_matches and result.detected_item == ""


def test_offset_and_tilt_are_reported(cfg):
    """자리 중심에서 어긋난 거리는 mm 로, 기울기는 tilted 로 돌려준다 (D07 5.1)."""
    slot = cfg.slots[cfg.products["1x2_orange"].slot_id]
    center = (slot.center_xy_m[0] + 0.006, slot.center_xy_m[1])
    patches = block_patches("1x2", "orange", center, slot.floor_z_m, 2, tilt=0.14)
    result = _stock(cfg, "1x2_orange", patches)
    assert result.offset_mm == pytest.approx(6.0, abs=2.0)
    assert result.tilted


def test_unknown_stock_for_unmeasured_slot(cfg):
    """cell.yaml 에 없거나 실측 전인 자리는 LEVEL_UNKNOWN 으로 돌려준다."""
    result = stock.unknown_stock("S1", cfg.product_for_slot("S1"))
    assert result.level == L.UNKNOWN and result.item_code == "1x1_yellow"
    assert stock.unknown_stock("S99", None).item_code == ""


# ---------------- 잴 자리 (D07 6.1) ----------------
def test_slots_for_view():
    """slot_ids 를 비우면 SLOT_VIEW_Sn 은 그 자리 하나, 그 밖의 자세는 모든 자리다."""
    known = ["S2", "S1", "S3"]
    assert stock.slots_for_view("SHELF_VIEW_ALL", [], known) == ["S1", "S2", "S3"]
    assert stock.slots_for_view("SLOT_VIEW_S3", [], known) == ["S3"]
    assert stock.slots_for_view("SHELF_VIEW_ALL", ["S2"], known) == ["S2"]


# ---------------- 자리 밖 블록 (D08 5.3) ----------------
def test_stray_block_between_slots(cfg):
    """자리 영역 밖에 놓인 블록을 stray_blocks 로 돌려주고, 자리 안의 더미는 넣지 않는다."""
    product = cfg.products["1x1_yellow"]
    slot = cfg.slots[product.slot_id]
    stray_xy = (slot.center_xy_m[0] + 0.005, slot.center_xy_m[1] + 0.060)
    patches = block_patches("1x1", "yellow", slot.center_xy_m, slot.floor_z_m, 3)
    patches += block_patches("1x1", "purple", stray_xy, slot.floor_z_m, 1)
    scene, _, _ = _slot_scene(cfg, "1x1_yellow", patches)
    poses = stock.find_stray_blocks(scene, list(cfg.slots.values()), cfg.vision)
    assert len(poses) == 1
    assert poses[0].position[0] == pytest.approx(stray_xy[0], abs=0.003)
    assert poses[0].position[1] == pytest.approx(stray_xy[1], abs=0.003)
    assert poses[0].position[2] == pytest.approx(slot.floor_z_m + 0.025, abs=0.003)


def test_no_stray_on_clean_table(cfg):
    """자리 밖이 비어 있으면 빈 목록이다. 가이드(자리 영역 안)는 자리 밖 블록이 아니다."""
    scene, _, _ = _slot_scene(cfg, "1x1_yellow", [])
    assert stock.find_stray_blocks(scene, list(cfg.slots.values()), cfg.vision) == []
    assert stock.find_stray_blocks(scene, [], cfg.vision) == []  # 실측된 자리가 없으면 찾지 않음


def test_low_thing_is_not_stray(cfg):
    """테이블보다 20 mm 이상 높지 않은 것(예: 10 mm 판)은 자리 밖 블록이 아니다."""
    slot = cfg.slots[cfg.products["1x1_yellow"].slot_id]
    low = Patch(
        (slot.center_xy_m[0], slot.center_xy_m[1] + 0.06), (0.025, 0.025), slot.floor_z_m + 0.01
    )
    scene, _, _ = _slot_scene(cfg, "1x1_yellow", [low])
    assert stock.find_stray_blocks(scene, list(cfg.slots.values()), cfg.vision) == []
