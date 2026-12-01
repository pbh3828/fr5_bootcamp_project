"""
==============================================================================
test_validate_planner.py
주문 검사(PT-1)와 순서 계획(PT-2)의 단위 시험이다. ROS 없이 돌아간다.

[사용] cd src/kitting_task_manager && python3 -m pytest test/test_validate_planner.py -q
[근거] D10 10절 PT-1, PT-2 / D10 3.1, 4.1
==============================================================================
"""

import pytest

from kitting_task_manager.codes import ResultCode
from kitting_task_manager.order import HOLE_DONE, HOLE_SKIPPED
from kitting_task_manager.planner import (
    ng_tray_reach_point,
    order_text,
    plan_order,
    remaining_jobs,
    slot_reach_point,
)
from kitting_task_manager.validate import validate_order

#: D10 4.1 표의 PREMIUM 주문 예 (구멍 번호, 품목)
PREMIUM_ITEMS = [
    (0, "2x2_red"),
    (1, "2x2_green"),
    (2, "1x2_yellow"),
    (3, "1x2_purple"),
    (4, "1x2_orange"),
    (5, "1x2_purple"),
    (6, "1x1_yellow"),
    (7, "1x1_purple"),
    (8, "1x1_orange"),
]

#: BASIC 주문 예: 2x2 1 + 1x2 2 + 1x1 6 (boxes.yaml BASIC 구멍 표, 2x2 쪽부터)
BASIC_ITEMS = [
    (0, "2x2_blue"),
    (1, "1x2_yellow"),
    (2, "1x2_orange"),
    (3, "1x1_yellow"),
    (4, "1x1_purple"),
    (5, "1x1_orange"),
    (6, "1x1_yellow"),
    (7, "1x1_purple"),
    (8, "1x1_orange"),
]


def _check(cfg, items, *, idle=True, box_type="PREMIUM", counts=None):
    """validate_order 를 짧게 부르는 도우미. counts 를 안 주면 모두 '관찰 전'이다."""
    return validate_order(
        cell_is_idle=idle,
        box_type=box_type,
        items=items,
        cfg=cfg,
        last_counts=counts or {},
    )


# ---------------- PT-1 주문 검사 (D10 3.1) ----------------
def test_pt1_busy_when_not_idle(cfg):
    """PT-1 1번: 셀이 IDLE이 아니면 403 BUSY (FR-104)."""
    assert _check(cfg, PREMIUM_ITEMS, idle=False).code == ResultCode.BUSY


def test_pt1_unknown_box_type(cfg):
    """PT-1 2번: boxes.yaml에 없는 키트는 401."""
    assert _check(cfg, PREMIUM_ITEMS, box_type="DELUXE").code == ResultCode.INVALID_ORDER


def test_pt1_missing_hole(cfg):
    """PT-1 3번: 구멍이 하나 빠지거나 같은 번호가 두 번 나오면 401."""
    assert _check(cfg, PREMIUM_ITEMS[:-1]).code == ResultCode.INVALID_ORDER
    doubled = PREMIUM_ITEMS[:-1] + [(0, "2x2_red")]
    assert _check(cfg, doubled).code == ResultCode.INVALID_ORDER


def test_pt1_unknown_item(cfg):
    """PT-1 4번: products.yaml에 없는 품목은 401."""
    items = [(0, "2x2_pink")] + PREMIUM_ITEMS[1:]
    assert _check(cfg, items).code == ResultCode.INVALID_ORDER


def test_pt1_size_mismatch(cfg):
    """PT-1 5번: 구멍 크기와 품목 크기가 다르면 401이고 이유에 구멍 번호가 나온다 (FR-102)."""
    items = [(0, "1x1_yellow")] + PREMIUM_ITEMS[1:]  # 0번은 2x2 구멍
    result = _check(cfg, items)
    assert result.code == ResultCode.INVALID_ORDER
    assert "구멍 0" in result.reason


def test_pt1_stock_zero(cfg):
    """PT-1 6번: 마지막 관찰 개수가 0인 품목이 있으면 402. 관찰 전(None)은 통과."""
    assert _check(cfg, PREMIUM_ITEMS, counts={"2x2_red": 0}).code == (
        ResultCode.STOCK_ZERO_AT_ORDER
    )
    assert _check(cfg, PREMIUM_ITEMS, counts={"2x2_red": None}).code == ResultCode.OK


