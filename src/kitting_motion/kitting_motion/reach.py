"""MoveIt 2 IK로 목표까지의 도달 가능성을 검사한다.

로봇을 움직이지 않고 접근점부터 목표점까지 여러 위치의 IK를 확인한다.
순수 계산 함수는 ROS 없이 시험할 수 있고, :class:`MoveItIK`만 ``/compute_ik``
서비스에 의존한다.

붙여 받은 초안과 다른 점:
- NumPy·SciPy 없이 표준 Python만 사용한다.
- 현재 ``motions.py``에 없는 ``tcp_quat`` 의존성을 제거했다.
- 사유 문자열을 CheckReach 문서의 ``IK_FAIL``, ``JOINT_LIMIT`` 형식으로 맞췄다.
- IK 계산 시간과 ROS 서비스 응답 대기 시간을 서로 분리했다.
"""

import math
import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence, Tuple

from .pose_conv import (
    Quaternion,
    quaternion_from_rpy,
    quaternion_inverse,
    quaternion_multiply,
    quaternion_rotate,
)


NO_STATE = "NO_STATE"
NO_CONFIG = "NO_CONFIG"
NO_MOVEIT = "NO_MOVEIT"
IK_FAIL = "IK_FAIL"
COLLISION = "COLLISION"
JOINT_LIMIT = "JOINT_LIMIT"
LINE_JUMP = "LINE_JUMP"
J6_RANGE = "J6_RANGE"


@dataclass(frozen=True)
class ReachConfig:
    """cell.yaml의 heights·robot·moveit에서 읽는 검사 기준이다."""

    approach_m: float
    line_points: int
    max_jump_deg: float
    limit_margin_deg: float
    j6_ref_deg: Optional[float]
    j6_half_range_deg: float


IkResult = Tuple[str, Optional[List[float]]]
IkFunction = Callable[
    [Sequence[float], Sequence[float], Sequence[float]], IkResult
]

#추가
class CollisionScene:
    """cell.yaml의 충돌 상자를 MoveIt 계획 장면에 넣는다.

    ``/apply_planning_scene`` 서비스(move_group 제공)를 사용한다. 장면에 들어간
    물체는 ``MoveItIK``의 ``avoid_collisions=True`` IK 검사에 반영된다.
    """

    def __init__(self, node, *, service_timeout_s=2.0, callback_group=None):
        from moveit_msgs.srv import ApplyPlanningScene

        self._node = node
        self._service_timeout_s = float(service_timeout_s)
        self._client = node.create_client(
            ApplyPlanningScene,
            "/apply_planning_scene",
            callback_group=callback_group,
        )

    def ready(self, wait_s=0.0):
        return self._client.wait_for_service(timeout_sec=float(wait_s))

    def add_box(self, name, size_m, xyz_m, yaw_rad=0.0, frame_id="base_link"):
        """상자 하나를 장면에 넣고 (성공 여부, 사유)를 반환한다."""
        from geometry_msgs.msg import Pose
        from moveit_msgs.msg import CollisionObject, PlanningScene
        from moveit_msgs.srv import ApplyPlanningScene
        from shape_msgs.msg import SolidPrimitive

        obj = CollisionObject()
        obj.header.frame_id = frame_id
        obj.id = name
        obj.operation = CollisionObject.ADD

        box = SolidPrimitive()
        box.type = SolidPrimitive.BOX
        box.dimensions = [float(v) for v in size_m]
        obj.primitives.append(box)

        pose = Pose()
        pose.position.x = float(xyz_m[0])
        pose.position.y = float(xyz_m[1])
        pose.position.z = float(xyz_m[2])
        pose.orientation.z = math.sin(float(yaw_rad) / 2.0)
        pose.orientation.w = math.cos(float(yaw_rad) / 2.0)
        obj.primitive_poses.append(pose)

        scene = PlanningScene()
        scene.is_diff = True
        scene.world.collision_objects.append(obj)

        request = ApplyPlanningScene.Request()
        request.scene = scene

        future = self._client.call_async(request)
        started = time.monotonic()
        while not future.done():
            if time.monotonic() - started > self._service_timeout_s:
                future.cancel()
                return False, "timeout"
            time.sleep(0.005)

        response = future.result()
        if response is None:
            return False, "no_result"
        if not response.success:
            return False, "apply_failed"
        return True, ""
    

