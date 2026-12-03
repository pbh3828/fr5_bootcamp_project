"""
==============================================================================
codes.py
kitting_interfaces(D07)의 상수를 순수 Python으로 옮겨 둔 거울 파일이다.

validate.py, policy.py, inventory.py 같은 판단 모듈은 rclpy 없이 pytest로
시험해야 한다(CONVENTIONS 3절, D10 10절 PT-1~PT-6). 그런데 결과 코드와 상태
번호는 빌드된 kitting_interfaces 안에만 있어서, 같은 숫자를 여기에 한 번 더
적어 두고 판단 모듈은 이 파일만 import 한다.

[!] 여기 숫자를 직접 고치지 않는다. 순서는 항상
    1) D07 수정 → 2) kitting_interfaces의 msg/srv/action 수정 → 3) 이 파일 수정.
    test/test_codes_sync.py가 실제 메시지 상수와 같은지 확인한다(ROS 환경에서만 실행).
[근거] D07 3절(결과 코드), 5절(메시지 상수), 6.4(관리자 버튼), 7절(액션 상수)
[설계서와의 차이] D10 2.2 모듈 표에 없는 파일이다. 순수 모듈이 ROS 없이
    시험되도록 더했다(제안). 팀이 받아들이면 D10 2.2에 한 줄 더한다.
==============================================================================
"""

# IntEnum: 이름 붙은 정수 묶음. ResultCode.OK == 0 처럼 숫자와 바로 비교할 수 있다.
from enum import IntEnum


# ---------------- 결과 코드 (D07 3절, msg/ResultCode.msg) ----------------
class ResultCode(IntEnum):
    """모든 응답의 성공·실패 이유. 백의 자리가 처리 분류다 (11/18 확정)."""

    OK = 0

    # 1xx 재시도: 상태를 알고 있음. 구멍마다 최대 task.yaml attempts 번 시도
    BLOCK_NOT_FOUND = 101  # P3 인식 결과 없음, Depth 비어 있음
    BLOCK_NOT_GRASPABLE = 102  # P4 기울어짐, 틈 없음
    EMPTY_GRASP = 103  # P5 빈손
    GRASP_WIDTH_ABNORMAL = 104  # P6 폭 이상
    DROPPED_BACK_IN_SLOT = 105  # T1 들다가 자리에 놓침 (C가 판단)
    HELD_BLOCK_MISMATCH = 106  # T4 (웹캠) 든 블록이 주문과 다름
    INSERT_NOT_SEATED = 107  # I1, Q3 덜 끼워짐
    WRONG_BLOCK_IN_HOLE = 108  # Q1, Q2 구멍에 다른 색·크기 (C가 판단)
    HOLE_EMPTY = 109  # Q4 빈 구멍, 빈 이유를 아는 경우만 (C가 판단)

    # 2xx 즉시 정지: 물건이나 로봇 상태를 모름. 관리자 버튼 대기
    SLOT_STOCK_MISMATCH = 201  # P2 자리에 다른 품목
    PROTECTIVE_STOP = 202  # P7, I2 충돌 감지 보호 정지
    DROPPED_UNKNOWN = 203  # T2, T3, T5 위치 모를 낙하
    BOX_PROBLEM = 204  # T6, Q6 상자 없음·어긋남·종류 틀림
    EXTRA_BLOCK_ON_BOX = 205  # Q5 포장 위 남는 블록
    NODE_TIMEOUT = 206  # X1 노드 무응답, 통신 오류
    ROBOT_FAULT = 207  # X2 비상정지, 로봇 오류
    MOTION_FAILED = 208  # X3 이동 실패, 도달 불가
    CANCELED = 209  # 액션 취소
    SOFT_ESTOP = 210  # X4 화면 E-STOP (11/19 확정)
    CALIBRATION_ERROR = 211  # 00 자가 점검: 기준 마커 없음, Hand-Eye 오차 초과 (11/23 확정)

    # 3xx 보충 대기: 시도 횟수에 넣지 않음
    OUT_OF_STOCK = 301  # P1 자리 비어 있음

    # 4xx 요청 거부: 서비스 응답에만 씀. 로봇은 움직이지 않음
    INVALID_ORDER = 401
    STOCK_ZERO_AT_ORDER = 402
    BUSY = 403
    NOT_ALLOWED_NOW = 404


def code_group(code: int) -> int:
    """결과 코드의 백의 자리(처리 분류)를 돌려준다.

    [반환] 0 성공, 1 재시도, 2 즉시 정지, 3 보충 대기, 4 요청 거부
    [근거] D07 3절, D06 5절
    """
    return int(code) // 100


