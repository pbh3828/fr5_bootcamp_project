"""
==============================================================================
fake_config.py
가짜 노드가 쓰는 설정(products.yaml, boxes.yaml, cell.yaml)을 읽는 순수 Python 모듈이다.

[하는 일]
  - 세 파일을 한 번 읽어 가짜 노드에 필요한 값만 dataclass로 돌려준다.
  - 단위가 붙은 키(_mm, _deg)는 읽을 때 SI(m, rad)로 바꾼다.
  - cell.yaml과 boxes.yaml structure의 null(실측 전 값)은 0.0으로 읽고, 어떤 키였는지
    null_keys에 모은다. 노드는 이 목록을 WARN 로그로 한 번 남긴다.
[사용] cfg = load_fake_config("<kitting_bringup>/config")
[설정] products.yaml (D10 9.1), boxes.yaml (D10 9.2), cell.yaml (D09 9.1).
       모두 kitting_bringup/config. 이 모듈은 읽기만 한다.
[근거] D06 6절 (가짜 모드와 실물 모드는 같은 설정 파일), CONVENTIONS 3절 (단위)
[설계서와의 차이] cell.yaml과 boxes.yaml structure의 null을 0.0으로 읽는다 (제안).
                  실측 전에도 가짜 모드로 전체 흐름을 돌리기 위해서다.
==============================================================================
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

#: 설정 폴더 안의 파일 이름 (D06 6절)
PRODUCTS_FILE = "products.yaml"
BOXES_FILE = "boxes.yaml"
CELL_FILE = "cell.yaml"

#: cell.yaml에 joint_names가 없을 때 쓰는 관절 이름 (D09 9.1 robot.joint_names)
DEFAULT_JOINT_NAMES = ("j1", "j2", "j3", "j4", "j5", "j6")


class FakeConfigError(ValueError):
    """설정 파일이 없거나 형식이 틀릴 때 낸다. 노드는 이유를 남기고 시작하지 않는다."""


# ---------------- 데이터 ----------------
# @dataclass: 필드만 적으면 __init__ 등을 만들어 주는 문법. frozen=True면 값을 못 바꾼다.


@dataclass(frozen=True)
class FakeProduct:
    """품목 하나 (products.yaml의 한 항목)."""

    #: 품목 코드 <크기>_<색>, 예: 1x2_purple (D07 2절)
    item_code: str
    #: 크기 "1x1" | "1x2" | "2x2"
    size: str
    #: 이 품목이 쌓이는 자리 S1~S9
    slot_id: str
    #: 자리에 쌓을 수 있는 최대 개수 (1x1·1x2는 4, 2x2는 2)
    capacity: int
    #: 블록 하나가 더미 높이에 더하는 값 (m). 설정의 stack_height_mm을 바꾼 것
    stack_height_m: float
    #: 잡는 폭 (mm). 사람이 읽는 값이라 mm 그대로 둔다 (D07 2절 단위 예외)
    grip_width_mm: float


@dataclass(frozen=True)
class FakeHole:
    """상자 구멍 하나 (boxes.yaml holes의 한 항목). 위치는 상자 좌표 기준이다."""

    #: 구멍 번호 (0부터)
    hole_index: int
    #: 구멍 크기 "1x1" | "1x2" | "2x2"
    hole_size: str
    #: 상자 좌표에서의 위치 (m). 원점은 상자 안 마커 중심, x는 긴 변을 따라 1x1 쪽 (D06 2.1)
    x_m: float
    y_m: float
    #: 구멍 긴 축 방향 (rad)
    yaw_rad: float
    #: 가이드 벽 윗면에서 블록이 놓이는 면까지 (m). boxes.yaml structure.depth_by_size_mm의
    #: 이 구멍 크기 값이다. 실측 전(null)이면 0.0
    depth_m: float
    #: 제대로 끼웠을 때 블록 윗면 높이 (m, 받침판 윗면 = 마커 면 기준).
    #: boxes.yaml structure.seated_top_by_size_mm 의 이 구멍 크기 값이다 (11/27 BASIC 2x2 구멍에
    #: 4 mm 판을 깐 뒤로 세 크기가 같다). 실측 전(null)이면 0.0
    seated_top_m: float


@dataclass(frozen=True)
class FakeBox:
    """상자 종류 하나 (BASIC 또는 PREMIUM)."""

    box_type: str
    #: 상자 안 마커 번호 (D08 마커 표)
    marker_id: int
    #: hole_index 순서로 정렬한 구멍 목록
    holes: tuple[FakeHole, ...]

    def hole(self, hole_index: int) -> FakeHole | None:
        """번호로 구멍을 찾는다. 없으면 None."""
        for hole in self.holes:
            if hole.hole_index == hole_index:
                return hole
        return None


@dataclass(frozen=True)
class FakeSlot:
    """보관 자리 하나 (cell.yaml slots의 한 항목). 모두 base_link 기준이다."""

    slot_id: str
    #: 자리 중심 (m). 실측 전(null)이면 0.0
    x_m: float
    y_m: float
    #: 자리 바닥 높이 (m). 실측 전(null)이면 0.0
    floor_z_m: float
    #: 블록 방향 (rad). 실측 전(null)이면 0.0
    yaw_rad: float


@dataclass(frozen=True)
class FakeConfig:
    """가짜 노드가 쓰는 설정 전체."""

    #: item_code → 품목
    products: dict[str, FakeProduct]
    #: box_type → 상자
    boxes: dict[str, FakeBox]
    #: slot_id → 자리
    slots: dict[str, FakeSlot]
    #: NG 트레이 놓는 위치 (m, base_link)
    ng_tray_xyz_m: tuple[float, float, float]
    #: 이름 붙은 자세 → 관절 각 (rad). 티칭 전(null)이면 None
    poses_rad: dict[str, tuple[float, ...] | None]
    #: /joint_states에 쓰는 관절 이름
    joint_names: tuple[str, ...]
    #: null이라 0.0으로 읽은 키 목록 (WARN 로그용). boxes.yaml의 키는 파일 이름을 앞에 붙인다
    null_keys: tuple[str, ...]
    #: box_type → 상자 대기 자리에서 그 상자의 기준 자세 (x, y, z, yaw) (m, rad, base_link).
    #: cell.yaml box_stage. 실측 전(null)이면 0.0
    # field(default_factory=dict): 객체마다 새 빈 사전을 만들게 하는 dataclass 문법
    box_stage: dict[str, tuple[float, float, float, float]] = field(default_factory=dict)

    def product_for_slot(self, slot_id: str) -> FakeProduct | None:
        """그 자리에 쌓이는 품목을 찾는다. 없으면 None."""
        for product in self.products.values():
            if product.slot_id == slot_id:
                return product
        return None

    def items_of_size(self, size: str) -> list[str]:
        """크기가 같은 품목 코드를 products.yaml 순서로 돌려준다."""
        return [p.item_code for p in self.products.values() if p.size == size]


# ---------------- 읽기 ----------------


def load_fake_config(config_dir: str | Path) -> FakeConfig:
    """설정 폴더에서 세 파일을 읽어 FakeConfig를 만든다.

    [호출] 가짜 노드가 시작할 때 한 번 (node_base.FakeNodeBase)
    [인자] config_dir: products.yaml, boxes.yaml, cell.yaml이 있는 폴더
    [예외] FakeConfigError: 파일이 없거나 형식이 틀림
    """
    folder = Path(config_dir)
    products = parse_products(_read_yaml(folder / PRODUCTS_FILE))
    box_null_keys: list[str] = []
    boxes = parse_boxes(_read_yaml(folder / BOXES_FILE), box_null_keys)
    slot_ids = sorted({p.slot_id for p in products.values()})
    cell_data = _read_yaml(folder / CELL_FILE)
    slots, ng_tray, poses, joints, null_keys = parse_cell(cell_data, slot_ids)
    box_stage = parse_box_stage(cell_data, null_keys)
    null_keys = null_keys + box_null_keys
    return FakeConfig(
        products=products,
        boxes=boxes,
        slots=slots,
        ng_tray_xyz_m=ng_tray,
        poses_rad=poses,
        joint_names=joints,
        null_keys=tuple(null_keys),
        box_stage=box_stage,
    )


def parse_products(data: Any) -> dict[str, FakeProduct]:
    """products.yaml 내용을 품목 사전으로 바꾼다 (D10 9.1).

    [인자] data: yaml.safe_load 결과. 최상위에 products 목록이 있어야 한다.
    [예외] FakeConfigError: products가 없거나 항목에 필요한 키가 없음
    """
    items = _get(data, "products", PRODUCTS_FILE)
    if not isinstance(items, list) or not items:
        raise FakeConfigError(f"{PRODUCTS_FILE}: products는 비어 있지 않은 목록이어야 한다")
    products: dict[str, FakeProduct] = {}
    for index, raw in enumerate(items):
        where = f"{PRODUCTS_FILE} products[{index}]"
        product = FakeProduct(
            item_code=str(_get(raw, "item_code", where)),
            size=str(_get(raw, "size", where)),
            slot_id=str(_get(raw, "slot_id", where)),
            capacity=int(_get(raw, "capacity", where)),
            stack_height_m=float(_get(raw, "stack_height_mm", where)) / 1000.0,
            grip_width_mm=float(raw.get("grip_width_mm", 25.0)),
        )
        if product.item_code in products:
            raise FakeConfigError(f"{where}: item_code {product.item_code}가 두 번 나온다")
        products[product.item_code] = product
    return products


def parse_boxes(data: Any, null_keys: list[str] | None = None) -> dict[str, FakeBox]:
    """boxes.yaml 내용을 상자 사전으로 바꾼다 (D10 9.2).

    [인자] data: yaml.safe_load 결과. 최상위에 boxes 맵(BASIC, PREMIUM)이 있어야 한다.
           null_keys: structure 블록에서 null이라 0.0으로 읽은 키를 여기에 더한다 (없으면 버림)
    [예외] FakeConfigError: boxes가 없거나 구멍 항목에 필요한 키가 없음
    [주의] 구멍 깊이와 끼운 높이는 구멍마다가 아니라 structure 블록에 한 번 적혀 있다
           (두 상자 같은 구조, 11/24 확정). 실측 전 null은 오류가 아니고 0.0으로 읽는다 (제안).
    """
    nulls: list[str] = [] if null_keys is None else null_keys
    structure = data.get("structure") if isinstance(data, dict) else None
    structure = structure if isinstance(structure, dict) else {}
    depth_by_size = structure.get("depth_by_size_mm")
    depth_by_size = depth_by_size if isinstance(depth_by_size, dict) else {}
    seated_by_size = structure.get("seated_top_by_size_mm")
    seated_by_size = seated_by_size if isinstance(seated_by_size, dict) else {}
    where_structure = f"{BOXES_FILE} structure"
    #: 구멍 크기 → 깊이 (m). 쓰는 크기만 한 번씩 읽어 null_keys에 겹쳐 적지 않는다
    depth_m: dict[str, float] = {}
    #: 구멍 크기 → 끼운 블록 윗면 높이 (m). 깊이와 같은 방식으로 크기마다 한 번씩 읽는다
    seated_top_m: dict[str, float] = {}
    raw_boxes = _get(data, "boxes", BOXES_FILE)
    if not isinstance(raw_boxes, dict) or not raw_boxes:
        raise FakeConfigError(f"{BOXES_FILE}: boxes는 비어 있지 않은 맵이어야 한다")
    boxes: dict[str, FakeBox] = {}
    for box_type, raw_box in raw_boxes.items():
        where = f"{BOXES_FILE} boxes.{box_type}"
        holes: list[FakeHole] = []
        for raw in _get(raw_box, "holes", where):
            xy_mm = _get(raw, "xy_mm", where)
            hole_size = str(_get(raw, "hole_size", where))
            if hole_size not in depth_m:
                key = f"{where_structure}.depth_by_size_mm.{hole_size}"
                depth_m[hole_size] = _num(depth_by_size.get(hole_size), key, nulls) / 1000.0
                key = f"{where_structure}.seated_top_by_size_mm.{hole_size}"
                seated_top_m[hole_size] = _num(seated_by_size.get(hole_size), key, nulls) / 1000.0
            holes.append(
                FakeHole(
                    hole_index=int(_get(raw, "hole_index", where)),
                    hole_size=hole_size,
                    x_m=float(xy_mm[0]) / 1000.0,
                    y_m=float(xy_mm[1]) / 1000.0,
                    yaw_rad=math.radians(float(raw.get("yaw_deg", 0.0))),
                    depth_m=depth_m[hole_size],
                    seated_top_m=seated_top_m[hole_size],
                )
            )
        # lambda: 이름 없는 한 줄 함수. 여기서는 정렬 기준(구멍 번호)을 준다.
        holes.sort(key=lambda h: h.hole_index)
        boxes[str(box_type)] = FakeBox(
            box_type=str(box_type),
            marker_id=int(raw_box.get("marker_id", 0)),
            holes=tuple(holes),
        )
    return boxes


def parse_cell(
    data: Any, slot_ids: list[str]
) -> tuple[
    dict[str, FakeSlot],
    tuple[float, float, float],
    dict[str, tuple[float, ...] | None],
    tuple[str, ...],
    list[str],
]:
    """cell.yaml에서 가짜 노드가 쓰는 부분만 읽는다 (D09 9.1).

    [인자] data: yaml.safe_load 결과 (비어 있어도 됨)
           slot_ids: products.yaml이 쓰는 자리. cell.yaml에 없어도 0.0으로 만든다.
    [반환] (자리 사전, NG 트레이 xyz, 자세 사전, 관절 이름, null이었던 키 목록)
    [주의] null은 오류가 아니다. B가 실측해 채우기 전까지 0.0으로 읽는다 (제안).
    """
    cell = data if isinstance(data, dict) else {}
    null_keys: list[str] = []

    raw_slots = cell.get("slots") or {}
    slots: dict[str, FakeSlot] = {}
    for slot_id in sorted(set(slot_ids) | set(raw_slots)):
        raw = raw_slots.get(slot_id)
        prefix = f"slots.{slot_id}"
        if not isinstance(raw, dict):
            null_keys.append(prefix)
            raw = {}
        center = raw.get("center_xy_m") or [None, None]
        slots[slot_id] = FakeSlot(
            slot_id=slot_id,
            x_m=_num(center[0], f"{prefix}.center_xy_m[0]", null_keys),
            y_m=_num(center[1], f"{prefix}.center_xy_m[1]", null_keys),
            floor_z_m=_num(raw.get("floor_z_m"), f"{prefix}.floor_z_m", null_keys),
            yaw_rad=math.radians(_num(raw.get("yaw_deg"), f"{prefix}.yaw_deg", null_keys)),
        )

    raw_ng = cell.get("ng_tray") or {}
    ng_center = raw_ng.get("center_xy_m") or [None, None]
    ng_tray = (
        _num(ng_center[0], "ng_tray.center_xy_m[0]", null_keys),
        _num(ng_center[1], "ng_tray.center_xy_m[1]", null_keys),
        _num(raw_ng.get("floor_z_m"), "ng_tray.floor_z_m", null_keys),
    )

    poses: dict[str, tuple[float, ...] | None] = {}
    for name, joints_deg in (cell.get("poses_deg") or {}).items():
        if isinstance(joints_deg, list) and all(v is not None for v in joints_deg):
            poses[str(name)] = tuple(math.radians(float(v)) for v in joints_deg)
        else:
            # 티칭 전 자세는 None으로 둔다. fake_motion은 관절 각 0으로 표시한다.
            poses[str(name)] = None

    robot = cell.get("robot") or {}
    joint_names = tuple(str(n) for n in (robot.get("joint_names") or DEFAULT_JOINT_NAMES))
    return slots, ng_tray, poses, joint_names, null_keys


def parse_box_stage(
    data: Any, null_keys: list[str]
) -> dict[str, tuple[float, float, float, float]]:
    """cell.yaml의 box_stage(상자 대기 자리)를 읽는다 (D09 9.1).

    [반환] box_type → (x, y, z, yaw). null은 0.0으로 읽고 키 이름을 null_keys에 더한다 (제안)
    """
    cell = data if isinstance(data, dict) else {}
    rows = cell.get("box_stage")
    rows = rows if isinstance(rows, dict) else {}
    stage: dict[str, tuple[float, float, float, float]] = {}
    for box_type, raw in rows.items():
        raw = raw if isinstance(raw, dict) else {}
        prefix = f"box_stage.{box_type}"
        xyz = raw.get("xyz_m") or [None, None, None]
        x, y, z = (_num(xyz[i], f"{prefix}.xyz_m[{i}]", null_keys) for i in range(3))
        yaw = math.radians(_num(raw.get("yaw_deg"), f"{prefix}.yaw_deg", null_keys))
        stage[str(box_type)] = (x, y, z, yaw)
    return stage


# ---------------- 내부 도우미 ----------------


def _read_yaml(path: Path) -> Any:
    """YAML 파일 하나를 읽는다. 없으면 FakeConfigError."""
    if not path.is_file():
        raise FakeConfigError(f"설정 파일이 없다: {path}")
    # with: 블록을 나갈 때 파일을 자동으로 닫는 문법
    with path.open(encoding="utf-8") as stream:
        return yaml.safe_load(stream)


def _get(mapping: Any, key: str, where: str) -> Any:
    """맵에서 꼭 있어야 하는 키를 꺼낸다. 없으면 어디서 빠졌는지 알려 준다."""
    if not isinstance(mapping, dict) or key not in mapping or mapping[key] is None:
        raise FakeConfigError(f"{where}: 키 {key}가 없다")
    return mapping[key]


def _num(value: Any, key: str, null_keys: list[str]) -> float:
    """숫자를 읽는다. null이면 0.0을 돌려주고 키 이름을 null_keys에 적는다."""
    if value is None:
        null_keys.append(key)
        return 0.0
    return float(value)
