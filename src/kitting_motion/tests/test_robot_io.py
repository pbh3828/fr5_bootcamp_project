"""robot_io 호출 로그/타임아웃 동작 시험 (ROS 없이 가짜 클라이언트 사용)."""
import threading

import pytest

from kitting_motion import robot_io
from kitting_motion.robot_io import CommandError, RobotIO


class _Resp:
    def __init__(self, s):
        self.cmd_res = s


class _Fut:
    def __init__(self, s, ready=True):
        self._s, self._ready = s, ready

    def done(self):
        return self._ready

    def result(self):
        return _Resp(self._s)


class _Cli:
    def __init__(self, replies, ready=True):
        self.replies, self.ready, self.removed = list(replies), ready, []

    def wait_for_service(self, timeout_sec=0):
        return True

    def call_async(self, req):
        return _Fut(self.replies.pop(0), self.ready)

    def remove_pending_request(self, fut):
        self.removed.append(fut)


class _Log:
    def __init__(self):
        self.lines = []

    def info(self, m):
        self.lines.append(m)


class _Node:
    def __init__(self):
        self.log = _Log()

    def get_logger(self):
        return self.log


def make_io(replies, ready=True, timeout=0.05):
    io = RobotIO.__new__(RobotIO)
    io._req_type = lambda cmd_str: cmd_str
    io._node = _Node()
    io._ok = ("0",)
    io._timeout = timeout
    io._lock = threading.Lock()
    io._cli = _Cli(replies, ready)
    return io


def test_reads_do_not_log():
    io = make_io(["0,1,2,3,4,5,6", "0,10,20,30,40,50,60", "0,1"])
    assert io.get_tcp_pose().as_tuple() == (1, 2, 3, 4, 5, 6)
    assert io.get_joints_deg() == [10, 20, 30, 40, 50, 60]
    assert io.motion_done() is True
    assert io._node.log.lines == []


def test_commands_still_log():
    io = make_io(["0"])
    io.call_ok("RobotEnable(1)")
    assert io._node.log.lines == ["RobotEnable(1) -> 0"]


def test_call_log_flag():
    io = make_io(["0"])
    io.call("RobotEnable(1)", log=False)
    assert io._node.log.lines == []


def test_error_code_raises():
    io = make_io(["-1"])
    with pytest.raises(CommandError):
        io.call_ok("RobotEnable(1)")


def test_timeout_drops_pending_request():
    io = make_io(["0"], ready=False, timeout=0.02)
    with pytest.raises(CommandError):
        io.call("RobotEnable(1)")
    assert len(io._cli.removed) == 1


def test_invalid_command_rejected():
    io = make_io([])
    with pytest.raises(CommandError):
        io.call("rm -rf /")


def test_build_and_parse_roundtrip():
    assert robot_io.build("MoveJ", "JNT1", 30, 1, 0) == "MoveJ(JNT1,30,1,0)"
    assert robot_io.parse_motion_done("0,0") is False
    with pytest.raises(CommandError):
        robot_io.parse_joints("0,1,2")
