"""
==============================================================================
fake_cmd_server.py
FAIRINO Command Server(ros2_cmd_server)를 대신하는 가짜 노드의 뼈대다.
mode:=fake motion:=real 에서, B의 진짜 kitting_motion을 로봇 없이 돌릴 때 쓴다.

[하는 일]
  - 명령 문자열 서비스에 '성공'으로 답하고, 이동 명령은 잠시 뒤 끝난 것으로 한다.
  - 로봇 상태 토픽을 일정 주기로 발행한다.
  - 아직 뼈대다. 명령 인자 해석, 관절 값 반영, 오류 주입(RT-9)은 TODO다.
[연결] 제공 (실물 서버와 같은 이름과 타입. D07 4절, D09 8.2·10.2)
  srv /fairino_remote_command_service   fairino_msgs/srv/RemoteCmdInterface
        요청 cmd_str (예: "MoveJ(JNT1,30,1,0)") → 응답 cmd_res ("0" 또는 "0,..."이면 성공)
  topic /nonrt_state_data               fairino_msgs/msg/RobotNonrtState (실물은 약 100 Hz)
[설정] 파라미터 config_dir, scenario_file, inject_case, inject_at_attempt (node_base.py)
       지금은 선언만 하고 쓰지 않는다 (네 가짜 노드의 파라미터를 같게 두기 위해).
[사용] ros2 run kitting_fake fake_cmd_server
       (보통은 ros2 launch kitting_bringup kitting.launch.py mode:=fake motion:=real)
[근거] D06 9.1·9.2, D09 8.2 (B가 읽는 상태 필드), D09 10.2 (RT-9~RT-11)
[설계서와의 차이]
  - fairino_msgs를 패키지 의존성으로 걸지 않고 실행할 때 import 한다.
    fairino_msgs가 없는 PC에서도 나머지 가짜 노드를 쓸 수 있게 하기 위해서다.
  - 상태 발행을 20 Hz로 한다 (실물 약 100 Hz). TODO(B, C): B의 끊김 판정(0.5초)에
    문제가 없는지 확인한다.
[주의] 명령 문자열의 인자 형식과 실물의 정지 명령 이름은 미정이다 (D07 9절 4번).
       가짜는 StopMotion을 정지 명령으로 받는다 (D07 7절).
[!] 실물 ros2_cmd_server, fake_motion과 함께 띄우지 않는다 (D06 9.3).
==============================================================================
"""

from __future__ import annotations

import re
from typing import Any

import rclpy
import rclpy.logging

from kitting_fake.node_base import FakeNodeBase

#: 명령 문자열 서비스 이름 (D07 4절)
COMMAND_SERVICE = "/fairino_remote_command_service"
#: 로봇 상태 토픽 이름 (D07 4절)
STATE_TOPIC = "/nonrt_state_data"
#: 상태 발행 간격 (초). 20 Hz
STATE_PERIOD_S = 0.05
#: 이동 명령 하나가 끝나는 데 걸리는 가짜 시간 (초)
FAKE_MOVE_S = 1.0
#: 성공 응답 (D09 8.2: "0" 또는 "0,"로 시작하면 성공)
RES_OK = "0"
#: 모르는 명령에 대한 응답. TODO(B): 실물이 돌려주는 값으로 바꾼다.
RES_UNKNOWN = "-1"
#: 인자 없이 성공만 답하면 되는 명령들 (D09가 보내는 명령 목록)
SIMPLE_COMMANDS = (
    "GetRobotVersion",
    "RobotEnable",
    "Mode",
    "SetSpeed",
    "JNTPoint",
    "CARTPoint",
    "ActGripper",
)
#: "이름(인자들)" 꼴의 명령을 이름과 인자로 나누는 정규식
COMMAND_PATTERN = re.compile(r"^\s*(\w+)\s*\((.*)\)\s*$")


