"""
==============================================================================
test_order_form.py
주문 화면의 선택 제한(GT-1)과 화면 문구(GT-2 등)의 시험이다. ROS 없이 돌아간다.

[사용] cd src/kitting_dashboard && python3 -m pytest test/test_order_form.py -q
[근거] D11 4.1~4.3, 3.2, 6.1, 7.2, 8.1 / D11 10절 GT-1·GT-2
[주의] GT-1, GT-2의 본 시험은 mode:=fake 로 화면을 띄워 눈으로 보는 것이다 (M3).
       여기서는 같은 규칙과 문구를 Python 쪽에서 확인한다. 화면(order.js)은 이 규칙을
       같은 이름의 함수로 따른다.
==============================================================================
"""

import pytest

from kitting_dashboard import order_form as of
from kitting_dashboard import texts
from kitting_dashboard.codes import ALL_COMMANDS


def _slot(item_code, count, capacity=4, level="OK"):
    """재고표의 자리 하나 (화면이 쓰는 키만)."""
    return {"item_code": item_code, "count": count, "capacity": capacity, "level_name": level}


def _basic_items(ui, **override):
    """BASIC 상자의 모든 구멍에 첫 번째 품목을 고른 주문. override 로 구멍별 품목을 바꾼다."""
    items = []
    for hole in ui.boxes["BASIC"]["holes"]:
        code = override.get(f"h{hole['hole_index']}", hole["choices"][0])
        items.append({"hole_index": hole["hole_index"], "item_code": code})
    return items


# ---------------- GT-1 선택 제한 (D11 4.1) ----------------
def test_gt1_choices_are_only_the_hole_size(ui) -> None:
    """GT-1: 품목 목록에는 그 구멍 크기의 품목만 있다 (FR-102)."""
    assert of.choices_for_hole("2x2", ui.products) == ["2x2_red", "2x2_blue", "2x2_green"]
    for box in ui.boxes.values():
        for hole in box["holes"]:
            assert hole["choices"], hole
            assert all(code.startswith(hole["hole_size"] + "_") for code in hole["choices"])


def test_gt1_empty_item_cannot_be_selected() -> None:
    """GT-1: EMPTY 품목은 고를 수 없고, UNKNOWN 과 재고표가 없을 때는 고를 수 있다."""
    assert of.is_selectable(_slot("1x1_orange", 0, level="EMPTY")) is False
    assert of.is_selectable(_slot("2x2_blue", 0, 2, "UNKNOWN")) is True
    assert of.is_selectable(_slot("1x1_purple", 1, level="CRITICAL")) is True
    assert of.is_selectable(None) is True


def test_remaining_text() -> None:
    """D11 4.1: 남은 개수는 "3/4", UNKNOWN 은 "확인 전" 이다."""
    assert of.remaining_text(_slot("1x1_yellow", 3)) == "3/4"
    assert of.remaining_text(_slot("2x2_blue", 0, 2, "UNKNOWN")) == "확인 전"
    assert of.remaining_text(None) == "확인 전"


def test_gt1_order_ok_only_when_idle_and_complete(ui) -> None:
    """GT-1: 모든 구멍을 고르고 셀 상태가 IDLE 일 때만 [주문 넣기] 를 누를 수 있다."""
    items = _basic_items(ui)
    assert of.check_order("BASIC", items, ui, None, "IDLE").ok is True

    busy = of.check_order("BASIC", items, ui, None, "RUNNING")
    assert busy.ok is False and "작업 중" in busy.errors[0]  # 이유를 적는다 (FR-104)
    assert of.check_order("BASIC", items, ui, None, None).ok is False  # 상태를 아직 모름

    partial = of.check_order("BASIC", items[:-1], ui, None, "IDLE")
    assert partial.ok is False and partial.bad_holes == [8]
    assert texts.ORDER_INCOMPLETE in partial.errors


