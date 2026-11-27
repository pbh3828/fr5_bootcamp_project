"""state_bridge.py - 컨트롤러 상태를 읽어 ROS 토픽과 UI 로 내보낸다.

구성
- StateReader : RobotIO 로 관절/TCP/이동완료를 한 번 읽는다 (ROS 발행 없음, 시험 쉬움)
- StateBridge : 별도 스레드에서 주기적으로 읽어 두 토픽을 발행한다
    - JointState (rad)     기본 /kitting/joint_states
    - String(JSON)         기본 /robot/status
- JointRates / range_status / build_rows : UI 가 쓰는 순수 계산 (Qt 없음)

주의: 기본 관절 토픽을 /joint_states 가 아닌 /kitting/joint_states 로 둔 이유는
MoveIt 데모(가상 팔)의 joint_state_broadcaster 가 이미 /joint_states 를 발행하기 때문이다.
가상 팔을 끄고 실제 팔만 보여 줄 때는 joint_topic 을 /joint_states 로 바꾼다.
"""
import json
import math
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from .pose_conv import PoseMM
from .robot_io import CommandError

JOINT_NAMES = ["j1", "j2", "j3", "j4", "j5", "j6"]

# FR5_project_point.xlsx 의 교시점 13개에서 뽑은 관절 최소/최대(deg).
# 하드웨어 한계가 아니라 "실제로 교시한 범위"이다. 표시용 기준이며 안전 한도는 motions.py 에서 따로 정한다.
TAUGHT_RANGE_DEG = [
    (-88.928, 88.263),
    (-81.401, -56.971),
    (91.033, 116.096),
    (-141.996, -107.243),
    (-88.969, -87.644),
    (0.756, 18.744),
]


@dataclass(frozen=True)
class RobotSnapshot:
    stamp: float
    connected: bool
    joints_deg: Optional[List[float]]
    tcp: Optional[PoseMM]
    motion_done: Optional[bool]
    error: str = ""


def snapshot_to_dict(s: RobotSnapshot) -> dict:
    tcp = None
    if s.tcp is not None:
        tcp = {k: v for k, v in zip(("x", "y", "z", "rx", "ry", "rz"), s.tcp.as_tuple())}
    return {
        "stamp": s.stamp,
        "connected": s.connected,
        "joints_deg": s.joints_deg,
        "tcp": tcp,
        "motion_done": s.motion_done,
        "error": s.error,
    }


def snapshot_to_json(s: RobotSnapshot) -> str:
    return json.dumps(snapshot_to_dict(s), ensure_ascii=False)


class StateReader:
    """서버에서 상태를 한 번 읽는다. 실패해도 예외 대신 connected=False 스냅샷을 돌려준다."""

    def __init__(self, io, read_tcp: bool = True, read_done: bool = True, clock=time.time):
        self._io = io
        self._read_tcp = read_tcp
        self._read_done = read_done
        self._clock = clock

    def poll_once(self) -> RobotSnapshot:
        try:
            joints = self._io.get_joints_deg()
            tcp = self._io.get_tcp_pose() if self._read_tcp else None
            done = self._io.motion_done() if self._read_done else None
        except CommandError as e:
            return RobotSnapshot(self._clock(), False, None, None, None, str(e))
        except Exception as e:  # 서비스 종료 등 예기치 못한 오류도 UI 에는 연결 끊김으로 보인다
            return RobotSnapshot(self._clock(), False, None, None, None, f"{type(e).__name__}: {e}")
        return RobotSnapshot(self._clock(), True, list(joints), tcp, done, "")


