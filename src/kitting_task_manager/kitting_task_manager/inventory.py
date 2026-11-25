"""
==============================================================================
inventory.py
자리마다 재고 하나를 들고, 개수와 경고 단계를 계산한다.

재고는 카메라 관찰을 기준으로 한다. A는 높이와 EMPTY·UNKNOWN만 알려 주고,
경고 단계(warn_at, critical_at)는 C가 여기서 계산한다 (D08 4.4).
값이 바뀌면 node.py 가 /inventory/state 로 전체 자리를 실어 발행한다.

[호출] node.py 와 tree — 재고파악 결과, 집으러 가며 관찰, 집은 뒤 재관찰 때
[근거] D10 7절, D07 5.1(SlotStock), FR-201~207, 시험 PT-6
[설계서와의 차이]
    1) count_from_height 의 세 번째 인자가 stack_height_mm 가 아니라 stack_height_m 다.
       설정 값은 읽을 때 한 번 SI로 바꾼다는 규칙(CONVENTIONS 3절)을 따랐다.
    2) 노드를 다시 켜면 모든 자리를 UNKNOWN 으로 시작한다 (D10 7.3, 제안 그대로).
==============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from kitting_task_manager.codes import (
    SOURCE_PICK,
    SOURCE_PICK_MINUS_ONE,
    EventLevel,
    StockLevel,
)
from kitting_task_manager.config import Product

#: 높이로 센 개수가 정수에서 이만큼 넘게 벗어나면 그 자리를 UNKNOWN 으로 둔다 (개).
#: task.yaml 에는 이 키가 없다 (D10 9.3). 높이로 세는 계산에만 쓰는 값이라 여기에 둔다 (제안)
COUNT_FRACTION_TOL = 0.3


# ---------------- 개수와 수준 계산 (D10 7.1, 7.2) ----------------
def count_from_height(
    top_height_m: float, floor_z_m: float, stack_height_m: float
) -> tuple[int, float]:
    """더미 맨 위 높이에서 개수를 구한다.

    [인자] top_height_m: 맨 위 블록 윗면 높이 (m, base_link z)
           floor_z_m: 자리 바닥 높이 (m). cell.yaml slots.<자리>.floor_z_m
           stack_height_m: 한 개의 높이 (m). 1x1·1x2는 0.025, 2x2는 0.050
    [반환] (개수, 정수에서 벗어난 정도). 벗어난 정도가 크면 높이를 믿을 수 없다는 뜻이다
    [근거] 2x2는 50 mm면 1개, 100 mm면 2개 (11/19 확정, V8)
    """
    n = (top_height_m - floor_z_m) / stack_height_m
    count = max(0, round(n))  # 바닥보다 낮게 재져도 음수 개수는 없다
    return count, abs(n - round(n))


def level_for(count: int, warn_at: int, critical_at: int) -> StockLevel:
    """개수에서 경고 단계를 정한다 (개수 기준, 11/23 확정).

    [반환] count > warn_at → OK, critical_at < count ≤ warn_at → WARN,
           0 < count ≤ critical_at → CRITICAL, 0 → EMPTY
    [주의] 기준은 비율이 아니라 products.yaml 의 개수(warn_at, critical_at)다.
           자리 최대가 4개(2x2는 2개)라 비율 20 %는 1개도 되지 않기 때문이다.
    """
    if count <= 0:
        return StockLevel.EMPTY
    if count <= critical_at:
        return StockLevel.CRITICAL
    if count <= warn_at:
        return StockLevel.WARN
    return StockLevel.OK


# ---------------- 재고 표 ----------------
@dataclass
class SlotRecord:
    """자리 하나의 재고. 필드는 msg/SlotStock.msg 와 같다."""

    slot_id: str
    item_code: str
    #: 남은 개수. level 이 UNKNOWN 이면 믿을 수 없는 값이다
    count: int
    capacity: int
    #: StockLevel 값
    level: int
    #: 맨 위 높이 (m)
    top_height_m: float = 0.0
    #: 맨 위 블록이 그 자리 품목과 같은지
    item_matches: bool = True
    #: 다르면 인식한 품목 코드
    detected_item: str = ""
    #: 맨 위 블록이 자리 중심에서 어긋난 거리 (mm — D07의 단위 예외 필드)
    offset_mm: float = 0.0
    tilted: bool = False
    #: 잰 시각 (s, ROS 시간). 한 번도 재지 않았으면 0
    measured_at: float = 0.0
    #: "scan" | "pick" | "pick_minus_one" | "" (관찰 전)
    source: str = ""


@dataclass(frozen=True)
class StockNotice:
    """재고 때문에 내야 할 이벤트 하나. node.py 가 TaskEvent 로 바꿔 발행한다."""

    #: EventLevel.WARN 또는 CRITICAL
    level: int
    #: 예: "1x2 보라 (S7) 남은 개수 1/4" (FR-203: 메시지마다 남은 개수)
    text: str
    #: 그 품목이 위험 단계에 처음 들어설 때만 True (D07 5.2, 11/18 확정)
    popup: bool
    slot_id: str


class InventoryTable:
    """자리별 SlotRecord 를 들고 관찰 결과로 고쳐 간다."""

    def __init__(
        self,
        products: Mapping[str, Product],
        floor_z_m: Mapping[str, float],
        fraction_tol: float = COUNT_FRACTION_TOL,
    ) -> None:
        """
        [인자] products: item_code → Product (products.yaml)
               floor_z_m: slot_id → 자리 바닥 높이 (m). 실측 전 null 처리는 node.py 가 한다
               fraction_tol: 개수가 정수에서 이만큼 넘게 벗어나면 UNKNOWN
                             (기본 COUNT_FRACTION_TOL)
        """
        self._floor_z_m = dict(floor_z_m)
        self._fraction_tol = fraction_tol
        #: slot_id → 그 자리에 두는 품목
        self._product_of_slot = {p.slot_id: p for p in products.values()}
        #: slot_id → 재고. 시작할 때는 모두 UNKNOWN 이고 시작 재고파악이 채운다 (D10 7.3)
        self._slots: dict[str, SlotRecord] = {
            slot_id: SlotRecord(
                slot_id=slot_id,
                item_code=p.item_code,
                count=0,
                capacity=p.capacity,
                level=int(StockLevel.UNKNOWN),
            )
            for slot_id, p in sorted(self._product_of_slot.items())
        }
        #: 지금 위험 단계(CRITICAL, EMPTY)에 있어 팝업을 이미 띄운 자리.
        #: 보충으로 OK·WARN 이 되면 빠지고, 다시 내려오면 다시 띄운다 (D10 7.4, 제안)
        self._popup_shown: set[str] = set()

    # ---------------- 읽기 ----------------
    def records(self) -> list[SlotRecord]:
        """모든 자리의 재고를 slot_id 순서로 돌려준다 (/inventory/state 는 항상 전체를 싣는다)."""
        return [self._slots[slot_id] for slot_id in sorted(self._slots)]

    def record(self, slot_id: str) -> SlotRecord:
        """자리 하나의 재고. 없는 자리면 KeyError."""
        return self._slots[slot_id]

    def last_counts(self) -> dict[str, int | None]:
        """item_code → 마지막 관찰 개수. UNKNOWN 이면 None.

        [호출] validate.validate_order 의 last_counts 인자 (D10 3.1의 6번)
        """
        return {
            rec.item_code: (None if rec.level == StockLevel.UNKNOWN else rec.count)
            for rec in self._slots.values()
        }

    def unknown_slots(self) -> list[str]:
        """level 이 UNKNOWN 인 자리. 재고파악에서 SLOT_VIEW 로 다시 볼 자리다 (D10 7.5)."""
        return [r.slot_id for r in self.records() if r.level == StockLevel.UNKNOWN]

    # ---------------- 쓰기 ----------------
    def observe(
        self,
        slot_id: str,
        *,
        top_height_m: float,
        source: str,
        now: float,
        tilted: bool = False,
        item_matches: bool = True,
        detected_item: str = "",
        offset_mm: float = 0.0,
    ) -> list[StockNotice]:
        """관찰한 높이로 그 자리의 개수와 수준을 다시 계산한다.

        [호출] 재고파악(EstimateStock), 집으러 가며 관찰(DetectBlock), 보충 뒤 재관찰
        [인자] source: codes.SOURCE_SCAN | SOURCE_PICK
               now: 잰 시각 (s, ROS 시간)
        [반환] 수준이 바뀌어 내야 할 이벤트 (없으면 빈 리스트)
        [순서] 1) 높이로 개수 계산
               2) 믿을 수 없으면(정수에서 많이 벗어남, 기울어짐, 다른 품목) UNKNOWN
               3) capacity 보다 많으면 capacity 로 자름 (WARN, 제안)
               4) 수준이 바뀌었으면 알림을 만든다
        """
        rec = self._slots[slot_id]
        product = self._product_of_slot[slot_id]
        count, off = count_from_height(
            top_height_m, self._floor_z_m[slot_id], product.stack_height_m
        )
        notices: list[StockNotice] = []
        if count > product.capacity:
            notices.append(
                StockNotice(
                    int(EventLevel.WARN),
                    f"{product.name} ({slot_id}) 개수 {count}가 최대 {product.capacity}를 넘습니다",
                    False,
                    slot_id,
                )
            )
            count = product.capacity
        trusted = off < self._fraction_tol and not tilted and item_matches
        level = level_for(count, product.warn_at, product.critical_at)
        new_level = int(level) if trusted else int(StockLevel.UNKNOWN)

        rec.count = count
        rec.top_height_m = top_height_m
        rec.tilted = tilted
        rec.item_matches = item_matches
        rec.detected_item = detected_item
        rec.offset_mm = offset_mm
        rec.measured_at = now
        rec.source = source
        notices += self._set_level(rec, new_level)
        return notices

    def minus_one(self, slot_id: str, *, top_height_m: float, now: float) -> list[StockNotice]:
        """재관찰을 통과했을 때: 이전 개수에서 1을 뺀다 (D10 7.3, FR-202).

        [주의] 이전 수준이 UNKNOWN 이면 뺄 기준이 없으므로 재관찰 높이로 다시 계산하고
               source 는 "pick" 으로 둔다 (제안).
        """
        rec = self._slots[slot_id]
        if rec.level == StockLevel.UNKNOWN:
            return self.observe(slot_id, top_height_m=top_height_m, source=SOURCE_PICK, now=now)
        product = self._product_of_slot[slot_id]
        rec.count = max(0, rec.count - 1)
        rec.top_height_m = top_height_m
        rec.measured_at = now
        rec.source = SOURCE_PICK_MINUS_ONE
        return self._set_level(rec, int(level_for(rec.count, product.warn_at, product.critical_at)))

    def mark_unknown(self, slot_id: str, *, now: float, detected_item: str = "") -> None:
        """그 자리를 UNKNOWN 으로 둔다 (가려짐, 측정 실패, 다른 품목이 쌓임).

        [주의] 알림은 만들지 않는다. 이유에 맞는 WARN 이벤트는 부르는 쪽이 낸다.
        """
        rec = self._slots[slot_id]
        rec.level = int(StockLevel.UNKNOWN)
        rec.item_matches = not detected_item
        rec.detected_item = detected_item
        rec.measured_at = now

    # ---------------- 경고와 팝업 (D10 7.4) ----------------
    def _set_level(self, rec: SlotRecord, new_level: int) -> list[StockNotice]:
        """수준을 바꾸고, 바뀌었을 때만 알림을 만든다 (11/18 확정).

        [반환] WARN 이 되면 WARN, CRITICAL 이나 EMPTY 가 되면 CRITICAL 알림.
               OK·UNKNOWN 으로 바뀔 때는 알림이 없다
        """
        old_level = rec.level
        rec.level = new_level
        danger = (StockLevel.CRITICAL, StockLevel.EMPTY)
        if new_level not in danger:
            # 위험 단계를 벗어났으면 다음에 다시 팝업을 띄울 수 있게 한다.
            # discard: 집합에 없어도 오류 없이 지나간다.
            if new_level in (StockLevel.OK, StockLevel.WARN):
                self._popup_shown.discard(rec.slot_id)
        if new_level == old_level:
            return []
        product = self._product_of_slot[rec.slot_id]
        text = f"{product.name} ({rec.slot_id}) 남은 개수 {rec.count}/{rec.capacity}"
        if new_level == StockLevel.WARN:
            return [StockNotice(int(EventLevel.WARN), text, False, rec.slot_id)]
        if new_level in danger:
            popup = rec.slot_id not in self._popup_shown
            self._popup_shown.add(rec.slot_id)
            return [StockNotice(int(EventLevel.CRITICAL), text, popup, rec.slot_id)]
        return []
