"""
==============================================================================
test_block_analyzer.py
블록 인식(block_analyzer.py)의 단위 시험이다: 품목 판정(VT-1), 윗면 자세(VT-3),
DetectBlock 결과 코드의 순서(D08 5.2, P1~P4). ROS 없이 가짜 장면(synth.py)으로 돌린다.

[사용] cd src/kitting_vision && python3 -m pytest test/test_block_analyzer.py -q
[근거] D08 4.1~4.3, 5.2, 9절 VT-1·VT-3, D12 5.4 (가이드)
[주의] 가짜 장면에는 깊이 잡음이 없다. 합격 기준 수치(±3 mm, ±3도)는 실물 VT-3에서
       다시 확인한다.
==============================================================================
"""

import math

import numpy as np
import pytest
from synth import Camera, Patch, block_patches, guide_patches, render

from kitting_vision import block_analyzer as ba
from kitting_vision.codes import ResultCode as RC

ITEMS = [
    "1x1_yellow",
    "1x1_orange",
    "1x1_purple",
    "1x2_purple",
    "1x2_orange",
    "1x2_yellow",
    "2x2_red",
    "2x2_blue",
    "2x2_green",
]


def _observe(cfg, item_code, patches, expected_item="", with_guides=True):
    """품목의 자리 바로 위 0.35 m 에서 장면을 그려 관찰한다 (SLOT_VIEW 와 같은 조건)."""
    product = cfg.products[item_code]
    slot = cfg.slots[product.slot_id]
    if with_guides:
        patches = patches + guide_patches(product.size, slot.center_xy_m, slot.floor_z_m)
    cam = Camera(slot.center_xy_m, slot.floor_z_m + 0.35)
    scene = render(cam, patches, slot.floor_z_m)
    return ba.observe_slot(scene, slot, product, cfg, expected_item), scene


def _stack(cfg, item_code, count=1, offset=(0.0, 0.0), yaw=0.0, tilt=0.0, color=None, size=None):
    """품목의 자리에 블록 더미를 놓는다. color, size 를 주면 다른 블록으로 바꾼다."""
    product = cfg.products[item_code]
    slot = cfg.slots[product.slot_id]
    center = (slot.center_xy_m[0] + offset[0], slot.center_xy_m[1] + offset[1])
    return block_patches(
        size or product.size, color or product.color, center, slot.floor_z_m, count, yaw, tilt
    )


# ---------------- 크기와 품목 판정 (D08 4.3) ----------------
def test_classify_top_shape_tolerance():
    """윗면 25×25는 정사각, 25×50은 직사각, 허용치(±5 mm)를 벗어나면 모름이다."""
    unit, tol = 0.025, 0.005
    assert ba.classify_top_shape(0.027, 0.023, unit, tol) == ba.SHAPE_SQUARE
    assert ba.classify_top_shape(0.052, 0.026, unit, tol) == ba.SHAPE_RECT
    assert ba.classify_top_shape(0.050, 0.050, unit, tol) == ba.SHAPE_UNKNOWN  # 2x2 바탕만 보임
    assert ba.classify_top_shape(0.038, 0.025, unit, tol) == ba.SHAPE_UNKNOWN
    assert ba.classify_top_shape(0.025, 0.015, unit, tol) == ba.SHAPE_UNKNOWN


def test_resolve_item_uses_color_and_ring(cfg):
    """25×25 윗면은 색으로 1x1과 2x2를 가르고, 바탕 띠와 어긋나면 모름("")이다."""
    p = cfg.products
    assert ba.resolve_item(ba.SHAPE_SQUARE, False, "yellow", p) == "1x1_yellow"
    assert ba.resolve_item(ba.SHAPE_SQUARE, True, "red", p) == "2x2_red"
    assert ba.resolve_item(ba.SHAPE_SQUARE, None, "red", p) == "2x2_red"  # 띠를 못 봐도 색으로
    assert ba.resolve_item(ba.SHAPE_RECT, None, "purple", p) == "1x2_purple"
    assert ba.resolve_item(ba.SHAPE_SQUARE, True, "yellow", p) == ""  # 1x1 색인데 바탕이 보임
    assert ba.resolve_item(ba.SHAPE_SQUARE, False, "red", p) == ""  # 2x2 색인데 바탕이 없음
    assert ba.resolve_item(ba.SHAPE_RECT, None, "red", p) == ""  # 그런 품목이 없음
    assert ba.resolve_item(ba.SHAPE_SQUARE, None, "", p) == ""  # 색 모름
    assert ba.resolve_item(ba.SHAPE_UNKNOWN, None, "yellow", p) == ""  # 크기 모름


# ---------------- VT-1 품목 판정 ----------------
# @pytest.mark.parametrize: 같은 시험을 값만 바꿔 여러 번 돌린다 (품목마다 한 번).
@pytest.mark.parametrize("item_code", ITEMS)
def test_vt1_nine_items_detected(cfg, item_code):
    """VT-1: 9품목이 제 자리에서 제 품목 코드로 인식되고 결과 코드는 0이다."""
    obs, _ = _observe(cfg, item_code, _stack(cfg, item_code, count=1))
    assert obs.detected_item == item_code and obs.matches
    assert ba.judge_detect(obs, cfg.vision) == RC.OK
    assert obs.count == 1 and obs.top.graspable and not obs.tilted
    assert obs.confidence > 0.9


