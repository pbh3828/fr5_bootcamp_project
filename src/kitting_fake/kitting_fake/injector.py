"""
==============================================================================
injector.py
오류 주입 규칙을 담은 순수 Python 모듈이다.

[하는 일]
  - 사례 번호(D02 7절의 K1, P1, T3, Q1 등) 하나를, 가짜 노드의 어느 호출(target)이
    어떤 결과 코드(code)와 부수 효과(effect)를 낼지로 바꾼다 (INJECTION_TABLE).
  - Injector는 target별 호출 횟수를 세다가, at_attempt번째 호출에서 딱 한 번 주입한다.
  - 사례를 쉼표로 이어 여러 개 줄 수 있다. 사례마다 @N 으로 주입 시점을 따로 정한다.
    예: "Q3,I1@10" = 06 검사에서 덜 끼움(Q3), 그리고 10번째 '끼운 직후 확인'에서 덜 끼움(I1)
[사용]
  injector = Injector("P5", at_attempt=1)
  hit = injector.check(TARGET_PICK)      # 첫 Pick에서 Injection, 그 뒤로는 None
  if hit is not None: 결과 코드를 hit.code로, 효과는 hit.effect대로 처리
[연결] 없음. 가짜 노드가 서비스·액션 콜백 안에서 check()를 부른다.
[근거] D06 9.3 (파라미터 하나로 사례를 골라 주입), D02 7절 (사례 표), D07 3절 (결과 코드)
[설계서와의 차이]
  - inject_at_attempt를 '대상 호출이 몇 번째로 불렸는지'로 센다 (제안).
    가짜 노드는 C의 시도 번호(TaskState.attempt)를 모르기 때문이다.
  - T1, T2는 그리퍼 간격으로는 구분되지 않아 가정으로 흉내 낸다 (assumed=True).
  - D02 7절에 번호가 없는 상황은 임시 이름으로 둔다 (TEMP_CASES, assumed=True, 제안):
    DROP_GRASP, DROP_LYING, DROP_LOST, EXTRA_LYING, Q4_ON_BOX, K3_PLACE, CAL,
    ESTOP_PICK_EMPTY, ESTOP_PICK_HELD, ESTOP_PLACE_DONE.
    번호가 정해지면 이름을 바꾼다.
  - 사례를 쉼표로 여러 개 주는 형식("Q3,I1@10")은 이 파일이 정했다 (제안).
==============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass

# ---------------- 주입 대상 (target) ----------------
# 가짜 노드가 check()에 넘기는 호출 이름이다. 서비스·액션 하나에 이름 하나를 쓴다.

#: fake_vision /vision/check_calibration (00 자가 점검)
TARGET_CHECK_CALIBRATION = "check_calibration"
#: fake_vision /vision/detect_block
TARGET_DETECT_BLOCK = "detect_block"
#: fake_vision /vision/locate_box, 지그 위 상자를 볼 때 (BOX_VIEW)
TARGET_LOCATE_BOX = "locate_box"
#: fake_vision /vision/locate_box, 상자 대기 자리를 볼 때 (BOX_STAGE_VIEW, K1·K2)
TARGET_LOCATE_STAGE = "locate_stage"
#: fake_vision /vision/inspect_box, 구멍 하나만 검사할 때 (끼운 직후 확인)
TARGET_INSPECT_BOX_SINGLE = "inspect_box_single"
#: fake_vision /vision/inspect_box, 여러 구멍을 검사할 때 (06 품질검사)
TARGET_INSPECT_BOX_FULL = "inspect_box_full"
#: fake_webcam /webcam/check_held_block
TARGET_CHECK_HELD_BLOCK = "check_held_block"
#: fake_motion /motion/go_pose
TARGET_GO_POSE = "go_pose"
#: fake_motion /motion/pick, 블록을 집을 때 (SOURCE_SLOT, SOURCE_HOLE, SOURCE_POSE)
TARGET_PICK = "pick"
#: fake_motion /motion/place, 블록을 놓을 때 (TARGET_HOLE, TARGET_NG_TRAY, TARGET_SHELF_SLOT)
TARGET_PLACE = "place"
#: fake_motion /motion/pick, 상자를 집을 때 (SOURCE_BOX). 블록 집기와 따로 센다 (K3)
TARGET_BOX_PICK = "box_pick"
#: fake_motion /motion/place, 상자를 지그에 놓을 때 (TARGET_JIG). 블록 놓기와 따로 센다
TARGET_BOX_PLACE = "box_place"
#: fake_motion /motion/get_grip_state. 블록을 들고 있을 때의 호출만 센다 (이송 중간, T3)
TARGET_GET_GRIP_STATE = "get_grip_state"

# ---------------- 부수 효과 (effect) ----------------
# 결과 코드만으로 모자랄 때, 가짜 노드가 응답이나 세계를 어떻게 바꿀지 알려 주는 이름이다.

#: K2: LocateBox 응답의 box_type 에 주문과 다른 종류를 채운다 (코드는 204)
EFFECT_BOX_TYPE_MISMATCH = "box_type_mismatch"
#: 응답에 '다른 품목'을 넣는다 (matches=false, detected_item)
EFFECT_MISMATCH = "mismatch"
#: 그리퍼가 빈손(EMPTY)이라고 답한다. 블록은 자리에 그대로 둔다
EFFECT_GRIP_EMPTY = "grip_empty"
#: 블록은 집었지만 폭이 이상(ABNORMAL)하다고 답한다
EFFECT_GRIP_ABNORMAL = "grip_abnormal"
#: 블록을 집지 못했는데 그리퍼 간격을 믿을 수 없다(UNKNOWN)고 답한다
EFFECT_PICK_NO_TAKE_UNVERIFIED = "pick_no_take_unverified"
#: 집은 뒤 자리에서 블록이 하나 더 사라진다 (재관찰 높이가 두 개만큼 줄어듦)
EFFECT_SLOT_LOSE_EXTRA = "slot_lose_extra"
#: 든 블록을 놓친다 (세계에서 held_item을 비움)
EFFECT_DROP_HELD = "drop_held"
#: 로봇 오류를 켠다 (RobotStatus.fault = true)
EFFECT_FAULT = "fault"
#: 화면 E-STOP을 누른 것처럼 잠근다 (RobotStatus.soft_estop = true)
EFFECT_SOFT_ESTOP = "soft_estop"
#: 블록을 잡은 뒤에 화면 E-STOP을 누른 것처럼 잠근다. 블록은 손에 그대로 있다
EFFECT_ESTOP_HOLDING = "estop_holding"
#: 블록을 놓은 뒤에 화면 E-STOP을 누른 것처럼 잠근다. 블록은 이미 목표에 놓여 있다
EFFECT_ESTOP_RELEASED = "estop_released"
#: 검사한 첫 구멍을 덜 끼운 상태로 만든다
EFFECT_HOLE_NOT_SEATED = "hole_not_seated"
#: 검사한 첫 구멍의 블록을 색이 다른 품목으로 바꾼다
EFFECT_HOLE_WRONG_COLOR = "hole_wrong_color"
#: 검사한 첫 구멍의 블록을 크기가 다른 품목으로 바꾼다
EFFECT_HOLE_WRONG_SIZE = "hole_wrong_size"
#: 검사한 첫 구멍을 비운다
EFFECT_HOLE_EMPTY = "hole_empty"
#: 포장 위에 남는 블록 하나를 둔다 (집을 수 있는 자세)
EFFECT_EXTRA_BLOCK = "extra_block"
#: 포장 위에 남는 블록 하나를 둔다 (누워서 집을 수 없는 자세)
EFFECT_EXTRA_BLOCK_LYING = "extra_block_lying"
#: 검사한 첫 구멍의 블록이 빠져 상자 위에 떨어져 있다 (집을 수 있는 자세)
EFFECT_HOLE_DROP_GRASPABLE = "hole_drop_graspable"
#: 검사한 첫 구멍의 블록이 빠져 상자 위에 떨어져 있다 (누워서 집을 수 없는 자세)
EFFECT_HOLE_DROP_LYING = "hole_drop_lying"


class InjectorError(ValueError):
    """모르는 사례 번호나 잘못된 주입 시점을 줬을 때 낸다."""


# @dataclass: 필드만 적으면 __init__ 등을 만들어 주는 문법. frozen=True면 값을 못 바꾼다.
@dataclass(frozen=True)
class Injection:
    """주입 한 건: 어느 호출이 어떤 코드와 효과를 낼지."""

    #: 사례 번호 (D02 7절)
    case_id: str
    #: 주입할 호출 이름 (TARGET_*)
    target: str
    #: 응답의 결과 코드 (D07 3절 ResultCode 숫자). 0이면 코드는 OK로 두고 effect만 적용
    code: int
    #: 부수 효과 이름 (EFFECT_*). 없으면 ""
    effect: str = ""
    #: C가 최종으로 기록하리라 기대하는 결과 코드 (주입 결과를 비교할 때 씀, D06 9.3)
    expect_code: int = 0
    #: 설명
    note: str = ""
    #: True면 설계서에 방법이 없어 이 파일이 가정한 흉내다 (확정 뒤 고친다)
    assumed: bool = False


# ---------------- 주입 표 ----------------
# 결과 코드는 숫자로 쓰고 이름을 줄 끝에 적는다 (kitting_interfaces/msg/ResultCode.msg).
# [!] 코드 숫자는 D07 3절과 같아야 한다. D07이 바뀌면 이 표도 같은 PR에서 고친다.

INJECTION_TABLE: dict[str, Injection] = {
    # ---- 상자 꺼내기 (K1~K3, 11/24 확정): 재시도 없이 204로 정지한다 ----
    "K1": Injection(
        "K1", TARGET_LOCATE_STAGE, 204, "", 204, "상자 대기 자리에 상자·마커 없음"
    ),  # BOX_PROBLEM. 응답의 box_type 은 비운다
    "K2": Injection(
        "K2",
        TARGET_LOCATE_STAGE,
        204,
        EFFECT_BOX_TYPE_MISMATCH,
        204,
        "마커와 2x2 구멍 수 불일치. 응답의 box_type 에 읽은 종류를 채운다",
    ),  # BOX_PROBLEM
    "K3": Injection(
        "K3",
        TARGET_BOX_PICK,
        103,  # EMPTY_GRASP. C가 204로 바꿔 정지한다 (D07 3절)
        EFFECT_GRIP_EMPTY,
        204,
        "상자를 집지 못함 (빈손). 상자는 대기 자리에 그대로 있다",
    ),
    # ---- 자리 관찰 (P1~P4): DetectBlock이 그 코드를 돌려준다 ----
    "P1": Injection("P1", TARGET_DETECT_BLOCK, 301, "", 301, "자리 비어 있음"),  # OUT_OF_STOCK
    "P2": Injection(
        "P2", TARGET_DETECT_BLOCK, 201, EFFECT_MISMATCH, 201, "자리에 다른 품목"
    ),  # SLOT_STOCK_MISMATCH
    "P3": Injection("P3", TARGET_DETECT_BLOCK, 101, "", 101, "블록 못 찾음"),  # BLOCK_NOT_FOUND
    "P4": Injection(
        "P4", TARGET_DETECT_BLOCK, 102, "", 102, "기울었거나 틈 없음"
    ),  # BLOCK_NOT_GRASPABLE
    # ---- 집기 (P5~P7): Pick이 그 코드를 돌려준다 ----
    "P5": Injection("P5", TARGET_PICK, 103, EFFECT_GRIP_EMPTY, 103, "빈손"),  # EMPTY_GRASP
    "P6": Injection(
        "P6", TARGET_PICK, 104, EFFECT_GRIP_ABNORMAL, 104, "폭 이상"
    ),  # GRASP_WIDTH_ABNORMAL
    "P7": Injection(
        "P7", TARGET_PICK, 202, EFFECT_FAULT, 202, "집기 중 보호 정지"
    ),  # PROTECTIVE_STOP
    # ---- 집은 직후 (T1, T2): C가 자리 재관찰 높이로 판단한다 (D10 5.2) ----
    "T1": Injection(
        "T1",
        TARGET_PICK,
        0,
        EFFECT_PICK_NO_TAKE_UNVERIFIED,
        105,  # DROPPED_BACK_IN_SLOT (C가 만듦)
        "들다가 자리에 놓침: Pick은 OK, 간격은 UNKNOWN, 자리 높이 그대로",
        assumed=True,
    ),
    "T2": Injection(
        "T2",
        TARGET_PICK,
        0,
        EFFECT_SLOT_LOSE_EXTRA,
        203,  # DROPPED_UNKNOWN (C가 만듦)
        "위치 모를 낙하: 집은 뒤 자리 높이가 두 개만큼 줄어듦",
        assumed=True,
    ),
    # ---- 이송 중간 (T3, T4) ----
    "T3": Injection(
        "T3",
        TARGET_GET_GRIP_STATE,
        0,
        EFFECT_DROP_HELD,
        203,  # DROPPED_UNKNOWN (C가 만듦)
        "이송 중 낙하: GetGripState가 EMPTY",
    ),
    "T4": Injection(
        "T4", TARGET_CHECK_HELD_BLOCK, 106, EFFECT_MISMATCH, 106, "든 블록이 주문과 다름"
    ),  # HELD_BLOCK_MISMATCH
    # ---- 구멍 위와 상자 (T5, T6) ----
    "T5": Injection(
        "T5", TARGET_PLACE, 203, EFFECT_DROP_HELD, 203, "구멍 위에서 간격 닫힘"
    ),  # DROPPED_UNKNOWN
    "T6": Injection("T6", TARGET_LOCATE_BOX, 204, "", 204, "상자 없음·어긋남"),  # BOX_PROBLEM
    # ---- 끼우기 (I1, I2) ----
    "I1": Injection(
        "I1",
        TARGET_INSPECT_BOX_SINGLE,
        0,
        EFFECT_HOLE_NOT_SEATED,
        107,  # INSERT_NOT_SEATED (C가 만듦)
        "끼운 직후 확인에서 덜 끼워짐",
    ),
    "I2": Injection(
        "I2", TARGET_PLACE, 202, EFFECT_FAULT, 202, "끼우기 중 보호 정지"
    ),  # PROTECTIVE_STOP
    # ---- 품질검사 (Q1~Q6): 06 InspectBox(전체)의 첫 구멍에 적용한다 ----
    "Q1": Injection(
        "Q1", TARGET_INSPECT_BOX_FULL, 0, EFFECT_HOLE_WRONG_COLOR, 108, "다른 색"
    ),  # WRONG_BLOCK_IN_HOLE (C가 만듦)
    "Q2": Injection(
        "Q2", TARGET_INSPECT_BOX_FULL, 0, EFFECT_HOLE_WRONG_SIZE, 108, "다른 크기"
    ),  # WRONG_BLOCK_IN_HOLE (C가 만듦)
    "Q3": Injection(
        "Q3", TARGET_INSPECT_BOX_FULL, 0, EFFECT_HOLE_NOT_SEATED, 107, "덜 끼워짐"
    ),  # INSERT_NOT_SEATED (C가 만듦)
    "Q4": Injection(
        "Q4",
        TARGET_INSPECT_BOX_FULL,
        0,
        EFFECT_HOLE_EMPTY,
        203,  # 로봇이 끼운 구멍이 비면 DROPPED_UNKNOWN (D10 5.2). MANUAL 구멍이면 109
        "빈 구멍",
    ),
    "Q5": Injection(
        "Q5",
        TARGET_INSPECT_BOX_FULL,
        0,
        EFFECT_EXTRA_BLOCK,
        0,  # C가 Pick(SOURCE_POSE)로 집어 NG 트레이에 놓고 다시 검사한다 (11/23 확정)
        "포장 위 남는 블록 (집을 수 있음). 못 집는 블록은 EXTRA_LYING",
    ),
    "Q6": Injection(
        "Q6", TARGET_INSPECT_BOX_FULL, 204, "", 204, "검사 중 상자 문제"
    ),  # BOX_PROBLEM
    # ---- 전체 (X1~X4) ----
    "X1": Injection(
        "X1",
        TARGET_DETECT_BLOCK,
        206,  # NODE_TIMEOUT
        "",
        206,
        "노드 무응답 흉내: 실제로 응답을 늦추지 않고 206을 바로 돌려줌",
        assumed=True,
    ),
    "X2": Injection("X2", TARGET_GO_POSE, 207, EFFECT_FAULT, 207, "로봇 오류"),  # ROBOT_FAULT
    "X3": Injection("X3", TARGET_GO_POSE, 208, "", 208, "이동 명령 실패"),  # MOTION_FAILED
    "X4": Injection(
        "X4",
        TARGET_GO_POSE,
        210,  # SOFT_ESTOP
        EFFECT_SOFT_ESTOP,
        210,
        "화면 E-STOP을 누른 것처럼 이동 중 잠김",
    ),
}

# ---- 임시 이름 사례: D02 7절에 번호가 없는 상황 (assumed=True, 제안) ----
#: 임시 이름 목록. D02에 번호가 생기면 그 번호로 바꾼다
TEMP_CASES: tuple[str, ...] = (
    "DROP_GRASP",
    "DROP_LYING",
    "DROP_LOST",
    "EXTRA_LYING",
    "Q4_ON_BOX",
    "K3_PLACE",
    "CAL",
    "ESTOP_PICK_EMPTY",
    "ESTOP_PICK_HELD",
    "ESTOP_PLACE_DONE",
)
INJECTION_TABLE.update(
    {
        "DROP_GRASP": Injection(
            "DROP_GRASP",
            TARGET_INSPECT_BOX_SINGLE,
            0,
            EFFECT_HOLE_DROP_GRASPABLE,
            109,  # HOLE_EMPTY (C가 만듦). C는 그 블록을 Pick(SOURCE_POSE)로 집어 다시 끼운다
            "끼운 직후 확인: 구멍이 비고 블록이 상자 위에 있음 (집을 수 있음, FR-310)",
            assumed=True,
        ),
        "DROP_LYING": Injection(
            "DROP_LYING",
            TARGET_INSPECT_BOX_SINGLE,
            0,
            EFFECT_HOLE_DROP_LYING,
            205,  # EXTRA_BLOCK_ON_BOX (C가 만듦)
            "끼운 직후 확인: 구멍이 비고 블록이 상자 위에 누워 있음 (집을 수 없음)",
            assumed=True,
        ),
        "DROP_LOST": Injection(
            "DROP_LOST",
            TARGET_INSPECT_BOX_SINGLE,
            0,
            EFFECT_HOLE_EMPTY,
            203,  # DROPPED_UNKNOWN (C가 만듦)
            "끼운 직후 확인: 구멍이 비고 블록을 찾지 못함",
            assumed=True,
        ),
        "EXTRA_LYING": Injection(
            "EXTRA_LYING",
            TARGET_INSPECT_BOX_FULL,
            0,
            EFFECT_EXTRA_BLOCK_LYING,
            205,  # EXTRA_BLOCK_ON_BOX (C가 만듦)
            "06 검사: 포장 위 남는 블록이 누워 있음 (집을 수 없음)",
            assumed=True,
        ),
        "Q4_ON_BOX": Injection(
            "Q4_ON_BOX",
            TARGET_INSPECT_BOX_FULL,
            0,
            EFFECT_HOLE_DROP_GRASPABLE,
            # HOLE_EMPTY (C가 만듦). C는 그 블록을 NG 트레이로 옮기고 구멍을 보관 자리의
            # 블록으로 다시 끼운 뒤 다시 검사한다 (11/25 팀과 정함). 블록이 없는 Q4는 203이다
            109,
            "06 검사: 로봇이 끼운 구멍이 비고 그 블록이 상자 위에 있음 (집을 수 있음)",
            assumed=True,
        ),
        "K3_PLACE": Injection(
            "K3_PLACE",
            TARGET_BOX_PLACE,
            203,  # DROPPED_UNKNOWN. C가 204(K3)로 바꿔 정지한다 (D07 3절)
            "",
            204,
            "상자를 지그에 놓지 못함. 상자는 손에 그대로 있다",
            assumed=True,
        ),
        "CAL": Injection(
            "CAL",
            TARGET_CHECK_CALIBRATION,
            211,  # CALIBRATION_ERROR
            "",
            211,
            "00 자가 점검: 보정 점검 실패 (SC-08)",
            assumed=True,
        ),
        # 집는 동작 중의 화면 E-STOP (X4). 사례 번호는 X4 그대로이고, 멈춘 때에 따라
        # 블록이 어디 있는지가 다르다. C는 Pick 의 결과만으로는 둘을 가르지 못한다
        "ESTOP_PICK_EMPTY": Injection(
            "ESTOP_PICK_EMPTY",
            TARGET_PICK,
            210,  # SOFT_ESTOP
            EFFECT_SOFT_ESTOP,
            210,
            "집는 중 화면 E-STOP, 블록을 잡기 전(descend): 블록은 자리에 그대로 있다",
            assumed=True,
        ),
        "ESTOP_PICK_HELD": Injection(
            "ESTOP_PICK_HELD",
            TARGET_PICK,
            210,  # SOFT_ESTOP
            EFFECT_ESTOP_HOLDING,
            210,
            "집는 중 화면 E-STOP, 블록을 잡은 뒤(lift): 블록은 손에 있다 (그리퍼는 열지 않는다)",
            assumed=True,
        ),
        "ESTOP_PLACE_DONE": Injection(
            "ESTOP_PLACE_DONE",
            TARGET_PLACE,
            210,  # SOFT_ESTOP
            EFFECT_ESTOP_RELEASED,
            210,
            "놓는 중 화면 E-STOP, 블록을 놓은 뒤(retreat): 블록은 이미 목표에 놓여 있다",
            assumed=True,
        ),
    }
)

#: 아직 표에 없는 사례. TODO(C): 방법이 정해지면 INJECTION_TABLE로 옮긴다.
#: (지금은 D02 7절의 25개 사례가 모두 표에 있어 비어 있다)
TODO_CASES: tuple[str, ...] = ()


def parse_cases(spec: str, default_at: int = 1) -> list[tuple[Injection, int]]:
    """주입 사례 문자열을 (주입 내용, 주입 시점) 목록으로 바꾼다.

    [인자] spec: "" | "P5" | "Q3,I1@10" 처럼 쉼표로 이은 사례 (대소문자 구분 없음).
                 사례 뒤 @N 은 그 사례만의 주입 시점이다
           default_at: @N 이 없는 사례의 주입 시점 (1부터)
    [반환] 적힌 순서의 목록. spec 이 비었으면 빈 목록
    [예외] InjectorError: 표에 없는 사례, 숫자가 아니거나 1보다 작은 시점
    """
    cases: list[tuple[Injection, int]] = []
    for token in spec.split(","):
        token = token.strip()
        if not token:
            continue
        # partition("@"): "I1@10" → ("I1", "@", "10"). @ 가 없으면 뒤 둘은 빈 문자열이다
        name, _, at_text = token.partition("@")
        key = name.strip().upper()
        if key not in INJECTION_TABLE:
            known = ", ".join(INJECTION_TABLE)
            raise InjectorError(f"모르는 주입 사례 {name!r}. 쓸 수 있는 값: {known}")
        try:
            at = int(at_text) if at_text.strip() else default_at
        except ValueError:
            raise InjectorError(f"주입 시점은 숫자여야 한다: {token!r}") from None
        if at < 1:
            raise InjectorError(f"inject_at_attempt는 1 이상이어야 한다: {at}")
        cases.append((INJECTION_TABLE[key], at))
    return cases


class Injector:
    """사례를 정해진 시점에 한 번씩 주입한다. 가짜 노드마다 하나씩 가진다."""

    def __init__(self, case_id: str = "", at_attempt: int = 1) -> None:
        """
        [인자] case_id: 사례 번호. ""이면 주입하지 않는다 (대소문자 구분 없음).
                        쉼표로 여러 개를 줄 수 있고, 사례 뒤 @N 으로 시점을 따로 정한다
               at_attempt: 대상 호출의 몇 번째에서 주입할지 (1부터, default: 1)
        [예외] InjectorError: 표에 없는 사례, at_attempt < 1
        """
        if at_attempt < 1:
            raise InjectorError(f"inject_at_attempt는 1 이상이어야 한다: {at_attempt}")
        #: 주입할 내용과 시점 (적힌 순서). 주입하지 않으면 빈 목록
        self._cases: list[tuple[Injection, int]] = parse_cases(case_id, at_attempt)
        #: 사례마다 이미 주입했나 (_cases 와 같은 순서). 사례 하나는 한 번만 주입한다
        self._done: list[bool] = [False] * len(self._cases)
        #: target → 지금까지 불린 횟수
        self._calls: dict[str, int] = {}

    # @property: 함수를 변수처럼 읽게 해 주는 문법 (injector.active)
    @property
    def active(self) -> bool:
        """아직 주입하지 않은 사례가 남아 있으면 True."""
        return not all(self._done)

    @property
    def fired(self) -> bool:
        """사례가 있고 모두 주입했으면 True."""
        return bool(self._cases) and all(self._done)

    @property
    def injection(self) -> Injection | None:
        """고른 주입 내용 (여럿이면 첫 번째). 사례를 주지 않았으면 None."""
        return self._cases[0][0] if self._cases else None

    @property
    def injections(self) -> tuple[Injection, ...]:
        """고른 주입 내용 전부 (적힌 순서)."""
        return tuple(injection for injection, _ in self._cases)

    def check(self, target: str) -> Injection | None:
        """호출 하나를 세고, 지금이 주입할 때면 Injection을 돌려준다.

        [호출] 가짜 노드의 서비스·액션 콜백이 응답을 만들기 전에 한 번
        [인자] target: 지금 불린 호출 이름 (TARGET_*)
        [반환] 주입할 때면 Injection, 아니면 None. 같은 호출에 두 사례가 겹치면 먼저 적힌 것
        [주의] 부를 때마다 횟수가 늘어난다. 콜백 한 번에 한 번만 부른다.
        """
        count = self._calls.get(target, 0) + 1
        self._calls[target] = count
        for index, (injection, at) in enumerate(self._cases):
            if self._done[index] or injection.target != target or count != at:
                continue
            self._done[index] = True
            return injection
        return None
