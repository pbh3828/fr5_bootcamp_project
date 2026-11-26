"""
==============================================================================
test_cell_state.py
셀 상태 전이(PT-5)의 단위 시험이다. ROS 없이 돌아간다.

[사용] cd src/kitting_task_manager && python3 -m pytest test/test_cell_state.py -q
[근거] D10 10절 PT-5 / D06 3.2 전이 1~18
==============================================================================
"""

import pytest

from kitting_task_manager.cell_state import (
    BOOT,
    EXTRA_TRANSITIONS,
    TRANSITIONS,
    CellStateMachine,
    Event,
    InvalidTransition,
)
from kitting_task_manager.codes import TaskStateValue as S


def _machine_at(state, allow_extra=True):
    """원하는 상태에서 시작하는 상태 기계를 만든다 (시험에서만 내부 값을 직접 넣는다)."""
    machine = CellStateMachine(allow_extra=allow_extra)
    machine._state = int(state)
    return machine


def test_pt5_table_has_all_d06_transitions():
    """PT-5: 전이표가 D06 3.2의 18개 전이(15번·16번은 두 줄씩)를 담고 있다."""
    assert len(TRANSITIONS) == 20


def test_pt5_abort_while_waiting_restock_is_in_d06_table():
    """PT-5: 보충 대기 중 주문 중단(전이 18)은 제안 전이 없이도 받는다 (11/23 확정)."""
    machine = _machine_at(S.WAITING_RESTOCK, allow_extra=False)
    assert machine.go(Event.OP_ABORT) == S.ABORTED
    assert machine.go(Event.REPORT_PUBLISHED) == S.IDLE  # 전이 15: 보고서 뒤 대기로


# TRANSITIONS.items() 의 한 줄씩 시험을 만든다.
@pytest.mark.parametrize("key, next_state", list(TRANSITIONS.items()))
def test_pt5_each_transition(key, next_state):
    """PT-5: D06 3.2의 전이마다 다음 상태가 맞다."""
    state, event = key
    machine = _machine_at(state, allow_extra=False)
    assert machine.go(event) == next_state
    assert machine.state == next_state


def test_pt5_normal_order_path():
    """PT-5: 시작 → 자가 점검 → 재고파악 → 대기 → 주문 → 완료 → 대기 순서가 이어진다."""
    machine = CellStateMachine()
    assert machine.state == BOOT
    path = [
        (Event.STARTUP_READY, S.RUNNING),
        (Event.SELF_CHECK_PASSED, S.SCANNING_INVENTORY),
        (Event.SCAN_FINISHED, S.IDLE),
        (Event.ORDER_ACCEPTED, S.RUNNING),
        (Event.ORDER_FINISHED, S.DONE),
        (Event.REPORT_PUBLISHED, S.IDLE),
    ]
    for event, expected in path:
        assert machine.go(event) == expected
    assert machine.is_idle()


def test_pt5_rejects_transition_not_in_table():
    """PT-5: 표에 없는 전이는 예외로 막고 상태를 바꾸지 않는다 (D10 3.4)."""
    machine = _machine_at(S.RUNNING)
    # pytest.raises: 블록 안에서 그 예외가 나야 통과한다.
    with pytest.raises(InvalidTransition):
        machine.go(Event.ORDER_ACCEPTED)  # 작업 중에는 새 주문을 받지 않는다 (FR-104)
    assert machine.state == S.RUNNING
    assert not machine.can_go(Event.SCAN_REQUESTED)


def test_pt5_failed_abort_motion_can_halt_again():
    """PT-5: 주문 중단 뒤의 동작이 실패하면 ABORTED 에서 다시 정지하고, 주문 중단으로 되돌아온다."""
    machine = _machine_at(S.ABORTED)
    assert machine.go(Event.HALT) == S.WAITING_OPERATOR
    assert machine.go(Event.OP_ABORT) == S.ABORTED  # 전이 11로 그 동작을 다시 한다
    assert _machine_at(S.ABORTED).go(Event.SOFT_ESTOP) == S.WAITING_OPERATOR


def test_pt5_failed_home_return_after_done_can_halt_and_retry():
    """PT-5: 완료 뒤 HOME 복귀가 멈추면 DONE 에서 정지하고, 재시도는 DONE 으로 돌아간다 (제안)."""
    machine = _machine_at(S.DONE)
    assert machine.go(Event.HALT) == S.WAITING_OPERATOR
    assert machine.go(Event.FINISH_RETRY) == S.DONE  # RUNNING 으로 되돌리지 않는다
    assert machine.go(Event.REPORT_PUBLISHED) == S.IDLE  # 전이 15: HOME 에 닿았다
    assert _machine_at(S.DONE).go(Event.SOFT_ESTOP) == S.WAITING_OPERATOR


def test_pt5_halt_in_restock_wait_and_retry_back_to_it():
    """PT-5 (제안): 보충 대기 중 정지 → 버튼 창 → 재시도면 보충 대기로 돌아간다."""
    machine = _machine_at(S.WAITING_RESTOCK)
    assert machine.go(Event.HALT) == S.WAITING_OPERATOR  # HOME 이동 실패, 로봇 오류
    assert machine.go(Event.RESTOCK_RETRY) == S.WAITING_RESTOCK
    assert machine.go(Event.SOFT_ESTOP) == S.WAITING_OPERATOR  # 화면 E-STOP
    assert machine.go(Event.OP_RESET) == S.WAITING_OPERATOR  # 전이 17
    assert machine.go(Event.OP_ABORT) == S.ABORTED  # 전이 11


def test_pt5_extra_transitions_are_optional():
    """PT-5: 제안 전이(재고 스캔 중 정지 등)는 allow_extra=False 면 받지 않는다."""
    for (state, event), next_state in EXTRA_TRANSITIONS.items():
        assert _machine_at(state).go(event) == next_state
        with pytest.raises(InvalidTransition):
            _machine_at(state, allow_extra=False).go(event)