def test_gt1_wrong_size_and_empty_are_blocked(ui) -> None:
    """GT-1: 크기가 다른 품목과 재고 0인 품목은 화면이 먼저 막는다 (D11 4.2)."""
    wrong = of.check_order("BASIC", _basic_items(ui, h0="1x1_yellow"), ui, None, "IDLE")
    assert wrong.ok is False and wrong.bad_holes == [0]

    slots = [_slot("1x1_orange", 0, level="EMPTY")]
    empty = of.check_order("BASIC", _basic_items(ui, h1="1x1_orange"), ui, slots, "IDLE")
    assert empty.ok is False and empty.bad_holes == [1]
    assert of.check_order("NONE", [], ui, None, "IDLE").ok is False  # 없는 키트


def test_shortage_is_warning_not_error(ui) -> None:
    """D11 4.2: 고른 합계가 남은 개수보다 많으면 주문은 넣게 두고 경고만 보인다."""
    items = _basic_items(ui, h1="1x1_purple", h2="1x1_purple")
    slots = [_slot("1x1_purple", 1, level="CRITICAL"), _slot("1x1_yellow", 4)]
    check = of.check_order("BASIC", items, ui, slots, "IDLE")
    assert check.ok is True
    assert check.warnings == [
        "1x1 보라를 2개 골랐지만 남은 개수는 1개입니다. 작업 중 보충이 필요할 수 있습니다."
    ]
    # 개수를 모르는 품목(UNKNOWN)은 경고하지 않는다
    unknown = [_slot("1x1_purple", 0, level="UNKNOWN")]
    assert of.check_order("BASIC", items, ui, unknown, "IDLE").warnings == []


def test_screen_writes_1x2_as_2x1(ui) -> None:
    """D11 4.1: 화면에서는 1x2 를 2×1 로 쓴다. 경고 문장의 품목 이름도 같다."""
    assert texts.screen_size_text("1x2 주황") == "2×1 주황"
    assert texts.screen_size_text("1x1 노랑") == "1x1 노랑"
    items = _basic_items(ui, h3="1x2_orange", h6="1x2_orange")
    warnings = of.shortage_warnings(items, ui, [_slot("1x2_orange", 1)])
    assert warnings[0].startswith("2×1 주황을 2개 골랐지만")  # 받침이 있으면 '을'


# ---------------- GT-2 주문 응답 메시지 (D11 4.3) ----------------
@pytest.mark.parametrize(
    "code, order_id, reason, expected",
    [
        (0, "ORD-0008", "", "주문 ORD-0008을 받았습니다. 작업을 시작합니다."),
        (
            401,
            "",
            "구멍 0에 1x1을 넣을 수 없음",
            "주문을 받을 수 없습니다: 구멍 0에 1x1을 넣을 수 없음",
        ),
        (
            402,
            "",
            "1x1 주황 (S3)",
            "재고가 없는 품목이 있습니다: 1x1 주황 (S3). "
            "보충하고 재고파악을 하거나 다른 색을 고르세요.",
        ),
        (403, "", "", "지금은 주문을 받을 수 없습니다. 진행 중인 작업이 끝난 뒤 다시 넣으세요."),
        (206, "", "응답 없음", "서버가 응답하지 않습니다. 잠시 뒤 다시 누르세요."),
    ],
)
def test_gt2_order_reply_messages(code, order_id, reason, expected) -> None:
    """GT-2: 응답 코드별 메시지가 D11 4.3 표와 글자 그대로 같다."""
    assert texts.order_reply_message(code, order_id, reason) == expected


def test_scan_reply_messages() -> None:
    """D11 7.2: 재고파악 응답 메시지. 404는 reason 을 그대로 보인다."""
    assert texts.scan_reply_message(0) == "재고파악을 시작합니다."
    assert texts.scan_reply_message(403) == "작업 중이라 재고파악을 할 수 없습니다."
    assert texts.scan_reply_message(404, "로봇 오류가 남아 있습니다") == "로봇 오류가 남아 있습니다"
    assert texts.scan_reply_message(206) == texts.NO_REPLY


