"""
==============================================================================
config.py
kitting_bringup/config 의 YAML을 읽어 SI 단위로 바꾸고, 아직 재지 않은 값(null)을 찾는다.

노드는 시작할 때 load_config() 를 한 번 부르고, 그 뒤로는 여기서 만든 객체만 읽는다.
실행 중에 YAML을 고쳐도 노드를 다시 켜야 반영된다 (D06 6절).

[설정] cell.yaml(관리 B), gripper.yaml(관리 B): 모든 키
       boxes.yaml(관리 D): 구멍의 seated_top_mm (재집기 깊이, D09 5.3)
       products.yaml(관리 D): item_code → size (grip_depth_mm 고르기)
       task.yaml(관리 C): timeouts_s 의 go_pose, pick, place (액션 시간 제한, D09 3.4)
[사용] cfg = load_config("/path/to/kitting_bringup/config")
       cfg.null_keys                       # 시작할 때 경고로 낼 목록
       missing_for_go_pose(cfg, "HOME")    # 비어 있지 않으면 그 액션은 208
[근거] D09 9절 (9.1 cell.yaml, 9.2 gripper.yaml), D06 6절, CONVENTIONS 3절,
       시험 RT-7 (null 키 경고, 그 값이 필요한 액션은 208)
[!] YAML 키는 _mm, _deg, _s 로 끝나고, 이 파일이 읽을 때 한 번만 m, rad, s 로 바꾼다
    (변환 함수는 pose_conv.py 것을 쓴다). 그래서 이 파일의 속성 이름은 _m, _rad 로 끝난다.
[!] null 은 None 으로 남긴다. 0이나 다른 값으로 바꾸지 않는다. 0으로 바꾸면 재지 않은
    위치로 로봇이 움직일 수 있기 때문이다.
[설계서와의 차이]
    1) D09 2.2 모듈 표에 없는 파일이다 (표는 node.py 가 설정을 읽는다고 적음). 설정
       해석을 ROS 없이 시험하려고(RT-7) 나눴다 (제안).
    2) D09 9.1에 없는 cell.yaml 키를 읽는다. 목록과 이유는 cell.yaml 머리말에 있다:
       robot.joint_limits_deg, arrive_consecutive, grip_poll_period_s, stop_command,
       stop_confirm_timeout_s, action_timeout_margin_s, protective_stop_codes,
       place_yaw_offset_deg, tcp.camera_axis, moveit.*, collision_objects[].yaw_deg,
       gripper.yaml 의 done_grace_s.
    3) task.yaml 의 시간 제한을 읽는다. D09 2.1의 설정 목록에는 없지만 D09 3.4가
       '액션의 시간 제한(D06 5.3)'을 쓰고, 그 값이 task.yaml 에 있다. 같은 숫자를
       cell.yaml 에 한 번 더 적지 않기 위해서다 (제안).
==============================================================================
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

import yaml

from kitting_motion.codes import SAFE_LIFT, PickSource, PlaceTarget
from kitting_motion.pose_conv import SIDE_VECTORS, deg_to_rad, mm_to_m

#: 읽는 파일 이름
CELL_FILE = "cell.yaml"
GRIPPER_FILE = "gripper.yaml"
BOXES_FILE = "boxes.yaml"
PRODUCTS_FILE = "products.yaml"
TASK_FILE = "task.yaml"

#: 품목 크기와 구멍 크기에 쓸 수 있는 값 (D07 2절)
SIZES = ("1x1", "1x2", "2x2")


class ConfigError(Exception):
    """설정 파일이 없거나 형식이 틀릴 때 낸다. 노드는 이 예외로 시작을 멈춘다.

    [주의] null(실측 전 값)은 오류가 아니다. 노드는 켜지고 경고만 낸다 (D09 9절).
    """


# ---------------- 설정 객체 ----------------
@dataclass(frozen=True)
class RobotCfg:
    """cell.yaml robot (D09 9.1)."""

    #: SetSpeed 에 넣는 전체 속도 비율 (%). 범위 1 ~ 100 (default: 10, D06 8절 1번)
    speed_scale_percent: int
    #: MoveJ 속도 (%). SetSpeed 비율이 한 번 더 곱해진다 (default: 30)
    v_movej: int
    #: 접근·후퇴 MoveL 속도 (%) (default: 20)
    v_movel_fast: int
    #: 내리기·끼우기 MoveL 속도 (%) (default: 5)
    v_movel_slow: int
    #: 이동 명령의 tool 번호. 1 = TCP (default: 1)
    tool_num: int
    #: 이동 명령의 user 번호. 0 = 베이스 (default: 0)
    user_num: int
    #: URDF에 적힌 관절 이름 6개. /joint_states 의 name 이 된다 (D09 8.2)
    joint_names: tuple[str, ...]
    #: 관절 한계 (rad) 6쌍 (아래, 위). YAML은 joint_limits_deg. URDF에서 옮기기 전에는 None
    joint_limits_rad: tuple[tuple[float, float], ...] | None
    #: 관절 한계에서 이만큼 안쪽이면 JOINT_LIMIT (rad). YAML은 joint_limit_margin_deg (5)
    joint_limit_margin_rad: float
    #: J6 기준 각도 (rad). YAML은 j6_ref_deg. 미정이라 None (D09 11절 8번)
    j6_ref_rad: float | None
    #: 도착 판정: 관절마다 허용 오차 (rad). YAML은 arrive_tol.joint_deg (0.5)
    arrive_joint_rad: float
    #: 도착 판정: 위치 허용 오차 (m). YAML은 arrive_tol.pos_mm (1.0)
    arrive_pos_m: float
    #: 도착 판정: 자세 허용 오차 (rad). YAML은 arrive_tol.rot_deg (1.0)
    arrive_rot_rad: float
    #: 도착 판정: robot_motion_done 이 연속으로 1이어야 하는 횟수 (default: 3, D09 3.4)
    arrive_consecutive: int
    #: 명령 응답을 기다리는 시간 (s). 넘으면 206 (default: 2.0, D09 8.3)
    cmd_timeout_s: float
    #: /nonrt_state_data 가 이 시간 넘게 안 오면 connected = false (s) (default: 0.5, D09 8.1)
    state_timeout_s: float
    #: 액션이 없을 때 그리퍼 간격을 다시 읽는 간격 (s) (default: 1.0, D09 8.1)
    grip_poll_period_s: float
    #: 정지 명령 이름. 실물 이름은 미정이라 설정으로 둔다 (D09 11절 3번, D07 9절 4번)
    stop_command: str | None
    #: 정지 명령 뒤 멈춘 것을 확인하려고 기다리는 최대 시간 (s) (default: 3.0)
    stop_confirm_timeout_s: float
    #: C의 시간 제한보다 이만큼 먼저 208로 끝낸다 (s) (default: 2.0)
    action_timeout_margin_s: float
    #: 보호 정지로 볼 (main, sub) 오류 코드 쌍. 미정이라 None (D09 11절 7번)
    protective_stop_codes: tuple[tuple[int, int], ...] | None
    #: Place 의 yaw(구멍 긴 축)에 더해 닫히는 방향을 만드는 각 (rad). YAML은 _deg (90)
    place_yaw_offset_rad: float


@dataclass(frozen=True)
class TcpCfg:
    """cell.yaml tcp. 컨트롤러 Tool 1과 같은 값이다 (D06 2.5, D13 5절)."""

    #: 손목 끝 링크 이름. 미정이라 None (D09 11절 4번)
    parent_link: str | None
    #: 손목 끝 링크에서 본 tcp 위치 (m). YAML은 xyz_mm. 실측 전 성분은 None
    xyz_m: tuple[float | None, float | None, float | None]
    #: 손목 끝 링크에서 본 tcp 방향 (rad, 컨트롤러와 같은 오일러 순서). YAML은 rpy_deg
    rpy_rad: tuple[float, float, float]
    #: tcp 좌표에서 손목 카메라가 튀어나온 축 "+x" | "-x" | "+y" | "-y". 확인 전 None
    camera_axis: str | None

    @property  # @property: 괄호 없이 값처럼 읽는 함수
    def xyz_known(self) -> bool:
        """tcp 오프셋 세 성분을 모두 쟀는가."""
        return all(v is not None for v in self.xyz_m)


@dataclass(frozen=True)
class Heights:
    """cell.yaml heights (D09 5.1)."""

    #: 자리 사이 이송 높이 (m, base_link z). 실측 전 None
    safe_height_m: float | None
    #: 목표 바로 위 접근 높이 (m). YAML은 approach_mm (60)
    approach_m: float
    #: 끼울 때 느리게 내려가는 구간 (m). YAML은 slow_zone_mm (15)
    slow_zone_m: float
    #: 상자 윗판 위 손가락 끝 높이 (m). YAML은 release_above_plate_mm (3)
    release_above_plate_m: float
    #: 보관 자리로 되돌릴 때 target_pose 위 높이 (m). YAML은 release_above_slot_mm (2)
    release_above_slot_m: float
    #: NG 트레이 바닥 위 놓는 높이 (m). YAML은 release_above_ng_mm (30)
    release_above_ng_m: float


@dataclass(frozen=True)
class SlotCfg:
    """cell.yaml slots 의 한 자리 (D09 9.1, D12 3.1). 실측 전에는 None 이 남는다."""

    slot_id: str
    #: 자리 바닥 중심 (m, base_link)
    center_xy_m: tuple[float | None, float | None]
    #: 자리 바닥 높이 (m, base_link z)
    floor_z_m: float | None
    #: 손가락이 닫히는 방향 (rad). YAML은 yaw_deg (D12 3.1)
    yaw_rad: float | None
    #: 집을 때 카메라가 향할 바깥쪽 "+x" | "-x" | "+y" | "-y" (FR-306)
    camera_side: str | None


@dataclass(frozen=True)
class NgTrayCfg:
    """cell.yaml ng_tray (D12 7.2)."""

    #: 트레이 바닥 중심 (m, base_link)
    center_xy_m: tuple[float | None, float | None]
    #: 트레이 바닥 높이 (m, base_link z)
    floor_z_m: float | None

    @property
    def known(self) -> bool:
        """위치를 모두 쟀는가."""
        return self.floor_z_m is not None and all(v is not None for v in self.center_xy_m)


@dataclass(frozen=True)
class CollisionObjectCfg:
    """cell.yaml collision_objects 의 한 물체 (D09 7.4). 상자(box) 형상이다."""

    name: str
    #: 가로, 세로, 높이 (m)
    size_m: tuple[float | None, float | None, float | None]
    #: 상자 중심 (m). attach 가 없으면 base_link, 있으면 그 링크 기준
    xyz_m: tuple[float | None, float | None, float | None]
    #: z축 회전 (rad). YAML은 yaw_deg (없으면 0)
    yaw_rad: float
    #: 붙일 링크 이름. "tcp.parent_link" 는 tcp.parent_link 값으로 바뀐다. 없으면 None
    attach: str | None

    @property
    def known(self) -> bool:
        """치수와 위치를 모두 쟀는가."""
        return all(v is not None for v in self.size_m + self.xyz_m)


@dataclass(frozen=True)
class MoveItCfg:
    """cell.yaml moveit. CheckReach 가 쓰는 값이다 (D09 7절, 수치는 제안)."""

    #: SRDF의 팔 planning group 이름. 확인 전 None
    group_name: str | None
    #: IK 목표의 기준 좌표계 (default: base_link)
    base_frame: str
    #: IK 한 번의 제한 시간 (s) (default: 0.1, D09 7.3)
    ik_timeout_s: float
    #: MoveIt 서비스 응답을 기다리는 시간 (s) (default: 1.0)
    service_timeout_s: float
    #: 접근 자세 ~ 목표 자세 직선을 나누는 점의 수, 양 끝 포함 (default: 5, D09 7.3)
    line_points: int
    #: 이웃 점 사이 관절 변화 한계 (rad). YAML은 line_jump_max_deg (10)
    line_jump_max_rad: float
    #: J6 허용 범위, 기준 각도 ± 이 값 (rad). YAML은 j6_range_deg (90)
    j6_range_rad: float


@dataclass(frozen=True)
class GripperCfg:
    """gripper.yaml 전체 (D09 9.2)."""

    #: ActGripper·MoveGripper 의 그리퍼 번호 (default: 1)
    index: int
    #: 열기 위치 (%) (default: 100)
    open_percent: int
    #: 닫기 위치 (%) (default: 0)
    close_percent: int
    #: Command Server 파라미터 gripper_vel 로 넘기는 값 (%) (default: 50)
    speed_percent: int
    #: Command Server 파라미터 gripper_force 로 넘기는 값 (%) (default: 30)
    force_percent: int
    #: 그리퍼 동작 완료를 기다리는 시간 (s). 넘으면 206 (default: 3.0, D09 6.1)
    motion_timeout_s: float
    #: grip_motion_done 이 0으로 내려가지 않아도 이 시간이 지나면 끝난 것으로 본다 (s)
    done_grace_s: float
    #: 다 열었을 때 간격 (m). YAML은 open_width_mm (40)
    open_width_m: float
    #: 블록을 잡았을 때 간격 (m). YAML은 expected_width_mm (25)
    expected_width_m: float
    #: HOLDING 허용 오차 (m). YAML은 width_tolerance_mm (3)
    width_tolerance_m: float
    #: 이 값 이하면 EMPTY (m). YAML은 empty_below_mm (5)
    empty_below_m: float
    #: 크기별 잡는 깊이 (m). YAML은 grip_depth_mm (1x1·1x2는 12, 2x2는 15)
    grip_depth_m: Mapping[str, float]
    #: 위치 % → 간격 (m) 대응표. % 오름차순. YAML은 percent_to_mm
    percent_to_m: tuple[tuple[float, float], ...]
    #: 확인 시험 V3을 통과했나. false 면 GripState 는 UNKNOWN (D09 6.2)
    verified: bool


@dataclass(frozen=True)
class ActionTimeouts:
    """task.yaml timeouts_s 가운데 B의 액션 것 (s). 파일이나 키가 없으면 None."""

    go_pose_s: float | None
    pick_s: float | None
    place_s: float | None


@dataclass(frozen=True)
class MotionConfig:
    """B가 읽는 설정 전체."""

    robot: RobotCfg
    tcp: TcpCfg
    heights: Heights
    #: 이름 붙은 자세 → 관절값 (rad) 6개. YAML은 poses_deg. 티칭 전에는 None
    poses_rad: Mapping[str, tuple[float, ...] | None]
    #: slot_id → SlotCfg
    slots: Mapping[str, SlotCfg]
    ng_tray: NgTrayCfg
    #: 기준 마커 번호와 위치 (m). A가 쓰는 값이라 B는 읽기만 한다 (D08)
    ref_marker_id: int | None
    ref_marker_xyz_m: tuple[float | None, float | None, float | None]
    collision_objects: tuple[CollisionObjectCfg, ...]
    moveit: MoveItCfg
    gripper: GripperCfg
    #: item_code → 크기 ("1x1" | "1x2" | "2x2") (products.yaml)
    item_sizes: Mapping[str, str]
    #: 제대로 끼운 블록이 윗판 위로 나온 높이 (m). 모든 구멍의 최솟값 (boxes.yaml, 10 mm)
    seated_top_m: float | None
    timeouts: ActionTimeouts
    #: null 인 키 목록 ("cell.yaml: tcp.parent_link" 꼴). 시작할 때 경고로 낸다
    # field(default_factory=...): 객체마다 새 목록을 만들게 하는 dataclass 문법
    null_keys: tuple[str, ...] = field(default_factory=tuple)

    def size_of(self, item_code: str) -> str | None:
        """품목 코드의 크기를 찾는다. products.yaml 에 없으면 코드 앞부분(<크기>_<색>)을 본다."""
        size = self.item_sizes.get(item_code)
        if size is None:
            head = item_code.split("_", 1)[0]
            size = head if head in SIZES else None
        return size


# ---------------- 파일 읽기 ----------------
def _read_yaml(config_dir: str, file_name: str, required: bool = True) -> dict[str, Any]:
    """YAML 파일 하나를 읽어 dict 로 돌려준다.

    [인자] required: False 면 파일이 없을 때 빈 dict 를 돌려준다
    [예외] 꼭 있어야 하는 파일이 없거나 맨 위가 dict 가 아니면 ConfigError
    """
    path = os.path.join(config_dir, file_name)
    if not os.path.isfile(path):
        if required:
            raise ConfigError(f"설정 파일이 없습니다: {path}")
        return {}
    # with: 블록을 나갈 때 파일을 자동으로 닫는다.
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if data is None:
        return {}  # 주석만 있는 파일
    if not isinstance(data, dict):
        raise ConfigError(f"{file_name}: 맨 위는 '키: 값' 형식이어야 합니다")
    return data


def find_null_keys(data: Any, prefix: str = "") -> list[str]:
    """YAML 내용에서 값이 null 인 키의 경로를 모두 찾는다 (D09 9절, RT-7).

    [인자] data: yaml.safe_load 결과. prefix: 경로 앞에 붙일 이름
    [반환] "tcp.parent_link", "slots.S1.center_xy_m" 같은 경로 목록.
           목록의 성분이 모두 null 이면 성분마다 적지 않고 목록 경로 하나로 줄인다.
    """
    found: list[str] = []
    if data is None:
        return [prefix]
    if isinstance(data, dict):
        for key, value in data.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            found.extend(find_null_keys(value, path))
    elif isinstance(data, (list, tuple)):
        if data and all(v is None for v in data):
            return [prefix]
        for i, value in enumerate(data):
            name = value.get("name") if isinstance(value, dict) else None
            found.extend(find_null_keys(value, f"{prefix}[{name if name else i}]"))
    return found


def _section(data: Mapping[str, Any], key: str, where: str) -> dict[str, Any]:
    """dict 여야 하는 하위 항목을 꺼낸다. 없거나 null 이면 빈 dict."""
    value = data.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f"{where}: '{key}' 는 '키: 값' 묶음이어야 합니다")
    return value


def _value(data: Mapping[str, Any], key: str, default: Any) -> Any:
    """키가 없거나 null 이면 설계서 기본값을 쓴다 (D09 9절 '기본값은 5~8절의 값과 같다')."""
    value = data.get(key)
    return default if value is None else value


def _number(data: Mapping[str, Any], key: str, default: float, where: str) -> float:
    """숫자 값을 읽는다. 숫자가 아니면 ConfigError."""
    value = _value(data, key, default)
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{where}: '{key}' 는 숫자여야 합니다 (지금 {value!r})") from exc


def _opt_number(value: Any, where: str) -> float | None:
    """실측 전 null 을 허용하는 숫자. null 이면 None."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{where}: 숫자나 null 이어야 합니다 (지금 {value!r})") from exc


