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
[설계서와의 차이] 창 문장(build_text)의 세 줄 틀과 원인·할 일 문장은 D11 6.3 표를 따른다.
    표에 없는 경우의 문장은 이 파일이 정했다 (제안): 06 검사에서 빈 구멍(Q4, 203), 주문 중단
    동작 실패, 완료 뒤 HOME 복귀 실패, 전체 보기·재고 스캔 중 정지, 로봇 오류가 풀리기 전의 창.
    X1(206)의 '{대상}'은 C가 어느 노드인지 가리지 않아 '노드나 장치'로 적는다 (제안).
    셋째 줄 끝에는 그 상황에서 뜻이 달라지는 버튼의 설명만 덧붙인다 (제안, _SITUATION_HINTS).
    보고서를 낸 뒤 HOME 복귀가 실패했을 때의 창(SIT_FINISH_HALT)은 재시도 하나다 (제안.
    D06 전이표와 D07 6.5에 이 경우의 버튼이 없다).
    보충 대기 중에 멈췄을 때의 창(SIT_RESTOCK_HALT)은 재시도·주문 중단이다 (제안. 같은 이유).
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
    code_group,
)
from kitting_task_manager.order import BOX_STEPS, STEP_INSPECT, STEP_POST_INSERT_CHECK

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
#: 보충 대기 중 정지: HOME 으로 물러나는 이동이 실패했거나 화면 E-STOP·로봇 오류로 멈춤.
#: RETRY, ABORT (제안. D06 전이표와 D07 6.5에 이 경우가 없다).
#: 건너뛰기와 '확인 후 계속'은 두지 않는다. 자리를 채우면 이어 갈 수 있는 구멍이기 때문이다
SIT_RESTOCK_HALT = "RESTOCK_HALT"
#: 05 상자 꺼내기 중 정지 (204 상자 문제 K1~K3·T6, 이동 실패 등). RETRY, ABORT (D10 6.1)
SIT_BOX_HALT = "BOX_HALT"
#: 05 처음의 전체 보기 중 정지. RETRY, ABORT (제안. D10 6.1 표에 없다)
SIT_OVERVIEW_HALT = "OVERVIEW_HALT"
#: 시연 모드의 상자 꺼내기(고정 자세) 중 정지. RETRY, MANUAL_DONE, ABORT (12-02 박봉현, 문서 밖 추가).
#: 건너뛰기는 없다. 상자 없이 블록을 끼울 수 없기 때문이다
SIT_DEMO_BOX_HALT = "DEMO_BOX_HALT"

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
    SIT_RESTOCK_HALT: (CMD_RETRY, CMD_ABORT),
    SIT_BOX_HALT: (CMD_RETRY, CMD_ABORT),
    SIT_OVERVIEW_HALT: (CMD_RETRY, CMD_ABORT),
    SIT_DEMO_BOX_HALT: (CMD_RETRY, CMD_MANUAL_DONE, CMD_ABORT),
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

#: 버튼을 누르면 일어나는 일 (화면이 버튼 옆에 보이는 설명과 같은 뜻, D11 6.2)
BUTTON_HINTS: dict[str, str] = {
    CMD_RETRY: "한 번 더 시도",
    CMD_NEXT: "이 구멍을 비워 두고 다음 구멍으로",
    CMD_MANUAL_DONE: "손으로 끼운 뒤 로봇이 확인",
    CMD_ABORT: "주문을 끝냄",
    CMD_RESTOCK_DONE: "그 자리를 다시 보고 이어 감",
    CMD_RESET: "잠금을 풂 (로봇은 움직이지 않음)",
}

