"""cell.yaml의 교시 자세를 안전 검사 후 실행하는 모션 계층이다.

이 파일에는 로봇 좌표를 직접 적지 않는다. 이름 붙은 관절 자세와 관절
한계는 ``kitting_bringup/config/cell.yaml``을 읽은 ``node.py``가 전달한다.

``node.py``의 GoPose 액션이 ``move_named()``을, Pick·Place 액션이 ``move_linear()``를
호출한다. Pick·Place 의 단계 순서(경로 계산)도 이 파일 아래쪽에 있다 (D09 2.2, 5.3·5.4).
필수 설정이 비어 있으면 dry-run 여부와 관계없이 이동을 거부한다.

[이력] 12-02 문강호 상자 꺼내기(Pick SOURCE_BOX)·지그에 놓기(Place TARGET_JIG)를 블록과 같은
       고정 자세(교시 좌표) 방식으로 채웠다. 이름 규칙, 상자 벽 간격 판정은 파일 맨 아래 묶음에 있다.
       좌표 방식(plan_pick·plan_place)의 상자 경로는 여전히 거부한다 (LocateBox 좌표로 가지 않는다).
"""

import math
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .pose_conv import PoseMM, choose_yaw, down_pose, wrap_deg
from .robot_io import (CommandError, PointBank, build, build_movej_point,
                       build_movel_point, build_stop)


class SafetyError(CommandError):
    """설정 또는 안전 검사 실패로 이동을 시작할 수 없는 경우다."""


class MotionInterrupted(CommandError):
    """취소·E-Stop·로봇 오류 때문에 진행 중인 이동을 중단한 경우다."""


@dataclass(frozen=True)
class TaughtPoint:
    """cell.yaml ``poses_deg``에 기록된 이름 붙은 관절 자세다."""

    name: str
    joints_deg: Tuple[float, float, float, float, float, float]


@dataclass(frozen=True)
class MotionLimits:
    """cell.yaml에서 읽은 관절 이동 안전 한계다."""

    max_speed_pct: float
    arrive_tol_deg: float
    joint_min: Tuple[float, ...]
    joint_max: Tuple[float, ...]
    arrive_tol_mm: float = 1.0       # 직선 이동 도착 기준: 위치 (D09 3.4)
    arrive_tol_rot_deg: float = 1.0  # 직선 이동 도착 기준: 자세


