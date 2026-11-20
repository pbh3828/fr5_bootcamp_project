"""
==============================================================================
node.py
kitting_motion 노드다. Command Server 를 부르는 유일한 노드이며(11/18 확정, D05),
자세 이동·집기·놓기 액션과 도달 확인·그리퍼·화면 E-STOP 서비스를 제공하고
로봇 상태를 발행한다.

이 파일은 ROS 와 닿는 부분만 맡는다. 단계 순서는 motions.py, 명령 문자열은
robot_io.py, 단위 변환과 잡는 방향은 pose_conv.py, 도달 확인은 reach.py,
간격 판정은 gripper.py, 상태 해석과 오류 판별은 state_bridge.py 에 있다.

[연결] 제공 (D07 6.3, 7절)
  action /motion/go_pose        kitting_interfaces/action/GoPose      (C가 호출)
  action /motion/pick           kitting_interfaces/action/Pick        (C가 호출)
  action /motion/place          kitting_interfaces/action/Place       (C가 호출)
  srv /motion/check_reach       kitting_interfaces/srv/CheckReach     (C가 호출)
  srv /motion/get_grip_state    kitting_interfaces/srv/GetGripState   (C가 호출)
  srv /motion/emergency_stop    std_srvs/srv/Trigger   (D가 직접 호출. 화면 E-STOP)
  srv /motion/reset_stop        std_srvs/srv/Trigger   (C만 호출. E-STOP 잠금 해제)
[연결] 발행
  topic /robot/status    kitting_interfaces/msg/RobotStatus, 10 Hz, reliable depth 10 (C, D)
  topic /joint_states    sensor_msgs/msg/JointState, 상태를 받을 때마다, reliable depth 10
                         (robot_state_publisher, RViz, move_group). 발행자는 이 노드 하나
  tf_static              손목 끝 링크(cell.yaml tcp.parent_link) → tcp (D06 2.5)
  topic /planning_scene  moveit_msgs/msg/PlanningScene, move_group 이 뜨면 한 번 (reach.py)
[연결] 사용
  srv /fairino_remote_command_service   fairino_msgs/srv/RemoteCmdInterface (Command Server)
  topic /nonrt_state_data               fairino_msgs/msg/RobotNonrtState, 약 100 Hz,
                                        best effort depth 10 으로 구독 (Command Server)
  srv /compute_ik, /check_state_validity   moveit_msgs (move_group, reach.py)
  srv /fr_command_server/set_parameters    rcl_interfaces/srv/SetParameters (서버 파라미터)
[순서] 시작: 설정 읽기 → null 키 경고 → 서버와 발행·구독 만들기 → (Command Server 가
             뜨면) GetRobotVersion, 서버 파라미터 넣기, ActGripper
       액션 하나: Goal 수락(한 번에 하나) → 잠금·연결·오류·설정값 확인 → 잡는 방향과
             도달 확인 → motions.py 의 단계 실행 → 결과 코드
[설정] 파라미터 config_dir (string, default: ""): 설정 폴더. 비우면 설치된
           kitting_bringup/config 를 쓴다. launch 가 넘겨준다
       파라미터 reach_check_in_action (bool, default: true): Pick·Place 를 시작할 때
           MoveIt 으로 도달·충돌을 확인할지. false 면 move_group 없이 돌린다 (가짜 서버
           통합 시험용). 그때 잡는 방향은 camera_side 규칙만으로 고른다
       파일 cell.yaml, gripper.yaml (관리 B), boxes.yaml, products.yaml (관리 D),
           task.yaml 의 timeouts_s (관리 C). config.py 가 읽는다
[사용] ros2 run kitting_motion motion
       ros2 launch kitting_bringup kitting.launch.py mode:=real
[근거] D09 전체 (2절 노드 구성, 5절 동작, 7절 CheckReach, 8절 상태와 오류, 9절 설정),
       D07 4절·5.3·6.3·7절, D06 2.5·5.3·8절, FR-703 (화면 E-STOP),
       결과 코드 202·203·206·207·208·209·210, 시험 RT-8~RT-17
[설계서와의 차이]
    1) soft_estop 으로 잠긴 동안 온 Goal 은 수락한 뒤 움직이지 않고 210으로 끝낸다
       (D09 8.5 제안). D07 6.3은 '새 Goal 거부'라고 적었지만, 거부하면 C가 결과 코드를
       받지 못한다 (C는 거부를 208로 본다). 가짜 노드(fake_motion)는 거부한다.
       TODO(B, C): 하나로 정해 D07·D09와 진짜·가짜를 맞춘다.
    2) Place 의 yaw 해석: TARGET_HOLE 과 TARGET_NG_TRAY 는 yaw + place_yaw_offset_deg(90°)
       가 닫히는 방향이다 (D09 4.4의 3번). TARGET_SHELF_SLOT 은 yaw 를 닫히는 방향
       그대로 쓴다. C가 집을 때의 grasp_yaw 를 넣기 때문이다 (D09에 정의 없음, 해석).
    3) CheckReach 의 code: move_group 무응답과 상태 끊김은 206, 설정값 없음과 요청
       형식 오류는 208, 그 밖에는 목표가 도달 불가여도 0이다. D09 8.4의 6번은 code 가
       생기기 전의 글이라 정하지 않았다 (D07 8절 4번에서 code 추가).
    4) CheckReach 목표의 camera_side 는 요청에 없어서, 목표가 어느 자리 중심에서
       SLOT_MATCH_RADIUS_M 안이면 그 자리의 값을 쓴다 (사유를 고를 때만 영향).
    5) 서버 파라미터(MoveJ_blendT 등)는 시작할 때 한 번 넣어 본다 (D09 3.1). D09 9.2는
       launch 가 넘긴다고 적어 서로 다르다. 둘 다 해도 값은 같다.
    6) 액션 시간 제한은 task.yaml 값에서 action_timeout_margin_s 를 뺀 값이다.
       C의 시간 제한(206)보다 먼저 B가 정지 명령을 보내고 208로 끝내기 위해서다.
==============================================================================
"""

from __future__ import annotations

import math
import os
import threading
import time
import traceback
from typing import Any, Callable

import rclpy
import rclpy.logging
from geometry_msgs.msg import TransformStamped
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import MutuallyExclusiveCallbackGroup, ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import JointState
from std_srvs.srv import Trigger
from tf2_ros.static_transform_broadcaster import StaticTransformBroadcaster

from kitting_interfaces.action import GoPose, Pick, Place
from kitting_interfaces.msg import GripState, RobotStatus
from kitting_interfaces.srv import CheckReach, GetGripState
from kitting_motion import config, motions, pose_conv, reach, robot_io
from kitting_motion.codes import (
    REASON_BAD_REQUEST,
    REASON_NO_CONFIG,
    REASON_NO_MOVEIT,
    REASON_NO_STATE,
    PickSource,
    PlaceTarget,
    ResultCode,
)
from kitting_motion.gripper import GripReading, make_reading, unknown_reading
from kitting_motion.state_bridge import RobotState, is_connected, make_status, read_state

