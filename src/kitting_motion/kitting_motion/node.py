"""kitting_motion 실물 로봇 노드.

1차 구현 범위
- FAIRINO `/nonrt_state_data`를 `/joint_states`, `/robot/status`로 변환한다.
- 화면 E-Stop과 정지 해제 서비스를 제공한다.
- RobotIO, Motion, Gripper를 생성하지만 이동 액션은 아직 제공하지 않는다.

설정은 kitting_bringup/config의 cell.yaml과 gripper.yaml에서 읽는다.
실행 중에는 별도의 `state_bridge` 노드를 같이 실행하지 않는다.
"""

import threading
import time
from pathlib import Path
from typing import Any, Dict

import rclpy
import yaml
from ament_index_python.packages import get_package_share_directory
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from std_srvs.srv import Trigger

from .gripper import Gripper, GripperConfig
from .motions import Motion
from .robot_io import CommandError, RobotIO, build_stop
from .state_bridge import StateBridge


class ConfigError(ValueError):
    """모션 노드를 시작할 수 없을 정도로 설정 파일이 잘못된 경우다."""


def _load_yaml(path: Path) -> Dict[str, Any]:
    """YAML 파일 하나를 읽어 최상위 매핑을 반환한다."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"설정 파일을 읽을 수 없음: {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML 문법 오류: {path}: {exc}") from exc

    if not isinstance(data, dict):
        raise ConfigError(f"YAML 최상위는 매핑이어야 함: {path}")
    return data


def _section(config: Dict[str, Any], key: str, filename: str) -> Dict[str, Any]:
    """필수 설정 묶음을 꺼내고 매핑인지 확인한다."""
    value = config.get(key)
    if not isinstance(value, dict):
        raise ConfigError(f"{filename}: '{key}' 설정 묶음이 없거나 잘못됨")
    return value


def _number(config: Dict[str, Any], key: str, where: str) -> float:
    """필수 숫자 설정을 읽는다. bool은 숫자로 인정하지 않는다."""
    value = config.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{where}.{key}: 숫자가 필요함")
    return float(value)


def _integer(config: Dict[str, Any], key: str, where: str) -> int:
    """필수 정수 설정을 읽는다."""
    value = config.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{where}.{key}: 정수가 필요함")
    return value


class MotionNode(Node):
    """로봇 상태와 명령을 한곳에서 관리하는 실물 모션 노드."""

    def __init__(self) -> None:
        super().__init__("kitting_motion")

        self.declare_parameter("config_dir", "")
        self.declare_parameter("state_topic", "/nonrt_state_data")
        self.declare_parameter("joint_topic", "/joint_states")
        self.declare_parameter("status_topic", "/robot/status")
        self.declare_parameter("status_rate_hz", 10.0)
        self.declare_parameter(
            "command_service", "/fairino_remote_command_service")
        self.declare_parameter("dry_run", True)

        self._config_dir = self._resolve_config_dir()
        self._cell_config = _load_yaml(self._config_dir / "cell.yaml")
        self._gripper_config = _load_yaml(self._config_dir / "gripper.yaml")

        robot_config = _section(self._cell_config, "robot", "cell.yaml")
        joint_names = robot_config.get("joint_names")
        if (
            not isinstance(joint_names, list)
            or len(joint_names) != 6
            or not all(isinstance(name, str) and name for name in joint_names)
        ):
            raise ConfigError("cell.yaml: robot.joint_names에 관절 이름 6개가 필요함")

        self._state_timeout_s = _number(
            robot_config, "state_timeout_s", "cell.yaml: robot")
        command_timeout_s = _number(
            robot_config, "cmd_timeout_s", "cell.yaml: robot")
        tool_num = _integer(robot_config, "tool_num", "cell.yaml: robot")
        user_num = _integer(robot_config, "user_num", "cell.yaml: robot")

        gripper_index = _integer(
            self._gripper_config, "index", "gripper.yaml")
        open_percent = _integer(
            self._gripper_config, "open_percent", "gripper.yaml")
        close_percent = _integer(
            self._gripper_config, "close_percent", "gripper.yaml")
        gripper_timeout_s = _number(
            self._gripper_config, "motion_timeout_s", "gripper.yaml")

        self._safety_lock = threading.Lock()
        self._command_group = ReentrantCallbackGroup()

        self.state_bridge = StateBridge(
            self,
            state_topic=self.get_parameter("state_topic").value,
            joint_topic=self.get_parameter("joint_topic").value,
            status_topic=self.get_parameter("status_topic").value,
            status_rate_hz=self.get_parameter("status_rate_hz").value,
            state_timeout_s=self._state_timeout_s,
            joint_names=joint_names,
        )

        self.robot_io = RobotIO(
            self,
            service_name=self.get_parameter("command_service").value,
            timeout_s=command_timeout_s,
            callback_group=self._command_group,
        )
        self.motion = Motion(
            self.robot_io,
            tool=tool_num,
            user=user_num,
            dry_run=bool(self.get_parameter("dry_run").value),
            log=self.get_logger().info,
        )
        self.gripper = Gripper(
            self.robot_io,
            GripperConfig(
                index=gripper_index,
                open_pct=open_percent,
                grasp_pct=close_percent,
                closed_pct=close_percent,
                done_timeout_s=gripper_timeout_s,
            ),
        )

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
        self.get_logger().info(
            f"설정 로드 완료: {self._config_dir / 'cell.yaml'}, "
            f"{self._config_dir / 'gripper.yaml'}"
        )
        if bool(self.get_parameter("dry_run").value):
            self.get_logger().info("dry_run=true: 이동 명령은 아직 활성화하지 않음")

    def _resolve_config_dir(self) -> Path:
        """config_dir 파라미터 또는 설치된 kitting_bringup/config를 사용한다."""
        configured = str(self.get_parameter("config_dir").value).strip()
        if configured:
            config_dir = Path(configured).expanduser()
        else:
            config_dir = (
                Path(get_package_share_directory("kitting_bringup")) / "config"
            )

        if not config_dir.is_dir():
            raise ConfigError(f"설정 폴더가 없음: {config_dir}")
        return config_dir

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
