"""kitting_motion 실물 로봇 노드.

현재 구현 범위
- FAIRINO `/nonrt_state_data`를 `/joint_states`, `/robot/status`로 변환한다.
- 화면 E-Stop과 정지 해제 서비스를 제공한다.
- MoveIt `/compute_ik`를 이용한 `/motion/check_reach` 서비스를 제공한다.
- 이름 붙은 관절 자세를 처리하는 `/motion/go_pose` 액션을 제공한다.
- Pick·Place 액션: motions.py 가 계산한 직선 경로를 단계마다 실행한다 (D09 5.3·5.4).
  cell.yaml heights 등 필수값이 null 이면 명령 없이 208 로 거부한다.
- 고정 자세 Pick·Place: Pick(SOURCE_SLOT, slot_id) 와 Place(TARGET_HOLE, hole_index) 를 좌표(pose)를
  비워서 보내고 cell.yaml 에 SLOT_ABOVE_/SLOT_PICK_, HOLE_ABOVE_/HOLE_PLACE_ 가 있으면, 교시한 위 자세로
  MoveJ 한 뒤 수직 MoveL 로 집고 놓는다 (카메라 없이 시연용). 좌표를 주면 위의 좌표 방식으로 간다.
- 상자 꺼내기·지그에 놓기 (12-02 문강호 추가): Pick(SOURCE_BOX) 는 cell.yaml BOX_ABOVE_<상자 종류>·
  BOX_PICK_<상자 종류>, Place(TARGET_JIG) 는 JIG_ABOVE·JIG_PLACE(종류 전용 _<종류> 가 있으면 그쪽)로
  블록 고정 자세와 같은 순서로 움직인다. top_pose(LocateBox 상자 자세)는 쓰지 않는다.
  상자는 느린 구간(heights.box_slow_zone_mm)을 쓰고, 간격은 상자 벽 두께로 판정한다
  (motions.box_grip_state).
  지그로 갈 때는 TRANSIT 자세가 있으면 거쳐 간다 (블록이 보관 자리 → 상자로 갈 때와 같은 길).
  [설계서와의 차이] D09 5.3·5.4 는 LocateBox 상자 자세로 잡을 곳을 계산한다. 시연은 교시 좌표로 한다
                    (팀 합의).

설정은 kitting_bringup/config의 cell.yaml과 gripper.yaml에서 읽는다.
실행 중에는 별도의 `state_bridge` 노드를 같이 실행하지 않는다.
"""

import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import rclpy
import yaml
from ament_index_python.packages import get_package_share_directory
from kitting_interfaces.action import GoPose, Pick, Place
from kitting_interfaces.msg import ResultCode
from kitting_interfaces.srv import CheckReach, GetGripState
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from std_srvs.srv import Trigger

from .gripper import EMPTY, Gripper, GripperConfig, GripperError, UNKNOWN
from .motions import (
    Motion,
    MotionInterrupted,
    MotionLimits,
    PickPlaceConfigError,
    SafetyError,
    TaughtPoint,
    box_grip_state,
    box_slow_zone_mm,
    box_taught_names,
    hole_taught_names,
    interpolate_width_mm,
    jig_taught_candidates,
    load_pick_place_config,
    load_taught_points,
    pick_result_code,
    plan_pick,
    plan_place,
    plan_vertical,
    require_taught_speeds,
    slot_taught_names,
)
from .pose_conv import PoseMM, quaternion_multiply, quaternion_rotate
from .reach import (
    NO_CONFIG,
    NO_MOVEIT,
    NO_STATE,
    MoveItIK,
    ReachConfig,
    check_targets,
)
from .reach import CollisionScene
from .robot_io import CommandError, RobotIO, build_stop
from .state_bridge import StateBridge
from .tcp_tf import TcpTfPublisher, parse_tcp_tf_config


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


def _boolean(config: Dict[str, Any], key: str, where: str) -> bool:
    """필수 불리언 설정을 읽는다."""
    value = config.get(key)
    if not isinstance(value, bool):
        raise ConfigError(f"{where}.{key}: true 또는 false가 필요함")
    return value


def _gripper_calibration(config: Dict[str, Any]) -> Tuple[Tuple[float, float], ...]:
    """gripper.yaml의 위치 % ↔ 간격 mm 대응표를 검증한다."""
    raw = config.get("percent_to_mm")
    if not isinstance(raw, list) or len(raw) < 2:
        raise ConfigError("gripper.yaml: percent_to_mm에는 두 점 이상이 필요함")
    table = []
    previous = None
    for index, pair in enumerate(raw):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ConfigError(
                f"gripper.yaml: percent_to_mm[{index}]는 [percent, mm]여야 함"
            )
        percent, width_mm = pair
        if any(
            isinstance(value, bool) or not isinstance(value, (int, float))
            for value in pair
        ):
            raise ConfigError(
                f"gripper.yaml: percent_to_mm[{index}]에 숫자가 필요함"
            )
        percent = float(percent)
        width_mm = float(width_mm)
        if not 0.0 <= percent <= 100.0 or width_mm < 0.0:
            raise ConfigError(
                f"gripper.yaml: percent_to_mm[{index}] 값의 범위가 잘못됨"
            )
        if previous is not None and percent <= previous:
            raise ConfigError("gripper.yaml: percent_to_mm 위치 %는 오름차순이어야 함")
        previous = percent
        table.append((percent, width_mm))
    return tuple(table)


def _optional_number(config: Dict[str, Any], key: str, where: str) -> Optional[float]:
    """선택 숫자를 읽는다. null은 None으로 두고 잘못된 타입만 거부한다."""
    value = config.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{where}.{key}: 숫자 또는 null이 필요함")
    return float(value)