#: /robot/status 발행 간격 (s). 10 Hz (11/18 확정, D07 4절)
STATUS_PERIOD_S = 0.1
#: tcp 정적 TF 의 자식 좌표계 이름 (D06 2.1)
TCP_FRAME = "tcp"
#: Command Server 노드 이름 (D09 2절). 서버 파라미터를 넣을 때 쓴다
CMD_SERVER_NODE = "/fr_command_server"
#: 블렌딩을 끄는 서버 파라미터 이름과 값 (D09 3.1). −1 = 블렌딩 끔
BLEND_PARAMS = {"MoveJ_blendT": -1.0, "MoveL_blendR": -1.0}
#: CheckReach 목표가 자리 중심에서 이 거리 안이면 그 자리의 목표로 본다 (m).
#: 자리 간격 75 mm(D12 5.2)의 절반보다 작게 잡았다 (제안)
SLOT_MATCH_RADIUS_M = 0.03
#: 액션 시간 제한의 최솟값 (s). 여유를 빼고 남은 값이 이보다 작아지지 않게 한다
MIN_ACTION_TIMEOUT_S = 1.0
#: executor 스레드 수. 액션, 서비스, 상태 구독, 타이머가 서로를 막지 않게 넉넉히 둔다
EXECUTOR_THREADS = 8


class _ActionPort:
    """motions.RobotPort 의 실제 구현. 액션 하나 동안 실행기와 노드를 잇는다."""

    def __init__(
        self,
        node: "KittingMotion",
        goal_handle: Any,
        make_feedback: Callable[[str, float], Any],
        what: str,
    ) -> None:
        """
        [인자] make_feedback: (stage, progress) → 그 액션의 Feedback 메시지를 만드는 함수
               what: 로그에 쓸 액션 이름. 예: "Pick(1x1_yellow, S1)"
        """
        self._node = node
        self._goal_handle = goal_handle
        self._make_feedback = make_feedback
        self._what = what
        #: 마지막으로 로그에 남긴 stage. 같은 stage 를 되풀이해 적지 않는다
        self._last_stage = ""

    def send(self, cmd: str) -> robot_io.CmdResponse:
        """명령 문자열을 Command Server 에 보낸다."""
        return self._node.cmd.send(cmd)

    def snapshot(self) -> tuple[RobotState | None, float | None]:
        """마지막 로봇 상태와 받은 뒤 지난 시간."""
        return self._node.snapshot()

    def soft_estop(self) -> bool:
        """화면 E-STOP 잠금 상태."""
        return self._node.soft_estop

    def cancel_requested(self) -> bool:
        """C가 이 Goal 을 취소했는가."""
        return bool(self._goal_handle.is_cancel_requested)

    def now(self) -> float:
        """단조 증가 시각 (s). ROS 시간이 아니라 PC 시각을 쓴다 (시간 제한 계산용)."""
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        """액션 스레드를 잠깐 재운다. 다른 콜백은 executor 의 다른 스레드가 돌린다."""
        time.sleep(seconds)

    def feedback(self, stage: str, progress: float) -> None:
        """피드백을 발행하고, stage 가 바뀌면 로그에 남긴다."""
        self._goal_handle.publish_feedback(self._make_feedback(stage, progress))
        if stage != self._last_stage:
            self._last_stage = stage
            self._node.get_logger().info(f"{self._what}: 단계 {stage}")

    def take_enable_request(self) -> bool:
        """RobotEnable·Mode 를 다시 보내야 하는지 묻고 표시를 지운다."""
        return self._node.take_enable_request()

    def report_grip(self, reading: GripReading) -> None:
        """읽은 간격을 /robot/status 에 반영한다."""
        self._node.set_grip(reading)

    def log(self, level: str, text: str) -> None:
        """로그를 남긴다."""
        logger = self._node.get_logger()
        # getattr: 이름으로 메서드를 꺼낸다 (logger.info / warn / error)
        getattr(logger, level, logger.info)(f"{self._what}: {text}")


