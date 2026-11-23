"""
==============================================================================
prompt.py
관리자 버튼 창(OperatorPrompt)을 만들고, 들어온 버튼 응답을 검사한다.

C가 멈추면 /task/prompt 로 버튼 창을 발행하고, 관리자의 버튼은
/operator/command 로 받는다. 이 파일은 '어떤 상황에 어떤 버튼을 보일지'와
'지금 이 버튼을 받아도 되는지'만 정한다. 버튼을 받은 뒤의 로봇 동작은 트리가 한다.

[호출] node.py — 정지·보충 대기에 들어갈 때 open(), /operator/command 콜백에서
       check_command(), 버튼을 처리한 뒤 close()
[근거] D10 6절, D06 3.2, D07 5.2(OperatorPrompt)·6.4(OperatorCommand), D11 6절,
       FR-502·503, NFR-10, 시험 PT-7
[설계서와의 차이] 없음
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

#: 상황별로 보여 줄 버튼. 한 창에 4개 이하 (D02 10절 3번, 11/23 확정)
#: [주의] 보충 창의 버튼은 RESTOCK_DONE, ABORT 로 11/23 확정됐다 (D07 6.5).
#:        TODO(C): SIT_RESTOCK 에 CMD_ABORT 를 더한다. 지금은 RESTOCK_DONE 하나만 둔다.
ALLOWED: dict[str, tuple[str, ...]] = {
    SIT_HOLE_HALT: (CMD_RETRY, CMD_NEXT, CMD_MANUAL_DONE, CMD_ABORT),
    SIT_SOFT_ESTOP: (CMD_RESET,),
    SIT_AFTER_RESET: (CMD_RETRY, CMD_NEXT, CMD_ABORT),
    SIT_ROBOT_FAULT: (),
    SIT_PLAN_HALT: (CMD_RETRY, CMD_ABORT),
    SIT_INSPECT_FAILED: (CMD_RETRY, CMD_MANUAL_DONE, CMD_ABORT),
    SIT_RESTOCK: (CMD_RESTOCK_DONE,),
    SIT_SELF_CHECK_FAILED: (CMD_RETRY,),
    SIT_SCAN_HALT: (CMD_RETRY, CMD_ABORT),
}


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
    ) -> PromptSpec:
        """새 버튼 창을 연다. 이미 열린 창은 새 창으로 바뀐다.

        [인자] situation: SIT_* 가운데 하나
               order_id: 주문 중이면 주문 번호, 아니면 ""
               order_prompt_no: 그 주문에서 몇 번째 창인지 (1부터). 주문 중일 때만 쓴다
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
            allowed=ALLOWED[situation],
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
