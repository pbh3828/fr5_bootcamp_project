"""state_bridge.py - 컨트롤러 상태를 읽어 ROS 토픽과 UI 로 내보낸다.

구성 (D09 8.1, 8.2 에 맞춰 /nonrt_state_data 구독 방식)
- snapshot_from_msg : RobotNonrtState 메시지 하나를 RobotSnapshot 으로 바꾼다 (ROS 없이 시험 가능)
- StateBridge       : /nonrt_state_data 를 구독하고, 타이머로 두 토픽을 발행한다
    - JointState (rad)     기본 /joint_states
    - String(JSON)         기본 /robot/status
  서비스를 부르지 않으므로 정지 명령과 락을 두고 다투지 않는다.
  state_timeout_s(기본 0.5초) 넘게 메시지가 없으면 connected=False 이고 관절값은 내보내지 않는다.
- JointRates / range_status / build_rows : UI 가 쓰는 순수 계산 (Qt 없음)

주의: 기본 관절 토픽은 /joint_states 이다. ros2_control 의
joint_state_broadcaster(MoveIt 데모, 하드웨어 플러그인 사용 시)가 같은
토픽을 이미 발행하면 두 발행자가 충돌하므로, 그 경우
publish_joint_states=False 로 끄거나 joint_topic 을 다른 이름으로 지정한다.

메시지 필드 이름은 FIELD_NAMES 한 곳에 모았다. 이름이 다르면 거기만 고친다.
처음 메시지를 받을 때 없는 필드를 로그로 알려 주고, 관절 필드가 없으면 연결이 끊긴 것으로 본다.
"""
import json
import math
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

JOINT_NAMES = ["j1", "j2", "j3", "j4", "j5", "j6"]

# /nonrt_state_data (fairino_msgs/msg/RobotNonrtState) 필드 이름.
# joints 는 확인된 이름(j1_cur_pos ~ j6_cur_pos, 도). 나머지는 설계서(D09 8.1)에서 읽은 이름이라
# 실제와 다를 수 있다: ros2 interface show fairino_msgs/msg/RobotNonrtState
FIELD_NAMES = {
    "joints": [f"j{i}_cur_pos" for i in range(1, 7)],
    "motion_done": "robot_motion_done",
    "estop": "emg",
    "abnormal_stop": "abnormal_stop",
    "main_error": "main_error_code",
    "sub_error": "sub_error_code",
    "grip_done": "grip_motion_done",
    "tool_num": "tool_num",
}
# TCP 는 cart_* 필드. 이름 후보를 순서대로 찾는다 (위치 mm, 자세 도).
TCP_CANDIDATES = [
    ("cart_x_cur_pos", "cart_x"),
    ("cart_y_cur_pos", "cart_y"),
    ("cart_z_cur_pos", "cart_z"),
    ("cart_rx_cur_pos", "cart_rx"),
    ("cart_ry_cur_pos", "cart_ry"),
    ("cart_rz_cur_pos", "cart_rz"),
]

# 교시점에서 뽑은 관절 최소/최대(deg).
# 일반 박스(FR5_project_nomal_point.xlsx)와 PREMIUM(FR5_project_premium_point.xlsx, Place 재티칭본)
# 두 파일의 13점씩 26점을 합쳤다.
# 하드웨어 한계가 아니라 "실제로 교시한 범위"이다. 표시용 기준이며 안전 한도는 motions.py 에서 따로 정한다.
# Place 점을 새 TCP 로 다시 잡으면 이 값도 다시 뽑는다.
TAUGHT_RANGE_DEG = [
    (-89.389, 88.263),
    (-81.401, -54.676),
    (91.033, 116.414),
    (-137.41, -107.243),
    (-88.328, -87.339),
    (0.123, 17.872),
]


@dataclass(frozen=True)
class RobotSnapshot:
    stamp: float
    connected: bool
    joints_deg: Optional[List[float]]
    tcp: Optional[Tuple[float, ...]]  # (x, y, z mm, rx, ry, rz 도). 이전에는 PoseMM 이었다
    motion_done: Optional[bool]
    error: str = ""
    estop: Optional[bool] = None
    abnormal_stop: Optional[int] = None
    main_error_code: Optional[int] = None
    sub_error_code: Optional[int] = None
    fault: Optional[bool] = None
    grip_motion_done: Optional[bool] = None
    tool_num: Optional[int] = None