#: 상황에 따라 뜻이 달라지는 버튼의 설명. (상황, 버튼) → 설명.
#: 셋째 줄 끝에 [버튼 이름] 설명 꼴로 덧붙인다 (제안). 여기 없는 버튼은 덧붙이지 않는다
_SITUATION_HINTS: dict[tuple[str, str], str] = {
    (SIT_SELF_CHECK_FAILED, CMD_RETRY): "자가 점검을 처음부터 다시",
    (SIT_SCAN_HALT, CMD_RETRY): "아직 보지 못한 자리만 다시 봄",
    (SIT_SCAN_HALT, CMD_ABORT): "재고파악을 그만두고 대기로",
    (SIT_PLAN_HALT, CMD_RETRY): "순서 계획을 처음부터 다시",
    (SIT_BOX_HALT, CMD_RETRY): "상자를 다시 확인하고 이어서 꺼냄",
    (SIT_OVERVIEW_HALT, CMD_RETRY): "재고 전체 보기를 다시",
    (SIT_DEMO_BOX_HALT, CMD_RETRY): "상자를 들고 있으면 지그에 놓기부터, 아니면 꺼내기부터 다시",
    (SIT_DEMO_BOX_HALT, CMD_MANUAL_DONE): (
        "사람이 상자를 지그에 놓은 것으로 보고 블록 단계로 "
        "(상자를 들고 있으면 받친 뒤 누르세요. 그리퍼가 열립니다)"
    ),
    (SIT_INSPECT_FAILED, CMD_RETRY): "한 번 더 고치고 검사",
    (SIT_INSPECT_FAILED, CMD_MANUAL_DONE): "손으로 고친 뒤 로봇이 다시 검사",
    (SIT_ABORT_FAILED, CMD_ABORT): "주문 중단 동작(안전 높이로 올리기, HOME 복귀)을 다시 함",
    (SIT_FINISH_HALT, CMD_RETRY): "안전 높이로 올린 뒤 HOME 으로 다시 이동",
    (SIT_RESTOCK_HALT, CMD_RETRY): "안전 높이로 올린 뒤 HOME 으로 물러나 보충을 기다림",
}

#: 단계 이름(TaskState.step, node.py 의 STAGE_*) → 화면에 보일 이름.
#: 구멍 트리와 상자 꺼내기의 단계는 D11 5.2 표의 말이다. 그 밖은 이 파일이 정했다 (제안)
STEP_LABELS: dict[str, str] = {
    "box_locate": "상자 확인 (상자 대기 자리)",
    "box_pick": "상자 꺼내기",
    "box_place": "상자를 지그에 놓기",
    "overview": "재고 전체 보기",
    "observe_slot": "보관 자리 관찰",
    "pick": "집기",
    "reobserve": "자리 다시 보기",
    "transit_check": "이송 중 확인",
    "place": "끼우기",
    "post_insert_check": "끼운 뒤 확인",
    "reinsert": "떨어진 블록 다시 끼우기",
    "manual_check": "손으로 끼운 뒤 확인",
    "inspect": "품질검사",
    "self_check": "자가 점검",
    "scan_overview": "재고파악",
    "scan_slots": "재고파악",
    "plan": "순서 계획",
    "home": "HOME 복귀",
    "finish": "HOME 복귀",
}

