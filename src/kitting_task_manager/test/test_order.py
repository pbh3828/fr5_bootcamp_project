"""
==============================================================================
test_order.py
주문 데이터(OrderContext, HoleJob)의 단위 시험이다. ROS 없이 돌아간다.

[사용] cd src/kitting_task_manager && python3 -m pytest test/test_order.py -q
[근거] D07 5.2 (TaskState.hole_status), D06 전이 11·18 (주문 중단)
==============================================================================
"""

from kitting_task_manager.codes import HoleStatus
from kitting_task_manager.order import (
    HOLE_ACTIVE,
    HOLE_DONE,
    HOLE_FAILED,
    HOLE_MANUAL,
    HOLE_PENDING,
    HOLE_SKIPPED,
    HoleJob,
    OrderContext,
)


def _order(statuses):
    """구멍 상태만 다른 주문을 만든다. 구멍 번호는 0부터 차례로 매긴다."""
    holes = [
        HoleJob(i, "1x1", "1x1_yellow", "S1", status=status) for i, status in enumerate(statuses)
    ]
    return OrderContext(order_id="ORD-0001", box_type="BASIC", holes=holes, started_at=0.0)


def test_hole_status_numbers_match_d07():
    """구멍 상태 숫자가 TaskState.msg 의 HOLE_* 와 같다 (0~5, 11/23 확정)."""
    assert [int(s) for s in HoleStatus] == [0, 1, 2, 3, 4, 5]
    statuses = (HOLE_PENDING, HOLE_ACTIVE, HOLE_DONE, HOLE_SKIPPED, HOLE_MANUAL, HOLE_FAILED)
    assert [int(s) for s in statuses] == [0, 1, 2, 3, 4, 5]


def test_hole_status_list_is_empty_before_plan_passes():
    """순서 계획(phase 4)을 통과하기 전에는 hole_status 가 빈 배열이다 (D07 5.2)."""
    order = _order([HOLE_PENDING] * 9)
    assert order.phase == 4 and not order.planned
    assert order.hole_status_list() == []
    order.phase = 5
    assert order.hole_status_list() == [0] * 9


def test_hole_status_list_follows_hole_index_order():
    """hole_status 의 순서는 hole_index 이고 길이는 구멍 수와 같다."""
    order = _order([HOLE_DONE, HOLE_ACTIVE, HOLE_SKIPPED, HOLE_MANUAL, HOLE_PENDING])
    order.phase = 5
    assert order.hole_status_list() == [2, 1, 3, 4, 0]
    # 목록의 순서가 섞여 있어도 hole_index 순서로 낸다
    order.holes.reverse()
    assert order.hole_status_list() == [2, 1, 3, 4, 0]
    # 주문 중단 뒤에는 끝내지 못한 구멍이 FAILED(5)로 나간다
    order.fail_unfinished()
    assert order.hole_status_list() == [2, 5, 3, 4, 5]


def test_abort_marks_unfinished_holes_failed():
    """주문 중단: DONE·SKIPPED·MANUAL 이 아닌 구멍만 FAILED 가 된다 (D06 전이 11·18)."""
    order = _order([HOLE_DONE, HOLE_SKIPPED, HOLE_MANUAL, HOLE_ACTIVE, HOLE_PENDING])
    assert order.fail_unfinished() == [3, 4]
    assert [j.status for j in order.holes] == [
        HOLE_DONE,
        HOLE_SKIPPED,
        HOLE_MANUAL,
        HOLE_FAILED,
        HOLE_FAILED,
    ]
    assert order.done_holes == 3
    # 두 번 불러도 더 바뀌지 않는다
    assert order.fail_unfinished() == []
