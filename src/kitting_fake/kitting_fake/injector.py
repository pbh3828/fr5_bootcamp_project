"""
==============================================================================
injector.py
오류 주입 규칙을 담은 순수 Python 모듈이다.

[하는 일]
  - 사례 번호(D02 7절의 P1, T3, Q1 등) 하나를, 가짜 노드의 어느 호출(target)이
    어떤 결과 코드(code)와 부수 효과(effect)를 낼지로 바꾼다 (INJECTION_TABLE).
  - Injector는 target별 호출 횟수를 세다가, at_attempt번째 호출에서 딱 한 번 주입한다.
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
==============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass

# ---------------- 주입 대상 (target) ----------------
# 가짜 노드가 check()에 넘기는 호출 이름이다. 서비스·액션 하나에 이름 하나를 쓴다.

#: fake_vision /vision/detect_block
TARGET_DETECT_BLOCK = "detect_block"
#: fake_vision /vision/locate_box
TARGET_LOCATE_BOX = "locate_box"
#: fake_vision /vision/inspect_box, 구멍 하나만 검사할 때 (끼운 직후 확인)
TARGET_INSPECT_BOX_SINGLE = "inspect_box_single"
#: fake_vision /vision/inspect_box, 여러 구멍을 검사할 때 (06 품질검사)
TARGET_INSPECT_BOX_FULL = "inspect_box_full"
#: fake_webcam /webcam/check_held_block
TARGET_CHECK_HELD_BLOCK = "check_held_block"
#: fake_motion /motion/go_pose
TARGET_GO_POSE = "go_pose"
#: fake_motion /motion/pick
TARGET_PICK = "pick"
#: fake_motion /motion/place
TARGET_PLACE = "place"
#: fake_motion /motion/get_grip_state. 블록을 들고 있을 때의 호출만 센다 (이송 중간, T3)
TARGET_GET_GRIP_STATE = "get_grip_state"

# ---------------- 부수 효과 (effect) ----------------
# 결과 코드만으로 모자랄 때, 가짜 노드가 응답이나 세계를 어떻게 바꿀지 알려 주는 이름이다.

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
#: 검사한 첫 구멍을 덜 끼운 상태로 만든다
EFFECT_HOLE_NOT_SEATED = "hole_not_seated"
#: 검사한 첫 구멍의 블록을 색이 다른 품목으로 바꾼다
EFFECT_HOLE_WRONG_COLOR = "hole_wrong_color"
#: 검사한 첫 구멍의 블록을 크기가 다른 품목으로 바꾼다
EFFECT_HOLE_WRONG_SIZE = "hole_wrong_size"
#: 검사한 첫 구멍을 비운다
EFFECT_HOLE_EMPTY = "hole_empty"
#: 포장 위에 남는 블록 하나를 응답에 넣는다
EFFECT_EXTRA_BLOCK = "extra_block"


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
        0,  # 집을 수 있는 블록이면 C가 NG 트레이로 옮기고 계속한다. 못 집으면 205
        "포장 위 남는 블록 (집을 수 있음). 집는 방법은 미정 (D10 11절 3번)",
        assumed=True,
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

#: 아직 표에 없는 사례. TODO(C): 방법이 정해지면 INJECTION_TABLE로 옮긴다.
#: (지금은 D02 7절의 25개 사례가 모두 표에 있어 비어 있다)
TODO_CASES: tuple[str, ...] = ()


class Injector:
    """사례 하나를 정해진 시점에 한 번 주입한다. 가짜 노드마다 하나씩 가진다."""

    def __init__(self, case_id: str = "", at_attempt: int = 1) -> None:
        """
        [인자] case_id: 사례 번호. ""이면 주입하지 않는다 (대소문자 구분 없음)
               at_attempt: 대상 호출의 몇 번째에서 주입할지 (1부터, default: 1)
        [예외] InjectorError: 표에 없는 사례, at_attempt < 1
        """
        key = case_id.strip().upper()
        if key and key not in INJECTION_TABLE:
            known = ", ".join(INJECTION_TABLE)
            raise InjectorError(f"모르는 주입 사례 {case_id!r}. 쓸 수 있는 값: {known}")
        if at_attempt < 1:
            raise InjectorError(f"inject_at_attempt는 1 이상이어야 한다: {at_attempt}")
        #: 주입할 내용. 주입하지 않으면 None
        self._injection: Injection | None = INJECTION_TABLE.get(key)
        #: 대상 호출의 몇 번째에서 주입할지
        self._at_attempt = at_attempt
        #: target → 지금까지 불린 횟수
        self._calls: dict[str, int] = {}
        #: 이미 주입했나 (한 번만 주입한다)
        self._fired = False

    # @property: 함수를 변수처럼 읽게 해 주는 문법 (injector.active)
    @property
    def active(self) -> bool:
        """주입할 사례가 있고 아직 주입하지 않았으면 True."""
        return self._injection is not None and not self._fired

    @property
    def fired(self) -> bool:
        """이미 주입했으면 True."""
        return self._fired

    @property
    def injection(self) -> Injection | None:
        """고른 주입 내용. 사례를 주지 않았으면 None."""
        return self._injection

    def check(self, target: str) -> Injection | None:
        """호출 하나를 세고, 지금이 주입할 때면 Injection을 돌려준다.

        [호출] 가짜 노드의 서비스·액션 콜백이 응답을 만들기 전에 한 번
        [인자] target: 지금 불린 호출 이름 (TARGET_*)
        [반환] 주입할 때면 Injection, 아니면 None
        [주의] 부를 때마다 횟수가 늘어난다. 콜백 한 번에 한 번만 부른다.
        """
        count = self._calls.get(target, 0) + 1
        self._calls[target] = count
        if self._injection is None or self._fired:
            return None
        if self._injection.target != target or count != self._at_attempt:
            return None
        self._fired = True
        return self._injection