# ---------------- 셀 상태 (D07 5.2, msg/TaskState.msg) ----------------
class TaskStateValue(IntEnum):
    """/task/state 의 state 값. 화면(D)은 이 값만 보고 상태를 그린다."""

    IDLE = 0
    RUNNING = 1
    WAITING_OPERATOR = 2  # 즉시 정지, 버튼 대기
    WAITING_RESTOCK = 3  # 보충 대기
    SCANNING_INVENTORY = 4
    DONE = 5  # 보고서 발행 뒤 자동으로 IDLE
    ABORTED = 6  # 보고서 발행 뒤 자동으로 IDLE


# ---------------- 구멍 상태 (D07 5.2, msg/TaskState.msg 의 HOLE_*) ----------------
class HoleStatus(IntEnum):
    """/task/state 의 hole_status 값. 구멍마다 하나다 (11/23 확정).

    C 안에서는 HoleJob.status 에 이 값을 그대로 쓴다. 화면(D)은 이 값으로 상자 그림을 칠한다.
    [순서] PENDING → ACTIVE → DONE | SKIPPED | MANUAL | FAILED
    """

    PENDING = 0  # 아직 시작하지 않음
    ACTIVE = 1  # 지금 작업 중 (재시도, 정지, 보충 대기 중에도 그대로다)
    DONE = 2  # 로봇이 끼우고 확인까지 끝냄
    SKIPPED = 3  # '다음으로 건너뛰기'(NEXT)로 비워 둠
    MANUAL = 4  # '확인 후 계속'(MANUAL_DONE)으로 관리자가 손으로 끼움
    FAILED = 5  # 주문 중단 등으로 끝내지 못함


# ---------------- 이벤트 등급 (D07 5.2, msg/TaskEvent.msg) ----------------
class EventLevel(IntEnum):
    """/task/event 의 level 값 (FR-604)."""

    INFO = 0
    WARN = 1  # 노랑
    CRITICAL = 2  # 빨강 + 팝업
    HALT = 3  # 정지, 버튼 창


# ---------------- 재고 수준 (D07 5.1, msg/SlotStock.msg) ----------------
class StockLevel(IntEnum):
    """SlotStock.level 값. 계산 규칙은 inventory.py (D10 7.2)."""

    OK = 0
    WARN = 1  # warn_at 이하
    CRITICAL = 2  # critical_at 이하
    EMPTY = 3  # 0개
    UNKNOWN = 4  # 관찰 전, 측정 실패, 다른 품목


#: SlotStock.source 값 (D07 5.1, D10 7.3). 문자열이지만 비교가 아니라 기록용이다.
SOURCE_SCAN = "scan"  # 재고파악 모드에서 잰 값
SOURCE_PICK = "pick"  # 집으러 가며 관찰한 값
SOURCE_PICK_MINUS_ONE = "pick_minus_one"  # 집은 뒤 이전 개수에서 1을 뺀 값


# ---------------- 구멍 검사 판정 (D07 5.1, msg/HoleInspection.msg) ----------------
class Verdict(IntEnum):
    """HoleInspection.verdict 값. A가 정하고 C가 결과 코드로 바꾼다 (D10 5.2)."""

    OK = 0
    WRONG_COLOR = 1  # Q1
    WRONG_SIZE = 2  # Q2
    NOT_SEATED = 3  # Q3
    EMPTY = 4  # Q4
    SKIPPED = 5  # '다음으로 건너뛰기'로 건너뛴 구멍 (검사 제외)


# ---------------- 파지 상태 (D07 5.1, msg/GripState.msg) ----------------
class GripStateValue(IntEnum):
    """GripState.state 값. B가 그리퍼 간격으로 정한다 (D09 6.2)."""

    HOLDING = 0  # 약 25 mm ± 허용치
    EMPTY = 1  # 끝까지 닫힘
    ABNORMAL = 2  # 예상 폭 밖
    UNKNOWN = 3  # 간격 값을 믿을 수 없음 (gripper.yaml verified = false)


# ---------------- 액션 피드백의 단계 (D07 7절) ----------------
# B는 Pick·Place 를 실행하는 동안 지금 단계를 피드백의 stage 로 알려 준다.
#   Pick : "approach", "descend", "close", "lift"
#   Place: "transit", "above_target", "descend", "release", "retreat"
# C는 액션이 도중에 끝났을 때 마지막으로 받은 단계로 블록이 손에 있는지 가린다
# (policy.holding_by_progress). 아래 묶음에 없는 단계(close, release)와 모르는 이름은
# '알 수 없음'으로 다룬다.
#: 블록을 집는 액션 (Pick 의 SOURCE_SLOT, SOURCE_HOLE, SOURCE_POSE). 상자 집기는 넣지 않는다
ACTION_PICK = "pick"
#: 블록을 놓는 액션 (Place 의 TARGET_HOLE, TARGET_NG_TRAY, TARGET_SHELF_SLOT)
ACTION_PLACE = "place"
#: Pick: 그리퍼를 닫기 전의 단계. 여기서 멈췄으면 블록은 손에 없다
PICK_STAGES_BEFORE_GRASP = ("approach", "descend")
#: Pick: 그리퍼를 닫은 뒤의 단계. 여기서 멈췄으면 블록이 손에 있다고 본다
PICK_STAGES_AFTER_GRASP = ("lift",)
#: Place: 그리퍼를 연 뒤의 단계. 여기서 멈췄으면 블록은 이미 목표에 놓였다
PLACE_STAGES_AFTER_RELEASE = ("retreat",)


