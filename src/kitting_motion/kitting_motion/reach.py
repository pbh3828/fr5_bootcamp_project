"""
==============================================================================
reach.py
로봇을 움직이기 전에 목표에 닿을 수 있는지, 장면과 부딪히지 않는지 MoveIt 2로 확인한다.
MoveIt 은 IK 와 충돌 검사에만 쓰고, 경로 계획과 실행은 하지 않는다 (D06 8절 8번).

위쪽(순수 Python)은 확인 순서와 사유 판단이고, 아래쪽 MoveItPort 만 ROS 를 쓴다.
MoveItPort 는 moveit_msgs 를 만들 때 import 하므로, 이 파일은 ROS 없이도 import 된다.

[연결] 사용 (MoveItPort. 상대: move_group, ros2_control 하드웨어 플러그인 없이 띄움)
  srv /compute_ik              moveit_msgs/srv/GetPositionIK
  srv /check_state_validity    moveit_msgs/srv/GetStateValidity
  발행 /planning_scene         moveit_msgs/msg/PlanningScene (is_diff), 시작할 때 한 번
[순서] 목표 하나, 후보 하나마다 (D09 7.3). 처음 실패한 곳에서 멈춘다.
       1) TCP 목표 자세와 그 위 접근 자세를 만든다 (부르는 쪽이 높이를 넘긴다)
       2) 접근 자세의 IK. seed 는 현재 관절값, 충돌 회피 켬
       3) 접근 → 목표 직선을 양 끝 포함 5점으로 나눠 앞 점의 해를 seed 로 IK.
          이웃 점 사이 관절 변화가 10° 이하인지 본다 (MoveL 중 자세 뒤집힘을 거른다)
       4) 해마다 관절 한계 여유 5° 와 충돌 여부
       5) 목표 자세 해의 J6가 기준 각도 ±90° 안인지
[설정] cell.yaml moveit(group_name, ik_timeout_s, line_points, line_jump_max_deg,
       j6_range_deg), robot(joint_limits_deg, joint_limit_margin_deg, j6_ref_deg),
       tcp(parent_link, xyz_mm, rpy_deg, camera_axis), heights, collision_objects
[근거] D09 7절 (7.1~7.4), 4.4, 8.4의 6번, FR-306, 결과 코드 208, 시험 RT-11
[설계서와의 차이]
    1) 목표에서 slow_zone 안쪽의 점은 충돌 검사를 건너뛴다. D09 7.4는 '손가락 링크와
       해당 물체의 접촉만 허용(ACM)'이지만 손가락 링크 이름이 미정이라(11절 4번)
       그 구간 전체를 건너뛰는 것으로 대신했다.
       TODO(B): [실물 확인] 링크 이름이 정해지면 ACM 으로 바꾼다.
    2) 접근 자세의 IK 가 실패하면 충돌 회피를 끄고 한 번 더 구해 IK_FAIL 과
       COLLISION 을 가른다. 그래서 실패한 후보는 IK 를 한 번 더 부른다.
    3) 계획 장면은 /planning_scene 토픽으로 넣는다. D09 7.1은 서비스 두 가지만 적었고
       장면을 넣는 방법은 적지 않았다.
    4) cell.yaml robot.joint_limits_deg 가 null 이면 관절 한계 여유 확인을 건너뛴다.
       D09는 한계 값을 어디서 읽는지 적지 않았다 (cell.yaml 에 더한 키, 제안).
    5) 사유 NO_CONFIG 를 더했다. 확인에 필요한 설정값이 null 일 때 쓴다 (D09 9절 규칙).
==============================================================================
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Protocol, Sequence

from kitting_motion import pose_conv, robot_io
from kitting_motion.codes import (
    REASON_COLLISION,
    REASON_IK_FAIL,
    REASON_J6_RANGE,
    REASON_JOINT_LIMIT,
    REASON_LINE_JUMP,
    REASON_OK,
)
from kitting_motion.config import MotionConfig

Vec3 = tuple[float, float, float]
Quat = tuple[float, float, float, float]

#: J6의 관절 번호 (0부터)
J6_INDEX = 5
#: 계획 장면에서 attach 에 적는 특수 값. tcp.parent_link 로 바뀐다 (D09 9.1)
ATTACH_TCP_PARENT = "tcp.parent_link"
#: MoveItErrorCodes.SUCCESS
_MOVEIT_SUCCESS = 1


class MoveItUnavailable(Exception):
    """move_group 이 응답하지 않는다. CheckReach 는 NO_MOVEIT 으로 답한다 (D09 8.4의 6번)."""


class IkSolver(Protocol):
    """IK 와 충돌 검사 창구. 실제 구현은 MoveItPort, 시험에서는 가짜를 넣는다."""

    def ik(
        self, p_m: Vec3, q_xyzw: Quat, seed_rad: Sequence[float], avoid_collisions: bool
    ) -> tuple[float, ...] | None:
        """tcp 자세의 IK 해 (rad 6개). 해가 없으면 None. [예외] MoveItUnavailable"""

    def valid(self, joints_rad: Sequence[float]) -> bool:
        """그 관절 자세가 계획 장면과 부딪히지 않는가. [예외] MoveItUnavailable"""


# ---------------- 확인 기준 ----------------
@dataclass(frozen=True)
class ReachParams:
    """확인에 쓰는 기준 값 (모두 제안, D09 7.3)."""

    #: 직선을 나누는 점의 수, 양 끝 포함 (5)
    line_points: int
    #: 이웃 점 사이 관절 변화 한계 (rad) (10°)
    line_jump_max_rad: float
    #: 관절 한계 (rad) 6쌍. 모르면 None (여유 확인을 건너뜀)
    joint_limits_rad: Sequence[tuple[float, float]] | None
    #: 한계에서 이만큼 안쪽이면 JOINT_LIMIT (rad) (5°)
    joint_limit_margin_rad: float
    #: J6 기준 각도 (rad). 모르면 None (J6 확인을 건너뜀)
    j6_ref_rad: float | None
    #: J6 허용 범위 (rad) (90°)
    j6_range_rad: float
    #: 목표에서 이 거리 안쪽의 점은 충돌 검사를 건너뛴다 (m) (slow_zone 15 mm, D09 7.4)
    contact_zone_m: float


def params_from_config(cfg: MotionConfig) -> ReachParams:
    """cell.yaml 값으로 ReachParams 를 만든다."""
    return ReachParams(
        line_points=cfg.moveit.line_points,
        line_jump_max_rad=cfg.moveit.line_jump_max_rad,
        joint_limits_rad=cfg.robot.joint_limits_rad,
        joint_limit_margin_rad=cfg.robot.joint_limit_margin_rad,
        j6_ref_rad=cfg.robot.j6_ref_rad,
        j6_range_rad=cfg.moveit.j6_range_rad,
        contact_zone_m=cfg.heights.slow_zone_m,
    )


@dataclass(frozen=True)
class CandidateResult:
    """후보 하나의 확인 결과."""

    #: 통과하면 "", 실패하면 사유 문자열 (codes.REASON_*)
    reason: str
    #: 목표 자세 해의 J6 (rad). 거기까지 구하지 못했으면 None
    j6_rad: float | None


@dataclass(frozen=True)
class TargetResult:
    """목표 하나의 확인 결과 (후보 두 개를 본 뒤)."""

    #: 두 후보 가운데 하나라도 통과했나
    reachable: bool
    #: 통과하면 "". 둘 다 실패하면 우선 후보 쪽 사유 (D09 7.2)
    reason: str
    #: 고른 TCP yaw (rad). 통과하지 못하면 None
    yaw_rad: float | None
    #: 기록에 남길 설명 (우선 후보 대신 다른 후보를 썼을 때 등)
    note: str


# ---------------- 순수 계산 ----------------
def line_points(start: Vec3, end: Vec3, count: int) -> list[Vec3]:
    """두 점을 잇는 직선을 양 끝 포함 count 개의 점으로 나눈다 (D09 7.3의 3번)."""
    count = max(2, int(count))
    points: list[Vec3] = []
    for i in range(count):
        t = i / (count - 1)
        points.append(
            (
                start[0] + (end[0] - start[0]) * t,
                start[1] + (end[1] - start[1]) * t,
                start[2] + (end[2] - start[2]) * t,
            )
        )
    return points


def max_joint_jump(a_rad: Sequence[float], b_rad: Sequence[float]) -> float:
    """두 관절 자세 사이에서 가장 많이 바뀐 관절의 변화량 (rad)."""
    # zip(..., strict=True): 두 목록을 짝지어 돈다. 길이가 다르면 ValueError 를 낸다
    return max(abs(x - y) for x, y in zip(a_rad, b_rad, strict=True))


def joint_limits_ok(
    joints_rad: Sequence[float],
    limits_rad: Sequence[tuple[float, float]] | None,
    margin_rad: float,
) -> bool:
    """모든 관절이 한계에서 margin_rad 넘게 떨어져 있는가 (D09 7.2 JOINT_LIMIT).

    [주의] 한계 값을 모르면(None) 확인하지 않고 True 를 돌려준다 (머리말 4번).
    """
    if limits_rad is None:
        return True
    for value, (low, high) in zip(joints_rad, limits_rad, strict=True):
        if value < low + margin_rad or value > high - margin_rad:
            return False
    return True


def check_candidate(
    solver: IkSolver,
    approach_p: Vec3,
    target_p: Vec3,
    q_xyzw: Quat,
    seed_rad: Sequence[float],
    params: ReachParams,
) -> CandidateResult:
    """후보 하나를 D09 7.3의 순서로 확인한다. 처음 실패한 곳에서 멈춘다.

    [인자] approach_p, target_p: 접근 자세와 목표 자세의 tcp 위치 (m, base_link)
           q_xyzw: 두 자세의 방향 (같다. 수직 직선이므로)
           seed_rad: 현재 관절값 (rad)
    [반환] CandidateResult
    [예외] MoveItUnavailable: move_group 이 응답하지 않을 때
    """
    # 2) 접근 자세의 IK (충돌 회피 켬)
    first = solver.ik(approach_p, q_xyzw, seed_rad, True)
    if first is None:
        # 충돌 회피를 끄면 해가 있는가로 IK_FAIL 과 COLLISION 을 가른다 (머리말 2번)
        loose = solver.ik(approach_p, q_xyzw, seed_rad, False)
        return CandidateResult(REASON_IK_FAIL if loose is None else REASON_COLLISION, None)

    # 3) 직선 위의 점마다 앞 점의 해를 seed 로 IK, 이웃 점 사이 관절 변화 확인
    points = line_points(approach_p, target_p, params.line_points)
    solutions: list[tuple[float, ...]] = [first]
    for point in points[1:]:
        solution = solver.ik(point, q_xyzw, solutions[-1], False)
        if solution is None:
            return CandidateResult(REASON_IK_FAIL, None)
        if max_joint_jump(solutions[-1], solution) > params.line_jump_max_rad:
            return CandidateResult(REASON_LINE_JUMP, None)
        solutions.append(solution)

    # 4) 해마다 관절 한계 여유와 충돌 여부
    for index, (point, solution) in enumerate(zip(points, solutions, strict=True)):
        if not joint_limits_ok(solution, params.joint_limits_rad, params.joint_limit_margin_rad):
            return CandidateResult(REASON_JOINT_LIMIT, None)
        in_contact_zone = math.dist(point, target_p) <= params.contact_zone_m + 1e-9
        # 첫 점은 2)에서 충돌 회피를 켜고 구했으므로 다시 보지 않는다
        if index > 0 and not in_contact_zone and not solver.valid(solution):
            return CandidateResult(REASON_COLLISION, None)

    # 5) 목표 자세 해의 J6
    j6 = solutions[-1][J6_INDEX]
    if params.j6_ref_rad is not None and not pose_conv.j6_in_range(
        j6, params.j6_ref_rad, params.j6_range_rad
    ):
        return CandidateResult(REASON_J6_RANGE, j6)
    return CandidateResult(REASON_OK, j6)


def check_target(
    solver: IkSolver,
    x: float,
    y: float,
    approach_z: float,
    target_z: float,
    closing_yaw_rad: float,
    camera_side: str | None,
    camera_axis: str | None,
    seed_rad: Sequence[float],
    params: ReachParams,
) -> TargetResult:
    """목표 하나를 후보 두 개로 확인하고 쓸 후보를 고른다 (D09 4.4, 7.2).

    [호출] node.py 의 /motion/check_reach 콜백, Pick·Place 를 시작할 때
    [인자] x, y: 목표 위치 (m). approach_z, target_z: 접근 높이와 목표 높이 (m)
           closing_yaw_rad: 손가락이 닫히는 방향 (rad)
           camera_side: 자리의 camera_side. 상자 구멍과 NG 트레이는 None
    [반환] TargetResult
    [규칙] camera_side 가 있으면 우선 후보(카메라가 바깥)를 먼저 보고, 통과하면 그것을
           쓴다. 실패하면 다른 후보를 본다. camera_side 가 없으면 두 후보를 모두 보고
           J6가 기준 각도에 가까운 쪽을 쓴다. 둘 다 실패하면 우선 후보(없으면 후보 0)의
           사유를 돌려준다.
    [예외] MoveItUnavailable
    """
    yaws = pose_conv.yaw_candidates(closing_yaw_rad)
    preferred = pose_conv.preferred_candidate(yaws, camera_side, camera_axis)

    def run(index: int) -> CandidateResult:
        """후보 하나를 확인한다."""
        quat = pose_conv.top_down_quat(yaws[index])
        return check_candidate(solver, (x, y, approach_z), (x, y, target_z), quat, seed_rad, params)

    if preferred is not None:
        first = run(preferred)
        if first.reason == REASON_OK:
            return TargetResult(True, REASON_OK, yaws[preferred], "camera_side 우선 후보")
        other = 1 - preferred
        second = run(other)
        if second.reason == REASON_OK:
            note = f"우선 후보 실패({first.reason})로 다른 후보를 씀. 카메라가 안쪽을 향함"
            return TargetResult(True, REASON_OK, yaws[other], note)
        return TargetResult(False, first.reason, None, f"다른 후보도 실패({second.reason})")

    results = [run(0), run(1)]
    passed = [i for i in (0, 1) if results[i].reason == REASON_OK]
    if not passed:
        return TargetResult(False, results[0].reason, None, f"후보 1도 실패({results[1].reason})")
    if len(passed) == 2 and params.j6_ref_rad is not None:
        ref = params.j6_ref_rad
        # lambda: 이름 없는 한 줄 함수. 여기서는 J6가 기준 각도에서 떨어진 정도를 꺼낸다.
        passed.sort(key=lambda i: abs((results[i].j6_rad or 0.0) - ref))
    return TargetResult(True, REASON_OK, yaws[passed[0]], "J6 기준 각도에 가까운 후보")


# ---------------- 계획 장면 (D09 7.4) ----------------
@dataclass(frozen=True)
class SceneBox:
    """계획 장면에 넣을 상자 하나."""

    name: str
    #: 기준 좌표계. 고정 물체는 base_frame, 붙이는 물체는 그 링크 이름
    frame_id: str
    size_m: Vec3
    #: 상자 중심 (m)
    xyz_m: Vec3
    #: z축 회전 (rad)
    yaw_rad: float
    #: 링크에 붙이는 물체인가 (손목 카메라)
    attached: bool


def scene_boxes(cfg: MotionConfig) -> tuple[list[SceneBox], list[str]]:
    """cell.yaml collision_objects 에서 장면에 넣을 수 있는 상자만 고른다.

    [반환] (넣을 상자들, 값이 null 이라 넣지 못한 물체 이름들)
    [주의] 쌓인 블록 더미와 잡은 블록은 넣지 않는다 (D09 7.4). 더미는 camera_side
           규칙으로 피한다.
    """
    boxes: list[SceneBox] = []
    skipped: list[str] = []
    for obj in cfg.collision_objects:
        frame = cfg.moveit.base_frame
        attached = obj.attach is not None
        if attached:
            link = cfg.tcp.parent_link if obj.attach == ATTACH_TCP_PARENT else obj.attach
            if link is None:
                skipped.append(obj.name)
                continue
            frame = link
        if not obj.known:
            skipped.append(obj.name)
            continue
        size = (float(obj.size_m[0]), float(obj.size_m[1]), float(obj.size_m[2]))
        xyz = (float(obj.xyz_m[0]), float(obj.xyz_m[1]), float(obj.xyz_m[2]))
        boxes.append(SceneBox(obj.name, frame, size, xyz, obj.yaw_rad, attached))
    return boxes, skipped


# ---------------- MoveIt 연결 (ROS) ----------------
class MoveItPort:
    """move_group 의 IK·충돌 검사 서비스를 부르는 IkSolver 구현."""

    def __init__(self, node: Any, cfg: MotionConfig, callback_group: Any) -> None:
        """
        [인자] node: rclpy 노드. callback_group: 응답을 받을 콜백 묶음 (Reentrant)
        [예외] MoveItUnavailable: moveit_msgs 가 설치되지 않았을 때
        """
        try:
            from moveit_msgs.msg import PlanningScene
            from moveit_msgs.srv import GetPositionIK, GetStateValidity
        except ImportError as exc:
            raise MoveItUnavailable(
                "moveit_msgs 를 찾을 수 없음 (sudo apt install ros-humble-moveit-msgs)"
            ) from exc
        self._cfg = cfg
        self._node = node
        self._ik_type = GetPositionIK
        self._valid_type = GetStateValidity
        self._scene_type = PlanningScene
        self._ik_client = node.create_client(
            GetPositionIK, "/compute_ik", callback_group=callback_group
        )
        self._valid_client = node.create_client(
            GetStateValidity, "/check_state_validity", callback_group=callback_group
        )
        self._scene_pub = node.create_publisher(PlanningScene, "/planning_scene", 1)
        #: 손목 끝 링크에서 본 tcp 방향 (쿼터니언). tcp → 플랜지 변환에 쓴다
        self._tcp_quat = pose_conv.rpy_to_quat(cfg.tcp.rpy_rad)

    def ready(self) -> bool:
        """move_group 의 두 서비스가 떠 있는가."""
        return bool(self._ik_client.service_is_ready() and self._valid_client.service_is_ready())

    def _robot_state(self, joints_rad: Sequence[float]) -> Any:
        """관절값으로 moveit_msgs/RobotState 를 만든다."""
        from moveit_msgs.msg import RobotState

        state = RobotState()
        state.joint_state.name = list(self._cfg.robot.joint_names)
        state.joint_state.position = [float(v) for v in joints_rad]
        return state

    def ik(
        self, p_m: Vec3, q_xyzw: Quat, seed_rad: Sequence[float], avoid_collisions: bool
    ) -> tuple[float, ...] | None:
        """tcp 자세의 IK 를 /compute_ik 로 구한다 (D09 7.3의 2번).

        [주의] MoveIt 은 URDF 의 링크만 알기 때문에 tcp 목표를 손목 끝 링크 목표로
               바꿔서 부른다 (D06 2.5). tcp.parent_link, tcp.xyz_mm, moveit.group_name 이
               있어야 한다 (config.missing_for_reach 로 먼저 확인한다).
        [반환] cell.yaml joint_names 순서의 관절값 (rad). 해가 없으면 None
        [예외] MoveItUnavailable: 서비스가 없거나 제한 시간 안에 응답이 없을 때
        """
        from builtin_interfaces.msg import Duration

        cfg = self._cfg
        flange_p, flange_q = pose_conv.tcp_to_flange(p_m, q_xyzw, cfg.tcp.xyz_m, self._tcp_quat)
        request = self._ik_type.Request()
        ik = request.ik_request
        ik.group_name = str(cfg.moveit.group_name)
        ik.robot_state = self._robot_state(seed_rad)
        ik.avoid_collisions = bool(avoid_collisions)
        ik.ik_link_name = str(cfg.tcp.parent_link)
        ik.pose_stamped.header.frame_id = cfg.moveit.base_frame
        ik.pose_stamped.pose.position.x = flange_p[0]
        ik.pose_stamped.pose.position.y = flange_p[1]
        ik.pose_stamped.pose.position.z = flange_p[2]
        ik.pose_stamped.pose.orientation.x = flange_q[0]
        ik.pose_stamped.pose.orientation.y = flange_q[1]
        ik.pose_stamped.pose.orientation.z = flange_q[2]
        ik.pose_stamped.pose.orientation.w = flange_q[3]
        seconds = cfg.moveit.ik_timeout_s
        ik.timeout = Duration(sec=int(seconds), nanosec=int((seconds % 1.0) * 1e9))
        response = self._call(self._ik_client, request)
        if response.error_code.val != _MOVEIT_SUCCESS:
            return None
        names = list(response.solution.joint_state.name)
        positions = list(response.solution.joint_state.position)
        try:
            return tuple(float(positions[names.index(n)]) for n in cfg.robot.joint_names)
        except ValueError:
            self._node.get_logger().error(
                "IK 해에 cell.yaml joint_names 의 관절이 없음. URDF 관절 이름을 확인한다",
                once=True,
            )
            return None

    def valid(self, joints_rad: Sequence[float]) -> bool:
        """그 관절 자세가 계획 장면과 부딪히지 않는지 /check_state_validity 로 본다."""
        request = self._valid_type.Request()
        request.robot_state = self._robot_state(joints_rad)
        request.group_name = str(self._cfg.moveit.group_name)
        return bool(self._call(self._valid_client, request).valid)

    def _call(self, client: Any, request: Any) -> Any:
        """MoveIt 서비스를 부른다. [예외] 서비스가 없거나 응답이 없으면 MoveItUnavailable"""
        if not client.service_is_ready():
            raise MoveItUnavailable("move_group 서비스가 없음")
        timeout_s = self._cfg.moveit.service_timeout_s
        response = robot_io.call_with_timeout(client, request, timeout_s)
        if response is None:
            raise MoveItUnavailable(f"move_group 이 {timeout_s:.1f} s 안에 응답하지 않음")
        return response

    def publish_scene(self) -> list[str]:
        """cell.yaml collision_objects 로 계획 장면을 한 번 넣는다 (D09 7.1, 7.4).

        [호출] node.py 가 move_group 이 뜬 것을 처음 확인했을 때 한 번
        [반환] 값이 null 이라 넣지 못한 물체 이름들 (경고로 낸다)
        """
        from geometry_msgs.msg import Pose
        from moveit_msgs.msg import AttachedCollisionObject, CollisionObject
        from shape_msgs.msg import SolidPrimitive

        boxes, skipped = scene_boxes(self._cfg)
        scene = self._scene_type()
        scene.is_diff = True
        scene.robot_state.is_diff = True
        for box in boxes:
            obj = CollisionObject()
            obj.header.frame_id = box.frame_id
            obj.id = box.name
            primitive = SolidPrimitive()
            primitive.type = SolidPrimitive.BOX
            primitive.dimensions = [box.size_m[0], box.size_m[1], box.size_m[2]]
            pose = Pose()
            pose.position.x, pose.position.y, pose.position.z = box.xyz_m
            pose.orientation.z = math.sin(box.yaw_rad / 2.0)
            pose.orientation.w = math.cos(box.yaw_rad / 2.0)
            obj.primitives.append(primitive)
            obj.primitive_poses.append(pose)
            obj.operation = CollisionObject.ADD
            if box.attached:
                attached = AttachedCollisionObject()
                attached.link_name = box.frame_id
                attached.object = obj
                # 붙인 링크와는 닿아 있는 것이 정상이므로 충돌로 보지 않는다
                attached.touch_links = [box.frame_id]
                scene.robot_state.attached_collision_objects.append(attached)
            else:
                scene.world.collision_objects.append(obj)
        self._scene_pub.publish(scene)
        return skipped
