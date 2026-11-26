"""gripper 시험 (가짜 IO, 가짜 시계 - 실제로 기다리지 않는다)."""
import pytest

from kitting_motion.gripper import GripState, Gripper, GripperConfig, GripperError


class _Res:
    def __init__(self, raw):
        self.raw = raw


class FakeIO:
    def __init__(self, done_replies=()):
        self.cmds, self.done = [], list(done_replies)

    def call_ok(self, cmd, *a, **k):
        self.cmds.append(cmd)
        return _Res("0")

    def call(self, cmd, *a, **k):
        self.cmds.append(cmd)
        return _Res(self.done.pop(0))


class Clock:
    def __init__(self):
        self.t, self.sleeps = 0.0, []

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s

    def __call__(self):
        return self.t


def make(io, **cfg):
    c = Clock()
    return Gripper(io, GripperConfig(**cfg), sleep=c.sleep, clock=c), c


def test_default_waits_fixed_time_and_never_polls():
    io = FakeIO()
    g, c = make(io)
    g.open()
    assert io.cmds == ["MoveGripper(1,100)"]
    assert c.sleeps == [1.5]
    assert g.state is GripState.OPEN and g.last_percent == 100


def test_wait_done_polls_until_status_1():
    io = FakeIO(["0,0,0", "0,0,0", "0,0,1"])
    g, c = make(io, wait_done=True)
    g.grasp()
    assert io.cmds[0] == "MoveGripper(1,60)"
    assert io.cmds[1:] == ["GetGripperMotionDone(0)"] * 3
    assert g.state is GripState.GRASP


def test_wait_done_timeout_leaves_unknown():
    io = FakeIO(["0,0,0"] * 100)
    g, c = make(io, wait_done=True, done_timeout_s=1.0)
    with pytest.raises(GripperError):
        g.close()
    assert g.state is GripState.UNKNOWN and g.last_percent is None


def test_wait_done_fault_raises():
    io = FakeIO(["0,7,0"])
    g, c = make(io, wait_done=True)
    with pytest.raises(GripperError, match="7"):
        g.open()
    assert g.state is GripState.UNKNOWN


def test_percent_validation():
    g, _ = make(FakeIO())
    with pytest.raises(ValueError):
        g.move_percent(101)
    with pytest.raises(ValueError):
        Gripper(FakeIO(), GripperConfig(open_pct=120))
