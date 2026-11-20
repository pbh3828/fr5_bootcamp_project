"""
==============================================================================
order_form.py
주문 화면의 선택 제한과 경고 규칙이다 (GUI 설계서 4절).

화면(static/js/order.js)이 같은 규칙으로 버튼과 목록을 막는다. 이 파일은 그 규칙을
Python 으로 한 번 더 적어 둔 것으로, 두 가지에 쓴다.
  1) pytest 로 규칙 자체를 시험한다 (GT-1). JS 는 브라우저 없이는 시험하기 어렵다.
  2) 서버가 주문 요청을 C에 넘기기 전에 check_order() 로 한 번 본다. 화면이 막았어야 할
     주문이 오면 '화면과 설정 파일이 어긋났다'는 경고 로그를 남긴다 (D11 4.2).

[!] 이 파일은 주문을 거부하지 않는다. 받을지 말지는 C(kitting_task_manager)가 정하고,
    거부한 주문은 C가 WARN 이벤트로 남긴다 (D11 4.2, D10 3.1). 서버가 먼저 막으면 그
    기록이 빠진다.
[사용] check = check_order("BASIC", items, ui, slots, "IDLE")
[근거] D11 4.1(요소와 동작), 4.2(확인과 경고), 3.3(IDLE 이 아니면 막음),
       FR-101~104, 시험 GT-1
[설계서와의 차이] 없음. 규칙을 고칠 때는 order.js 의 같은 이름 함수도 함께 고친다.
==============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from kitting_dashboard import texts
from kitting_dashboard.config import UiConfig


@dataclass
class FormCheck:
    """check_order() 의 답."""

    #: [주문 넣기] 를 누를 수 있나. errors 가 비었을 때만 True
    ok: bool = True
    #: 누를 수 없는 이유 (빨강). 화면 메시지 줄에 적는다
    errors: list[str] = field(default_factory=list)
    #: 넣을 수는 있지만 알려 줄 것 (노랑). 예: 남은 개수보다 많이 고름
    warnings: list[str] = field(default_factory=list)
    #: 문제가 있는 구멍 번호 (빨간 테두리로 표시)
    bad_holes: list[int] = field(default_factory=list)


# ---------------- 선택 제한 (D11 4.1, FR-102) ----------------
def choices_for_hole(hole_size: str, products: Sequence[Mapping[str, Any]]) -> list[str]:
    """그 구멍 크기의 품목 코드만 돌려준다. 크기가 다른 품목은 목록에 없다 (FR-102)."""
    return [p["item_code"] for p in products if p["size"] == hole_size]


def is_selectable(slot: Mapping[str, Any] | None) -> bool:
    """그 품목을 고를 수 있나 (D11 4.1).

    [인자] slot: /inventory/state 에서 그 품목의 자리 (convert.slot_stock_to_dict).
           재고표를 아직 못 받았으면 None
    [반환] EMPTY(0개)만 고를 수 없다. UNKNOWN 과 재고표가 없을 때는 고를 수 있다.
           (한 번도 관찰하지 않은 품목은 C가 주문을 받는다, D07 6.4)
    """
    return slot is None or slot.get("level_name") != "EMPTY"


def remaining_text(slot: Mapping[str, Any] | None) -> str:
    """남은 개수 칸의 글자. 예: "3/4". UNKNOWN 이나 재고표가 없으면 "확인 전" (D11 4.1)."""
    if slot is None or slot.get("level_name") == "UNKNOWN":
        return texts.STOCK_UNKNOWN
    return f"{slot['count']}/{slot['capacity']}"


def slots_by_item(slots: Sequence[Mapping[str, Any]] | None) -> dict[str, Mapping[str, Any]]:
    """재고표를 품목 코드로 찾을 수 있게 사전으로 바꾼다 (품목 하나에 자리 하나, FR-201)."""
    return {s["item_code"]: s for s in (slots or [])}


# ---------------- 경고 (D11 4.2) ----------------
def shortage_warnings(
    items: Sequence[Mapping[str, Any]],
    ui: UiConfig,
    slots: Sequence[Mapping[str, Any]] | None,
) -> list[str]:
    """같은 품목을 고른 합계가 남은 개수보다 많으면 경고 문장을 만든다.

    [반환] 품목마다 한 문장. 예: "1x1 보라를 2개 골랐지만 남은 개수는 1개입니다. 작업 중
           보충이 필요할 수 있습니다."
    [주의] 주문은 넣을 수 있게 둔다. 개수를 모르는 품목(UNKNOWN)은 경고하지 않는다.
    """
    by_item = slots_by_item(slots)
    chosen: dict[str, int] = {}
    for item in items:
        code = item.get("item_code") or ""
        if code:
            chosen[code] = chosen.get(code, 0) + 1
    warnings = []
    for code, count in chosen.items():
        slot = by_item.get(code)
        if slot is None or slot.get("level_name") == "UNKNOWN":
            continue
        if count > int(slot["count"]):
            product = ui.product(code)
            name = texts.screen_size_text(product["name"] if product else code)
            warnings.append(
                texts.format_text(
                    texts.SHORTAGE_WARNING,
                    name_obj=texts.with_object_particle(name),
                    chosen=count,
                    count=int(slot["count"]),
                )
            )
    return warnings


# ---------------- 주문 넣기 전 확인 (D11 4.1, 3.3) ----------------
def check_order(
    box_type: str,
    items: Sequence[Mapping[str, Any]],
    ui: UiConfig,
    slots: Sequence[Mapping[str, Any]] | None,
    state_name: str | None,
) -> FormCheck:
    """화면이 [주문 넣기] 를 누르게 둘 주문인지 본다.

    [호출] 서버가 submit_order 요청을 C에 넘기기 직전 (어긋남 경고용), 그리고 시험 GT-1
    [인자] box_type: "BASIC" | "PREMIUM"
           items: [{"hole_index": 0, "item_code": "2x2_red"}, ...]
           ui: 설정 (구멍과 품목)
           slots: 마지막 /inventory/state 의 slots. 아직 없으면 None
           state_name: 마지막 /task/state 의 이름. 아직 없으면 None
    [반환] FormCheck. 규칙은 D11 4.1 이다:
           1) 셀 상태가 IDLE 일 때만 (FR-104)
           2) 모든 구멍을 골랐을 때만
           3) 구멍 크기와 품목 크기가 같아야 함 (FR-102)
           4) EMPTY 품목은 고를 수 없음
           5) 남은 개수보다 많이 고르면 경고만 (D11 4.2)
    """
    check = FormCheck()
    if state_name != "IDLE":
        shown = texts.STATE_TEXT.get(state_name or "", {}).get("text", state_name or "알 수 없음")
        check.errors.append(texts.format_text(texts.ORDER_BLOCKED, state=shown))
    box = ui.boxes.get(box_type)
    if box is None:
        check.errors.append(f"없는 키트입니다: {box_type}")
        check.ok = False
        return check

    by_hole = {int(i["hole_index"]): (i.get("item_code") or "") for i in items}
    by_item = slots_by_item(slots)
    incomplete = False
    for hole in box["holes"]:
        index = hole["hole_index"]
        code = by_hole.get(index, "")
        if not code:
            incomplete = True
            check.bad_holes.append(index)
        elif code not in hole["choices"]:
            check.errors.append(f"구멍 {index}({hole['hole_size']})에 맞지 않는 품목입니다: {code}")
            check.bad_holes.append(index)
        elif not is_selectable(by_item.get(code)):
            product = ui.product(code)
            name = texts.screen_size_text(product["name"] if product else code)
            check.errors.append(f"재고가 없는 품목입니다: {name}")
            check.bad_holes.append(index)
    extra = sorted(set(by_hole) - {h["hole_index"] for h in box["holes"]})
    if extra:
        check.errors.append(f"상자에 없는 구멍입니다: {extra}")
    if incomplete:
        check.errors.append(texts.ORDER_INCOMPLETE)
    check.warnings = shortage_warnings(items, ui, slots)
    check.ok = not check.errors
    return check
