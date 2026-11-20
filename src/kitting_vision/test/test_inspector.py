"""
==============================================================================
test_inspector.py
구멍 판정과 남는 블록 찾기(inspector.py)의 단위 시험이다 (VT-6의 pytest 부분).
ROS 없이 가짜 상자 장면(synth.py)으로 돌린다.

[사용] cd src/kitting_vision && python3 -m pytest test/test_inspector.py -q
[근거] D08 5.4 (occupied), 5.5 (판정 순서, 상자 움직임, 남는 블록), 9절 VT-6,
       D12 6.1 (층 구조: 윗판 0, 구멍 바닥 -15 / -40, 끼운 블록 윗면 +10 mm), 사례 Q1~Q6
==============================================================================
"""

import math

import numpy as np
import pytest
from synth import UNIT, Camera, Patch, box_patches, render

from kitting_vision import geometry, inspector
from kitting_vision.codes import Verdict as V

#: 시험용 상자 자세: base_link 에서 본 상자 마커. 17도 돌려 놓아 축이 나란하지 않게 한다
T_BASE_BOX = geometry.make_transform(geometry.rot_z(math.radians(17)), np.array([0.45, 0.05, 0.06]))

#: BASIC 상자를 주문대로 다 채운 내용: hole_index → (크기, 색, 덜 끼운 높이)
BASIC_FULL = {
    0: ("2x2", "red", 0.0),
    1: ("1x1", "yellow", 0.0),
    2: ("1x1", "orange", 0.0),
    3: ("1x2", "purple", 0.0),
    4: ("1x1", "purple", 0.0),
    5: ("1x1", "yellow", 0.0),
    6: ("1x2", "orange", 0.0),
    7: ("1x1", "orange", 0.0),
    8: ("1x1", "purple", 0.0),
}


def _box_scene(cfg, contents, extra=None):
    """BASIC 상자를 윗판 0.5 m 위에서 본 장면을 그려 상자 좌표의 점과 HSV를 돌려준다."""
    box = cfg.boxes["BASIC"]
    patches = box_patches(T_BASE_BOX, list(box.holes), contents) + (extra or [])
    center = geometry.transform_points(T_BASE_BOX, np.array([-0.0825, -0.047, 0.0]))
    cam = Camera((float(center[0]), float(center[1])), 0.56, width=800, rows=600, focal=1000.0)
    scene = render(cam, patches, floor_z=0.0)
    points_box, hsv, roi = inspector.box_view(scene, T_BASE_BOX, box, cfg.vision)
    assert roi.visible_ratio == pytest.approx(1.0)  # 상자 전체가 화면 안에 있어야 한다
    return points_box, hsv, box


def _verdict(cfg, contents, hole_index, expected_item):
    """구멍 하나를 재서 판정한다 (InspectBox 와 같은 순서)."""
    points_box, hsv, box = _box_scene(cfg, contents)
    hole = box.holes[hole_index]
    meas = inspector.measure_hole(points_box, hsv, hole, cfg.vision)
    verdict, detected = inspector.judge_hole(meas, hole, cfg.products.get(expected_item), cfg)
    return verdict, detected, meas


def _on_box(xy_box, size, z_box, color):
    """상자 좌표의 위치에 놓인 면 하나를 base_link 의 Patch 로 만든다."""
    p = geometry.transform_points(T_BASE_BOX, np.array([xy_box[0], xy_box[1], z_box]))
    return Patch((float(p[0]), float(p[1])), size, float(p[2]), color, math.radians(17), layer=3)


# ---------------- 구멍 영역 (D12 6.1) ----------------
def test_hole_half_sizes(cfg):
    """구멍 입구는 블록보다 2 mm 크다: 1x1 27×27, 1x2 27×52, 2x2 52×52 mm."""
    holes = {h.hole_size: h for h in cfg.boxes["BASIC"].holes}
    v = cfg.vision
    assert inspector.hole_half_sizes(holes["1x1"], v) == pytest.approx((0.0135, 0.0135))
    assert inspector.hole_half_sizes(holes["1x2"], v) == pytest.approx((0.0135, 0.0260))
    assert inspector.hole_half_sizes(holes["2x2"], v) == pytest.approx((0.0260, 0.0260))