class Motion:
    """Command Server에 이동 명령을 보내는 유일한 모션 계층이다."""

    def __init__(
        self,
        io,
        *,
        points: Mapping[str, TaughtPoint],
        limits: Optional[MotionLimits],
        blocked_reasons: Sequence[str] = (),
        default_speed_pct: float,
        bank: Optional[PointBank] = None,
        tool: int = 0,
        user: int = 0,
        speed_scale_pct: Optional[float] = None,
        dry_run: bool = True,
        sleep=time.sleep,
        log=print,
    ):
        self._io = io
        self._bank = bank or PointBank(io)
        self._points: Dict[str, TaughtPoint] = dict(points)
        self.limits = limits
        self.blocked_reasons = tuple(str(reason) for reason in blocked_reasons)
        self.default_speed_pct = float(default_speed_pct)
        self._tool = tool
        self._user = user
        self._speed_scale_pct = speed_scale_pct
        self._speed_scale_sent = False
        self.dry_run = dry_run
        self._sleep = sleep
        self._log = log

    @property
    def ready(self) -> bool:
        """실제 이동에 필요한 공통 설정이 모두 준비됐는지 알려준다."""
        return self.limits is not None and not self.blocked_reasons

    @property
    def configured_pose_names(self) -> Tuple[str, ...]:
        """cell.yaml에서 null이 아닌 교시 자세 이름을 반환한다."""
        return tuple(sorted(self._points))

    def require_ready(self) -> None:
        """필수 설정이 비어 있으면 이동 전에 명확한 오류를 낸다."""
        reasons = list(self.blocked_reasons)
        if self.limits is None and "robot.joint_limits_deg" not in reasons:
            reasons.append("robot.joint_limits_deg")
        if reasons:
            raise SafetyError("이동 설정 미완료: " + ", ".join(reasons))

    def point(self, name: str) -> TaughtPoint:
        """교시 자세를 찾고 null 또는 없는 이름은 요청 단계에서 거부한다."""
        self.require_ready()
        try:
            return self._points[name]
        except KeyError as exc:
            raise SafetyError(
                f"cell.yaml poses_deg.{name}이 없거나 null입니다"
            ) from exc

    def check_target(
        self,
        point: TaughtPoint,
        current_deg: Sequence[float],
        speed_pct: float,
    ) -> float:
        """목표와 현재 관절값을 검사하고 가장 큰 이동각을 반환한다."""
        self.require_ready()
        if len(current_deg) != 6:
            raise SafetyError("현재 관절값은 6개여야 합니다")

        limits = self.limits
        assert limits is not None
        if not (0.0 < speed_pct <= limits.max_speed_pct):
            raise SafetyError(
                f"속도 {speed_pct}%는 허용 범위 (0, {limits.max_speed_pct}] 밖입니다"
            )

        for index in range(6):
            lo = limits.joint_min[index]
            hi = limits.joint_max[index]
            current = float(current_deg[index])
            target = point.joints_deg[index]
            if not lo <= current <= hi:
                raise SafetyError(
                    f"현재 J{index + 1}={current:.2f}°가 허용 범위 밖입니다 "
                    f"({lo:.1f}~{hi:.1f})"
                )
            if not lo <= target <= hi:
                raise SafetyError(
                    f"{point.name}의 J{index + 1}={target:.2f}°가 허용 범위 밖입니다 "
                    f"({lo:.1f}~{hi:.1f})"
                )

        return max(
            abs(target - float(current))
            for target, current in zip(point.joints_deg, current_deg)
        )

    def move_named(
        self,
        name: str,
        speed_pct: Optional[float] = None,
        timeout_s: float = 60.0,
        stop_requested: Optional[Callable[[], bool]] = None,
    ) -> List[float]:
        """cell.yaml의 이름 붙은 자세로 이동한다."""
        point = self.point(name)
        speed = self.default_speed_pct if speed_pct is None else float(speed_pct)
        current = self._io.get_joints_deg()
        step = self.check_target(point, current, speed)
        self._log(
            f"[계획] {point.name}: 최대 관절 이동 {step:.2f}°, 속도 {speed}%"
        )
        if self.dry_run:
            self._log("[dry-run] 이동 명령을 보내지 않았습니다")
            return list(current)

        self._ensure_speed_scale()
        reference = self._bank.store_joint(point.name, point.joints_deg)
        self._io.call_ok(build_movej_point(reference, speed, self._tool, self._user))
        try:
            self._wait_motion_done(timeout_s, stop_requested)
        except BaseException:
            self.stop()
            raise

        final = self._io.get_joints_deg()
        error = max(
            abs(target - actual)
            for target, actual in zip(point.joints_deg, final)
        )
        limits = self.limits
        assert limits is not None
        if error > limits.arrive_tol_deg:
            self.stop()
            raise SafetyError(
                f"{point.name} 도착 오차 {error:.2f}°가 허용값 "
                f"{limits.arrive_tol_deg}°를 넘습니다"
            )
        self._log(f"[완료] {point.name} 도착, 오차 {error:.3f}°")
        return final

    # ---------------- 직선 이동 (Pick·Place) ----------------
    def current_tcp(self) -> PoseMM:
        """지금 TCP 자세 (mm, 도). dry-run 에서도 실제 값을 읽는다."""
        return self._io.get_tcp_pose()

    def _ensure_speed_scale(self) -> None:
        """첫 실제 이동 전에 전체 속도 비율(cell.yaml robot.speed_scale_percent)을 한 번 보낸다 (D09 3.2)."""
        if self._speed_scale_sent or self._speed_scale_pct is None:
            return
        self._io.call_ok(build("SetSpeed", int(round(self._speed_scale_pct))))
        self._speed_scale_sent = True

    def move_linear(
        self,
        name: str,
        target: PoseMM,
        speed_pct: float,
        timeout_s: float = 30.0,
        stop_requested: Optional[Callable[[], bool]] = None,
    ) -> PoseMM:
        """TCP 를 target 까지 직선(MoveL)으로 옮기고 도착을 확인한다."""
        self.require_ready()
        if not (0.0 < float(speed_pct) <= 100.0):
            raise SafetyError(f"MoveL 속도 {speed_pct}% 가 (0, 100] 밖입니다")
        values = target.as_tuple()
        self._log(
            f"[계획] {name}: MoveL → x={values[0]:.1f} y={values[1]:.1f} z={values[2]:.1f} mm, "
            f"rx={values[3]:.1f} ry={values[4]:.1f} rz={values[5]:.1f}°, 속도 {speed_pct}%"
        )
        if self.dry_run:
            self._log("[dry-run] 이동 명령을 보내지 않았습니다")
            return target

        self._ensure_speed_scale()
        reference = self._bank.store_cart(name, target)
        # tool, user 를 꼭 같이 보낸다 (robot_io.build_movel_point 주석: 빠지면 cmd 서버가 죽는다)
        self._io.call_ok(build_movel_point(reference, speed_pct, self._tool, self._user))
        try:
            self._wait_motion_done(timeout_s, stop_requested)
        except BaseException:
            self.stop()
            raise

        final = self._io.get_tcp_pose()
        pos_error = max(abs(a - b) for a, b in zip(values[:3], final.as_tuple()[:3]))
        rot_error = max(
            abs((a - b + 180.0) % 360.0 - 180.0)
            for a, b in zip(values[3:], final.as_tuple()[3:])
        )
        limits = self.limits
        assert limits is not None
        if pos_error > limits.arrive_tol_mm or rot_error > limits.arrive_tol_rot_deg:
            self.stop()
            raise SafetyError(
                f"{name} 도착 오차 위치 {pos_error:.2f} mm / 자세 {rot_error:.2f}° 가 "
                f"허용값 {limits.arrive_tol_mm} mm / {limits.arrive_tol_rot_deg}° 를 넘습니다"
            )
        self._log(f"[완료] {name} 도착, 위치 오차 {pos_error:.2f} mm")
        return final

    def _wait_motion_done(
        self,
        timeout_s: float,
        stop_requested: Optional[Callable[[], bool]],
    ) -> None:
        """완료 신호를 기다리며 취소·E-Stop 요청을 매 주기 확인한다."""
        started = time.monotonic()
        self._sleep(0.3)
        completed = 0
        while True:
            if stop_requested is not None and stop_requested():
                raise MotionInterrupted("이동 중 정지 요청을 받았습니다")
            completed = completed + 1 if self._io.motion_done() else 0
            if completed >= 2:
                return
            if time.monotonic() - started > timeout_s:
                raise CommandError(f"이동 완료 대기 시간 초과 ({timeout_s}s)")
            self._sleep(0.1)

    def stop(self) -> None:
        """진행 중인 로봇 동작을 정지한다."""
        if self.dry_run:
            self._log("[dry-run] 정지 명령을 보내지 않았습니다")
            return
        try:
            self._io.call(build_stop())
        except Exception as exc:
            self._log(f"[경고] 정지 명령 전송 실패: {exc}")

