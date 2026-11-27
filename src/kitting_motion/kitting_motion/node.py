"""kitting_motion 실물 로봇 노드.

1차 구현 범위
- FAIRINO `/nonrt_state_data`를 `/joint_states`, `/robot/status`로 변환한다.
- 화면 E-Stop과 정지 해제 서비스를 제공한다.
- RobotIO, Motion, Gripper를 생성하지만 이동 액션은 아직 제공하지 않는다.

실행 중에는 별도의 `state_bridge` 노드를 같이 실행하지 않는다.
두 노드가 같이 뜨면 `/joint_states`와 `/robot/status` 발행자가 중복된다.
"""

import threading
import time

import rclpy
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from std_srvs.srv import Trigger

from .gripper import Gripper
from .motions import Motion
from .robot_io import CommandError, RobotIO, build_stop
from .state_bridge import JOINT_NAMES, StateBridge


class MotionNode(Node):
    """로봇 상태와 명령을 한곳에서 관리하는 실물 모션 노드."""

    def __init__(self) -> None:
        super().__init__("kitting_motion")

        self.declare_parameter("state_topic", "/nonrt_state_data")
        self.declare_parameter("joint_topic", "/joint_states")
        self.declare_parameter("status_topic", "/robot/status")
        self.declare_parameter("status_rate_hz", 10.0)
        self.declare_parameter("state_timeout_s", 0.5)
        self.declare_parameter("joint_names", list(JOINT_NAMES))
        self.declare_parameter(
            "command_service", "/fairino_remote_command_service")
        self.declare_parameter("command_timeout_s", 10.0)
        self.declare_parameter("dry_run", True)

        self._state_timeout_s = float(
            self.get_parameter("state_timeout_s").value)
        self._safety_lock = threading.Lock()
        self._command_group = ReentrantCallbackGroup()

        self.state_bridge = StateBridge(
            self,
            state_topic=self.get_parameter("state_topic").value,
            joint_topic=self.get_parameter("joint_topic").value,
            status_topic=self.get_parameter("status_topic").value,
            status_rate_hz=self.get_parameter("status_rate_hz").value,
            state_timeout_s=self._state_timeout_s,
            joint_names=self.get_parameter("joint_names").value,
        )

        self.robot_io = RobotIO(
            self,
            service_name=self.get_parameter("command_service").value,
            timeout_s=self.get_parameter("command_timeout_s").value,
            callback_group=self._command_group,
        )
        self.motion = Motion(
            self.robot_io,
            dry_run=bool(self.get_parameter("dry_run").value),
            log=self.get_logger().info,
        )
        self.gripper = Gripper(self.robot_io)

        self._emergency_stop_service = self.create_service(
            Trigger,
            "/motion/emergency_stop",
            self._on_emergency_stop,
            callback_group=self._command_group,
        )
        self._reset_stop_service = self.create_service(
            Trigger,
            "/motion/reset_stop",
            self._on_reset_stop,
            callback_group=self._command_group,
        )

        self.get_logger().info(
            "kitting_motion 1차 노드 시작: 상태 브리지, E-Stop, Reset")
        if bool(self.get_parameter("dry_run").value):
            self.get_logger().info("dry_run=true: 이동 명령은 아직 활성화하지 않음")

    def _on_emergency_stop(
        self, request: Trigger.Request, response: Trigger.Response
    ) -> Trigger.Response:
        """화면 E-Stop을 잠그고 Command Server에 정지 명령을 보낸다."""
        del request
        with self._safety_lock:
            # Command Server가 답하지 않아도 새 동작은 잠겼야 한다.
            self.state_bridge.set_soft_estop(True)
            try:
                self.robot_io.call_ok(build_stop())
            except CommandError as exc:
                self.get_logger().error(f"E-Stop 정지 명령 실패: {exc}")
                response.success = False
                response.message = f"소프트 잠금은 설정했지만 로봇 정지 명령은 실패: {exc}"
                return response

        self.get_logger().warn("화면 E-Stop: StopMotion 전송, soft_estop=true")
        response.success = True
        response.message = "로봇 정지 명령 전송 및 소프트 잠금 완료"
        return response

    def _on_reset_stop(
        self, request: Trigger.Request, response: Trigger.Response
    ) -> Trigger.Response:
        """상태 수신·물리 E-Stop·제어기 오류를 확인한 뒤 잠금을 푼다."""
        del request
        with self._safety_lock:
            state = self.state_bridge.latest
            if state is None:
                response.success = False
                response.message = "로봇 상태를 아직 수신하지 못함"
                return response

            age_s = time.monotonic() - state.received_at
            if age_s > self._state_timeout_s:
                response.success = False
                response.message = f"로봇 상태 수신이 끊김 ({age_s:.2f}초 경과)"
                return response
            if state.estop:
                response.success = False
                response.message = "물리 E-Stop이 눌려 있음"
                return response
            if state.main_error != 0 or state.sub_error != 0:
                response.success = False
                response.message = (
                    "로봇 오류가 남아 있음: "
                    f"main={state.main_error}, sub={state.sub_error}"
                )
                return response

            self.state_bridge.set_soft_estop(False)

        self.get_logger().info("정지 해제: soft_estop=false")
        response.success = True
        response.message = "소프트 잠금 해제"
        return response


def main(args=None) -> int:
    rclpy.init(args=args)
    node = MotionNode()
    executor = MultiThreadedExecutor(num_threads=4)
    executor.add_node(node)
    try:
        executor.spin()
    except KeyboardInterrupt:
        pass
    finally:
        executor.shutdown()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
