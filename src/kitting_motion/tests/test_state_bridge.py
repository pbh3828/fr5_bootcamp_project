import json
import pytest
from kitting_motion import state_bridge as sb
from kitting_motion.pose_conv import PoseMM
from kitting_motion.robot_io import CommandError


class IOStub:
    def __init__(self, fail=None):
        self.fail = fail

    def get_joints_deg(self):
        if self.fail:
            raise self.fail
        return [-73.929, -56.97, 95.312, -132.741, -88.735, 15.722]

    def get_tcp_pose(self):
        return PoseMM(-280.1, 596.8, 172.4, -176.1, 2.4, 0.47)

    def motion_done(self):
        return True


def test_reader_ok_and_json_roundtrip():
    s = sb.StateReader(IOStub(), clock=lambda: 100.0).poll_once()
    assert s.connected and s.motion_done is True and s.joints_deg[5] == pytest.approx(15.722)
    d = json.loads(sb.snapshot_to_json(s))
    assert d["tcp"]["y"] == pytest.approx(596.8)
    assert d["stamp"] == 100.0 and d["error"] == ""


def test_reader_command_error_becomes_disconnected():
    s = sb.StateReader(IOStub(CommandError("서비스 없음")), clock=lambda: 1.0).poll_once()
    assert not s.connected and s.joints_deg is None and "서비스 없음" in s.error


def test_reader_unexpected_error_does_not_raise():
    s = sb.StateReader(IOStub(RuntimeError("boom"))).poll_once()
    assert not s.connected and "RuntimeError" in s.error


def test_reader_can_skip_optional_reads():
    s = sb.StateReader(IOStub(), read_tcp=False, read_done=False).poll_once()
    assert s.tcp is None and s.motion_done is None and s.connected


def test_rates_zero_when_static_and_correct_when_moving():
    r = sb.JointRates(alpha=1.0)
    r.update(0.0, [0, 0, 0, 0, 0, 10.0])
    out = r.update(0.5, [0, 0, 0, 0, 0, 11.0])
    assert out[5] == pytest.approx(2.0) and out[0] == pytest.approx(0.0)
    assert r.update(1.0, [0, 0, 0, 0, 0, 11.0])[5] == pytest.approx(0.0)


def test_rates_smoothing_and_reset():
    r = sb.JointRates(alpha=0.5)
    r.update(0.0, [0] * 6)
    assert r.update(1.0, [2, 0, 0, 0, 0, 0])[0] == pytest.approx(1.0)
    r.reset()
    assert r.update(5.0, [9] * 6) == [0.0] * 6


def test_range_status():
    assert sb.range_status(0, -10, 10) == "ok"
    assert sb.range_status(20, -10, 10) == "warn"
    assert sb.range_status(30, -10, 10) == "out"
    assert sb.range_status(-10, -10, 10) == "ok"
    assert sb.range_status(10.9, -10, 10) == "ok"
    assert sb.range_status(11.5, -10, 10) == "warn"


def test_build_rows_values_and_none():
    st = {"joints_deg": [-73.929, -56.97, 95.312, -132.741, -88.735, 15.722]}
    rows = sb.build_rows(st, [0.0] * 6)
    assert [r["name"] for r in rows] == ["J1", "J2", "J3", "J4", "J5", "J6"]
    assert all(r["state"] == "ok" for r in rows)
    assert all(0.0 <= r["fraction"] <= 1.0 for r in rows)
    none_rows = sb.build_rows({"joints_deg": None}, [0.0] * 6)
    assert all(r["value"] is None and r["state"] == "none" for r in none_rows)


def test_build_rows_flags_out_of_taught_range():
    st = {"joints_deg": [120, -56.97, 95.312, -132.741, -88.735, 15.722]}
    assert sb.build_rows(st, [0] * 6)[0]["state"] == "out"
