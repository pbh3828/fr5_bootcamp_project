"""
==============================================================================
cell_state.py
셀 운영 상태 하나와 전이 규칙을 가진 상태 기계다.

상태는 go(사건) 하나로만 바꾼다. D06 3.2 전이표에 없는 (상태, 사건) 조합이
오면 상태를 바꾸지 않고 InvalidTransition 예외를 낸다. 이렇게 하면 '어쩌다
엉뚱한 상태로 넘어가는' 버그가 조용히 지나가지 않는다.

[호출] node.py 가 CellStateMachine 하나를 갖고, 전이가 일어날 때마다
       /task/state 를 발행하고 info 로그를 남긴다 (CONVENTIONS 3절).
[근거] D06 3.1(상태), 3.2(전이 1~18), D10 3.4, 시험 PT-5
[설계서와의 차이]
    1) D06 전이 1의 '시작'을 BOOT 라는 내부 상태로 둔다. TaskState 에 없는 값이라
       /task/state 로는 발행하지 않는다.
    2) D06 표에 없는 전이를 EXTRA_TRANSITIONS 에 따로 둔다 (모두 제안):
       재고 스캔 중 정지(D10 6.1), 그 뒤 RETRY, 그 뒤 ABORT,
       주문 중단 동작(SAFE_LIFT, NG 트레이, HOME)이 실패했을 때 ABORTED 에서 다시 정지,
       주문 완료 뒤 HOME 복귀가 멈췄을 때 DONE 에서 정지와 그 뒤 RETRY 로 DONE 복귀,
       보충 대기 중 정지(HOME 이동 실패, 화면 E-STOP, 로봇 오류)와 그 뒤 RETRY 로 보충 대기 복귀.
==============================================================================
"""

from __future__ import annotations

# Enum: 이름 붙은 값 묶음. auto() 는 값을 자동으로 매긴다(값 자체는 쓰지 않는다).
from enum import Enum, auto

from kitting_task_manager.codes import TaskStateValue

#: D06 전이 1의 '시작' 상태. TaskState 에 없는 내부 값이라 발행하지 않는다.
BOOT = -1


class Event(Enum):
    """상태를 바꾸는 사건. 주석의 번호는 D06 3.2 전이 번호다."""

    STARTUP_READY = auto()  # 1  모든 노드가 뜨고 로봇 연결됨
    SELF_CHECK_PASSED = auto()  # 2  00 자가 점검 통과
    SELF_CHECK_FAILED = auto()  # 3  00 자가 점검 실패
    SCAN_FINISHED = auto()  # 4  재고 스캔 끝
    ORDER_ACCEPTED = auto()  # 5  SubmitOrder 수락
    SCAN_REQUESTED = auto()  # 6  RequestInventoryScan 수락
    HALT = auto()  # 7  2xx, 1xx 시도 소진, 로봇 연결 끊김
    OP_RETRY = auto()  # 8  관리자 '재시도'
    OP_NEXT = auto()  # 9  관리자 '다음으로 건너뛰기' (구멍을 비우고 다음으로, PARTIAL)
    OP_MANUAL_DONE = auto()  # 10 관리자 '확인 후 계속' (손으로 끼운 뒤 로봇이 확인)
    OP_ABORT = auto()  # 11, 18 관리자 '주문 중단' (정지 뒤, 보충 대기 중)
    OUT_OF_STOCK = auto()  # 12 3xx 자리가 빔
    OP_RESTOCK_DONE = auto()  # 13 관리자 '보충 완료'
    ORDER_FINISHED = auto()  # 14 모든 구멍 처리와 최종 검사 끝. 이 뒤에 보고서를 낸다
    REPORT_PUBLISHED = auto()  # 15 보고서 발행 뒤 로봇이 HOME 에 닿았을 때 (D10 3.4)
    SOFT_ESTOP = auto()  # 16 화면 E-STOP (RobotStatus.soft_estop = true)
    OP_RESET = auto()  # 17 관리자 '정지 해제'
    # --- 아래는 D06 표에 없는 제안 전이에만 쓰는 사건 (D10 6.1) ---
    SCAN_RETRY = auto()  # 재고 스캔·자가 점검 정지 뒤 '재시도'
    SCAN_ABORT = auto()  # 재고 스캔 정지 뒤 '주문 중단' (= IDLE로 돌아감)
    FINISH_RETRY = auto()  # 주문 완료 뒤 HOME 복귀가 멈춘 뒤 '재시도' (= DONE 으로 돌아감)
    RESTOCK_RETRY = auto()  # 보충 대기 중 정지 뒤 '재시도' (= 보충 대기로 돌아감)


