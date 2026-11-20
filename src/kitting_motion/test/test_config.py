"""
==============================================================================
test_config.py
설정 읽기(RT-7)의 단위 시험이다: 단위 변환, null 키 목록, 액션에 필요한 값 확인.
ROS 없이 돌아간다.

[사용] cd src/kitting_motion && python3 -m pytest test/test_config.py -q
[근거] D09 10.1 RT-7 / D09 9절 (9.1 cell.yaml, 9.2 gripper.yaml), CONVENTIONS 3절
[주의] test_repo_* 시험은 저장소의 실제 YAML 을 읽는다. 실측값을 채워도 깨지지 않게
       '구조'만 확인한다 (자리 S1~S9, 자세 이름, 다른 파트가 읽는 키의 꼴).
==============================================================================
"""

import math

import pytest
import yaml
from conftest import CONFIG_DIR, filled_cell, filled_gripper, make_cfg

from kitting_motion import config as c
from kitting_motion.codes import PickSource, PlaceTarget

#: D07 7절이 정한 이름 붙은 자세 (SLOT_VIEW_<slot_id> 는 자리 9개)
POSE_NAMES = ["HOME", "TRANSIT", "BOX_VIEW", "WEBCAM_CHECK", "SHELF_VIEW_ALL", "NG_TRAY_VIEW"] + [
    f"SLOT_VIEW_S{i}" for i in range(1, 10)
]
SLOT_IDS = [f"S{i}" for i in range(1, 10)]


def empty_cell() -> dict:
    """실측 전 cell.yaml 내용 (D09 9.1 예시처럼 재야 할 값이 모두 null)."""
    cell = filled_cell()
    cell["robot"]["j6_ref_deg"] = None
    cell["robot"]["joint_limits_deg"] = None
    cell["robot"]["protective_stop_codes"] = None
    cell["tcp"] = {"parent_link": None, "xyz_mm": [None, None, None], "camera_axis": None}
    cell["heights"]["safe_height_m"] = None
    cell["poses_deg"] = {"HOME": None}
    empty_slot = {"center_xy_m": [None, None], "floor_z_m": None, "yaw_deg": None}
    cell["slots"] = {"S1": {**empty_slot, "camera_side": None}}
    cell["ng_tray"] = {"center_xy_m": [None, None], "floor_z_m": None}
    cell["ref_marker"] = {"id": 0, "xyz_m": [None, None, None]}
    cell["moveit"] = {"group_name": None}
    return cell


# ---------------- 단위 변환 (CONVENTIONS 3절) ----------------
def test_units_are_converted_once_at_load(full_cfg):
    """D09 9절: _mm, _deg 값은 읽을 때 한 번 m, rad 로 바뀐다."""
    robot, heights, grip = full_cfg.robot, full_cfg.heights, full_cfg.gripper
    assert robot.arrive_joint_rad == pytest.approx(math.radians(0.5))
    assert robot.arrive_pos_m == pytest.approx(0.001)
    assert robot.arrive_rot_rad == pytest.approx(math.radians(1.0))
    assert robot.joint_limit_margin_rad == pytest.approx(math.radians(5.0))
    assert robot.place_yaw_offset_rad == pytest.approx(math.pi / 2)
    assert robot.j6_ref_rad == 0.0
    assert robot.joint_limits_rad[0] == pytest.approx((math.radians(-175), math.radians(175)))
    assert (heights.safe_height_m, heights.approach_m) == pytest.approx((0.30, 0.060))
    assert (heights.slow_zone_m, heights.release_above_plate_m) == pytest.approx((0.015, 0.003))
    assert (heights.release_above_slot_m, heights.release_above_ng_m) == pytest.approx(
        (0.002, 0.03)
    )
    assert full_cfg.tcp.xyz_m == pytest.approx((0.0, 0.0, 0.150))
    assert full_cfg.poses_rad["HOME"] == pytest.approx(
        tuple(math.radians(v) for v in (0, -90, 90, -90, -90, 0))
    )
    assert full_cfg.slots["S1"].yaw_rad == 0.0 and full_cfg.slots["S6"].camera_side == "+x"
    assert (grip.expected_width_m, grip.width_tolerance_m) == pytest.approx((0.025, 0.003))
    assert (grip.empty_below_m, grip.open_width_m) == pytest.approx((0.005, 0.040))
    assert grip.grip_depth_m == pytest.approx({"1x1": 0.012, "1x2": 0.012, "2x2": 0.015})
    assert grip.percent_to_m == ((0.0, 0.0), (100.0, 0.040))
    assert full_cfg.seated_top_m == pytest.approx(0.010)
    assert full_cfg.timeouts.place_s == 90.0
    assert full_cfg.moveit.line_jump_max_rad == pytest.approx(math.radians(10.0))