def test_pt1_accept_with_shortage_warning(cfg):
    """PT-1 7번: 0보다 크지만 모자라면 받고 경고를 낸다 (FR-103)."""
    result = _check(cfg, PREMIUM_ITEMS, counts={"1x2_purple": 1})  # 2개 필요
    assert result.code == ResultCode.OK
    assert len(result.warnings) == 1
    assert len(result.holes) == 9
    assert result.holes[3].slot_id == "S7"  # 1x2_purple 의 자리


# ---------------- PT-2 순서 계획 (D10 4.1) ----------------
def test_pt2_premium_order_small_to_large(cfg):
    """PT-2: PREMIUM 주문은 1x1(6~8) → 1x2(2~5) → 2x2(0~1) 순서이고 구멍 번호와 자리는 그대로다."""
    jobs = plan_order(_check(cfg, PREMIUM_ITEMS).holes)
    assert [j.hole_index for j in jobs] == [6, 7, 8, 2, 3, 4, 5, 0, 1]
    assert [j.rank for j in jobs] == list(range(9))
    assert [j.hole_size for j in jobs] == ["1x1"] * 3 + ["1x2"] * 4 + ["2x2"] * 2
    assert [j.slot_id for j in jobs] == ["S1", "S2", "S3", "S6", "S7", "S8", "S7", "S4", "S9"]
    assert order_text(jobs) == "순서: 구멍 6, 7, 8, 2, 3, 4, 5, 0, 1"


def test_pt2_basic_order_small_to_large(cfg):
    """PT-2: BASIC 주문도 1x1(3~8) → 1x2(1~2) → 2x2(0) 순서다."""
    result = _check(cfg, BASIC_ITEMS, box_type="BASIC")
    assert result.code == ResultCode.OK
    assert [j.hole_index for j in plan_order(result.holes)] == [3, 4, 5, 6, 7, 8, 1, 2, 0]


def test_pt2_order_ignores_input_order(cfg):
    """PT-2: 주문 목록의 순서가 섞여 있어도 같은 순서가 나온다."""
    shuffled = list(reversed(PREMIUM_ITEMS))
    jobs = plan_order(_check(cfg, shuffled).holes)
    assert [j.hole_index for j in jobs] == [6, 7, 8, 2, 3, 4, 5, 0, 1]


def test_pt2_remaining_keeps_rank(cfg):
    """PT-2: 끝난 구멍을 빼도 남은 구멍의 순서는 바뀌지 않는다 (D10 4.3)."""
    jobs = plan_order(_check(cfg, PREMIUM_ITEMS).holes)
    jobs[0].status = HOLE_DONE  # 구멍 6
    jobs[3].status = HOLE_SKIPPED  # 구멍 2
    assert [j.hole_index for j in remaining_jobs(jobs)] == [7, 8, 3, 4, 5, 0, 1]


# ---------------- 04 구멍 목표 계산 (D10 4.2의 1번) ----------------
def test_hole_position_from_jig_pose():
    """지그의 기준 자세와 구멍 표의 xy 로 base_link 구멍 위치를 계산한다."""
    import math

    import pytest

    from kitting_task_manager.planner import hole_position

    # 상자가 base_link 와 나란할 때: 원점에 구멍 xy 를 더한다. 높이는 가이드 벽 윗면
    assert hole_position((0.40, 0.10, 0.05), 0.0, (-0.095, 0.035), 0.010) == pytest.approx(
        (0.305, 0.135, 0.060)
    )
    # 상자가 90도 돌아 있을 때: 상자 x축이 base_link 의 +y 를 향한다
    assert hole_position((0.40, 0.10, 0.05), math.pi / 2, (0.076, 0.0)) == pytest.approx(
        (0.40, 0.176, 0.05)
    )


def test_slot_reach_point_is_top_of_a_block_at_slot_centre():
    """CheckReach 에 넘길 자리의 위치: 자리 중심에 놓인 블록의 윗면 (D10 4.2의 3번)."""
    assert slot_reach_point((0.30, 0.10), 0.02, 0.025) == pytest.approx((0.30, 0.10, 0.045))


@pytest.mark.parametrize(
    "center, floor",
    [((None, 0.10), 0.02), ((0.30, None), 0.02), ((0.30, 0.10), None)],
)
def test_slot_reach_point_is_none_until_the_slot_is_measured(center, floor):
    """cell.yaml 값이 하나라도 null 이면 그 자리는 목표에 넣지 않는다."""
    assert slot_reach_point(center, floor, 0.025) is None


def test_ng_tray_reach_point():
    """NG 트레이는 바닥 중심 한 점이다. 아직 재지 않았으면 넣지 않는다."""
    assert ng_tray_reach_point((0.5, -0.2), 0.01) == pytest.approx((0.5, -0.2, 0.01))
    assert ng_tray_reach_point((None, None), None) is None