def _opt_vector(value: Any, size: int, where: str) -> tuple[float | None, ...]:
    """길이가 정해진 숫자 목록. 통째로 null 이거나 성분이 null 이어도 된다."""
    if value is None:
        return (None,) * size
    if not isinstance(value, (list, tuple)) or len(value) != size:
        raise ConfigError(f"{where}: 값 {size}개짜리 목록이어야 합니다 (지금 {value!r})")
    return tuple(_opt_number(v, where) for v in value)


def _opt_side(value: Any, where: str) -> str | None:
    """ "+x" | "-x" | "+y" | "-y" 또는 null."""
    if value is None:
        return None
    if str(value) not in SIDE_VECTORS:
        raise ConfigError(f"{where}: {sorted(SIDE_VECTORS)} 중 하나여야 합니다 (지금 {value!r})")
    return str(value)


# ---------------- 파일별 해석 ----------------
def parse_robot(data: Mapping[str, Any]) -> RobotCfg:
    """cell.yaml robot 을 읽는다 (D09 9.1). 기본값은 D09 3~8절의 제안값이다."""
    where = "cell.yaml robot"
    tol = _section(data, "arrive_tol", where)
    names = _value(data, "joint_names", ["j1", "j2", "j3", "j4", "j5", "j6"])
    if not isinstance(names, (list, tuple)) or len(names) != 6:
        raise ConfigError(f"{where}: joint_names 는 이름 6개여야 합니다")

    limits_raw = data.get("joint_limits_deg")
    limits: tuple[tuple[float, float], ...] | None = None
    if limits_raw is not None:
        try:
            limits = tuple((deg_to_rad(lo), deg_to_rad(hi)) for lo, hi in limits_raw)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{where}: joint_limits_deg 는 [아래, 위] 6쌍이어야 합니다") from exc
        if len(limits) != 6:
            raise ConfigError(f"{where}: joint_limits_deg 는 [아래, 위] 6쌍이어야 합니다")

    codes_raw = data.get("protective_stop_codes")
    codes: tuple[tuple[int, int], ...] | None = None
    if codes_raw is not None:
        try:
            codes = tuple((int(main), int(sub)) for main, sub in codes_raw)
        except (TypeError, ValueError) as exc:
            raise ConfigError(
                f"{where}: protective_stop_codes 는 [main, sub] 쌍의 목록이어야 합니다"
            ) from exc

    j6_ref = _opt_number(data.get("j6_ref_deg"), f"{where}.j6_ref_deg")
    stop = data.get("stop_command")
    return RobotCfg(
        speed_scale_percent=int(_number(data, "speed_scale_percent", 10, where)),
        v_movej=int(_number(data, "v_movej", 30, where)),
        v_movel_fast=int(_number(data, "v_movel_fast", 20, where)),
        v_movel_slow=int(_number(data, "v_movel_slow", 5, where)),
        tool_num=int(_number(data, "tool_num", 1, where)),
        user_num=int(_number(data, "user_num", 0, where)),
        joint_names=tuple(str(n) for n in names),
        joint_limits_rad=limits,
        joint_limit_margin_rad=deg_to_rad(_number(data, "joint_limit_margin_deg", 5.0, where)),
        j6_ref_rad=None if j6_ref is None else deg_to_rad(j6_ref),
        arrive_joint_rad=deg_to_rad(_number(tol, "joint_deg", 0.5, where)),
        arrive_pos_m=mm_to_m(_number(tol, "pos_mm", 1.0, where)),
        arrive_rot_rad=deg_to_rad(_number(tol, "rot_deg", 1.0, where)),
        arrive_consecutive=int(_number(data, "arrive_consecutive", 3, where)),
        cmd_timeout_s=_number(data, "cmd_timeout_s", 2.0, where),
        state_timeout_s=_number(data, "state_timeout_s", 0.5, where),
        grip_poll_period_s=_number(data, "grip_poll_period_s", 1.0, where),
        stop_command=None if stop is None else str(stop),
        stop_confirm_timeout_s=_number(data, "stop_confirm_timeout_s", 3.0, where),
        action_timeout_margin_s=_number(data, "action_timeout_margin_s", 2.0, where),
        protective_stop_codes=codes,
        place_yaw_offset_rad=deg_to_rad(_number(data, "place_yaw_offset_deg", 90.0, where)),
    )