def test_defaults_follow_the_design_document():
    """D09 9절: 키가 없으면 D09 5~8절의 기본값을 쓴다."""
    cfg = c.build_config({}, {})
    robot, grip = cfg.robot, cfg.gripper
    assert (robot.speed_scale_percent, robot.v_movej) == (10, 30)
    assert (robot.v_movel_fast, robot.v_movel_slow) == (20, 5)
    assert (robot.tool_num, robot.user_num, robot.arrive_consecutive) == (1, 0, 3)
    assert (robot.cmd_timeout_s, robot.state_timeout_s) == (2.0, 0.5)
    assert robot.joint_names == ("j1", "j2", "j3", "j4", "j5", "j6")
    assert robot.stop_command is None  # 정지 명령은 기본값을 지어내지 않는다 (미정)
    assert cfg.heights.approach_m == pytest.approx(0.060)
    assert (grip.index, grip.open_percent, grip.close_percent) == (1, 100, 0)
    assert (grip.motion_timeout_s, grip.verified) == (3.0, False)
    assert cfg.moveit.line_points == 5 and cfg.moveit.ik_timeout_s == 0.1
    assert cfg.tcp.rpy_rad == (0.0, 0.0, 0.0)


def test_item_size_lookup(full_cfg):
    """품목 크기는 products.yaml 에서 찾고, 없으면 코드 앞부분(<크기>_<색>)으로 안다."""
    assert full_cfg.size_of("2x2_red") == "2x2"
    assert full_cfg.size_of("1x2_purple") == "1x2"  # products 에 없지만 이름으로 안다
    assert full_cfg.size_of("banana") is None


# ---------------- RT-7 null 키 (D09 9절) ----------------
def test_rt7_null_keys_are_listed():
    """RT-7: 값이 null 인 키를 모두 찾아 경고에 쓸 목록으로 만든다."""
    cfg = make_cfg(empty_cell())
    keys = set(cfg.null_keys)
    for expected in (
        "cell.yaml: robot.j6_ref_deg",
        "cell.yaml: tcp.parent_link",
        "cell.yaml: tcp.xyz_mm",  # 성분이 모두 null 이면 한 줄로 줄인다
        "cell.yaml: tcp.camera_axis",
        "cell.yaml: heights.safe_height_m",
        "cell.yaml: poses_deg.HOME",
        "cell.yaml: slots.S1.center_xy_m",
        "cell.yaml: slots.S1.camera_side",
        "cell.yaml: ng_tray.floor_z_m",
        "cell.yaml: collision_objects[ng_tray].size_m",
        "cell.yaml: moveit.group_name",
    ):
        assert expected in keys
    assert not any("speed_scale_percent" in k for k in keys)  # 값이 있는 키는 없다


def test_rt7_null_stays_none_not_zero():
    """RT-7: null 은 None 으로 남는다. 0으로 바꾸면 재지 않은 위치로 움직일 수 있다."""
    cfg = make_cfg(empty_cell())
    assert cfg.heights.safe_height_m is None and cfg.robot.j6_ref_rad is None
    assert cfg.tcp.xyz_m == (None, None, None) and not cfg.tcp.xyz_known
    assert cfg.poses_rad["HOME"] is None
    assert cfg.slots["S1"].center_xy_m == (None, None) and cfg.slots["S1"].yaw_rad is None
    assert not cfg.ng_tray.known and cfg.robot.joint_limits_rad is None


def test_rt7_partial_null_vector_is_reported_per_element():
    """RT-7: 목록의 일부만 null 이면 그 성분을 알려 준다."""
    assert c.find_null_keys({"tcp": {"xyz_mm": [0.0, None, 150.0]}}) == ["tcp.xyz_mm[1]"]
    assert c.find_null_keys({"a": None, "b": {"c": [None, None]}, "d": 1}) == ["a", "b.c"]
    assert c.find_null_keys({"percent_to_mm": [[0, 0.0], [100, 40.0]]}) == []