def tcp_quaternion_for_yaw(yaw_rad: float) -> Quaternion:
    """TCP z축이 아래를 향하도록 한 뒤 base z축 기준 yaw를 적용한다."""
    return quaternion_multiply(
        quaternion_from_rpy(0.0, 0.0, float(yaw_rad)),
        quaternion_from_rpy(math.pi, 0.0, 0.0),
    )


def line_positions(
    target_m: Sequence[float], approach_m: float, count: int
) -> List[Tuple[float, float, float]]:
    """목표 위 접근점부터 목표까지 직선상의 위치를 만든다."""
    if len(target_m) != 3:
        raise ValueError("목표 위치는 [x, y, z] 세 값이어야 합니다")
    if approach_m < 0.0:
        raise ValueError("approach_m은 0 이상이어야 합니다")
    if count < 2:
        raise ValueError("line_points는 2 이상이어야 합니다")

    x, y, z = (float(value) for value in target_m)
    return [
        (x, y, z + approach_m * (1.0 - index / (count - 1)))
        for index in range(count)
    ]


def joints_within_limits(
    joints_rad: Sequence[float],
    lower_rad: Optional[Sequence[float]],
    upper_rad: Optional[Sequence[float]],
    margin_deg: float,
) -> bool:
    """모든 관절이 한계에서 margin만큼 안쪽인지 확인한다.

    ``cell.yaml``에서 관절 한계가 아직 ``null``이면 이 검사만 건너뛴다.
    둘 중 하나만 주어진 경우는 설정 오류이므로 거부한다.
    """
    if lower_rad is None and upper_rad is None:
        return True
    if lower_rad is None or upper_rad is None:
        raise ValueError("관절 한계의 아래·위 값은 함께 지정해야 합니다")
    if not (len(joints_rad) == len(lower_rad) == len(upper_rad) == 6):
        raise ValueError("관절값과 관절 한계는 각각 6개여야 합니다")
    margin = math.radians(float(margin_deg))
    return all(
        lower + margin <= value <= upper - margin
        for value, lower, upper in zip(joints_rad, lower_rad, upper_rad)
    )


def _angular_delta_rad(left: float, right: float) -> float:
    """±pi 경계를 고려한 두 관절각의 최소 차이를 반환한다."""
    return (float(left) - float(right) + math.pi) % (2.0 * math.pi) - math.pi


def _j6_in_range(value_rad: float, reference_deg: float, half_range_deg: float) -> bool:
    value_deg = math.degrees(float(value_rad))
    difference = (value_deg - reference_deg + 180.0) % 360.0 - 180.0
    return abs(difference) <= half_range_deg