def parse_tcp(data: Mapping[str, Any]) -> TcpCfg:
    """cell.yaml tcp 를 읽는다 (D09 9.1, D13 5.4)."""
    where = "cell.yaml tcp"
    xyz_mm = _opt_vector(data.get("xyz_mm"), 3, f"{where}.xyz_mm")
    rpy_deg = _opt_vector(_value(data, "rpy_deg", [0.0, 0.0, 0.0]), 3, f"{where}.rpy_deg")
    parent = data.get("parent_link")
    return TcpCfg(
        parent_link=None if parent is None else str(parent),
        xyz_m=tuple(None if v is None else mm_to_m(v) for v in xyz_mm),
        # rpy 성분이 null 이면 0으로 본다 (D13 5.2: rx, ry 는 0, 붙인 각도만 rz)
        rpy_rad=tuple(deg_to_rad(v or 0.0) for v in rpy_deg),
        camera_axis=_opt_side(data.get("camera_axis"), f"{where}.camera_axis"),
    )


def parse_heights(data: Mapping[str, Any]) -> Heights:
    """cell.yaml heights 를 읽는다 (D09 5.1, 9.1)."""
    where = "cell.yaml heights"
    return Heights(
        safe_height_m=_opt_number(data.get("safe_height_m"), f"{where}.safe_height_m"),
        approach_m=mm_to_m(_number(data, "approach_mm", 60, where)),
        slow_zone_m=mm_to_m(_number(data, "slow_zone_mm", 15, where)),
        release_above_plate_m=mm_to_m(_number(data, "release_above_plate_mm", 3, where)),
        release_above_slot_m=mm_to_m(_number(data, "release_above_slot_mm", 2, where)),
        release_above_ng_m=mm_to_m(_number(data, "release_above_ng_mm", 30, where)),
    )


