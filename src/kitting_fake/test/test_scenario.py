"""
==============================================================================
test_scenario.py
scenario.py(시나리오 읽기와 가짜 세계)의 단위 시험이다. ROS 없이 돈다.

[사용] python -m pytest src/kitting_fake/test/test_scenario.py -q
[근거] D06 9.3 (시나리오 파일), D06 4.2 (구멍 하나의 순서: 집기 → 끼우기)
==============================================================================
"""

from __future__ import annotations

import pytest
from conftest import SCENARIO_DIR

from kitting_fake.scenario import (
    BOX_BLOCK_PITCH_M,
    OP_DROP_FROM_HOLE,
    OP_DROP_HELD,
    OP_PUT_IN_HOLE,
    OP_PUT_ON_BOX,
    OP_SET_HOLE,
    OP_TAKE_FROM_BOX,
    OP_TAKE_FROM_SLOT,
    ScenarioError,
    WorldError,
    apply_event,
    box_block_spot_at,
    box_block_xyz,
    build_world,
    decode_event,
    encode_event,
    load_scenario,
    make_event,
    other_item,
    parse_scenario,
)


def _basic() -> dict:
    """시험용 최소 시나리오 (BASIC 상자, 자리는 적지 않아 모두 가득)."""
    return {"name": "t", "box": {"present": True, "box_type": "BASIC"}}


# ---------------- 시나리오 파일 ----------------


# @pytest.mark.parametrize: 같은 시험을 인자만 바꿔 여러 번 돌리는 문법
@pytest.mark.parametrize(("name", "box_type"), [("basic_ok", "BASIC"), ("premium_ok", "PREMIUM")])
def test_scenario_files_load_and_build(cfg, name, box_type):
    """저장소의 시나리오 파일이 읽히고, 가득 찬 자리와 빈 상자로 세계가 만들어진다."""
    scenario = load_scenario(SCENARIO_DIR / f"{name}.yaml")
    assert scenario.name == name
    assert scenario.box_type == box_type
    assert scenario.inject_case == ""
    assert scenario.gripper_verified is True

    world = build_world(scenario, cfg)
    assert len(world.slots) == 9
    assert world.slots["S1"].count == 4
    assert world.slots["S4"].count == 2
    # 가득 찬 테이블은 블록 30개다 (D02 9절).
    assert sum(slot.count for slot in world.slots.values()) == 30
    assert len(world.holes) == 9
    assert all(hole.item_code == "" for hole in world.holes.values())
    assert world.held_item == ""


def test_missing_scenario_file_is_error(tmp_path):
    """없는 시나리오 파일은 오류다."""
    with pytest.raises(ScenarioError, match="없다"):
        load_scenario(tmp_path / "nope.yaml")


def test_parse_defaults_and_options():
    """적지 않은 값은 기본값을 쓰고, 선택 키(wrong_top_item 등)를 읽는다."""
    data = _basic()
    data["slots"] = {
        "S1": {"count": 1, "wrong_top_item": "1x1_purple"},
        "S2": 0,  # 숫자만 적어도 개수로 읽는다
        "S3": {"hidden_in_full_view": True},
        "S6": {"count": 2, "tilted": True},
    }
    data["box"]["occupied_holes"] = [3, {"hole_index": 1, "item_code": "1x2_purple"}]
    data["inject"] = {"case": "P5", "at_attempt": 2}
    scenario = parse_scenario(data)

    assert scenario.slot_counts == {"S1": 1, "S2": 0, "S6": 2}
    assert scenario.wrong_top == {"S1": "1x1_purple"}
    assert scenario.hidden_in_full_view == frozenset({"S3"})
    assert scenario.tilted == frozenset({"S6"})
    assert scenario.occupied_holes == {3: "", 1: "1x2_purple"}
    assert (scenario.inject_case, scenario.inject_at_attempt) == ("P5", 2)
    # timing을 적지 않으면 기본 가짜 시간을 쓴다.
    assert scenario.timing_s["go_pose_s"] == pytest.approx(0.5)