def check_one(
    target_m: Sequence[float],
    yaw_rad: float,
    seed_rad: Sequence[float],
    ik: IkFunction,
    lower_rad: Optional[Sequence[float]],
    upper_rad: Optional[Sequence[float]],
    config: ReachConfig,
) -> Tuple[bool, str]:
    """목표 하나의 접근 직선 전체에 대해 IK와 안전 한계를 확인한다."""
    if len(seed_rad) != 6:
        return False, NO_STATE

    quaternion = tcp_quaternion_for_yaw(yaw_rad)
    previous_seed = [float(value) for value in seed_rad]
    previous_solution: Optional[List[float]] = None

    for point_index, position in enumerate(
        line_positions(target_m, config.approach_m, config.line_points)
    ):
        status, solution = ik(position, quaternion, previous_seed)
        if status == "unavailable":
            return False, NO_MOVEIT
        if status == "collision":
            return False, COLLISION
        if status != "ok" or solution is None or len(solution) != 6:
            # [진단] 접근 직선의 몇 번째 점(0 = 가장 위)에서 실패했는지 남긴다.
            logger = getattr(ik, "_logger", None)
            if logger is not None:
                logger.warning(
                    f"CheckReach IK_FAIL: 점 {point_index + 1}/{config.line_points}, "
                    f"tcp_xyz_m={[round(v, 4) for v in position]}"
                )
            return False, IK_FAIL
        if not joints_within_limits(
            solution,
            lower_rad,
            upper_rad,
            config.limit_margin_deg,
        ):
            return False, JOINT_LIMIT
        if previous_solution is not None:
            largest_jump = max(
                abs(_angular_delta_rad(current, previous))
                for current, previous in zip(solution, previous_solution)
            )
            if math.degrees(largest_jump) > config.max_jump_deg:
                return False, LINE_JUMP
        if config.j6_ref_deg is not None and not _j6_in_range(
            solution[5], config.j6_ref_deg, config.j6_half_range_deg
        ):
            return False, J6_RANGE

        previous_solution = list(solution)
        previous_seed = list(solution)

    return True, ""


def check_targets(
    targets_m: Sequence[Sequence[float]],
    yaws_rad: Sequence[float],
    state_rad: Optional[Sequence[float]],
    ik: IkFunction,
    lower_rad: Optional[Sequence[float]],
    upper_rad: Optional[Sequence[float]],
    config: ReachConfig,
) -> Tuple[List[bool], List[str]]:
    """여러 목표를 순서대로 검사해 reachable과 reasons를 만든다."""
    if len(targets_m) != len(yaws_rad):
        raise ValueError("targets와 yaws 길이가 다릅니다")
    if state_rad is None or len(state_rad) != 6:
        return [False] * len(targets_m), [NO_STATE] * len(targets_m)

    reachable: List[bool] = []
    reasons: List[str] = []
    for target, yaw in zip(targets_m, yaws_rad):
        ok, reason = check_one(
            target,
            yaw,
            state_rad,
            ik,
            lower_rad,
            upper_rad,
            config,
        )
        reachable.append(ok)
        reasons.append(reason)
    return reachable, reasons