def test_rt7_filled_config_misses_nothing(full_cfg):
    """RT-7: 값을 모두 채우면 어떤 액션도 막히지 않는다."""
    assert c.missing_for_go_pose(full_cfg, "HOME") == []
    assert c.missing_for_go_pose(full_cfg, "SAFE_LIFT") == []
    assert c.missing_for_pick(full_cfg, PickSource.SLOT, "S1", "1x1_yellow") == []
    assert c.missing_for_pick(full_cfg, PickSource.HOLE, "", "2x2_red") == []
    for target in (PlaceTarget.HOLE, PlaceTarget.NG_TRAY):
        assert c.missing_for_place(full_cfg, target, "") == []
    assert c.missing_for_place(full_cfg, PlaceTarget.SHELF_SLOT, "S6") == []
    assert c.missing_for_reach(full_cfg) == []


def test_rt7_actions_needing_null_values_are_blocked():
    """RT-7: null 값이 필요한 액션은 그 키 이름을 돌려준다 (node.py 가 208로 끝낸다)."""
    cfg = make_cfg(empty_cell())
    # 안전 높이가 없으면 모든 이동 액션이 막힌다
    for missing in (
        c.missing_for_go_pose(cfg, "SAFE_LIFT"),
        c.missing_for_pick(cfg, PickSource.SLOT, "S1", "1x1_yellow"),
        c.missing_for_place(cfg, PlaceTarget.HOLE, ""),
    ):
        assert "cell.yaml: heights.safe_height_m" in missing
    assert "cell.yaml: poses_deg.HOME" in c.missing_for_go_pose(cfg, "HOME")
    pick = c.missing_for_pick(cfg, PickSource.SLOT, "S1", "1x1_yellow")
    assert "cell.yaml: robot.j6_ref_deg" in pick
    assert "cell.yaml: slots.S1.camera_side" in pick and "cell.yaml: tcp.camera_axis" in pick
    assert "cell.yaml: ng_tray (center_xy_m, floor_z_m)" in c.missing_for_place(
        cfg, PlaceTarget.NG_TRAY, ""
    )
    reach = c.missing_for_reach(cfg)
    assert reach == [
        "cell.yaml: tcp.parent_link",
        "cell.yaml: tcp.xyz_mm",
        "cell.yaml: moveit.group_name",
        "cell.yaml: robot.j6_ref_deg",
    ]


def test_rt7_each_missing_value_blocks_only_its_actions():
    """RT-7: 값 하나가 없을 때 그 값이 필요한 액션만 막힌다."""
    cell = filled_cell()
    cell["ng_tray"]["floor_z_m"] = None
    cfg = make_cfg(cell)
    assert c.missing_for_place(cfg, PlaceTarget.NG_TRAY, "") != []
    assert c.missing_for_place(cfg, PlaceTarget.HOLE, "") == []
    assert c.missing_for_pick(cfg, PickSource.SLOT, "S1", "1x1_yellow") == []

    cell = filled_cell()
    cell["robot"]["stop_command"] = None  # 세울 수 없으면 움직이지 않는다
    cfg = make_cfg(cell)
    assert "cell.yaml: robot.stop_command" in c.missing_for_go_pose(cfg, "SAFE_LIFT")
    assert "cell.yaml: robot.stop_command" in c.missing_for_place(cfg, PlaceTarget.HOLE, "")

    cell = filled_cell()
    cell["slots"]["S1"]["camera_side"] = None
    cfg = make_cfg(cell)
    assert c.missing_for_pick(cfg, PickSource.SLOT, "S1", "1x1_yellow") != []
    assert c.missing_for_pick(cfg, PickSource.SLOT, "S6", "1x1_yellow") == []
    assert c.missing_for_pick(cfg, PickSource.HOLE, "", "1x1_yellow") == []  # 구멍은 제약 없음


def test_rt7_unknown_names_are_blocked(full_cfg):
    """RT-7: cell.yaml 에 없는 자세, 없는 자리, 크기를 모르는 품목도 막는다."""
    assert "없는 이름" in c.missing_for_go_pose(full_cfg, "NO_SUCH_POSE")[0]
    assert "없는 자리" in c.missing_for_pick(full_cfg, PickSource.SLOT, "S99", "1x1_yellow")[0]
    assert "크기를 모름" in c.missing_for_pick(full_cfg, PickSource.SLOT, "S1", "banana")[0]


