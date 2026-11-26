import pytest
from kitting_motion import robot_io as rio
from kitting_motion.gripper import Gripper, GripperConfig, GripState
from kitting_motion.pose_conv import PoseMM


class StubIO(rio.RobotIO):
    def __init__(self, replies=None):
        self._ok = ("0",)
        self.sent = []
        self._replies = list(replies or [])

    def call(self, cmd, timeout_s=None):
        self.sent.append(cmd)
        raw = self._replies.pop(0) if self._replies else "0"
        return rio.CmdResult(cmd, raw, raw.split(",")[0] in self._ok, 0.0)


def test_parse_real_responses():
    p = rio.parse_pose("0,-280.097382,596.815552,172.460434,-176.106125,2.404864,0.478621")
    assert p.as_tuple() == pytest.approx((-280.097382, 596.815552, 172.460434, -176.106125, 2.404864, 0.478621))
    j = rio.parse_joints("0,-73.929283,-56.970093,95.312164,-132.740509,-88.735161,15.722415")
    assert j[5] == pytest.approx(15.722415) and len(j) == 6


def test_parse_rejects_error_code_and_wrong_count():
    with pytest.raises(rio.CommandError):
        rio.parse_pose("-1,1,2,3,4,5,6")
    with pytest.raises(rio.CommandError):
        rio.parse_pose("0,1,2,3")
    with pytest.raises(rio.CommandError):
        rio.parse_joints("0,a,b,c,d,e,f")


def test_motion_done_parse():
    assert rio.parse_motion_done("0,1") is True
    assert rio.parse_motion_done("0,0") is False


def test_wait_motion_done_needs_stable_ones():
    io = StubIO(["0,0", "0,0", "0,1", "0,0", "0,1", "0,1"])
    io.wait_motion_done(timeout_s=2, poll_s=0.0, grace_s=0.0, stable=2)
    assert len(io.sent) == 6


def test_wait_motion_done_timeout():
    io = StubIO(["0,0"] * 1000)
    with pytest.raises(rio.CommandError):
        io.wait_motion_done(timeout_s=0.05, poll_s=0.0, grace_s=0.0)


def test_point_bank_sequential_and_overwrite():
    io = StubIO()
    pb = rio.PointBank(io)
    assert pb.store_joint("home", [0, 0, 0, 0, 0, 0]) == "JNT1"
    assert pb.store_joint("pick", [1, 2, 3, 4, 5, 6]) == "JNT2"
    assert pb.store_joint("home", [9, 9, 9, 9, 9, 9]) == "JNT1"
    assert pb.store_cart("above", PoseMM(1, 2, 3, 4, 5, 6)) == "CART1"
    assert io.sent[2] == "JNTPoint(1,9,9,9,9,9,9)"
    assert pb.joint_ref("pick") == "JNT2"


def test_point_bank_failure_does_not_register():
    io = StubIO(["-1"])
    pb = rio.PointBank(io)
    with pytest.raises(rio.CommandError):
        pb.store_joint("home", [0] * 6)
    assert pb.store_joint("home", [0] * 6) == "JNT1"


def test_gripper_sequence_and_state():
    io = StubIO()
    waits = []
    g = Gripper(io, GripperConfig(), sleep=waits.append)
    assert g.state is GripState.UNKNOWN
    g.activate()
    g.open()
    assert g.state is GripState.OPEN
    g.grasp()
    assert g.state is GripState.GRASP and g.last_percent == 60
    g.close()
    assert g.state is GripState.CLOSED
    assert io.sent == ["ActGripper(1,1)", "MoveGripper(1,100)", "MoveGripper(1,60)", "MoveGripper(1,0)"]
    assert waits == [1.5, 1.5, 1.5]


def test_gripper_failure_leaves_unknown():
    io = StubIO(["0", "-1"])
    g = Gripper(io, sleep=lambda s: None)
    g.open()
    with pytest.raises(rio.CommandError):
        g.grasp()
    assert g.state is GripState.UNKNOWN


def test_gripper_rejects_bad_percent():
    with pytest.raises(ValueError):
        Gripper(StubIO(), GripperConfig(grasp_pct=150))
    with pytest.raises(ValueError):
        Gripper(StubIO()).move_percent(-1)