# =====================================================================
# Pick·Place 단계 순서 (D09 5.3·5.4). 로봇·ROS 없이 시험할 수 있는 순수 계산이다.
#
# 여기서는 '어디로 어떤 순서로' 움직일지만 정하고 명령은 보내지 않는다.
# 실제 이동은 node.py 가 단계마다 Motion.move_linear() 로 실행한다.
#
# [좌표] 모두 base_link 기준 TCP 자세다. 단위는 mm·도(Command Server 형식).
#        아래를 보는 자세는 rx=180, ry=0, rz=yaw 로 쓴다 (D09 4.3, pose_conv.down_pose).
#        [미정] 컨트롤러 오일러 순서는 D09 4.2 로 실물 확인 전이다. 지금 값은 고정축 xyz 가정이다.
# [높이] 하드코딩하지 않는다. cell.yaml heights, gripper.yaml grip_depth_mm, boxes.yaml structure
#        에서 읽고, null 이면 PickPlaceConfigError 로 이동 자체를 막는다.
# =====================================================================

# Pick.action / Place.action 상수 (kitting_interfaces 를 import 하지 않고 시험하려고 둔다)
SOURCE_SLOT, SOURCE_HOLE, SOURCE_POSE, SOURCE_BOX = 0, 1, 2, 3
TARGET_HOLE, TARGET_NG_TRAY, TARGET_SHELF_SLOT, TARGET_JIG = 0, 1, 2, 3

FR5_REACH_M = 0.92  # FR5 작업 반경(카탈로그 922 mm). 이보다 먼 목표는 계산 단계에서 거부


class PickPlaceConfigError(ValueError):
    """설정이 비어 있거나(null) 요청이 이 버전에서 지원되지 않아 이동을 시작할 수 없다."""


@dataclass(frozen=True)
class Step:
    """단계 하나의 직선 이동."""

    stage: str          # 피드백 stage (D07 7절)
    label: str          # 로그용 설명
    target: PoseMM      # TCP 목표 (mm, 도)
    speed_pct: float    # MoveL 속도 (%)


@dataclass(frozen=True)
class PickPlaceConfig:
    safe_height_m: float
    approach_m: float
    slow_zone_m: float
    release_above_plate_m: float
    release_above_slot_m: float
    release_above_ng_m: float
    v_fast: float
    v_slow: float
    place_yaw_offset_deg: float
    grip_depth_m: Dict[str, float]
    # boxes.yaml structure: 가이드 벽 윗면 위로 이웃 블록 윗면이 올라온 높이, 구멍 안 블록이 벽 위로 나온 높이
    neighbor_above_wall_m: float
    protrusion_above_wall_m: float
    ng_tray_xyz_m: Optional[Tuple[float, float, float]] = None
    missing: Tuple[str, ...] = field(default_factory=tuple)
    # 상자를 들고·내려놓을 때 느리게 움직이는 구간 (m). cell.yaml heights.box_slow_zone_mm.
    # None(키가 없거나 null)이면 slow_zone_m 를 쓴다 (box_slow_zone_mm 함수).
    # [이력] 12-02 문강호 추가
    box_slow_zone_m: Optional[float] = None


def _num(section: Dict[str, Any], key: str, where: str, missing: List[str]) -> Optional[float]:
    value = section.get(key) if isinstance(section, dict) else None
    if value is None:
        missing.append(f"{where}.{key}")
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PickPlaceConfigError(f"{where}.{key} 는 숫자여야 합니다: {value!r}")
    return float(value)