class FakeCmdServer(FakeNodeBase):
    """명령 문자열 서비스와 상태 토픽을 흉내 내는 노드 (뼈대)."""

    def __init__(self, command_srv_type: Any, state_msg_type: Any) -> None:
        """
        [인자] command_srv_type: fairino_msgs/srv/RemoteCmdInterface 클래스
               state_msg_type: fairino_msgs/msg/RobotNonrtState 클래스
               (main()이 import 해서 넘긴다. 머리말 [설계서와의 차이] 참고)
        """
        super().__init__("fake_cmd_server")
        self._state_msg_type = state_msg_type
        #: 이동이 끝나는 시각 (초, ROS 시간). 이 시각 전에는 motion_done = 0
        self._move_done_at = 0.0
        #: 마지막 MoveGripper의 위치 값 (%, 0 = 닫힘, 100 = 열림. gripper.yaml)
        self._gripper_pos = 100

        self.create_service(command_srv_type, COMMAND_SERVICE, self._on_command)
        self._state_pub = self.create_publisher(state_msg_type, STATE_TOPIC, 10)
        self.create_timer(STATE_PERIOD_S, self._publish_state)

    def _on_command(self, request: Any, response: Any) -> Any:
        """명령 문자열 하나를 처리한다.

        [호출] B의 kitting_motion이 명령을 보낼 때마다
        [반환] response.cmd_res: "0"이면 성공
        """
        match = COMMAND_PATTERN.match(request.cmd_str)
        if match is None:
            self.get_logger().warn(f"명령 형식을 모름: {request.cmd_str!r}")
            response.cmd_res = RES_UNKNOWN
            return response
        name, args = match.group(1), match.group(2)

        if name in SIMPLE_COMMANDS:
            response.cmd_res = RES_OK
        elif name in ("MoveJ", "MoveL"):
            # TODO(C): JNTPoint/CARTPoint로 받은 목표를 기억해 관절 값에 반영한다.
            self._move_done_at = self._now_s() + FAKE_MOVE_S
            response.cmd_res = RES_OK
        elif name == "MoveGripper":
            # 인자: (그리퍼 번호, 위치 %). 형식이 다르면 위치를 바꾸지 않는다.
            parts = [p.strip() for p in args.split(",")]
            if len(parts) >= 2 and parts[1].lstrip("-").isdigit():
                self._gripper_pos = int(parts[1])
            self._move_done_at = self._now_s() + FAKE_MOVE_S
            response.cmd_res = RES_OK
        elif name == "GetGripperCurPosition":
            # 응답 형식 "res,fault,position" (D09 8.2)
            response.cmd_res = f"0,0,{self._gripper_pos}"
        elif name == "StopMotion":
            self._move_done_at = 0.0
            response.cmd_res = RES_OK
        else:
            self.get_logger().warn(f"모르는 명령: {name}")
            response.cmd_res = RES_UNKNOWN
        # TODO(B, C): RT-9 오류 주입 (명령 거부, 무응답, 상태 끊김, 비상정지, 그리퍼 오류)
        return response

    def _publish_state(self) -> None:
        """로봇 상태를 발행한다.

        [호출] 타이머, 0.05초마다
        [주의] RobotNonrtState의 필드 타입을 여기서 확인하지 못했다.
               그래서 _set()이 '있는 필드만, 그 필드의 타입으로' 값을 넣는다.
               TODO(B): 실물 메시지 정의와 맞는지 확인한다.
        """
        msg = self._state_msg_type()
        done = 1 if self._now_s() >= self._move_done_at else 0
        self._set(msg, "robot_motion_done", done)
        self._set(msg, "grip_motion_done", done)
        self._set(msg, "emg", 0)
        self._set(msg, "main_error_code", 0)
        self._set(msg, "sub_error_code", 0)
        # TODO(C): j1_cur_pos ~ j6_cur_pos, TCP 자세, tool_num, work_num을 채운다.
        self._state_pub.publish(msg)

    def _set(self, msg: Any, name: str, value: Any) -> None:
        """메시지에 그 필드가 있으면 기존 값의 타입으로 바꿔 넣는다. 없으면 건너뛴다."""
        current = getattr(msg, name, None)
        if current is None:
            return
        try:
            setattr(msg, name, type(current)(value))
        except (TypeError, ValueError, AssertionError):
            self.get_logger().warn(f"상태 필드 {name}에 값을 넣지 못함", once=True)

    def _now_s(self) -> float:
        """지금 ROS 시간 (초)."""
        return self.get_clock().now().nanoseconds * 1e-9


def main(args: list[str] | None = None) -> None:
    """노드를 만들고 종료할 때까지 돈다. [호출] ros2 run / launch"""
    rclpy.init(args=args)
    try:
        # fairino_msgs는 FAIRINO 공식 패키지(fairino_hardware)에 있다. 없으면 안내하고 끝낸다.
        from fairino_msgs.msg import RobotNonrtState
        from fairino_msgs.srv import RemoteCmdInterface
    except ImportError:
        rclpy.logging.get_logger("fake_cmd_server").error(
            "fairino_msgs를 찾을 수 없음. FAIRINO 공식 패키지(fairino_hardware)를 "
            "워크스페이스에 넣고 빌드한 뒤 source 해야 한다."
        )
        rclpy.shutdown()
        return

    node = FakeCmdServer(RemoteCmdInterface, RobotNonrtState)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