def parse_poses(data: Mapping[str, Any]) -> dict[str, tuple[float, ...] | None]:
    """cell.yaml poses_deg 를 읽는다. 티칭 전(null)은 None 으로 둔다."""
    poses: dict[str, tuple[float, ...] | None] = {}
    for name, joints_deg in data.items():
        where = f"cell.yaml poses_deg.{name}"
        if joints_deg is None:
            poses[str(name)] = None
            continue
        if not isinstance(joints_deg, (list, tuple)) or len(joints_deg) != 6:
            raise ConfigError(f"{where}: 관절값 6개(도)이거나 null 이어야 합니다")
        if any(v is None for v in joints_deg):
            poses[str(name)] = None  # 일부만 적은 자세는 쓰지 않는다
            continue
        try:
            poses[str(name)] = tuple(deg_to_rad(float(v)) for v in joints_deg)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{where}: 관절값은 숫자여야 합니다") from exc
    return poses


def parse_slots(data: Mapping[str, Any]) -> dict[str, SlotCfg]:
    """cell.yaml slots 를 읽는다 (D09 9.1, D12 3.1)."""
    slots: dict[str, SlotCfg] = {}
    for slot_id, row in data.items():
        row = row or {}
        where = f"cell.yaml slots.{slot_id}"
        center = _opt_vector(row.get("center_xy_m"), 2, f"{where}.center_xy_m")
        yaw_deg = _opt_number(row.get("yaw_deg"), f"{where}.yaw_deg")
        slots[str(slot_id)] = SlotCfg(
            slot_id=str(slot_id),
            center_xy_m=(center[0], center[1]),
            floor_z_m=_opt_number(row.get("floor_z_m"), f"{where}.floor_z_m"),
            yaw_rad=None if yaw_deg is None else deg_to_rad(yaw_deg),
            camera_side=_opt_side(row.get("camera_side"), f"{where}.camera_side"),
        )
    return slots


