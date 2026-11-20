"""
==============================================================================
validate.py
주문 접수 단계(01 주문 분석, 02 재고 확인, 03 가능 여부 판단)의 검사다.

SubmitOrder 콜백 안에서 끝나는 검사이며, 로봇은 움직이지 않는다. 거부된
주문은 IDLE에 머물고, 통과한 주문만 phase 4(순서 계획)로 넘어간다.

[호출] node.py 의 /order/submit 콜백
[순서] D10 3.1 표의 1~7을 차례로 확인하고 처음 걸린 곳에서 응답한다.
[근거] D10 3.1, D06 4.1, FR-102(크기 불일치 거부), FR-103(부족 알림), FR-104(작업 중 거부)
[설계서와의 차이] 없음
==============================================================================
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Mapping, Sequence

from kitting_task_manager.codes import ResultCode
from kitting_task_manager.config import KittingConfig
from kitting_task_manager.order import HoleJob


@dataclass
class OrderCheck:
    """주문 검사 결과."""

    #: 0 OK / 401 INVALID_ORDER / 402 STOCK_ZERO_AT_ORDER / 403 BUSY
    code: int
    #: 화면에 그대로 보일 한 줄. 통과면 ""
    reason: str = ""
    #: 통과했지만 알려야 할 일 (예: 중간에 보충이 필요할 수 있음). WARN 이벤트로 낸다
    warnings: list[str] = field(default_factory=list)
    #: 통과했을 때만 채운다. hole_index 순서의 구멍 작업
    holes: list[HoleJob] = field(default_factory=list)


def validate_order(
    *,
    cell_is_idle: bool,
    box_type: str,
    items: Sequence[tuple[int, str]],
    cfg: KittingConfig,
    last_counts: Mapping[str, int | None],
) -> OrderCheck:
    """주문 하나를 검사한다.

    [인자] cell_is_idle: 셀 상태가 IDLE인지
           box_type: "BASIC" | "PREMIUM"
           items: (hole_index, item_code) 목록. SubmitOrder.items 를 풀어 넘긴다
           last_counts: item_code → 마지막 관찰 개수. 관찰한 적 없으면 None (LEVEL_UNKNOWN)
    [반환] OrderCheck. code가 0일 때만 holes가 채워진다
    """
    # 1) 셀 상태가 IDLE (FR-104)
    if not cell_is_idle:
        return OrderCheck(ResultCode.BUSY, "지금은 작업 중이라 주문을 받을 수 없습니다")

    # 2) box_type이 boxes.yaml에 있음
    box = cfg.boxes.get(box_type)
    if box is None:
        return OrderCheck(ResultCode.INVALID_ORDER, f"'{box_type}'는 없는 키트 종류입니다")

    # 3) items 수가 구멍 수와 같고, hole_index가 0부터 빠짐없이 한 번씩 나옴
    indexes = sorted(index for index, _ in items)
    if indexes != list(range(len(box.holes))):
        return OrderCheck(
            ResultCode.INVALID_ORDER,
            f"{box_type}는 구멍 {len(box.holes)}개를 0번부터 한 번씩 모두 채워야 합니다",
        )

    # 4) 모든 item_code가 products.yaml에 있음
    for index, item_code in sorted(items):
        if item_code not in cfg.products:
            return OrderCheck(
                ResultCode.INVALID_ORDER, f"구멍 {index}: '{item_code}'는 없는 품목입니다"
            )

    # 5) 구멍마다 품목 크기가 hole_size와 같음 (FR-102)
    holes: list[HoleJob] = []
    for index, item_code in sorted(items):
        hole = box.holes[index]
        product = cfg.products[item_code]
        if product.size != hole.hole_size:
            return OrderCheck(
                ResultCode.INVALID_ORDER,
                f"구멍 {index}는 {hole.hole_size} 구멍인데 {item_code}를 골랐습니다",
            )
        holes.append(
            HoleJob(
                hole_index=index,
                hole_size=hole.hole_size,
                item_code=item_code,
                slot_id=product.slot_id,
            )
        )

    # 6) 필요한 품목의 마지막 관찰 개수가 0이 아님. 관찰한 적 없는 품목(None)은 통과
    #    Counter: 같은 값이 몇 번 나오는지 세어 주는 사전
    needed = Counter(item_code for _, item_code in items)
    for item_code in needed:
        if last_counts.get(item_code) == 0:
            name = cfg.products[item_code].name
            return OrderCheck(ResultCode.STOCK_ZERO_AT_ORDER, f"{name}의 재고가 없습니다")

    # 0보다 크지만 필요한 개수보다 적으면 주문은 받고 경고만 낸다 (FR-103).
    # 주문 중 자리가 비면 P1 보충 대기로 이어 가기 때문이다.
    warnings: list[str] = []
    for item_code, count_needed in needed.items():
        available = last_counts.get(item_code)
        if available is not None and available < count_needed:
            name = cfg.products[item_code].name
            warnings.append(
                f"{name}를 {count_needed}개 골랐지만 남은 개수는 {available}개입니다. "
                "작업 중 보충이 필요할 수 있습니다."
            )

    # 7) 통과. order_id 발급과 전이 5는 node.py 가 한다
    return OrderCheck(ResultCode.OK, warnings=warnings, holes=holes)