def test_vt1_single_1x1_is_not_a_handle(cfg):
    """VT-1: 바닥에 하나 놓인 1x1을 2x2 손잡이로 보지 않는다 (윗면 25 mm 아래는 바닥이다)."""
    obs, _ = _observe(cfg, "1x1_yellow", _stack(cfg, "1x1_yellow", count=1))
    assert obs.top.base_ring is False
    obs, _ = _observe(cfg, "2x2_red", _stack(cfg, "2x2_red", count=1))
    assert obs.top.base_ring is True


# ---------------- VT-3 윗면 자세 ----------------
@pytest.mark.parametrize("yaw_deg", [-60, -20, 0, 35, 80])
def test_vt3_top_pose_of_1x2(cfg, yaw_deg):
    """VT-3: 어긋나고 돌아간 1x2의 윗면 중심 ±3 mm, grasp_yaw ±3도, 높이 ±3 mm."""
    yaw = math.radians(yaw_deg)
    slot = cfg.slots[cfg.products["1x2_purple"].slot_id]
    offset = (0.004, -0.003)
    # 돌아간 블록은 가이드와 겹치므로 가이드 없이 본다
    obs, _ = _observe(
        cfg, "1x2_purple", _stack(cfg, "1x2_purple", 2, offset, yaw), with_guides=False
    )
    top = obs.top
    assert top.center[0] == pytest.approx(slot.center_xy_m[0] + offset[0], abs=0.003)
    assert top.center[1] == pytest.approx(slot.center_xy_m[1] + offset[1], abs=0.003)
    assert top.center[2] == pytest.approx(slot.floor_z_m + 0.050, abs=0.003)
    assert math.degrees(abs(ba.geometry.wrap_half_pi(top.grasp_yaw - yaw))) < 3.0
    assert -math.pi / 2 < top.grasp_yaw <= math.pi / 2  # D07 2절 범위
    assert obs.offset_m == pytest.approx(0.005, abs=0.002)


def test_vt3_square_top_follows_slot_yaw(cfg):
    """VT-3: 정사각 윗면은 두 변 가운데 자리의 yaw(손가락 방향)에 가까운 쪽을 잡는 축으로 고른다."""
    yaw = math.radians(12)
    obs, _ = _observe(cfg, "1x1_orange", _stack(cfg, "1x1_orange", 3, yaw=yaw), with_guides=False)
    assert math.degrees(abs(obs.top.grasp_yaw - yaw)) < 3.0  # 12 + 90도가 아니다


# ---------------- D08 5.2 표의 순서 ----------------
def test_detect_1_invalid_depth_is_101(cfg):
    """5.2-1 (P3): 깊이가 빈 픽셀이 관심 영역의 30%를 넘으면 101이다. 블록이 있어도 그렇다."""
    product = cfg.products["1x1_yellow"]
    slot = cfg.slots[product.slot_id]
    cam = Camera(slot.center_xy_m, slot.floor_z_m + 0.35)
    scene = render(cam, _stack(cfg, "1x1_yellow", 2), slot.floor_z_m)
    roi = ba.slot_roi(scene, slot, product, cfg.vision)
    rows = roi.v0 + int((roi.v1 - roi.v0) * 0.4)
    scene.points[roi.v0 : rows] = np.nan  # 관심 영역의 위쪽 40%를 측정 실패로 만든다
    obs = ba.observe_slot(scene, slot, product, cfg)
    assert obs.invalid_ratio > 0.3
    assert ba.judge_detect(obs, cfg.vision) == RC.BLOCK_NOT_FOUND


def test_detect_2_empty_slot_is_301(cfg):
    """5.2-2 (P1): 자리 바닥만 보이면 301이다. 가이드(25 mm)를 블록으로 세지 않는다 (D12 5.4)."""
    for item_code in ("1x1_yellow", "1x2_purple", "2x2_red"):
        obs, _ = _observe(cfg, item_code, [])
        assert obs.floor_only and obs.count == 0
        assert ba.judge_detect(obs, cfg.vision) == RC.OUT_OF_STOCK


def test_detect_3_unknown_color_is_101_not_201(cfg):
    """5.2-3 (P3): 색을 모르는 블록은 다른 품목(201)이 아니라 못 찾음(101)으로 재시도한다."""
    obs, _ = _observe(cfg, "1x1_yellow", _stack(cfg, "1x1_yellow", 2, color="gray"))
    assert obs.top.color == "" and obs.detected_item == ""
    assert ba.judge_detect(obs, cfg.vision) == RC.BLOCK_NOT_FOUND