# ---------------- VT-6 판정 순서 (D08 5.5) ----------------
def test_vt6_all_ok_when_filled_as_ordered(cfg):
    """VT-6: 주문대로 다 끼운 상자는 모든 구멍이 VERDICT_OK 이고 높이는 윗판 위 10 mm 다."""
    points_box, hsv, box = _box_scene(cfg, BASIC_FULL)
    for hole in box.holes:
        size, color, _ = BASIC_FULL[hole.hole_index]
        item = f"{size}_{color}"
        meas = inspector.measure_hole(points_box, hsv, hole, cfg.vision)
        verdict, detected = inspector.judge_hole(meas, hole, cfg.products[item], cfg)
        assert (verdict, detected) == (V.OK, item), hole.hole_index
        assert meas.top_z == pytest.approx(0.010, abs=0.0015)  # 목표 ±1.5 mm (D08 7.1)


# @pytest.mark.parametrize: 같은 시험을 값만 바꿔 여러 번 돌린다 (구멍 크기마다 한 번).
@pytest.mark.parametrize("hole_index, item", [(0, "2x2_red"), (1, "1x1_yellow"), (3, "1x2_purple")])
def test_vt6_q4_empty_hole(cfg, hole_index, item):
    """VT-6 (Q4): 빈 구멍은 VERDICT_EMPTY 이고 detected_item 은 비어 있다."""
    contents = {k: v for k, v in BASIC_FULL.items() if k != hole_index}
    verdict, detected, meas = _verdict(cfg, contents, hole_index, item)
    assert (verdict, detected) == (V.EMPTY, "")
    assert meas.top_z < 0  # 윗판보다 아래 (구멍 바닥)


def test_vt6_q2_small_block_in_long_hole(cfg):
    """VT-6 (Q2): 1x2 구멍에 1x1이 들어 있으면 윤곽이 달라 VERDICT_WRONG_SIZE 다."""
    contents = dict(BASIC_FULL)
    contents[3] = ("1x1", "purple", 0.0)
    verdict, detected, _ = _verdict(cfg, contents, 3, "1x2_purple")
    assert (verdict, detected) == (V.WRONG_SIZE, "1x1_purple")


def test_vt6_q2_small_block_in_2x2_hole_is_low(cfg):
    """VT-6 (Q2): 2x2 구멍에 1x1·1x2가 들어가면 윗면이 25 mm 낮아 VERDICT_WRONG_SIZE 다."""
    for size, color in (("1x1", "yellow"), ("1x2", "purple")):
        contents = dict(BASIC_FULL)
        contents[0] = (size, color, 0.0)
        verdict, _, meas = _verdict(cfg, contents, 0, "2x2_red")
        assert verdict == V.WRONG_SIZE
        assert meas.top_z == pytest.approx(-0.015, abs=0.002)


def test_vt6_q3_not_seated(cfg):
    """VT-6 (Q3): 윗면이 기대 높이보다 4 mm 넘게 높으면 NOT_SEATED, 3 mm 면 통과한다."""
    contents = dict(BASIC_FULL)
    contents[1] = ("1x1", "yellow", 0.006)
    assert _verdict(cfg, contents, 1, "1x1_yellow")[0] == V.NOT_SEATED
    contents[1] = ("1x1", "yellow", 0.003)
    assert _verdict(cfg, contents, 1, "1x1_yellow")[0] == V.OK
    contents[0] = ("2x2", "red", 0.008)
    assert _verdict(cfg, contents, 0, "2x2_red")[0] == V.NOT_SEATED


def test_vt6_q1_wrong_color(cfg):
    """VT-6 (Q1): 크기와 높이는 맞고 색만 다르면 VERDICT_WRONG_COLOR 다."""
    verdict, detected, _ = _verdict(cfg, BASIC_FULL, 1, "1x1_purple")
    assert (verdict, detected) == (V.WRONG_COLOR, "1x1_yellow")
    verdict, detected, _ = _verdict(cfg, BASIC_FULL, 0, "2x2_blue")
    assert (verdict, detected) == (V.WRONG_COLOR, "2x2_red")


def test_vt6_order_size_before_seat_before_color(cfg):
    """VT-6: 여러 문제가 겹치면 표의 순서대로 먼저 맞는 판정이 나온다 (크기 → 높이 → 색)."""
    contents = dict(BASIC_FULL)
    contents[3] = ("1x1", "yellow", 0.008)  # 1x2 구멍에 덜 끼운 다른 색 1x1
    assert _verdict(cfg, contents, 3, "1x2_purple")[0] == V.WRONG_SIZE
    contents[1] = ("1x1", "orange", 0.008)  # 덜 끼운 다른 색
    assert _verdict(cfg, contents, 1, "1x1_yellow")[0] == V.NOT_SEATED