def load_pick_place_config(cell: Dict[str, Any], gripper: Dict[str, Any],
                           boxes: Optional[Dict[str, Any]]) -> PickPlaceConfig:
    """세 설정 파일에서 Pick·Place 값을 읽는다. 빠진 값은 missing 에 모아 둔다."""
    missing: List[str] = []
    robot = cell.get("robot") or {}
    heights = cell.get("heights") or {}

    safe = _num(heights, "safe_height_m", "heights", missing)
    approach = _num(heights, "approach_mm", "heights", missing)
    slow_zone = _num(heights, "slow_zone_mm", "heights", missing)
    rel_plate = _num(heights, "release_above_plate_mm", "heights", missing)
    rel_slot = _num(heights, "release_above_slot_mm", "heights", missing)
    rel_ng = _num(heights, "release_above_ng_mm", "heights", missing)
    v_fast = _num(robot, "v_movel_fast", "robot", missing)
    v_slow = _num(robot, "v_movel_slow", "robot", missing)
    yaw_offset = _num(robot, "place_yaw_offset_deg", "robot", missing)
    # 상자 전용 느린 구간은 없어도 된다 (null 이면 slow_zone_mm). missing 에 넣지 않는다
    # [이력] 12-02 문강호 추가
    box_slow_zone = heights.get("box_slow_zone_mm") if isinstance(heights, dict) else None
    if box_slow_zone is not None and (isinstance(box_slow_zone, bool)
                                      or not isinstance(box_slow_zone, (int, float))
                                      or float(box_slow_zone) <= 0.0):
        raise PickPlaceConfigError(
            f"heights.box_slow_zone_mm 는 0보다 큰 숫자여야 합니다: {box_slow_zone!r}")

    depth_table = gripper.get("grip_depth_mm")
    grip_depth: Dict[str, float] = {}
    if not isinstance(depth_table, dict) or not depth_table:
        missing.append("gripper.grip_depth_mm")
    else:
        for size, value in depth_table.items():
            if value is None:
                missing.append(f"gripper.grip_depth_mm.{size}")
            else:
                grip_depth[str(size)] = float(value) / 1000.0

    neighbor = protrusion = None
    structure = (boxes or {}).get("structure") if boxes else None
    if not isinstance(structure, dict):
        missing.append("boxes.structure")
    else:
        wall = _num(structure, "guide_wall_mm", "boxes.structure", missing)
        seated = structure.get("seated_top_by_size_mm")
        if not isinstance(seated, dict) or any(v is None for v in seated.values()):
            missing.append("boxes.structure.seated_top_by_size_mm")
        elif wall is not None:
            top = max(float(v) for v in seated.values())
            neighbor = max(0.0, top - wall) / 1000.0
            protrusion = max(0.0, top - wall) / 1000.0

    ng = cell.get("ng_tray") or {}
    ng_xyz = None
    center, floor = ng.get("center_xy_m"), ng.get("floor_z_m")
    if isinstance(center, (list, tuple)) and len(center) == 2 and None not in center and floor is not None:
        ng_xyz = (float(center[0]), float(center[1]), float(floor))

    for name, value in (("heights.safe_height_m", safe),):
        if value is not None and value <= 0.0:
            raise PickPlaceConfigError(f"{name} 는 0보다 커야 합니다")

    def m(value):
        return None if value is None else value / 1000.0

    return PickPlaceConfig(
        safe_height_m=safe or 0.0, approach_m=m(approach) or 0.0, slow_zone_m=m(slow_zone) or 0.0,
        release_above_plate_m=m(rel_plate) or 0.0, release_above_slot_m=m(rel_slot) or 0.0,
        release_above_ng_m=m(rel_ng) or 0.0, v_fast=v_fast or 0.0, v_slow=v_slow or 0.0,
        place_yaw_offset_deg=yaw_offset or 0.0, grip_depth_m=grip_depth,
        neighbor_above_wall_m=neighbor or 0.0, protrusion_above_wall_m=protrusion or 0.0,
        ng_tray_xyz_m=ng_xyz, missing=tuple(missing),
        box_slow_zone_m=None if box_slow_zone is None else float(box_slow_zone) / 1000.0)


def _check_position(where: str, x: float, y: float, z: float) -> None:
    for value in (x, y, z):
        if not math.isfinite(value):
            raise PickPlaceConfigError(f"{where} 좌표에 숫자가 아닌 값이 있습니다")
    if math.hypot(x, y) > FR5_REACH_M:
        raise PickPlaceConfigError(
            f"{where} ({x:.3f}, {y:.3f}) m 가 FR5 작업 반경 {FR5_REACH_M} m 밖입니다")


def _require(cfg: PickPlaceConfig) -> None:
    if cfg.missing:
        raise PickPlaceConfigError("Pick·Place 설정 미완료: " + ", ".join(cfg.missing))


def size_of(item_code: str) -> str:
    """품목 코드 '1x2_purple' → 크기 '1x2'."""
    size = str(item_code).split("_", 1)[0]
    if size not in ("1x1", "1x2", "2x2"):
        raise PickPlaceConfigError(f"품목 코드에서 크기를 알 수 없습니다: {item_code!r}")
    return size


# ---------------- 경로 ----------------
def lift_steps(cfg: PickPlaceConfig, current: PoseMM, stage: str) -> List[Step]:
    """지금 위치에서 z 만 safe_height 로 올린다. 이미 높으면 빈 목록 (D09 5.2 SAFE_LIFT)."""
    _require(cfg)
    safe_mm = cfg.safe_height_m * 1000.0
    if current.z >= safe_mm - 1.0:
        return []
    up = PoseMM(current.x, current.y, safe_mm, current.rx, current.ry, current.rz)
    return [Step(stage, "안전 높이로 수직 상승", up, cfg.v_slow)]