class MoveItIK:
    """MoveIt ``/compute_ik`` 서비스를 순수 계산 함수 형태로 감싼다."""

    def __init__(
        self,
        node,
        *,
        group_name: str,
        tip_link: str,
        joint_names: Sequence[str],
        base_frame: str = "base_link",
        ik_timeout_s: float = 0.1,
        service_timeout_s: float = 1.0,
        service_name: str = "/compute_ik",
        callback_group=None,
        poll_s: float = 0.005,
        tip_to_tcp: Tuple[Sequence[float], Sequence[float]] = (
            (0.0, 0.0, 0.0),
            (0.0, 0.0, 0.0, 1.0),
        ),
    ):
        from moveit_msgs.srv import GetPositionIK

        if not group_name:
            raise ValueError("MoveIt group_name이 필요합니다")
        if len(joint_names) != 6:
            raise ValueError("joint_names에는 관절 이름 6개가 필요합니다")

        self._request_type = GetPositionIK.Request
        self._group_name = group_name
        self._tip_link = tip_link
        self._joint_names = list(joint_names)
        self._base_frame = base_frame
        self._ik_timeout_s = float(ik_timeout_s)
        self._service_timeout_s = float(service_timeout_s)
        self._poll_s = float(poll_s)
        self._tip_to_tcp_position = tuple(float(v) for v in tip_to_tcp[0])
        self._tip_to_tcp_quaternion = tuple(float(v) for v in tip_to_tcp[1])
        self.last_error = None
        # 실패 원인(MoveIt error_code, 목표, seed)을 남기기 위한 로거
        self._logger = node.get_logger()
        self._client = node.create_client(
            GetPositionIK,
            service_name,
            callback_group=callback_group,
        )

    def ready(self, wait_s: float = 0.0) -> bool:
        return self._client.wait_for_service(timeout_sec=float(wait_s))

    def _tcp_to_tip(
        self, tcp_position: Sequence[float], tcp_quaternion: Sequence[float]
    ) -> Tuple[Tuple[float, float, float], Quaternion]:
        """T_base_tcp를 MoveIt 마지막 링크 T_base_tip으로 변환한다."""
        tip_quaternion = quaternion_multiply(
            tcp_quaternion,
            quaternion_inverse(self._tip_to_tcp_quaternion),
        )
        offset = quaternion_rotate(
            tip_quaternion,
            self._tip_to_tcp_position,
        )
        tip_position = tuple(
            float(value) - delta
            for value, delta in zip(tcp_position, offset)
        )
        return tip_position, tip_quaternion

    def __call__(
        self,
        tcp_position: Sequence[float],
        tcp_quaternion: Sequence[float],
        seed_rad: Sequence[float],
    ) -> IkResult:
        from builtin_interfaces.msg import Duration
        from geometry_msgs.msg import PoseStamped
        from moveit_msgs.msg import MoveItErrorCodes

        tip_position, tip_quaternion = self._tcp_to_tip(
            tcp_position, tcp_quaternion
        )
        request = self._request_type()
        ik_request = request.ik_request
        ik_request.group_name = self._group_name
        ik_request.avoid_collisions = True
        ik_request.ik_link_name = self._tip_link
        ik_request.robot_state.joint_state.name = self._joint_names
        ik_request.robot_state.joint_state.position = [
            float(value) for value in seed_rad
        ]

        pose = PoseStamped()
        pose.header.frame_id = self._base_frame
        pose.pose.position.x, pose.pose.position.y, pose.pose.position.z = tip_position
        (
            pose.pose.orientation.x,
            pose.pose.orientation.y,
            pose.pose.orientation.z,
            pose.pose.orientation.w,
        ) = tip_quaternion
        ik_request.pose_stamped = pose

        seconds = int(self._ik_timeout_s)
        ik_request.timeout = Duration(
            sec=seconds,
            nanosec=int((self._ik_timeout_s - seconds) * 1.0e9),
        )

        future = self._client.call_async(request)
        started = time.monotonic()
        while not future.done():
            if time.monotonic() - started > self._service_timeout_s:
                future.cancel()
                self.last_error = "timeout"
                return "unavailable", None
            time.sleep(self._poll_s)

        response = future.result()
        if response is None:
            self.last_error = "no_result"
            return "unavailable", None

        code = response.error_code.val
        self.last_error = code
        if code == MoveItErrorCodes.SUCCESS:
            positions = dict(
                zip(
                    response.solution.joint_state.name,
                    response.solution.joint_state.position,
                )
            )
            if any(name not in positions for name in self._joint_names):
                self._logger.warning(
                    "IK 응답에 관절 이름이 빠짐: "
                    f"받은 이름={list(response.solution.joint_state.name)}, "
                    f"필요 이름={self._joint_names}"
                )
                return "fail", None
            return "ok", [positions[name] for name in self._joint_names]

        # [진단] 어떤 목표·seed에서 MoveIt이 어떤 코드로 실패했는지 남긴다.
        self._logger.warning(
            f"IK 실패: error_code={code}, link={self._tip_link}, "
            f"tip_xyz_m={[round(v, 4) for v in tip_position]}, "
            f"tip_quat={[round(v, 4) for v in tip_quaternion]}, "
            f"seed_deg={[round(math.degrees(v), 1) for v in seed_rad]}, "
            f"timeout_s={self._ik_timeout_s}"
        )
        if code == MoveItErrorCodes.GOAL_IN_COLLISION:
            return "collision", None
        return "fail", None