#: 결과 코드 → 원인 한 문장. D11 6.3 표에 문장이 따로 없는 경우에 쓴다.
#: 뜻은 ResultCode.msg 의 코드 설명과 같다 (D07 3절)
CODE_TEXT: dict[int, str] = {
    ResultCode.BLOCK_NOT_FOUND: "자리에서 블록을 찾지 못했습니다.",
    ResultCode.BLOCK_NOT_GRASPABLE: "블록이 기울었거나 손가락이 들어갈 틈이 없습니다.",
    ResultCode.EMPTY_GRASP: "집었는데 빈손입니다.",
    ResultCode.GRASP_WIDTH_ABNORMAL: "그리퍼 폭이 이상합니다 (비스듬히 잡음, 두 개를 잡음).",
    ResultCode.DROPPED_BACK_IN_SLOT: "들다가 놓쳐 블록이 집은 자리에 그대로 있습니다.",
    ResultCode.HELD_BLOCK_MISMATCH: "든 블록의 색·크기가 주문과 다릅니다.",
    ResultCode.INSERT_NOT_SEATED: "블록이 덜 끼워졌습니다.",
    ResultCode.WRONG_BLOCK_IN_HOLE: "구멍에 다른 색·크기의 블록이 들어 있습니다.",
    ResultCode.HOLE_EMPTY: "구멍이 비어 있습니다.",
    ResultCode.SLOT_STOCK_MISMATCH: "자리에 다른 품목이 놓여 있습니다.",
    ResultCode.PROTECTIVE_STOP: "로봇이 멈췄습니다(비상정지, 충돌 감지 또는 로봇 오류).",
    ResultCode.DROPPED_UNKNOWN: "블록을 놓쳤고 떨어진 위치를 모릅니다.",
    ResultCode.BOX_PROBLEM: "지그 위 상자가 없거나 어긋났거나 종류가 다릅니다.",
    ResultCode.EXTRA_BLOCK_ON_BOX: "상자 위에 집을 수 없는 블록이 있습니다.",
    ResultCode.NODE_TIMEOUT: "노드나 장치가 응답하지 않습니다.",
    ResultCode.ROBOT_FAULT: "로봇이 멈췄습니다(비상정지, 충돌 감지 또는 로봇 오류).",
    ResultCode.MOTION_FAILED: "로봇이 목표 자세로 움직이지 못했습니다.",
    ResultCode.CANCELED: "동작이 취소됐습니다.",
    ResultCode.SOFT_ESTOP: "화면에서 E-STOP을 눌러 로봇을 멈췄습니다.",
    ResultCode.CALIBRATION_ERROR: (
        "보정 점검에 실패했습니다(기준 마커를 찾지 못했거나 Hand-Eye 오차가 큼)."
    ),
    ResultCode.OUT_OF_STOCK: "자리가 비었습니다.",
}

#: 1xx 코드 → "{원인}으로 {N}번 시도했지만 실패했습니다."의 {원인} (D11 6.3 '1xx 시도 소진')
_RETRY_REASON: dict[int, str] = {
    ResultCode.BLOCK_NOT_FOUND: "블록을 찾지 못함",
    ResultCode.BLOCK_NOT_GRASPABLE: "잡을 틈이 없음",
    ResultCode.EMPTY_GRASP: "빈손",
    ResultCode.GRASP_WIDTH_ABNORMAL: "그리퍼 폭 이상",
    ResultCode.DROPPED_BACK_IN_SLOT: "들다가 놓침",
    ResultCode.HELD_BLOCK_MISMATCH: "든 블록이 주문과 다름",
    ResultCode.INSERT_NOT_SEATED: "덜 끼워짐",
    ResultCode.WRONG_BLOCK_IN_HOLE: "다른 블록이 끼워짐",
    ResultCode.HOLE_EMPTY: "끼운 구멍이 빔",
}

#: 결과 코드 → 할 일 한 문장 (D11 6.3 표). 여기 없으면 _TODO_DEFAULT.
#: 210(화면 E-STOP)은 정지 해제 창에서만 안내하므로 _TODO_BY_SITUATION 에 있다
_TODO_BY_CODE: dict[int, str] = {
    ResultCode.SLOT_STOCK_MISMATCH: "자리를 바르게 채운 뒤 [재시도]를 누르세요.",
    ResultCode.PROTECTIVE_STOP: ("원인을 없애고 티칭 펜던트에서 오류를 해제한 뒤 버튼을 누르세요."),
    ResultCode.DROPPED_UNKNOWN: "떨어진 블록을 찾아 치운 뒤 버튼을 누르세요.",
    ResultCode.BOX_PROBLEM: "상자를 지그에 바르게 놓은 뒤 [재시도]를 누르세요.",
    ResultCode.EXTRA_BLOCK_ON_BOX: "블록을 치운 뒤 [재시도]를 누르세요.",
    ResultCode.NODE_TIMEOUT: "노드와 카메라·그리퍼 연결을 확인한 뒤 [재시도]를 누르세요.",
    ResultCode.ROBOT_FAULT: "원인을 없애고 티칭 펜던트에서 오류를 해제한 뒤 버튼을 누르세요.",
    ResultCode.MOTION_FAILED: ("로봇 주변에 걸리는 것이 없는지 확인한 뒤 [재시도]를 누르세요."),
    ResultCode.CALIBRATION_ERROR: (
        "기준 마커와 카메라를 확인하고, 필요하면 다시 보정(D13)한 뒤 [재시도]를 누르세요."
    ),
    ResultCode.OUT_OF_STOCK: (
        "자리를 채운 뒤 [보충 완료]를 누르세요. 채울 수 없으면 [주문 중단]을 누르세요."
    ),
}

