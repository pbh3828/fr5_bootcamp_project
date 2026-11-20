"""
==============================================================================
codes.py
kitting_interfaces(D07)의 상수 가운데 B가 쓰는 것을 순수 Python으로 옮긴 거울 파일이다.

motions.py, gripper.py, state_bridge.py, reach.py 는 rclpy 없이 pytest로 시험한다
(CONVENTIONS 3절, D09 10.1). 결과 코드와 상수는 빌드된 kitting_interfaces 안에만
있으므로 같은 숫자를 여기에 한 번 더 적고, 순수 모듈은 이 파일만 import 한다.

[!] 여기 숫자를 직접 고치지 않는다. 순서는 항상
    1) D07 수정 → 2) kitting_interfaces 의 msg·srv·action 수정 → 3) 이 파일 수정.
    test/test_codes_sync.py 가 실제 메시지 상수와 같은지 확인한다 (ROS 환경에서만).
[근거] D07 3절(결과 코드), 5.1(GripState), 7절(액션 상수와 stage), D09 7.2(사유 문자열)
[설계서와의 차이] D09 2.2 모듈 표에 없는 파일이다. 순수 모듈을 ROS 없이 시험하려고
    더했다 (제안. C의 kitting_task_manager/codes.py 와 같은 방식).
==============================================================================
"""

# IntEnum: 이름 붙은 정수 묶음. ResultCode.OK == 0 처럼 숫자와 바로 비교할 수 있다.
from enum import IntEnum


# ---------------- 결과 코드 (D07 3절, msg/ResultCode.msg) ----------------
class ResultCode(IntEnum):
    """모든 응답의 성공·실패 이유. 백의 자리가 처리 분류다 (11/18 확정)."""

    OK = 0

    # 1xx 재시도
    BLOCK_NOT_FOUND = 101  # P3 (A가 씀)
    BLOCK_NOT_GRASPABLE = 102  # P4 (A가 씀)
    EMPTY_GRASP = 103  # P5 빈손. Pick 결과 (D09 5.3)
    GRASP_WIDTH_ABNORMAL = 104  # P6 폭 이상. Pick 결과 (D09 5.3)
    DROPPED_BACK_IN_SLOT = 105  # T1 (C가 판단)
    HELD_BLOCK_MISMATCH = 106  # T4 (W가 씀)
    INSERT_NOT_SEATED = 107  # I1, Q3 (A가 씀)
    WRONG_BLOCK_IN_HOLE = 108  # Q1, Q2 (C가 판단)
    HOLE_EMPTY = 109  # Q4 (C가 판단)

    # 2xx 즉시 정지
    SLOT_STOCK_MISMATCH = 201  # P2 (A가 씀)
    PROTECTIVE_STOP = 202  # P7, I2 충돌 감지 보호 정지 (D09 8.3)
    DROPPED_UNKNOWN = 203  # T5 구멍 위에서 간격이 닫혀 있음 (D09 5.4)
    BOX_PROBLEM = 204  # T6, Q6 (A가 씀)
    EXTRA_BLOCK_ON_BOX = 205  # Q5 (A가 씀)
    NODE_TIMEOUT = 206  # S1 Command Server 무응답, 상태 끊김, 그리퍼 오류 (D09 8.3)
    ROBOT_FAULT = 207  # S2 비상정지, 로봇 오류 (D09 8.3)
    MOTION_FAILED = 208  # S3 명령 거부, 도착하지 않음, 도달 불가, 설정값 없음 (D09 8.3, 9절)
    CANCELED = 209  # 액션 취소. 정지 명령을 보낸 뒤 (D09 5.5)
    SOFT_ESTOP = 210  # S4 화면 E-STOP (D09 8.5, 11/19 확정)

    # 3xx 보충 대기
    OUT_OF_STOCK = 301  # P1 (A가 씀)

    # 4xx 요청 거부 (C가 씀)
    INVALID_ORDER = 401
    STOCK_ZERO_AT_ORDER = 402
    BUSY = 403
    NOT_ALLOWED_NOW = 404


# ---------------- 파지 상태 (D07 5.1, msg/GripState.msg) ----------------
class GripStateValue(IntEnum):
    """그리퍼 간격으로 본 파지 상태 (D09 6.2)."""

    HOLDING = 0  # expected_width ± width_tolerance 안
    EMPTY = 1  # empty_below 이하
    ABNORMAL = 2  # 그 외
    UNKNOWN = 3  # gripper.yaml verified 가 false


# ---------------- 액션 상수 (D07 7절) ----------------
class PickSource(IntEnum):
    """Pick.Goal.source_type (메시지 상수 이름은 SOURCE_ 로 시작한다)."""

    SLOT = 0  # 보관 자리에서 집기
    HOLE = 1  # 상자 구멍에서 다시 빼기 (I1, Q1~Q3 복구)


class PlaceTarget(IntEnum):
    """Place.Goal.target_type (메시지 상수 이름은 TARGET_ 로 시작한다)."""

    HOLE = 0  # 상자 구멍에 내려 넣기
    NG_TRAY = 1  # NG 트레이에 놓기
    SHELF_SLOT = 2  # 보관 자리로 되돌려 놓기 (P6)


#: GoPose 의 특수 자세 이름: 지금 위치에서 수직으로 안전 높이까지 (D07 7절, D09 5.2)
SAFE_LIFT = "SAFE_LIFT"

# ---------------- feedback stage 문자열 (D07 7절, 11/18 확정) ----------------
STAGE_MOVING = "moving"  # GoPose
STAGE_APPROACH = "approach"  # Pick
STAGE_DESCEND = "descend"  # Pick, Place
STAGE_CLOSE = "close"  # Pick
STAGE_LIFT = "lift"  # Pick
STAGE_TRANSIT = "transit"  # Place
STAGE_ABOVE_TARGET = "above_target"  # Place
STAGE_RELEASE = "release"  # Place
STAGE_RETREAT = "retreat"  # Place

# ---------------- CheckReach 사유 문자열 (D09 7.2, 8.4의 6번. 제안) ----------------
#: 통과
REASON_OK = ""
#: 로봇 상태가 state_timeout_s 넘게 들어오지 않아 현재 관절값을 모름
REASON_NO_STATE = "NO_STATE"
#: 접근 자세 또는 목표 자세의 IK 해가 없음
REASON_IK_FAIL = "IK_FAIL"
#: IK 해는 있지만 계획 장면과 충돌
REASON_COLLISION = "COLLISION"
#: 어느 관절이 한계에서 joint_limit_margin 안쪽
REASON_JOINT_LIMIT = "JOINT_LIMIT"
#: 직선 구간의 이웃 점 사이 관절 변화가 기준 초과
REASON_LINE_JUMP = "LINE_JUMP"
#: J6가 기준 각도 ± 범위 밖 (D09 4.4)
REASON_J6_RANGE = "J6_RANGE"
#: move_group 이 응답하지 않음 (D09 8.4의 6번)
REASON_NO_MOVEIT = "NO_MOVEIT"
#: 확인에 필요한 설정값이 null (D09 9절 규칙을 CheckReach에 적용. 이 파일의 제안)
REASON_NO_CONFIG = "NO_CONFIG"
#: 요청 형식이 틀림: targets 와 yaws 의 길이가 다름 (이 파일의 제안)
REASON_BAD_REQUEST = "BAD_REQUEST"
