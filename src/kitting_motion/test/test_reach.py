import math
from kitting_motion.reach import ReachConfig, check_targets

LO = [-math.pi] * 6
HI = [math.pi] * 6
POS = [[0.3, 0.0, 0.1]]
YAW = [0.0]
SEED = [0.0] * 6


def run(ik, state=SEED, cfg=ReachConfig()):
    return check_targets(POS, YAW, state, ik, LO, HI, cfg)


def test_ok():
    ik = lambda p, q, s: ("ok", [0.1, 0.3, 0.4, 0.5, 0.6, 0.7])
    assert run(ik) == ([True], [""])


def test_nostate():
    ik = lambda p, q, s: ("ok", [0.0] * 6)
    assert run(ik, state=None) == ([False], ["NOSTATE"])


def test_ikfail_and_collision():
    assert run(lambda p, q, s: ("fail", None)) == ([False], ["IKFAIL"])
    assert run(lambda p, q, s: ("collision", None)) == ([False], ["COLLISION"])


def test_jointlimit():
    ik = lambda p, q, s: ("ok", [0, 0, 0, 0, 0, 3.2])
    assert run(ik) == ([False], ["JOINTLIMIT"])


def test_linejump():
    ik = lambda p, q, s: ("ok", [0, 0, 0, 0, 0, 0.0 if p[2] > 0.15 else 0.5])
    assert run(ik) == ([False], ["LINEJUMP"])


def test_j6range():
    ik = lambda p, q, s: ("ok", [0, 0, 0, 0, 0, 2.0])
    assert run(ik, cfg=ReachConfig(j6_ref_deg=0.0)) == ([False], ["J6RANGE"])