class KittingMotion(Node):
    """B 파트 모션 노드."""

    def __init__(self, command_srv_type: Any, state_msg_type: Any) -> None:
        """
        [인자] command_srv_type: fairino_msgs/srv/RemoteCmdInterface 클래스
               state_msg_type: fairino_msgs/msg/RobotNonrtState 클래스
               (main() 이 robot_io.load_fairino_types() 로 import 해서 넘긴다)
        [예외] config.ConfigError: 설정 파일이 없거나 형식이 틀릴 때
        """
        super().__init__("kitting_motion")

        # ---------------- 파라미터와 설정 (D09 9절) ----------------
        #: 설정 폴더. 비우면 설치된 kitting_bringup/config (default: "")
        self.declare_parameter("config_dir", "")
        #: Pick·Place 시작 때 MoveIt 도달 확인을 할지 (default: true)
        self.declare_parameter("reach_check_in_action", True)
        self._reach_in_action = bool(self.get_parameter("reach_check_in_action").value)
        config_dir = self._resolve_config_dir(str(self.get_parameter("config_dir").value))
        self._cfg = config.load_config(config_dir)
        self.get_logger().info(f"설정 폴더: {config_dir}")
        if self._cfg.null_keys:
            # 아직 재지 않은 값. 노드는 켜지지만 그 값이 필요한 액션은 208로 끝난다 (D09 9절)
            self.get_logger().warn(
                f"[실측 필요] 값이 null 인 설정 키 {len(self._cfg.null_keys)}개:\n  - "
                + "\n  - ".join(self._cfg.null_keys)
            )
        self.get_logger().warn(
            f"[실물 확인] 오일러 각 순서 EULER_SEQ = '{pose_conv.EULER_SEQ}' 는 확인 전 "
            "제안값이다 (D09 11절 2번, RT-13)"
        )

        # ---------------- 내부 상태 ----------------
        #: 액션·서비스·상태 타이머: 동시에 돌 수 있다 (액션 중에도 E-STOP 을 받아야 한다).
        #: ReentrantCallbackGroup: 이 묶음의 콜백은 여러 스레드에서 함께 실행된다
        self._cb_group = ReentrantCallbackGroup()
        #: 상태 구독: 한 번에 하나씩. 순서 번호(seq)가 뒤섞이지 않게 한다.
        #: MutuallyExclusiveCallbackGroup: 이 묶음의 콜백은 겹쳐 실행되지 않는다
        self._state_group = MutuallyExclusiveCallbackGroup()
        #: 1 s 관리 타이머: 겹쳐 돌지 않게 한다 (명령 응답을 기다리는 동안 다음 주기가 온다)
        self._house_group = MutuallyExclusiveCallbackGroup()
        #: 아래 값들을 읽고 쓸 때 잡는 잠금
        self._lock = threading.Lock()
        #: 마지막으로 받은 로봇 상태. 한 번도 못 받았으면 None
        self._state: RobotState | None = None
        #: 그 상태를 받은 시각 (time.monotonic, s)
        self._state_time: float | None = None
        #: 받은 상태의 순서 번호
        self._seq = 0
        #: 액션을 실행 중인가. 한 번에 하나만 실행한다 (D09 2.3)
        self._busy = False
        #: 화면 E-STOP 으로 잠겼나 (RobotStatus.soft_estop, D09 8.5)
        self._soft_estop = False
        #: 다음 동작 명령 전에 RobotEnable(1)·Mode(0)을 보내야 하나.
        #: 처음과, 오류나 비상정지를 본 뒤에 True 가 된다 (D09 3.2, 8.4의 5번)
        self._need_enable = True
        #: 마지막 그리퍼 간격 (RobotStatus.grip, D09 8.1)
        self._grip: GripReading = unknown_reading(self._cfg.gripper)
        #: 시작 순서(GetRobotVersion, ActGripper)를 마쳤나
        self._startup_done = False
        #: 계획 장면을 넣었나 (D09 7.1: 시작할 때 한 번)
        self._scene_done = False

        # ---------------- Command Server (D09 3절) ----------------
        #: 명령 문자열 서비스 클라이언트. 이 노드만 쓴다 (11/18 확정)
        self.cmd = robot_io.CommandClient(
            self, command_srv_type, self._cb_group, self._cfg.robot.cmd_timeout_s
        )
        # 실물은 약 100 Hz 로 낸다. 발행 쪽 QoS 를 확인하지 못해, reliable·best effort
        # 어느 쪽 발행자와도 이어지는 best effort 로 구독한다. TODO(B): [실물 확인]
        state_qos = QoSProfile(depth=10, reliability=ReliabilityPolicy.BEST_EFFORT)
        self.create_subscription(
            state_msg_type,
            robot_io.STATE_TOPIC,
            self._on_state,
            state_qos,
            callback_group=self._state_group,
        )

        # ---------------- 발행 (D07 4절) ----------------
        self._status_pub = self.create_publisher(RobotStatus, "/robot/status", 10)
        self._joint_pub = self.create_publisher(JointState, "/joint_states", 10)
        self._tf_broadcaster = StaticTransformBroadcaster(self)
        self._publish_tcp_tf()

        # ---------------- MoveIt (D09 7절) ----------------
        #: IK·충돌 검사 창구. moveit_msgs 가 없으면 None (CheckReach 는 NO_MOVEIT)
        self._moveit: reach.MoveItPort | None = None
        try:
            self._moveit = reach.MoveItPort(self, self._cfg, self._cb_group)
        except reach.MoveItUnavailable as exc:
            self.get_logger().warn(f"MoveIt 을 쓸 수 없음: {exc}")

        # ---------------- 액션 서버 (D07 7절) ----------------
        self._action_servers = [
            ActionServer(
                self,
                action_type,
                name,
                execute_callback=execute,
                goal_callback=self._on_goal,
                cancel_callback=self._on_cancel,
                callback_group=self._cb_group,
            )
            for action_type, name, execute in (
                (GoPose, "/motion/go_pose", self._execute_go_pose),
                (Pick, "/motion/pick", self._execute_pick),
                (Place, "/motion/place", self._execute_place),
            )
        ]

        # ---------------- 서비스 서버 (D07 6.3) ----------------
        self.create_service(
            CheckReach, "/motion/check_reach", self._on_check_reach, callback_group=self._cb_group
        )
        self.create_service(
            GetGripState,
            "/motion/get_grip_state",
            self._on_get_grip_state,
            callback_group=self._cb_group,
        )
        self.create_service(
            Trigger,
            "/motion/emergency_stop",
            self._on_emergency_stop,
            callback_group=self._cb_group,
        )
        self.create_service(
            Trigger, "/motion/reset_stop", self._on_reset_stop, callback_group=self._cb_group
        )

        # ---------------- 타이머 ----------------
        self.create_timer(STATUS_PERIOD_S, self._publish_status, callback_group=self._cb_group)
        self.create_timer(
            self._cfg.robot.grip_poll_period_s, self._housekeeping, callback_group=self._house_group
        )
        self.get_logger().info("kitting_motion 시작: Command Server 를 기다린다")

    # ---------------- 설정 ----------------

    def _resolve_config_dir(self, value: str) -> str:
        """config_dir 파라미터를 실제 폴더로 바꾼다. 비어 있으면 kitting_bringup/config."""
        if value:
            return value
        # kitting_bringup 은 package.xml 의존성에 넣지 않았다 (bringup 이 이 패키지를 띄우므로
        # 서로 의존하면 빌드 순서를 정하지 못한다). 그래서 실행할 때 찾는다.
        from ament_index_python.packages import get_package_share_directory

        return os.path.join(get_package_share_directory("kitting_bringup"), "config")

    def _publish_tcp_tf(self) -> None:
        """손목 끝 링크 → tcp 정적 TF 를 발행한다 (D06 2.5, D13 5.4).

        [호출] 시작할 때 한 번
        [주의] 컨트롤러 Tool 1과 같은 값(cell.yaml tcp)에서 나온다. 값이 null 이면
               발행하지 않는다 (D09 11절 4번 미정).
        """
        tcp = self._cfg.tcp
        if tcp.parent_link is None or not tcp.xyz_known:
            self.get_logger().warn(
                "tcp 정적 TF 를 발행하지 않음: cell.yaml tcp.parent_link 또는 xyz_mm 이 null"
            )
            return
        quat = pose_conv.rpy_to_quat(tcp.rpy_rad)
        msg = TransformStamped()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = tcp.parent_link
        msg.child_frame_id = TCP_FRAME
        msg.transform.translation.x = float(tcp.xyz_m[0])
        msg.transform.translation.y = float(tcp.xyz_m[1])
        msg.transform.translation.z = float(tcp.xyz_m[2])
        msg.transform.rotation.x = quat[0]
        msg.transform.rotation.y = quat[1]
        msg.transform.rotation.z = quat[2]
        msg.transform.rotation.w = quat[3]
        self._tf_broadcaster.sendTransform(msg)
        self.get_logger().info(f"정적 TF 발행: {tcp.parent_link} → {TCP_FRAME}")

    # ---------------- 실행기 창구가 쓰는 함수 ----------------

    def snapshot(self) -> tuple[RobotState | None, float | None]:
        """마지막 로봇 상태와 받은 뒤 지난 시간 (s)을 돌려준다."""
        # with: 블록을 나갈 때 잠금을 자동으로 푼다.
        with self._lock:
            state, stamp = self._state, self._state_time
        age_s = None if stamp is None else time.monotonic() - stamp
        return state, age_s

    @property  # @property: 괄호 없이 값처럼 읽는 함수
    def soft_estop(self) -> bool:
        """화면 E-STOP 으로 잠겼는가."""
        with self._lock:
            return self._soft_estop

    def take_enable_request(self) -> bool:
        """RobotEnable·Mode 를 보내야 하면 True 를 돌려주고 표시를 지운다."""
        with self._lock:
            need, self._need_enable = self._need_enable, False
        return need

    def set_grip(self, reading: GripReading) -> None:
        """마지막 그리퍼 간격을 바꾼다. /robot/status 가 이 값을 낸다."""
        with self._lock:
            self._grip = reading

    # ---------------- 상태 구독과 발행 (D09 8.1, 8.2) ----------------

    def _on_state(self, msg: Any) -> None:
        """로봇 상태 한 건을 받아 저장하고 /joint_states 로 바꿔 발행한다.

        [호출] /nonrt_state_data 를 받을 때마다 (실물 약 100 Hz, 가짜 20 Hz)
        """
        self._seq += 1
        state, missing = read_state(msg, self._seq)
        with self._lock:
            self._state = state
            self._state_time = time.monotonic()
            if state.emg or state.fault:
                # 오류가 풀린 뒤 첫 동작 전에 RobotEnable·Mode 를 다시 보낸다 (D09 8.4의 5번)
                self._need_enable = True
        if missing:
            self.get_logger().warn(
                f"[실물 확인] 상태 메시지에 없는 필드를 0으로 읽음: {', '.join(missing)}",
                once=True,
            )
        joints = JointState()
        joints.header.stamp = self.get_clock().now().to_msg()
        joints.name = list(self._cfg.robot.joint_names)
        joints.position = [float(v) for v in state.joints_rad()]  # 도 → rad (D09 8.2)
        self._joint_pub.publish(joints)  # velocity, effort 는 비워 둔다

    def _publish_status(self) -> None:
        """/robot/status 를 발행한다 (D09 8.1).

        [호출] 타이머, 0.1 s 마다 (10 Hz)
        """
        state, age_s = self.snapshot()
        with self._lock:
            soft_estop, grip = self._soft_estop, self._grip
        fields = make_status(state, age_s, self._cfg.robot.state_timeout_s, soft_estop)
        msg = RobotStatus()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.connected = fields.connected
        msg.estop = fields.estop
        msg.soft_estop = fields.soft_estop
        msg.fault = fields.fault
        msg.main_error = fields.main_error
        msg.sub_error = fields.sub_error
        msg.motion_done = fields.motion_done
        msg.grip = self._grip_msg(grip)
        self._status_pub.publish(msg)

    def _grip_msg(self, reading: GripReading) -> GripState:
        """GripReading 을 GripState 메시지로 바꾼다. 간격은 mm 로 넣는다 (width_mm)."""
        msg = GripState()
        msg.width_mm = float(pose_conv.m_to_mm(reading.width_m))
        msg.state = int(reading.state)
        msg.verified = bool(reading.verified)
        return msg

    # ---------------- 1 s 관리 타이머 ----------------

    def _housekeeping(self) -> None:
        """시작 순서, 계획 장면 넣기, 그리퍼 간격 갱신을 한다.

        [호출] 타이머, cell.yaml robot.grip_poll_period_s (1 s) 마다
        """
        if self._moveit is not None and not self._scene_done and self._moveit.ready():
            skipped = self._moveit.publish_scene()
            self._scene_done = True
            self.get_logger().info("계획 장면을 넣음 (cell.yaml collision_objects)")
            if skipped:
                self.get_logger().warn(
                    f"[실측 필요] 값이 null 이라 장면에 넣지 못한 물체: {', '.join(skipped)}"
                )
        if not self.cmd.ready():
            self.get_logger().warn(
                f"Command Server 서비스({robot_io.COMMAND_SERVICE})가 아직 없음",
                throttle_duration_sec=10.0,
            )
            return
        if not self._startup_done:
            self._startup()
            return
        with self._lock:
            idle = not self._busy
        if idle:
            self._refresh_grip()  # 액션이 없을 때만 1 s 마다 갱신한다 (D09 8.1)

    def _startup(self) -> None:
        """Command Server 가 뜬 뒤 한 번 하는 일 (D09 3.1, 3.2, 6.1).

        [순서] 1) GetRobotVersion 으로 응답 확인  2) 서버 파라미터 넣기
               3) ActGripper 로 그리퍼 활성화, grip_motion_done 확인
        [주의] RobotEnable·Mode 는 여기서 보내지 않는다. 첫 동작 명령 직전에 보낸다.
               실패하면 다음 주기에 다시 한다.
        """
        with self._lock:
            if self._busy:
                return
            self._busy = True  # 활성화하는 동안 액션을 받지 않는다
        try:
            version = self.cmd.send(robot_io.get_version_cmd())
            if not version.ok:
                self.get_logger().error(f"GetRobotVersion 거부: {version.raw!r}")
                return
            self.get_logger().info(f"Command Server 연결 확인: 버전 {', '.join(version.data)}")
            self._push_server_params()
            grip = self._cfg.gripper
            activated = self.cmd.send(robot_io.act_gripper_cmd(grip.index, 1))
            if not activated.ok:
                self.get_logger().error(f"ActGripper 거부: {activated.raw!r}")
                return
            if self._wait_grip_done(grip.motion_timeout_s):
                self.get_logger().info(f"그리퍼 {grip.index} 활성화 완료")
            else:
                # 다시 활성화하면 그리퍼가 또 움직이므로 되풀이하지 않고 경고만 남긴다
                self.get_logger().warn(
                    "그리퍼 활성화 뒤 grip_motion_done 을 확인하지 못함 [실물 확인]"
                )
            self._startup_done = True
        except robot_io.CommandTimeout as exc:
            self.get_logger().warn(f"시작 순서 실패, 다시 시도함: {exc}")
        finally:
            with self._lock:
                self._busy = False

    def _wait_grip_done(self, timeout_s: float) -> bool:
        """grip_motion_done 이 1인 상태를 timeout_s 안에 보는지 기다린다."""
        deadline = time.monotonic() + timeout_s
        time.sleep(self._cfg.gripper.done_grace_s)  # 신호가 0으로 내려갈 시간을 준다
        while time.monotonic() < deadline:
            state, age_s = self.snapshot()
            connected = is_connected(age_s, self._cfg.robot.state_timeout_s)
            if state is not None and connected and state.grip_done:
                return True
            time.sleep(motions.POLL_S)
        return False

    def _push_server_params(self) -> None:
        """Command Server 의 파라미터를 넣는다: 블렌딩 끔, 그리퍼 속도와 힘 (D09 3.1).

        [주의] 서버가 이 파라미터를 실행 중에 읽는지, 타입이 무엇인지 확인하지 못했다.
               결과는 기다리지 않고 로그로만 남긴다. D09 9.2대로 launch 가 서버를 띄울 때
               같은 값을 넘기는 것이 기본이다.
               TODO(B): [실물 확인] 파라미터 이름·타입·반영 시점 (RT-12 때 함께 확인)
        """
        from rcl_interfaces.srv import SetParameters

        client = self.create_client(
            SetParameters, f"{CMD_SERVER_NODE}/set_parameters", callback_group=self._cb_group
        )
        if not client.service_is_ready():
            self.get_logger().info(
                f"{CMD_SERVER_NODE} 의 파라미터 서비스가 없어 서버 파라미터를 넣지 않음 "
                "(launch 가 넘긴 값을 쓴다)"
            )
            self.destroy_client(client)
            return
        grip = self._cfg.gripper
        values: dict[str, Any] = dict(BLEND_PARAMS)
        values["gripper_vel"] = int(grip.speed_percent)
        values["gripper_force"] = int(grip.force_percent)
        request = SetParameters.Request()
        request.parameters = [
            Parameter(name, value=value).to_parameter_msg() for name, value in values.items()
        ]

        def done(future: Any) -> None:
            """응답이 오면 거부된 파라미터를 경고로 남긴다."""
            response = future.result()
            results = [] if response is None else list(response.results)
            failed = [
                f"{name}({r.reason})"
                for name, r in zip(values, results, strict=False)
                if not r.successful
            ]
            if failed:
                self.get_logger().warn(f"서버 파라미터 거부 [실물 확인]: {', '.join(failed)}")
            else:
                self.get_logger().info(f"서버 파라미터를 넣음: {values}")

        client.call_async(request).add_done_callback(done)

    def _read_grip(self) -> tuple[int, GripReading | None]:
        """GetGripperCurPosition 으로 간격을 한 번 읽는다.

        [반환] (결과 코드, 읽은 값). 무응답·그리퍼 오류는 206, 명령 거부는 208
        """
        try:
            response = self.cmd.send(robot_io.get_gripper_position_cmd())
            if not response.ok:
                return ResultCode.MOTION_FAILED, None
            fault, percent = robot_io.parse_gripper_position(response)
        except (robot_io.CommandTimeout, robot_io.ResponseError) as exc:
            self.get_logger().warn(
                f"그리퍼 간격을 읽지 못함 (206): {exc}", throttle_duration_sec=5.0
            )
            return ResultCode.NODE_TIMEOUT, None
        if fault != 0:
            self.get_logger().warn(f"그리퍼 오류 값 {fault} (206)", throttle_duration_sec=5.0)
            return ResultCode.NODE_TIMEOUT, None
        reading = make_reading(percent, self._cfg.gripper)
        self.set_grip(reading)
        return ResultCode.OK, reading

    def _refresh_grip(self) -> None:
        """액션이 없을 때 그리퍼 간격을 갱신한다 (D09 8.1)."""
        self._read_grip()

    # ---------------- Goal 수락과 취소 (D09 2.3, 5.5) ----------------

    def _on_goal(self, goal_request: Any) -> GoalResponse:
        """새 Goal 을 받을지 정한다. 세 액션이 함께 쓴다.

        [호출] C가 Goal 을 보낼 때마다
        [반환] 다른 액션을 실행 중이면 REJECT, 아니면 ACCEPT
        [주의] 잠금(soft_estop), 오류, 끊김은 여기서 거부하지 않는다. 수락한 뒤 실행
               콜백이 결과 코드(210, 207, 206)로 끝낸다. C가 숫자로 판단하게 하기 위해서다.
        """
        with self._lock:
            if self._busy:
                self.get_logger().warn("Goal 거부: 다른 액션 실행 중 (D09 2.3)")
                return GoalResponse.REJECT
            self._busy = True
        return GoalResponse.ACCEPT

    def _on_cancel(self, goal_handle: Any) -> CancelResponse:
        """취소 요청은 항상 받는다. 실행기가 정지 명령을 보내고 209로 끝낸다 (D09 5.5)."""
        self.get_logger().info("취소 요청을 받음")
        return CancelResponse.ACCEPT

    def _release_busy(self) -> None:
        """액션이 끝났음을 표시해 다음 Goal 을 받을 수 있게 한다."""
        with self._lock:
            self._busy = False

    def _precheck(self, missing: list[str], what: str) -> int:
        """액션을 시작하기 전에 잠금, 연결, 로봇 오류, 설정값을 확인한다.

        [반환] 0이면 시작해도 된다. 아니면 로봇을 움직이지 않고 그 코드로 끝낸다.
        [순서] 1) soft_estop 잠금 → 210 (D09 8.5)
               2) 상태 끊김       → 206 (D09 8.4의 4번)
               3) 비상정지·오류   → 207 (D09 8.4의 4번)
               4) 설정값 null, 모르는 source_type·target_type → 208 (D09 9절)
        """
        if self.soft_estop:
            self.get_logger().warn(f"{what}: 화면 E-STOP 잠금 중 (210). reset_stop 이 필요함")
            return ResultCode.SOFT_ESTOP
        state, age_s = self.snapshot()
        if state is None or not is_connected(age_s, self._cfg.robot.state_timeout_s):
            self.get_logger().error(f"{what}: 로봇 상태가 들어오지 않음 (206)")
            return ResultCode.NODE_TIMEOUT
        if state.emg or state.fault:
            self.get_logger().error(
                f"{what}: 로봇 오류 중 (207). emg = {int(state.emg)}, "
                f"main = {state.main_error}, sub = {state.sub_error}"
            )
            return ResultCode.ROBOT_FAULT
        if missing:
            self.get_logger().error(
                f"{what}: 필요한 값이 없거나 요청이 틀려 움직이지 않음 (208):\n  - "
                + "\n  - ".join(missing)
            )
            return ResultCode.MOTION_FAILED
        return ResultCode.OK

    def _action_timeout(self, limit_s: float | None) -> float:
        """액션 시간 제한 (s). task.yaml 값에서 여유를 뺀다 (머리말 6번)."""
        value = (limit_s or 0.0) - self._cfg.robot.action_timeout_margin_s
        return max(MIN_ACTION_TIMEOUT_S, value)

    def _finish(self, goal_handle: Any, code: int, what: str) -> None:
        """결과 코드에 맞게 액션 상태를 끝내고 로그를 남긴다."""
        if code == ResultCode.OK:
            goal_handle.succeed()
            self.get_logger().info(f"{what} 완료 (0)")
        elif code == ResultCode.CANCELED and goal_handle.is_cancel_requested:
            goal_handle.canceled()
            self.get_logger().info(f"{what} 취소됨 (209)")
        else:
            goal_handle.abort()
            self.get_logger().warn(f"{what} 실패 ({int(code)})")
        if code >= ResultCode.SLOT_STOCK_MISMATCH:
            # 2xx 로 끝났으면 다음 동작 전에 RobotEnable·Mode 를 다시 보낸다.
            # 보내던 중에 실패했을 수도 있고, 이미 켜져 있을 때 다시 보내도 문제가 없다.
            with self._lock:
                self._need_enable = True

    def _on_crash(self, what: str) -> int:
        """실행 콜백에서 예상하지 못한 예외가 났을 때: 정지 명령을 보내고 208로 끝낸다."""
        self.get_logger().error(f"{what}: 예상하지 못한 오류 (208)\n{traceback.format_exc()}")
        self._send_stop()
        return ResultCode.MOTION_FAILED

    # ---------------- 잡는 방향과 도달 확인 (D09 4.4, 7.3, 8.3) ----------------

    def _choose_yaw(
        self,
        x: float,
        y: float,
        approach_z: float,
        target_z: float,
        closing_yaw_rad: float,
        camera_side: str | None,
        what: str,
    ) -> tuple[int, float]:
        """180° 차이 나는 두 후보 가운데 하나를 고르고, 닿을 수 있는지 확인한다.

        [호출] Pick·Place 를 시작할 때 한 번. 고른 후보는 저장하지 않는다 (D09 7.3)
        [반환] (결과 코드, 고른 TCP yaw rad). 도달 불가면 208이고 로봇은 움직이지 않는다
        """
        cfg = self._cfg
        if not self._reach_in_action:
            choice = pose_conv.select_grasp_yaw(
                closing_yaw_rad,
                camera_side,
                cfg.tcp.camera_axis,
                j6_ref_rad=cfg.robot.j6_ref_rad,
                j6_range_rad=cfg.moveit.j6_range_rad,
            )
            self.get_logger().info(
                f"{what}: 도달 확인을 건너뜀 (reach_check_in_action = false). "
                f"후보 {choice.index} ({choice.note})"
            )
            return ResultCode.OK, choice.yaw_rad
        if self._moveit is None or not self._moveit.ready():
            self.get_logger().error(f"{what}: move_group 이 없어 도달 확인을 못 함 (208)")
            return ResultCode.MOTION_FAILED, 0.0
        state, _age = self.snapshot()
        if state is None:
            return ResultCode.NODE_TIMEOUT, 0.0
        try:
            result = reach.check_target(
                self._moveit,
                x,
                y,
                approach_z,
                target_z,
                closing_yaw_rad,
                camera_side,
                cfg.tcp.camera_axis,
                state.joints_rad(),
                reach.params_from_config(cfg),
            )
        except reach.MoveItUnavailable as exc:
            self.get_logger().error(f"{what}: move_group 무응답으로 도달 확인을 못 함 (208): {exc}")
            return ResultCode.MOTION_FAILED, 0.0
        if not result.reachable or result.yaw_rad is None:
            self.get_logger().error(
                f"{what}: 도달 불가 (208). 사유 {result.reason} ({result.note})"
            )
            return ResultCode.MOTION_FAILED, 0.0
        self.get_logger().info(
            f"{what}: 잡는 방향 yaw {math.degrees(result.yaw_rad):.1f}° ({result.note})"
        )
        return ResultCode.OK, result.yaw_rad

    # ---------------- GoPose (D09 5.2) ----------------

    def _execute_go_pose(self, goal_handle: Any) -> GoPose.Result:
        """이름 붙은 자세로 이동한다. SAFE_LIFT 는 지금 위치에서 수직으로 안전 높이까지.

        [호출] /motion/go_pose Goal 을 수락한 뒤 한 번 (executor 스레드)
        [반환] code: 0 / 202 / 206 / 207 / 208 / 209 / 210
        """
        pose_name = goal_handle.request.pose_name
        what = f"GoPose({pose_name})"
        result = GoPose.Result()
        try:
            self.get_logger().info(f"{what} 시작")
            code = self._precheck(config.missing_for_go_pose(self._cfg, pose_name), what)
            if code == ResultCode.OK:

                def make_feedback(stage: str, progress: float) -> GoPose.Feedback:
                    """GoPose 피드백: stage 와 progress (0 ~ 1)."""
                    feedback = GoPose.Feedback()
                    feedback.stage = stage
                    feedback.progress = float(progress)
                    return feedback

                port = _ActionPort(self, goal_handle, make_feedback, what)
                timeout_s = self._action_timeout(self._cfg.timeouts.go_pose_s)
                executor = motions.MotionExecutor(self._cfg, port, timeout_s)
                code = motions.run_go_pose(executor, self._cfg, port, pose_name)
        except Exception:
            # 어떤 예외가 나도 로봇을 세우고 결과 코드를 돌려줘야 하므로 모두 잡는다
            code = self._on_crash(what)
        finally:
            self._release_busy()
        result.code = int(code)
        self._finish(goal_handle, code, what)
        return result

    # ---------------- Pick (D09 5.3) ----------------

    def _execute_pick(self, goal_handle: Any) -> Pick.Result:
        """보관 자리나 상자 구멍에서 블록을 집는다.

        [호출] /motion/pick Goal 을 수락한 뒤 한 번
        [반환] code: 0 / 103 / 104 / 202 / 206 / 207 / 208 / 209 / 210
               grip: 들어 올린 직후 간격 (검사 지점 ①). 읽기 전에 끝나면 마지막 값
        [주의] grasp_yaw 는 손가락이 닫히는 방향(블록 짧은 축)이다 (D07 5.1).
               SOURCE_HOLE 에서도 같다. 구멍의 긴 축을 그대로 넣으면 90° 어긋난다.
        """
        goal = goal_handle.request
        cfg = self._cfg
        source = int(goal.source_type)
        where = goal.slot_id if source == PickSource.SLOT else f"구멍 {goal.hole_index}"
        what = f"Pick({goal.item_code}, {where})"
        result = Pick.Result()
        reading: GripReading | None = None
        try:
            self.get_logger().info(f"{what} 시작")
            if source not in (PickSource.SLOT, PickSource.HOLE):
                missing = [f"모르는 source_type {source}"]
            else:
                missing = config.missing_for_pick(cfg, source, goal.slot_id, goal.item_code)
                if self._reach_in_action:
                    missing += config.missing_for_reach(cfg)
            code = self._precheck(missing, what)
            if code == ResultCode.OK:
                size = cfg.size_of(goal.item_code)
                depth = motions.pick_grip_depth(
                    cfg.gripper.grip_depth_m[str(size)],
                    source,
                    cfg.seated_top_m,
                    cfg.heights.release_above_plate_m,
                )
                top = goal.top_pose.position
                heights = motions.pick_heights(float(top.z), depth, cfg.heights)
                camera_side = (
                    cfg.slots[goal.slot_id].camera_side if source == PickSource.SLOT else None
                )
                code, yaw = self._choose_yaw(
                    float(top.x),
                    float(top.y),
                    heights.approach_z,
                    heights.grasp_z,
                    float(goal.grasp_yaw),
                    camera_side,
                    what,
                )
            if code == ResultCode.OK:

                def make_feedback(stage: str, _progress: float) -> Pick.Feedback:
                    """Pick 피드백: stage 만 있다."""
                    feedback = Pick.Feedback()
                    feedback.stage = stage
                    return feedback

                plan = motions.PickPlan(
                    x=float(top.x),
                    y=float(top.y),
                    yaw_rad=yaw,
                    heights=heights,
                    expected_width_m=pose_conv.mm_to_m(goal.expected_width_mm),
                )
                port = _ActionPort(self, goal_handle, make_feedback, what)
                timeout_s = self._action_timeout(cfg.timeouts.pick_s)
                executor = motions.MotionExecutor(cfg, port, timeout_s)
                code, reading = motions.run_pick(executor, cfg, port, plan)
        except Exception:
            code = self._on_crash(what)
        finally:
            self._release_busy()
        with self._lock:
            last = self._grip
        result.code = int(code)
        result.grip = self._grip_msg(reading or last)
        self._finish(goal_handle, code, what)
        return result

    # ---------------- Place (D09 5.4) ----------------

    def _execute_place(self, goal_handle: Any) -> Place.Result:
        """든 블록을 상자 구멍, NG 트레이, 보관 자리에 놓는다.

        [호출] /motion/place Goal 을 수락한 뒤 한 번
        [반환] code: 0 / 202 / 203 / 206 / 207 / 208 / 209 / 210
               grip_above_target: 내려가기 전 간격 (검사 지점 ③). 읽기 전에 끝나면 마지막 값
        [주의] yaw 해석은 머리말 [설계서와의 차이] 2번을 따른다.
        """
        goal = goal_handle.request
        cfg = self._cfg
        target = int(goal.target_type)
        what = f"Place(target_type={target}, 구멍 {goal.hole_index}, 자리 '{goal.slot_id}')"
        result = Place.Result()
        reading: GripReading | None = None
        try:
            self.get_logger().info(f"{what} 시작")
            if target not in (PlaceTarget.HOLE, PlaceTarget.NG_TRAY, PlaceTarget.SHELF_SLOT):
                missing = [f"모르는 target_type {target}"]
            else:
                missing = config.missing_for_place(cfg, target, goal.slot_id)
                if self._reach_in_action:
                    missing += config.missing_for_reach(cfg)
            code = self._precheck(missing, what)
            if code == ResultCode.OK:
                pos = goal.target_pose.position
                x, y, surface_z = float(pos.x), float(pos.y), float(pos.z)
                closing_yaw = float(goal.yaw) + cfg.robot.place_yaw_offset_rad
                camera_side: str | None = None
                if target == PlaceTarget.NG_TRAY:
                    # NG 트레이는 놓는 점이 하나다. target_pose 는 쓰지 않는다 (D09 5.4, D12 7.2)
                    x, y = float(cfg.ng_tray.center_xy_m[0]), float(cfg.ng_tray.center_xy_m[1])
                    surface_z = float(cfg.ng_tray.floor_z_m)
                elif target == PlaceTarget.SHELF_SLOT:
                    closing_yaw = float(goal.yaw)  # 집을 때의 grasp_yaw 그대로 (머리말 2번)
                    camera_side = cfg.slots[goal.slot_id].camera_side
                heights = motions.place_heights(target, surface_z, cfg.heights)
                code, yaw = self._choose_yaw(
                    x, y, heights.approach_z, heights.release_z, closing_yaw, camera_side, what
                )
            if code == ResultCode.OK:

                def make_feedback(stage: str, _progress: float) -> Place.Feedback:
                    """Place 피드백: stage 만 있다."""
                    feedback = Place.Feedback()
                    feedback.stage = stage
                    return feedback

                plan = motions.PlacePlan(
                    x=x,
                    y=y,
                    yaw_rad=yaw,
                    heights=heights,
                    expected_width_m=pose_conv.mm_to_m(goal.expected_width_mm),
                )
                port = _ActionPort(self, goal_handle, make_feedback, what)
                timeout_s = self._action_timeout(cfg.timeouts.place_s)
                executor = motions.MotionExecutor(cfg, port, timeout_s)
                code, reading = motions.run_place(executor, cfg, port, plan)
        except Exception:
            code = self._on_crash(what)
        finally:
            self._release_busy()
        with self._lock:
            last = self._grip
        result.code = int(code)
        result.grip_above_target = self._grip_msg(reading or last)
        self._finish(goal_handle, code, what)
        return result

    # ---------------- 서비스: CheckReach (D09 7절) ----------------

    def _slot_camera_side(self, x: float, y: float) -> str | None:
        """목표가 어느 자리 중심 근처면 그 자리의 camera_side 를 돌려준다 (머리말 4번)."""
        for slot in self._cfg.slots.values():
            cx, cy = slot.center_xy_m
            if cx is None or cy is None:
                continue
            if math.hypot(x - cx, y - cy) <= SLOT_MATCH_RADIUS_M:
                return slot.camera_side
        return None

    def _on_check_reach(
        self, request: CheckReach.Request, response: CheckReach.Response
    ) -> CheckReach.Response:
        """모든 목표의 도달·충돌을 MoveIt 2로 미리 확인한다. 로봇은 움직이지 않는다.

        [호출] C가 주문을 시작하기 전(04 순서 계획)에 한 번 (D09 7절)
        [인자] targets[i]: 목표 위치 (m, base_link). 방향은 쓰지 않는다
               yaws[i]: 그 목표의 긴 축 방향 (rad). place_yaw_offset_deg 를 더해 닫히는
                        방향을 만든다
        [반환] reachable[i], reasons[i] (D09 7.2). code 는 머리말 [설계서와의 차이] 3번
        """
        count = len(request.targets)
        cfg = self._cfg

        def fill(code: int, reason: str) -> CheckReach.Response:
            """모든 목표를 같은 사유로 '도달 불가'라고 답한다."""
            response.code = int(code)
            response.reachable = [False] * count
            response.reasons = [reason] * count
            self.get_logger().warn(f"CheckReach: 목표 {count}개 모두 {reason} ({int(code)})")
            return response

        if len(request.yaws) != count:
            return fill(ResultCode.MOTION_FAILED, REASON_BAD_REQUEST)
        missing = config.missing_for_reach(cfg)
        if missing:
            self.get_logger().error(
                "CheckReach: 필요한 설정값이 없음 [실측 필요]:\n  - " + "\n  - ".join(missing)
            )
            return fill(ResultCode.MOTION_FAILED, REASON_NO_CONFIG)
        state, age_s = self.snapshot()
        if state is None or not is_connected(age_s, cfg.robot.state_timeout_s):
            return fill(ResultCode.NODE_TIMEOUT, REASON_NO_STATE)
        if self._moveit is None or not self._moveit.ready():
            return fill(ResultCode.NODE_TIMEOUT, REASON_NO_MOVEIT)

        params = reach.params_from_config(cfg)
        seed = state.joints_rad()
        reachable: list[bool] = []
        reasons: list[str] = []
        try:
            for pose, yaw in zip(request.targets, request.yaws, strict=True):
                x, y, z = float(pose.position.x), float(pose.position.y), float(pose.position.z)
                result = reach.check_target(
                    self._moveit,
                    x,
                    y,
                    z + cfg.heights.approach_m,
                    z,
                    float(yaw) + cfg.robot.place_yaw_offset_rad,
                    self._slot_camera_side(x, y),
                    cfg.tcp.camera_axis,
                    seed,
                    params,
                )
                reachable.append(result.reachable)
                reasons.append(result.reason)
        except reach.MoveItUnavailable as exc:
            self.get_logger().error(f"CheckReach: move_group 무응답: {exc}")
            return fill(ResultCode.NODE_TIMEOUT, REASON_NO_MOVEIT)
        response.code = int(ResultCode.OK)
        response.reachable = reachable
        response.reasons = reasons
        failed = [f"{i}:{r}" for i, r in enumerate(reasons) if r]
        self.get_logger().info(
            f"CheckReach: 목표 {count}개 중 도달 불가 {len(failed)}개 {failed if failed else ''}"
        )
        return response

    # ---------------- 서비스: GetGripState (D09 6절) ----------------

    def _on_get_grip_state(
        self, request: GetGripState.Request, response: GetGripState.Response
    ) -> GetGripState.Response:
        """지금 그리퍼 간격을 읽어 답한다.

        [호출] C가 00 자가 점검, 이송 중간 확인, 버튼 처리 전에 (D07 6.3)
        [반환] code: 0 / 206 (무응답, 그리퍼 오류) / 208 (명령 거부). 실패하면 마지막 값을 담는다
        """
        code, reading = self._read_grip()
        with self._lock:
            last = self._grip
        response.code = int(code)
        response.grip = self._grip_msg(reading or last)
        return response

    # ---------------- 서비스: 화면 E-STOP 과 정지 해제 (D09 8.5, D07 6.3) ----------------

    def _send_stop(self) -> bool:
        """Command Server 에 정지 명령을 보낸다. [반환] 서버가 받았으면 True

        [미정] 실물의 정지 명령 이름은 미정이다 (D09 11절 3번). cell.yaml
               robot.stop_command 값을 그대로 쓴다. TODO(B): [실물 확인]
        """
        try:
            response = self.cmd.send(robot_io.stop_cmd(self._cfg.robot.stop_command or ""))
        except (ValueError, robot_io.CommandTimeout) as exc:
            self.get_logger().error(f"정지 명령을 보내지 못함: {exc}")
            return False
        if not response.ok:
            self.get_logger().error(f"정지 명령 거부: {response.raw!r}")
        return response.ok

    def _on_emergency_stop(
        self, request: Trigger.Request, response: Trigger.Response
    ) -> Trigger.Response:
        """화면 E-STOP: 잠그고 정지 명령을 보낸다. 그리퍼는 열지 않는다.

        [호출] D(대시보드)가 직접 부른다. C를 거치지 않는 유일한 호출 (11/19 확정)
        [순서] 1) soft_estop = true (진행 중 액션은 실행기가 210으로 끝낸다)
               2) Command Server 에 정지 명령
        [반환] success: 정지 명령을 보냈나. 이미 잠겨 있었으면 true (D07 6.3)
        [주의] 물리 비상정지를 대신하지 않는다. 든 블록은 그대로 둔다 (D06 8절 11번).
        """
        with self._lock:
            already = self._soft_estop
            self._soft_estop = True
        if not already:
            self.get_logger().info("화면 E-STOP: 잠금 (soft_estop: false → true)")
        sent = self._send_stop()
        response.success = bool(sent or already)
        if sent:
            response.message = "정지 명령을 보냄" + (" (이미 잠겨 있음)" if already else "")
        else:
            response.message = "잠갔지만 정지 명령을 보내지 못함. 물리 비상정지를 쓴다"
        return response

    def _on_reset_stop(
        self, request: Trigger.Request, response: Trigger.Response
    ) -> Trigger.Response:
        """E-STOP 잠금을 푼다. 로봇은 움직이지 않는다.

        [호출] C만 부른다. RESET 버튼을 받았을 때 (11/19 확정)
        [반환] success: 잠금이 풀렸나. 로봇 오류나 물리 비상정지가 남아 있으면 false
        [주의] 다음 동작(SAFE_LIFT)은 C가 보낸다 (D06 5.3).
        """
        state, _age = self.snapshot()
        if state is not None and (state.emg or state.fault):
            response.success = False
            response.message = (
                f"로봇 오류·비상정지가 남아 있음 (emg = {int(state.emg)}, "
                f"main = {state.main_error}, sub = {state.sub_error})"
            )
            self.get_logger().warn(f"정지 해제 거부: {response.message}")
            return response
        with self._lock:
            was_locked = self._soft_estop
            self._soft_estop = False
        if was_locked:
            self.get_logger().info("정지 해제: 잠금 풀림 (soft_estop: true → false)")
        response.success = True
        response.message = "잠금 해제"
        return response


def main(args: list[str] | None = None) -> None:
    """노드를 만들고 종료할 때까지 돈다. [호출] ros2 run / launch

    [주의] 액션 실행 중에도 E-STOP 서비스, 상태 구독, 서비스 응답 수신이 돌아야 해서
           여러 스레드로 콜백을 돌리는 MultiThreadedExecutor 를 쓴다.
    """
    rclpy.init(args=args)
    logger = rclpy.logging.get_logger("kitting_motion")
    try:
        # fairino_msgs 는 FAIRINO 공식 패키지에 있다. 없으면 안내하고 끝낸다.
        command_srv_type, state_msg_type = robot_io.load_fairino_types()
        node = KittingMotion(command_srv_type, state_msg_type)
    except (robot_io.FairinoMsgsMissing, config.ConfigError) as exc:
        logger.error(f"kitting_motion 을 시작하지 못함: {exc}")
        rclpy.try_shutdown()
        return

    executor = MultiThreadedExecutor(num_threads=EXECUTOR_THREADS)
    executor.add_node(node)
    try:
        executor.spin()
    except KeyboardInterrupt:
        pass  # Ctrl+C 는 정상 종료로 본다
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