# ---------------- 문구 표 (D11 3.2, 5.2, 6.1, 7.1, 7.3, 8.1) ----------------
def test_state_texts_match_spec() -> None:
    """D11 3.2: 셀 상태 일곱 가지의 화면 글자와 색."""
    expected = {
        "IDLE": ("대기", "gray"),
        "RUNNING": ("작업 중", "blue"),
        "WAITING_OPERATOR": ("관리자 확인 필요", "red"),
        "WAITING_RESTOCK": ("보충 필요", "yellow"),
        "SCANNING_INVENTORY": ("재고파악 중", "blue"),
        "DONE": ("완료", "green"),
        "ABORTED": ("중단됨", "gray"),
    }
    assert {k: (v["text"], v["color"]) for k, v in texts.STATE_TEXT.items()} == expected


def test_phase_and_step_names_match_spec() -> None:
    """D11 5.2: phase 0~8 과 step 여섯 가지의 화면 말."""
    assert len(texts.PHASE_NAMES) == 9
    assert texts.PHASE_NAMES[0] == "자가 점검" and texts.PHASE_NAMES[5] == "로봇 작업"
    assert texts.PHASE_NAMES[8] == "기록"
    assert texts.STEP_NAMES["transit_check"] == "이송 중 확인"
    assert set(texts.STEP_NAMES) == {
        "observe_slot",
        "pick",
        "reobserve",
        "transit_check",
        "place",
        "post_insert_check",
    }


def test_gt3_buttons_order_and_labels() -> None:
    """GT-3: 버튼 여섯 가지의 순서와 이름이 D11 6.1 표와 같다 (allowed 를 이 순서로 보인다)."""
    assert [b["command"] for b in texts.BUTTONS] == list(ALL_COMMANDS)
    assert [b["label"] for b in texts.BUTTONS] == [
        "재시도",
        "다음",
        "수동 처리 완료",
        "주문 중단",
        "보충 완료",
        "정지 해제",
    ]
    assert texts.PENDANT_MESSAGE == "티칭 펜던트에서 로봇 오류를 해제하세요."
    assert texts.HANDLED_ELSEWHERE == "다른 화면에서 처리했습니다."


def test_inventory_and_result_texts() -> None:
    """D11 7.1·7.3·8.1: 수준, 출처, 보충 안내, 결과 글자."""
    assert [texts.STOCK_LEVEL_TEXT[k]["text"] for k in ("OK", "WARN", "CRITICAL", "EMPTY")] == [
        "정상",
        "경고",
        "위험",
        "비었음",
    ]
    assert texts.STOCK_LEVEL_TEXT["UNKNOWN"] == {"text": "확인 전", "color": "gray"}
    assert texts.SOURCE_TEXT == {
        "scan": "재고파악",
        "pick": "집으러 감",
        "pick_minus_one": "집은 뒤 계산",
    }
    guide = texts.RESTOCK_GUIDE
    assert guide["RUNNING"]["text"] == guide["SCANNING_INVENTORY"]["text"]
    assert guide["RUNNING"]["color"] == "red"
    assert texts.format_text(guide["WAITING_RESTOCK"]["text"], slot="S3") == (
        "S3 자리를 채운 뒤 버튼 창의 [보충 완료]를 누르세요."
    )
    assert texts.result_text("COMPLETE") == "완료"
    assert texts.result_text("COMPLETE", 1) == "완료 (수동 1)"
    assert texts.result_text("PARTIAL") == "부분 완료"
    assert (texts.result_text("ABORTED"), texts.result_text("FAILED")) == ("중단", "실패")


def test_format_text_keeps_braces_in_values() -> None:
    """reason 안에 { } 가 들어 있어도 문구 채우기가 깨지지 않는다."""
    assert texts.format_text("이유: {reason}", reason="{slot} 없음") == "이유: {slot} 없음"


def test_all_texts_is_json_ready() -> None:
    """화면에 내려줄 문구 표는 JSON 으로 바꿀 수 있고 숫자 키는 문자열이다."""
    import json

    data = json.loads(json.dumps(texts.all_texts(), ensure_ascii=False))
    assert data["order_reply"]["402"].startswith("재고가 없는 품목이 있습니다")
    assert data["buttons"][5]["command"] == "RESET"