def parse_collision_objects(rows: Sequence[Any] | None) -> tuple[CollisionObjectCfg, ...]:
    """cell.yaml collision_objects 를 읽는다 (D09 7.4, 9.1)."""
    objects: list[CollisionObjectCfg] = []
    for i, row in enumerate(rows or []):
        where = f"cell.yaml collision_objects[{i}]"
        if not isinstance(row, dict) or "name" not in row:
            raise ConfigError(f"{where}: name 이 있는 '키: 값' 묶음이어야 합니다")
        attach = row.get("attach")
        objects.append(
            CollisionObjectCfg(
                name=str(row["name"]),
                size_m=_opt_vector(row.get("size_m"), 3, f"{where}.size_m"),
                xyz_m=_opt_vector(row.get("xyz_m"), 3, f"{where}.xyz_m"),
                yaw_rad=deg_to_rad(_number(row, "yaw_deg", 0.0, where)),
                attach=None if attach is None else str(attach),
            )
        )
    return tuple(objects)


def parse_moveit(data: Mapping[str, Any]) -> MoveItCfg:
    """cell.yaml moveit 을 읽는다 (D09 7.3의 수치, 제안)."""
    where = "cell.yaml moveit"
    group = data.get("group_name")
    return MoveItCfg(
        group_name=None if group is None else str(group),
        base_frame=str(_value(data, "base_frame", "base_link")),
        ik_timeout_s=_number(data, "ik_timeout_s", 0.1, where),
        service_timeout_s=_number(data, "service_timeout_s", 1.0, where),
        line_points=max(2, int(_number(data, "line_points", 5, where))),
        line_jump_max_rad=deg_to_rad(_number(data, "line_jump_max_deg", 10.0, where)),
        j6_range_rad=deg_to_rad(_number(data, "j6_range_deg", 90.0, where)),
    )


