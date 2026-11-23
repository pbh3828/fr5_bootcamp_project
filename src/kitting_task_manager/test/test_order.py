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