def test_parse_rejects_bad_values():
    """음수 개수, 음수 주입 시점, 맵이 아닌 최상위는 오류다."""
    data = _basic()
    data["slots"] = {"S1": {"count": -1}}
    with pytest.raises(ScenarioError, match="0 이상"):
        parse_scenario(data)

    data = _basic()
    data["inject"] = {"case": "P5", "at_attempt": -2}
    with pytest.raises(ScenarioError, match="1 이상"):
        parse_scenario(data)

    data = _basic()
    data["inject"] = {"case": "P5", "at_attempt": 0}
    # at_attempt 0은 '적지 않음'으로 보고 기본값 1로 읽는다 (오류 아님).
    assert parse_scenario(data).inject_at_attempt == 1

    with pytest.raises(ScenarioError, match="맵"):
        parse_scenario(["not", "a", "map"])


def test_build_world_cross_checks(cfg):
    """설정과 맞지 않는 시나리오(없는 자리, 넘치는 개수, 없는 상자)는 오류다."""
    data = _basic()
    data["slots"] = {"S99": {"count": 1}}
    with pytest.raises(ScenarioError, match="S99"):
        build_world(parse_scenario(data), cfg)

    data = _basic()
    data["slots"] = {"S4": {"count": 3}}  # 2x2는 최대 2개
    with pytest.raises(ScenarioError, match="capacity"):
        build_world(parse_scenario(data), cfg)

    data = _basic()
    data["box"]["box_type"] = "DELUXE"
    with pytest.raises(ScenarioError, match="DELUXE"):
        build_world(parse_scenario(data), cfg)


def test_occupied_hole_gets_matching_item(cfg):
    """품목을 적지 않은 occupied_holes는 구멍 크기에 맞는 첫 품목으로 채운다 (T6)."""
    data = _basic()
    data["box"]["occupied_holes"] = [0, 1, 3]
    world = build_world(parse_scenario(data), cfg)
    assert world.holes[0].item_code == "2x2_red"  # 구멍 0은 2x2
    assert world.holes[1].item_code == "1x2_yellow"  # 구멍 1은 1x2
    assert world.holes[3].item_code == "1x1_yellow"  # 구멍 3은 1x1


# ---------------- 가짜 세계 ----------------


def test_pick_and_place_one_block(cfg):
    """정상 흐름: 자리에서 집어 구멍에 끼우면 개수가 하나 줄고 구멍이 찬다."""
    world = build_world(parse_scenario(_basic()), cfg)

    assert world.take_from_slot("S1") == "1x1_yellow"
    assert world.slots["S1"].count == 3
    assert world.held_item == "1x1_yellow"

    world.put_in_hole(3)
    assert world.held_item == ""
    assert world.holes[3].item_code == "1x1_yellow"
    assert world.holes[3].seated is True


def test_recovery_moves(cfg):
    """복구 동작: 구멍에서 다시 빼기, NG 트레이, 자리로 되돌리기, 낙하."""
    world = build_world(parse_scenario(_basic()), cfg)

    # I1: 덜 끼운 블록을 다시 빼서 끼운다.
    world.take_from_slot("S1")
    world.put_in_hole(3, seated=False)
    assert world.holes[3].seated is False
    assert world.take_from_hole(3) == "1x1_yellow"
    world.put_in_hole(3)
    assert world.holes[3].seated is True

    # P6: 폭이 이상하면 자리로 되돌려 놓는다. 개수가 원래대로 돌아온다.
    world.take_from_slot("S2")
    world.put_back_in_slot("S2")
    assert world.slots["S2"].count == 4
    assert world.slots["S2"].top_item == "1x1_purple"

    # T4: 다른 블록은 NG 트레이로.
    world.take_from_slot("S3")
    world.put_in_ng_tray()
    assert world.ng_tray == ["1x1_orange"]

    # T3: 이송 중 낙하. 손이 비고 위치를 모르는 블록으로 남는다.
    world.take_from_slot("S6")
    world.drop_held()
    assert world.held_item == ""
    assert world.lost == ["1x2_yellow"]

    # T2: 자리에서 블록이 하나 사라진다.
    world.slot_lose_one("S7")
    assert world.slots["S7"].count == 3


def test_impossible_moves_raise(cfg):
    """할 수 없는 동작(빈 자리에서 집기, 두 개 들기, 찬 구멍에 끼우기, 빈손으로 놓기)은 오류다."""
    data = _basic()
    data["slots"] = {"S1": {"count": 0}}
    world = build_world(parse_scenario(data), cfg)

    with pytest.raises(WorldError, match="비어"):
        world.take_from_slot("S1")
    with pytest.raises(WorldError, match="없는 자리"):
        world.take_from_slot("S99")
    with pytest.raises(WorldError, match="빈손"):
        world.put_in_hole(0)

    world.take_from_slot("S2")
    with pytest.raises(WorldError, match="이미"):
        world.take_from_slot("S3")
    world.put_in_hole(3)
    world.take_from_slot("S3")
    with pytest.raises(WorldError, match="이미"):
        world.put_in_hole(3)
    with pytest.raises(WorldError, match="없는 구멍"):
        world.put_in_hole(99)