def parse_gripper(data: Mapping[str, Any]) -> GripperCfg:
    """gripper.yaml 을 읽는다 (D09 9.2). 기본값은 D09 6절의 제안값이다."""
    where = "gripper.yaml"
    depth_raw = _value(data, "grip_depth_mm", {"1x1": 12, "1x2": 12, "2x2": 15})
    if not isinstance(depth_raw, dict):
        raise ConfigError(f"{where}: grip_depth_mm 은 '크기: mm' 묶음이어야 합니다")
    table_raw = _value(data, "percent_to_mm", [[0, 0.0], [100, 40.0]])
    try:
        table = sorted((float(p), mm_to_m(w)) for p, w in table_raw)
        depth = {str(size): mm_to_m(v) for size, v in depth_raw.items()}
    except (TypeError, ValueError) as exc:
        raise ConfigError(
            f"{where}: percent_to_mm 은 [위치 %, 간격 mm] 쌍의 목록이어야 합니다"
        ) from exc
    if len(table) < 2:
        raise ConfigError(f"{where}: percent_to_mm 에는 두 점 이상이 있어야 합니다")
    return GripperCfg(
        index=int(_number(data, "index", 1, where)),
        open_percent=int(_number(data, "open_percent", 100, where)),
        close_percent=int(_number(data, "close_percent", 0, where)),
        speed_percent=int(_number(data, "speed_percent", 50, where)),
        force_percent=int(_number(data, "force_percent", 30, where)),
        motion_timeout_s=_number(data, "motion_timeout_s", 3.0, where),
        done_grace_s=_number(data, "done_grace_s", 0.5, where),
        open_width_m=mm_to_m(_number(data, "open_width_mm", 40.0, where)),
        expected_width_m=mm_to_m(_number(data, "expected_width_mm", 25.0, where)),
        width_tolerance_m=mm_to_m(_number(data, "width_tolerance_mm", 3.0, where)),
        empty_below_m=mm_to_m(_number(data, "empty_below_mm", 5.0, where)),
        grip_depth_m=depth,
        percent_to_m=tuple(table),
        verified=bool(_value(data, "verified", False)),
    )