#: 상황 → 할 일 한 문장. 코드보다 먼저 본다 (그 상황에서만 뜻이 통하는 안내, 제안)
_TODO_BY_SITUATION: dict[str, str] = {
    SIT_SOFT_ESTOP: "로봇 주변을 확인한 뒤 [정지 해제]를 누르세요.",
    SIT_ROBOT_FAULT: (
        "티칭 펜던트에서 로봇 오류나 비상정지를 해제하세요. 해제되면 버튼이 나타납니다."
    ),
    SIT_RESTOCK: "자리를 채운 뒤 [보충 완료]를 누르세요. 채울 수 없으면 [주문 중단]을 누르세요.",
    SIT_ABORT_FAILED: "주문 중단 동작이 끝나지 못했습니다. 로봇 주변을 확인한 뒤 누르세요.",
    SIT_FINISH_HALT: (
        "보고서는 이미 나갔습니다. 로봇이 HOME 에 닿아야 다음 주문을 받습니다. "
        "로봇 주변을 확인한 뒤 누르세요."
    ),
}
# 보충 대기 중 정지: 로봇이 HOME 에 있지 않으므로, 채우기 전에 먼저 물러나게 해야 한다
_TODO_BY_SITUATION[SIT_RESTOCK_HALT] = (
    "로봇이 HOME 으로 물러나지 못했습니다. 로봇이 HOME 에 닿기 전에는 자리를 채우지 마세요. "
    "로봇 주변을 확인한 뒤 누르세요."
)
_TODO_DEFAULT = "셀을 확인한 뒤 버튼을 고르세요."

#: 상자 꺼내기의 204 (K1~K3): 원인과 할 일 (D11 6.3). {box_type} 은 주문한 상자 종류다.
#: 할 일의 둘째 문장은 상자를 든 채 멈췄을 때의 순서다 (11/25 임현진 님 답)
_BOX_CAUSE = (
    "상자 대기 자리에서 {box_type} 상자를 찾지 못했거나(K1), 상자 종류가 맞지 않거나(K2), "
    "상자를 옮기지 못했습니다(K3)."
)
_BOX_TODO = (
    "빈 {box_type} 상자를 상자 대기 자리에 바르게 놓고(옮기다 멈췄으면 상자를 대기 자리나 "
    "지그에 내려놓고) [재시도]를 누르세요. 로봇이 상자를 물고 있으면 상자를 손으로 받친 다음 "
    "티칭 펜던트로 그리퍼를 열어 상자를 빼 주세요."
)


def _is_box_move_halt(situation: str, code: int, case_id: str, step: str) -> bool:
    """상자를 꺼내다 멈춘 것인지 (K1~K3). 지그에서 확인이 틀린 T6은 아니다."""
    if code != ResultCode.BOX_PROBLEM:
        return False
    return case_id in ("K1", "K2", "K3") or (step in BOX_STEPS and case_id != "T6")