def test_wrong_top_item_is_taken_first(cfg):
    """맨 위에 잘못 놓인 품목(P2)이 먼저 집히고, 그 뒤에는 원래 품목이 보인다."""
    data = _basic()
    data["slots"] = {"S1": {"count": 2, "wrong_top_item": "1x1_purple"}}
    world = build_world(parse_scenario(data), cfg)

    assert world.slots["S1"].top_item == "1x1_purple"
    assert world.take_from_slot("S1") == "1x1_purple"
    assert world.slots["S1"].top_item == "1x1_yellow"


def test_other_item(cfg):
    """오류 주입용 '다른 품목' 고르기: 같은 크기 다른 색, 또는 다른 크기."""
    same = other_item(cfg, "1x1_yellow", same_size=True)
    assert same != "1x1_yellow"
    assert same.startswith("1x1_")
    other = other_item(cfg, "1x1_yellow", same_size=False)
    assert not other.startswith("1x1_")


# ---------------- 상자 위에 떨어진 블록 ----------------


def test_block_drops_from_hole_onto_box_and_can_be_picked(cfg):
    """끼운 블록이 빠지면 구멍이 비고 상자 위에 놓인다. 집을 수 있으면 다시 집어 끼운다."""
    world = build_world(parse_scenario(_basic()), cfg)
    world.take_from_slot("S1")
    world.put_in_hole(3)

    spot = world.drop_from_hole(3, graspable=True)

    assert world.holes[3].item_code == ""
    assert [(b.item_code, b.graspable, b.spot) for b in world.on_box] == [("1x1_yellow", True, 0)]
    # 상자 위 블록을 집어(SOURCE_POSE) 같은 구멍에 다시 끼운다
    assert world.take_from_box(spot) == "1x1_yellow"
    assert world.on_box == [] and world.held_item == "1x1_yellow"
    world.put_in_hole(3)
    assert world.holes[3].item_code == "1x1_yellow"


def test_block_on_box_that_cannot_be_grasped_stays(cfg):
    """집을 수 없는 자세의 블록은 집기가 오류이고 상자 위에 그대로 남는다."""
    world = build_world(parse_scenario(_basic()), cfg)
    spot = world.put_on_box("1x2_purple", graspable=False)
    with pytest.raises(WorldError, match="집을 수 없는"):
        world.take_from_box(spot)
    assert len(world.on_box) == 1 and world.held_item == ""


def test_take_from_box_errors(cfg):
    """상자 위 블록 집기: 빈 자리, 이미 든 손은 오류다. 빈 구멍에서는 떨어질 블록이 없다."""
    world = build_world(parse_scenario(_basic()), cfg)
    with pytest.raises(WorldError, match="블록이 없다"):
        world.take_from_box(0)
    with pytest.raises(WorldError, match="떨어질 블록이 없다"):
        world.drop_from_hole(3)
    world.put_on_box("1x1_yellow")
    world.take_from_slot("S2")
    with pytest.raises(WorldError, match="이미"):
        world.take_from_box(0)


def test_box_block_spots_do_not_shift_when_one_is_removed(cfg):
    """블록을 하나 치워도 남은 블록의 자리 번호(가짜 위치)는 바뀌지 않는다."""
    world = build_world(parse_scenario(_basic()), cfg)
    assert [world.put_on_box("1x1_yellow"), world.put_on_box("1x1_purple")] == [0, 1]
    world.take_from_box(0)
    assert [b.spot for b in world.on_box] == [1]
    # 새 블록은 비어 있는 가장 작은 번호를 받는다
    world.put_in_ng_tray()
    assert world.put_on_box("1x1_orange") == 0


def test_box_block_pose_and_spot_round_trip():
    """상자 위 블록의 가짜 위치에서 자리 번호를 되찾는다. 벗어난 위치는 None 이다."""
    origin = (0.40, 0.00, 0.05)
    for spot in range(4):
        x, y, z = box_block_xyz(origin, spot)
        assert z > origin[2]
        assert box_block_spot_at(origin, x, y) == spot
        assert box_block_spot_at(origin, x + 0.004, y - 0.004) == spot  # 조금 어긋나도 찾는다
    assert box_block_spot_at(origin, origin[0] + BOX_BLOCK_PITCH_M / 2, origin[1]) is None
    assert box_block_spot_at(origin, origin[0], origin[1] + 0.05) is None
    assert box_block_spot_at(origin, origin[0] - BOX_BLOCK_PITCH_M, origin[1]) is None


