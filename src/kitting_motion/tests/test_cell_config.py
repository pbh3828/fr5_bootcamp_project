import copy

import pytest
import yaml

from kitting_motion.cell_config import (CellConfigError, HARD_MAX_SPEED_PCT,
                                        default_cell_path, load_cell)
from kitting_motion.motions import MotionLimits, TAUGHT_POINTS


@pytest.fixture
def raw():
    return yaml.safe_load(default_cell_path().read_text(encoding="utf-8"))


def write(tmp_path, data):
    p = tmp_path / "cell.yaml"
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return p


def test_default_cell_matches_motions_table():
    cfg = load_cell()
    assert set(cfg.points) == set(TAUGHT_POINTS)
    for name, p in TAUGHT_POINTS.items():
        assert cfg.points[name].joints_deg == pytest.approx(p.joints_deg)
        assert cfg.points[name].pose.as_tuple() == pytest.approx(p.pose.as_tuple())


def test_default_cell_limits_and_gripper():
    cfg = load_cell()
    ref = MotionLimits.from_taught()
    assert cfg.limits == ref
    assert cfg.big_limits.max_joint_step_deg == 100.0
    assert cfg.gripper.grasp_percent == 57
    assert cfg.default_speed_pct == 3.0
    assert cfg.pick_point == "Origin" and cfg.approach_point == "RightCenter"
    assert cfg.place_points == [f"Place{i}" for i in range(1, 10)]
    assert ("Origin", "RightCenter") in cfg.big_hops


def test_missing_file(tmp_path):
    with pytest.raises(CellConfigError, match="읽을 수 없습니다"):
        load_cell(tmp_path / "none.yaml")


def test_wrong_joint_count(tmp_path, raw):
    raw["points"]["Place1"]["joints_deg"] = [1, 2, 3]
    with pytest.raises(CellConfigError, match="6개"):
        load_cell(write(tmp_path, raw))


def test_non_numeric_and_nan(tmp_path, raw):
    raw["points"]["Place1"]["pose"][0] = "abc"
    with pytest.raises(CellConfigError, match="숫자"):
        load_cell(write(tmp_path, raw))
    raw2 = yaml.safe_load(default_cell_path().read_text(encoding="utf-8"))
    raw2["points"]["Place1"]["pose"][0] = float("nan")
    with pytest.raises(CellConfigError, match="숫자"):
        load_cell(write(tmp_path, raw2))


@pytest.mark.parametrize("speed", [0, -1, HARD_MAX_SPEED_PCT + 0.1, 50])
def test_max_speed_rejected(tmp_path, raw, speed):
    raw["limits"]["max_speed_pct"] = speed
    with pytest.raises(CellConfigError, match="max_speed_pct"):
        load_cell(write(tmp_path, raw))


def test_default_speed_above_max_rejected(tmp_path, raw):
    raw["limits"]["default_speed_pct"] = 8.0
    raw["limits"]["max_speed_pct"] = 5.0
    with pytest.raises(CellConfigError, match="default_speed_pct"):
        load_cell(write(tmp_path, raw))


def test_step_order_rejected(tmp_path, raw):
    raw["limits"]["max_joint_step_deg"] = 120.0
    with pytest.raises(CellConfigError, match="big_step_deg"):
        load_cell(write(tmp_path, raw))


def test_grasp_gap_rejected(tmp_path, raw):
    for bad in (0, -3, 60.0):
        r = copy.deepcopy(raw)
        r["gripper"]["grasp_gap_mm"] = bad
        with pytest.raises(CellConfigError, match="grasp_gap_mm"):
            load_cell(write(tmp_path, r))


def test_unknown_point_in_sequence(tmp_path, raw):
    raw["sequence"]["pick_point"] = "Nowhere"
    with pytest.raises(CellConfigError, match="Nowhere"):
        load_cell(write(tmp_path, raw))


def test_unknown_point_in_places_and_hops(tmp_path, raw):
    r = copy.deepcopy(raw)
    r["sequence"]["place_points"].append("Place10")
    with pytest.raises(CellConfigError, match="Place10"):
        load_cell(write(tmp_path, r))
    r = copy.deepcopy(raw)
    r["sequence"]["big_hops"] = [["Origin", "Mars"]]
    with pytest.raises(CellConfigError, match="Mars"):
        load_cell(write(tmp_path, r))


def test_missing_section(tmp_path, raw):
    del raw["gripper"]
    with pytest.raises(CellConfigError, match="gripper"):
        load_cell(write(tmp_path, raw))