def cause_text(
    *,
    situation: str,
    code: int,
    case_id: str = "",
    step: str = "",
    item: str = "",
    slot_id: str = "",
    box_type: str = "",
    attempt: int = 0,
    attempt_limit: int = 0,
    inspections: int = 0,
) -> str:
    """버튼 창 둘째 줄의 원인 문장을 고른다 (D11 6.3 표). 상태를 바꾸지 않는다.

    [인자] item: 품목 표기 (config.Product.label), slot_id: 그 품목의 자리
           box_type: 주문한 상자 종류, attempt: 지금 시도 번호, attempt_limit: 그 구멍의 시도 한도
           (모르면 0), inspections: 한 06 검사 횟수
    [반환] 마침표로 끝나는 한 문장. 표에 없는 경우는 CODE_TEXT 의 문장이다
    """
    code = int(code)
    if code == ResultCode.OUT_OF_STOCK and slot_id:
        return f"{item} 자리({slot_id})가 비었습니다." if item else f"자리({slot_id})가 비었습니다."
    if code == ResultCode.SLOT_STOCK_MISMATCH and slot_id:
        return f"{slot_id} 자리에 다른 품목이 놓여 있습니다."
    if _is_box_move_halt(situation, code, case_id, step):
        return _BOX_CAUSE.format(box_type=box_type or "주문한")
    if code == ResultCode.DROPPED_UNKNOWN and step == STEP_POST_INSERT_CHECK:
        return "끼운 뒤 확인에서 구멍이 비어 있고, 떨어진 블록을 찾지 못했습니다."
    if code == ResultCode.DROPPED_UNKNOWN and step == STEP_INSPECT:
        # D11 6.3 표에 없는 경우다 (제안)
        return "품질검사에서 로봇이 끼운 구멍이 비어 있고, 빠진 블록을 찾지 못했습니다."
    if code_group(code) == 1:
        if situation == SIT_INSPECT_FAILED:
            count = inspections if inspections > 0 else 3
            return f"품질검사를 {count}번 했지만 통과하지 못했습니다."
        # D11 6.3 '1xx 시도 소진'의 문장은 시도를 다 썼을 때만 쓴다. {max} 자리에는 지금 시도
        # 번호를 넣는다 (다 썼으므로 한도와 같다). 시도가 남았는데 1xx 로 멈춘 경우(재관찰에서
        # 블록을 못 찾음, 재시도 전 동작 실패)는 코드의 원인 문장을 쓴다 (제안)
        used_up = attempt_limit <= 0 or attempt >= attempt_limit
        if attempt > 0 and used_up and code in _RETRY_REASON:
            return f"{_RETRY_REASON[code]}으로 {attempt}번 시도했지만 실패했습니다."
    return CODE_TEXT.get(code, "모르는 결과 코드입니다.")