def parse_item_sizes(data: Mapping[str, Any]) -> dict[str, str]:
    """products.yaml 에서 item_code → size 만 꺼낸다 (D10 9.1, 관리 D)."""
    sizes: dict[str, str] = {}
    for row in data.get("products") or []:
        if isinstance(row, dict) and "item_code" in row and row.get("size") in SIZES:
            sizes[str(row["item_code"])] = str(row["size"])
    return sizes


def parse_seated_top(data: Mapping[str, Any]) -> float | None:
    """boxes.yaml 의 seated_top_mm 가운데 가장 작은 값을 m 로 돌려준다 (D12 6.1, 모두 10).

    [주의] Pick(SOURCE_HOLE) Goal 에는 키트 종류가 없어서 구멍별 값을 고를 수 없다.
           그래서 가장 작은 값을 쓴다 (덜 깊게 잡는 쪽이 안전하다).
    """
    values: list[float] = []
    for box in (data.get("boxes") or {}).values():
        for hole in (box or {}).get("holes") or []:
            if isinstance(hole, dict) and hole.get("seated_top_mm") is not None:
                values.append(mm_to_m(hole["seated_top_mm"]))
    return min(values) if values else None


def parse_timeouts(data: Mapping[str, Any]) -> ActionTimeouts:
    """task.yaml timeouts_s 에서 액션 시간 제한을 꺼낸다 (D06 5.3, 관리 C)."""
    t = data.get("timeouts_s") or {}
    where = "task.yaml timeouts_s"
    return ActionTimeouts(
        go_pose_s=_opt_number(t.get("go_pose"), f"{where}.go_pose"),
        pick_s=_opt_number(t.get("pick"), f"{where}.pick"),
        place_s=_opt_number(t.get("place"), f"{where}.place"),
    )


def build_config(
    cell: Mapping[str, Any],
    grip: Mapping[str, Any],
    boxes: Mapping[str, Any] | None = None,
    products: Mapping[str, Any] | None = None,
    task: Mapping[str, Any] | None = None,
) -> MotionConfig:
    """YAML 내용(dict)으로 MotionConfig 를 만든다. 파일을 읽지 않는다.

    [호출] load_config(), 그리고 시험 (파일 없이 설정을 만들 때)
    [인자] cell, grip: cell.yaml, gripper.yaml 의 내용
           boxes, products, task: 다른 파트 파일의 내용. 없으면 None
    [예외] ConfigError: 형식이 틀릴 때. null 값은 예외가 아니다 (null_keys 에 모인다)
    """
    null_keys = [f"{CELL_FILE}: {k}" for k in find_null_keys(cell)]
    null_keys += [f"{GRIPPER_FILE}: {k}" for k in find_null_keys(grip)]

    ng = _section(cell, "ng_tray", CELL_FILE)
    ng_center = _opt_vector(ng.get("center_xy_m"), 2, "cell.yaml ng_tray.center_xy_m")
    marker = _section(cell, "ref_marker", CELL_FILE)
    marker_id = marker.get("id")
    objects = cell.get("collision_objects")
    if objects is not None and not isinstance(objects, list):
        raise ConfigError("cell.yaml: collision_objects 는 목록이어야 합니다")

    return MotionConfig(
        robot=parse_robot(_section(cell, "robot", CELL_FILE)),
        tcp=parse_tcp(_section(cell, "tcp", CELL_FILE)),
        heights=parse_heights(_section(cell, "heights", CELL_FILE)),
        poses_rad=parse_poses(_section(cell, "poses_deg", CELL_FILE)),
        slots=parse_slots(_section(cell, "slots", CELL_FILE)),
        ng_tray=NgTrayCfg(
            center_xy_m=(ng_center[0], ng_center[1]),
            floor_z_m=_opt_number(ng.get("floor_z_m"), "cell.yaml ng_tray.floor_z_m"),
        ),
        ref_marker_id=None if marker_id is None else int(marker_id),
        ref_marker_xyz_m=_opt_vector(marker.get("xyz_m"), 3, "cell.yaml ref_marker.xyz_m"),
        collision_objects=parse_collision_objects(objects),
        moveit=parse_moveit(_section(cell, "moveit", CELL_FILE)),
        gripper=parse_gripper(grip),
        item_sizes=parse_item_sizes(products or {}),
        seated_top_m=parse_seated_top(boxes or {}),
        timeouts=parse_timeouts(task or {}),
        null_keys=tuple(null_keys),
    )


def load_config(config_dir: str) -> MotionConfig:
    """설정 폴더의 파일을 읽어 MotionConfig 를 만든다.

    [호출] node.py 가 시작할 때 한 번
    [인자] config_dir: kitting_bringup/config 의 절대 경로
    [예외] ConfigError: cell.yaml·gripper.yaml 이 없거나 형식이 틀릴 때.
           null 값은 예외가 아니다 (null_keys 에 모인다, D09 9절).
    [주의] boxes.yaml, products.yaml, task.yaml 은 다른 파트가 관리하므로 없어도 켜진다.
           없으면 그 값이 필요한 액션만 208로 끝난다.
    """
    return build_config(
        cell=_read_yaml(config_dir, CELL_FILE),
        grip=_read_yaml(config_dir, GRIPPER_FILE),
        boxes=_read_yaml(config_dir, BOXES_FILE, required=False),
        products=_read_yaml(config_dir, PRODUCTS_FILE, required=False),
        task=_read_yaml(config_dir, TASK_FILE, required=False),
    )


