"""Pick·Place 경로 계산과 명령 순서를 로봇·ROS 없이 검증한다.

[사용] cd src/kitting_motion && python3 -m pytest -q tests
실제 cell.yaml 은 고치지 않는다. 비어 있는 값은 시험 안에서만 가짜 값으로 채운다.
"""
import copy
import math
import re
from pathlib import Path

import pytest
import yaml

from kitting_motion.gripper import Gripper, GripperConfig
from kitting_motion.motions import (SOURCE_BOX, SOURCE_HOLE, SOURCE_SLOT, TARGET_HOLE,
                                    TARGET_JIG, TARGET_NG_TRAY, TARGET_SHELF_SLOT, Motion,
                                    MotionLimits, PickPlaceConfigError, SafetyError,
                                    load_pick_place_config, pick_result_code, plan_pick, plan_place)
from kitting_motion.pose_conv import PoseMM, choose_yaw

CONFIG = Path(__file__).resolve().parents[2] / "kitting_bringup" / "config"


def _yaml(name):
    with (CONFIG / name).open() as stream:
        return yaml.safe_load(stream)


CELL, GRIPPER, BOXES = _yaml("cell.yaml"), _yaml("gripper.yaml"), _yaml("boxes.yaml")


def filled_cell():
    """시험용: 비어 있는 높이·NG 트레이만 가짜 값으로 채운 cell.yaml."""
    cell = copy.deepcopy(CELL)
    cell["heights"]["safe_height_m"] = 0.30
    cell["ng_tray"] = {"center_xy_m": [0.30, -0.40], "floor_z_m": 0.02}
    return cell


CFG = load_pick_place_config(filled_cell(), GRIPPER, BOXES)
HIGH = PoseMM(-88.0, 656.0, 414.0, 180.0, 0.0, 0.0)   # 지금 로봇처럼 안전 높이보다 높은 자세
LOW = PoseMM(400.0, 0.0, 120.0, 180.0, 0.0, 10.0)      # 안전 높이보다 낮은 자세


def z_list(steps):
    return [round(step.target.z, 3) for step in steps]


def test_real_cell_yaml_is_blocked_until_measured():
    if (CELL.get("heights") or {}).get("safe_height_m") is not None:
        pytest.skip("cell.yaml safe_height_m 가 이미 측정돼 있습니다 (12-01)")
    cfg = load_pick_place_config(CELL, GRIPPER, BOXES)
    assert "heights.safe_height_m" in cfg.missing
    with pytest.raises(PickPlaceConfigError, match="safe_height_m"):
        plan_pick(cfg, source_type=SOURCE_SLOT, item_code="1x1_yellow",
                  top_xyz_m=(0.4, 0.0, 0.05), grasp_yaw_rad=0.0, current=HIGH)


def test_pick_slot_heights_and_order():
    plan = plan_pick(CFG, source_type=SOURCE_SLOT, item_code="1x1_yellow",
                     top_xyz_m=(0.40, 0.10, 0.05), grasp_yaw_rad=0.0, current=HIGH)
    assert list(plan) == ["approach", "descend", "close", "lift"]
    assert z_list(plan["approach"]) == [300.0, 110.0]       # 안전 높이 → 윗면 + 60 mm
    assert z_list(plan["descend"]) == [38.0]                 # 윗면 − 12 mm (1x1 grip_depth)
    assert plan["close"] == []
    assert z_list(plan["lift"]) == [110.0, 300.0]
    assert plan["descend"][0].speed_pct == CELL["robot"]["v_movel_slow"]
    first = plan["approach"][0].target
    assert (round(first.x), round(first.y), first.rx, first.ry) == (400, 100, 180.0, 0.0)


def test_pick_from_low_pose_lifts_first_and_2x2_depth():
    plan = plan_pick(CFG, source_type=SOURCE_SLOT, item_code="2x2_red",
                     top_xyz_m=(0.40, 0.10, 0.075), grasp_yaw_rad=0.0, current=LOW)
    first = plan["approach"][0]
    assert (first.target.x, first.target.y, first.target.z) == (LOW.x, LOW.y, 300.0)  # 수직 상승부터
    assert z_list(plan["descend"]) == [60.0]                 # 2x2 는 15 mm