def plan_pick(cfg: PickPlaceConfig, *, source_type: int, item_code: str,
              top_xyz_m: Sequence[float], grasp_yaw_rad: float,
              current: PoseMM) -> Dict[str, List[Step]]:
    """Pick 단계별 이동 (approach → descend → close → lift). close 는 그리퍼만 움직이므로 빈 목록이다."""
    _require(cfg)
    if source_type == SOURCE_BOX:
        # 12-02 전 (한 줄이었다):
        # raise PickPlaceConfigError("SOURCE_BOX(상자 꺼내기)는 아직 구현하지 않았습니다
        #                             (D09 5.3, V9 실측 후)")
        # [이력] 12-02 문강호 상자 꺼내기는 고정 자세(BOX_ABOVE_·BOX_PICK_)로만 간다.
        #        node.py 가 이 함수 전에 그쪽으로 보낸다
        raise PickPlaceConfigError(
            "SOURCE_BOX(상자 꺼내기)는 좌표 방식으로 하지 않습니다. "
            "cell.yaml BOX_ABOVE_<상자 종류>·BOX_PICK_<상자 종류> 교시 좌표로 갑니다")
    if source_type not in (SOURCE_SLOT, SOURCE_HOLE, SOURCE_POSE):
        raise PickPlaceConfigError(f"알 수 없는 source_type: {source_type}")

    x, y, top = (float(v) for v in top_xyz_m)
    _check_position("집을 블록 윗면", x, y, top)
    size = size_of(item_code)
    if size not in cfg.grip_depth_m:
        raise PickPlaceConfigError(f"gripper.grip_depth_mm.{size} 가 없습니다")
    depth = cfg.grip_depth_m[size]
    if source_type == SOURCE_HOLE:
        # 구멍에서 다시 뺄 때는 가이드 벽 위로 나온 부분만 잡는다: min(깊이, 나온 높이 − 3 mm) (D09 5.3)
        depth = min(depth, max(0.0, cfg.protrusion_above_wall_m - 0.003))
        if depth <= 0.0:
            raise PickPlaceConfigError("구멍 위로 나온 높이가 3 mm 이하라 잡을 수 없습니다")
    if top + cfg.approach_m >= cfg.safe_height_m:
        raise PickPlaceConfigError("블록 윗면 + approach 가 safe_height 보다 높습니다. heights 값을 확인하세요")

    yaw = choose_yaw(math.degrees(grasp_yaw_rad), current.rz)
    safe, above, grip_z = cfg.safe_height_m, top + cfg.approach_m, top - depth
    return {
        "approach": lift_steps(cfg, current, "approach") + [
            Step("approach", "안전 높이에서 블록 위로 이동", down_pose(x, y, safe, yaw), cfg.v_fast),
            Step("approach", f"블록 위 {cfg.approach_m * 1000:.0f} mm 로 하강", down_pose(x, y, above, yaw), cfg.v_fast),
        ],
        "descend": [
            Step("descend", f"윗면 아래 {depth * 1000:.1f} mm 까지 천천히 하강", down_pose(x, y, grip_z, yaw), cfg.v_slow),
        ],
        "close": [],
        "lift": [
            Step("lift", "approach 높이로 천천히 상승", down_pose(x, y, above, yaw), cfg.v_slow),
            Step("lift", "안전 높이로 상승", down_pose(x, y, safe, yaw), cfg.v_fast),
        ],
    }


def release_height(cfg: PickPlaceConfig, target_type: int, target_z_m: float) -> float:
    """놓을 때 손가락 끝(TCP) 높이 (m). target_z 의 뜻은 target_type 마다 다르다 (D07 7절, D09 5.4)."""
    if target_type == TARGET_HOLE:
        # target_z = 가이드 벽 윗면. 손가락 끝을 벽 윗면과 이웃 블록 윗면 중 높은 쪽 + 여유에 둔다
        return target_z_m + cfg.neighbor_above_wall_m + cfg.release_above_plate_m
    if target_type == TARGET_SHELF_SLOT:
        return target_z_m + cfg.release_above_slot_m   # target_z = 집기 전에 본 블록 윗면
    if target_type == TARGET_NG_TRAY:
        return target_z_m + cfg.release_above_ng_m     # target_z = NG 트레이 바닥
    raise PickPlaceConfigError(f"지원하지 않는 target_type: {target_type}")


def plan_place(cfg: PickPlaceConfig, *, target_type: int, target_xyz_m: Optional[Sequence[float]],
               hole_yaw_rad: float, current: PoseMM) -> Dict[str, List[Step]]:
    """Place 단계별 이동 (transit → above_target → descend → release → retreat)."""
    _require(cfg)
    if target_type == TARGET_JIG:
        # 12-02 전 (한 줄이었다):
        # raise PickPlaceConfigError("TARGET_JIG(상자를 지그에 놓기)는 아직 구현하지 않았습니다
        #                             (D09 5.4, V9 실측 후)")
        # [이력] 12-02 문강호 지그에 놓기는 고정 자세(JIG_ABOVE·JIG_PLACE)로만 간다.
        #        node.py 가 이 함수 전에 그쪽으로 보낸다
        raise PickPlaceConfigError(
            "TARGET_JIG(상자를 지그에 놓기)는 좌표 방식으로 하지 않습니다. "
            "cell.yaml JIG_ABOVE·JIG_PLACE 교시 좌표로 갑니다")
    if target_type == TARGET_NG_TRAY:
        if cfg.ng_tray_xyz_m is None:
            raise PickPlaceConfigError("cell.yaml ng_tray.center_xy_m·floor_z_m 가 null 입니다")
        target_xyz_m = cfg.ng_tray_xyz_m
    if target_xyz_m is None:
        raise PickPlaceConfigError("target_pose 가 비어 있습니다")
    x, y, z = (float(v) for v in target_xyz_m)
    _check_position("놓을 목표", x, y, z)

    if target_type == TARGET_HOLE:
        # 구멍 긴 축 + 90° 방향으로 닫힌 채 놓는다. 두 후보 중 지금 손목에 가까운 쪽 (D09 4.4의 3)
        yaw = choose_yaw(math.degrees(hole_yaw_rad) + cfg.place_yaw_offset_deg, current.rz)
    else:
        yaw = wrap_deg(current.rz)  # 보관 자리·NG 트레이는 든 방향 그대로 놓는다

    release_z = release_height(cfg, target_type, z)
    above = release_z + cfg.approach_m
    slow_from = release_z + cfg.slow_zone_m
    safe = cfg.safe_height_m
    if above >= safe:
        raise PickPlaceConfigError("놓는 높이 + approach 가 safe_height 보다 높습니다. heights 값을 확인하세요")

    return {
        "transit": lift_steps(cfg, current, "transit") + [
            Step("transit", "안전 높이를 유지하며 목표 위로 이동", down_pose(x, y, safe, yaw), cfg.v_fast),
        ],
        "above_target": [
            Step("above_target", f"목표 위 {cfg.approach_m * 1000:.0f} mm 로 하강", down_pose(x, y, above, yaw), cfg.v_fast),
        ],
        "descend": [
            Step("descend", "느린 구간 위까지 하강", down_pose(x, y, slow_from, yaw), cfg.v_fast),
            Step("descend", "놓는 높이까지 천천히 하강", down_pose(x, y, release_z, yaw), cfg.v_slow),
        ],
        "release": [],
        "retreat": [
            Step("retreat", "approach 높이로 상승", down_pose(x, y, above, yaw), cfg.v_slow),
            Step("retreat", "안전 높이로 상승", down_pose(x, y, safe, yaw), cfg.v_fast),
        ],
    }