def todo_text(
    *, situation: str, code: int, case_id: str = "", step: str = "", box_type: str = ""
) -> str:
    """버튼 창 셋째 줄의 할 일 문장을 고른다 (D11 6.3 표). 상태를 바꾸지 않는다.

    [순서] 1) 그 상황에서만 뜻이 통하는 안내 (화면 E-STOP, 보충, 로봇 오류 창 등)
           2) 상자 꺼내기 (K1~K3) 3) 끼운 뒤 빈 구멍 4) 06 검사 불합격 5) 1xx 시도 소진
           6) 코드별 문장 7) 그 밖
    """
    code = int(code)
    if situation in _TODO_BY_SITUATION:
        return _TODO_BY_SITUATION[situation]
    if _is_box_move_halt(situation, code, case_id, step):
        return _BOX_TODO.format(box_type=box_type or "주문한")
    if code == ResultCode.DROPPED_UNKNOWN and step == STEP_POST_INSERT_CHECK:
        return "구멍과 주변을 확인한 뒤 버튼을 누르세요."
    if situation == SIT_INSPECT_FAILED and code_group(code) == 1:
        return "상자를 확인하고 [재시도]나 [확인 후 계속]을 누르세요."
    if code_group(code) == 1:
        return "블록과 자리를 확인한 뒤 버튼을 고르세요."
    return _TODO_BY_CODE.get(code, _TODO_DEFAULT)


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
    slot_id: str = "",
    box_type: str = "",
    attempt: int = 0,
    attempt_limit: int = 0,
    inspections: int = 0,
    detail: str = "",
    allowed: tuple[str, ...] | None = None,
) -> PromptText:
    """버튼 창에 보일 문장 세 줄을 만든다. 상태를 바꾸지 않는다.

    [호출] node.py 가 버튼 창을 열 때 (정지, 보충 대기, 화면 E-STOP 해제 뒤 다시 열 때)
    [인자] situation: SIT_* (그 상황의 할 일과 버튼 설명을 고른다)
           code: 멈춘 원인 (ResultCode), case_id: 사례 번호. 없으면 ""
           step: 멈춘 단계 이름 (order.STEP_* 또는 node.py 의 STAGE_*). 모르면 ""
           hole_index: 구멍 작업 중이면 구멍 번호, 아니면 None
           item_name: 그 구멍의 품목 표기 (config.Product.label, 예: "저염 햄 1x2 보라")
           slot_id: 그 품목의 보관 자리. 모르면 ""
           box_type: 상자 꺼내기 중이면 상자 종류 (BASIC, PREMIUM), 아니면 ""
           attempt, attempt_limit: 지금 시도 번호와 그 구멍의 시도 한도. 0 이면 적지 않는다
           inspections: 지금까지 한 06 검사 횟수. 0 이면 3으로 적는다
           detail: 원인 뒤에 덧붙일 말. 예: 닿지 않는 목표 목록, 불합격 구멍 목록
           allowed: 이 창의 버튼. None 이면 그 상황의 버튼(ALLOWED) 전부
    [반환] PromptText. 예 (D11 6.3):
             구멍 4 (저염 햄 1x2 보라) · 이송 중 확인 · 시도 3/3
             원인: 블록을 놓쳤고 떨어진 위치를 모릅니다. (T3, 203)
             할 일: 떨어진 블록을 찾아 치운 뒤 버튼을 누르세요.
    [순서] 1) 어디서 2) 원인과 사례·코드 3) 할 일
    """
    # 1) 어디서: 구멍 작업 중이면 구멍과 품목, 상자 꺼내기 중이면 상자 종류, 그 뒤에 단계
    parts: list[str] = []
    if hole_index is not None:
        parts.append(f"구멍 {hole_index} ({item_name})" if item_name else f"구멍 {hole_index}")
    elif box_type:
        parts.append(f"{box_type} 상자")
    if step:
        parts.append(STEP_LABELS.get(step, step))
    if attempt > 0:
        parts.append(f"시도 {attempt}/{attempt_limit}" if attempt_limit > 0 else f"시도 {attempt}")
    where = " · ".join(parts) if parts else "셀"

    # 2) 원인: 문장 + (사례, 코드 숫자). 사례가 없으면 코드만 적는다
    reason = cause_text(
        situation=situation,
        code=code,
        case_id=case_id,
        step=step,
        item=item_name,
        slot_id=slot_id,
        box_type=box_type,
        attempt=attempt,
        attempt_limit=attempt_limit,
        inspections=inspections,
    )
    tag = f"{case_id}, {int(code)}" if case_id else f"{int(code)}"
    cause = f"원인: {reason} ({tag})"
    if detail:
        cause += f" {detail}"

    # 3) 할 일: 문장 + 이 상황에서 뜻이 달라지는 버튼의 설명 (제안)
    todo = "할 일: " + todo_text(
        situation=situation, code=code, case_id=case_id, step=step, box_type=box_type
    )
    hints = [
        f"[{BUTTON_LABELS[cmd]}] {_SITUATION_HINTS[(situation, cmd)]}"
        for cmd in (ALLOWED[situation] if allowed is None else allowed)
        if (situation, cmd) in _SITUATION_HINTS
    ]
    if hints:
        todo += " (" + " · ".join(hints) + ")"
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