def test_pick_from_hole_uses_protrusion():
    plan = plan_pick(CFG, source_type=SOURCE_HOLE, item_code="1x2_purple",
                     top_xyz_m=(0.40, 0.10, 0.05), grasp_yaw_rad=0.0, current=HIGH)
    # 벽 위로 나온 14 mm − 3 mm = 11 mm < 12 mm
    assert z_list(plan["descend"]) == [39.0]


def test_place_hole_release_height_and_yaw():
    plan = plan_place(CFG, target_type=TARGET_HOLE, target_xyz_m=(0.30, 0.20, 0.04),
                      hole_yaw_rad=0.0, current=HIGH)
    assert list(plan) == ["transit", "above_target", "descend", "release", "retreat"]
    # 손가락 끝 = 벽 윗면 + 이웃 블록 14 mm + 여유 2 mm = 56 mm
    assert z_list(plan["descend"]) == [71.0, 56.0]
    assert z_list(plan["above_target"]) == [116.0]
    assert z_list(plan["retreat"]) == [116.0, 300.0]
    assert abs(plan["transit"][-1].target.rz) == 90.0         # 구멍 긴 축 + 90°


def test_place_other_targets_and_unsupported():
    shelf = plan_place(CFG, target_type=TARGET_SHELF_SLOT, target_xyz_m=(0.3, -0.2, 0.05),
                       hole_yaw_rad=1.0, current=LOW)
    assert z_list(shelf["descend"])[-1] == 52.0              # 윗면 + 2 mm
    assert shelf["transit"][-1].target.rz == LOW.rz          # 든 방향 그대로
    ng = plan_place(CFG, target_type=TARGET_NG_TRAY, target_xyz_m=None, hole_yaw_rad=0.0, current=HIGH)
    assert z_list(ng["descend"])[-1] == 50.0                 # 바닥 20 mm + 30 mm
    with pytest.raises(PickPlaceConfigError, match="TARGET_JIG"):
        plan_place(CFG, target_type=TARGET_JIG, target_xyz_m=None, hole_yaw_rad=0.0, current=HIGH)
    with pytest.raises(PickPlaceConfigError, match="SOURCE_BOX"):
        plan_pick(CFG, source_type=SOURCE_BOX, item_code="BASIC",
                  top_xyz_m=(0.3, 0.0, 0.05), grasp_yaw_rad=0.0, current=HIGH)
    with pytest.raises(PickPlaceConfigError, match="작업 반경"):
        plan_pick(CFG, source_type=SOURCE_SLOT, item_code="1x1_yellow",
                  top_xyz_m=(1.2, 0.0, 0.05), grasp_yaw_rad=0.0, current=HIGH)
    no_ng = load_pick_place_config(dict(filled_cell(), ng_tray={"center_xy_m": [None, None], "floor_z_m": None}),
                                   GRIPPER, BOXES)
    with pytest.raises(PickPlaceConfigError, match="ng_tray"):
        plan_place(no_ng, target_type=TARGET_NG_TRAY, target_xyz_m=None, hole_yaw_rad=0.0, current=HIGH)


def test_yaw_choice_and_result_code():
    assert choose_yaw(10.0, 0.0) == 10.0
    assert choose_yaw(10.0, -170.0) == -170.0                # 180° 뒤집은 후보가 손목에 더 가깝다
    assert pick_result_code(1, verified=False) == 0          # 검증 전에는 판정하지 않음
    assert (pick_result_code(0, True), pick_result_code(1, True), pick_result_code(2, True)) == (0, 103, 104)