def test_vt6_unknown_color_is_not_ok(cfg):
    """VT-6: 색을 모르는 블록은 합격으로 두지 않고 WRONG_COLOR 로 본다 (제안)."""
    contents = dict(BASIC_FULL)
    contents[1] = ("1x1", "gray", 0.0)
    verdict, detected, _ = _verdict(cfg, contents, 1, "1x1_yellow")
    assert (verdict, detected) == (V.WRONG_COLOR, "")


def test_no_depth_in_hole_is_empty(cfg):
    """구멍 영역에 잰 점이 없으면 VERDICT_EMPTY 로 본다 (제안)."""
    hole = cfg.boxes["BASIC"].holes[1]
    meas = inspector.HoleMeasurement(has_points=False)
    assert inspector.judge_hole(meas, hole, cfg.products["1x1_yellow"], cfg) == (V.EMPTY, "")
    assert not inspector.hole_occupied(meas, hole, cfg.vision)


# ---------------- LocateBox 의 occupied (D08 5.4의 3) ----------------
def test_occupied_flags(cfg):
    """구멍 바닥보다 10 mm 넘게 높은 점이 있는 구멍만 occupied 다 (T6)."""
    contents = {0: ("2x2", "red", 0.0), 4: ("1x1", "purple", 0.0)}
    points_box, hsv, box = _box_scene(cfg, contents)
    occupied = [
        inspector.hole_occupied(
            inspector.measure_hole(points_box, hsv, hole, cfg.vision), hole, cfg.vision
        )
        for hole in box.holes
    ]
    assert occupied == [i in contents for i in range(9)]


# ---------------- 상자 움직임 (D08 5.5) ----------------
def test_box_moved_thresholds(cfg):
    """상자 마커가 3 mm 또는 2도 넘게 움직였으면 True 다 (204 BOX_PROBLEM, Q6)."""
    v = cfg.vision

    def moved(dx_mm, dyaw_deg):
        delta = geometry.make_transform(
            geometry.rot_z(math.radians(dyaw_deg)), np.array([dx_mm / 1000, 0.0, 0.0])
        )
        return inspector.box_moved(T_BASE_BOX, T_BASE_BOX @ delta, v)

    assert not moved(0.0, 0.0)
    assert not moved(2.5, 1.5)
    assert moved(3.5, 0.0)
    assert moved(0.0, 2.5)


# ---------------- 남는 블록 (D08 5.5, Q5) ----------------
def test_vt6_q5_extra_block_on_plate(cfg):
    """VT-6 (Q5): 구멍 밖 윗판에 놓인 블록을 찾고, 둘레가 비어 있으면 집을 수 있다고 본다."""
    extra = [_on_box((-0.0825, 0.010), (UNIT, UNIT), UNIT, "yellow")]
    points_box, hsv, box = _box_scene(cfg, BASIC_FULL, extra)
    found = inspector.find_extra_blocks(points_box, hsv, box, cfg.vision)
    assert len(found) == 1
    assert found[0].center[0] == pytest.approx(-0.0825, abs=0.003)
    assert found[0].center[1] == pytest.approx(0.010, abs=0.003)
    assert found[0].center[2] == pytest.approx(UNIT, abs=0.003)
    assert found[0].graspable


def test_vt6_q5_no_extra_on_clean_box(cfg):
    """VT-6 (Q5): 주문대로 채운 상자에는 남는 블록이 없다. 끼운 블록을 남는 블록으로 보지 않는다."""
    points_box, hsv, box = _box_scene(cfg, BASIC_FULL)
    assert inspector.find_extra_blocks(points_box, hsv, box, cfg.vision) == []


def test_vt6_q5_unseated_block_is_not_extra(cfg):
    """VT-6 (Q5): 구멍 위로 높이 솟은 블록은 남는 블록이 아니라 그 구멍의 NOT_SEATED 다."""
    contents = dict(BASIC_FULL)
    contents[1] = ("1x1", "yellow", 0.015)  # 윗면이 윗판 위 25 mm
    points_box, hsv, box = _box_scene(cfg, contents)
    assert inspector.find_extra_blocks(points_box, hsv, box, cfg.vision) == []
    meas = inspector.measure_hole(points_box, hsv, box.holes[1], cfg.vision)
    assert inspector.judge_hole(meas, box.holes[1], cfg.products["1x1_yellow"], cfg)[0] == (
        V.NOT_SEATED
    )
