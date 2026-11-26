"""
==============================================================================
fake_motion.py
B 파트 모션 노드(kitting_motion)를 대신하는 가짜 노드다.
mode:=fake motion:=fake 에서, B의 진짜 노드가 완성되기 전까지 쓴다.

[하는 일]
  - 로봇 없이 GoPose, Pick, Place 액션을 정해진 시간만큼 기다린 뒤 끝낸다.
  - 집기와 놓기를 가짜 세계(World)에 반영하고 다른 가짜 노드에 알린다. 반영하는 때는
    그리퍼가 움직이는 단계가 끝난 때다: Pick 은 close 뒤, Place 는 release 뒤.
    그래서 lift 중에 멈추면 블록은 손에 있고, retreat 중에 멈추면 블록은 이미 놓여 있다.
  - /robot/status와 /joint_states를 10 Hz로 발행한다.
  - 화면 E-STOP(/motion/emergency_stop)을 받으면 진행 중 액션을 210으로 끝내고
    /motion/reset_stop이 올 때까지 새 Goal을 거부한다 (D07 6.3).
  - 오류 주입(inject_case)이 걸리면 그 호출에서 정해진 결과 코드를 돌려준다.
[연결] 제공 (진짜 노드와 같은 이름과 타입. D07 6.3, 7절)
  action /motion/go_pose         kitting_interfaces/action/GoPose      (B → C)
  action /motion/pick            kitting_interfaces/action/Pick        (B → C)
  action /motion/place           kitting_interfaces/action/Place       (B → C)
  srv /motion/check_reach        kitting_interfaces/srv/CheckReach     (B → C)
  srv /motion/get_grip_state     kitting_interfaces/srv/GetGripState   (B → C)
  srv /motion/emergency_stop     std_srvs/srv/Trigger                  (B → D, 화면 E-STOP)
  srv /motion/reset_stop         std_srvs/srv/Trigger                  (B → C만)
  topic /robot/status            kitting_interfaces/msg/RobotStatus, 10 Hz, 기본 QoS
  topic /joint_states            sensor_msgs/msg/JointState, 10 Hz (발행자는 하나, D07 2절)
  srv /fake/clear_fault          std_srvs/srv/Trigger, 가짜 전용: 로봇 오류 해제 흉내 (제안)
  topic /fake/world_event        가짜 노드끼리 세계를 맞춤 (node_base.py)
[순서] 액션 하나: Goal 수락 → 단계별 대기(피드백), 그리퍼 단계 뒤 세계 반영 → 결과 코드
         Pick : approach → descend → close → [블록을 손으로] → lift
         Place: transit → above_target → [간격 확인] → descend → release → [블록을 목표로]
                → retreat
[설정] 파라미터 config_dir, scenario_file, inject_case, inject_at_attempt (node_base.py)
       시나리오의 timing(go_pose_s, pick_s, place_s)과 gripper.verified
[사용] ros2 run kitting_fake fake_motion
       오류 해제 흉내: ros2 service call /fake/clear_fault std_srvs/srv/Trigger
[근거] D06 9.1, D07 6.3·7절, D09 5절·8절 (진짜 노드의 동작)
[설계서와의 차이]
  - 잠긴 동안(soft_estop) 새 Goal은 거부한다 (D07 6.3 "새 Goal 거부(잠금)", 11/19 확정).
    D09 8.5의 '수락한 뒤 210으로 바로 끝냄'(제안)은 따르지 않는다. 두 문서가 달라
    11/26 팀이 D07 쪽으로 정했다. C는 거부를 208로 읽는다.
  - 관절은 이동 중간을 그리지 않고 도착 자세만 낸다. 티칭 전(null) 자세는 0으로 낸다.
  - CheckReach는 항상 도달 가능으로 답한다 (MoveIt 없음).
  - 실물은 오류 해제를 티칭 펜던트에서 한다. 가짜는 /fake/clear_fault로 흉내 낸다.
  - Pick(SOURCE_POSE)는 top_pose 의 x, y 로 '상자 위 블록'의 자리 번호를 되찾아 집는다
    (scenario.box_block_spot_at). 그 위치에 블록이 없거나 누워 있으면 빈손(103)이다 (제안).
  - 세계를 바꾸는 때를 단계로 나눈 것은 이 파일이 정했다 (제안). D09 5절은 단계의 순서만
    정했다. 실패가 정해진 단계(빈손 103, 구멍 위 빈손 203, 주입된 코드)에서는 남은 단계를
    기다리지 않고 바로 끝낸다.
[!] 진짜 kitting_motion, fake_cmd_server와 함께 띄우지 않는다 (D06 9.3).
==============================================================================
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

import rclpy
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from sensor_msgs.msg import JointState
from std_srvs.srv import Trigger

from kitting_fake.injector import (
    EFFECT_DROP_HELD,
    EFFECT_ESTOP_HOLDING,
    EFFECT_ESTOP_RELEASED,
    EFFECT_FAULT,
    EFFECT_GRIP_ABNORMAL,
    EFFECT_PICK_NO_TAKE_UNVERIFIED,
    EFFECT_SLOT_LOSE_EXTRA,
    EFFECT_SOFT_ESTOP,
    TARGET_BOX_PICK,
    TARGET_BOX_PLACE,
    TARGET_GET_GRIP_STATE,
    TARGET_GO_POSE,
    TARGET_PICK,
    TARGET_PLACE,
    Injection,
)
from kitting_fake.node_base import FakeNodeBase
from kitting_fake.scenario import (
    BOX_AT_HAND,
    OP_DROP_HELD,
    OP_PUT_BACK_IN_SLOT,
    OP_PUT_BOX_IN_JIG,
    OP_PUT_IN_HOLE,
    OP_PUT_IN_NG_TRAY,
    OP_SET_VIEW,
    OP_SLOT_LOSE_ONE,
    OP_TAKE_BOX,
    OP_TAKE_FROM_BOX,
    OP_TAKE_FROM_HOLE,
    OP_TAKE_FROM_SLOT,
    WorldError,
    box_block_spot_at,
)
from kitting_interfaces.action import GoPose, Pick, Place
from kitting_interfaces.msg import GripState, ResultCode, RobotStatus
from kitting_interfaces.srv import CheckReach, GetGripState

#: /robot/status와 /joint_states 발행 간격 (초). 10 Hz (D07 4절)
STATUS_PERIOD_S = 0.1
#: 가짜 동작을 나누어 기다리는 한 걸음 (초). 걸음마다 취소와 E-STOP을 본다
STEP_S = 0.05
#: 현재 위치에서 수직으로 올라가는 특수 자세 이름 (D07 7절). 도착 자세를 바꾸지 않는다
SAFE_LIFT = "SAFE_LIFT"
#: 액션 피드백의 단계 이름 (D07 7절)
GO_POSE_STAGES = ("moving",)
PICK_STAGES = ("approach", "descend", "close", "lift")
PLACE_STAGES = ("transit", "above_target", "descend", "release", "retreat")
#: Pick 에서 이 단계가 끝나면 블록이 손에 들어온다 (그리퍼를 닫은 뒤)
PICK_GRASP_STAGE = "close"
#: '잡기 전에 멈춤' 주입(ESTOP_PICK_EMPTY)이 Pick 을 끝내는 단계. 그리퍼를 닫기 전이다
PICK_STOP_BEFORE_GRASP_STAGE = "descend"
#: Place 에서 이 단계가 끝나면 내려가기 전 간격을 본다 (검사 지점 ③, D09 5.4)
PLACE_CHECK_STAGE = "above_target"
#: Place 에서 이 단계가 끝나면 블록이 손을 떠나 목표에 놓인다 (그리퍼를 연 뒤)
PLACE_RELEASE_STAGE = "release"
#: 가짜 그리퍼 간격 (mm): 블록을 잡았을 때, 폭이 이상할 때. 빈손은 0
HOLDING_WIDTH_MM = 25.0
ABNORMAL_WIDTH_MM = 35.0


class FakeMotion(FakeNodeBase):
    """B의 액션 3종과 서비스 4종, 로봇 상태 발행을 흉내 내는 노드."""

    def __init__(self) -> None:
        super().__init__("fake_motion")

        # ---------------- 내부 상태 ----------------
        #: 액션 실행 중에도 E-STOP과 상태 발행이 돌 수 있게 콜백을 함께 돌린다.
        #: ReentrantCallbackGroup: 이 묶음의 콜백은 동시에 실행될 수 있다
        self._cb_group = ReentrantCallbackGroup()
        #: 아래 깃발들을 읽고 쓸 때 잡는 잠금
        self._state_lock = threading.Lock()
        #: 액션을 실행 중인가. 한 번에 하나만 실행한다 (D09 2.3)
        self._busy = False
        #: 화면 E-STOP으로 잠겼나 (RobotStatus.soft_estop)
        self._soft_estop = False
        #: 로봇 오류가 켜졌나 (RobotStatus.fault). /fake/clear_fault로 끈다
        self._fault = False
        #: 폭 이상으로 잡고 있나 (P6). 블록을 놓으면 꺼진다
        self._grip_abnormal = False
        #: 마지막으로 도착한 자세 이름. /joint_states에 쓴다
        self._pose_name = "HOME"

        # ---------------- 발행 (D07 4절) ----------------
        self._status_pub = self.create_publisher(RobotStatus, "/robot/status", 10)
        self._joint_pub = self.create_publisher(JointState, "/joint_states", 10)
        self.create_timer(STATUS_PERIOD_S, self._publish_status, callback_group=self._cb_group)

        # ---------------- 액션 서버 (D07 7절) ----------------
        self._go_pose_server = ActionServer(
            self,
            GoPose,
            "/motion/go_pose",
            execute_callback=self._execute_go_pose,
            goal_callback=self._on_goal,
            cancel_callback=self._on_cancel,
            callback_group=self._cb_group,
        )
        self._pick_server = ActionServer(
            self,
            Pick,
            "/motion/pick",
            execute_callback=self._execute_pick,
            goal_callback=self._on_goal,
            cancel_callback=self._on_cancel,
            callback_group=self._cb_group,
        )
        self._place_server = ActionServer(
            self,
            Place,
            "/motion/place",
            execute_callback=self._execute_place,
            goal_callback=self._on_goal,
            cancel_callback=self._on_cancel,
            callback_group=self._cb_group,
        )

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
        # 가짜 전용 (제안): 티칭 펜던트에서 오류를 해제한 것처럼 fault를 끈다.
        self.create_service(
            Trigger, "/fake/clear_fault", self._on_clear_fault, callback_group=self._cb_group
        )

    # ---------------- Goal 수락과 취소 ----------------

    def _on_goal(self, goal_request: Any) -> GoalResponse:
        """새 Goal을 받을지 정한다. 세 액션이 함께 쓴다.

        [호출] C가 send_goal_async를 부를 때마다
        [반환] 잠겨 있거나(soft_estop) 다른 액션을 실행 중이면 REJECT, 아니면 ACCEPT
        """
        # with: 블록을 나갈 때 잠금을 자동으로 푸는 문법
        with self._state_lock:
            if self._soft_estop:
                # 잠긴 동안에는 새 Goal 을 받지 않는다 (D07 6.3). reset_stop 이 와야 풀린다
                self.get_logger().warn("Goal 거부: 화면 E-STOP 잠금 중 (reset_stop 필요)")
                return GoalResponse.REJECT
            if self._busy:
                self.get_logger().warn("Goal 거부: 다른 액션 실행 중 (D09 2.3)")
                return GoalResponse.REJECT
            self._busy = True
        return GoalResponse.ACCEPT

    def _on_cancel(self, goal_handle: Any) -> CancelResponse:
        """취소 요청은 항상 받는다. 실행 중인 액션이 다음 걸음에서 209로 끝난다."""
        return CancelResponse.ACCEPT

    # ---------------- GoPose ----------------

    def _execute_go_pose(self, goal_handle: Any) -> GoPose.Result:
        """이름 붙은 자세로 이동을 흉내 낸다.

        [호출] /motion/go_pose Goal을 수락한 뒤 한 번 (액션 서버 스레드)
        [반환] code: OK / 207 (오류 중) / 209 (취소) / 210 (화면 E-STOP), 주입 때는 그 코드
        """
        pose_name = goal_handle.request.pose_name
        result = GoPose.Result()
        try:
            code = self._precheck()
            injection = self.injector.check(TARGET_GO_POSE) if code == ResultCode.OK else None
            if injection is not None:
                # X2(207), X3(208), X4(210): 이동을 시작하자마자 실패한 것으로 본다.
                self._apply_flag_effect(injection)
                code = injection.code
            if code == ResultCode.OK:
                code = self._simulate(
                    goal_handle,
                    GO_POSE_STAGES,
                    self._timing("go_pose_s"),
                    GoPose.Feedback,
                    with_progress=True,
                )
            if code == ResultCode.OK and pose_name != SAFE_LIFT:
                self._pose_name = pose_name
                # fake_vision 이 어디를 보는지 알게 한다 (상자 대기 자리인지 지그인지)
                self._safe_change(OP_SET_VIEW, pose_name=pose_name)
            result.code = code
            self._finish(goal_handle, code, f"GoPose({pose_name})")
            return result
        finally:
            self._release_busy()

    # ---------------- Pick ----------------

    def _execute_pick(self, goal_handle: Any) -> Pick.Result:
        """집기를 흉내 내고, 집은 블록을 가짜 세계에 반영한다.

        [호출] /motion/pick Goal을 수락한 뒤 한 번
        [반환] code: OK / 103 (빈 자리·빈 구멍) / 207 / 208 / 209 / 210, 주입 때는 그 코드
               grip: 들어 올린 직후 간격 (검사 지점 ①, D06 4.2)
        """
        goal = goal_handle.request
        result = Pick.Result()
        #: 그리퍼 간격을 UNKNOWN 으로 답할지 (T1 주입). 아래 after_stage 가 바꾼다
        unverified = [False]
        try:
            code = self._precheck()
            # 상자 집기(SOURCE_BOX)는 블록 집기와 따로 센다 (K3)
            is_box = goal.source_type == Pick.Goal.SOURCE_BOX
            target = TARGET_BOX_PICK if is_box else TARGET_PICK
            injection = self.injector.check(target) if code == ResultCode.OK else None

            def after_stage(stage: str) -> int:
                """그리퍼를 닫은 뒤(close) 블록을 손으로 옮긴다. 다른 단계는 세계를 그대로 둔다."""
                effect = injection.effect if injection is not None else ""
                if stage == PICK_STOP_BEFORE_GRASP_STAGE and effect == EFFECT_SOFT_ESTOP:
                    # ESTOP_PICK_EMPTY: 내려가다 화면 E-STOP. 그리퍼를 닫기 전이라 블록은 자리에
                    # 그대로다. 마지막 피드백은 descend 다
                    self.get_logger().warn(f"Pick: 오류 주입 {injection.case_id} ({effect})")
                    self._apply_flag_effect(injection)
                    return injection.code
                if stage != PICK_GRASP_STAGE:
                    return ResultCode.OK
                if injection is None:
                    return self._take_block(goal)
                picked_code, unverified[0] = self._pick_injected(injection, goal)
                return picked_code

            if code == ResultCode.OK:
                code = self._simulate(
                    goal_handle, PICK_STAGES, self._timing("pick_s"), Pick.Feedback, after_stage
                )
            result.code = code
            result.grip = self._grip_msg(unverified[0])
            # 로그에 남길 '집은 곳': 자리 번호, 구멍 번호, 또는 자세(SOURCE_POSE)
            if goal.source_type == Pick.Goal.SOURCE_BOX:
                where = "상자 대기 자리"
            elif goal.source_type == Pick.Goal.SOURCE_SLOT:
                where = goal.slot_id
            elif goal.source_type == Pick.Goal.SOURCE_POSE:
                where = f"pose x={goal.top_pose.position.x:.3f} y={goal.top_pose.position.y:.3f}"
            else:
                where = goal.hole_index
            self._finish(goal_handle, code, f"Pick({goal.item_code}, {where})")
            return result
        finally:
            self._release_busy()

    def _take_block(self, goal: Any) -> int:
        """자리, 구멍, 또는 상자 위에서 블록을 집어 세계에 반영한다.

        [인자] goal: Pick.Goal. source_type 에 따라 집는 곳이 다르다
                 SOURCE_SLOT: slot_id 자리의 맨 위 블록
                 SOURCE_HOLE: hole_index 구멍에 든 블록
                 SOURCE_POSE: top_pose 위치에 있는 상자 위 블록 (11/23 확정)
                 SOURCE_BOX: 상자 대기 자리의 빈 상자 (11/24 확정)
        [반환] OK / 103 EMPTY_GRASP (그곳에 집을 블록이 없음, 누워 있어 집지 못함)
        """
        try:
            if goal.source_type == Pick.Goal.SOURCE_BOX:
                self.change_world(OP_TAKE_BOX)
            elif goal.source_type == Pick.Goal.SOURCE_SLOT:
                self.change_world(OP_TAKE_FROM_SLOT, slot_id=goal.slot_id)
            elif goal.source_type == Pick.Goal.SOURCE_POSE:
                # top_pose 의 x, y 로 상자 위 어느 블록인지 찾는다 (fake_vision 이 낸 가짜 위치).
                position = goal.top_pose.position
                spot = box_block_spot_at(self.scenario.box_origin_xyz_m, position.x, position.y)
                if spot is None:
                    raise WorldError(f"({position.x:.3f}, {position.y:.3f})에 블록이 없다")
                self.change_world(OP_TAKE_FROM_BOX, spot=spot)
            else:
                self.change_world(OP_TAKE_FROM_HOLE, hole_index=int(goal.hole_index))
        except WorldError as exc:
            # 빈 자리·빈 구멍·빈 위치에서 집으면 손에 아무것도 없으므로 빈손으로 답한다.
            self.get_logger().warn(f"집을 블록이 없음 (103): {exc}")
            return ResultCode.EMPTY_GRASP
        return ResultCode.OK

    def _pick_injected(self, injection: Injection, goal: Any) -> tuple[int, bool]:
        """오류 주입이 걸린 Pick의 결과를 만든다.

        [호출] 그리퍼를 닫는 단계(close)가 끝났을 때
        [반환] (결과 코드, 그리퍼 간격을 UNKNOWN으로 답할지)
        """
        self.get_logger().warn(f"Pick: 오류 주입 {injection.case_id} ({injection.effect})")
        if injection.effect == EFFECT_ESTOP_HOLDING:
            # ESTOP_PICK_HELD: 블록을 잡은 뒤 화면 E-STOP. 블록을 손으로 옮기고 잠금만 켠다.
            # OK 를 돌려주므로 다음 단계 lift 의 피드백이 나간 뒤 첫 걸음에서 210으로 끝난다.
            # 그리퍼는 열지 않는다 (D07 6.3)
            code = self._take_block(goal)
            if code != ResultCode.OK:
                return code, False
            with self._state_lock:
                self._soft_estop = True
            return ResultCode.OK, False
        if injection.effect == EFFECT_GRIP_ABNORMAL:
            # P6: 블록은 손에 있지만 폭이 이상하다. C가 자리로 되돌려 놓는다.
            self._take_block(goal)
            self._grip_abnormal = True
        elif injection.effect == EFFECT_PICK_NO_TAKE_UNVERIFIED:
            # T1 (가정): 블록은 자리에 그대로, 간격은 믿을 수 없음. C가 재관찰로 105를 만든다.
            return ResultCode.OK, True
        elif injection.effect == EFFECT_SLOT_LOSE_EXTRA:
            # T2 (가정): 집은 뒤 자리에서 블록이 하나 더 사라져 높이가 두 개만큼 줄어든다.
            code = self._take_block(goal)
            if code == ResultCode.OK and goal.source_type == Pick.Goal.SOURCE_SLOT:
                self._safe_change(OP_SLOT_LOSE_ONE, slot_id=goal.slot_id)
            return code, False
        else:
            # P5(빈손: 세계는 그대로), P7(보호 정지: fault 켬)
            self._apply_flag_effect(injection)
        return injection.code, False

    # ---------------- Place ----------------

    def _execute_place(self, goal_handle: Any) -> Place.Result:
        """놓기(끼우기, NG 트레이, 자리로 되돌리기)를 흉내 내고 세계에 반영한다.

        [호출] /motion/place Goal을 수락한 뒤 한 번
        [반환] code: OK / 203 (구멍 위에서 빈손) / 207 / 208 / 209 / 210, 주입 때는 그 코드
               grip_above_target: 내려가기 전 간격 (검사 지점 ③, D06 4.2)
        """
        goal = goal_handle.request
        result = Place.Result()
        try:
            code = self._precheck()
            # 상자를 지그에 놓기(TARGET_JIG)는 블록 놓기와 따로 센다
            is_box = goal.target_type == Place.Goal.TARGET_JIG
            target = TARGET_BOX_PLACE if is_box else TARGET_PLACE
            injection = self.injector.check(target) if code == ResultCode.OK else None
            #: 내려가기 전 간격 (검사 지점 ③). 거기까지 가지 못하고 끝나면 끝날 때의 간격을 쓴다
            grip_above: list[GripState | None] = [None]
            #: 블록을 놓은 뒤에 잠그는 주입인가 (ESTOP_PLACE_DONE). 놓기 전 단계는 평소대로 한다
            released_estop = injection is not None and injection.effect == EFFECT_ESTOP_RELEASED

            def after_stage(stage: str) -> int:
                """목표 위에서 간격을 보고(above_target), 그리퍼를 연 뒤(release) 블록을 놓는다."""
                if stage == PLACE_CHECK_STAGE:
                    if injection is not None and not released_estop:
                        self.get_logger().warn(f"Place: 오류 주입 {injection.case_id}")
                        if injection.effect == EFFECT_DROP_HELD:
                            # T5: 구멍 위에 왔을 때 이미 블록을 놓친 상태
                            self._safe_change(OP_DROP_HELD)
                        else:
                            # I2: 내려가다 보호 정지. 블록은 손에 그대로 있다.
                            self._apply_flag_effect(injection)
                        grip_above[0] = self._grip_msg()
                        return injection.code
                    grip_above[0] = self._grip_msg()
                    # 손에 아무것도 없으면 내려가지 않고 203으로 끝낸다 (T5, D09 5.4)
                    return self._check_held(goal)
                if stage == PLACE_RELEASE_STAGE:
                    code = self._put_block(goal)
                    if released_estop and code == ResultCode.OK:
                        # ESTOP_PLACE_DONE: 블록을 놓은 뒤 화면 E-STOP. 잠금만 켜고 OK 를
                        # 돌려주므로, 다음 단계 retreat 의 피드백이 나간 뒤 210으로 끝난다
                        self.get_logger().warn(f"Place: 오류 주입 {injection.case_id}")
                        with self._state_lock:
                            self._soft_estop = True
                    return code
                return ResultCode.OK

            if code == ResultCode.OK:
                code = self._simulate(
                    goal_handle, PLACE_STAGES, self._timing("place_s"), Place.Feedback, after_stage
                )
            result.grip_above_target = grip_above[0] or self._grip_msg()
            result.code = code
            self._finish(goal_handle, code, f"Place(target_type={goal.target_type})")
            return result
        finally:
            self._release_busy()

    def _check_held(self, goal: Any) -> int:
        """목표 위에서, 놓을 것(블록이나 상자)이 손에 있는지 본다.

        [호출] Place 의 above_target 단계가 끝났을 때 (내려가기 전)
        [반환] 있으면 OK. 없으면 203 DROPPED_UNKNOWN — 내려가지 않고 끝낸다 (T5, D09 5.4)
        """
        with self.world_lock:
            held = self.world.held_item
            has_box = self.world.box_at == BOX_AT_HAND
        if goal.target_type == Place.Goal.TARGET_JIG:
            # 꺼낸 상자를 지그에 놓는 중이다 (11/24 확정). 상자가 손에 없으면 203이다
            return ResultCode.OK if has_box else ResultCode.DROPPED_UNKNOWN
        return ResultCode.OK if held else ResultCode.DROPPED_UNKNOWN

    def _put_block(self, goal: Any) -> int:
        """든 블록이나 상자를 목표에 놓아 세계에 반영한다.

        [호출] Place 의 release 단계가 끝났을 때 (그리퍼를 연 뒤)
        [반환] 결과 코드. 내려가는 동안 손에서 사라졌으면 203
        """
        if self._check_held(goal) != ResultCode.OK:
            return ResultCode.DROPPED_UNKNOWN
        if goal.target_type == Place.Goal.TARGET_JIG:
            self.change_world(OP_PUT_BOX_IN_JIG)
            return ResultCode.OK
        try:
            if goal.target_type == Place.Goal.TARGET_HOLE:
                self.change_world(OP_PUT_IN_HOLE, hole_index=int(goal.hole_index), seated=True)
            elif goal.target_type == Place.Goal.TARGET_NG_TRAY:
                self.change_world(OP_PUT_IN_NG_TRAY)
            elif goal.target_type == Place.Goal.TARGET_SHELF_SLOT:
                self.change_world(OP_PUT_BACK_IN_SLOT, slot_id=goal.slot_id)
            else:
                self.get_logger().error(f"모르는 target_type: {goal.target_type} (208)")
                return ResultCode.MOTION_FAILED
        except WorldError as exc:
            # 없는 구멍·자리, 이미 찬 구멍. 진짜 로봇이라면 도달 불가에 가깝다.
            self.get_logger().error(f"놓을 수 없음 (208): {exc}")
            return ResultCode.MOTION_FAILED
        self._grip_abnormal = False
        return ResultCode.OK

    # ---------------- 서비스 ----------------

    def _on_check_reach(
        self, request: CheckReach.Request, response: CheckReach.Response
    ) -> CheckReach.Response:
        """모든 목표를 도달 가능으로 답한다.

        [호출] C가 04 순서 계획에서 한 번 (D10 4.2)
        """
        # TODO(C): 도달 불가(208 정지) 흉내는 시나리오에 목표 번호를 두고 여기서 false로 답한다.
        count = len(request.targets)
        response.code = ResultCode.OK
        response.reachable = [True] * count
        response.reasons = [""] * count
        return response

    def _on_get_grip_state(
        self, request: GetGripState.Request, response: GetGripState.Response
    ) -> GetGripState.Response:
        """현재 그리퍼 간격을 답한다.

        [호출] C가 00 자가 점검, 이송 중간(transit_check), 버튼 처리 전에 (D10 3.3, 6.3)
        [주의] 오류 주입 T3은 블록을 들고 있을 때의 호출만 센다.
               00 자가 점검의 호출(빈손)에서 주입되지 않게 하기 위해서다.
        """
        with self.world_lock:
            holding = bool(self.world.held_item)
        if holding:
            injection = self.injector.check(TARGET_GET_GRIP_STATE)
            if injection is not None and injection.effect == EFFECT_DROP_HELD:
                self.get_logger().warn(f"GetGripState: 오류 주입 {injection.case_id} (낙하)")
                self._safe_change(OP_DROP_HELD)
        response.code = ResultCode.OK
        response.grip = self._grip_msg()
        return response

    def _on_emergency_stop(
        self, request: Trigger.Request, response: Trigger.Response
    ) -> Trigger.Response:
        """화면 E-STOP. 진행 중 액션을 210으로 끝내게 하고 잠근다. 그리퍼는 열지 않는다.

        [호출] D(대시보드)가 직접 부른다. C를 거치지 않는 유일한 호출 (D07 6.3, 11/19 확정)
        """
        with self._state_lock:
            already = self._soft_estop
            self._soft_estop = True
        if not already:
            self.get_logger().info("화면 E-STOP: 잠금 (soft_estop = true)")
        response.success = True
        response.message = "이미 잠겨 있음" if already else "정지 명령을 보냄 (가짜)"
        return response

    def _on_reset_stop(
        self, request: Trigger.Request, response: Trigger.Response
    ) -> Trigger.Response:
        """E-STOP 잠금 해제. 로봇 오류가 남아 있으면 풀지 않는다.

        [호출] C만 부른다. RESET 버튼을 받았을 때 (D07 6.3)
        """
        with self._state_lock:
            if self._fault:
                response.success = False
                response.message = "로봇 오류가 남아 있어 잠금을 풀 수 없음"
                return response
            self._soft_estop = False
        self.get_logger().info("정지 해제: 잠금 풀림 (soft_estop = false)")
        response.success = True
        response.message = "잠금 해제"
        return response

    def _on_clear_fault(
        self, request: Trigger.Request, response: Trigger.Response
    ) -> Trigger.Response:
        """가짜 전용 (제안): 로봇 오류를 끈다. 실물의 티칭 펜던트 오류 해제를 흉내 낸다.

        [호출] 시험하는 사람이 터미널에서 직접
        """
        with self._state_lock:
            self._fault = False
        self.get_logger().info("로봇 오류 해제 (fault = false)")
        response.success = True
        response.message = "fault 해제"
        return response

    # ---------------- 상태 발행 ----------------

    def _publish_status(self) -> None:
        """/robot/status와 /joint_states를 발행한다.

        [호출] 타이머, 0.1초마다 (10 Hz)
        """
        now = self.get_clock().now().to_msg()
        with self._state_lock:
            busy, soft_estop, fault = self._busy, self._soft_estop, self._fault

        status = RobotStatus()
        status.header.stamp = now
        status.connected = True
        status.estop = False  # TODO(C): 물리 비상정지 흉내가 필요하면 시나리오로 켠다.
        status.soft_estop = soft_estop
        status.fault = fault
        status.main_error = 1 if fault else 0  # 가짜 오류 코드
        status.sub_error = 0
        status.motion_done = not busy
        status.grip = self._grip_msg()
        self._status_pub.publish(status)

        joints = JointState()
        joints.header.stamp = now
        joints.name = list(self.cfg.joint_names)
        pose = self.cfg.poses_rad.get(self._pose_name)
        if pose is None or len(pose) != len(joints.name):
            # 티칭 전(null)이거나 모르는 자세는 관절 각 0으로 낸다.
            pose = (0.0,) * len(joints.name)
        joints.position = [float(v) for v in pose]
        self._joint_pub.publish(joints)

    # ---------------- 내부 도우미 ----------------

    def _precheck(self) -> int:
        """액션을 시작하기 전에 로봇 오류를 본다. [반환] OK 또는 207 (D09 8.4)"""
        with self._state_lock:
            return ResultCode.ROBOT_FAULT if self._fault else ResultCode.OK

    def _simulate(
        self,
        goal_handle: Any,
        stages: tuple[str, ...],
        total_s: float,
        feedback_type: Any,
        after_stage: Callable[[str], int] | None = None,
        with_progress: bool = False,
    ) -> int:
        """단계마다 피드백을 내고 정해진 시간만큼 기다린다.

        [인자] stages: 피드백 stage 이름들, total_s: 전체 시간 (초),
               feedback_type: 액션의 Feedback 클래스,
               after_stage: 단계 하나가 끝날 때마다 부르는 함수 (단계 이름 → 결과 코드).
                            그 단계에서 생기는 세계 변화를 여기서 한다. OK 가 아닌 코드를
                            돌려주면 남은 단계를 하지 않고 그 코드로 끝낸다
               with_progress: progress 필드를 채울지
        [반환] OK, 취소되면 209 CANCELED, 화면 E-STOP이면 210 SOFT_ESTOP,
               after_stage 가 실패를 돌려주면 그 코드
        [주의] 멈춤(취소, 화면 E-STOP)은 걸음마다 본다. 멈추면 그때까지 끝난 단계의 세계
               변화는 그대로 남는다. 예: Pick 의 lift 중에 멈추면 블록은 손에 있다.
        """
        steps_per_stage = max(1, round(total_s / len(stages) / STEP_S))
        total_steps = steps_per_stage * len(stages)
        done = 0
        for stage in stages:
            feedback = feedback_type()
            feedback.stage = stage
            if with_progress:
                feedback.progress = float(done) / float(total_steps)
            goal_handle.publish_feedback(feedback)
            for _ in range(steps_per_stage):
                with self._state_lock:
                    soft_estop = self._soft_estop
                if soft_estop:
                    return ResultCode.SOFT_ESTOP
                if goal_handle.is_cancel_requested:
                    return ResultCode.CANCELED
                time.sleep(STEP_S)
                done += 1
            if after_stage is not None:
                code = after_stage(stage)
                if code != ResultCode.OK:
                    return code
        return ResultCode.OK

    def _finish(self, goal_handle: Any, code: int, what: str) -> None:
        """결과 코드에 맞게 액션 상태를 끝낸다. 결과 메시지는 호출한 쪽이 돌려준다."""
        if code == ResultCode.OK:
            goal_handle.succeed()
            self.get_logger().info(f"{what} 완료")
        elif code == ResultCode.CANCELED and goal_handle.is_cancel_requested:
            goal_handle.canceled()
            self.get_logger().info(f"{what} 취소됨 (209)")
        else:
            goal_handle.abort()
            self.get_logger().warn(f"{what} 실패 ({code})")

    def _release_busy(self) -> None:
        """액션이 끝났음을 표시해 다음 Goal을 받을 수 있게 한다."""
        with self._state_lock:
            self._busy = False

    def _apply_flag_effect(self, injection: Injection) -> None:
        """주입 효과 가운데 로봇 깃발을 바꾸는 것(fault, soft_estop)을 적용한다."""
        with self._state_lock:
            if injection.effect == EFFECT_FAULT:
                self._fault = True
            elif injection.effect == EFFECT_SOFT_ESTOP:
                self._soft_estop = True

    def _safe_change(self, op: str, **kwargs: Any) -> None:
        """세계를 바꾸되, 할 수 없는 동작이면 로그만 남긴다 (오류 주입용)."""
        # **kwargs: 이름 붙은 인자를 몇 개든 받아 그대로 넘기는 문법
        try:
            self.change_world(op, **kwargs)
        except WorldError as exc:
            self.get_logger().warn(f"세계 변경 실패 ({op}): {exc}")

    def _timing(self, key: str) -> float:
        """시나리오의 가짜 동작 시간 (초)을 읽는다."""
        return float(self.scenario.timing_s.get(key, 0.0))

    def _grip_msg(self, force_unverified: bool = False) -> GripState:
        """지금 그리퍼 상태를 GripState로 만든다.

        [인자] force_unverified: True면 이번 한 번만 UNKNOWN으로 답한다 (T1 주입)
        """
        grip = GripState()
        if force_unverified or not self.scenario.gripper_verified:
            # 확인 시험 V3 통과 전: 간격을 믿을 수 없음. C는 재관찰로 판단한다 (D07 5.1).
            grip.state = GripState.UNKNOWN
            grip.verified = False
            return grip
        with self.world_lock:
            # 블록이나 상자를 들고 있으면 HOLDING 이다
            holding = bool(self.world.held_item) or self.world.box_at == BOX_AT_HAND
        grip.verified = True
        if holding and self._grip_abnormal:
            grip.state = GripState.ABNORMAL
            grip.width_mm = ABNORMAL_WIDTH_MM
        elif holding:
            grip.state = GripState.HOLDING
            grip.width_mm = HOLDING_WIDTH_MM
        else:
            grip.state = GripState.EMPTY
            grip.width_mm = 0.0
        return grip


def main(args: list[str] | None = None) -> None:
    """노드를 만들고 종료할 때까지 돈다. [호출] ros2 run / launch

    [주의] 액션 실행 중에도 E-STOP 서비스와 상태 발행이 돌아야 해서
           여러 스레드로 콜백을 돌리는 MultiThreadedExecutor를 쓴다.
    """
    rclpy.init(args=args)
    node = FakeMotion()
    executor = MultiThreadedExecutor()
    executor.add_node(node)
    try:
        executor.spin()
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