def _box_wall_thickness_mm(boxes_config: Optional[Dict[str, Any]]) -> Optional[float]:
    """boxes.yaml structure.grip.wall_thickness_mm (상자 긴 벽 두께, mm).

    없거나 null 이면 None 이다. [이력] 12-02 문강호 추가 (상자 벽 간격 판정에 쓴다)
    """
    structure = (boxes_config or {}).get("structure") if isinstance(boxes_config, dict) else None
    grip = structure.get("grip") if isinstance(structure, dict) else None
    value = grip.get("wall_thickness_mm") if isinstance(grip, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or float(value) <= 0.0:
        return None
    return float(value)


def _six_numbers(value: Any, where: str) -> Tuple[float, ...]:
    """관절값 6개를 실수 튜플로 검사·변환한다."""
    if not isinstance(value, (list, tuple)) or len(value) != 6:
        raise ConfigError(f"{where}: 숫자 6개가 필요함")
    if any(
        isinstance(item, bool) or not isinstance(item, (int, float))
        for item in value
    ):
        raise ConfigError(f"{where}: 숫자 6개가 필요함")
    return tuple(float(item) for item in value)


@dataclass(frozen=True)
class MotionConfiguration:
    """cell.yaml에서 읽어 검증한 이동 설정이다."""

    points: Dict[str, TaughtPoint]
    limits: Optional[MotionLimits]
    default_speed_pct: float
    blocked_reasons: Tuple[str, ...]


@dataclass(frozen=True)
class ReachConfiguration:
    """CheckReach 계산과 MoveIt 연결에 필요한 검증된 설정이다."""

    check: ReachConfig
    group_name: Optional[str]
    base_frame: str
    tip_link: str
    joint_names: Tuple[str, ...]
    lower_rad: Optional[Tuple[float, ...]]
    upper_rad: Optional[Tuple[float, ...]]
    ik_timeout_s: float
    service_timeout_s: float
    tip_to_tcp: Tuple[Tuple[float, ...], Tuple[float, ...]]


def _positive_number(config: Dict[str, Any], key: str, where: str) -> float:
    value = _number(config, key, where)
    if value <= 0.0:
        raise ConfigError(f"{where}.{key}: 0보다 커야 함")
    return value


def _parse_reach_configuration(
    cell_config: Dict[str, Any], joint_names: Tuple[str, ...]
) -> ReachConfiguration:
    """cell.yaml에서 CheckReach 설정과 tip→tcp 변환을 만든다."""
    robot = _section(cell_config, "robot", "cell.yaml")
    heights = _section(cell_config, "heights", "cell.yaml")
    moveit = _section(cell_config, "moveit", "cell.yaml")

    group_value = moveit.get("group_name")
    if group_value is None:
        group_name = None
    elif isinstance(group_value, str) and group_value.strip():
        group_name = group_value.strip()
    else:
        raise ConfigError("cell.yaml: moveit.group_name은 문자열 또는 null이어야 함")

    base_frame = moveit.get("base_frame")
    if not isinstance(base_frame, str) or not base_frame.strip():
        raise ConfigError("cell.yaml: moveit.base_frame에 문자열이 필요함")

    line_points = _integer(moveit, "line_points", "cell.yaml: moveit")
    if not 2 <= line_points <= 20:
        raise ConfigError("cell.yaml: moveit.line_points는 2~20이어야 함")

    joint_limits = robot.get("joint_limits_deg")
    lower_rad: Optional[Tuple[float, ...]] = None
    upper_rad: Optional[Tuple[float, ...]] = None
    if joint_limits is not None:
        if not isinstance(joint_limits, (list, tuple)) or len(joint_limits) != 6:
            raise ConfigError(
                "cell.yaml: robot.joint_limits_deg에는 [최소, 최대] 6쌍이 필요함"
            )
        lower = []
        upper = []
        for index, pair in enumerate(joint_limits, start=1):
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise ConfigError(
                    f"cell.yaml: robot.joint_limits_deg J{index}은 [최소, 최대]여야 함"
                )
            low, high = pair
            if any(
                isinstance(value, bool) or not isinstance(value, (int, float))
                for value in pair
            ):
                raise ConfigError(
                    f"cell.yaml: robot.joint_limits_deg J{index}에 숫자가 필요함"
                )
            if float(low) >= float(high):
                raise ConfigError(
                    "cell.yaml: robot.joint_limits_deg "
                    f"J{index} 최소가 최대보다 작아야 함"
                )
            lower.append(math.radians(float(low)))
            upper.append(math.radians(float(high)))
        lower_rad = tuple(lower)
        upper_rad = tuple(upper)

    flange, tcp = parse_tcp_tf_config(cell_config)
    if tcp is None:
        # 서비스는 계속 제공하되 요청 시 NO_CONFIG로 안전하게 거부한다.
        tip_to_tcp_position = flange.xyz_m
        tip_to_tcp_quaternion = flange.quaternion
    else:
        tcp_offset = quaternion_rotate(flange.quaternion, tcp.xyz_m)
        tip_to_tcp_position = tuple(
            flange_value + tcp_value
            for flange_value, tcp_value in zip(flange.xyz_m, tcp_offset)
        )
        tip_to_tcp_quaternion = quaternion_multiply(
            flange.quaternion, tcp.quaternion
        )

    return ReachConfiguration(
        check=ReachConfig(
            approach_m=_positive_number(
                heights, "approach_mm", "cell.yaml: heights"
            )
            / 1000.0,
            line_points=line_points,
            max_jump_deg=_positive_number(
                moveit, "line_jump_max_deg", "cell.yaml: moveit"
            ),
            limit_margin_deg=_number(
                robot, "joint_limit_margin_deg", "cell.yaml: robot"
            ),
            j6_ref_deg=_optional_number(
                robot, "j6_ref_deg", "cell.yaml: robot"
            ),
            j6_half_range_deg=_positive_number(
                moveit, "j6_range_deg", "cell.yaml: moveit"
            ),
        ),
        group_name=group_name if tcp is not None else None,
        base_frame=base_frame.strip(),
        tip_link=flange.parent,
        joint_names=joint_names,
        lower_rad=lower_rad,
        upper_rad=upper_rad,
        ik_timeout_s=_positive_number(
            moveit, "ik_timeout_s", "cell.yaml: moveit"
        ),
        service_timeout_s=_positive_number(
            moveit, "service_timeout_s", "cell.yaml: moveit"
        ),
        tip_to_tcp=(tip_to_tcp_position, tip_to_tcp_quaternion),
    )


def _parse_motion_configuration(cell_config: Dict[str, Any]) -> MotionConfiguration:
    """cell.yaml을 Motion용 값으로 바꾸고 미입력 필수값을 기록한다."""
    robot = _section(cell_config, "robot", "cell.yaml")
    heights = _section(cell_config, "heights", "cell.yaml")
    poses = _section(cell_config, "poses_deg", "cell.yaml")

    default_speed_pct = _number(robot, "v_movej", "cell.yaml: robot")
    if not 0.0 < default_speed_pct <= 100.0:
        raise ConfigError("cell.yaml: robot.v_movej는 0보다 크고 100 이하여야 함")

    arrive_tol = _section(robot, "arrive_tol", "cell.yaml: robot")
    arrive_tol_deg = _number(
        arrive_tol, "joint_deg", "cell.yaml: robot.arrive_tol"
    )
    if arrive_tol_deg <= 0.0:
        raise ConfigError("cell.yaml: robot.arrive_tol.joint_deg는 0보다 커야 함")

    points: Dict[str, TaughtPoint] = {}
    for name, value in poses.items():
        if value is None:
            continue
        if not isinstance(name, str) or not name:
            raise ConfigError(
                "cell.yaml: poses_deg의 자세 이름은 빈 문자열일 수 없음"
            )
        points[name] = TaughtPoint(
            name=name,
            joints_deg=_six_numbers(value, f"cell.yaml: poses_deg.{name}"),
        )

    blocked = []
    if not points:
        blocked.append("poses_deg(교시 완료 자세 없음)")

    joint_limits = robot.get("joint_limits_deg")
    limits: Optional[MotionLimits] = None
    if joint_limits is None:
        blocked.append("robot.joint_limits_deg")
    else:
        if not isinstance(joint_limits, (list, tuple)) or len(joint_limits) != 6:
            raise ConfigError(
                "cell.yaml: robot.joint_limits_deg에는 [최소, 최대] 6쌍이 필요함"
            )
        margin = _number(robot, "joint_limit_margin_deg", "cell.yaml: robot")
        if margin < 0.0:
            raise ConfigError("cell.yaml: robot.joint_limit_margin_deg는 0 이상이어야 함")

        lower = []
        upper = []
        for index, pair in enumerate(joint_limits, start=1):
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise ConfigError(
                    f"cell.yaml: robot.joint_limits_deg J{index}은 [최소, 최대]여야 함"
                )
            if any(
                isinstance(item, bool) or not isinstance(item, (int, float))
                for item in pair
            ):
                raise ConfigError(
                    f"cell.yaml: robot.joint_limits_deg J{index}에 숫자가 필요함"
                )
            safe_lo = float(pair[0]) + margin
            safe_hi = float(pair[1]) - margin
            if safe_lo >= safe_hi:
                raise ConfigError(
                    f"cell.yaml: robot.joint_limits_deg J{index} 범위가 여유값보다 좁음"
                )
            lower.append(safe_lo)
            upper.append(safe_hi)

        limits = MotionLimits(
            max_speed_pct=default_speed_pct,
            arrive_tol_deg=arrive_tol_deg,
            joint_min=tuple(lower),
            joint_max=tuple(upper),
            arrive_tol_mm=_number(arrive_tol, "pos_mm", "cell.yaml: robot.arrive_tol"),
            arrive_tol_rot_deg=_number(arrive_tol, "rot_deg", "cell.yaml: robot.arrive_tol"),
        )

    if _optional_number(robot, "j6_ref_deg", "cell.yaml: robot") is None:
        blocked.append("robot.j6_ref_deg")

    safe_height = _optional_number(heights, "safe_height_m", "cell.yaml: heights")
    if safe_height is None:
        blocked.append("heights.safe_height_m")
    elif safe_height <= 0.0:
        raise ConfigError("cell.yaml: heights.safe_height_m는 0보다 커야 함")

    stop_command = robot.get("stop_command")
    if not isinstance(stop_command, str) or not stop_command.strip():
        blocked.append("robot.stop_command")

    return MotionConfiguration(
        points=points,
        limits=limits,
        default_speed_pct=default_speed_pct,
        blocked_reasons=tuple(blocked),
    )


def _parse_collision_objects(cell_config: Dict[str, Any]) -> list:
    """cell.yaml collision_objects를 읽는다. size_m 또는 xyz_m이 null이면 건너뛴다."""
    raw = cell_config.get("collision_objects")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConfigError("cell.yaml collision_objects 는 목록이어야 합니다")

    def three(value, where):
        if (
            not isinstance(value, (list, tuple))
            or len(value) != 3
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in value)
        ):
            raise ConfigError(f"{where} 는 숫자 3개 목록이어야 합니다")
        return tuple(float(v) for v in value)

    objects = []
    for index, item in enumerate(raw):
        where = f"cell.yaml collision_objects[{index}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{where} 는 매핑이어야 합니다")
        if item.get("size_m") is None or item.get("xyz_m") is None:
            continue
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ConfigError(f"{where}.name 이 필요합니다")
        size = three(item["size_m"], f"{where}.size_m")
        if any(v <= 0.0 for v in size):
            raise ConfigError(f"{where}.size_m 은 0보다 커야 합니다")
        xyz = three(item["xyz_m"], f"{where}.xyz_m")
        yaw_deg = item.get("yaw_deg", 0.0)
        if yaw_deg is None:
            continue
        if isinstance(yaw_deg, bool) or not isinstance(yaw_deg, (int, float)):
            raise ConfigError(f"{where}.yaw_deg 는 숫자여야 합니다")
        objects.append(
            {
                "name": name.strip(),
                "size_m": size,
                "xyz_m": xyz,
                "yaw_rad": math.radians(float(yaw_deg)),
            }
        )
    return objects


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
        boxes_path = self._config_dir / "boxes.yaml"
        self._boxes_config = _load_yaml(boxes_path) if boxes_path.is_file() else None
        self._pick_place_config = load_pick_place_config(
            self._cell_config, self._gripper_config, self._boxes_config)
        self._taught_points, taught_errors = load_taught_points(self._cell_config)
        self._gripper_activated = False
        self.tcp_tf = TcpTfPublisher(self, self._cell_config)

        robot_config = _section(self._cell_config, "robot", "cell.yaml")
        motion_config = _parse_motion_configuration(self._cell_config)
        joint_names = robot_config.get("joint_names")
        if (
            not isinstance(joint_names, list)
            or len(joint_names) != 6
            or not all(isinstance(name, str) and name for name in joint_names)
        ):
            raise ConfigError("cell.yaml: robot.joint_names에 관절 이름 6개가 필요함")
        joint_names_tuple = tuple(joint_names)
        reach_config = _parse_reach_configuration(
            self._cell_config, joint_names_tuple
        )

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
        gripper_done_grace_s = _number(
            self._gripper_config, "done_grace_s", "gripper.yaml")
        gripper_calibration = _gripper_calibration(self._gripper_config)
        expected_width_mm = _number(
            self._gripper_config, "expected_width_mm", "gripper.yaml")
        width_tolerance_mm = _number(
            self._gripper_config, "width_tolerance_mm", "gripper.yaml")
        empty_below_mm = _number(
            self._gripper_config, "empty_below_mm", "gripper.yaml")
        gripper_verified = _boolean(
            self._gripper_config, "verified", "gripper.yaml")
        # 고정 자세 Place 에서 놓는 점에서 조금만 열 위치 (%). null 이면 놓는 점에서 바로 다 연다
        release_partial = _optional_number(
            self._gripper_config, "release_partial_percent", "gripper.yaml")
        if release_partial is not None and not 0.0 <= release_partial <= 100.0:
            raise ConfigError("gripper.yaml: release_partial_percent 는 0~100 이어야 함")
        self._release_partial_pct: Optional[int] = (
            None if release_partial is None else int(round(release_partial)))
        # ---- 상자 꺼내기·지그에 놓기 (12-02 추가) ----
        # 빈손으로 끝까지 닫았을 때 간격 (mm). 상자 벽 간격 판정의 빈손 기준에 쓴다
        # (motions.box_grip_state)
        self._closed_width_mm = interpolate_width_mm(gripper_calibration, close_percent)
        # 벽 두께와 이만큼까지 다르면 상자를 잡은 것으로 본다 (gripper.yaml width_tolerance_mm 를
        # 같이 쓴다)
        self._box_width_tolerance_mm = width_tolerance_mm
        # Goal 의 expected_width_mm 가 0 일 때 쓰는 벽 두께 (boxes.yaml
        # structure.grip.wall_thickness_mm, mm)
        self._box_wall_mm = _box_wall_thickness_mm(self._boxes_config)
        # 바로 전 Pick(SOURCE_BOX) 로 든 상자 종류. Place(TARGET_JIG) 가 JIG_*_<종류> 를 찾을 때
        # 쓴다. Place.action Goal 에 상자 종류가 없어서다. 지그에 놓으면 None 으로 지운다
        self._held_box_type: Optional[str] = None

        self._safety_lock = threading.Lock()
        self._goal_lock = threading.Lock()
        self._goal_reserved = False
        self._command_group = ReentrantCallbackGroup()
        self._reach_group = ReentrantCallbackGroup()
        self._action_group = ReentrantCallbackGroup()

        self.state_bridge = StateBridge(
            self,
            state_topic=self.get_parameter("state_topic").value,
            joint_topic=self.get_parameter("joint_topic").value,
            status_topic=self.get_parameter("status_topic").value,
            status_rate_hz=self.get_parameter("status_rate_hz").value,
            state_timeout_s=self._state_timeout_s,
            joint_names=joint_names,
        )

        self._reach_config = reach_config
        self._reach_ik = None
        self._reach_unavailable_reason: Optional[str] = None
        if reach_config.group_name is None:
            self._reach_unavailable_reason = NO_CONFIG
            self.get_logger().warn(
                "CheckReach 비활성: cell.yaml의 moveit.group_name 또는 tcp 설정이 없음"
            )
        else:
            try:
                self._reach_ik = MoveItIK(
                    self,
                    group_name=reach_config.group_name,
                    tip_link=reach_config.tip_link,
                    joint_names=reach_config.joint_names,
                    base_frame=reach_config.base_frame,
                    ik_timeout_s=reach_config.ik_timeout_s,
                    service_timeout_s=reach_config.service_timeout_s,
                    callback_group=self._reach_group,
                    tip_to_tcp=reach_config.tip_to_tcp,
                )
            except (ImportError, ModuleNotFoundError) as exc:
                self._reach_unavailable_reason = NO_MOVEIT
                self.get_logger().warn(
                    "CheckReach 비활성: MoveIt 메시지 패키지를 "
                    f"불러올 수 없음: {exc}"
                )

        self.collision_scene = CollisionScene(self, callback_group=self._reach_group)
        self.collision_objects = _parse_collision_objects(self._cell_config)
        self._collision_tries = 0
        self._collision_timer = self.create_timer(3.0, self._load_collision_objects, callback_group=self._reach_group)
        self.robot_io = RobotIO(
            self,
            service_name=self.get_parameter("command_service").value,
            timeout_s=command_timeout_s,
            callback_group=self._command_group,
        )
        self.motion = Motion(
            self.robot_io,
            points=motion_config.points,
            limits=motion_config.limits,
            blocked_reasons=motion_config.blocked_reasons,
            default_speed_pct=motion_config.default_speed_pct,
            tool=tool_num,
            user=user_num,
            speed_scale_pct=_optional_number(
                robot_config, "speed_scale_percent", "cell.yaml: robot"),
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
                done_grace_s=gripper_done_grace_s,
                percent_to_mm=gripper_calibration,
                expected_width_mm=expected_width_mm,
                width_tolerance_mm=width_tolerance_mm,
                empty_below_mm=empty_below_mm,
                verified=gripper_verified,
            ),
            motion_done=self._gripper_motion_done,
            dry_run=bool(self.get_parameter("dry_run").value),
            log=self.get_logger().info,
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
        self._check_reach_service = self.create_service(
            CheckReach,
            "/motion/check_reach",
            self._on_check_reach,
            callback_group=self._reach_group,
        )
        self._get_grip_state_service = self.create_service(
            GetGripState,
            "/motion/get_grip_state",
            self._on_get_grip_state,
            callback_group=self._command_group,
        )
        self._go_pose_action = ActionServer(
            self,
            GoPose,
            "/motion/go_pose",
            execute_callback=self._execute_go_pose,
            goal_callback=self._on_go_pose_goal,
            cancel_callback=self._on_go_pose_cancel,
            callback_group=self._action_group,
        )
        self._pick_action = ActionServer(
            self,
            Pick,
            "/motion/pick",
            execute_callback=self._execute_pick,
            goal_callback=self._on_pick_goal,
            cancel_callback=self._on_go_pose_cancel,
            callback_group=self._action_group,
        )
        self._place_action = ActionServer(
            self,
            Place,
            "/motion/place",
            execute_callback=self._execute_place,
            goal_callback=self._on_place_goal,
            cancel_callback=self._on_go_pose_cancel,
            callback_group=self._action_group,
        )

        self.get_logger().info(
            "kitting_motion 노드 시작: 상태 브리지, TF, CheckReach, "
            "GetGripState, GoPose, Pick, Place, E-Stop, Reset"
        )
        self.get_logger().info(
            f"설정 로드 완료: {self._config_dir / 'cell.yaml'}, "
            f"{self._config_dir / 'gripper.yaml'}"
        )
        if bool(self.get_parameter("dry_run").value):
            self.get_logger().info("dry_run=true: 이동 명령은 아직 활성화하지 않음")
        if self._pick_place_config.missing:
            self.get_logger().warn(
                "Pick·Place 설정 미완료 (요청 시 208): "
                + ", ".join(self._pick_place_config.missing)
            )
        for message in taught_errors:
            self.get_logger().warn(f"taught_points_mm 에서 뺀 점: {message}")
        self._log_taught_ready()
        if self.motion.ready:
            self.get_logger().info(
                "이동 설정 준비 완료: "
                + ", ".join(self.motion.configured_pose_names)
            )
        else:
            self.get_logger().warn(
                "상태 표시와 E-Stop만 사용 가능합니다. 이동 설정 미완료: "
                + ", ".join(self.motion.blocked_reasons)
            )

    def _load_collision_objects(self) -> None:
        """MoveIt 장면에 cell.yaml 충돌 상자를 한 번 등록한다."""
        timer = self._collision_timer
        if not self.collision_objects:
            timer.cancel()
            self.get_logger().warn(
                "cell.yaml collision_objects 가 비어 있어 충돌 물체를 장면에 넣지 않음 (측정값 필요)"
            )
            return
        self._collision_tries += 1
        if not self.collision_scene.ready(0.0):
            if self._collision_tries >= 10:
                timer.cancel()
                self.get_logger().warn("/apply_planning_scene 서비스가 없어 충돌 물체를 넣지 못함")
            return
        timer.cancel()
        for obj in self.collision_objects:
            ok, reason = self.collision_scene.add_box(
                obj["name"], obj["size_m"], obj["xyz_m"], obj["yaw_rad"]
            )
            if ok:
                self.get_logger().info(f"충돌 물체 등록: {obj['name']}")
            else:
                self.get_logger().warn(f"충돌 물체 등록 실패: {obj['name']} ({reason})")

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

    def _gripper_motion_done(self) -> Optional[bool]:
        """마지막 FAIRINO 상태의 그리퍼 완료 값을 반환한다."""
        state = self.state_bridge.latest
        if (
            state is None
            or time.monotonic() - state.received_at > self._state_timeout_s
        ):
            return None
        return state.grip_motion_done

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
                response.message = (
                    "소프트 잠금은 설정했지만 로봇 정지 명령은 실패: "
                    f"{exc}"
                )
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

    def _on_get_grip_state(
        self,
        request: GetGripState.Request,
        response: GetGripState.Response,
    ) -> GetGripState.Response:
        """로봇을 움직이지 않고 현재 그리퍼 위치를 읽어 응답한다."""
        del request
        try:
            reading = self.gripper.read_state()
        except (CommandError, GripperError) as exc:
            self.get_logger().error(f"GetGripState 조회 실패: {exc}")
            response.code = ResultCode.NODE_TIMEOUT
            response.grip.width_mm = 0.0
            response.grip.state = UNKNOWN
            response.grip.verified = False
            self.state_bridge.set_grip(0.0, UNKNOWN, False)
            return response

        response.code = ResultCode.OK
        response.grip.width_mm = reading.width_mm
        response.grip.state = reading.state
        response.grip.verified = reading.verified
        self.state_bridge.set_grip(
            reading.width_mm,
            reading.state,
            reading.verified,
        )
        return response

    @staticmethod
    def _reach_failure(
        response: CheckReach.Response,
        count: int,
        code: int,
        reason: str,
    ) -> CheckReach.Response:
        """서비스 수행 불가 시 요청 목표 수에 맞춘 실패 응답을 만든다."""
        response.code = int(code)
        response.reachable = [False] * count
        response.reasons = [reason] * count
        return response

    def _on_check_reach(
        self,
        request: CheckReach.Request,
        response: CheckReach.Response,
    ) -> CheckReach.Response:
        """로봇을 움직이지 않고 목표마다 MoveIt IK·충돌 여부를 확인한다."""
        count = len(request.targets)
        if len(request.yaws) != count:
            self.get_logger().error(
                "CheckReach 요청 거부: targets와 yaws 길이가 다름"
            )
            return self._reach_failure(
                response,
                count,
                ResultCode.MOTION_FAILED,
                "INVALID_REQUEST",
            )
        if count == 0:
            response.code = ResultCode.OK
            response.reachable = []
            response.reasons = []
            return response

        if self._reach_unavailable_reason == NO_CONFIG:
            return self._reach_failure(
                response, count, ResultCode.MOTION_FAILED, NO_CONFIG
            )
        if self._reach_ik is None:
            return self._reach_failure(
                response, count, ResultCode.NODE_TIMEOUT, NO_MOVEIT
            )

        state = self.state_bridge.latest
        if (
            state is None
            or time.monotonic() - state.received_at > self._state_timeout_s
        ):
            return self._reach_failure(
                response, count, ResultCode.NODE_TIMEOUT, NO_STATE
            )
        if not self._reach_ik.ready():
            return self._reach_failure(
                response, count, ResultCode.NODE_TIMEOUT, NO_MOVEIT
            )

        targets = [
            (target.position.x, target.position.y, target.position.z)
            for target in request.targets
        ]
        yaws = [float(yaw) for yaw in request.yaws]
        if any(
            not math.isfinite(value)
            for target in targets
            for value in target
        ) or any(not math.isfinite(yaw) for yaw in yaws):
            return self._reach_failure(
                response,
                count,
                ResultCode.MOTION_FAILED,
                "INVALID_REQUEST",
            )

        try:
            reachable, reasons = check_targets(
                targets,
                yaws,
                [math.radians(value) for value in state.joints_deg],
                self._reach_ik,
                self._reach_config.lower_rad,
                self._reach_config.upper_rad,
                self._reach_config.check,
            )
        except (RuntimeError, ValueError) as exc:
            self.get_logger().error(f"CheckReach 계산 실패: {exc}")
            return self._reach_failure(
                response, count, ResultCode.MOTION_FAILED, "IK_FAIL"
            )

        response.reachable = reachable
        response.reasons = reasons
        response.code = (
            ResultCode.NODE_TIMEOUT
            if NO_MOVEIT in reasons
            else ResultCode.OK
        )
        return response

    def _on_go_pose_goal(self, goal_request: GoPose.Goal) -> GoalResponse:
        """빈 자세 이름과 동시에 들어온 두 번째 이동 요청을 거부한다."""
        pose_name = str(goal_request.pose_name).strip()
        if not pose_name:
            self.get_logger().warn("GoPose 요청 거부: pose_name이 비어 있음")
            return GoalResponse.REJECT

        with self._goal_lock:
            if self._goal_reserved:
                self.get_logger().warn(
                    f"GoPose({pose_name}) 요청 거부: 다른 이동 요청 처리 중"
                )
                return GoalResponse.REJECT
            self._goal_reserved = True
        return GoalResponse.ACCEPT

    def _reserve_motion_goal(self, label: str) -> GoalResponse:
        """GoPose·Pick·Place 가운데 하나만 실행되도록 자리를 예약한다."""
        with self._goal_lock:
            if self._goal_reserved:
                self.get_logger().warn(
                    f"{label} 요청 거부: 다른 이동 요청 처리 중"
                )
                return GoalResponse.REJECT
            self._goal_reserved = True
        return GoalResponse.ACCEPT

    def _on_pick_goal(self, goal_request: Pick.Goal) -> GoalResponse:
        """Pick의 기본 요청 형식을 확인하고 단일 실행 자리를 예약한다."""
        if goal_request.source_type not in (
            Pick.Goal.SOURCE_SLOT,
            Pick.Goal.SOURCE_HOLE,
            Pick.Goal.SOURCE_POSE,
            Pick.Goal.SOURCE_BOX,
        ):
            return GoalResponse.REJECT
        return self._reserve_motion_goal("Pick")

    def _on_place_goal(self, goal_request: Place.Goal) -> GoalResponse:
        """Place의 기본 요청 형식을 확인하고 단일 실행 자리를 예약한다."""
        if goal_request.target_type not in (
            Place.Goal.TARGET_HOLE,
            Place.Goal.TARGET_NG_TRAY,
            Place.Goal.TARGET_SHELF_SLOT,
            Place.Goal.TARGET_JIG,
        ):
            return GoalResponse.REJECT
        return self._reserve_motion_goal("Place")

    def _on_go_pose_cancel(self, goal_handle) -> CancelResponse:
        """GoPose 취소 요청을 받아 실행 콜백이 정지 처리하도록 한다."""
        del goal_handle
        return CancelResponse.ACCEPT

    def _go_pose_precheck(self) -> int:
        """이동 전에 통신·E-Stop·제어기 오류를 검사한다."""
        if self.state_bridge.soft_estop:
            return ResultCode.SOFT_ESTOP

        state = self.state_bridge.latest
        if (
            state is None
            or time.monotonic() - state.received_at > self._state_timeout_s
        ):
            return ResultCode.ROBOT_FAULT
        if state.estop or state.main_error != 0 or state.sub_error != 0:
            return ResultCode.ROBOT_FAULT
        return ResultCode.OK

    def _execute_go_pose(self, goal_handle) -> GoPose.Result:
        """교시 자세 검증 후 준비된 경우에만 Motion 계층에 실행을 맡긴다."""
        result = GoPose.Result()
        pose_name = str(goal_handle.request.pose_name).strip()
        try:
            if goal_handle.is_cancel_requested:
                goal_handle.canceled()
                result.code = ResultCode.CANCELED
                return result

            # 상태 조회나 Command Server 호출 전에 설정 누락을 먼저 거부한다.
            self.motion.point(pose_name)

            precheck = self._go_pose_precheck()
            if precheck != ResultCode.OK:
                goal_handle.abort()
                result.code = precheck
                self.get_logger().warn(
                    f"GoPose({pose_name}) 안전 검사 실패: code={precheck}"
                )
                return result

            feedback = GoPose.Feedback()
            feedback.stage = "moving"
            feedback.progress = 0.0
            goal_handle.publish_feedback(feedback)

            self.motion.move_named(
                pose_name,
                stop_requested=lambda: (
                    goal_handle.is_cancel_requested
                    or self._go_pose_precheck() != ResultCode.OK
                ),
            )

            if goal_handle.is_cancel_requested:
                self.motion.stop()
                goal_handle.canceled()
                result.code = ResultCode.CANCELED
                return result
            if self.state_bridge.soft_estop:
                self.motion.stop()
                goal_handle.abort()
                result.code = ResultCode.SOFT_ESTOP
                return result

            feedback.progress = 1.0
            goal_handle.publish_feedback(feedback)
            goal_handle.succeed()
            result.code = ResultCode.OK
            return result
        except SafetyError as exc:
            self.get_logger().warn(f"GoPose({pose_name}) 실행 거부: {exc}")
            goal_handle.abort()
            result.code = ResultCode.MOTION_FAILED
            return result
        except MotionInterrupted as exc:
            self.get_logger().warn(f"GoPose({pose_name}) 이동 중단: {exc}")
            if self.state_bridge.soft_estop:
                goal_handle.abort()
                result.code = ResultCode.SOFT_ESTOP
            elif goal_handle.is_cancel_requested:
                goal_handle.canceled()
                result.code = ResultCode.CANCELED
            else:
                goal_handle.abort()
                result.code = ResultCode.ROBOT_FAULT
            return result
        except CommandError as exc:
            self.get_logger().error(f"GoPose({pose_name}) 명령 실패: {exc}")
            goal_handle.abort()
            result.code = ResultCode.MOTION_FAILED
            return result
        except Exception as exc:
            self.get_logger().error(
                f"GoPose({pose_name}) 예상하지 못한 오류: {exc}"
            )
            goal_handle.abort()
            result.code = ResultCode.MOTION_FAILED
            return result
        finally:
            with self._goal_lock:
                self._goal_reserved = False

    @staticmethod
    def _unknown_grip(msg) -> None:
        msg.width_mm = 0.0
        msg.state = UNKNOWN
        msg.verified = False

    # ---------------- Pick·Place 실행 (D09 5.3·5.4) ----------------
    def _stop_requested(self, goal_handle) -> bool:
        """이동 중 매 주기 확인: 취소·화면 E-STOP·물리 E-STOP·제어기 오류·상태 끊김."""
        return goal_handle.is_cancel_requested or self._go_pose_precheck() != ResultCode.OK

    def _ensure_gripper_active(self) -> None:
        """노드가 켜진 뒤 첫 그리퍼 동작 전에 ActGripper(1,1)로 활성화한다 (D09 6.1)."""
        if self._gripper_activated or self.gripper.dry_run:
            return
        self.gripper.activate()
        self._gripper_activated = True

    def _run_stage(self, goal_handle, feedback, stage: str, steps, label: str) -> None:
        """단계 이름을 피드백으로 알리고 그 단계의 직선 이동을 차례로 실행한다."""
        feedback.stage = stage
        goal_handle.publish_feedback(feedback)
        for index, step in enumerate(steps, start=1):
            if self._stop_requested(goal_handle):
                raise MotionInterrupted(f"{label} {stage} 시작 전 정지 요청")
            self.get_logger().info(f"{label}[{stage}] {index}/{len(steps)} {step.label}")
            self.motion.move_linear(
                f"{label}_{stage}_{index}",
                step.target,
                step.speed_pct,
                stop_requested=lambda: self._stop_requested(goal_handle),
            )

    def _read_grip(self, msg) -> None:
        """그리퍼 간격을 읽어 결과 메시지와 /robot/status 에 넣는다."""
        reading = self.gripper.read_state()
        msg.width_mm = reading.width_mm
        msg.state = reading.state
        msg.verified = reading.verified
        self.state_bridge.set_grip(reading.width_mm, reading.state, reading.verified)

    def _finish_failure(self, goal_handle, result, label: str, exc: Exception) -> None:
        """예외를 D07 결과 코드로 바꾸고 goal 을 끝낸다. 움직이던 중이면 정지 명령을 보낸다."""
        if isinstance(exc, (PickPlaceConfigError, SafetyError)):
            self.get_logger().warn(f"{label} 실행 거부/중단: {exc}")
            result.code = ResultCode.MOTION_FAILED
        elif isinstance(exc, MotionInterrupted):
            self.get_logger().warn(f"{label} 이동 중단: {exc}")
            self.motion.stop()
            if self.state_bridge.soft_estop:
                result.code = ResultCode.SOFT_ESTOP
            elif goal_handle.is_cancel_requested:
                goal_handle.canceled()
                result.code = ResultCode.CANCELED
                return
            else:
                result.code = ResultCode.ROBOT_FAULT
        elif isinstance(exc, GripperError):
            self.get_logger().error(f"{label} 그리퍼 시간 초과/통신 실패: {exc}")
            self.motion.stop()
            result.code = ResultCode.NODE_TIMEOUT
        elif isinstance(exc, CommandError):
            self.get_logger().error(f"{label} 명령 실패: {exc}")
            self.motion.stop()
            result.code = ResultCode.MOTION_FAILED
        else:
            self.get_logger().error(f"{label} 예상하지 못한 오류: {exc}")
            self.motion.stop()
            result.code = ResultCode.MOTION_FAILED
        goal_handle.abort()

    # ---------------- 고정 자세 Pick·Place ----------------
    def _taught_pair(self, above: str, point: str) -> bool:
        """위 자세(poses_deg)와 점(taught_points_mm)이 둘 다 있으면 True."""
        return above in self.motion.configured_pose_names and point in self._taught_points

    def _log_taught_ready(self) -> None:
        """시작할 때 고정 자세로 갈 수 있는 자리와 구멍을 알려 준다."""
        slots = sorted(
            {name[len("SLOT_PICK_"):] for name in self._taught_points if name.startswith("SLOT_PICK_")
             and self._taught_pair("SLOT_ABOVE_" + name[len("SLOT_PICK_"):], name)},
            key=lambda s: (len(s), s))
        holes = sorted(
            int(name[len("HOLE_PLACE_"):]) for name in self._taught_points
            if name.startswith("HOLE_PLACE_") and name[len("HOLE_PLACE_"):].isdigit()
            and self._taught_pair("HOLE_ABOVE_" + name[len("HOLE_PLACE_"):], name))
        if slots or holes:
            self.get_logger().info(
                f"고정 자세 Pick 가능 자리: {', '.join(slots) or '없음'} / "
                f"Place 가능 hole_index: {', '.join(str(h) for h in holes) or '없음'}")
        # 상자 꺼내기·지그에 놓기 (12-02 추가): 교시가 끝난 짝만 알린다.
        # 짝이 없으면 상자 Pick·Place 는 208 로 끝난다
        boxes = sorted(
            name[len("BOX_PICK_"):] for name in self._taught_points if name.startswith("BOX_PICK_")
            and self._taught_pair("BOX_ABOVE_" + name[len("BOX_PICK_"):], name))
        jigs = sorted(
            name for name in self._taught_points if name.startswith("JIG_PLACE")
            and self._taught_pair("JIG_ABOVE" + name[len("JIG_PLACE"):], name))
        self.get_logger().info(
            "고정 자세 상자 꺼내기 가능 종류: "
            f"{', '.join(boxes) or '없음 (BOX_ABOVE_·BOX_PICK_ 교시 전)'} / "
            f"지그 놓기: {', '.join(jigs) or '없음 (JIG_ABOVE·JIG_PLACE 교시 전)'}")

    def _taught_vertical(self, above_name: str, point_name: str,
                         stage_down: str, stage_up: str, slow_zone_mm: Optional[float] = None):
        """위 자세에 도착한 뒤 부른다. 지금 TCP 에서 목표 점까지 수직 하강·상승 목록을 만든다.

        [인자] slow_zone_mm: 목표 위 느린 구간 (mm). None 이면 heights.slow_zone_mm.
               상자는 box_slow_zone_mm 를 넘긴다 (12-02 추가)
        """
        require_taught_speeds(self._pick_place_config)
        point = self._taught_points[point_name]
        if self.motion.dry_run:
            # dry-run 은 위 자세로 실제로 가지 않으므로 지금 손목 방향과 점의 x, y 로 위 자세를 가정한다
            now = self.motion.current_tcp()
            above = PoseMM(point[0], point[1], point[2] + 150.0, now.rx, now.ry, now.rz)
            self.get_logger().info(f"[dry-run] {above_name} TCP 를 점 위 150 mm 로 가정해 계획합니다")
        else:
            above = self.motion.current_tcp()
        cfg = self._pick_place_config
        slow = cfg.slow_zone_m * 1000.0 if slow_zone_mm is None else float(slow_zone_mm)
        return plan_vertical(
            above, point,
            slow_zone_mm=slow, v_fast=cfg.v_fast, v_slow=cfg.v_slow,
            stage_down=stage_down, stage_up=stage_up, check_xy=not self.motion.dry_run)

    def _move_to_above(self, goal_handle, feedback, stage: str, above_name: str, label: str) -> None:
        """단계 이름을 알리고 교시한 위 자세로 MoveJ 한다."""
        feedback.stage = stage
        goal_handle.publish_feedback(feedback)
        if self._stop_requested(goal_handle):
            raise MotionInterrupted(f"{label} {stage} 시작 전 정지 요청")
        self.get_logger().info(f"{label}[{stage}] MoveJ {above_name}")
        self.motion.move_named(above_name, stop_requested=lambda: self._stop_requested(goal_handle))

    def _execute_taught_pick(self, goal_handle, result, slot_id: str) -> Pick.Result:
        """고정 자세 Pick: 위 자세 MoveJ → 수직 하강 → 닫기 → 수직 상승 → 간격 확인."""
        goal = goal_handle.request
        label = "Pick"
        above_name, point_name = slot_taught_names(slot_id)
        self.get_logger().info(
            f"Pick 시작(고정 자세): slot={slot_id} item={goal.item_code or '-'} "
            f"{above_name} → {point_name} {self._taught_points[point_name]} mm")
        feedback = Pick.Feedback()

        self._ensure_gripper_active()
        self.gripper.open()
        self._move_to_above(goal_handle, feedback, "approach", above_name, label)
        down, up = self._taught_vertical(above_name, point_name, "descend", "lift")
        self._run_stage(goal_handle, feedback, "descend", down, label)

        feedback.stage = "close"
        goal_handle.publish_feedback(feedback)
        if self._stop_requested(goal_handle):
            raise MotionInterrupted("Pick close 전 정지 요청")
        self.gripper.close()

        self._run_stage(goal_handle, feedback, "lift", up, label)
        self._read_grip(result.grip)  # 검사 지점 ① 집은 직후 위

        result.code = pick_result_code(result.grip.state, result.grip.verified)
        if result.code == ResultCode.OK:
            goal_handle.succeed()
        else:
            goal_handle.abort()
        self.get_logger().info(
            f"Pick 끝(고정 자세): code={result.code}, 간격 {result.grip.width_mm:.1f} mm, "
            f"state={result.grip.state}, verified={result.grip.verified}")
        return result

    def _execute_taught_place(self, goal_handle, result, hole_index: int) -> Place.Result:
        """고정 자세 Place: 위 자세 MoveJ → 간격 확인 → 수직 하강 → 열기 → 수직 상승."""
        label = "Place"
        above_name, point_name = hole_taught_names(hole_index)
        self.get_logger().info(
            f"Place 시작(고정 자세): hole_index={hole_index} "
            f"{above_name} → {point_name} {self._taught_points[point_name]} mm")
        feedback = Place.Feedback()

        self._move_to_above(goal_handle, feedback, "transit", above_name, label)

        # 검사 지점 ③ 구멍 위: 블록이 없으면 내려가지 않는다 (D09 5.4, 203)
        feedback.stage = "above_target"
        goal_handle.publish_feedback(feedback)
        self._read_grip(result.grip_above_target)
        if result.grip_above_target.verified and result.grip_above_target.state == EMPTY:
            self.get_logger().error("Place: 목표 위에서 그리퍼가 비어 있음 → 203 DROPPED_UNKNOWN")
            goal_handle.abort()
            result.code = ResultCode.DROPPED_UNKNOWN
            return result

        down, up = self._taught_vertical(above_name, point_name, "descend", "retreat")
        self._run_stage(goal_handle, feedback, "descend", down, label)

        feedback.stage = "release"
        goal_handle.publish_feedback(feedback)
        if self._stop_requested(goal_handle):
            raise MotionInterrupted("Place release 전 정지 요청")
        self._ensure_gripper_active()
        partial = self._release_partial_pct
        if partial is not None:
            # 놓는 점에서는 조금만 열어 손가락이 옆 블록·구멍 벽을 덜 건드리게 한다
            self.get_logger().info(f"Place[release] 그리퍼 {partial}% 로 조금 열기")
            self.gripper.move_percent(partial)
        else:
            self.gripper.open()

        self._run_stage(goal_handle, feedback, "retreat", up, label)
        if partial is not None:
            # 위 자세 높이로 올라온 뒤 완전히 연다
            if self._stop_requested(goal_handle):
                raise MotionInterrupted("Place 완전 열기 전 정지 요청")
            self.get_logger().info("Place[retreat] 위 자세에서 그리퍼 완전히 열기")
            self.gripper.open()
        goal_handle.succeed()
        result.code = ResultCode.OK
        self.get_logger().info("Place 끝(고정 자세): code=0")
        return result

    # ---------------- 상자 꺼내기·지그에 놓기 (고정 자세, 12-02 추가) ----------------
    def _box_wall_for(self, expected_width_mm: float) -> Optional[float]:
        """간격 판정에 쓸 벽 두께 (mm).

        Goal 의 expected_width_mm 가 0보다 크면 그 값, 아니면 boxes.yaml 값 (없으면 None).
        """
        value = float(expected_width_mm)
        return value if value > 0.0 else self._box_wall_mm

    def _read_box_grip(self, msg, wall_mm: Optional[float]) -> None:
        """그리퍼 간격을 읽어 상자 벽 기준으로 판정하고 결과 메시지와 /robot/status 에 넣는다.

        [!] gripper.read_state() 의 판정은 블록(25 mm) 기준이라 상자 손잡이(8 mm)를 맞게 가리지
            못한다. 간격 값만 쓰고 판정은 motions.box_grip_state 로 다시 한다.
        """
        reading = self.gripper.read_state()
        state = box_grip_state(reading.width_mm, reading.verified, wall_mm,
                               self._closed_width_mm, self._box_width_tolerance_mm)
        msg.width_mm = reading.width_mm
        msg.state = state
        msg.verified = reading.verified
        self.state_bridge.set_grip(reading.width_mm, state, reading.verified)

    def _execute_taught_box_pick(self, goal_handle, result) -> Pick.Result:
        """상자 꺼내기 (고정 자세).

        BOX_ABOVE_<종류> MoveJ → 수직 하강 → 닫기 → 천천히 상승 → 간격 확인.

        [호출] _execute_pick (source_type == SOURCE_BOX). 예외는 _execute_pick 이 결과 코드로
               바꾼다.
        [순서] 1) 상자 종류(goal.item_code)로 이름을 만든다. 교시 짝이 없으면 움직이지 않고 208
               2) 그리퍼를 연다 → 위 자세로 MoveJ (stage approach)
               3) 벽을 잡는 점까지 수직 하강 (stage descend). 느린 구간은 box_slow_zone_mm
               4) 닫기 (stage close) → 위 자세 높이로 수직 상승 (stage lift, 벽이 다 빠질 때까지
                  느리게)
               5) 간격을 상자 벽 기준으로 판정 → 0 / 103 / 104 (C 가 103·104 를 204 K3 로 바꾼다)
        [주의] 상자는 대기 자리 테이프 두 변에 붙여 늘 같은 자리·방향에 있어야 한다 (교시 좌표
               전제).
        """
        goal = goal_handle.request
        label = "Pick(상자)"
        box_type = str(goal.item_code).strip().upper()
        above_name, point_name = box_taught_names(box_type)
        if not self._taught_pair(above_name, point_name):
            raise PickPlaceConfigError(
                f"상자 꺼내기 교시 좌표가 없습니다: cell.yaml poses_deg.{above_name} 와 "
                f"taught_points_mm.{point_name} 를 채워야 합니다")
        wall_mm = self._box_wall_for(goal.expected_width_mm)
        self.get_logger().info(
            f"{label} 시작(고정 자세): {box_type} {above_name} → {point_name} "
            f"{self._taught_points[point_name]} mm, "
            f"벽 두께 {wall_mm if wall_mm is not None else '-'} mm")
        feedback = Pick.Feedback()
        slow_zone = box_slow_zone_mm(self._pick_place_config)

        self._ensure_gripper_active()
        self.gripper.open()
        self._move_to_above(goal_handle, feedback, "approach", above_name, label)
        down, up = self._taught_vertical(above_name, point_name, "descend", "lift", slow_zone)
        self._run_stage(goal_handle, feedback, "descend", down, label)

        feedback.stage = "close"
        goal_handle.publish_feedback(feedback)
        if self._stop_requested(goal_handle):
            raise MotionInterrupted(f"{label} close 전 정지 요청")
        self.gripper.close()
        # 닫은 뒤부터는 상자를 들고 있다고 본다. 빈손(103)으로 판정되면 아래에서 지운다
        self._held_box_type = box_type

        self._run_stage(goal_handle, feedback, "lift", up, label)
        self._read_box_grip(result.grip, wall_mm)  # 검사 지점 ① 들어 올린 직후 위

        result.code = pick_result_code(result.grip.state, result.grip.verified)
        if result.code == ResultCode.EMPTY_GRASP:
            self._held_box_type = None
        if result.code == ResultCode.OK:
            goal_handle.succeed()
        else:
            goal_handle.abort()
        self.get_logger().info(
            f"{label} 끝(고정 자세): code={result.code}, 간격 {result.grip.width_mm:.1f} mm, "
            f"state={result.grip.state}, verified={result.grip.verified}")
        return result

    def _jig_pair(self) -> Tuple[str, str]:
        """지그의 (위 자세, 놓는 점) 이름.

        종류 전용 → 공용 순서로 교시된 짝을 찾는다. 없으면 PickPlaceConfigError (208).
        """
        candidates = jig_taught_candidates(self._held_box_type)
        for above_name, point_name in candidates:
            if self._taught_pair(above_name, point_name):
                return above_name, point_name
        names = " 또는 ".join(f"{above}·{point}" for above, point in candidates)
        raise PickPlaceConfigError(
            "지그 놓기 교시 좌표가 없습니다: "
            f"cell.yaml poses_deg·taught_points_mm 에 {names} 를 채워야 합니다")

    def _execute_taught_box_place(self, goal_handle, result) -> Place.Result:
        """지그에 놓기 (고정 자세).

        (TRANSIT) → JIG_ABOVE MoveJ → 간격 확인 → 천천히 하강 → 열기 → 상승.

        [호출] _execute_place (target_type == TARGET_JIG). 예외는 _execute_place 가 결과 코드로
               바꾼다.
        [순서] 1) 지그 짝 이름을 찾는다 (바로 전 Pick 의 상자 종류 전용 → 공용). 없으면 움직이지
                  않고 208
               2) cell.yaml 에 TRANSIT 이 있으면 먼저 MoveJ (보관 쪽 → 작업대, 블록과 같은 길),
                  그 뒤 지그 위 자세로 MoveJ (stage transit)
               3) 검사 지점 ③: 간격이 빈손이면 내려가지 않고 203 (stage above_target)
               4) 놓는 점까지 수직 하강 (stage descend, 느린 구간 box_slow_zone_mm)
               5) 그리퍼 열기 (stage release). release_partial_percent 가 있으면 조금만 열고
                  위 자세 높이로 올라온 뒤 다 연다 (블록 고정 자세 Place 와 같다)
        """
        goal = goal_handle.request
        label = "Place(지그)"
        above_name, point_name = self._jig_pair()
        wall_mm = self._box_wall_for(goal.expected_width_mm)
        self.get_logger().info(
            f"{label} 시작(고정 자세): 상자 {self._held_box_type or '-'} "
            f"{above_name} → {point_name} {self._taught_points[point_name]} mm")
        feedback = Place.Feedback()
        slow_zone = box_slow_zone_mm(self._pick_place_config)

        if "TRANSIT" in self.motion.configured_pose_names:
            self._move_to_above(goal_handle, feedback, "transit", "TRANSIT", label)
        self._move_to_above(goal_handle, feedback, "transit", above_name, label)

        # 검사 지점 ③ 지그 위: 상자를 놓쳤으면 내려가지 않는다 (D09 5.4, 203)
        feedback.stage = "above_target"
        goal_handle.publish_feedback(feedback)
        self._read_box_grip(result.grip_above_target, wall_mm)
        if result.grip_above_target.verified and result.grip_above_target.state == EMPTY:
            self.get_logger().error(
                f"{label}: 지그 위에서 그리퍼가 비어 있음 → 203 DROPPED_UNKNOWN")
            self._held_box_type = None
            goal_handle.abort()
            result.code = ResultCode.DROPPED_UNKNOWN
            return result

        down, up = self._taught_vertical(above_name, point_name, "descend", "retreat", slow_zone)
        self._run_stage(goal_handle, feedback, "descend", down, label)

        feedback.stage = "release"
        goal_handle.publish_feedback(feedback)
        if self._stop_requested(goal_handle):
            raise MotionInterrupted(f"{label} release 전 정지 요청")
        self._ensure_gripper_active()
        partial = self._release_partial_pct
        if partial is not None:
            self.get_logger().info(f"{label}[release] 그리퍼 {partial}% 로 조금 열기")
            self.gripper.move_percent(partial)
        else:
            self.gripper.open()
        self._held_box_type = None  # 연 뒤에는 상자가 지그 위에 있다

        self._run_stage(goal_handle, feedback, "retreat", up, label)
        if partial is not None:
            if self._stop_requested(goal_handle):
                raise MotionInterrupted(f"{label} 완전 열기 전 정지 요청")
            self.get_logger().info(f"{label}[retreat] 위 자세에서 그리퍼 완전히 열기")
            self.gripper.open()
        goal_handle.succeed()
        result.code = ResultCode.OK
        self.get_logger().info(f"{label} 끝(고정 자세): code=0")
        return result

    @staticmethod
    def _is_zero_position(position) -> bool:
        return position.x == 0.0 and position.y == 0.0 and position.z == 0.0

    def _execute_pick(self, goal_handle) -> Pick.Result:
        """approach → descend → close → lift (D09 5.3)."""
        result = Pick.Result()
        self._unknown_grip(result.grip)
        goal = goal_handle.request
        label = "Pick"
        try:
            if goal_handle.is_cancel_requested:
                goal_handle.canceled()
                result.code = ResultCode.CANCELED
                return result
            # 설정 누락과 요청 형식은 상태 조회·명령 전에 먼저 거부한다
            self.motion.require_ready()
            precheck = self._go_pose_precheck()
            if precheck != ResultCode.OK:
                goal_handle.abort()
                result.code = precheck
                return result

            # 상자 꺼내기는 늘 고정 자세(BOX_ABOVE_·BOX_PICK_)로 간다. top_pose 는 쓰지 않는다
            # (12-02 추가)
            if int(goal.source_type) == Pick.Goal.SOURCE_BOX:
                return self._execute_taught_box_pick(goal_handle, result)

            # top_pose 를 비워 보내면 고정 자세로 간다. 카메라가 top_pose 를 주면 아래 좌표 방식 그대로다.
            if (int(goal.source_type) == Pick.Goal.SOURCE_SLOT and str(goal.slot_id).strip()
                    and self._is_zero_position(goal.top_pose.position)):
                slot_id = str(goal.slot_id).strip().upper()
                above_name, point_name = slot_taught_names(slot_id)
                if self._taught_pair(above_name, point_name):
                    return self._execute_taught_pick(goal_handle, result, slot_id)

            position = goal.top_pose.position
            if self._is_zero_position(position):
                # 비어 있는 top_pose 로 (0, 0, 0) 에 가지 않게 막는다
                raise PickPlaceConfigError(
                    "top_pose 가 비어 있습니다. 고정 자세로 하려면 cell.yaml 에 "
                    f"SLOT_ABOVE_<slot_id>·SLOT_PICK_<slot_id> 가 있어야 합니다 (slot_id={goal.slot_id!r})")
            plan = plan_pick(
                self._pick_place_config,
                source_type=int(goal.source_type),
                item_code=goal.item_code,
                top_xyz_m=(position.x, position.y, position.z),
                grasp_yaw_rad=float(goal.grasp_yaw),
                current=self.motion.current_tcp(),
            )
            self.get_logger().info(
                f"Pick 시작: {goal.item_code} source={goal.source_type} slot={goal.slot_id} "
                f"hole={goal.hole_index} 윗면=({position.x:.3f}, {position.y:.3f}, {position.z:.3f}) m"
            )
            feedback = Pick.Feedback()

            self._ensure_gripper_active()
            self.gripper.open()  # D09 5.3: approach 단계에서 연다 (C 는 따로 열지 않는다)
            self._run_stage(goal_handle, feedback, "approach", plan["approach"], label)
            self._run_stage(goal_handle, feedback, "descend", plan["descend"], label)

            feedback.stage = "close"
            goal_handle.publish_feedback(feedback)
            if self._stop_requested(goal_handle):
                raise MotionInterrupted("Pick close 전 정지 요청")
            self.gripper.close()

            self._run_stage(goal_handle, feedback, "lift", plan["lift"], label)
            self._read_grip(result.grip)  # 검사 지점 ① 집은 직후 위

            result.code = pick_result_code(result.grip.state, result.grip.verified)
            if result.code == ResultCode.OK:
                goal_handle.succeed()
            else:
                goal_handle.abort()
            self.get_logger().info(
                f"Pick 끝: code={result.code}, 간격 {result.grip.width_mm:.1f} mm, "
                f"state={result.grip.state}, verified={result.grip.verified}"
            )
            return result
        except Exception as exc:  # noqa: BLE001 - 결과 코드로 바꿔 C 에 돌려준다
            self._finish_failure(goal_handle, result, label, exc)
            return result
        finally:
            with self._goal_lock:
                self._goal_reserved = False

    def _execute_place(self, goal_handle) -> Place.Result:
        """transit → above_target → descend → release → retreat (D09 5.4)."""
        result = Place.Result()
        self._unknown_grip(result.grip_above_target)
        goal = goal_handle.request
        label = "Place"
        try:
            if goal_handle.is_cancel_requested:
                goal_handle.canceled()
                result.code = ResultCode.CANCELED
                return result
            self.motion.require_ready()
            precheck = self._go_pose_precheck()
            if precheck != ResultCode.OK:
                goal_handle.abort()
                result.code = precheck
                return result

            # 지그에 놓기는 늘 고정 자세(JIG_ABOVE·JIG_PLACE)로 간다 (12-02 추가)
            if int(goal.target_type) == Place.Goal.TARGET_JIG:
                return self._execute_taught_box_place(goal_handle, result)

            # target_pose 를 비워 보내면 고정 자세로 간다. 좌표를 주면 아래 좌표 방식 그대로다.
            if (int(goal.target_type) == Place.Goal.TARGET_HOLE and int(goal.hole_index) >= 0
                    and self._is_zero_position(goal.target_pose.position)):
                above_name, point_name = hole_taught_names(int(goal.hole_index))
                if self._taught_pair(above_name, point_name):
                    return self._execute_taught_place(goal_handle, result, int(goal.hole_index))

            position = goal.target_pose.position
            if (int(goal.target_type) != Place.Goal.TARGET_NG_TRAY
                    and self._is_zero_position(position)):
                # 비어 있는 target_pose 로 (0, 0, 0) 에 가지 않게 막는다
                raise PickPlaceConfigError(
                    "target_pose 가 비어 있습니다. 고정 자세로 하려면 cell.yaml 에 "
                    f"HOLE_ABOVE_<n>·HOLE_PLACE_<n> 가 있어야 합니다 (hole_index={goal.hole_index})")
            plan = plan_place(
                self._pick_place_config,
                target_type=int(goal.target_type),
                target_xyz_m=(position.x, position.y, position.z),
                hole_yaw_rad=float(goal.yaw),
                current=self.motion.current_tcp(),
            )
            self.get_logger().info(
                f"Place 시작: target={goal.target_type} hole={goal.hole_index} slot={goal.slot_id} "
                f"목표=({position.x:.3f}, {position.y:.3f}, {position.z:.3f}) m"
            )
            feedback = Place.Feedback()

            self._run_stage(goal_handle, feedback, "transit", plan["transit"], label)
            self._run_stage(goal_handle, feedback, "above_target", plan["above_target"], label)

            # 검사 지점 ③ 구멍 위: 간격이 닫혀 있으면(블록 없음) 내려가지 않는다 (T5, 203)
            self._read_grip(result.grip_above_target)
            if result.grip_above_target.verified and result.grip_above_target.state == EMPTY:
                self.get_logger().error("Place: 목표 위에서 그리퍼가 비어 있음 → 203 DROPPED_UNKNOWN")
                self.motion.stop()
                goal_handle.abort()
                result.code = ResultCode.DROPPED_UNKNOWN
                return result

            self._run_stage(goal_handle, feedback, "descend", plan["descend"], label)

            feedback.stage = "release"
            goal_handle.publish_feedback(feedback)
            if self._stop_requested(goal_handle):
                raise MotionInterrupted("Place release 전 정지 요청")
            self._ensure_gripper_active()
            self.gripper.open()

            self._run_stage(goal_handle, feedback, "retreat", plan["retreat"], label)
            goal_handle.succeed()
            result.code = ResultCode.OK
            self.get_logger().info("Place 끝: code=0")
            return result
        except Exception as exc:  # noqa: BLE001
            self._finish_failure(goal_handle, result, label, exc)
            return result
        finally:
            with self._goal_lock:
                self._goal_reserved = False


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