def pick_result_code(grip_state: int, verified: bool) -> int:
    """들어 올린 직후 간격으로 Pick 결과 코드를 정한다 (D09 5.3). verified=false 면 판정하지 않는다."""
    HOLDING, EMPTY, ABNORMAL = 0, 1, 2
    if not verified:
        return 0
    return {HOLDING: 0, EMPTY: 103, ABNORMAL: 104}.get(grip_state, 0)


# =====================================================================
# 고정 자세 Pick·Place (교시한 위 자세 + 집기·놓기 점). 로봇·ROS 없이 시험할 수 있는 순수 계산이다.
#
# 팀원이 WebApp(Tool 0)으로 잰 값을 쓴다. 카메라 없이 시연하기 위한 경로이며 문서 설계 밖의 추가다.
#   cell.yaml poses_deg        SLOT_ABOVE_<slot_id>, HOLE_ABOVE_<hole_index>  (관절값, MoveJ)
#   cell.yaml taught_points_mm SLOT_PICK_<slot_id>,  HOLE_PLACE_<hole_index>  ([x, y, z] mm, MoveL)
# 순서: 위 자세로 MoveJ → 지금 손목 방향 그대로 목표 점까지 수직 MoveL → 그리퍼 → 위 자세 높이로 수직 MoveL.
# 이름 규칙은 SLOT_VIEW_<slot_id> 를 따른다 (D07 GoPose). hole_index 는 0부터 (D07).
# =====================================================================

TAUGHT_MAX_XY_MM = 5.0      # 위 자세와 목표 점의 x, y 차이 허용값. 넘으면 수직 이동이 아니므로 거부
TAUGHT_MAX_DROP_MM = 400.0  # 위 자세에서 목표 점까지 내려가는 거리 상한 (교시 실수 방지)


def normalize_slot_id(slot_id: Any) -> str:
    """'s1', ' S1 ', '1' → 'S1'. 형식이 아니면 PickPlaceConfigError."""
    text = str(slot_id).strip().upper()
    if text.isdigit():
        text = "S" + text
    if len(text) < 2 or text[0] != "S" or not text[1:].isdigit():
        raise PickPlaceConfigError(f"slot_id 형식이 아닙니다: {slot_id!r} (예: S1)")
    return "S" + str(int(text[1:]))


def slot_taught_names(slot_id: Any) -> Tuple[str, str]:
    """보관 자리의 (위 자세 이름, 집기 점 이름)."""
    slot = normalize_slot_id(slot_id)
    return f"SLOT_ABOVE_{slot}", f"SLOT_PICK_{slot}"


def hole_taught_names(hole_index: int) -> Tuple[str, str]:
    """상자 구멍의 (위 자세 이름, 놓기 점 이름). hole_index 는 0부터."""
    index = int(hole_index)
    if index < 0:
        raise PickPlaceConfigError(f"hole_index 는 0 이상이어야 합니다: {hole_index}")
    return f"HOLE_ABOVE_{index}", f"HOLE_PLACE_{index}"


def load_taught_points(cell: Dict[str, Any]) -> Tuple[Dict[str, Tuple[float, float, float]], List[str]]:
    """cell.yaml taught_points_mm 를 읽는다. (쓸 수 있는 점, 형식이 틀려 뺀 이름과 이유) 를 돌려준다.

    칸이 없으면 빈 사전이다. 틀린 점 하나 때문에 노드 전체를 멈추지 않고, 그 점만 쓰지 않는다.
    """
    section = cell.get("taught_points_mm") if isinstance(cell, dict) else None
    points: Dict[str, Tuple[float, float, float]] = {}
    errors: List[str] = []
    if section is None:
        return points, errors
    if not isinstance(section, dict):
        return points, ["taught_points_mm 는 이름: [x, y, z] 매핑이어야 합니다"]
    for name, value in section.items():
        if value is None:
            continue
        if (not isinstance(value, (list, tuple)) or len(value) != 3
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in value)
                or not all(math.isfinite(float(v)) for v in value)):
            errors.append(f"{name}: [x, y, z] 숫자 세 개가 아닙니다 ({value!r})")
            continue
        points[str(name)] = (float(value[0]), float(value[1]), float(value[2]))
    return points, errors


def require_taught_speeds(cfg: PickPlaceConfig) -> None:
    """고정 자세 경로가 쓰는 값(속도 두 개, 느린 구간)만 확인한다. 다른 null 은 상관없다."""
    needed = ("robot.v_movel_fast", "robot.v_movel_slow", "heights.slow_zone_mm")
    missing = [key for key in needed if key in cfg.missing]
    if missing:
        raise PickPlaceConfigError("고정 자세 Pick·Place 설정 미완료: " + ", ".join(missing))