def test_detect_3_unknown_size_is_101(cfg):
    """5.2-3 (P3): 윗면 크기가 어느 품목과도 맞지 않으면 101이다 (예: 25×38 mm 조각).

    가이드 높이(25 mm)보다 위에 놓는다. 그 아래에서는 블록 폭 바깥을 보지 않기 때문이다.
    """
    slot = cfg.slots[cfg.products["1x1_yellow"].slot_id]
    odd = [Patch(slot.center_xy_m, (0.025, 0.038), slot.floor_z_m + 0.050, "yellow")]
    obs, _ = _observe(cfg, "1x1_yellow", odd, with_guides=False)
    assert obs.top.shape == ba.SHAPE_UNKNOWN
    assert ba.judge_detect(obs, cfg.vision) == RC.BLOCK_NOT_FOUND


def test_detect_4_other_color_is_201(cfg):
    """5.2-4 (P2): 노랑 1x1 자리에 보라 1x1이 있으면 201이고 detected_item 에 그 품목이 온다."""
    obs, _ = _observe(cfg, "1x1_yellow", _stack(cfg, "1x1_yellow", 2, color="purple"))
    assert obs.detected_item == "1x1_purple" and not obs.matches
    assert ba.judge_detect(obs, cfg.vision) == RC.SLOT_STOCK_MISMATCH


def test_detect_4_other_size_is_201(cfg):
    """5.2-4 (P2): 1x2 보라 자리에 같은 색 1x1이 있으면 크기가 달라 201이다."""
    obs, _ = _observe(cfg, "1x2_purple", _stack(cfg, "1x2_purple", 2, size="1x1"))
    assert obs.detected_item == "1x1_purple"
    assert ba.judge_detect(obs, cfg.vision) == RC.SLOT_STOCK_MISMATCH


def test_detect_4_uses_request_expected_item(cfg):
    """5.2-4: 요청의 expected_item 과 비교한다. 같은 장면도 기대 품목이 다르면 201이다."""
    patches = _stack(cfg, "1x1_yellow", 2)
    obs, _ = _observe(cfg, "1x1_yellow", patches, expected_item="1x1_orange")
    assert obs.expected_item == "1x1_orange"
    assert ba.judge_detect(obs, cfg.vision) == RC.SLOT_STOCK_MISMATCH


def test_detect_5_tilted_is_102(cfg):
    """5.2-5 (P4): 윗면이 5도 넘게 기울면 102이고, 4도면 통과한다."""
    obs, _ = _observe(cfg, "1x2_orange", _stack(cfg, "1x2_orange", 2, tilt=math.radians(8)))
    assert obs.tilted and obs.matches
    assert ba.judge_detect(obs, cfg.vision) == RC.BLOCK_NOT_GRASPABLE
    obs, _ = _observe(cfg, "1x2_orange", _stack(cfg, "1x2_orange", 2, tilt=math.radians(4)))
    assert not obs.tilted and ba.judge_detect(obs, cfg.vision) == RC.OK


def test_detect_5_no_finger_gap_is_102(cfg):
    """5.2-5 (P4): 짧은 축 옆에 윗면보다 8 mm 낮은 것이 붙어 있으면 틈이 없어 102다.

    손가락 삽입 깊이는 12 mm 다. 옆의 면이 그보다 얕게(8 mm) 낮으면 손가락이 못 들어간다.
    """
    product = cfg.products["1x1_purple"]
    slot = cfg.slots[product.slot_id]
    top_z = slot.floor_z_m + 2 * 0.025
    neighbor = Patch(
        (slot.center_xy_m[0] + 0.025, slot.center_xy_m[1]), (0.024, 0.025), top_z - 0.008, "gray"
    )
    obs, _ = _observe(cfg, "1x1_purple", _stack(cfg, "1x1_purple", 2) + [neighbor])
    assert obs.matches and not obs.top.graspable
    assert ba.judge_detect(obs, cfg.vision) == RC.BLOCK_NOT_GRASPABLE


def test_detect_5_deep_neighbor_leaves_gap(cfg):
    """5.2-5: 옆의 면이 삽입 깊이보다 깊게(20 mm) 낮으면 틈이 있다고 본다."""
    product = cfg.products["1x1_purple"]
    slot = cfg.slots[product.slot_id]
    top_z = slot.floor_z_m + 2 * 0.025
    neighbor = Patch(
        (slot.center_xy_m[0] + 0.025, slot.center_xy_m[1]), (0.024, 0.025), top_z - 0.020, "gray"
    )
    obs, _ = _observe(cfg, "1x1_purple", _stack(cfg, "1x1_purple", 2) + [neighbor])
    assert obs.top.graspable and ba.judge_detect(obs, cfg.vision) == RC.OK


def test_detect_roi_outside_image_is_101(cfg):
    """관심 영역이 화면 밖이면 (다른 자리를 보고 있으면) 101이다."""
    product = cfg.products["1x1_yellow"]
    slot = cfg.slots[product.slot_id]
    cam = Camera((slot.center_xy_m[0] + 0.5, slot.center_xy_m[1]), slot.floor_z_m + 0.35)
    obs = ba.observe_slot(render(cam, [], slot.floor_z_m), slot, product, cfg)
    assert obs.roi.empty and ba.judge_detect(obs, cfg.vision) == RC.BLOCK_NOT_FOUND