def test_rt7_missing_task_timeouts_block_actions():
    """RT-7: task.yaml 의 시간 제한이 없으면 그 액션은 막힌다 (끝없이 기다리지 않게)."""
    cfg = c.build_config(filled_cell(), filled_gripper(), task={"timeouts_s": {"pick": 60}})
    assert "task.yaml: timeouts_s.go_pose" in c.missing_for_go_pose(cfg, "HOME")
    assert "task.yaml: timeouts_s.place" in c.missing_for_place(cfg, PlaceTarget.HOLE, "")
    assert not any("timeouts_s" in k for k in c.missing_for_pick(cfg, 0, "S1", "1x1_yellow"))


# ---------------- 형식 오류 ----------------
# @pytest.mark.parametrize: 같은 시험을 값만 바꿔 여러 번 돌린다.
@pytest.mark.parametrize(
    "section, key, bad",
    [
        ("robot", "v_movej", "fast"),
        ("robot", "joint_names", ["j1", "j2"]),
        ("robot", "joint_limits_deg", [[-175, 175]]),
        ("tcp", "xyz_mm", [0.0, 0.0]),
        ("tcp", "camera_axis", "up"),
        ("poses_deg", "HOME", [0.0, 1.0, 2.0]),
        ("heights", "safe_height_m", "high"),
    ],
)
def test_wrong_format_is_an_error(section, key, bad):
    """형식이 틀린 값은 null 과 달리 ConfigError 다 (노드가 시작하지 않는다)."""
    cell = filled_cell()
    cell[section][key] = bad
    with pytest.raises(c.ConfigError):
        make_cfg(cell)


def test_missing_file_is_an_error():
    """cell.yaml 이나 gripper.yaml 이 없으면 ConfigError 다."""
    with pytest.raises(c.ConfigError, match="cell.yaml"):
        c.load_config(str(CONFIG_DIR / "no_such_folder"))


# ---------------- 저장소의 실제 YAML ----------------
def test_repo_yaml_loads(cfg):
    """저장소의 cell.yaml 과 gripper.yaml 이 형식 오류 없이 읽힌다."""
    assert list(cfg.slots) == SLOT_IDS
    assert set(POSE_NAMES) <= set(cfg.poses_rad)
    assert len(cfg.robot.joint_names) == 6
    assert set(cfg.gripper.grip_depth_m) == {"1x1", "1x2", "2x2"}
    names = [o.name for o in cfg.collision_objects]
    assert names == ["worktable", "shelf_table", "box_jig", "ng_tray", "wrist_camera"]


def test_repo_cell_yaml_keeps_the_shared_schema():
    """다른 파트(C, 가짜 노드)가 이미 읽는 cell.yaml 구조가 그대로다."""
    # with: 블록을 나갈 때 파일을 자동으로 닫는다.
    with open(CONFIG_DIR / "cell.yaml", encoding="utf-8") as f:
        cell = yaml.safe_load(f)
    for key in ("robot", "tcp", "heights", "poses_deg", "slots", "ng_tray", "ref_marker"):
        assert key in cell
    assert "collision_objects" in cell
    for slot_id in SLOT_IDS:
        slot = cell["slots"][slot_id]
        assert set(slot) == {"center_xy_m", "floor_z_m", "yaw_deg", "camera_side"}
        assert isinstance(slot["center_xy_m"], list) and len(slot["center_xy_m"]) == 2
    assert set(cell["ng_tray"]) == {"center_xy_m", "floor_z_m"}
    assert len(cell["ng_tray"]["center_xy_m"]) == 2
    for name in POSE_NAMES:
        value = cell["poses_deg"][name]
        assert value is None or len(value) == 6
    assert len(cell["robot"]["joint_names"]) == 6


def test_repo_gripper_yaml_has_every_key():
    """gripper.yaml 에 D09 9.2의 키가 모두 있다."""
    with open(CONFIG_DIR / "gripper.yaml", encoding="utf-8") as f:
        grip = yaml.safe_load(f)
    for key in (
        "index",
        "open_percent",
        "close_percent",
        "speed_percent",
        "force_percent",
        "motion_timeout_s",
        "open_width_mm",
        "expected_width_mm",
        "width_tolerance_mm",
        "empty_below_mm",
        "grip_depth_mm",
        "percent_to_mm",
        "verified",
    ):
        assert key in grip