def plan_vertical(above: PoseMM, point_mm: Sequence[float], *, slow_zone_mm: float,
                  v_fast: float, v_slow: float, stage_down: str, stage_up: str,
                  check_xy: bool = True) -> Tuple[List[Step], List[Step]]:
    """위 자세 TCP(above)에서 목표 점까지 수직으로 내려가고 다시 올라오는 직선 이동 목록.

    내려갈 때: 목표 + slow_zone 까지 v_fast → 목표까지 v_slow.
    올라올 때: 목표 + slow_zone 까지 v_slow → 위 자세(above)까지 v_fast.
    손목 방향(rx, ry, rz)은 위 자세 그대로 쓴다. 위 자세와 목표가 같은 수직선 위가 아니면 거부한다.
    """
    x, y, z = (float(v) for v in point_mm)
    if not all(math.isfinite(v) for v in (x, y, z)):
        raise PickPlaceConfigError("목표 점에 숫자가 아닌 값이 있습니다")
    if not (float(v_fast) > 0.0 and float(v_slow) > 0.0):
        raise PickPlaceConfigError("v_movel_fast·v_movel_slow 는 0보다 커야 합니다")
    xy_gap = math.hypot(above.x - x, above.y - y)
    if check_xy and xy_gap > TAUGHT_MAX_XY_MM:
        raise PickPlaceConfigError(
            f"위 자세와 목표 점의 x, y 가 {xy_gap:.1f} mm 다릅니다 (허용 {TAUGHT_MAX_XY_MM} mm). "
            "같은 자리의 위 자세와 점인지 확인하세요")
    drop = above.z - z
    if drop <= 0.0:
        raise PickPlaceConfigError(
            f"목표 점 z={z:.1f} mm 가 위 자세 z={above.z:.1f} mm 보다 낮지 않습니다")
    if drop > TAUGHT_MAX_DROP_MM:
        raise PickPlaceConfigError(
            f"위 자세에서 목표까지 {drop:.0f} mm 내려가야 합니다 (상한 {TAUGHT_MAX_DROP_MM:.0f} mm)")

    rx, ry, rz = above.rx, above.ry, above.rz
    slow = max(0.0, float(slow_zone_mm))
    target = PoseMM(x, y, z, rx, ry, rz)
    down: List[Step] = []
    up: List[Step] = []
    if slow > 0.0 and drop > slow:
        near = PoseMM(x, y, z + slow, rx, ry, rz)
        down.append(Step(stage_down, f"목표 위 {slow:.0f} mm 까지 하강", near, float(v_fast)))
        down.append(Step(stage_down, "목표까지 천천히 하강", target, float(v_slow)))
        up.append(Step(stage_up, f"목표 위 {slow:.0f} mm 까지 천천히 상승", near, float(v_slow)))
        up.append(Step(stage_up, "위 자세 높이로 상승", above, float(v_fast)))
    else:
        down.append(Step(stage_down, "목표까지 천천히 하강", target, float(v_slow)))
        up.append(Step(stage_up, "위 자세 높이로 천천히 상승", above, float(v_slow)))
    return down, up


# =====================================================================
# 상자 꺼내기·지그에 놓기 (고정 자세, 12-02 추가). 로봇·ROS 없이 시험할 수 있는 순수 계산이다.
#
# D09 5.3·5.4 는 LocateBox 의 상자 자세로 잡을 곳을 계산하게 적었지만, 시연은 블록과 같은
# 교시 좌표로 한다 (12-02 문강호, 팀 합의). 상자를 대기 자리·지그에 늘 같은 자리·방향으로 둔다.
#   cell.yaml poses_deg        BOX_ABOVE_<상자 종류>
#       대기 자리 상자의 긴 벽 가운데 위 (관절값, MoveJ)
#   cell.yaml taught_points_mm BOX_PICK_<상자 종류>
#       긴 벽을 잡는 점 ([x, y, z] mm, Tool 0, MoveL)
#   cell.yaml poses_deg        JIG_ABOVE[_<상자 종류>]
#       지그 위 자세
#   cell.yaml taught_points_mm JIG_PLACE[_<상자 종류>]
#       지그에 내려놓는 점 (종류 이름이 붙은 쪽이 먼저)
# 순서는 블록 고정 자세와 같다: 위 자세 MoveJ → 수직 MoveL → 그리퍼 → 수직 MoveL.
# 다른 점: 상자 벽이 다 빠질 때까지(heights.box_slow_zone_mm) 느리게 움직이고, 간격 판정을
#          상자 벽 두께(약 3 mm)로 따로 한다. 블록 기준(빈손 5 mm 이하)이면 상자를 잡아도
#          빈손이 된다 (boxes.yaml structure.grip 주석의 TODO(B)).
# =====================================================================

# taught_points_mm 의 점 이름 앞부분 → 짝이 되는 poses_deg 위 자세 이름 앞부분
TAUGHT_PAIR_PREFIXES: Tuple[Tuple[str, str], ...] = (
    ("SLOT_PICK_", "SLOT_ABOVE_"),
    ("HOLE_PLACE_", "HOLE_ABOVE_"),
    ("BOX_PICK_", "BOX_ABOVE_"),
    ("JIG_PLACE", "JIG_ABOVE"),   # JIG_PLACE → JIG_ABOVE, JIG_PLACE_PREMIUM → JIG_ABOVE_PREMIUM
)

# kitting_interfaces/msg/GripState.msg 와 같은 값
# (gripper.py 의 HOLDING·EMPTY·ABNORMAL·UNKNOWN 과 같다)
GRIP_HOLDING, GRIP_EMPTY, GRIP_ABNORMAL, GRIP_UNKNOWN = 0, 1, 2, 3


