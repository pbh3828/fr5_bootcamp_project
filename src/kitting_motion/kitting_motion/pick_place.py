"""Pick·Place 경로를 계산한다 (D09 5.3·5.4). 로봇·ROS 없이 시험할 수 있는 순수 계산이다.

이 파일은 '어디로 어떤 순서로' 움직일지만 정하고 명령은 보내지 않는다.
실제 이동은 ``node.py``가 단계마다 ``Motion.move_linear()``로 실행한다.

[좌표] 모두 base_link 기준 TCP(손가락 끝 사이 중심) 자세다. 단위는 mm·도(Command Server 형식).
       아래를 보는 자세는 rx=180, ry=0, rz=yaw 로 쓴다 (D09 4.3: q = Rz(yaw)·Rx(180°)).
       [미정] 컨트롤러 오일러 순서는 D09 4.2 로 실물 확인 전이다. 지금 값은 고정축 xyz 가정이다.
[높이] 하드코딩하지 않는다. cell.yaml heights, gripper.yaml grip_depth_mm, boxes.yaml structure
       에서 읽고, null 이면 PickPlaceConfigError 로 이동 자체를 막는다.
"""
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .pose_conv import PoseMM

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
        ng_tray_xyz_m=ng_xyz, missing=tuple(missing))


# ---------------- 각도·자세 ----------------
def wrap_deg(angle: float) -> float:
    """각도를 (-180, 180] 로 맞춘다."""
    value = math.fmod(float(angle) + 180.0, 360.0)
    if value <= 0.0:
        value += 360.0
    return value - 180.0


def choose_yaw(candidate_deg: float, current_rz_deg: float) -> float:
    """180° 대칭인 두 후보(candidate, candidate+180) 중 지금 손목 각도에 가까운 쪽을 고른다.

    [D09 4.4] 원래는 카메라가 자리 바깥(camera_side)을 향하는 후보가 먼저다. cell.yaml
    tcp.camera_axis·slots.*.camera_side 가 아직 null 이라 지금은 J6 회전이 적은 쪽을 고른다.
    """
    first = wrap_deg(candidate_deg)
    second = wrap_deg(candidate_deg + 180.0)
    current = wrap_deg(current_rz_deg)
    return min((first, second), key=lambda c: abs(wrap_deg(c - current)))


def down_pose(x_m: float, y_m: float, z_m: float, yaw_deg: float) -> PoseMM:
    """아래를 보는 TCP 자세 (mm, 도)."""
    return PoseMM(x_m * 1000.0, y_m * 1000.0, z_m * 1000.0, 180.0, 0.0, wrap_deg(yaw_deg))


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
        raise PickPlaceConfigError("SOURCE_BOX(상자 꺼내기)는 아직 구현하지 않았습니다 (D09 5.3, V9 실측 후)")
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
        raise PickPlaceConfigError("TARGET_JIG(상자를 지그에 놓기)는 아직 구현하지 않았습니다 (D09 5.4, V9 실측 후)")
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