S = TaskStateValue  # 아래 표를 짧게 쓰기 위한 별명

#: D06 3.2 전이 1~18. (지금 상태, 사건) → 다음 상태
TRANSITIONS: dict[tuple[int, Event], int] = {
    (BOOT, Event.STARTUP_READY): S.RUNNING,  # 1  (phase 0)
    (S.RUNNING, Event.SELF_CHECK_PASSED): S.SCANNING_INVENTORY,  # 2
    (S.RUNNING, Event.SELF_CHECK_FAILED): S.WAITING_OPERATOR,  # 3
    (S.SCANNING_INVENTORY, Event.SCAN_FINISHED): S.IDLE,  # 4
    (S.IDLE, Event.ORDER_ACCEPTED): S.RUNNING,  # 5  (phase 4부터)
    (S.IDLE, Event.SCAN_REQUESTED): S.SCANNING_INVENTORY,  # 6
    (S.RUNNING, Event.HALT): S.WAITING_OPERATOR,  # 7
    (S.WAITING_OPERATOR, Event.OP_RETRY): S.RUNNING,  # 8
    (S.WAITING_OPERATOR, Event.OP_NEXT): S.RUNNING,  # 9
    (S.WAITING_OPERATOR, Event.OP_MANUAL_DONE): S.RUNNING,  # 10
    (S.WAITING_OPERATOR, Event.OP_ABORT): S.ABORTED,  # 11
    (S.RUNNING, Event.OUT_OF_STOCK): S.WAITING_RESTOCK,  # 12
    (S.WAITING_RESTOCK, Event.OP_RESTOCK_DONE): S.RUNNING,  # 13
    (S.RUNNING, Event.ORDER_FINISHED): S.DONE,  # 14
    (S.DONE, Event.REPORT_PUBLISHED): S.IDLE,  # 15
    (S.ABORTED, Event.REPORT_PUBLISHED): S.IDLE,  # 15
    (S.RUNNING, Event.SOFT_ESTOP): S.WAITING_OPERATOR,  # 16
    (S.SCANNING_INVENTORY, Event.SOFT_ESTOP): S.WAITING_OPERATOR,  # 16 (스캔 중 적용은 제안)
    (S.WAITING_OPERATOR, Event.OP_RESET): S.WAITING_OPERATOR,  # 17
    # 18: 보충 대기 중 주문 중단. 재고를 끝내 채울 수 없을 때 주문을 끝낸다 (11/23 확정)
    (S.WAITING_RESTOCK, Event.OP_ABORT): S.ABORTED,
}

