"""
==============================================================================
prompt.py
관리자 버튼 창(OperatorPrompt)을 만들고, 들어온 버튼 응답을 검사한다.

C가 멈추면 /task/prompt 로 버튼 창을 발행하고, 관리자의 버튼은
/operator/command 로 받는다. 이 파일은 '어떤 상황에 어떤 버튼을 보일지',
'창에 어떤 문장을 보일지', '지금 이 버튼을 받아도 되는지'를 정한다.
버튼을 받은 뒤의 로봇 동작은 트리가 한다.

[호출] node.py — 정지·보충 대기에 들어갈 때 build_text() 와 open(),
       /operator/command 콜백에서 check_command(), 버튼을 처리한 뒤 close()
[근거] D10 6절, D06 3.2, D07 5.2(OperatorPrompt)·6.4(OperatorCommand)·6.5(버튼 창),
       D11 6절, FR-502·503, NFR-10, 시험 PT-7
[설계서와의 차이] 창 문장(build_text)의 세 줄 틀은 D11 6.3을 따르지만, 원인 문장은
    ResultCode.msg 의 코드 설명을 옮긴 것이고 '할 일' 문장은 이 파일이 정했다 (제안).
    보고서를 낸 뒤 HOME 복귀가 실패했을 때의 창(SIT_FINISH_HALT)은 재시도 하나다 (제안.
    D06 전이표와 D07 6.5에 이 경우의 버튼이 없다).
==============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from kitting_task_manager.codes import (
    CMD_ABORT,
    CMD_MANUAL_DONE,
    CMD_NEXT,
    CMD_RESET,
    CMD_RESTOCK_DONE,
    CMD_RETRY,
    ResultCode,
)

# ---------------- 버튼 창을 여는 상황 (D10 6.1 표) ----------------
#: 구멍 작업 중 2xx, 1xx 시도 소진, 로봇 연결 끊김
SIT_HOLE_HALT = "HOLE_HALT"
#: 화면 E-STOP (210). RESET 하나만 (11/19 확정)
SIT_SOFT_ESTOP = "SOFT_ESTOP"
#: RESET 처리 뒤 다시 여는 일반 창 (D06 전이 17, 11/19 확정)
SIT_AFTER_RESET = "AFTER_RESET"
#: 202, 207 뒤 로봇 오류가 풀리기 전. 버튼 없음 (제안)
SIT_ROBOT_FAULT = "ROBOT_FAULT"
#: 04 순서 계획 중 정지 (204 상자 문제, 208 도달 불가) (제안)
SIT_PLAN_HALT = "PLAN_HALT"
#: 06 품질검사 3번 불합격 (제안)
SIT_INSPECT_FAILED = "INSPECT_FAILED"
#: 3xx 보충 대기
SIT_RESTOCK = "RESTOCK"
#: 00 자가 점검 실패 (제안)
SIT_SELF_CHECK_FAILED = "SELF_CHECK_FAILED"
#: 재고 스캔 중 정지 (제안)
SIT_SCAN_HALT = "SCAN_HALT"
#: 주문 중단을 눌렀는데 그 뒤 동작(SAFE_LIFT, NG 트레이, HOME)이 실패함. ABORT 하나만 (제안)
SIT_ABORT_FAILED = "ABORT_FAILED"
#: 08 기록에서 보고서를 낸 뒤 HOME 복귀가 실패함. RETRY 하나만 (제안).
#: 보고서가 이미 나갔으므로 주문 중단·건너뛰기는 뜻이 없다
SIT_FINISH_HALT = "FINISH_HALT"
#: 05 상자 꺼내기 중 정지 (204 상자 문제 K1~K3·T6, 이동 실패 등). RETRY, ABORT (D10 6.1)
SIT_BOX_HALT = "BOX_HALT"
#: 05 처음의 전체 보기 중 정지. RETRY, ABORT (제안. D10 6.1 표에 없다)
SIT_OVERVIEW_HALT = "OVERVIEW_HALT"

#: 상황별로 보여 줄 버튼. 한 창에 4개 이하 (D02 10절 3번, D07 6.5, 11/23 확정)
#:   실패 창        RETRY, NEXT, MANUAL_DONE, ABORT
#:   보충 창        RESTOCK_DONE, ABORT (재고를 끝내 채울 수 없으면 주문을 끝낸다, D06 전이 18)
#:   화면 E-STOP 창 RESET 하나. 해제한 뒤에는 RETRY, NEXT, ABORT 창을 새로 연다
ALLOWED: dict[str, tuple[str, ...]] = {
    SIT_HOLE_HALT: (CMD_RETRY, CMD_NEXT, CMD_MANUAL_DONE, CMD_ABORT),
    SIT_SOFT_ESTOP: (CMD_RESET,),
    SIT_AFTER_RESET: (CMD_RETRY, CMD_NEXT, CMD_ABORT),
    SIT_ROBOT_FAULT: (),
    SIT_PLAN_HALT: (CMD_RETRY, CMD_ABORT),
    SIT_INSPECT_FAILED: (CMD_RETRY, CMD_MANUAL_DONE, CMD_ABORT),
    SIT_RESTOCK: (CMD_RESTOCK_DONE, CMD_ABORT),
    SIT_SELF_CHECK_FAILED: (CMD_RETRY,),
    SIT_SCAN_HALT: (CMD_RETRY, CMD_ABORT),
    SIT_ABORT_FAILED: (CMD_ABORT,),
    SIT_FINISH_HALT: (CMD_RETRY,),
    SIT_BOX_HALT: (CMD_RETRY, CMD_ABORT),
    SIT_OVERVIEW_HALT: (CMD_RETRY, CMD_ABORT),
}

#: 화면 E-STOP 을 해제한 뒤 다시 여는 창에 보일 수 있는 버튼 (D07 6.5)
AFTER_RESET_COMMANDS = (CMD_RETRY, CMD_NEXT, CMD_ABORT)


def after_reset_allowed(normal_situation: str) -> tuple[str, ...]:
    """화면 E-STOP 을 해제한 뒤 다시 여는 창의 버튼을 정한다.

    [인자] normal_situation: 멈춘 단계의 일반 창 상황 (SIT_HOLE_HALT, SIT_INSPECT_FAILED 등)
    [반환] (그 단계의 일반 버튼) 가운데 RETRY, NEXT, ABORT 인 것. 순서는 일반 창과 같다.
           구멍 작업 중이면 RETRY, NEXT, ABORT (D07 6.5), 06 검사·04 계획·재고 스캔이면
           RETRY, ABORT, 자가 점검과 보고서 뒤 HOME 복귀면 RETRY
    [주의] 멈춘 단계가 처리할 수 없는 버튼을 보이지 않기 위해서다. 구멍 작업이 아닌
           단계의 버튼 구성은 제안이다 (D07 6.5는 구멍 작업 중만 정했다).
    """
    return tuple(cmd for cmd in ALLOWED[normal_situation] if cmd in AFTER_RESET_COMMANDS)


# ---------------- 창 문장 (D11 6.3 세 줄 틀, OperatorPrompt.text) ----------------
#: 버튼 이름(command 값) → 화면 이름 (D07 6.5, 11/23 확정). 문장에서는 [재시도] 처럼 쓴다.
BUTTON_LABELS: dict[str, str] = {
    CMD_RETRY: "재시도",
    CMD_NEXT: "다음으로 건너뛰기",
    CMD_MANUAL_DONE: "확인 후 계속",
    CMD_ABORT: "주문 중단",
    CMD_RESTOCK_DONE: "보충 완료",
    CMD_RESET: "정지 해제",
}

#: 버튼을 누르면 일어나는 일 (셋째 줄에 버튼 이름 뒤에 붙인다)
BUTTON_HINTS: dict[str, str] = {
    CMD_RETRY: "한 번 더 시도",
    CMD_NEXT: "이 구멍을 비워 두고 다음 구멍으로",
    CMD_MANUAL_DONE: "손으로 끼운 뒤 로봇이 확인",
    CMD_ABORT: "주문을 끝냄",
    CMD_RESTOCK_DONE: "그 자리를 다시 보고 이어 감",
    CMD_RESET: "잠금을 풂 (로봇은 움직이지 않음)",
}

#: 상황에 따라 뜻이 달라지는 버튼의 설명. (상황, 버튼) → 설명. 없으면 BUTTON_HINTS 를 쓴다
_SITUATION_HINTS: dict[tuple[str, str], str] = {
    (SIT_SELF_CHECK_FAILED, CMD_RETRY): "자가 점검을 처음부터 다시",
    (SIT_SCAN_HALT, CMD_RETRY): "아직 보지 못한 자리만 다시 봄",
    (SIT_SCAN_HALT, CMD_ABORT): "재고파악을 그만두고 대기로",
    (SIT_PLAN_HALT, CMD_RETRY): "순서 계획을 처음부터 다시",
    (SIT_BOX_HALT, CMD_RETRY): "상자를 다시 확인하고 이어서 꺼냄",
    (SIT_OVERVIEW_HALT, CMD_RETRY): "재고 전체 보기를 다시",
    (SIT_INSPECT_FAILED, CMD_RETRY): "한 번 더 고치고 검사",
    (SIT_INSPECT_FAILED, CMD_MANUAL_DONE): "손으로 고친 뒤 로봇이 다시 검사",
    (SIT_ABORT_FAILED, CMD_ABORT): "주문 중단 동작(안전 높이로 올리기, HOME 복귀)을 다시 함",
    (SIT_FINISH_HALT, CMD_RETRY): "안전 높이로 올린 뒤 HOME 으로 다시 이동",
}

#: 셋째 줄의 첫 문장. 상황 → 관리자가 버튼을 누르기 전에 할 일. 없으면 _TODO_DEFAULT
_TODO_LEAD: dict[str, str] = {
    SIT_SOFT_ESTOP: "작업 영역을 확인한 뒤 누르세요.",
    SIT_ROBOT_FAULT: (
        "티칭 펜던트에서 로봇 오류나 비상정지를 해제하세요. 해제되면 버튼이 나타납니다."
    ),
    SIT_RESTOCK: "자리를 채운 뒤 누르세요. 채울 수 없으면 주문을 끝냅니다.",
    SIT_ABORT_FAILED: "주문 중단 동작이 끝나지 못했습니다. 로봇 주변을 확인한 뒤 누르세요.",
    # D11 6.3의 K1~K3·T6 줄과, 상자를 든 채 멈췄을 때의 순서 (11/25 임현진 님 답)
    SIT_BOX_HALT: (
        "빈 상자를 상자 대기 자리에 바르게 놓고(옮기다 멈췄으면 상자를 대기 자리나 지그에 "
        "내려놓고) 누르세요. 로봇이 상자를 물고 있으면 상자를 손으로 받친 다음 티칭 펜던트로 "
        "그리퍼를 열어 상자를 빼 주세요."
    ),
    SIT_FINISH_HALT: (
        "보고서는 이미 나갔습니다. 로봇이 HOME 에 닿아야 다음 주문을 받습니다. "
        "로봇 주변을 확인한 뒤 누르세요."
    ),
}
_TODO_DEFAULT = "셀을 확인한 뒤 버튼을 고르세요."

#: 단계 이름(TaskState.step, node.py 의 STAGE_*) → 화면에 보일 이름
STEP_LABELS: dict[str, str] = {
    "box_locate": "상자 확인 (상자 대기 자리)",
    "box_pick": "상자 꺼내기",
    "box_place": "상자를 지그에 놓기",
    "overview": "재고 전체 보기",
    "observe_slot": "자리 관찰",
    "pick": "집기",
    "reobserve": "자리 재관찰",
    "transit_check": "이송 확인",
    "place": "끼우기",
    "post_insert_check": "끼운 직후 확인",
    "manual_check": "손으로 끼운 뒤 확인",
    "inspect": "품질검사",
    "self_check": "자가 점검",
    "scan_overview": "재고파악",
    "scan_slots": "재고파악",
    "plan": "순서 계획",
    "home": "HOME 복귀",
    "finish": "HOME 복귀",
}

#: 결과 코드 → 원인 한 문장. 뜻은 ResultCode.msg 의 코드 설명과 같다 (D07 3절)
CODE_TEXT: dict[int, str] = {
    ResultCode.BLOCK_NOT_FOUND: "자리에서 블록을 찾지 못했습니다",
    ResultCode.BLOCK_NOT_GRASPABLE: "블록이 기울었거나 손가락이 들어갈 틈이 없습니다",
    ResultCode.EMPTY_GRASP: "집었는데 빈손입니다",
    ResultCode.GRASP_WIDTH_ABNORMAL: "그리퍼 폭이 이상합니다 (비스듬히 잡음, 두 개를 잡음)",
    ResultCode.DROPPED_BACK_IN_SLOT: "들다가 놓쳐 블록이 자리에 그대로 있습니다",
    ResultCode.HELD_BLOCK_MISMATCH: "든 블록의 색·크기가 주문과 다릅니다",
    ResultCode.INSERT_NOT_SEATED: "블록이 덜 끼워졌습니다",
    ResultCode.WRONG_BLOCK_IN_HOLE: "구멍에 다른 색·크기의 블록이 들어 있습니다",
    ResultCode.HOLE_EMPTY: "구멍이 비어 있습니다",
    ResultCode.SLOT_STOCK_MISMATCH: "자리에 다른 품목이 쌓여 있습니다",
    ResultCode.PROTECTIVE_STOP: "충돌을 감지해 로봇이 보호 정지했습니다",
    ResultCode.DROPPED_UNKNOWN: "블록이 어디에 있는지 모릅니다 (낙하, 놓았는데 구멍이 빔)",
    ResultCode.BOX_PROBLEM: "상자가 없거나 어긋났거나 종류가 다릅니다",
    ResultCode.EXTRA_BLOCK_ON_BOX: "포장 위에 집을 수 없는 블록이 남아 있습니다",
    ResultCode.NODE_TIMEOUT: "노드 응답이 없거나 통신이 끊겼습니다",
    ResultCode.ROBOT_FAULT: "로봇 오류 또는 비상정지입니다",
    ResultCode.MOTION_FAILED: "이동 명령이 실패했습니다 (도달 불가 포함)",
    ResultCode.CANCELED: "동작이 취소됐습니다",
    ResultCode.SOFT_ESTOP: "화면 E-STOP으로 로봇을 멈췄습니다",
    ResultCode.CALIBRATION_ERROR: "보정 점검에 실패했습니다 (기준 마커 없음, Hand-Eye 오차 초과)",
    ResultCode.OUT_OF_STOCK: "자리가 비었습니다",
}


@dataclass(frozen=True)
class PromptText:
    """버튼 창 문장 세 줄 (D11 6.3)."""

    #: 첫째 줄: 어디서 멈췄는지 (구멍·품목·단계·시도 수)
    where: str
    #: 둘째 줄: 원인과 사례·코드
    cause: str
    #: 셋째 줄: 관리자가 할 일과 버튼의 뜻
    todo: str

    @property  # @property: 괄호 없이 text.window 처럼 읽게 해 준다.
    def window(self) -> str:
        """OperatorPrompt.text 에 넣을 세 줄 (줄바꿈으로 나눈다)."""
        return f"{self.where}\n{self.cause}\n{self.todo}"

    @property
    def line(self) -> str:
        """TaskState.text 와 TaskEvent.text 에 넣을 한 줄 (첫째·둘째 줄)."""
        return f"{self.where} — {self.cause}"


def build_text(
    *,
    situation: str,
    code: int,
    case_id: str = "",
    step: str = "",
    hole_index: int | None = None,
    item_name: str = "",
    box_type: str = "",
    attempt: int = 0,
    attempt_limit: int = 0,
    detail: str = "",
    allowed: tuple[str, ...] | None = None,
) -> PromptText:
    """버튼 창에 보일 문장 세 줄을 만든다. 상태를 바꾸지 않는다.

    [호출] node.py 가 버튼 창을 열 때 (정지, 보충 대기, 화면 E-STOP 해제 뒤 다시 열 때)
    [인자] situation: SIT_* (셋째 줄의 버튼 설명을 고른다)
           code: 멈춘 원인 (ResultCode), case_id: 사례 번호. 없으면 ""
           step: 멈춘 단계 이름 (order.STEP_* 또는 node.py 의 STAGE_*). 모르면 ""
           hole_index: 구멍 작업 중이면 구멍 번호, 아니면 None
           item_name: 그 구멍의 상품 이름 (products.yaml name)
           box_type: 상자 꺼내기 중이면 상자 종류 (BASIC, PREMIUM), 아니면 ""
           attempt, attempt_limit: 지금 시도 번호와 그 구멍의 시도 한도. 0 이면 적지 않는다
           detail: 원인 뒤에 덧붙일 말. 예: 닿지 않는 목표 목록, 빈 자리 번호
           allowed: 셋째 줄에 적을 버튼. None 이면 그 상황의 버튼(ALLOWED) 전부
    [반환] PromptText
    [순서] 1) 어디서 2) 원인과 사례·코드 3) 할 일
    """
    # 1) 어디서: 구멍 작업 중이면 구멍·품목부터, 아니면 단계만 적는다
    parts: list[str] = []
    if hole_index is not None:
        parts.append(f"구멍 {hole_index}")
        if item_name:
            parts.append(item_name)
    if box_type:
        parts.append(f"{box_type} 상자")
    if step:
        label = STEP_LABELS.get(step)
        parts.append(f"단계 {label}({step})" if label else f"단계 {step}")
    if attempt > 0:
        parts.append(f"시도 {attempt}/{attempt_limit}" if attempt_limit > 0 else f"시도 {attempt}")
    where = " · ".join(parts) if parts else "셀"

    # 2) 원인: 문장 + (사례, 코드 숫자와 이름). 표에 없는 코드는 '모르는 코드'로 적는다
    try:
        name = ResultCode(code).name
    except ValueError:
        name = "UNKNOWN"
    reason = CODE_TEXT.get(int(code), "모르는 결과 코드입니다")
    tag = f"{case_id}, {int(code)} {name}" if case_id else f"{int(code)} {name}"
    cause = f"원인: {reason} ({tag})"
    if detail:
        cause += f" — {detail}"

    # 3) 할 일: 누르기 전에 할 일 + 버튼마다 [화면 이름] 뜻
    todo = "할 일: " + _TODO_LEAD.get(situation, _TODO_DEFAULT)
    hints = [
        f"[{BUTTON_LABELS[cmd]}] {_SITUATION_HINTS.get((situation, cmd), BUTTON_HINTS[cmd])}"
        for cmd in (ALLOWED[situation] if allowed is None else allowed)
    ]
    if hints:
        todo += " " + " · ".join(hints)
    return PromptText(where=where, cause=cause, todo=todo)


@dataclass(frozen=True)
class PromptSpec:
    """버튼 창 하나의 내용. 필드는 msg/OperatorPrompt.msg 와 같다 (header 제외)."""

    #: false 면 창을 닫으라는 뜻
    active: bool
    #: 창 번호. 버튼 응답에 그대로 돌아온다. 예: "ORD-0007-P2", "SYS-0001"
    prompt_id: str
    #: 멈춘 원인 (ResultCode)
    code: int
    #: 예외 사례 번호. 없으면 ""
    case_id: str
    #: 화면에 그대로 보일 문장 (구멍·품목·단계 / 원인 / 할 일, D11 6.3)
    text: str
    #: 지금 누를 수 있는 버튼 이름
    allowed: tuple[str, ...] = field(default_factory=tuple)
    #: true 면 '작업 영역에 사람 없음'을 체크해야 버튼이 눌린다 (D06 8절 2번)
    need_area_clear_check: bool = True
    #: 이 창을 연 상황 (SIT_*). 메시지에는 싣지 않고 버튼 처리에서 쓴다
    situation: str = ""


class PromptBook:
    """버튼 창을 한 번에 하나만 열어 두는 관리자.

    [주의] 이 클래스는 토픽을 발행하지 않는다. open()·close()가 돌려준 PromptSpec 을
           node.py 가 /task/prompt 로 발행한다.
    """

    def __init__(self) -> None:
        #: 지금 열린 창. 없으면 None
        self._current: PromptSpec | None = None
        #: 주문 밖의 창(자가 점검, 재고 스캔) 번호 (SYS-0001 ...)
        self._sys_count: int = 0

    @property  # @property: 괄호 없이 book.current 처럼 읽게 해 준다.
    def current(self) -> PromptSpec | None:
        """지금 열린 창. 없으면 None."""
        return self._current

    def open(
        self,
        *,
        situation: str,
        code: int,
        case_id: str,
        text: str,
        order_id: str = "",
        order_prompt_no: int = 0,
        allowed: tuple[str, ...] | None = None,
    ) -> PromptSpec:
        """새 버튼 창을 연다. 이미 열린 창은 새 창으로 바뀐다.

        [인자] situation: SIT_* 가운데 하나
               order_id: 주문 중이면 주문 번호, 아니면 ""
               order_prompt_no: 그 주문에서 몇 번째 창인지 (1부터). 주문 중일 때만 쓴다
               allowed: 보일 버튼. None 이면 그 상황의 버튼(ALLOWED) 전부.
                        정지 해제 뒤의 창처럼 단계마다 버튼이 달라질 때 넘긴다
        [반환] 발행할 PromptSpec (active = True)
        [주의] need_area_clear_check 는 화면 E-STOP 창만 false 다. RESET 을 눌러도
               로봇이 움직이지 않기 때문이다. 나머지 창은 어느 버튼이든 로봇이
               움직이므로 true 다 (D10 6.1, 제안).
        """
        if order_id:
            prompt_id = f"{order_id}-P{order_prompt_no}"
        else:
            self._sys_count += 1
            prompt_id = f"SYS-{self._sys_count:04d}"  # :04d → 0001 처럼 네 자리로 채운다
        self._current = PromptSpec(
            active=True,
            prompt_id=prompt_id,
            code=int(code),
            case_id=case_id,
            text=text,
            allowed=ALLOWED[situation] if allowed is None else tuple(allowed),
            need_area_clear_check=(situation != SIT_SOFT_ESTOP),
            situation=situation,
        )
        return self._current

    def close(self) -> PromptSpec | None:
        """열린 창을 닫는다.

        [반환] 발행할 닫기 메시지 (active = False). 열린 창이 없었으면 None
        """
        if self._current is None:
            return None
        # replace(): frozen dataclass 의 사본을 만들면서 일부 값만 바꾼다.
        closed = replace(self._current, active=False, allowed=())
        self._current = None
        return closed

    def check_command(
        self,
        *,
        prompt_id: str,
        command: str,
        area_clear_confirmed: bool,
        robot_fault: bool,
        robot_estop: bool,
    ) -> tuple[int, str]:
        """들어온 버튼을 지금 받아도 되는지 검사한다 (D10 6.2, 11/18 확정).

        [호출] /operator/command 콜백. 통과하면 node.py 가 창을 닫고 버튼을
               블랙보드에 적는다. 로봇 동작은 콜백 안에서 하지 않는다.
        [인자] robot_fault, robot_estop: 마지막 /robot/status 값
        [반환] (code, reason). 통과면 (0, ""), 아니면 (404, 화면에 보일 이유)
        [순서] 1) prompt_id 가 지금 열린 창과 같음 (여러 화면에서 눌러도 첫 응답만)
               2) command 가 allowed 에 있음
               3) RobotStatus 의 fault 와 estop 이 풀림
               4) need_area_clear_check 가 true 면 area_clear_confirmed 도 true
        """
        no = int(ResultCode.NOT_ALLOWED_NOW)
        current = self._current
        if current is None or prompt_id != current.prompt_id:
            return no, "이미 닫힌 버튼 창입니다. 다른 화면에서 먼저 처리했을 수 있습니다."
        if command not in current.allowed:
            return no, f"지금은 '{command}' 버튼을 쓸 수 없습니다."
        if robot_fault or robot_estop:
            return no, "로봇 오류나 비상정지가 풀리지 않았습니다. 티칭 펜던트에서 해제하세요."
        if current.need_area_clear_check and not area_clear_confirmed:
            return no, "'작업 영역에 사람 없음'을 체크한 뒤 눌러 주세요."
        return int(ResultCode.OK), ""