def snapshot_to_dict(s: RobotSnapshot) -> dict:
    tcp = None
    if s.tcp is not None:
        tcp = dict(zip(("x", "y", "z", "rx", "ry", "rz"), s.tcp))
    return {
        "stamp": s.stamp,
        "connected": s.connected,
        "joints_deg": s.joints_deg,
        "tcp": tcp,
        "motion_done": s.motion_done,
        "estop": s.estop,
        "abnormal_stop": s.abnormal_stop,
        "main_error_code": s.main_error_code,
        "sub_error_code": s.sub_error_code,
        "fault": s.fault,
        "grip_motion_done": s.grip_motion_done,
        "tool_num": s.tool_num,
        "error": s.error,
    }


def snapshot_to_json(s: RobotSnapshot, extra: Optional[dict] = None) -> str:
    d = snapshot_to_dict(s)
    if extra:
        d.update(extra)
    return json.dumps(d, ensure_ascii=False)


def resolve_fields(available) -> Tuple[dict, List[str]]:
    """메시지에 실제로 있는 필드 이름으로 역할별 이름을 정한다. (이름표, 경고 목록)을 돌려준다."""
    avail = set(available)
    warnings = []
    names = {}
    joints = FIELD_NAMES["joints"]
    if all(j in avail for j in joints):
        names["joints"] = list(joints)
    else:
        names["joints"] = None
        warnings.append("관절 필드 없음: " + ", ".join(j for j in joints if j not in avail))
    for role in ("motion_done", "estop", "abnormal_stop", "main_error", "sub_error", "grip_done", "tool_num"):
        n = FIELD_NAMES[role]
        names[role] = n if n in avail else None
        if names[role] is None:
            warnings.append(f"{role} 필드({n}) 없음")
    tcp = []
    for cands in TCP_CANDIDATES:
        found = next((c for c in cands if c in avail), None)
        tcp.append(found)
    if all(tcp):
        names["tcp"] = tcp
    else:
        names["tcp"] = None
        warnings.append("TCP(cart_*) 필드를 찾지 못함")
    return names, warnings


def _get(msg, name):
    return None if name is None else getattr(msg, name, None)


def snapshot_from_msg(msg, names: dict, stamp: float, connected: bool = True) -> RobotSnapshot:
    """RobotNonrtState 하나를 스냅샷으로 바꾼다. 관절 필드가 없으면 연결 끊김으로 본다."""
    if names.get("joints") is None:
        return RobotSnapshot(stamp, False, None, None, None, "관절 필드 없음")
    joints = [float(getattr(msg, n)) for n in names["joints"]]
    if not all(math.isfinite(v) for v in joints):
        return RobotSnapshot(stamp, False, None, None, None, "관절값이 유한하지 않음")
    tcp = None
    if names.get("tcp"):
        tcp = tuple(float(getattr(msg, n)) for n in names["tcp"])

    def as_bool(v):
        return None if v is None else bool(int(v))

    def as_int(v):
        return None if v is None else int(v)

    main_e = as_int(_get(msg, names.get("main_error")))
    sub_e = as_int(_get(msg, names.get("sub_error")))
    fault = None if main_e is None and sub_e is None else bool((main_e or 0) != 0 or (sub_e or 0) != 0)
    return RobotSnapshot(
        stamp=stamp,
        connected=connected,
        joints_deg=joints,
        tcp=tcp,
        motion_done=as_bool(_get(msg, names.get("motion_done"))),
        error="",
        estop=as_bool(_get(msg, names.get("estop"))),
        abnormal_stop=as_int(_get(msg, names.get("abnormal_stop"))),
        main_error_code=main_e,
        sub_error_code=sub_e,
        fault=fault,
        grip_motion_done=as_bool(_get(msg, names.get("grip_done"))),
        tool_num=as_int(_get(msg, names.get("tool_num"))),
    )