# ---------------- 세계 이벤트 ----------------


def test_box_block_events_keep_two_worlds_in_sync(cfg):
    """상자 위 블록의 변화도 이벤트로 보내면 다른 노드의 세계가 같아진다."""
    scenario = parse_scenario(_basic())
    vision_world = build_world(scenario, cfg)  # fake_vision의 세계 (검사 주입을 일으킨다)
    motion_world = build_world(scenario, cfg)  # fake_motion의 세계 (블록을 집는다)

    events = [
        make_event(OP_TAKE_FROM_SLOT, slot_id="S1"),
        make_event(OP_PUT_IN_HOLE, hole_index=3, seated=True),
        make_event(OP_DROP_FROM_HOLE, hole_index=3, graspable=True),
        make_event(OP_PUT_ON_BOX, item_code="1x2_purple", graspable=False),
        make_event(OP_TAKE_FROM_BOX, spot=0),
    ]
    for event in events:
        apply_event(vision_world, event)
        _, received = decode_event(encode_event("fake_vision", event))
        apply_event(motion_world, received)

    assert motion_world == vision_world
    assert motion_world.held_item == "1x1_yellow"
    assert [(b.item_code, b.graspable, b.spot) for b in motion_world.on_box] == [
        ("1x2_purple", False, 1)
    ]


def test_events_keep_two_worlds_in_sync(cfg):
    """한 노드의 변화를 이벤트로 보내면 다른 노드의 세계가 같아진다."""
    scenario = parse_scenario(_basic())
    motion_world = build_world(scenario, cfg)  # fake_motion의 세계
    vision_world = build_world(scenario, cfg)  # fake_vision의 세계

    events = [
        make_event(OP_TAKE_FROM_SLOT, slot_id="S1"),
        make_event(OP_PUT_IN_HOLE, hole_index=3, seated=True),
        make_event(OP_SET_HOLE, hole_index=3, item_code="1x1_purple", seated=False),
        make_event(OP_DROP_HELD),
    ]
    for event in events:
        apply_event(motion_world, event)
        # 토픽으로 주고받는 것과 같게, 문자열로 바꿨다가 되돌려 적용한다.
        src, received = decode_event(encode_event("fake_motion", event))
        assert src == "fake_motion"
        apply_event(vision_world, received)

    assert vision_world == motion_world
    assert vision_world.slots["S1"].count == 3
    assert vision_world.holes[3].item_code == "1x1_purple"
    assert vision_world.holes[3].seated is False


def test_unknown_event_is_error(cfg):
    """모르는 이벤트 이름과 형식이 틀린 문자열은 오류다."""
    world = build_world(parse_scenario(_basic()), cfg)
    with pytest.raises(WorldError, match="모르는"):
        apply_event(world, {"op": "teleport"})
    with pytest.raises(ValueError):
        decode_event('{"no_event": 1}')


# ---------------- 펼쳐 둔 블록, 상자 꺼내기 (D06 9.3, 11/24 확정) ----------------


def test_scenario_reads_overlap_and_box_location():
    """시나리오의 자리별 겹친 수(overlap)와 상자가 있는 곳(box.at)을 읽는다."""
    data = _basic()
    data["slots"] = {"S1": {"count": 3, "overlap": 1}}
    scenario = parse_scenario(data)
    assert scenario.slot_overlap == {"S1": 1}
    assert scenario.box_at == "stage"  # 적지 않으면 상자 대기 자리다
    data["box"]["at"] = "jig"
    assert parse_scenario(data).box_at == "jig"
    data["box"]["present"] = False
    assert parse_scenario(data).box_at == ""  # 상자 없음
    data["box"].update(present=True, at="shelf")
    with pytest.raises(ScenarioError, match="box.at"):
        parse_scenario(data)


def test_overlap_more_than_half_is_error(cfg):
    """겹친 블록은 아래에 받치는 블록이 있어야 한다: overlap 은 개수의 절반을 넘지 못한다."""
    data = _basic()
    data["slots"] = {"S1": {"count": 3, "overlap": 2}}
    with pytest.raises(ScenarioError, match="overlap"):
        build_world(parse_scenario(data), cfg)


