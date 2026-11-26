"""
==============================================================================
scenario.py
가짜 시나리오 파일을 읽고, 가짜 세계의 상태를 들고 있는 순수 Python 모듈이다.

[하는 일]
  - kitting_bringup/fake_scenarios/<이름>.yaml을 읽어 Scenario로 만든다.
  - Scenario와 설정(FakeConfig)으로 가짜 세계(World)를 만든다.
    World = 자리 안에 펼쳐 둔 블록(겹친 것 포함), 상자가 있는 곳(상자 대기 자리·손·지그),
            상자 구멍에 든 블록, 상자 위에 떨어진 블록, 그리퍼가 든 블록, NG 트레이,
            로봇이 마지막으로 도착한 자세.
  - 집기·놓기 같은 변화를 World에 적용한다 (take_from_slot, put_in_hole 등).
  - 변화를 이벤트(dict ↔ JSON 문자열)로 바꿔, 가짜 노드끼리 같은 세계를 보게 한다.
[사용]
  scenario = load_scenario(".../fake_scenarios/basic_ok.yaml")
  world = build_world(scenario, load_fake_config(".../config"))
  world.take_from_slot("S1"); world.put_in_hole(1)
[설정] 시나리오 파일 형식은 basic_ok.yaml 머리말에 있다.
[근거] D06 9.3 (시나리오 파일: 자리별 블록 배치(펼쳐 둔 위치와 겹침), 상자 대기 자리의 상자,
       상자 구멍 상태, 주입할 사례와 시점)
[설계서와의 차이] 세계 이벤트(/fake/world_event)는 설계서에 없는 가짜 전용 통신이다 (제안).
                  fake_motion이 집은 블록을 fake_vision이 다시 보지 않게 하려고 둔다.
                  상자 위 블록의 가짜 위치(box_block_xyz)는 이 파일이 정한 값이다 (제안).
                  자리 안 블록의 배치는 시나리오에 개수(count)와 겹친 수(overlap)만 적고,
                  위치는 이 파일의 규칙(slot_block_xyz, SlotState.chosen)으로 정한다 (제안).
==============================================================================
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from kitting_fake.fake_config import FakeConfig

# ---------------- 이벤트 이름 ----------------
# 가짜 노드가 세계를 바꿀 때 쓰는 동작 이름이다. apply_event가 같은 이름의 처리를 한다.

#: 자리 맨 위 블록을 집는다. 인자: slot_id
OP_TAKE_FROM_SLOT = "take_from_slot"
#: 자리에서 블록 하나가 사라진다 (떨어져 위치를 모름, T2 흉내). 인자: slot_id
OP_SLOT_LOSE_ONE = "slot_lose_one"
#: 든 블록을 자리에 되돌려 놓는다 (P6). 인자: slot_id
OP_PUT_BACK_IN_SLOT = "put_back_in_slot"
#: 구멍의 블록을 다시 집는다 (I1, Q1~Q3 복구). 인자: hole_index
OP_TAKE_FROM_HOLE = "take_from_hole"
#: 든 블록을 구멍에 끼운다. 인자: hole_index, seated
OP_PUT_IN_HOLE = "put_in_hole"
#: 든 블록을 NG 트레이에 놓는다. 인자 없음
OP_PUT_IN_NG_TRAY = "put_in_ng_tray"
#: 든 블록을 놓친다 (T3, T5). 인자 없음
OP_DROP_HELD = "drop_held"
#: 구멍 상태를 직접 정한다 (검사 오류 주입 Q1~Q4, I1). 인자: hole_index, item_code, seated
OP_SET_HOLE = "set_hole"
#: 구멍의 블록이 빠져 상자 위에 떨어진다 (끼운 뒤 빈 구멍). 인자: hole_index, graspable
OP_DROP_FROM_HOLE = "drop_from_hole"
#: 상자 위에 남는 블록 하나를 둔다 (Q5). 인자: item_code, graspable
OP_PUT_ON_BOX = "put_on_box"
#: 상자 위 블록을 집는다 (Pick SOURCE_POSE). 인자: spot
OP_TAKE_FROM_BOX = "take_from_box"

#: 상자 대기 자리의 빈 상자를 집는다 (Pick SOURCE_BOX). 인자 없음
OP_TAKE_BOX = "take_box"
#: 든 상자를 지그에 놓는다 (Place TARGET_JIG). 인자 없음
OP_PUT_BOX_IN_JIG = "put_box_in_jig"
#: 로봇이 이름 붙은 자세에 도착했다. fake_vision 이 어디를 보는지 정한다. 인자: pose_name
OP_SET_VIEW = "set_view"

#: 상자가 있는 곳 (World.box_at). ""는 상자가 없다는 뜻이다
BOX_AT_STAGE = "stage"  # 상자 대기 자리
BOX_AT_HAND = "hand"  # 그리퍼가 들고 있음
BOX_AT_JIG = "jig"  # 작업대 지그

#: 자리 안에 펼쳐 둔 블록 사이의 가짜 간격 (m). 크기 → 간격. 블록 폭에 틈 10 mm 를 더한 값
SLOT_BLOCK_PITCH_M = {"1x1": 0.035, "1x2": 0.035, "2x2": 0.060}

#: 상자 위 블록을 늘어놓는 가짜 간격 (m). 블록마다 자리 번호(spot)를 받아 이 간격으로 놓인다
BOX_BLOCK_PITCH_M = 0.03
#: 상자 위 블록의 윗면이 상자 원점(상자 안 마커)보다 높은 정도 (m). 가짜 값
BOX_BLOCK_TOP_M = 0.02
#: Pick(SOURCE_POSE)의 top_pose 가 블록 위치와 이 거리 안이면 그 블록으로 본다 (m)
BOX_BLOCK_MATCH_TOL_M = 0.01

#: 시나리오에 timing이 없을 때 쓰는 가짜 동작 시간 (초). 실제 로봇 시간과 무관하다.
DEFAULT_TIMING_S = {"go_pose_s": 0.5, "pick_s": 1.0, "place_s": 1.0}


class ScenarioError(ValueError):
    """시나리오 파일이 없거나 형식이 틀릴 때 낸다."""


class WorldError(RuntimeError):
    """가짜 세계에서 할 수 없는 동작을 시켰을 때 낸다 (빈 자리에서 집기 등)."""


# ---------------- 시나리오 (파일 내용) ----------------
# @dataclass: 필드만 적으면 __init__ 등을 만들어 주는 문법. frozen=True면 값을 못 바꾼다.


@dataclass(frozen=True)
class Scenario:
    """시나리오 파일 하나의 내용. 시작 상태만 담고, 실행 중 변화는 World가 가진다."""

    #: 시나리오 이름 (파일 이름과 같게 쓴다)
    name: str
    #: 사람이 읽는 설명
    description: str
    #: slot_id → 시작 개수 (자리 안에 펼쳐 둔 블록 수, 겹친 것 포함). 여기 없는 자리는 가득 찬 것
    slot_counts: dict[str, int]
    #: slot_id → 다른 블록 위에 겹쳐 놓인 블록 수 (0 ~ 개수의 절반). 없으면 0
    slot_overlap: dict[str, int]
    #: slot_id → 집을 차례인 블록 자리에 잘못 놓인 품목 코드 (P2 흉내). 없으면 빈 사전
    wrong_top: dict[str, str]
    #: 전체 관찰(SHELF_VIEW_ALL)에서 가려져 LEVEL_UNKNOWN으로 답할 자리 (PT-10)
    hidden_in_full_view: frozenset[str]
    #: 집을 차례인 블록이 기울어진 자리 (P4 흉내)
    tilted: frozenset[str]
    #: 주문할 상자가 시작할 때 있는 곳: "stage"(상자 대기 자리) | "jig"(지그) | ""(없음)
    box_at: str
    #: 그 상자의 종류 (boxes.yaml의 키)
    box_type: str
    #: 상자 안 마커 중심의 가짜 위치 (m, base_link). 실제 지그 위치와 무관하다
    box_origin_xyz_m: tuple[float, float, float]
    #: 상자가 놓인 방향 (rad)
    box_yaw_rad: float
    #: hole_index → 이미 들어 있는 품목 코드 (T6). ""이면 구멍 크기에 맞는 아무 품목
    occupied_holes: dict[int, str]
    #: 그리퍼 간격을 믿을 수 있나 (gripper.yaml verified 흉내, D07 5.1 GripState)
    gripper_verified: bool
    #: 가짜 동작 시간 (초). 키: go_pose_s, pick_s, place_s
    timing_s: dict[str, float]
    #: 기본 오류 주입 사례. launch 인자 inject_case가 비었을 때만 쓴다
    inject_case: str
    #: 기본 주입 시점 (대상 호출의 몇 번째인지, 1부터)
    inject_at_attempt: int


def load_scenario(path: str | Path) -> Scenario:
    """시나리오 파일을 읽는다.

    [호출] 가짜 노드가 시작할 때 한 번 (node_base.FakeNodeBase)
    [예외] ScenarioError: 파일이 없거나 형식이 틀림
    """
    file = Path(path)
    if not file.is_file():
        raise ScenarioError(f"시나리오 파일이 없다: {file}")
    # with: 블록을 나갈 때 파일을 자동으로 닫는 문법
    with file.open(encoding="utf-8") as stream:
        data = yaml.safe_load(stream)
    return parse_scenario(data, default_name=file.stem)


def parse_scenario(data: Any, default_name: str = "") -> Scenario:
    """yaml.safe_load 결과를 Scenario로 바꾼다. 형식만 검사하고, 설정과의 대조는 build_world가 한다.

    [예외] ScenarioError: 최상위가 맵이 아님, 개수가 음수, 형식이 틀림
    """
    if not isinstance(data, dict):
        raise ScenarioError("시나리오 최상위는 맵이어야 한다")

    slot_counts: dict[str, int] = {}
    slot_overlap: dict[str, int] = {}
    wrong_top: dict[str, str] = {}
    hidden: set[str] = set()
    tilted: set[str] = set()
    for slot_id, raw in (data.get("slots") or {}).items():
        slot = raw if isinstance(raw, dict) else {"count": raw}
        if "count" in slot and slot["count"] is not None:
            count = int(slot["count"])
            if count < 0:
                raise ScenarioError(f"slots.{slot_id}.count는 0 이상이어야 한다: {count}")
            slot_counts[str(slot_id)] = count
        if slot.get("overlap"):
            overlap = int(slot["overlap"])
            if overlap < 0:
                raise ScenarioError(f"slots.{slot_id}.overlap은 0 이상이어야 한다: {overlap}")
            slot_overlap[str(slot_id)] = overlap
        if slot.get("wrong_top_item"):
            wrong_top[str(slot_id)] = str(slot["wrong_top_item"])
        if slot.get("hidden_in_full_view"):
            hidden.add(str(slot_id))
        if slot.get("tilted"):
            tilted.add(str(slot_id))

    box = data.get("box") or {}
    # 상자가 있는 곳. present: false 는 '상자 없음'이다 (at 을 적지 않으면 상자 대기 자리)
    box_at = str(box.get("at") or BOX_AT_STAGE) if box.get("present", True) else ""
    if box_at not in ("", BOX_AT_STAGE, BOX_AT_JIG):
        raise ScenarioError(f"box.at은 stage 또는 jig 여야 한다: {box_at!r}")
    origin = box.get("origin_xyz_m") or [0.0, 0.0, 0.0]
    if len(origin) != 3:
        raise ScenarioError("box.origin_xyz_m은 [x, y, z] 세 값이어야 한다")
    occupied: dict[int, str] = {}
    for raw in box.get("occupied_holes") or []:
        if isinstance(raw, dict):
            occupied[int(raw["hole_index"])] = str(raw.get("item_code") or "")
        else:
            occupied[int(raw)] = ""

    timing = dict(DEFAULT_TIMING_S)
    for key, value in (data.get("timing") or {}).items():
        timing[str(key)] = float(value)

    inject = data.get("inject") or {}
    at_attempt = int(inject.get("at_attempt") or 1)
    if at_attempt < 1:
        raise ScenarioError(f"inject.at_attempt는 1 이상이어야 한다: {at_attempt}")

    return Scenario(
        name=str(data.get("name") or default_name),
        description=str(data.get("description") or ""),
        slot_counts=slot_counts,
        slot_overlap=slot_overlap,
        wrong_top=wrong_top,
        hidden_in_full_view=frozenset(hidden),
        tilted=frozenset(tilted),
        box_at=box_at,
        box_type=str(box.get("box_type") or ""),
        box_origin_xyz_m=(float(origin[0]), float(origin[1]), float(origin[2])),
        box_yaw_rad=math.radians(float(box.get("yaw_deg") or 0.0)),
        occupied_holes=occupied,
        gripper_verified=bool((data.get("gripper") or {}).get("verified", True)),
        timing_s=timing,
        inject_case=str(inject.get("case") or ""),
        inject_at_attempt=at_attempt,
    )


# ---------------- 세계 (실행 중 상태) ----------------


@dataclass
class SlotState:
    """보관 자리 하나의 지금 상태."""

    slot_id: str
    #: 이 자리에 정해진 품목 (products.yaml)
    item_code: str
    #: 최대 개수
    capacity: int
    #: 지금 자리 안에 있는 블록 수 (0 ~ capacity). 펼쳐 둔 블록과 겹친 블록을 모두 센다
    count: int
    #: 집을 차례인 블록 자리에 다른 품목이 있으면 그 코드, 아니면 "" (P2)
    wrong_top_item: str = ""
    #: 집을 차례인 블록이 기울었나 (P4)
    tilted: bool = False
    #: 다른 블록 위에 겹쳐 놓인 블록 수. 겹친 블록부터 집는다 (D08 4.2: 가장 높은 것부터)
    overlap: int = 0
    #: 마지막으로 집은 블록이 겹친 블록이었나 (되돌려 놓을 때 같은 곳에 놓으려고 적어 둔다)
    last_taken_overlapped: bool = False
    #: 전체 관찰에서 가려지나 (PT-10)
    hidden_in_full_view: bool = False

    # @property: 함수를 변수처럼 읽게 해 주는 문법 (slot.top_item)
    @property
    def top_item(self) -> str:
        """집을 차례인 블록의 품목 코드. 비어 있으면 ""."""
        if self.count == 0:
            return ""
        return self.wrong_top_item or self.item_code

    @property
    def chosen(self) -> tuple[int, int] | None:
        """집을 차례인 블록의 (자리 안 칸 번호, 층). 비어 있으면 None.

        [반환] 칸 번호는 0부터, 층은 1(바닥) 또는 2(다른 블록 위).
               바닥 블록은 칸 0부터 차례로 놓이고, 겹친 블록은 칸 0부터 그 위에 놓인다.
               가장 높은 블록부터, 높이가 같으면 바깥쪽(칸 번호가 큰 쪽)부터 고른다
               (D08 4.2의 고르는 규칙을 흉내 낸 가짜 배치다)
        """
        if self.count == 0:
            return None
        if self.overlap > 0:
            return (self.overlap - 1, 2)
        return (self.count - 1, 1)

    @property
    def top_level(self) -> int:
        """가장 높은 블록의 층 (0 비어 있음, 1 펼쳐 둔 블록만, 2 겹친 블록 있음)."""
        return 0 if self.count == 0 else (2 if self.overlap > 0 else 1)

    def remove_chosen(self) -> None:
        """집을 차례인 블록 하나를 자리에서 뺀다 (집었거나 사라졌다)."""
        self.last_taken_overlapped = self.overlap > 0
        if self.overlap > 0:
            self.overlap -= 1
        self.count -= 1
        self.wrong_top_item = ""


@dataclass
class HoleState:
    """상자 구멍 하나의 지금 상태."""

    hole_index: int
    #: 구멍 크기 "1x1" | "1x2" | "2x2"
    hole_size: str
    #: 들어 있는 품목 코드. 비어 있으면 ""
    item_code: str = ""
    #: 끝까지 끼워졌나. False면 덜 끼움 (I1, Q3)
    seated: bool = True


@dataclass
class BoxBlock:
    """상자 위에 떨어져 있는 블록 하나 (구멍에도 자리에도 없는 블록)."""

    #: 품목 코드
    item_code: str
    #: 위에서 집을 수 있나. False면 기울었거나 누운 블록이다 (InspectBox 의 extra_block_graspable)
    graspable: bool
    #: 상자 위 자리 번호 (0부터). 가짜 위치를 정한다 (box_block_xyz). 블록이 치워져도
    #: 다른 블록의 번호는 바뀌지 않는다
    spot: int


@dataclass
class World:
    """가짜 세계 전체. 가짜 노드마다 하나씩 들고, 이벤트로 서로 맞춘다."""

    #: slot_id → 자리 상태
    slots: dict[str, SlotState]
    #: 주문할 상자가 있는 곳: "stage"(상자 대기 자리) | "hand" | "jig" | ""(없음)
    box_at: str
    #: 그 상자의 종류
    box_type: str
    #: hole_index → 구멍 상태
    holes: dict[int, HoleState]
    #: 그리퍼가 든 품목 코드. 빈손이면 ""
    held_item: str = ""
    #: NG 트레이에 놓인 품목들
    # field(default_factory=list): 객체마다 새 빈 목록을 만들게 하는 dataclass 문법
    ng_tray: list[str] = field(default_factory=list)
    #: 놓쳐서 위치를 모르는 품목들 (T2, T3, T5)
    lost: list[str] = field(default_factory=list)
    #: 상자 위에 떨어져 있는 블록들 (끼운 뒤 빠진 블록, 06의 남는 블록 Q5)
    on_box: list[BoxBlock] = field(default_factory=list)
    #: 로봇이 마지막으로 도착한 이름 붙은 자세. LocateBox 가 어디를 보는지 정한다
    view: str = ""

    @property
    def box_present(self) -> bool:
        """지그에 상자가 있나 (구멍 검사와 지그의 LocateBox 가 본다)."""
        return self.box_at == BOX_AT_JIG

    # ---- 상자 ----

    def take_box(self) -> None:
        """상자 대기 자리의 상자를 집는다 (Pick SOURCE_BOX).

        [예외] WorldError: 상자가 대기 자리에 없음, 이미 블록을 들고 있음
        """
        if self.held_item:
            raise WorldError(f"이미 {self.held_item}를 들고 있어 상자를 집을 수 없다")
        if self.box_at != BOX_AT_STAGE:
            raise WorldError("상자 대기 자리에 상자가 없다")
        self.box_at = BOX_AT_HAND

    def put_box_in_jig(self) -> None:
        """든 상자를 지그에 놓는다 (Place TARGET_JIG). [예외] WorldError: 상자를 들고 있지 않음"""
        if self.box_at != BOX_AT_HAND:
            raise WorldError("상자를 들고 있지 않아 지그에 놓을 수 없다")
        self.box_at = BOX_AT_JIG

    # ---- 자리 ----

    def take_from_slot(self, slot_id: str) -> str:
        """자리에서 집을 차례인 블록을 집어 손에 든다.

        [반환] 집은 품목 코드
        [예외] WorldError: 없는 자리, 빈 자리, 이미 블록을 들고 있음
        """
        slot = self._slot(slot_id)
        if self.held_item:
            raise WorldError(f"이미 {self.held_item}를 들고 있어 {slot_id}에서 집을 수 없다")
        if slot.count == 0:
            raise WorldError(f"자리 {slot_id}가 비어 있다")
        item = slot.top_item
        slot.remove_chosen()
        slot.tilted = False
        self.held_item = item
        return item

    def slot_lose_one(self, slot_id: str) -> None:
        """자리에서 블록 하나가 사라진다 (어디로 갔는지 모름). 빈 자리면 아무 일도 없다."""
        slot = self._slot(slot_id)
        if slot.count > 0:
            self.lost.append(slot.top_item)
            slot.remove_chosen()

    def put_back_in_slot(self, slot_id: str) -> None:
        """든 블록을 자리에 되돌려 놓는다 (P6).

        [예외] WorldError: 없는 자리, 빈손
        [주의] capacity를 넘겨도 막지 않는다. 가짜에서는 넘칠 일이 없어 단순하게 둔다.
        """
        slot = self._slot(slot_id)
        item = self._release()
        if item != slot.item_code:
            slot.wrong_top_item = item
        slot.count += 1
        # 집었던 곳에 그대로 놓는다 (겹친 블록이었으면 다시 겹친다)
        if slot.last_taken_overlapped:
            slot.overlap += 1

    # ---- 상자 구멍 ----

    def take_from_hole(self, hole_index: int) -> str:
        """구멍에 든 블록을 다시 집는다.

        [예외] WorldError: 없는 구멍, 빈 구멍, 이미 블록을 들고 있음
        """
        hole = self._hole(hole_index)
        if self.held_item:
            raise WorldError(
                f"이미 {self.held_item}를 들고 있어 구멍 {hole_index}에서 집을 수 없다"
            )
        if not hole.item_code:
            raise WorldError(f"구멍 {hole_index}가 비어 있다")
        item = hole.item_code
        hole.item_code = ""
        hole.seated = True
        self.held_item = item
        return item

    def put_in_hole(self, hole_index: int, seated: bool = True) -> None:
        """든 블록을 구멍에 끼운다.

        [인자] seated: False면 덜 끼운 상태로 둔다
        [예외] WorldError: 없는 구멍, 이미 찬 구멍, 빈손
        """
        hole = self._hole(hole_index)
        if hole.item_code:
            raise WorldError(f"구멍 {hole_index}에 이미 {hole.item_code}가 들어 있다")
        hole.item_code = self._release()
        hole.seated = seated

    def set_hole(self, hole_index: int, item_code: str, seated: bool = True) -> None:
        """구멍 상태를 직접 정한다. 검사 오류 주입(Q1~Q4, I1)에서만 쓴다."""
        hole = self._hole(hole_index)
        hole.item_code = item_code
        hole.seated = seated

    # ---- 상자 위 (구멍 밖) ----

    def put_on_box(self, item_code: str, graspable: bool = True) -> int:
        """상자 위에 블록 하나를 둔다.

        [인자] graspable: 위에서 집을 수 있나
        [반환] 그 블록이 받은 자리 번호(spot). 비어 있는 가장 작은 번호다
        """
        used = {block.spot for block in self.on_box}
        spot = 0
        while spot in used:
            spot += 1
        self.on_box.append(BoxBlock(item_code, graspable, spot))
        return spot

    def drop_from_hole(self, hole_index: int, graspable: bool = True) -> int:
        """구멍에 든 블록이 빠져 상자 위에 떨어진다 (구멍은 빈다).

        [반환] 떨어진 블록의 자리 번호(spot)
        [예외] WorldError: 없는 구멍, 빈 구멍
        """
        hole = self._hole(hole_index)
        if not hole.item_code:
            raise WorldError(f"구멍 {hole_index}가 비어 있어 떨어질 블록이 없다")
        item = hole.item_code
        hole.item_code = ""
        hole.seated = True
        return self.put_on_box(item, graspable)

    def take_from_box(self, spot: int) -> str:
        """상자 위 블록을 집어 손에 든다 (Pick SOURCE_POSE).

        [인자] spot: 집을 블록의 자리 번호
        [반환] 집은 품목 코드
        [예외] WorldError: 그 자리에 블록이 없음, 집을 수 없는 블록, 이미 블록을 들고 있음
        """
        if self.held_item:
            raise WorldError(f"이미 {self.held_item}를 들고 있어 상자 위 블록을 집을 수 없다")
        for block in self.on_box:
            if block.spot == spot:
                if not block.graspable:
                    raise WorldError(f"상자 위 블록(자리 {spot})은 집을 수 없는 자세다")
                self.on_box.remove(block)
                self.held_item = block.item_code
                return block.item_code
        raise WorldError(f"상자 위 자리 {spot}에 블록이 없다")

    # ---- 손 ----

    def put_in_ng_tray(self) -> None:
        """든 블록을 NG 트레이에 놓는다. [예외] WorldError: 빈손"""
        self.ng_tray.append(self._release())

    def drop_held(self) -> None:
        """든 블록을 놓친다 (위치 모름). 빈손이면 아무 일도 없다."""
        if self.held_item:
            self.lost.append(self.held_item)
            self.held_item = ""

    # ---- 내부 ----

    def _slot(self, slot_id: str) -> SlotState:
        if slot_id not in self.slots:
            raise WorldError(f"없는 자리: {slot_id}")
        return self.slots[slot_id]

    def _hole(self, hole_index: int) -> HoleState:
        if hole_index not in self.holes:
            raise WorldError(f"없는 구멍: {hole_index}")
        return self.holes[hole_index]

    def _release(self) -> str:
        """손을 비우고 들고 있던 품목 코드를 돌려준다."""
        if not self.held_item:
            raise WorldError("빈손이라 놓을 블록이 없다")
        item = self.held_item
        self.held_item = ""
        return item


def build_world(scenario: Scenario, cfg: FakeConfig) -> World:
    """시나리오와 설정으로 시작 상태의 세계를 만든다.

    [호출] 가짜 노드가 시작할 때 한 번
    [예외] ScenarioError: 설정에 없는 자리·품목·상자·구멍, capacity를 넘는 개수
    """
    known_slots = {p.slot_id for p in cfg.products.values()}
    for slot_id in list(scenario.slot_counts) + list(scenario.wrong_top):
        if slot_id not in known_slots:
            raise ScenarioError(f"시나리오의 자리 {slot_id}가 products.yaml에 없다")

    slots: dict[str, SlotState] = {}
    for product in cfg.products.values():
        slot_id = product.slot_id
        # 시나리오에 없는 자리는 가득 찬 것으로 본다.
        count = scenario.slot_counts.get(slot_id, product.capacity)
        if count > product.capacity:
            raise ScenarioError(
                f"자리 {slot_id}의 개수 {count}가 capacity {product.capacity}를 넘는다"
            )
        wrong = scenario.wrong_top.get(slot_id, "")
        if wrong and wrong not in cfg.products:
            raise ScenarioError(f"자리 {slot_id}의 wrong_top_item {wrong}이 products.yaml에 없다")
        overlap = scenario.slot_overlap.get(slot_id, 0)
        if overlap > count // 2:
            raise ScenarioError(
                f"자리 {slot_id}의 overlap {overlap}이 개수 {count}의 절반을 넘는다"
            )
        slots[slot_id] = SlotState(
            slot_id=slot_id,
            item_code=product.item_code,
            capacity=product.capacity,
            count=count,
            overlap=overlap,
            wrong_top_item=wrong,
            tilted=slot_id in scenario.tilted,
            hidden_in_full_view=slot_id in scenario.hidden_in_full_view,
        )

    holes: dict[int, HoleState] = {}
    if scenario.box_at:
        box = cfg.boxes.get(scenario.box_type)
        if box is None:
            raise ScenarioError(f"시나리오의 box_type {scenario.box_type!r}이 boxes.yaml에 없다")
        for hole in box.holes:
            holes[hole.hole_index] = HoleState(hole.hole_index, hole.hole_size)
        for hole_index, item_code in scenario.occupied_holes.items():
            if hole_index not in holes:
                raise ScenarioError(f"occupied_holes의 구멍 {hole_index}가 상자에 없다")
            if not item_code:
                # 품목을 적지 않으면 구멍 크기에 맞는 첫 품목을 넣는다.
                same_size = cfg.items_of_size(holes[hole_index].hole_size)
                if not same_size:
                    raise ScenarioError(f"구멍 {hole_index} 크기에 맞는 품목이 없다")
                item_code = same_size[0]
            elif item_code not in cfg.products:
                raise ScenarioError(f"occupied_holes의 품목 {item_code}가 products.yaml에 없다")
            holes[hole_index].item_code = item_code

    return World(
        slots=slots,
        box_at=scenario.box_at,
        box_type=scenario.box_type,
        holes=holes,
    )


def other_item(cfg: FakeConfig, item_code: str, same_size: bool) -> str:
    """오류 주입용으로 '다른 품목'을 하나 고른다.

    [인자] same_size: True면 크기는 같고 색만 다른 품목 (Q1, T4, P2),
                      False면 크기가 다른 품목 (Q2)
    [반환] 고른 품목 코드. 맞는 품목이 없으면 ""
    """
    product = cfg.products.get(item_code)
    size = product.size if product else item_code.split("_")[0]
    for other in cfg.products.values():
        if other.item_code == item_code:
            continue
        if (other.size == size) == same_size:
            return other.item_code
    return ""


# ---------------- 자리 안 블록의 가짜 위치 ----------------


def slot_block_xyz(
    center_xy_m: tuple[float, float],
    floor_z_m: float,
    yaw_rad: float,
    size: str,
    stack_height_m: float,
    capacity: int,
    cell: int,
    level: int,
) -> tuple[float, float, float]:
    """자리 안 블록 하나의 윗면 중심 위치를 돌려준다 (m, base_link). 가짜 값이다.

    [호출] fake_vision 이 DetectBlock 의 top_pose 를 채울 때
    [인자] center_xy_m, floor_z_m, yaw_rad: 자리의 중심, 바닥 높이, 방향 (cell.yaml slots)
           size: 품목 크기. 칸 사이 간격을 정한다 (SLOT_BLOCK_PITCH_M)
           stack_height_m: 블록 높이, capacity: 자리의 최대 개수 (칸 수)
           cell: 칸 번호 (0부터), level: 층 (1 바닥, 2 다른 블록 위)
    [반환] (x, y, z). 칸들은 자리 중심을 가운데 두고 자리 방향으로 한 줄로 늘어선다
    """
    pitch = SLOT_BLOCK_PITCH_M.get(size, 0.035)
    along = (cell - (capacity - 1) / 2.0) * pitch
    x = center_xy_m[0] + math.cos(yaw_rad) * along
    y = center_xy_m[1] + math.sin(yaw_rad) * along
    return (x, y, floor_z_m + level * stack_height_m)


# ---------------- 상자 위 블록의 가짜 위치 ----------------


def box_block_xyz(
    origin_xyz_m: tuple[float, float, float], spot: int
) -> tuple[float, float, float]:
    """상자 위 블록의 윗면 중심 위치를 돌려준다 (m, base_link). 가짜 값이다.

    [호출] fake_vision 이 InspectBox 의 extra_block_poses 를 채울 때
    [인자] origin_xyz_m: 상자 원점(상자 안 마커 중심), spot: 블록의 자리 번호 (0부터)
    [반환] (x, y, z). 원점에서 x 방향으로 BOX_BLOCK_PITCH_M 간격으로 늘어놓는다
    """
    x, y, z = origin_xyz_m
    return (x + BOX_BLOCK_PITCH_M * spot, y, z + BOX_BLOCK_TOP_M)


def box_block_spot_at(origin_xyz_m: tuple[float, float, float], x: float, y: float) -> int | None:
    """위치 (x, y) 가 가리키는 상자 위 자리 번호를 찾는다. box_block_xyz 의 반대다.

    [호출] fake_motion 이 Pick(SOURCE_POSE)의 top_pose 로 어느 블록을 집을지 정할 때
    [반환] 자리 번호. 어느 자리와도 BOX_BLOCK_MATCH_TOL_M 안에 들지 않으면 None
    """
    spot = round((x - origin_xyz_m[0]) / BOX_BLOCK_PITCH_M)
    if spot < 0:
        return None
    want_x, want_y, _ = box_block_xyz(origin_xyz_m, spot)
    if math.hypot(x - want_x, y - want_y) > BOX_BLOCK_MATCH_TOL_M:
        return None
    return spot


# ---------------- 세계 이벤트 ----------------


def make_event(op: str, **kwargs: Any) -> dict[str, Any]:
    """세계 변화 하나를 dict로 만든다. 예: make_event(OP_TAKE_FROM_SLOT, slot_id="S1")"""
    # **kwargs: 이름 붙은 인자를 몇 개든 받아 dict로 묶는 문법
    event: dict[str, Any] = {"op": op}
    event.update(kwargs)
    return event


def encode_event(src: str, event: dict[str, Any]) -> str:
    """이벤트를 /fake/world_event에 실을 JSON 문자열로 바꾼다.

    [인자] src: 보낸 노드 이름. 받는 쪽이 자기가 보낸 이벤트를 다시 적용하지 않게 한다.
    """
    return json.dumps({"src": src, "event": event}, ensure_ascii=False)


def decode_event(text: str) -> tuple[str, dict[str, Any]]:
    """encode_event의 반대. [반환] (보낸 노드 이름, 이벤트) [예외] ValueError: 형식이 틀림"""
    data = json.loads(text)
    if not isinstance(data, dict) or "event" not in data:
        raise ValueError(f"세계 이벤트 형식이 틀리다: {text!r}")
    return str(data.get("src", "")), dict(data["event"])


def apply_event(world: World, event: dict[str, Any]) -> None:
    """이벤트 하나를 세계에 적용한다.

    [호출] 이벤트를 만든 노드가 자기 세계에, 그리고 받은 노드가 자기 세계에 한 번씩
    [예외] WorldError: 할 수 없는 동작, 모르는 op
    """
    op = event.get("op")
    if op == OP_TAKE_FROM_SLOT:
        world.take_from_slot(str(event["slot_id"]))
    elif op == OP_SLOT_LOSE_ONE:
        world.slot_lose_one(str(event["slot_id"]))
    elif op == OP_PUT_BACK_IN_SLOT:
        world.put_back_in_slot(str(event["slot_id"]))
    elif op == OP_TAKE_FROM_HOLE:
        world.take_from_hole(int(event["hole_index"]))
    elif op == OP_PUT_IN_HOLE:
        world.put_in_hole(int(event["hole_index"]), bool(event.get("seated", True)))
    elif op == OP_PUT_IN_NG_TRAY:
        world.put_in_ng_tray()
    elif op == OP_DROP_HELD:
        world.drop_held()
    elif op == OP_SET_HOLE:
        world.set_hole(
            int(event["hole_index"]),
            str(event.get("item_code", "")),
            bool(event.get("seated", True)),
        )
    elif op == OP_DROP_FROM_HOLE:
        world.drop_from_hole(int(event["hole_index"]), bool(event.get("graspable", True)))
    elif op == OP_PUT_ON_BOX:
        world.put_on_box(str(event["item_code"]), bool(event.get("graspable", True)))
    elif op == OP_TAKE_FROM_BOX:
        world.take_from_box(int(event["spot"]))
    elif op == OP_TAKE_BOX:
        world.take_box()
    elif op == OP_PUT_BOX_IN_JIG:
        world.put_box_in_jig()
    elif op == OP_SET_VIEW:
        world.view = str(event.get("pose_name", ""))
    else:
        raise WorldError(f"모르는 세계 이벤트: {op!r}")