class _NullPublisher:
    """publish_joint_states=False 일 때 JointState 발행을 건너뛰는 자리표시자."""
    def publish(self, msg):
        pass


class StateBridge:
    """/nonrt_state_data 를 구독해 JointState 와 JSON 상태를 주기적으로 발행한다."""

    def __init__(self, node, io=None, rate_hz: float = 10.0,
                 joint_topic: str = "/joint_states",
                 status_topic: str = "/robot/status",
                 state_topic: str = "/nonrt_state_data",
                 state_timeout_s: float = 0.5,
                 joint_names: Optional[Sequence[str]] = None,
                 extra_status: Optional[Callable[[], dict]] = None,
                 msg_type=None, clock=time.monotonic,
                 publish_joint_states: bool = True):
        # io 는 이전 구조와 인자 자리를 맞추려고 남겼다. 쓰지 않는다.
        from rclpy.qos import qos_profile_sensor_data
        from sensor_msgs.msg import JointState
        from std_msgs.msg import String
        if msg_type is None:
            from fairino_msgs.msg import RobotNonrtState as msg_type
        self._JointState = JointState
        self._String = String
        self._node = node
        self._clock = clock
        self._timeout = float(state_timeout_s)
        self._joint_names = list(joint_names) if joint_names else list(JOINT_NAMES)
        self._extra = extra_status
        self._names = None
        self._lock = threading.Lock()
        self._msg = None
        self._rx = None
        self._latest = None

        self._pub_js = (node.create_publisher(JointState, joint_topic, 10)
                        if publish_joint_states else _NullPublisher())
        self._pub_st = node.create_publisher(String, status_topic, 10)
        # 발행 쪽 QoS 를 모르므로 센서 데이터(best-effort)로 받는다. reliable 발행자와도 연결된다.
        self._sub = node.create_subscription(msg_type, state_topic, self._on_state, qos_profile_sensor_data)
        self._timer = node.create_timer(1.0 / float(rate_hz), self._tick)

    @property
    def latest(self) -> Optional[RobotSnapshot]:
        with self._lock:
            return self._latest

    def start(self) -> None:
        """이전 구조와 호출을 맞추려고 남겼다. 구독과 타이머는 만들 때 시작된다."""

    def stop(self) -> None:
        try:
            self._node.destroy_timer(self._timer)
            self._node.destroy_subscription(self._sub)
        except Exception:
            pass

    def _on_state(self, msg) -> None:
        if self._names is None:
            avail = msg.get_fields_and_field_types().keys()
            self._names, warns = resolve_fields(avail)
            for w in warns:
                self._node.get_logger().warn(f"/nonrt_state_data: {w}")
        with self._lock:
            self._msg = msg
            self._rx = self._clock()

    def _build(self) -> RobotSnapshot:
        now_wall = time.time()
        with self._lock:
            msg, rx = self._msg, self._rx
        if msg is None or self._names is None:
            return RobotSnapshot(now_wall, False, None, None, None, "상태 메시지를 아직 못 받음")
        if self._clock() - rx > self._timeout:
            return RobotSnapshot(now_wall, False, None, None, None,
                                 f"상태 메시지가 {self._timeout:.1f}초 넘게 오지 않음")
        return snapshot_from_msg(msg, self._names, now_wall, connected=True)

    def _tick(self) -> None:
        try:
            snap = self._build()
            with self._lock:
                self._latest = snap
            self._publish(snap)
        except Exception as e:  # 예외가 나도 타이머는 계속 돈다
            self._node.get_logger().error(f"state_bridge 오류: {type(e).__name__}: {e}")

    def _publish(self, s: RobotSnapshot) -> None:
        extra = None
        if self._extra is not None:
            try:
                extra = self._extra()
            except Exception as e:
                self._node.get_logger().error(f"extra_status 오류: {e}")
        msg = self._String()
        msg.data = snapshot_to_json(s, extra)
        self._pub_st.publish(msg)
        if s.connected and s.joints_deg:
            js = self._JointState()
            js.header.stamp = self._node.get_clock().now().to_msg()
            js.name = list(self._joint_names)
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