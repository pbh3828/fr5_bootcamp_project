import pytest
from kitting_motion import motions
from kitting_motion.motions import (Motion, MotionLimits, SafetyError,
                                    TAUGHT_POINTS, TaughtPoint)
from kitting_motion.pose_conv import PoseMM
from kitting_motion.robot_io import CommandError

CUR = [-73.929, -63.524, 90.511, -121.385, -88.735, 15.722]


class FakeIO:
    def __init__(self, joints=CUR):
        self.joints = list(joints)
        self.cmds = []
        self.stops = 0
        self.arrive_at = None
        self.wait_error = None

    def get_joints_deg(self):
        return list(self.joints)

    def call_ok(self, cmd, timeout_s=None):
        self.cmds.append(cmd)

    def call(self, cmd, timeout_s=None):
        if cmd == motions.build_stop():
            self.stops += 1
        else:
            self.cmds.append(cmd)

    def wait_motion_done(self, timeout_s=30.0):
        if self.wait_error:
            raise self.wait_error
        if self.arrive_at is not None:
            self.joints = list(self.arrive_at)


@pytest.fixture
def movej_calls(monkeypatch):
    calls = []

    def fake(ref, vel, tool, user):
        calls.append((ref, vel, tool, user))
        return f"MOVEJ {ref}"
    monkeypatch.setattr(motions, "build_movej_point", fake)
    return calls


def make(io, dry=False, **kw):
    return Motion(io, dry_run=dry, sleep=lambda s: None, log=lambda m: None, **kw)


P9 = TAUGHT_POINTS["Place9"]


def test_taught_points_loaded():
    assert len(TAUGHT_POINTS) == 13
    assert TAUGHT_POINTS["Place2"].pose.z == pytest.approx(220.979)
    assert P9.joints_deg[1] == pytest.approx(-56.971)


def test_limits_cover_all_taught_points_with_margin():
    lim = MotionLimits.from_taught()
    assert lim.xyz_min[0] == pytest.approx(-543.076 - 30)
    assert lim.xyz_max[2] == pytest.approx(364.335 + 30)
    assert lim.joint_min[0] == pytest.approx(-88.928 - 10)
    for p in TAUGHT_POINTS.values():
        assert all(lo <= v <= hi for v, lo, hi in zip(p.joints_deg, lim.joint_min, lim.joint_max))


def test_dry_run_sends_nothing():
    io = FakeIO()
    make(io, dry=True).move_joint_to(P9, 3.0)
    assert io.cmds == [] and io.stops == 0


def test_live_sequence_and_arguments(movej_calls):
    io = FakeIO()
    io.arrive_at = P9.joints_deg
    final = make(io).move_joint_to(P9, 3.0)
    assert movej_calls == [("JNT1", 3.0, 0, 0)]
    assert len(io.cmds) == 2 and io.cmds[1] == "MOVEJ JNT1"
    assert final == list(P9.joints_deg) and io.stops == 0


@pytest.mark.parametrize("speed", [0, -1, 10.1, 50])
def test_speed_rejected_not_clamped(speed, movej_calls):
    io = FakeIO()
    with pytest.raises(SafetyError):
        make(io).move_joint_to(P9, speed)
    assert io.cmds == [] and movej_calls == []


def test_target_joint_out_of_range_rejected(movej_calls):
    bad = TaughtPoint("Bad", (150.0, -60, 100, -130, -88, 10), PoseMM(-200, 500, 200, -176, 2, 0))
    io = FakeIO()
    with pytest.raises(SafetyError, match="J1"):
        make(io).move_joint_to(bad, 3.0)
    assert io.cmds == []


def test_target_xyz_out_of_box_rejected(movej_calls):
    bad = TaughtPoint("Bad", P9.joints_deg, PoseMM(-280, 500, 50, -176, 2, 0))
    io = FakeIO()
    with pytest.raises(SafetyError, match="Z"):
        make(io).move_joint_to(bad, 3.0)
    assert io.cmds == []


def test_current_pose_out_of_range_rejected(movej_calls):
    io = FakeIO([170.0, -60, 100, -130, -88, 10])
    with pytest.raises(SafetyError, match="현재"):
        make(io).move_joint_to(P9, 3.0)
    assert io.cmds == []


def test_big_step_rejected(movej_calls):
    io = FakeIO(TAUGHT_POINTS["RightCenter"].joints_deg)
    with pytest.raises(SafetyError, match="중간 점"):
        make(io).move_joint_to(TAUGHT_POINTS["LeftCenter"], 3.0)
    assert io.cmds == []


def test_arrival_error_triggers_stop(movej_calls):
    io = FakeIO()
    io.arrive_at = [v + 3.0 for v in P9.joints_deg]
    with pytest.raises(SafetyError, match="도착 오차"):
        make(io).move_joint_to(P9, 3.0)
    assert io.stops == 1


def test_wait_failure_and_ctrl_c_stop_the_arm(movej_calls):
    for err in (CommandError("시간 초과"), KeyboardInterrupt()):
        io = FakeIO()
        io.wait_error = err
        with pytest.raises(type(err)):
            make(io).move_joint_to(P9, 3.0)
        assert io.stops == 1
