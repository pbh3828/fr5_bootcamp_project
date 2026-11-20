"""
==============================================================================
codes.py
kitting_interfaces(D07)의 상수 가운데 D가 쓰는 것을 순수 Python으로 옮긴 거울 파일이다.

기록(db.py, report_files.py)과 화면 서버(ws_messages.py, texts.py)는 rclpy 없이 pytest로
시험해야 한다 (CONVENTIONS 3절). 그런데 등급·상태 번호는 빌드된 kitting_interfaces
안에만 있어서, 같은 숫자를 여기에 한 번 더 적어 두고 순수 모듈은 이 파일만 import 한다.
SQLite에는 숫자 대신 이름(INFO, COMPLETE ...)을 넣으므로 이름으로 바꾸는 함수도 둔다.

[!] 여기 숫자를 직접 고치지 않는다. 순서는 항상
    1) D07 수정 → 2) kitting_interfaces의 msg/srv 수정 → 3) 이 파일 수정.
    test/test_codes_sync.py 가 실제 메시지 상수와 같은지 확인한다 (ROS 환경에서만 실행).
[사용] from kitting_dashboard.codes import EventLevel, level_name
[근거] D07 3절(결과 코드), 5.1·5.2(메시지 상수), 6.4(관리자 버튼), D10 8.3(표의 글자 값)
[설계서와의 차이] 없음. C의 kitting_task_manager/codes.py 와 같은 방식이다
    (패키지끼리 import 하지 않으려고 D가 쓰는 것만 따로 둔다).
==============================================================================
"""

from __future__ import annotations

# IntEnum: 이름 붙은 정수 묶음. EventLevel.WARN == 1 처럼 숫자와 바로 비교할 수 있다.
from enum import IntEnum


# ---------------- 결과 코드 (D07 3절, msg/ResultCode.msg) ----------------
class ResultCode(IntEnum):
    """D가 직접 다루는 결과 코드만 옮겼다. 나머지 숫자는 C가 준 값을 그대로 전한다."""

    OK = 0
    #: S1 노드 무응답. 서버가 5초 안에 응답을 못 받았을 때 브라우저에 돌려준다 (D11 9.2)
    NODE_TIMEOUT = 206
    INVALID_ORDER = 401
    STOCK_ZERO_AT_ORDER = 402
    BUSY = 403
    NOT_ALLOWED_NOW = 404


def code_group(code: int) -> int:
    """결과 코드의 백의 자리(처리 분류)를 돌려준다.

    [반환] 0 성공, 1 재시도, 2 즉시 정지, 3 보충 대기, 4 요청 거부 (D07 3절)
    """
    return int(code) // 100


# ---------------- 셀 상태 (D07 5.2, msg/TaskState.msg) ----------------
class TaskStateValue(IntEnum):
    """/task/state 의 state 값."""

    IDLE = 0
    RUNNING = 1
    WAITING_OPERATOR = 2
    WAITING_RESTOCK = 3
    SCANNING_INVENTORY = 4
    DONE = 5
    ABORTED = 6


# ---------------- 이벤트 등급 (D07 5.2, msg/TaskEvent.msg) ----------------
class EventLevel(IntEnum):
    """/task/event 의 level 값. events 표에는 이름으로 저장한다 (D10 8.3)."""

    INFO = 0
    WARN = 1
    CRITICAL = 2
    HALT = 3


# ---------------- 재고 수준 (D07 5.1, msg/SlotStock.msg 의 LEVEL_*) ----------------
class StockLevel(IntEnum):
    """SlotStock.level 값. 메시지 상수 이름은 LEVEL_OK 처럼 앞에 LEVEL_ 이 붙는다."""

    OK = 0
    WARN = 1
    CRITICAL = 2
    EMPTY = 3
    UNKNOWN = 4


# ---------------- 주문 결과 (D07 5.2, msg/OrderReport.msg) ----------------
class ReportResult(IntEnum):
    """OrderReport.result 값. orders 표에는 이름으로 저장한다 (D10 8.3)."""

    COMPLETE = 0
    PARTIAL = 1
    ABORTED = 2
    FAILED = 3


# ---------------- 관리자 버튼 (D07 6.4, srv/OperatorCommand.srv) ----------------
#: 버튼 창에 보이는 순서다 (D11 6.1 표의 순서, 11/18 확정 · RESET은 11/19 확정).
#: [!] 순서를 바꾸면 화면의 버튼 자리가 바뀐다.
ALL_COMMANDS: tuple[str, ...] = (
    "RETRY",
    "NEXT",
    "MANUAL_DONE",
    "ABORT",
    "RESTOCK_DONE",
    "RESET",
)

# ---------------- HoleTree 단계 이름 (D10 3.3, TaskState.step) ----------------
#: 영상을 저장하는 단계다 (D10 8.4). 끼운 직후 확인과 06 품질검사
STEP_POST_INSERT_CHECK = "post_insert_check"
STEP_INSPECT = "inspect"

#: AttemptRecord.stage 의 검사 값 (D07 5.2). order_holes.status 를 정할 때 본다
STAGE_INSPECT = "inspect"

# ---------------- order_holes.status 값 (D10 8.3) ----------------
HOLE_DONE = "DONE"
HOLE_SKIPPED = "SKIPPED"
HOLE_MANUAL = "MANUAL"
HOLE_FAILED = "FAILED"


def _name(enum_cls: type[IntEnum], value: int, unknown: str) -> str:
    """숫자를 enum 이름으로 바꾼다. 모르는 숫자면 unknown 을 돌려준다 (예외를 내지 않는다).

    [주의] 인터페이스가 먼저 바뀌어 모르는 값이 와도 기록을 잃지 않으려는 것이다.
    """
    try:
        return enum_cls(int(value)).name
    except ValueError:
        return unknown


def state_name(value: int) -> str:
    """TaskState.state 숫자 → "IDLE" ... 모르면 "UNKNOWN(값)"."""
    return _name(TaskStateValue, value, f"UNKNOWN({int(value)})")


def level_name(value: int) -> str:
    """TaskEvent.level 숫자 → "INFO" | "WARN" | "CRITICAL" | "HALT"."""
    return _name(EventLevel, value, f"UNKNOWN({int(value)})")


def stock_level_name(value: int) -> str:
    """SlotStock.level 숫자 → "OK" | "WARN" | "CRITICAL" | "EMPTY" | "UNKNOWN"."""
    return _name(StockLevel, value, "UNKNOWN")


def result_name(value: int) -> str:
    """OrderReport.result 숫자 → "COMPLETE" | "PARTIAL" | "ABORTED" | "FAILED"."""
    return _name(ReportResult, value, f"UNKNOWN({int(value)})")