# ---------------- 액션에 필요한 값 확인 (D09 9절, RT-7) ----------------
# 아래 함수는 '이 액션을 하려면 꼭 있어야 하는데 지금 비어 있는 키' 목록을 돌려준다.
# 목록이 비어 있지 않으면 node.py 는 로봇을 움직이지 않고 208 MOTION_FAILED 로 끝낸다.


def _missing_common(cfg: MotionConfig, timeout_s: float | None, timeout_key: str) -> list[str]:
    """모든 이동 액션에 필요한 값: 정지 명령, 시간 제한, 안전 높이.

    [주의] 정지 명령이 없으면 취소와 E-STOP 때 로봇을 세울 수 없으므로 움직이지 않는다.
    """
    missing: list[str] = []
    if not cfg.robot.stop_command:
        missing.append("cell.yaml: robot.stop_command")
    if timeout_s is None:
        missing.append(f"task.yaml: timeouts_s.{timeout_key}")
    if cfg.heights.safe_height_m is None:
        missing.append("cell.yaml: heights.safe_height_m")
    return missing


def missing_for_go_pose(cfg: MotionConfig, pose_name: str) -> list[str]:
    """GoPose 에 필요한데 비어 있는 키 (D09 5.2).

    [인자] pose_name: cell.yaml poses_deg 의 이름 또는 SAFE_LIFT
    [반환] 빈 목록이면 실행할 수 있다. cell.yaml 에 없는 이름도 목록에 넣는다.
    """
    missing = _missing_common(cfg, cfg.timeouts.go_pose_s, "go_pose")
    if pose_name != SAFE_LIFT and cfg.poses_rad.get(pose_name) is None:
        known = "" if pose_name in cfg.poses_rad else " (cell.yaml 에 없는 이름)"
        missing.append(f"cell.yaml: poses_deg.{pose_name}{known}")
    return missing


def _missing_slot_side(cfg: MotionConfig, slot_id: str) -> list[str]:
    """보관 자리에서 잡는 방향을 고르는 데 필요한 값 (D09 4.4의 1번)."""
    missing: list[str] = []
    slot = cfg.slots.get(slot_id)
    if slot is None:
        missing.append(f"cell.yaml: slots.{slot_id} (cell.yaml 에 없는 자리)")
    elif slot.camera_side is None:
        missing.append(f"cell.yaml: slots.{slot_id}.camera_side")
    if cfg.tcp.camera_axis is None:
        missing.append("cell.yaml: tcp.camera_axis")
    return missing


def missing_for_pick(
    cfg: MotionConfig, source_type: int, slot_id: str, item_code: str
) -> list[str]:
    """Pick 에 필요한데 비어 있는 키 (D09 5.3).

    [인자] source_type: PickSource 값. slot_id: SOURCE_SLOT 일 때의 자리
    """
    missing = _missing_common(cfg, cfg.timeouts.pick_s, "pick")
    if cfg.robot.j6_ref_rad is None:
        missing.append("cell.yaml: robot.j6_ref_deg")
    size = cfg.size_of(item_code)
    if size is None or size not in cfg.gripper.grip_depth_m:
        missing.append(f"gripper.yaml: grip_depth_mm (품목 '{item_code}'의 크기를 모름)")
    if source_type == PickSource.SLOT:
        missing += _missing_slot_side(cfg, slot_id)
    elif cfg.seated_top_m is None:
        missing.append("boxes.yaml: seated_top_mm")
    return missing


def missing_for_place(cfg: MotionConfig, target_type: int, slot_id: str) -> list[str]:
    """Place 에 필요한데 비어 있는 키 (D09 5.4).

    [인자] target_type: PlaceTarget 값. slot_id: TARGET_SHELF_SLOT 일 때의 자리
    """
    missing = _missing_common(cfg, cfg.timeouts.place_s, "place")
    if cfg.robot.j6_ref_rad is None:
        missing.append("cell.yaml: robot.j6_ref_deg")
    if target_type == PlaceTarget.NG_TRAY and not cfg.ng_tray.known:
        missing.append("cell.yaml: ng_tray (center_xy_m, floor_z_m)")
    if target_type == PlaceTarget.SHELF_SLOT:
        missing += _missing_slot_side(cfg, slot_id)
    return missing


def missing_for_reach(cfg: MotionConfig) -> list[str]:
    """CheckReach(MoveIt IK)에 필요한데 비어 있는 키 (D09 7절).

    [주의] robot.joint_limits_deg 는 여기 넣지 않는다. 없으면 관절 한계 여유 확인만
           건너뛴다 (MoveIt IK 가 URDF 한계는 이미 지킨다).
    """
    missing: list[str] = []
    if cfg.tcp.parent_link is None:
        missing.append("cell.yaml: tcp.parent_link")
    if not cfg.tcp.xyz_known:
        missing.append("cell.yaml: tcp.xyz_mm")
    if cfg.moveit.group_name is None:
        missing.append("cell.yaml: moveit.group_name")
    if cfg.robot.j6_ref_rad is None:
        missing.append("cell.yaml: robot.j6_ref_deg")
    return missing
