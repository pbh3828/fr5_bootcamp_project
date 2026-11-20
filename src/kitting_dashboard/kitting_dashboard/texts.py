"""
==============================================================================
texts.py
화면에 나오는 문구를 한곳에 모은 표다. GUI 설계서(D11)가 큰따옴표로 적은 문구 그대로다.

서버가 GET /api/config 의 "texts" 로 이 표를 통째로 내려주고, 화면(JS)은 이 표에서
문구를 꺼내 쓴다. 문구를 고칠 때 이 파일 하나만 고치면 되고, pytest 로 D11과 같은지
확인할 수 있다 (시험 GT-2).

[주의] 1) C가 만든 문장(TaskEvent.text, OperatorPrompt.text, TaskState.text)은 여기 없다.
          화면은 그 문장을 바꾸지 않고 그대로 보인다 (D11 5.3, 6.3, NFR-10).
       2) 연결이 끊겼을 때의 문구 두 개("서버 연결 끊김", "연결 끊김: 로봇 비상정지
          버튼을 누르세요")는 서버 없이도 보여야 해서 index.html 에 직접 적혀 있다.
       3) {이름} 자리는 format_text() 가 채운다. JS 의 KD.fmt() 도 같은 규칙이다.
[사용] texts.order_reply_message(402, reason="1x1 보라 (S2)")
[근거] D11 3.2(상태 글자와 색), 4.2·4.3(주문), 5.2(단계 이름), 6.1·6.2(버튼 창),
       7.1~7.3(재고), 8.1(결과 글자), FR-604(등급)
[설계서와의 차이] D11에 문구가 없어 여기서 지은 것 (모두 제안. 나머지는 D11 문구다):
    ORDER_BLOCKED, ORDER_INCOMPLETE, SCAN_BLOCKED, SCAN_NEED_CHECK, ESTOP_SENT,
    ESTOP_FAILED, RESTOCK_GUIDE 의 DONE·ABORTED(빈 문장), COLOR_SWATCH 의 색 값.
    부족 경고(SHORTAGE_WARNING)의 조사 '을/를'은 품목 이름의 받침에 맞춰 고른다
    (D11 4.2의 예 '1x1 보라를' 과 같은 결과가 나온다).
==============================================================================
"""

from __future__ import annotations

from typing import Any

from kitting_dashboard.codes import ResultCode

# ---------------- 셀 상태 글자와 색 (D11 3.2, 제안) ----------------
#: TaskState 이름 → 화면 글자와 색 이름. 색 이름은 style.css 의 .c-<색> 과 맞춘다.
STATE_TEXT: dict[str, dict[str, str]] = {
    "IDLE": {"text": "대기", "color": "gray"},
    "RUNNING": {"text": "작업 중", "color": "blue"},
    "WAITING_OPERATOR": {"text": "관리자 확인 필요", "color": "red"},
    "WAITING_RESTOCK": {"text": "보충 필요", "color": "yellow"},
    "SCANNING_INVENTORY": {"text": "재고파악 중", "color": "blue"},
    "DONE": {"text": "완료", "color": "green"},
    "ABORTED": {"text": "중단됨", "color": "gray"},
}

# ---------------- 단계 이름 (D11 5.2) ----------------
#: phase 0~8 의 이름. 목록의 순번이 phase 번호다 (D02 단계 이름)
PHASE_NAMES: tuple[str, ...] = (
    "자가 점검",
    "주문 분석",
    "재고 확인",
    "가능 여부 판단",
    "순서 계획",
    "로봇 작업",
    "품질검사",
    "복구·재작업",
    "기록",
)

#: TaskState.step 값 → 화면 말 (D10 3.3 의 HoleTree 단계)
STEP_NAMES: dict[str, str] = {
    "observe_slot": "보관 자리 관찰",
    "pick": "집기",
    "reobserve": "자리 다시 보기",
    "transit_check": "이송 중 확인",
    "place": "끼우기",
    "post_insert_check": "끼운 뒤 확인",
}

# ---------------- 메시지 등급 (FR-604) ----------------
LEVEL_TEXT: dict[str, str] = {"INFO": "정보", "WARN": "경고", "CRITICAL": "위험", "HALT": "정지"}

