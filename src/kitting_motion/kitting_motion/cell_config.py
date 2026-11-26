"""cell_config.py - config/cell.yaml 을 읽고 검증한다.

잘못된 값이 있으면 CellConfigError 로 멈춘다(자동 보정 없음).
    cfg = load_cell()              # 기본 경로: <패키지 루트>/config/cell.yaml
    cfg.points["Place9"], cfg.limits, cfg.big_limits, cfg.gripper.grasp_percent
"""
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple, Union

import yaml

from .motions import MotionLimits, TaughtPoint
from .pose_conv import PoseMM

HARD_MAX_SPEED_PCT = 10.0


class CellConfigError(ValueError):
    pass


@dataclass(frozen=True)
class GripperCell:
    index: int
    full_open_mm: float
    grasp_gap_mm: float

    @property
    def grasp_percent(self) -> int:
        return int(round(self.grasp_gap_mm / self.full_open_mm * 100.0))


@dataclass(frozen=True)
class CellConfig:
    name: str
    tool: int
    user: int
    default_speed_pct: float
    points: Dict[str, TaughtPoint]
    limits: MotionLimits
    big_limits: MotionLimits
    gripper: GripperCell
    pick_point: str
    approach_point: str
    place_points: List[str]
    big_hops: List[Tuple[str, str]]


def default_cell_path() -> Path:
    return Path(__file__).resolve().parent.parent / "config" / "cell.yaml"


def _need(d, key, where):
    if not isinstance(d, dict) or key not in d:
        raise CellConfigError(f"{where}: '{key}' 항목이 없습니다")
    return d[key]


def _number(v, where) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise CellConfigError(f"{where}: 숫자가 아닙니다 ({v!r})")
    return float(v)


def _six(v, where) -> Tuple[float, ...]:
    if not isinstance(v, (list, tuple)) or len(v) != 6:
        raise CellConfigError(f"{where}: 숫자 6개가 필요합니다 ({v!r})")
    return tuple(_number(x, where) for x in v)


def load_cell(path: Union[str, Path, None] = None) -> CellConfig:
    p = Path(path) if path else default_cell_path()
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        raise CellConfigError(f"{p} 를 읽을 수 없습니다: {e}") from e
    if not isinstance(raw, dict):
        raise CellConfigError(f"{p}: 최상위가 매핑이 아닙니다")

    pts_raw = _need(raw, "points", "root")
    if not isinstance(pts_raw, dict) or not pts_raw:
        raise CellConfigError("points: 비어 있습니다")
    points = {}
    for name, body in pts_raw.items():
        j = _six(_need(body, "joints_deg", f"points.{name}"), f"points.{name}.joints_deg")
        pose = _six(_need(body, "pose", f"points.{name}"), f"points.{name}.pose")
        points[str(name)] = TaughtPoint(str(name), j, PoseMM(*pose))

    lim = _need(raw, "limits", "root")
    max_speed = _number(_need(lim, "max_speed_pct", "limits"), "limits.max_speed_pct")
    default_speed = _number(_need(lim, "default_speed_pct", "limits"), "limits.default_speed_pct")
    if not 0.0 < max_speed <= HARD_MAX_SPEED_PCT:
        raise CellConfigError(f"limits.max_speed_pct 는 (0, {HARD_MAX_SPEED_PCT}] 이어야 합니다")
    if not 0.0 < default_speed <= max_speed:
        raise CellConfigError("limits.default_speed_pct 는 (0, max_speed_pct] 이어야 합니다")
    kw = dict(
        max_speed_pct=max_speed,
        xyz_margin_mm=_number(_need(lim, "xyz_margin_mm", "limits"), "limits.xyz_margin_mm"),
        joint_margin_deg=_number(_need(lim, "joint_margin_deg", "limits"), "limits.joint_margin_deg"),
        arrive_tol_deg=_number(_need(lim, "arrive_tol_deg", "limits"), "limits.arrive_tol_deg"),
    )
    step = _number(_need(lim, "max_joint_step_deg", "limits"), "limits.max_joint_step_deg")
    big = _number(_need(lim, "big_step_deg", "limits"), "limits.big_step_deg")
    if not 0.0 < step <= big <= 180.0:
        raise CellConfigError("limits: 0 < max_joint_step_deg <= big_step_deg <= 180 이어야 합니다")
    if min(kw["xyz_margin_mm"], kw["joint_margin_deg"]) < 0 or kw["arrive_tol_deg"] <= 0:
        raise CellConfigError("limits: 여유값은 0 이상, arrive_tol_deg 는 0 초과여야 합니다")
    limits = MotionLimits.from_taught(points, max_joint_step_deg=step, **kw)
    big_limits = MotionLimits.from_taught(points, max_joint_step_deg=big, **kw)

    g = _need(raw, "gripper", "root")
    full = _number(_need(g, "full_open_mm", "gripper"), "gripper.full_open_mm")
    gap = _number(_need(g, "grasp_gap_mm", "gripper"), "gripper.grasp_gap_mm")
    if not 0.0 < gap <= full:
        raise CellConfigError(f"gripper.grasp_gap_mm 는 (0, {full}] 이어야 합니다 ({gap})")
    index = _need(g, "index", "gripper")
    if isinstance(index, bool) or not isinstance(index, int) or index < 1:
        raise CellConfigError("gripper.index 는 1 이상의 정수여야 합니다")

    seq = _need(raw, "sequence", "root")
    pick = str(_need(seq, "pick_point", "sequence"))
    approach = str(_need(seq, "approach_point", "sequence"))
    places = [str(x) for x in _need(seq, "place_points", "sequence")]
    hops = [tuple(str(x) for x in h) for h in _need(seq, "big_hops", "sequence")]
    for label, n in [("pick_point", pick), ("approach_point", approach)] + \
                    [("place_points", n) for n in places] + \
                    [("big_hops", n) for h in hops for n in h]:
        if n not in points:
            raise CellConfigError(f"sequence.{label}: 교시점 '{n}' 이(가) points 에 없습니다")
    if any(len(h) != 2 for h in hops):
        raise CellConfigError("sequence.big_hops: [출발, 도착] 쌍이어야 합니다")

    robot = _need(raw, "robot", "root")
    return CellConfig(
        name=str(_need(_need(raw, "cell", "root"), "name", "cell")),
        tool=int(_number(_need(robot, "tool", "robot"), "robot.tool")),
        user=int(_number(_need(robot, "user", "robot"), "robot.user")),
        default_speed_pct=default_speed,
        points=points, limits=limits, big_limits=big_limits,
        gripper=GripperCell(index, full, gap),
        pick_point=pick, approach_point=approach, place_points=places, big_hops=hops,
    )