def taught_above_name(point_name: str) -> Optional[str]:
    """taught_points_mm 의 점 이름 → 짝이 되는 위 자세 이름. 규칙에 없는 이름이면 None.

    예: SLOT_PICK_S1 → SLOT_ABOVE_S1, BOX_PICK_PREMIUM → BOX_ABOVE_PREMIUM, JIG_PLACE → JIG_ABOVE
    """
    for point_prefix, above_prefix in TAUGHT_PAIR_PREFIXES:
        if str(point_name).startswith(point_prefix):
            return above_prefix + str(point_name)[len(point_prefix):]
    return None


def normalize_box_type(box_type: Any) -> str:
    """' premium ' → 'PREMIUM'. 영문 대문자·숫자·밑줄이 아니면 PickPlaceConfigError.

    [호출] node.py 의 상자 Pick (goal.item_code 에 상자 종류가 온다, D07 7절)
    """
    text = str(box_type).strip().upper()
    if not text or not all(char.isascii() and (char.isalnum() or char == "_") for char in text):
        raise PickPlaceConfigError(f"상자 종류 형식이 아닙니다: {box_type!r} (예: PREMIUM, BASIC)")
    return text


def box_taught_names(box_type: Any) -> Tuple[str, str]:
    """상자 대기 자리의 (위 자세 이름, 잡는 점 이름).

    예: PREMIUM → (BOX_ABOVE_PREMIUM, BOX_PICK_PREMIUM)
    """
    kind = normalize_box_type(box_type)
    return f"BOX_ABOVE_{kind}", f"BOX_PICK_{kind}"


def jig_taught_candidates(box_type: Optional[str]) -> List[Tuple[str, str]]:
    """지그의 (위 자세 이름, 놓는 점 이름) 후보. 앞에서부터 찾는다.

    상자 종류를 알면 종류 전용(JIG_ABOVE_<종류>, JIG_PLACE_<종류>)이 먼저, 공용(JIG_ABOVE,
    JIG_PLACE)이 다음이다.
    [!] Place.action Goal 에는 상자 종류가 없다. node.py 가 바로 전 Pick(SOURCE_BOX)의 종류를 기억해
        넘긴다.
    """
    pairs: List[Tuple[str, str]] = []
    if box_type:
        kind = normalize_box_type(box_type)
        pairs.append((f"JIG_ABOVE_{kind}", f"JIG_PLACE_{kind}"))
    pairs.append(("JIG_ABOVE", "JIG_PLACE"))
    return pairs


def box_slow_zone_mm(cfg: PickPlaceConfig) -> float:
    """상자를 들고·내려놓을 때 느리게 움직이는 구간 (mm).

    heights.box_slow_zone_mm 이고, null 이면 heights.slow_zone_mm 를 쓴다.
    """
    zone_m = cfg.box_slow_zone_m if cfg.box_slow_zone_m is not None else cfg.slow_zone_m
    return float(zone_m) * 1000.0


def interpolate_width_mm(table: Sequence[Sequence[float]], percent: float) -> float:
    """gripper.yaml percent_to_mm 표를 선형 보간해 위치 % 를 손가락 간격 (mm) 으로 바꾼다.

    gripper.Gripper._percent_to_width 와 같은 계산이다. 다 닫힘(close_percent) 간격을 구할 때 쓴다.
    """
    points = sorted((float(p), float(w)) for p, w in table)
    if len(points) < 2:
        raise PickPlaceConfigError("gripper.yaml percent_to_mm 에 두 점 이상이 필요합니다")
    value = float(percent)
    if value <= points[0][0]:
        return points[0][1]
    if value >= points[-1][0]:
        return points[-1][1]
    # zip(..., strict=False): 두 목록 길이가 하나 다르다 (점과 그다음 점을 짝짓는다)
    for (p0, w0), (p1, w1) in zip(points, points[1:], strict=False):
        if p0 <= value <= p1:
            return w0 + (value - p0) / (p1 - p0) * (w1 - w0)
    return points[-1][1]


def box_grip_state(width_mm: float, verified: bool, wall_mm: Optional[float],
                   closed_width_mm: float, tolerance_mm: float) -> int:
    """상자 긴 벽을 잡은 뒤의 간격 판정 (GripState 값). 블록 판정(gripper.read_state) 대신 쓴다.

    [인자] wall_mm         잡은 벽 두께 (mm). Goal 의 expected_width_mm,
                           0 이면 boxes.yaml grip.wall_thickness_mm
           closed_width_mm 빈손으로 끝까지 닫았을 때 간격
                           (mm, percent_to_mm 표의 close_percent 값)
           tolerance_mm    벽 두께와 이만큼까지 다르면 잡은 것으로 본다
                           (gripper.yaml width_tolerance_mm)
    [반환] verified 가 false 이거나 벽 두께를 모르면 UNKNOWN (판정하지 않는다, D09 5.3)
           간격 ≤ (다 닫힘 + 벽 두께) / 2      → EMPTY   (빈손, 103)
           |간격 - 벽 두께| ≤ tolerance_mm     → HOLDING (잡음)
           그 밖                               → ABNORMAL (비스듬히 잡음, 104)
    [!] 벽 3 mm, 다 닫힘 1.09 mm 이면 빈손 기준은 약 2.0 mm 다 (boxes.yaml structure.grip 주석의
        예와 같다).
    """
    if not verified or wall_mm is None or wall_mm <= 0.0:
        return GRIP_UNKNOWN
    empty_limit = (float(closed_width_mm) + float(wall_mm)) / 2.0
    if width_mm <= empty_limit:
        return GRIP_EMPTY
    if abs(width_mm - float(wall_mm)) <= float(tolerance_mm):
        return GRIP_HOLDING
    return GRIP_ABNORMAL