# ---------------- 주문 화면 (D11 4.2, 4.3) ----------------
#: SubmitOrder 응답 코드 → 메시지. {order_id}, {reason} 은 응답 값으로 채운다
ORDER_REPLY: dict[int, str] = {
    int(ResultCode.OK): "주문 {order_id}을 받았습니다. 작업을 시작합니다.",
    int(ResultCode.INVALID_ORDER): "주문을 받을 수 없습니다: {reason}",
    int(ResultCode.STOCK_ZERO_AT_ORDER): (
        "재고가 없는 품목이 있습니다: {reason}. 보충하고 재고파악을 하거나 다른 색을 고르세요."
    ),
    int(ResultCode.BUSY): (
        "지금은 주문을 받을 수 없습니다. 진행 중인 작업이 끝난 뒤 다시 넣으세요."
    ),
}
#: 5초 안에 응답이 없을 때 (D11 4.3). 버튼 창과 재고파악에도 같은 문구를 쓴다
NO_REPLY = "서버가 응답하지 않습니다. 잠시 뒤 다시 누르세요."
#: 고른 합계가 남은 개수보다 많을 때의 노란 경고 (D11 4.2). {name_obj} 는 조사까지 붙인 이름
SHORTAGE_WARNING = (
    "{name_obj} {chosen}개 골랐지만 남은 개수는 {count}개입니다. 작업 중 보충이 필요할 수 있습니다."
)
#: 남은 개수 칸에서 UNKNOWN 을 보이는 말 (D11 4.1)
STOCK_UNKNOWN = "확인 전"
#: 셀 상태가 IDLE 이 아니라 [주문 넣기] 를 막았을 때 적는 이유 (FR-104, 문구는 제안)
ORDER_BLOCKED = "지금은 주문을 넣을 수 없습니다 (셀 상태: {state})."
#: 고르지 않은 구멍이 남았을 때 (문구는 제안)
ORDER_INCOMPLETE = "모든 구멍의 품목을 골라 주세요."

# ---------------- 버튼 창 (D11 6.1, 6.2) ----------------
#: 버튼 이름과 설명. 목록의 순서가 화면에 보이는 순서다 (codes.ALL_COMMANDS 와 같다)
BUTTONS: tuple[dict[str, str], ...] = (
    {"command": "RETRY", "label": "재시도", "description": "같은 품목을 한 번 더 시도합니다."},
    {
        "command": "NEXT",
        "label": "다음",
        "description": "이 구멍을 건너뛰고 다음 구멍으로 갑니다. 주문은 부분 완료가 됩니다.",
    },
    {
        "command": "MANUAL_DONE",
        "label": "수동 처리 완료",
        "description": "손으로 끼웠으면 누르세요. 로봇이 확인한 뒤 이어 갑니다.",
    },
    {
        "command": "ABORT",
        "label": "주문 중단",
        "description": "주문을 끝내고 로봇을 HOME으로 보냅니다.",
    },
    {
        "command": "RESTOCK_DONE",
        "label": "보충 완료",
        "description": "자리를 채웠으면 누르세요. 그 자리를 다시 보고 이어 갑니다.",
    },
    {
        "command": "RESET",
        "label": "정지 해제",
        "description": (
            "화면 E‑STOP으로 멈춘 뒤에만 보입니다. 정지를 풀고 일반 버튼 창을 띄웁니다."
        ),
    },
)
#: 버튼 창 제목 (D11 6절 그림)
PROMPT_TITLE = "관리자 확인 필요"
#: 확인란 문구 (D11 6절 그림)
AREA_CLEAR_CHECK = "작업 영역에 사람이 없음을 확인했습니다"
#: allowed 가 비어 왔을 때 버튼 대신 보이는 문구 (D11 6.2, D10 6.1)
PENDANT_MESSAGE = "티칭 펜던트에서 로봇 오류를 해제하세요."
#: 다른 화면이 먼저 눌러 창이 닫힐 때 잠깐 보이는 문구 (D11 6.2)
HANDLED_ELSEWHERE = "다른 화면에서 처리했습니다."