#: D06 표에 없는 전이 (모두 제안). 팀이 정하면 D06 3.2에 번호를 받아 위 표로 옮긴다.
EXTRA_TRANSITIONS: dict[tuple[int, Event], int] = {
    # 재고 스캔 중 정지는 전이 7과 같게 처리한다 (D10 6.1)
    (S.SCANNING_INVENTORY, Event.HALT): S.WAITING_OPERATOR,
    # 재고 스캔 정지 뒤 RETRY: 아직 보지 못한 자리만 다시 본다 (D10 6.3)
    (S.WAITING_OPERATOR, Event.SCAN_RETRY): S.SCANNING_INVENTORY,
    # 주문이 없는 상황의 ABORT는 IDLE로 돌아간다는 뜻이다 (D10 6.1)
    (S.WAITING_OPERATOR, Event.SCAN_ABORT): S.IDLE,
    # 주문 중단을 받은 뒤의 동작(SAFE_LIFT, NG 트레이, HOME)이 실패하거나 화면 E-STOP 으로
    # 멈췄을 때: 다시 버튼 창을 연다. 이 전이가 없으면 ABORTED 에서 창 없이 멈춘 채 남는다.
    # 창의 버튼은 주문 중단 하나이고, 누르면 전이 11로 그 동작을 다시 한다
    (S.ABORTED, Event.HALT): S.WAITING_OPERATOR,
    (S.ABORTED, Event.SOFT_ESTOP): S.WAITING_OPERATOR,
    # 주문을 완료하고 보고서를 낸 뒤의 HOME 복귀가 실패하거나 화면 E-STOP 으로 멈췄을 때:
    # 버튼 창을 연다. 이 전이가 없으면 DONE 에서 창 없이 멈춘 채 남고 IDLE 로 가지 못한다.
    # 창의 버튼은 재시도 하나다. 누르면 DONE 으로 돌아가 HOME 복귀를 다시 하고,
    # 닿으면 전이 15로 IDLE 이 된다. 주문은 이미 끝났으므로 RUNNING 으로 되돌리지 않는다
    (S.DONE, Event.HALT): S.WAITING_OPERATOR,
    (S.DONE, Event.SOFT_ESTOP): S.WAITING_OPERATOR,
    (S.WAITING_OPERATOR, Event.FINISH_RETRY): S.DONE,
    # 보충 대기 중에 HOME 이동이 실패하거나, 화면 E-STOP·로봇 오류·연결 끊김이 생겼을 때:
    # 버튼 창을 연다. D07 6.3은 화면 E-STOP 을 '어느 화면에서든 … C는 WAITING_OPERATOR 로'라고
    # 적었지만 D06 전이 16에는 WAITING_RESTOCK 이 없다. 이 전이가 없으면 화면에는 보충 창이
    # 떠 있는데 로봇은 HOME 이 아닌 곳에 멈춰 있게 된다.
    # 창의 버튼은 재시도와 주문 중단이다. 재시도는 보충 대기로 돌아가 HOME 으로 다시 물러난다
    (S.WAITING_RESTOCK, Event.HALT): S.WAITING_OPERATOR,
    (S.WAITING_RESTOCK, Event.SOFT_ESTOP): S.WAITING_OPERATOR,
    (S.WAITING_OPERATOR, Event.RESTOCK_RETRY): S.WAITING_RESTOCK,
}


class InvalidTransition(Exception):
    """전이표에 없는 (상태, 사건) 조합이 왔을 때 낸다. 상태는 바뀌지 않는다."""


def state_name(state: int) -> str:
    """상태 번호를 로그용 이름으로 바꾼다. 예: 1 → "RUNNING"."""
    return "BOOT" if state == BOOT else TaskStateValue(state).name


class CellStateMachine:
    """셀 상태 하나를 갖고 go()로만 바꾼다.

    [주의] 이 클래스는 로그를 남기거나 토픽을 발행하지 않는다. 그것은 node.py 의 일이다.
    """

    def __init__(self, allow_extra: bool = True) -> None:
        """
        [인자] allow_extra: 제안 전이(EXTRA_TRANSITIONS)를 받을지. 기본 True.
               False 로 두면 D06 표의 18개만 받는다 (시험 PT-5 에서 쓴다).
        """
        #: 지금 상태. BOOT 또는 TaskStateValue
        self._state: int = BOOT
        #: 받을 전이표. dict(a) 는 사본을 만들고, |= 는 다른 사전을 합친다.
        self._table = dict(TRANSITIONS)
        if allow_extra:
            self._table |= EXTRA_TRANSITIONS

    @property  # @property: 괄호 없이 machine.state 처럼 읽게 해 준다.
    def state(self) -> int:
        """지금 상태 (BOOT 또는 TaskStateValue 값)."""
        return self._state

    def can_go(self, event: Event) -> bool:
        """지금 상태에서 그 사건을 받을 수 있는지 알려 준다. 상태는 바꾸지 않는다."""
        return (self._state, event) in self._table

    def go(self, event: Event) -> int:
        """사건 하나로 상태를 바꾼다.

        [반환] 새 상태
        [예외] InvalidTransition — 표에 없는 조합. 상태는 그대로다.
               node.py 는 이 예외를 잡아 오류 이벤트를 남긴다 (D10 3.4).
        """
        key = (self._state, event)
        if key not in self._table:
            raise InvalidTransition(
                f"{state_name(self._state)} 상태에서는 {event.name} 을 받을 수 없습니다"
            )
        self._state = int(self._table[key])
        return self._state

    def is_idle(self) -> bool:
        """주문과 재고파악 요청을 받을 수 있는 상태인지 (아니면 403 BUSY, FR-104)."""
        return self._state == TaskStateValue.IDLE
