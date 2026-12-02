"""상자 꺼내기·지그에 놓기(고정 자세) 계산을 로봇·ROS 없이 검증한다 (12-02 추가).

[사용] cd src/kitting_motion && python3 -m pytest -q tests/test_box_taught.py
[근거] motions.py 맨 아래 '상자 꺼내기·지그에 놓기' 묶음, cell.yaml
       BOX_ABOVE_·BOX_PICK_·JIG_ABOVE·JIG_PLACE
"""
from pathlib import Path

import pytest
import yaml

from kitting_motion.motions import (
    GRIP_ABNORMAL,
    GRIP_EMPTY,
    GRIP_HOLDING,
    GRIP_UNKNOWN,
    PickPlaceConfigError,
    box_grip_state,
    box_slow_zone_mm,
    box_taught_names,
    interpolate_width_mm,
    jig_taught_candidates,
    load_pick_place_config,
    normalize_box_type,
    plan_vertical,
    taught_above_name,
)
from kitting_motion.pick_place_cli import parse_box
from kitting_motion.pose_conv import PoseMM

CONFIG = Path(__file__).resolve().parents[2] / "kitting_bringup" / "config"
TABLE = ((0.0, 1.09), (100.0, 41.79))   # gripper.yaml percent_to_mm (11-24 실측)


def test_box_and_jig_names():
    assert box_taught_names(" premium ") == ("BOX_ABOVE_PREMIUM", "BOX_PICK_PREMIUM")
    assert box_taught_names("BASIC") == ("BOX_ABOVE_BASIC", "BOX_PICK_BASIC")
    assert jig_taught_candidates("premium") == [("JIG_ABOVE_PREMIUM", "JIG_PLACE_PREMIUM"),
                                                ("JIG_ABOVE", "JIG_PLACE")]
    assert jig_taught_candidates(None) == [("JIG_ABOVE", "JIG_PLACE")]
    for bad in ("", "  ", "PRE MIUM", "프리미엄"):
        with pytest.raises(PickPlaceConfigError):
            normalize_box_type(bad)


def test_taught_above_name_pairs():
    assert taught_above_name("SLOT_PICK_S1") == "SLOT_ABOVE_S1"
    assert taught_above_name("HOLE_PLACE_8") == "HOLE_ABOVE_8"
    assert taught_above_name("BOX_PICK_PREMIUM") == "BOX_ABOVE_PREMIUM"
    assert taught_above_name("JIG_PLACE") == "JIG_ABOVE"
    assert taught_above_name("JIG_PLACE_BASIC") == "JIG_ABOVE_BASIC"
    assert taught_above_name("SOMETHING") is None


def test_closed_width_from_table():
    assert interpolate_width_mm(TABLE, 0) == pytest.approx(1.09)
    assert interpolate_width_mm(TABLE, 100) == pytest.approx(41.79)
    assert interpolate_width_mm(TABLE, 50) == pytest.approx((1.09 + 41.79) / 2)


def test_box_grip_state_uses_wall_thickness_not_block_rule():
    closed = 1.09
    handle = 8.0  # 12-02 손잡이 두께 (바깥 벽 4 + 덧붙인 판 4, boxes.yaml grip.wall_thickness_mm)
    assert box_grip_state(8.2, True, handle, closed, 3.0) == GRIP_HOLDING
    assert box_grip_state(1.2, True, handle, closed, 3.0) == GRIP_EMPTY       # 끝까지 닫힘 = 빈손
    assert box_grip_state(4.5, True, handle, closed, 3.0) == GRIP_EMPTY       # 기준 (1.09 + 8) / 2
    assert box_grip_state(4.7, True, handle, closed, 3.0) == GRIP_ABNORMAL    # 기준과 5 mm 사이
    assert box_grip_state(14.0, True, handle, closed, 3.0) == GRIP_ABNORMAL   # 많이 벌어짐
    # 간격을 믿을 수 없거나(V3 전) 두께를 모르면 판정하지 않는다
    assert box_grip_state(8.2, False, handle, closed, 3.0) == GRIP_UNKNOWN
    assert box_grip_state(8.2, True, None, closed, 3.0) == GRIP_UNKNOWN
    assert box_grip_state(8.2, True, 0.0, closed, 3.0) == GRIP_UNKNOWN


def test_box_slow_zone_falls_back_to_slow_zone():
    cell = {"heights": {"slow_zone_mm": 15, "box_slow_zone_mm": 60}}
    assert box_slow_zone_mm(load_pick_place_config(cell, {}, None)) == pytest.approx(60.0)
    cell = {"heights": {"slow_zone_mm": 15, "box_slow_zone_mm": None}}
    assert box_slow_zone_mm(load_pick_place_config(cell, {}, None)) == pytest.approx(15.0)
    with pytest.raises(PickPlaceConfigError):
        load_pick_place_config({"heights": {"box_slow_zone_mm": -1}}, {}, None)


def test_box_vertical_goes_slow_over_box_zone():
    above = PoseMM(-250.0, 560.0, 330.0, 180.0, 0.0, 1.0)
    down, up = plan_vertical(above, (-250.0, 560.0, 180.0), slow_zone_mm=60.0, v_fast=20.0,
                             v_slow=5.0, stage_down="descend", stage_up="lift")
    assert [round(step.target.z, 3) for step in down] == [240.0, 180.0]
    assert [step.speed_pct for step in down] == [20.0, 5.0]
    assert [step.speed_pct for step in up] == [5.0, 20.0]   # 벽이 빠질 때까지 느리게 든다


def test_cli_box_parsing():
    assert parse_box("premium") == "PREMIUM" and parse_box(" BASIC ") == "BASIC"
    with pytest.raises(ValueError):
        parse_box("GOLD")


def test_real_cell_yaml_has_box_keys():
    """실제 cell.yaml: 상자·지그 키가 있다 (교시 전에는 null)."""
    cell = yaml.safe_load((CONFIG / "cell.yaml").read_text(encoding="utf-8"))
    poses = cell.get("poses_deg") or {}
    points = cell.get("taught_points_mm") or {}
    for name in ("BOX_ABOVE_BASIC", "BOX_ABOVE_PREMIUM", "JIG_ABOVE"):
        assert name in poses, name
    for name in ("BOX_PICK_BASIC", "BOX_PICK_PREMIUM", "JIG_PLACE"):
        assert name in points, name