# ---------------- 재고 화면 (D11 7.1 ~ 7.3) ----------------
#: SlotStock.level 이름 → 수준 글자와 색 (D11 7.1)
STOCK_LEVEL_TEXT: dict[str, dict[str, str]] = {
    "OK": {"text": "정상", "color": ""},
    "WARN": {"text": "경고", "color": "yellow"},
    "CRITICAL": {"text": "위험", "color": "red"},
    "EMPTY": {"text": "비었음", "color": "red"},
    "UNKNOWN": {"text": "확인 전", "color": "gray"},
}
#: SlotStock.source → 출처 글자 (D11 7.1)
SOURCE_TEXT: dict[str, str] = {
    "scan": "재고파악",
    "pick": "집으러 감",
    "pick_minus_one": "집은 뒤 계산",
}
#: 맨 위 블록 칸 (D11 7.1). {item} 은 인식한 품목 이름
TOP_MATCH = "일치"
TOP_MISMATCH = "다름 ({item})"
#: 어긋남 칸에서 기울었을 때 (D11 7.1)
TILTED = "기울어짐"
#: RequestInventoryScan 응답 코드 → 메시지 (D11 7.2). 404는 reason 을 그대로 보인다
SCAN_REPLY: dict[int, str] = {
    int(ResultCode.OK): "재고파악을 시작합니다.",
    int(ResultCode.BUSY): "작업 중이라 재고파악을 할 수 없습니다.",
    int(ResultCode.NOT_ALLOWED_NOW): "{reason}",
}
#: 셀 상태 이름 → 표 위 보충 안내 문구와 색 (D11 7.3, FR-208). {slot} 은 빈 자리 이름
RESTOCK_GUIDE: dict[str, dict[str, str]] = {
    "RUNNING": {"text": "로봇이 움직이는 중입니다. 지금은 보충하지 마세요.", "color": "red"},
    "SCANNING_INVENTORY": {
        "text": "로봇이 움직이는 중입니다. 지금은 보충하지 마세요.",
        "color": "red",
    },
    "WAITING_RESTOCK": {
        "text": "{slot} 자리를 채운 뒤 버튼 창의 [보충 완료]를 누르세요.",
        "color": "yellow",
    },
    "IDLE": {"text": "보충한 뒤에는 [재고파악]을 눌러 주세요.", "color": ""},
    "WAITING_OPERATOR": {
        "text": "로봇이 멈춰 있습니다. 보충은 버튼 창을 처리한 뒤에 하세요.",
        "color": "",
    },
    # DONE, ABORTED 는 곧 IDLE 로 넘어가는 짧은 상태라 문구를 두지 않는다 (제안)
    "DONE": {"text": "", "color": ""},
    "ABORTED": {"text": "", "color": ""},
}
#: 재고파악 확인란 문구 (D11 7절 그림)
SCAN_AREA_CHECK = "작업 영역에 사람 없음"
#: [재고파악] 을 막았을 때 적는 이유 (D11 3.3, 문구는 제안)
SCAN_BLOCKED = "지금은 재고파악을 할 수 없습니다 (셀 상태: {state})."
SCAN_NEED_CHECK = "작업 영역에 사람이 없는지 확인하고 체크해 주세요."

# ---------------- 기록 화면 (D11 8.1) ----------------
#: 주문 결과 이름 → 화면 글자
RESULT_TEXT: dict[str, str] = {
    "COMPLETE": "완료",
    "PARTIAL": "부분 완료",
    "ABORTED": "중단",
    "FAILED": "실패",
}
#: 수동 처리 구멍이 있을 때 결과 글자 뒤에 붙인다. 예: "완료 (수동 1)"
RESULT_MANUAL_SUFFIX = " (수동 {n})"
#: order_holes.status → 주문 상세의 구멍 상태 글자 (D11 5.1 의 완료, 건너뜀, 수동, 문제)
HOLE_STATUS_TEXT: dict[str, str] = {
    "DONE": "완료",
    "SKIPPED": "건너뜀",
    "MANUAL": "수동",
    "FAILED": "문제",
}

# ---------------- 화면 E-STOP (D11 3.2, 문구는 제안) ----------------
ESTOP_SENT = "정지 명령을 보냈습니다. 버튼 창의 [정지 해제]로 풉니다."
ESTOP_FAILED = "정지 명령이 전달되지 않았습니다: {reason} 로봇 비상정지 버튼을 누르세요."

# ---------------- 색 견본 (D11 4.1 '색 이름과 색 견본') ----------------
#: products.yaml 의 color → 화면에 칠할 색 (CSS 색 값, 제안)
COLOR_SWATCH: dict[str, str] = {
    "yellow": "#f2c21a",
    "orange": "#f08a24",
    "purple": "#8e4ec6",
    "red": "#d93a2b",
    "blue": "#2f6fde",
    "green": "#2e9d57",
}


