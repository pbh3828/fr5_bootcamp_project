"""
==============================================================================
motions.py
GoPose, Pick, Place 의 단계 순서를 실행한다. 높이 계산, 도착 확인, 취소와 오류 뒤
처리도 여기 있다.

이 파일은 rclpy 를 import 하지 않는다. 로봇과 주고받는 일(명령 보내기, 상태 읽기,
시간, 피드백)은 RobotPort 라는 창구로만 한다. 실제 창구는 node.py 가 만들고,
시험에서는 가짜 창구를 넣어 단계 순서와 결과 코드를 확인한다.

[순서] GoPose : moving
                SAFE_LIFT = 지금 TCP에서 z만 안전 높이로 MoveL.
                그 외 = (낮으면 SAFE_LIFT) → JNTPoint → MoveJ
       Pick   : approach(그리퍼 열기, 안전 높이로 목표 위, 접근 높이까지)
                → descend(잡는 높이까지 느리게) → close(닫기, 간격 읽기)
                → lift(접근 높이, 안전 높이, 간격 다시 읽기)
       Place  : transit(안전 높이로 목표 위) → above_target(접근 높이, 간격 읽기)
                → descend(빠르게 slow_zone 위까지, 느리게 놓는 높이까지)
                → release(그리퍼 열기) → retreat(접근 높이, 안전 높이)
       이동 명령마다 도착을 확인한 뒤 다음 명령을 보낸다. 블렌딩은 쓰지 않는다 (D09 2.3).
[설정] cell.yaml robot(속도, 도착 기준, 정지 명령), heights / gripper.yaml
[근거] D09 3.4 (도착 확인), 5절 (5.1~5.5), 6.1 (그리퍼 동작), 8.3·8.4 (오류),
       D06 8절 3·6·9번, D07 7절 (stage, 결과 코드),
       결과 코드 103·104·202·203·206·207·208·209·210, 사례 P5·P6·P7·I2·T5·S1~S4,
       시험 RT-3 (도착 판정), RT-8~RT-10 (가짜 서버), RT-15~RT-17 (실물)
[설계서와의 차이]
    1) Pick 과 Place 도 시작할 때 TCP가 안전 높이보다 낮으면 먼저 수직으로 올린다.
       D09 5.2는 GoPose 에만 적었지만 D06 8절 9번(이송은 안전 높이 위에서만)을
       모든 액션에 지키려는 것이다 (제안).
    2) SAFE_LIFT 는 상태의 tool_num·work_num 이 cell.yaml 값과 다르면 움직이지 않고
       208로 끝낸다. 다른 tool 기준의 TCP 자세로 MoveL 을 보내면 수직이 아닌 이동이
       되기 때문이다 (제안. D09 4.2는 확인만 적음).
    3) 그리퍼 완료 신호가 0으로 내려가지 않아도 done_grace_s 뒤에는 끝난 것으로
       본다. 이미 그 위치에 있을 때 신호가 바뀌는지 모르기 때문이다 (제안, [실물 확인]).
    4) TARGET_SHELF_SLOT 의 놓는 높이는 D09 5.4 글자 그대로 'target_pose + 2 mm'다.
       C는 target_pose 에 집기 전 top_pose(블록이 원래 있던 윗면)를 넣는다.
       [!] target_pose 가 '블록을 뺀 뒤 더미 윗면'이면 든 블록이 더미에 부딪힌다.
           D09 5.4의 '더미 맨 위'가 어느 쪽인지 팀이 정해 D07에 적어야 한다.
==============================================================================
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# Protocol: '이 메서드들을 가진 객체면 된다'는 약속만 적는 클래스. 상속하지 않아도 된다.
from typing import Protocol, Sequence

from kitting_motion import pose_conv, robot_io
from kitting_motion.codes import (
    SAFE_LIFT,
    STAGE_ABOVE_TARGET,
    STAGE_APPROACH,
    STAGE_CLOSE,
    STAGE_DESCEND,
    STAGE_LIFT,
    STAGE_MOVING,
    STAGE_RELEASE,
    STAGE_RETREAT,
    STAGE_TRANSIT,
    GripStateValue,
    PickSource,
    PlaceTarget,
    ResultCode,
)
from kitting_motion.config import Heights, MotionConfig
from kitting_motion.gripper import GripReading, make_reading
from kitting_motion.state_bridge import Abort, RobotState, classify_abort, is_connected

#: 상태를 다시 확인하는 간격 (s). 실물 상태는 약 100 Hz, 가짜는 20 Hz 로 온다
POLL_S = 0.02
#: GoPose 의 progress 피드백을 내는 간격 (s)
FEEDBACK_PERIOD_S = 0.2

Vec3 = tuple[float, float, float]
Quat = tuple[float, float, float, float]


class MotionError(Exception):
    """액션을 결과 코드와 함께 끝내야 할 때 낸다. run_* 가 받아 코드로 바꾼다."""

    def __init__(self, code: int, text: str, controller_stopped: bool = False) -> None:
        """
        [인자] code: ResultCode. text: 로그에 남길 판별 근거
               controller_stopped: 컨트롤러가 이미 세웠으면 True (정지 명령을 안 보냄)
        """
        super().__init__(text)
        self.code = int(code)
        self.text = text
        self.controller_stopped = controller_stopped


class RobotPort(Protocol):
    """실행기가 로봇과 주고받는 창구. node.py 의 _ActionPort 가 실제 구현이다."""

    def send(self, cmd: str) -> robot_io.CmdResponse:
        """명령 문자열을 보낸다. [예외] robot_io.CommandTimeout (무응답)"""

    def snapshot(self) -> tuple[RobotState | None, float | None]:
        """(마지막 상태, 받은 뒤 지난 시간 s). 한 번도 못 받았으면 (None, None)"""

    def soft_estop(self) -> bool:
        """화면 E-STOP 으로 잠겼는가 (D09 8.5)"""

    def cancel_requested(self) -> bool:
        """C가 이 액션을 취소했는가 (D09 5.5)"""

    def now(self) -> float:
        """단조 증가 시각 (s)"""

    def sleep(self, seconds: float) -> None:
        """그만큼 기다린다"""

    def feedback(self, stage: str, progress: float) -> None:
        """액션 피드백을 낸다. progress 는 GoPose 만 쓴다 (0 ~ 1)"""

    def take_enable_request(self) -> bool:
        """RobotEnable·Mode 를 다시 보내야 하면 True 를 돌려주고 표시를 지운다 (D09 8.4의 5번)"""

    def report_grip(self, reading: GripReading) -> None:
        """읽은 간격을 /robot/status 의 grip 에 반영한다 (D09 8.1)"""

    def log(self, level: str, text: str) -> None:
        """로그를 남긴다. level: "info" | "warn" | "error" """


# ---------------- 도착 판정 (D09 3.4, RT-3) ----------------
class ArrivalChecker:
    """'robot_motion_done 이 연속 N번 1이고 목표와의 차이가 기준 안'을 판정한다."""

    def __init__(self, need: int) -> None:
        """[인자] need: 연속으로 1이어야 하는 횟수 (cell.yaml robot.arrive_consecutive, 3)"""
        self._need = max(1, int(need))
        #: 지금까지 연속으로 1이었던 횟수
        self._count = 0
        #: 마지막으로 센 상태의 순서 번호. 같은 메시지를 두 번 세지 않는다
        self._last_seq: int | None = None
        self._arrived = False

    def update(self, state: RobotState, within_tolerance: bool) -> bool:
        """새 상태 하나를 넣고 도착했는지 돌려준다.

        [인자] within_tolerance: 이 상태에서 목표와의 차이가 기준 안인가
        [반환] 연속 횟수와 오차 기준을 모두 채웠으면 True
        [주의] 같은 seq 를 다시 넣으면 세지 않고 앞의 답을 돌려준다.
               이동을 시작하기 전의 '끝남(1)' 신호는 오차 기준이 걸러 낸다.
        """
        if state.seq == self._last_seq:
            return self._arrived
        self._last_seq = state.seq
        self._count = self._count + 1 if state.motion_done else 0
        self._arrived = self._count >= self._need and within_tolerance
        return self._arrived


def joints_within(
    current_rad: Sequence[float], target_rad: Sequence[float], tol_rad: float
) -> bool:
    """관절 목표 도착 기준: 관절마다 오차가 tol_rad 이하 (제안 0.5°). 경계는 안으로 본다."""
    # zip(..., strict=True): 두 목록을 짝지어 돈다. 길이가 다르면 ValueError 를 낸다
    pairs = zip(current_rad, target_rad, strict=True)
    return all(abs(c - t) <= tol_rad + 1e-12 for c, t in pairs)


def pose_within(
    p_m: Sequence[float],
    q_xyzw: Sequence[float],
    target_p_m: Sequence[float],
    target_q_xyzw: Sequence[float],
    pos_tol_m: float,
    rot_tol_rad: float,
) -> bool:
    """직교 목표 도착 기준: 위치 pos_tol_m, 자세 rot_tol_rad 이하 (제안 1 mm, 1°)."""
    dist = math.dist(p_m, target_p_m)
    angle = pose_conv.quat_angle(q_xyzw, target_q_xyzw)
    return dist <= pos_tol_m + 1e-12 and angle <= rot_tol_rad + 1e-12


def joint_distance(a_rad: Sequence[float], b_rad: Sequence[float]) -> float:
    """두 관절 자세 사이의 거리 (rad). GoPose progress 에 쓴다 (D09 5.2의 3번)."""
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a_rad, b_rad, strict=True)))


def progress_ratio(total: float, remaining: float) -> float:
    """남은 거리로 진행률(0 ~ 1)을 만든다. 처음부터 목표에 있으면 1."""
    if total <= 1e-9:
        return 1.0
    return max(0.0, min(1.0, 1.0 - remaining / total))


# ---------------- 높이 계산 (D09 5.1, 5.3, 5.4) ----------------
@dataclass(frozen=True)
class PickHeights:
    """Pick 의 TCP 높이 (m, base_link z). tcp 는 두 손가락 끝 사이 중심이다 (D06 2.5)."""

    #: 이송 높이: 안전 높이와 접근 높이 가운데 높은 쪽
    transit_z: float
    #: 접근 높이: 윗면 + approach
    approach_z: float
    #: 잡는 높이: 윗면 − 잡는 깊이
    grasp_z: float


@dataclass(frozen=True)
class PlaceHeights:
    """Place 의 TCP 높이 (m, base_link z)."""

    transit_z: float
    #: 접근 높이: 목표 면 + approach. 여기서 간격을 읽는다 (검사 지점 ③)
    approach_z: float
    #: 이 높이부터 느리게 내려간다. 끼우기 단계가 없으면(NG 트레이) None
    slow_start_z: float | None
    #: 그리퍼를 여는 높이
    release_z: float


def pick_grip_depth(
    size_depth_m: float, source_type: int, protrusion_m: float | None, keep_above_plate_m: float
) -> float:
    """윗면에서 손가락 끝까지의 깊이를 정한다 (D09 5.3).

    [인자] size_depth_m: 크기별 깊이 (gripper.yaml grip_depth_mm. 12 또는 15 mm)
           source_type: PickSource
           protrusion_m: 끼운 블록이 윗판 위로 나온 높이 (boxes.yaml seated_top_mm, 10 mm)
           keep_above_plate_m: 손가락 끝을 윗판 위에 띄울 높이 (release_above_plate_mm, 3 mm)
    [반환] SOURCE_SLOT 은 size_depth_m 그대로.
           SOURCE_HOLE 은 min(size_depth_m, 나온 높이 − 3 mm), 곧 약 7 mm (V7)
    """
    if source_type != PickSource.HOLE or protrusion_m is None:
        return size_depth_m
    return max(0.0, min(size_depth_m, protrusion_m - keep_above_plate_m))


def pick_heights(top_z: float, grip_depth_m: float, heights: Heights) -> PickHeights:
    """Pick 의 세 높이를 계산한다.

    [인자] top_z: 블록 윗면 높이 (m, Pick.Goal.top_pose.position.z)
    [예외] 안전 높이를 모르면(None) ValueError. 부르기 전에 config.missing_for_pick 으로 본다
    """
    if heights.safe_height_m is None:
        raise ValueError("heights.safe_height_m 이 없습니다")
    approach_z = top_z + heights.approach_m
    return PickHeights(
        transit_z=max(heights.safe_height_m, approach_z),
        approach_z=approach_z,
        grasp_z=top_z - grip_depth_m,
    )


def place_heights(target_type: int, surface_z: float, heights: Heights) -> PlaceHeights:
    """Place 의 높이를 계산한다 (D09 5.4).

    [인자] target_type: PlaceTarget
           surface_z: 목표 면 높이 (m). TARGET_HOLE 은 구멍 윗면(상자 윗판),
                      TARGET_SHELF_SLOT 은 target_pose 의 z, TARGET_NG_TRAY 는 트레이 바닥
    [규칙] TARGET_HOLE       손가락 끝 = 윗판 + release_above_plate (3 mm, 드롭인 11/19 확정)
           TARGET_SHELF_SLOT 손가락 끝 = target_pose + release_above_slot (2 mm)
           TARGET_NG_TRAY    손가락 끝 = 바닥 + release_above_ng (30 mm), 끼우기 단계 없음
    [예외] 안전 높이를 모르거나 모르는 target_type 이면 ValueError
    """
    if heights.safe_height_m is None:
        raise ValueError("heights.safe_height_m 이 없습니다")
    if target_type == PlaceTarget.HOLE:
        release_z = surface_z + heights.release_above_plate_m
    elif target_type == PlaceTarget.SHELF_SLOT:
        release_z = surface_z + heights.release_above_slot_m
    elif target_type == PlaceTarget.NG_TRAY:
        release_z = surface_z + heights.release_above_ng_m
    else:
        raise ValueError(f"모르는 target_type: {target_type}")
    approach_z = max(surface_z + heights.approach_m, release_z)
    slow_start_z: float | None = None
    if target_type != PlaceTarget.NG_TRAY:
        slow_start_z = min(approach_z, release_z + heights.slow_zone_m)
    return PlaceHeights(
        transit_z=max(heights.safe_height_m, approach_z),
        approach_z=approach_z,
        slow_start_z=slow_start_z,
        release_z=release_z,
    )


def safe_lift_target_z(current_z: float, safe_z: float, tol_m: float) -> float | None:
    """SAFE_LIFT 의 목표 높이. 이미 안전 높이 이상이면 None (움직이지 않음, D09 5.2의 1번)."""
    return None if current_z >= safe_z - tol_m else safe_z


# ---------------- 계획 ----------------
@dataclass(frozen=True)
class PickPlan:
    """Pick 한 번에 필요한 값. node.py 가 Goal 과 잡는 방향 선택 결과로 만든다."""

    #: 블록 윗면 중심 (m, base_link)
    x: float
    y: float
    #: 고른 TCP yaw (rad). pose_conv.select_grasp_yaw 결과
    yaw_rad: float
    heights: PickHeights
    #: 잡았을 때 기대 간격 (m). Goal 의 expected_width_mm
    expected_width_m: float


@dataclass(frozen=True)
class PlacePlan:
    """Place 한 번에 필요한 값."""

    #: 놓을 곳 중심 (m, base_link)
    x: float
    y: float
    yaw_rad: float
    heights: PlaceHeights
    expected_width_m: float


def pick_result_code(reading: GripReading) -> int:
    """들어 올린 직후 간격으로 Pick 결과 코드를 정한다 (검사 지점 ①, D09 5.3).

    [반환] HOLDING → 0, EMPTY → 103 (P5), ABNORMAL → 104 (P6),
           UNKNOWN(verified=false) → 0 (판정하지 않음. C가 재관찰로 판단, D06 4.2)
    """
    if reading.state == GripStateValue.EMPTY:
        return ResultCode.EMPTY_GRASP
    if reading.state == GripStateValue.ABNORMAL:
        return ResultCode.GRASP_WIDTH_ABNORMAL
    return ResultCode.OK


def place_blocked_code(reading: GripReading) -> int:
    """구멍 위에서 읽은 간격으로 내려가도 되는지 정한다 (검사 지점 ③, D09 5.4).

    [반환] 간격이 닫혀 있으면(EMPTY) 203 DROPPED_UNKNOWN (T5), 아니면 0
    [주의] ABNORMAL 은 막지 않는다. D09 5.4는 '닫혀 있으면'만 적었다.
    """
    if reading.state == GripStateValue.EMPTY:
        return ResultCode.DROPPED_UNKNOWN
    return ResultCode.OK


# ---------------- 실행기 ----------------
class MotionExecutor:
    """액션 하나 동안 명령을 보내고 도착과 오류를 확인한다. 액션마다 새로 만든다."""

    def __init__(self, cfg: MotionConfig, port: RobotPort, timeout_s: float) -> None:
        """
        [인자] timeout_s: 이 액션의 시간 제한 (s). 넘으면 정지 명령을 보내고 208 (D09 3.4)
        """
        self._cfg = cfg
        self._port = port
        #: 이 시각을 넘으면 208
        self._deadline = port.now() + float(timeout_s)
        #: 이동 명령을 보냈고 아직 도착을 확인하지 못했나. 오류 때 정지 명령을 보낼지 정한다
        self._moving = False
        #: 마지막으로 보낸 명령 문자열 (오류 로그용, D09 8.4의 2번)
        self.last_cmd = ""

    # ---------------- 감시 (D09 8.3) ----------------
    def check(self) -> RobotState:
        """오류 판별 표와 시간 제한을 확인한다. 계속해도 되면 지금 상태를 돌려준다.

        [호출] 명령을 보내기 전, 그리고 기다리는 동안 POLL_S 마다
        [예외] MotionError: 207·210·202·206·209 (표의 순서), 시간 제한을 넘으면 208
        """
        state, age_s = self._port.snapshot()
        robot = self._cfg.robot
        abort: Abort | None = classify_abort(
            state,
            is_connected(age_s, robot.state_timeout_s),
            self._port.soft_estop(),
            self._port.cancel_requested(),
            robot.protective_stop_codes,
        )
        if abort is not None:
            raise MotionError(abort.code, abort.text, abort.controller_stopped)
        if self._port.now() > self._deadline:
            raise MotionError(ResultCode.MOTION_FAILED, "액션 시간 제한 안에 끝나지 않음")
        assert state is not None  # classify_abort 가 None 을 206으로 걸렀다
        return state

    def command(self, cmd: str) -> robot_io.CmdResponse:
        """명령 하나를 보내고 성공 응답을 돌려준다.

        [예외] MotionError: 무응답 206 (S1), 명령 거부 208 (S3), 그 밖은 check() 와 같음
        """
        self.check()
        self.last_cmd = cmd
        try:
            response = self._port.send(cmd)
        except robot_io.CommandTimeout as exc:
            raise MotionError(ResultCode.NODE_TIMEOUT, f"Command Server 무응답: {exc}") from exc
        if not response.ok:
            raise MotionError(ResultCode.MOTION_FAILED, f"명령 거부: {cmd} → {response.raw!r}")
        return response

    def prepare(self) -> None:
        """첫 동작 명령 전에 RobotEnable(1), Mode(0), SetSpeed 를 보낸다.

        [주의] 노드가 켜질 때는 보내지 않는다. 첫 동작 직전과 오류 해제 뒤 첫 동작
               직전에만 보낸다 (D09 3.2 제안, 8.4의 5번).
        """
        if self._port.take_enable_request():
            self.command(robot_io.robot_enable_cmd(1))
            self.command(robot_io.mode_cmd(0))
            self.command(robot_io.set_speed_cmd(self._cfg.robot.speed_scale_percent))

    # ---------------- 현재 자세 ----------------
    def current_tcp(self) -> tuple[Vec3, Quat]:
        """지금 TCP 자세를 인터페이스 단위(m, 쿼터니언)로 돌려준다.

        [예외] MotionError 208: 상태의 tool·user 번호가 cell.yaml 과 다를 때.
               다른 tool 기준 값으로 직선 이동을 만들면 안 되기 때문이다 (머리말 2번).
        """
        state = self.check()
        robot = self._cfg.robot
        if state.tool_num != robot.tool_num or state.work_num != robot.user_num:
            raise MotionError(
                ResultCode.MOTION_FAILED,
                f"컨트롤러의 tool {state.tool_num}, user {state.work_num} 이 설정"
                f"(tool {robot.tool_num}, user {robot.user_num})과 달라 TCP 자세를 쓸 수 없음",
            )
        return pose_conv.cmd_to_pose(state.tcp_cmd)

    # ---------------- 이동 (D09 3.2, 3.4) ----------------
    def move_joints(self, target_rad: Sequence[float], stage: str) -> None:
        """관절 목표로 이동하고 도착을 확인한다: JNTPoint → MoveJ.

        [인자] target_rad: 관절값 6개 (rad). stage: 피드백에 낼 단계 이름
        [예외] MotionError (check(), command() 와 같음)
        """
        robot = self._cfg.robot
        start = self.check().joints_rad()
        total = joint_distance(start, target_rad)
        self.prepare()
        self.command(robot_io.jnt_point_cmd(pose_conv.joints_to_cmd(target_rad)))
        self.command(robot_io.movej_cmd(robot.v_movej, robot.tool_num, robot.user_num))
        self._moving = True
        checker = ArrivalChecker(robot.arrive_consecutive)
        last_feedback = -math.inf
        while True:
            state = self.check()
            current = state.joints_rad()
            if self._port.now() - last_feedback >= FEEDBACK_PERIOD_S:
                remaining = joint_distance(current, target_rad)
                self._port.feedback(stage, progress_ratio(total, remaining))
                last_feedback = self._port.now()
            if checker.update(state, joints_within(current, target_rad, robot.arrive_joint_rad)):
                break
            self._port.sleep(POLL_S)
        self._moving = False
        self._port.feedback(stage, 1.0)

    def move_line(self, p_m: Sequence[float], q_xyzw: Sequence[float], speed: int) -> None:
        """직교 목표로 직선 이동하고 도착을 확인한다: CARTPoint → MoveL.

        [인자] p_m: tcp 위치 (m, base_link). q_xyzw: tcp 방향. speed: MoveL 속도 (%)
        [주의] 목표는 tcp 기준이다. 컨트롤러 Tool 1이 같은 tcp 로 등록돼 있어야 한다
               (D09 4.3, D13 5.4).
        """
        robot = self._cfg.robot
        self.prepare()
        self.command(robot_io.cart_point_cmd(pose_conv.pose_to_cmd(p_m, q_xyzw)))
        self.command(robot_io.movel_cmd(speed, robot.tool_num, robot.user_num))
        self._moving = True
        checker = ArrivalChecker(robot.arrive_consecutive)
        while True:
            state = self.check()
            cur_p, cur_q = pose_conv.cmd_to_pose(state.tcp_cmd)
            ok = pose_within(cur_p, cur_q, p_m, q_xyzw, robot.arrive_pos_m, robot.arrive_rot_rad)
            if checker.update(state, ok):
                break
            self._port.sleep(POLL_S)
        self._moving = False

    def lift_to(self, z: float) -> bool:
        """지금 TCP에서 z만 바꿔 수직으로 올린다. 이미 그 높이 이상이면 움직이지 않는다.

        [반환] 움직였으면 True
        """
        p, q = self.current_tcp()
        target_z = safe_lift_target_z(p[2], z, self._cfg.robot.arrive_pos_m)
        if target_z is None:
            return False
        self.move_line((p[0], p[1], target_z), q, self._cfg.robot.v_movel_fast)
        return True

    # ---------------- 그리퍼 (D09 6.1) ----------------
    def gripper_to(self, percent: int) -> None:
        """그리퍼를 위치 % 로 보내고 완료를 기다린다: MoveGripper.

        [규칙] 완료 = grip_motion_done 이 0으로 내려갔다가 1이 될 때 (D09 6.1).
               0으로 내려가지 않아도 done_grace_s 동안 계속 1이면 끝난 것으로 본다.
        [예외] MotionError 206: motion_timeout_s(3 s) 안에 끝나지 않을 때 (S1).
               그리퍼 오류 값은 check() 가 206으로 잡는다.
        """
        grip = self._cfg.gripper
        self.prepare()
        self.command(robot_io.move_gripper_cmd(grip.index, percent))
        started = self._port.now()
        seen_busy = False
        while True:
            state = self.check()
            elapsed = self._port.now() - started
            if not state.grip_done:
                seen_busy = True
            elif seen_busy or elapsed >= grip.done_grace_s:
                return
            if elapsed > grip.motion_timeout_s:
                raise MotionError(
                    ResultCode.NODE_TIMEOUT,
                    f"그리퍼 동작이 {grip.motion_timeout_s:.1f} s 안에 끝나지 않음",
                )
            self._port.sleep(POLL_S)

    def read_grip(self, expected_width_m: float | None = None) -> GripReading:
        """그리퍼 간격을 읽어 GripReading 으로 돌려준다: GetGripperCurPosition.

        [예외] MotionError 206: 응답의 fault 가 0이 아니거나 형식이 다를 때
               (그리퍼 통신 오류, S1)
        """
        response = self.command(robot_io.get_gripper_position_cmd())
        try:
            fault, percent = robot_io.parse_gripper_position(response)
        except robot_io.ResponseError as exc:
            raise MotionError(ResultCode.NODE_TIMEOUT, str(exc)) from exc
        if fault != 0:
            raise MotionError(ResultCode.NODE_TIMEOUT, f"그리퍼 오류 값 {fault}")
        reading = make_reading(percent, self._cfg.gripper, expected_width_m)
        self._port.report_grip(reading)
        return reading

    # ---------------- 오류가 난 뒤 (D09 8.4, 5.5) ----------------
    def stop(self) -> bool:
        """정지 명령을 보내고 로봇이 멈춘 것을 확인한다.

        [반환] stop_confirm_timeout_s 안에 멈춘 것을 확인했으면 True
        [주의] 여기서는 check() 를 부르지 않는다. 이미 오류를 처리하는 중이기 때문이다.
        """
        robot = self._cfg.robot
        try:
            cmd = robot_io.stop_cmd(robot.stop_command or "")
            self.last_cmd = cmd
            response = self._port.send(cmd)
            if not response.ok:
                self._port.log("error", f"정지 명령 거부: {cmd} → {response.raw!r}")
        except (ValueError, robot_io.CommandTimeout) as exc:
            self._port.log("error", f"정지 명령을 보내지 못함: {exc}")
        started = self._port.now()
        checker = ArrivalChecker(robot.arrive_consecutive)
        while self._port.now() - started <= robot.stop_confirm_timeout_s:
            state, age_s = self._port.snapshot()
            connected = is_connected(age_s, robot.state_timeout_s)
            if state is not None and connected and checker.update(state, True):
                self._moving = False
                return True
            self._port.sleep(POLL_S)
        self._port.log("error", "정지 명령 뒤 로봇이 멈춘 것을 확인하지 못함")
        return False

    def after_error(self, err: MotionError) -> None:
        """오류 뒤 처리 (D09 8.4의 1·2번).

        [순서] 1) 로봇이 움직이는 중이면 정지 명령. 비상정지와 보호 정지는 컨트롤러가
                  이미 세웠으므로 보내지 않는다.
               2) 판별 근거(오류 내용, 마지막 관절값, 마지막 명령)를 로그에 남긴다.
        [주의] 오류 해제와 재시도는 하지 않는다. 그리퍼도 그대로 둔다 (D09 5.5, 8.4의 3번).
        """
        if self._moving and not err.controller_stopped:
            self.stop()
        state, _age = self._port.snapshot()
        joints = "모름" if state is None else ", ".join(f"{v:.2f}" for v in state.joints_deg)
        level = "info" if err.code == ResultCode.CANCELED else "error"
        self._port.log(
            level,
            f"액션 중단 ({err.code}): {err.text} / 마지막 관절값(도) [{joints}] / "
            f"마지막 명령 {self.last_cmd!r}",
        )


# ---------------- GoPose (D09 5.2) ----------------
def run_go_pose(ex: MotionExecutor, cfg: MotionConfig, port: RobotPort, pose_name: str) -> int:
    """GoPose 를 실행한다.

    [호출] node.py 의 /motion/go_pose 실행 콜백 (설정값 확인을 마친 뒤)
    [인자] pose_name: cell.yaml poses_deg 의 이름 또는 SAFE_LIFT
    [반환] 0 / 202 / 206 / 207 / 208 / 209 / 210
    [순서] 1) SAFE_LIFT: 지금 TCP에서 z만 안전 높이로 MoveL. 이미 높으면 움직이지 않는다.
              그리퍼는 그대로 둔다.
           2) 그 외: TCP가 안전 높이보다 낮으면 먼저 1)을 하고 JNTPoint·MoveJ 로 이동한다.
    """
    safe_z = cfg.heights.safe_height_m
    target = cfg.poses_rad.get(pose_name)
    if safe_z is None or (pose_name != SAFE_LIFT and target is None):
        return ResultCode.MOTION_FAILED  # 설정값 없음 (D09 9절). node.py 가 먼저 거른다
    try:
        port.feedback(STAGE_MOVING, 0.0)
        ex.lift_to(safe_z)
        if pose_name != SAFE_LIFT and target is not None:
            ex.move_joints(target, STAGE_MOVING)
        port.feedback(STAGE_MOVING, 1.0)
        return ResultCode.OK
    except MotionError as err:
        ex.after_error(err)
        return err.code


# ---------------- Pick (D09 5.3) ----------------
def run_pick(
    ex: MotionExecutor, cfg: MotionConfig, port: RobotPort, plan: PickPlan
) -> tuple[int, GripReading | None]:
    """Pick 을 실행한다.

    [호출] node.py 의 /motion/pick 실행 콜백 (설정값과 도달 확인을 마친 뒤)
    [반환] (결과 코드, 들어 올린 직후 간격). 간격을 읽기 전에 끝나면 None
           코드: 0 / 103 (P5) / 104 (P6) / 202 (P7) / 206 / 207 / 208 / 209 / 210
    """
    robot, grip, h = cfg.robot, cfg.gripper, plan.heights
    quat = pose_conv.top_down_quat(plan.yaw_rad)
    reading: GripReading | None = None
    try:
        # 1) approach: 그리퍼를 열고, 안전 높이로 목표 위까지 간 뒤 접근 높이로 내려간다
        port.feedback(STAGE_APPROACH, 0.0)
        ex.gripper_to(grip.open_percent)
        ex.lift_to(h.transit_z)
        ex.move_line((plan.x, plan.y, h.transit_z), quat, robot.v_movel_fast)
        ex.move_line((plan.x, plan.y, h.approach_z), quat, robot.v_movel_fast)
        # 2) descend: 윗면에서 grip_depth 아래까지 느리게
        port.feedback(STAGE_DESCEND, 0.0)
        ex.move_line((plan.x, plan.y, h.grasp_z), quat, robot.v_movel_slow)
        # 3) close: 닫고 간격을 읽는다. 닫기는 힘 제한으로 블록 폭에서 멈춘다 (D09 6.1)
        port.feedback(STAGE_CLOSE, 0.0)
        ex.gripper_to(grip.close_percent)
        reading = ex.read_grip(plan.expected_width_m)
        # 4) lift: 접근 높이를 거쳐 안전 높이까지 수직으로 올리고 간격을 다시 읽는다
        port.feedback(STAGE_LIFT, 0.0)
        ex.move_line((plan.x, plan.y, h.approach_z), quat, robot.v_movel_fast)
        ex.move_line((plan.x, plan.y, h.transit_z), quat, robot.v_movel_fast)
        reading = ex.read_grip(plan.expected_width_m)  # 검사 지점 ① 집은 직후 위
        return pick_result_code(reading), reading
    except MotionError as err:
        ex.after_error(err)
        return err.code, reading


# ---------------- Place (D09 5.4) ----------------
def run_place(
    ex: MotionExecutor, cfg: MotionConfig, port: RobotPort, plan: PlacePlan
) -> tuple[int, GripReading | None]:
    """Place 를 실행한다.

    [호출] node.py 의 /motion/place 실행 콜백 (설정값과 도달 확인을 마친 뒤)
    [반환] (결과 코드, '구멍 위'에서 읽은 간격). 간격을 읽기 전에 끝나면 None
           코드: 0 / 202 (I2) / 203 (T5) / 206 / 207 / 208 / 209 / 210
    [주의] 힘 센서가 없으므로 누르지 않는다. 덜 끼움은 C의 끼운 직후 확인이 잡는다.
    """
    robot, grip, h = cfg.robot, cfg.gripper, plan.heights
    quat = pose_conv.top_down_quat(plan.yaw_rad)
    reading: GripReading | None = None
    try:
        # 1) transit: 안전 높이를 유지하며 목표 위로
        port.feedback(STAGE_TRANSIT, 0.0)
        ex.lift_to(h.transit_z)
        ex.move_line((plan.x, plan.y, h.transit_z), quat, robot.v_movel_fast)
        # 2) above_target: 접근 높이에서 멈추고 간격을 읽는다 (검사 지점 ③ 구멍 위)
        port.feedback(STAGE_ABOVE_TARGET, 0.0)
        ex.move_line((plan.x, plan.y, h.approach_z), quat, robot.v_movel_fast)
        reading = ex.read_grip(plan.expected_width_m)
        blocked = place_blocked_code(reading)
        if blocked != ResultCode.OK:
            raise MotionError(blocked, "구멍 위에서 간격이 닫혀 있음. 내려가지 않음 (T5)")
        # 3) descend: slow_zone 위까지 빠르게, 그 뒤 놓는 높이까지 느리게
        port.feedback(STAGE_DESCEND, 0.0)
        if h.slow_start_z is None:
            ex.move_line((plan.x, plan.y, h.release_z), quat, robot.v_movel_fast)
        else:
            if h.slow_start_z < h.approach_z:
                ex.move_line((plan.x, plan.y, h.slow_start_z), quat, robot.v_movel_fast)
            ex.move_line((plan.x, plan.y, h.release_z), quat, robot.v_movel_slow)
        # 4) release: 그리퍼를 연다. 블록이 구멍 안으로 떨어져 자리 잡는다 (드롭인)
        port.feedback(STAGE_RELEASE, 0.0)
        ex.gripper_to(grip.open_percent)
        # 5) retreat: 접근 높이를 거쳐 안전 높이까지 수직으로
        port.feedback(STAGE_RETREAT, 0.0)
        ex.move_line((plan.x, plan.y, h.approach_z), quat, robot.v_movel_fast)
        ex.move_line((plan.x, plan.y, h.transit_z), quat, robot.v_movel_fast)
        return ResultCode.OK, reading
    except MotionError as err:
        ex.after_error(err)
        return err.code, reading