# ---------------- 명령 순서 (가짜 Command Server) ----------------
class FakeIO:
    """보낸 명령을 기록하고, MoveL 목표에 바로 도착한 것처럼 답한다."""

    def __init__(self, start=HIGH):
        self.commands, self.pose, self.points, self.grip = [], start, {}, 0.0

    def call(self, cmd, timeout_s=None, log=True):
        from kitting_motion.robot_io import CmdResult
        self.commands.append(cmd)
        raw = "0"
        match = re.match(r"CARTPoint\((\d+),(.*)\)", cmd)
        if match:
            self.points[f"CART{match.group(1)}"] = PoseMM(*map(float, match.group(2).split(",")))
        match = re.match(r"MoveL\((CART\d+),", cmd)
        if match:
            self.pose = self.points[match.group(1)]
        match = re.match(r"MoveGripper\(1,(\d+)\)", cmd)
        if match:
            self.grip = float(match.group(1))
        if cmd.startswith("GetGripperCurPosition"):
            raw = f"0,0,{self.grip}"
        return CmdResult(cmd, raw, True, 0.0)

    def call_ok(self, cmd, timeout_s=None, log=True):
        return self.call(cmd, timeout_s, log)

    def get_tcp_pose(self):
        return self.pose

    def get_joints_deg(self):
        return [0.0] * 6

    def motion_done(self):
        return True


def make_motion(io, dry_run):
    limits = MotionLimits(max_speed_pct=30, arrive_tol_deg=0.5, joint_min=(-170,) * 6,
                          joint_max=(170,) * 6, arrive_tol_mm=1.0, arrive_tol_rot_deg=1.0)
    return Motion(io, points={}, limits=limits, default_speed_pct=30, tool=1, user=0,
                  speed_scale_pct=10, dry_run=dry_run, sleep=lambda _: None, log=lambda _: None)


def run_pick(io, dry_run):
    """node.py _execute_pick 과 같은 순서로 실행한다 (ROS 없이)."""
    motion = make_motion(io, dry_run)
    gripper = Gripper(io, GripperConfig(), motion_done=lambda: True, dry_run=dry_run,
                      sleep=lambda _: None, log=lambda _: None)
    plan = plan_pick(CFG, source_type=SOURCE_SLOT, item_code="1x1_yellow",
                     top_xyz_m=(0.40, 0.10, 0.05), grasp_yaw_rad=0.0, current=motion.current_tcp())
    if not dry_run:
        gripper.activate()
    gripper.open()
    for stage in ("approach", "descend"):
        for n, step in enumerate(plan[stage]):
            motion.move_linear(f"{stage}{n}", step.target, step.speed_pct)
    gripper.close()
    for n, step in enumerate(plan["lift"]):
        motion.move_linear(f"lift{n}", step.target, step.speed_pct)
    return gripper.read_state()


def test_dry_run_sends_no_motion_commands():
    io = FakeIO()
    run_pick(io, dry_run=True)
    moving = [c for c in io.commands if c.split("(")[0] in
              ("MoveL", "MoveJ", "CARTPoint", "MoveGripper", "ActGripper", "SetSpeed")]
    assert moving == []                                      # 조회 명령만 나간다


def test_real_run_command_order():
    io = FakeIO()
    reading = run_pick(io, dry_run=False)
    names = [c.split("(")[0] for c in io.commands if not c.startswith("Get")]
    assert names == ["ActGripper", "MoveGripper",
                     "SetSpeed", "CARTPoint", "MoveL",       # 안전 높이에서 블록 위로
                     "CARTPoint", "MoveL",                    # approach 높이로 하강
                     "CARTPoint", "MoveL",                    # 잡는 깊이까지 천천히
                     "MoveGripper",                           # 닫기
                     "CARTPoint", "MoveL", "CARTPoint", "MoveL"]  # 들기
    assert "MoveGripper(1,100)" in io.commands and "MoveGripper(1,0)" in io.commands
    assert io.pose.z == 300.0                                # 끝은 안전 높이
    assert reading.verified is False


def test_move_linear_rejects_bad_arrival():
    class Drift(FakeIO):
        def get_tcp_pose(self):
            pose = super().get_tcp_pose()
            return PoseMM(pose.x + 5.0, pose.y, pose.z, pose.rx, pose.ry, pose.rz)

    io = Drift()
    motion = make_motion(io, dry_run=False)
    with pytest.raises(SafetyError, match="도착 오차"):
        motion.move_linear("drift", PoseMM(400, 0, 300, 180, 0, 0), 20)
    assert io.commands[-1] == "StopMotion()"
    assert math.isfinite(io.pose.z)
