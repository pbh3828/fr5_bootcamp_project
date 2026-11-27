import pytest
from kitting_motion import demo_origin_places as demo
from kitting_motion import motions
from kitting_motion.motions import Motion, MotionLimits, SafetyError, TAUGHT_POINTS

P9 = TAUGHT_POINTS["Place9"]


class FakeIO:
    def __init__(self, joints):
        self.joints = list(joints)
        self.points = {}
        self.target = None
        self.moves = []
        self.stops = 0

    def get_joints_deg(self):
        return list(self.joints)

    def call_ok(self, cmd, timeout_s=None):
        if cmd.startswith("MOVEJ "):
            name = cmd.split()[1]
            self.target = self.points[name]
            self.moves.append(name)

    def call(self, cmd, timeout_s=None):
        self.stops += cmd == motions.build_stop()

    def wait_motion_done(self, timeout_s=30.0):
        if self.target is not None:
            self.joints = list(self.target)


class FakeBank:
    def __init__(self, io):
        self.io = io

    def store_joint(self, name, joints):
        self.io.points[name] = list(joints)
        return name


class FakeGrip:
    def __init__(self, log):
        self.log = log

    def open(self):
        self.log.append("open")

    def move_percent(self, pct):
        self.log.append(f"grasp{pct}")


@pytest.fixture(autouse=True)
def fake_movej(monkeypatch):
    monkeypatch.setattr(motions, "build_movej_point",
                        lambda ref, vel, tool, user: f"MOVEJ {ref}")


def motions_for(io, dry):
    bank = FakeBank(io)
    kw = dict(bank=bank, dry_run=dry, sleep=lambda s: None, log=lambda m: None)
    return (Motion(io, limits=MotionLimits.from_taught(), **kw),
            Motion(io, limits=MotionLimits.from_taught(max_joint_step_deg=demo.BIG_STEP_LIMIT_DEG), **kw))


def test_gap_to_percent():
    assert demo.gap_mm_to_percent(23.6) == 57
    assert demo.gap_mm_to_percent(11.8) == 28
    assert demo.gap_mm_to_percent(41.48) == 100
    for bad in (0, -1, 50):
        with pytest.raises(ValueError):
            demo.gap_mm_to_percent(bad)


def test_plan_structure():
    plan = demo.build_plan()
    moves = [s.arg for s in plan if s.kind == "move"]
    assert moves == ["RightCenter", "Origin", "RightCenter"] + demo.PLACES
    grips = [s.arg for s in plan if s.kind == "grip"]
    assert grips == ["open", "grasp"] + ["open"] * 9
    i = next(k for k, s in enumerate(plan) if s.arg == "grasp")
    assert plan[i - 1].arg == "Origin"
    assert [s.arg for s in plan if s.big] == ["Origin", "RightCenter"]


def test_preflight_ok_from_place9():
    io = FakeIO(P9.joints_deg)
    m, mb = motions_for(io, True)
    steps = demo.preflight(demo.build_plan(), P9.joints_deg, m, mb, 3.0)
    assert len(steps) == 12
    big = [s for st, s in steps if st.big]
    assert all(80 < s < 100 for s in big)
    assert all(s < 30 for st, s in steps if not st.big)


def test_preflight_rejects_when_start_far_from_right_center():
    start = TAUGHT_POINTS["LeftCenter"].joints_deg
    io = FakeIO(start)
    m, mb = motions_for(io, True)
    with pytest.raises(SafetyError, match="중간 점"):
        demo.preflight(demo.build_plan(), start, m, mb, 3.0)


def test_preflight_rejects_speed_over_limit():
    io = FakeIO(P9.joints_deg)
    m, mb = motions_for(io, True)
    with pytest.raises(SafetyError):
        demo.preflight(demo.build_plan(), P9.joints_deg, m, mb, 12.0)


def test_dry_run_sends_nothing():
    io = FakeIO(P9.joints_deg)
    m, mb = motions_for(io, True)
    grips = []
    demo.run_plan(demo.build_plan(), m, mb, FakeGrip(grips), 3.0, 57, True,
                  log=lambda s: None, sleep=lambda s: None)
    assert io.moves == [] and grips == [] and io.stops == 0


def test_live_run_order_and_gripper_events():
    io = FakeIO(P9.joints_deg)
    m, mb = motions_for(io, False)
    events = []

    class G(FakeGrip):
        def open(self):
            events.append(("open", len(io.moves), io.moves[-1] if io.moves else None))

        def move_percent(self, pct):
            events.append(("grasp", pct, io.moves[-1]))

    demo.run_plan(demo.build_plan(), m, mb, G([]), 3.0, 57, False,
                  log=lambda s: None, sleep=lambda s: None)
    assert io.moves == ["RightCenter", "Origin", "RightCenter"] + demo.PLACES
    assert events[0] == ("open", 0, None)
    assert events[1] == ("grasp", 57, "Origin")
    assert [e[2] for e in events[2:]] == demo.PLACES
    assert io.stops == 0


def test_stop_ask_aborts_before_next_move():
    io = FakeIO(P9.joints_deg)
    m, mb = motions_for(io, False)
    calls = []

    def ask(i, n, st):
        calls.append(i)
        return i < 3

    demo.run_plan(demo.build_plan(), m, mb, FakeGrip([]), 3.0, 57, False,
                  log=lambda s: None, sleep=lambda s: None, ask=ask)
    assert io.moves == ["RightCenter"] and calls == [1, 2, 3]
