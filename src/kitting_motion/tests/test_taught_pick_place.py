"""고정 자세 Pick·Place 계산과 실행 명령 인자를 로봇·ROS 없이 검증한다.

[사용] cd src/kitting_motion && python3 -m pytest -q tests/test_taught_pick_place.py
"""
from pathlib import Path

import pytest
import yaml

from kitting_motion.motions import (PickPlaceConfigError, hole_taught_names, load_taught_points,
                                    normalize_slot_id, plan_vertical, slot_taught_names,
                                    taught_above_name)
from kitting_motion.pick_place_cli import TEAM_T_TO_HOLE, item_for_slot, parse_hole, parse_slot
from kitting_motion.pose_conv import PoseMM

CONFIG = Path(__file__).resolve().parents[2] / "kitting_bringup" / "config"

# 팀원 측정표 S1 (Tool 0): 위 자세 TCP 와 집는 점
ABOVE_S1 = PoseMM(-73.009, -550.151, 365.354, 180.0, 0.0, -90.0)
PICK_S1 = (-73.013, -550.152, 95.977)


def plan(above=ABOVE_S1, point=PICK_S1, **kw):
    args = dict(slow_zone_mm=15.0, v_fast=20.0, v_slow=5.0, stage_down="descend", stage_up="lift")
    args.update(kw)
    return plan_vertical(above, point, **args)


def test_names_follow_document_rule():
    assert slot_taught_names("s1") == ("SLOT_ABOVE_S1", "SLOT_PICK_S1")
    assert slot_taught_names("3") == ("SLOT_ABOVE_S3", "SLOT_PICK_S3")
    assert hole_taught_names(6) == ("HOLE_ABOVE_6", "HOLE_PLACE_6")
    with pytest.raises(PickPlaceConfigError):
        hole_taught_names(-1)
    with pytest.raises(PickPlaceConfigError):
        normalize_slot_id("X1")


def test_descend_fast_then_slow_and_lift_back_to_above():
    down, up = plan()
    assert [round(s.target.z, 3) for s in down] == [round(95.977 + 15.0, 3), 95.977]
    assert [s.speed_pct for s in down] == [20.0, 5.0]
    assert [s.stage for s in down] == ["descend", "descend"]
    assert [round(s.target.z, 3) for s in up] == [round(95.977 + 15.0, 3), 365.354]
    assert [s.speed_pct for s in up] == [5.0, 20.0]
    assert up[-1].target == ABOVE_S1


def test_wrist_orientation_is_kept_from_above_pose():
    down, up = plan()
    for step in down + up:
        assert (step.target.rx, step.target.ry, step.target.rz) == (180.0, 0.0, -90.0)
    assert (down[-1].target.x, down[-1].target.y) == (PICK_S1[0], PICK_S1[1])


def test_rejects_point_not_under_above_pose():
    with pytest.raises(PickPlaceConfigError, match="x, y"):
        plan(point=(PICK_S1[0] + 10.0, PICK_S1[1], PICK_S1[2]))
    # dry-run 은 위 자세로 실제로 가지 않으므로 x, y 검사를 끌 수 있다
    plan(point=(PICK_S1[0] + 10.0, PICK_S1[1], PICK_S1[2]), check_xy=False)


def test_rejects_point_above_or_too_far_below():
    with pytest.raises(PickPlaceConfigError, match="낮지 않습니다"):
        plan(point=(PICK_S1[0], PICK_S1[1], 400.0))
    with pytest.raises(PickPlaceConfigError, match="상한"):
        plan(point=(PICK_S1[0], PICK_S1[1], -100.0))


def test_short_drop_goes_slow_only():
    above = PoseMM(0.0, -500.0, 110.0, 180.0, 0.0, 0.0)
    down, up = plan(above=above, point=(0.0, -500.0, 100.0))
    assert len(down) == 1 and down[0].speed_pct == 5.0
    assert len(up) == 1 and up[0].target == above


def test_load_taught_points_skips_bad_entries():
    cell = {"taught_points_mm": {"SLOT_PICK_S1": [1, 2, 3], "SLOT_PICK_S2": [1, 2],
                                 "HOLE_PLACE_0": None, "HOLE_PLACE_1": ["a", 2, 3]}}
    points, errors = load_taught_points(cell)
    assert points == {"SLOT_PICK_S1": (1.0, 2.0, 3.0)}
    assert len(errors) == 2
    assert load_taught_points({}) == ({}, [])


def test_real_cell_yaml_taught_pairs_are_complete_and_vertical():
    """실제 cell.yaml: 위 자세와 점이 짝으로 다 있는지 (값이 들어간 뒤에만 검사)."""
    cell = yaml.safe_load((CONFIG / "cell.yaml").read_text(encoding="utf-8"))
    points, errors = load_taught_points(cell)
    if not points:
        pytest.skip("taught_points_mm 가 아직 없습니다")
    assert errors == []
    poses = cell.get("poses_deg") or {}
    for name in points:
        # [이력] 12-02 문강호 BOX_PICK_·JIG_PLACE 가 늘어 이름 규칙 함수로 짝을 찾는다
        above = taught_above_name(name)
        assert above is not None, f"이름 규칙에 없는 점: {name}"
        assert isinstance(poses.get(above), list) and len(poses[above]) == 6, above


def test_cli_slot_and_hole_parsing():
    assert parse_slot("S1") == "S1" and parse_slot("s9") == "S9" and parse_slot("4") == "S4"
    assert parse_hole("6") == 6 and parse_hole("0") == 0
    # 팀원 T 번호 → hole_index (cell.yaml HOLE_ABOVE 줄 끝 # T 주석, 12-02 맞바꿈)
    assert parse_hole("T7") == 8 and parse_hole("t1") == 1 and parse_hole("T2") == 0
    assert sorted(TEAM_T_TO_HOLE.values()) == list(range(9))
    for bad in ("X1", "S", "S0"):
        with pytest.raises(ValueError):
            parse_slot(bad)
    for bad in ("T0", "T10", "Tx", "-1", "abc"):
        with pytest.raises(ValueError):
            parse_hole(bad)


def test_cli_item_lookup_from_products():
    products = {"products": [{"item_code": "1x1_yellow", "slot_id": "S1"},
                             {"item_code": "2x2_red", "slot_id": "S4"}]}
    assert item_for_slot("S4", products) == "2x2_red"
    assert item_for_slot("S9", products) == ""
    assert item_for_slot("S1", None) == ""


def test_team_t_map_matches_cell_yaml_comments():
    """cell.yaml HOLE_ABOVE_<n> 줄 끝 '# T<k>' 주석과 TEAM_T_TO_HOLE 이 같은지 본다."""
    import re
    text = (CONFIG / "cell.yaml").read_text(encoding="utf-8")
    pairs = re.findall(r"^\s*HOLE_ABOVE_(\d+):.*#\s*T(\d+)", text, flags=re.M)
    if not pairs:
        pytest.skip("cell.yaml 에 # T 주석이 없습니다")
    for hole, team in pairs:
        assert TEAM_T_TO_HOLE[int(team)] == int(hole), (hole, team)
