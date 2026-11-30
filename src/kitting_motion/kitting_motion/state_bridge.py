"""FAIRINO 상태 토픽을 프로젝트 공용 상태 토픽으로 변환한다.

입력
- `/nonrt_state_data` (`fairino_msgs/msg/RobotNonrtState`)

출력
- `/joint_states` (`sensor_msgs/msg/JointState`): 관절각 degree -> radian
- `/robot/status` (`kitting_interfaces/msg/RobotStatus`): 10 Hz

이 모듈은 상태만 읽으며 로봇 이동 명령은 보내지 않는다.
"""

import math
import threading
import time
from dataclasses import dataclass
from typing import Dict, Optional, Sequence, Tuple

from .pose_conv import PoseMM


JOINT_NAMES = ("j1", "j2", "j3", "j4", "j5", "j6")

# 내부 데이터  로봇에서 데이터중 일부만 뽑아놓은것
@dataclass(frozen=True)
class ControllerState:
    """마지막 RobotNonrtState에서 프로젝트가 사용하는 값만 뽑은 상태."""

    received_at: float
    joints_deg: Tuple[float, ...]
    tcp: PoseMM
    estop: bool
    main_error: int
    sub_error: int
    motion_done: bool
    grip_motion_done: bool

# 로봇의 J1에서 J6까지 현재 관절각을 가져옴 + TCP까지 가져옴
def decode_nonrt_state(msg, received_at: float) -> ControllerState:
    """FAIRINO 메시지를 ROS에 의존하지 않는 내부 상태로 변환한다."""
    joints = tuple(float(getattr(msg, f"j{i}_cur_pos")) for i in range(1, 7))
    tcp = PoseMM(
        float(msg.cart_x_cur_pos),
        float(msg.cart_y_cur_pos),
        float(msg.cart_z_cur_pos),
        float(msg.cart_a_cur_pos),
        float(msg.cart_b_cur_pos),
        float(msg.cart_c_cur_pos),
    )
    return ControllerState(
        received_at=float(received_at),
        joints_deg=joints,
        tcp=tcp,
        estop=bool(msg.emg),
        main_error=int(msg.main_error_code),
        sub_error=int(msg.sub_error_code),
        motion_done=bool(msg.robot_motion_done),
        grip_motion_done=bool(msg.grip_motion_done),
    )

#/robot/status 토픽에 발행할 데이터를 만드는 함수 -> 밑에서 토픽 발행함
def build_status_values(state: Optional[ControllerState], now: float,
                        timeout_s: float, soft_estop: bool = False) -> Dict:
    """RobotStatus에 넣을 값을 만든다.

    상태가 끊겨도 마지막 오류와 완료 값은 유지하고 connected만 false로
    바꾼다.
    """
    if state is None:
        return {
            "connected": False,
            "estop": False,
            "soft_estop": bool(soft_estop),
            "fault": False,
            "main_error": 0,
            "sub_error": 0,
            "motion_done": False,
        }
    return {
        "connected": now - state.received_at <= timeout_s,
        "estop": state.estop,
        "soft_estop": bool(soft_estop),
        "fault": state.main_error != 0 or state.sub_error != 0,
        "main_error": state.main_error,
        "sub_error": state.sub_error,
        "motion_done": state.motion_done,
    }


def _uint16(value: int) -> int:
    """FAIRINO uint32 오류 코드를 RobotStatus uint16 범위로 제한한다."""
    return max(0, min(0xFFFF, int(value)))


class StateBridge:
    """FAIRINO 상태를 구독해 /joint_states와 /robot/status를 발행한다."""

    def __init__(self, node, *, state_topic: str = "/nonrt_state_data",
                 joint_topic: str = "/joint_states",
                 status_topic: str = "/robot/status",
                 status_rate_hz: float = 10.0,
                 state_timeout_s: float = 0.5,
                 joint_names: Sequence[str] = JOINT_NAMES,
                 clock=time.monotonic):
        if status_rate_hz <= 0:
            raise ValueError("status_rate_hz는 0보다 커야 합니다")
        if state_timeout_s <= 0:
            raise ValueError("state_timeout_s는 0보다 커야 합니다")
        if len(joint_names) != 6:
            raise ValueError("joint_names에는 관절 이름 6개가 필요합니다")

        # 순수 변환 함수는 ROS 설치 없이도 시험할 수 있도록
        # 여기서 불러온다.
        from fairino_msgs.msg import RobotNonrtState
        from kitting_interfaces.msg import GripState, RobotStatus
        from sensor_msgs.msg import JointState

        self._node = node
        self._clock = clock
        self._timeout_s = float(state_timeout_s)
        self._joint_names = list(joint_names)
        self._JointState = JointState
        self._RobotStatus = RobotStatus
        self._latest: Optional[ControllerState] = None
        self._soft_estop = False
        self._grip_width_mm = 0.0
        self._grip_state = GripState.UNKNOWN
        self._grip_verified = False
        self._lock = threading.Lock()

        self._joint_pub = node.create_publisher(
            JointState,
            joint_topic,
            10
            )

        self._status_pub = node.create_publisher(
            RobotStatus,
            status_topic,
            10)

        self._state_sub = node.create_subscription(
            RobotNonrtState,
            state_topic,
            self._on_nonrt_state,
            10
            )

        self._status_timer = node.create_timer(
            1.0 / float(status_rate_hz),
            self._publish_status
            )

    @property
    def latest(self) -> Optional[ControllerState]:
        with self._lock:
            return self._latest

    @property
    def soft_estop(self) -> bool:
        """화면 E-Stop으로 설정한 소프트 잠금 상태를 반환한다."""
        with self._lock:
            return self._soft_estop

    def set_soft_estop(self, enabled: bool) -> None:
        """향후 emergency_stop/reset_stop 서비스가 화면 정지 상태를 갱신한다."""
        with self._lock:
            self._soft_estop = bool(enabled)

    def set_grip(self, width_mm: float, state: int, verified: bool) -> None:
        """향후 그리퍼 모듈이 측정한 파지 상태를 갱신한다."""
        with self._lock:
            self._grip_width_mm = float(width_mm)
            self._grip_state = int(state)
            self._grip_verified = bool(verified)

    def _on_nonrt_state(self, msg) -> None:
        state = decode_nonrt_state(msg, self._clock())
        with self._lock:
            self._latest = state
        self._publish_joint_state(state)

    def _publish_joint_state(self, state: ControllerState) -> None:
        msg = self._JointState()
        msg.header.stamp = self._node.get_clock().now().to_msg()
        msg.name = list(self._joint_names)
        msg.position = [math.radians(value) for value in state.joints_deg]
        # velocity와 effort는 설계서 지침대로 비워 둔다.
        self._joint_pub.publish(msg)

    def _publish_status(self) -> None:
        now = self._clock()
        with self._lock:
            state = self._latest
            soft_estop = self._soft_estop
            grip_width = self._grip_width_mm
            grip_state = self._grip_state
            grip_verified = self._grip_verified

        values = build_status_values(state, now, self._timeout_s, soft_estop)
        msg = self._RobotStatus()
        msg.header.stamp = self._node.get_clock().now().to_msg()
        msg.connected = values["connected"]
        msg.estop = values["estop"]
        msg.soft_estop = values["soft_estop"]
        msg.fault = values["fault"]
        msg.main_error = _uint16(values["main_error"])
        msg.sub_error = _uint16(values["sub_error"])
        msg.motion_done = values["motion_done"]
        msg.grip.width_mm = grip_width
        msg.grip.state = grip_state
        msg.grip.verified = grip_verified
        self._status_pub.publish(msg)