class StateBridge:
    """주기적으로 읽어 JointState 와 JSON 상태를 발행한다. RobotIO 호출은 호출 락으로 직렬화된다."""

    def __init__(self, node, io, rate_hz: float = 5.0,
                 joint_topic: str = "/kitting/joint_states",
                 status_topic: str = "/robot/status",
                 read_tcp: bool = True, read_done: bool = True):
        from sensor_msgs.msg import JointState
        from std_msgs.msg import String
        self._JointState = JointState
        self._String = String
        self._node = node
        self._reader = StateReader(io, read_tcp, read_done)
        self._period = 1.0 / float(rate_hz)
        self._pub_js = node.create_publisher(JointState, joint_topic, 10)
        self._pub_st = node.create_publisher(String, status_topic, 10)
        self._stop = threading.Event()
        self._thread = None
        self._lock = threading.Lock()
        self._latest = None

    @property
    def latest(self) -> Optional[RobotSnapshot]:
        with self._lock:
            return self._latest

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="state_bridge", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)

    def _run(self) -> None:
        next_t = time.time()
        while not self._stop.is_set():
            snap = self._reader.poll_once()
            with self._lock:
                self._latest = snap
            self._publish(snap)
            next_t += self._period
            delay = next_t - time.time()
            if delay < 0:
                next_t = time.time()
                delay = 0.0
            self._stop.wait(delay)

    def _publish(self, s: RobotSnapshot) -> None:
        msg = self._String()
        msg.data = snapshot_to_json(s)
        self._pub_st.publish(msg)
        if s.connected and s.joints_deg:
            js = self._JointState()
            js.header.stamp = self._node.get_clock().now().to_msg()
            js.name = list(JOINT_NAMES)
            js.position = [math.radians(v) for v in s.joints_deg]
            self._pub_js.publish(js)


class JointRates:
    """연속된 관절값에서 변화 속도(deg/s)를 구한다. 급변을 완화하려고 지수 평활을 쓴다."""

    def __init__(self, alpha: float = 0.5):
        self._alpha = alpha
        self._prev = None
        self._prev_t = None
        self._rates = [0.0] * 6

    def update(self, stamp: float, joints_deg: Sequence[float]) -> List[float]:
        if self._prev is not None and stamp > self._prev_t:
            dt = stamp - self._prev_t
            raw = [(c - p) / dt for c, p in zip(joints_deg, self._prev)]
            a = self._alpha
            self._rates = [a * r + (1 - a) * old for r, old in zip(raw, self._rates)]
        self._prev = list(joints_deg)
        self._prev_t = stamp
        return list(self._rates)

    def reset(self) -> None:
        self._prev = None
        self._prev_t = None
        self._rates = [0.0] * 6


def range_status(value: float, lo: float, hi: float,
                 margin: float = 15.0, tol: float = 1.0) -> str:
    """교시 범위 기준 표시 상태.

    ok: 범위 안(경계에서 tol 도까지 허용 - 교시점 자체가 범위 끝에 있기 때문)
    warn: 범위 밖이지만 margin 도 이내, out: 그 밖.
    """
    if lo - tol <= value <= hi + tol:
        return "ok"
    if lo - margin <= value <= hi + margin:
        return "warn"
    return "out"


def build_rows(status: dict, rates: Sequence[float],
               ranges: Sequence = TAUGHT_RANGE_DEG, margin: float = 15.0) -> List[Dict]:
    """UI 가 그대로 그릴 수 있는 관절별 행 6개. 값이 없으면 value 는 None."""
    joints = status.get("joints_deg")
    rows = []
    for i in range(6):
        lo, hi = ranges[i]
        if joints is None:
            rows.append({"name": f"J{i+1}", "value": None, "rate": None,
                         "lo": lo, "hi": hi, "fraction": None, "state": "none"})
            continue
        v = float(joints[i])
        span_lo, span_hi = lo - margin, hi + margin
        frac = (v - span_lo) / (span_hi - span_lo)
        rows.append({
            "name": f"J{i+1}", "value": v, "rate": float(rates[i]),
            "lo": lo, "hi": hi,
            "fraction": max(0.0, min(1.0, frac)),
            "state": range_status(v, lo, hi, margin),
        })
    return rows