# ---------------- 문구 채우기 ----------------
def format_text(template: str, **values: Any) -> str:
    """문구의 {이름} 자리를 값으로 채운다. 값이 없는 자리는 그대로 둔다.

    [주의] str.format 을 쓰지 않는다. reason 같은 값 안에 { } 가 들어 있어도 깨지지 않게
           하려는 것이다. JS 의 KD.fmt() 와 같은 규칙이다.
    """
    text = template
    for key, value in values.items():
        text = text.replace("{" + key + "}", str(value))
    return text


def screen_size_text(text: str) -> str:
    """화면에서는 1x2 를 2×1 로 쓴다 (D03 용어, D11 4.1). 품목 이름에도 그대로 쓴다.

    [반환] 예: "1x2 보라" → "2×1 보라". 1x1, 2x2 는 그대로다.
    """
    return text.replace("1x2", "2×1")


def with_object_particle(word: str) -> str:
    """낱말 뒤에 목적격 조사 '을' 또는 '를' 을 붙인다.

    [반환] 예: "1x1 보라" → "1x1 보라를", "1x1 노랑" → "1x1 노랑을"
    [주의] 마지막 글자가 한글이고 받침이 있으면 '을', 아니면 '를' 이다. 한글 한 글자는
           (코드 − 0xAC00) % 28 이 0이면 받침이 없다.
    """
    if not word:
        return word
    last = ord(word[-1])
    has_final = 0xAC00 <= last <= 0xD7A3 and (last - 0xAC00) % 28 != 0
    return word + ("을" if has_final else "를")


def order_reply_message(code: int, order_id: str = "", reason: str = "") -> str:
    """SubmitOrder 응답 하나를 주문 화면 메시지로 바꾼다 (D11 4.3).

    [인자] code: ResultCode 숫자. 표에 없는 코드(206 응답 없음 포함)는 NO_REPLY 로 본다
    [근거] 시험 GT-2
    """
    template = ORDER_REPLY.get(int(code), NO_REPLY)
    return format_text(template, order_id=order_id, reason=reason)


def scan_reply_message(code: int, reason: str = "") -> str:
    """RequestInventoryScan 응답 하나를 재고 화면 메시지로 바꾼다 (D11 7.2)."""
    template = SCAN_REPLY.get(int(code), NO_REPLY)
    return format_text(template, reason=reason)


def result_text(result: str, n_manual: int = 0) -> str:
    """주문 결과 글자를 만든다. 수동 처리 구멍이 있으면 "완료 (수동 1)" 처럼 붙인다."""
    text = RESULT_TEXT.get(result, result)
    if n_manual > 0:
        text += format_text(RESULT_MANUAL_SUFFIX, n=n_manual)
    return text


def all_texts() -> dict[str, Any]:
    """화면에 내려줄 문구 표 전체 (GET /api/config 의 "texts").

    [주의] JSON 으로 보내므로 숫자 키는 문자열이 된다 (ORDER_REPLY["402"]).
    """
    return {
        "state": STATE_TEXT,
        "phase_names": list(PHASE_NAMES),
        "step_names": STEP_NAMES,
        "level": LEVEL_TEXT,
        "order_reply": {str(k): v for k, v in ORDER_REPLY.items()},
        "no_reply": NO_REPLY,
        "shortage_warning": SHORTAGE_WARNING,
        "stock_unknown": STOCK_UNKNOWN,
        "order_blocked": ORDER_BLOCKED,
        "order_incomplete": ORDER_INCOMPLETE,
        "buttons": list(BUTTONS),
        "prompt_title": PROMPT_TITLE,
        "area_clear_check": AREA_CLEAR_CHECK,
        "pendant_message": PENDANT_MESSAGE,
        "handled_elsewhere": HANDLED_ELSEWHERE,
        "stock_level": STOCK_LEVEL_TEXT,
        "source": SOURCE_TEXT,
        "top_match": TOP_MATCH,
        "top_mismatch": TOP_MISMATCH,
        "tilted": TILTED,
        "scan_reply": {str(k): v for k, v in SCAN_REPLY.items()},
        "restock_guide": RESTOCK_GUIDE,
        "scan_area_check": SCAN_AREA_CHECK,
        "scan_blocked": SCAN_BLOCKED,
        "scan_need_check": SCAN_NEED_CHECK,
        "result": RESULT_TEXT,
        "result_manual_suffix": RESULT_MANUAL_SUFFIX,
        "hole_status": HOLE_STATUS_TEXT,
        "estop_sent": ESTOP_SENT,
        "estop_failed": ESTOP_FAILED,
        "color_swatch": COLOR_SWATCH,
    }