def test_spread_blocks_are_picked_highest_then_outermost(cfg):
    """집을 차례: 가장 높은 블록부터, 높이가 같으면 바깥쪽(칸 번호가 큰 쪽)부터 (D08 4.2)."""
    data = _basic()
    data["slots"] = {"S1": {"count": 4, "overlap": 1}}
    world = build_world(parse_scenario(data), cfg)
    slot = world.slots["S1"]

    seen = []
    while slot.count:
        seen.append((slot.chosen, slot.top_level))
        world.take_from_slot("S1")
        world.put_in_ng_tray()
    # 겹친 블록(칸 0의 2층) → 바닥의 바깥쪽부터 칸 2, 1, 0
    assert seen == [((0, 2), 2), ((2, 1), 1), ((1, 1), 1), ((0, 1), 1)]
    assert slot.chosen is None and slot.top_level == 0


def test_put_back_returns_block_to_where_it_was(cfg):
    """되돌려 놓으면(P6) 집었던 곳으로 돌아간다. 겹친 블록이었으면 다시 겹친다."""
    data = _basic()
    data["slots"] = {"S1": {"count": 2, "overlap": 1}}
    world = build_world(parse_scenario(data), cfg)
    before = world.slots["S1"].chosen
    world.take_from_slot("S1")
    assert world.slots["S1"].chosen == (0, 1)  # 아래 블록이 보인다
    world.put_back_in_slot("S1")
    assert world.slots["S1"].chosen == before and world.slots["S1"].count == 2


def test_slot_block_positions_differ_by_cell_and_level():
    """자리 안 블록의 가짜 위치: 칸마다 간격만큼 떨어지고, 층마다 블록 높이만큼 높다."""
    from kitting_fake.scenario import SLOT_BLOCK_PITCH_M, slot_block_xyz

    args = ((0.30, 0.10), 0.02, 0.0, "1x1", 0.025, 4)
    x0, y0, z0 = slot_block_xyz(*args, 0, 1)
    x1, y1, z1 = slot_block_xyz(*args, 1, 1)
    assert (x1 - x0, y1 - y0, z1 - z0) == pytest.approx((SLOT_BLOCK_PITCH_M["1x1"], 0.0, 0.0))
    assert z0 == pytest.approx(0.02 + 0.025)
    assert slot_block_xyz(*args, 0, 2)[2] == pytest.approx(0.02 + 0.050)
    # 칸들은 자리 중심을 가운데 두고 늘어선다
    xs = [slot_block_xyz(*args, cell, 1)[0] for cell in range(4)]
    assert sum(xs) / 4 == pytest.approx(0.30)


def test_box_moves_from_stage_to_hand_to_jig(cfg):
    """상자 꺼내기: 상자 대기 자리 → 손 → 지그. 지그에 놓여야 구멍을 볼 수 있다."""
    world = build_world(parse_scenario(_basic()), cfg)
    assert world.box_at == "stage" and not world.box_present
    with pytest.raises(WorldError, match="들고 있지 않아"):
        world.put_box_in_jig()
    world.take_box()
    assert world.box_at == "hand"
    with pytest.raises(WorldError, match="상자 대기 자리에 상자가 없다"):
        world.take_box()
    world.put_box_in_jig()
    assert world.box_at == "jig" and world.box_present


def test_box_and_view_events_keep_two_worlds_in_sync(cfg):
    """상자 집기·놓기와 '어디를 보는지'도 이벤트로 보내면 다른 노드의 세계가 같아진다."""
    from kitting_fake.scenario import OP_PUT_BOX_IN_JIG, OP_SET_VIEW, OP_TAKE_BOX

    scenario = parse_scenario(_basic())
    motion_world = build_world(scenario, cfg)
    vision_world = build_world(scenario, cfg)
    events = [
        make_event(OP_SET_VIEW, pose_name="BOX_STAGE_VIEW"),
        make_event(OP_TAKE_BOX),
        make_event(OP_PUT_BOX_IN_JIG),
        make_event(OP_SET_VIEW, pose_name="BOX_VIEW"),
    ]
    for event in events:
        apply_event(motion_world, event)
        _, received = decode_event(encode_event("fake_motion", event))
        apply_event(vision_world, received)
    assert vision_world == motion_world
    assert (vision_world.view, vision_world.box_at) == ("BOX_VIEW", "jig")