# ---------------- 주문 결과 (D07 5.2, msg/OrderReport.msg) ----------------
class ReportResult(IntEnum):
    """OrderReport.result 값. 고르는 규칙은 report.py (D10 8.1)."""

    COMPLETE = 0
    PARTIAL = 1  # '다음으로 건너뛰기'로 건너뛴 구멍 있음
    ABORTED = 2
    FAILED = 3


# ---------------- 액션 상수 (D07 7절) ----------------
class PickSource(IntEnum):
    """Pick.action 의 source_type."""

    SLOT = 0  # 보관 자리에서 집기
    HOLE = 1  # 상자 구멍에서 다시 빼기 (I1, Q1~Q3 복구)
    POSE = 2  # 구멍·자리 밖의 블록을 top_pose 로 집기 (11/23 확정)
    # 상자 대기 자리의 빈 상자 집기 (05 처음, 11/24 확정, D07 8절 16번).
    # top_pose = LocateBox.box_pose, item_code = box_type
    BOX = 3


class PlaceTarget(IntEnum):
    """Place.action 의 target_type."""

    HOLE = 0
    NG_TRAY = 1
    SHELF_SLOT = 2  # 보관 자리로 되돌려 놓기 (P6)
    # 꺼낸 상자를 작업대 지그에 놓기 (05 처음, 11/24 확정, D07 8절 17번).
    # target_pose 는 비우고 B가 cell.yaml 의 box_jig 자세를 쓴다
    JIG = 3


# ---------------- 관리자 버튼 (D07 6.4, srv/OperatorCommand.srv) ----------------
#: 버튼 이름. OperatorPrompt.allowed 와 OperatorCommand.command 에 그대로 쓴다.
CMD_RETRY = "RETRY"  # 같은 품목을 한 번만 더 (시도 횟수 초기화 안 함)
CMD_NEXT = "NEXT"  # '다음으로 건너뛰기': 현재 품목 포기, 결과 PARTIAL
CMD_ABORT = "ABORT"  # 주문 중단
#: '확인 후 계속': 손으로 끼운 뒤 로봇이 그 구멍을 확인하고 이어 간다
CMD_MANUAL_DONE = "MANUAL_DONE"
CMD_RESTOCK_DONE = "RESTOCK_DONE"  # 보충 완료
CMD_RESET = "RESET"  # 화면 E-STOP 해제 (11/19 확정)

#: 화면이 버튼을 보여 주는 순서와 같다 (D11 6.1).
ALL_COMMANDS = (CMD_RETRY, CMD_NEXT, CMD_MANUAL_DONE, CMD_ABORT, CMD_RESTOCK_DONE, CMD_RESET)

# ---------------- 이름 붙은 자세 (D07 7절 GoPose, cell.yaml poses_deg) ----------------
#: C는 자세 값을 모르고 이름만 B에게 넘긴다. 값은 B가 cell.yaml에서 읽는다.
POSE_HOME = "HOME"
POSE_TRANSIT = "TRANSIT"
#: 상자 대기 자리를 내려다보는 자세 (11/24 확정, 이름은 제안. D07 8절 19번)
POSE_BOX_STAGE_VIEW = "BOX_STAGE_VIEW"
POSE_BOX_VIEW = "BOX_VIEW"
POSE_WEBCAM_CHECK = "WEBCAM_CHECK"
POSE_SHELF_VIEW_ALL = "SHELF_VIEW_ALL"
POSE_NG_TRAY_VIEW = "NG_TRAY_VIEW"
#: 특수 자세: 현재 위치에서 수직으로 안전 높이까지. 정지 뒤 첫 동작 (FR-507, D06 5.3)
POSE_SAFE_LIFT = "SAFE_LIFT"
#: GoPose 특수 이름: 그리퍼만 연다 (12-02 박봉현, 시연 모드 '다음으로 건너뛰기'. 문서 밖. kitting_motion 이 처리)
POSE_GRIP_OPEN = "GRIP_OPEN"


def slot_view_pose(slot_id: str) -> str:
    """자리 관찰 자세 이름을 만든다. 예: "S3" → "SLOT_VIEW_S3" (D07 7절)."""
    return f"SLOT_VIEW_{slot_id}"
