"""
==============================================================================
config.py
kitting_bringup/config 의 YAML을 읽어 검사하고, SI 단위로 바꿔 돌려준다.

노드는 시작할 때 load_config()를 한 번 부르고, 그 뒤로는 여기서 만든 객체만
읽는다. 실행 중에 YAML을 고쳐도 노드를 다시 켜야 반영된다(D06 6절).

[설정] kitting_bringup/config 의 products.yaml, boxes.yaml(structure·boxes),
       cell.yaml(slots·ng_tray·box_stage·box_jig만 읽음), task.yaml
[사용] cfg = load_config("/path/to/kitting_bringup/config")
[근거] D10 9절, D06 6절, CONVENTIONS 3절(설정 키 단위), NFR-08(설정 분리)
[!] YAML 키는 _mm, _deg, _s 로 끝나고, 이 파일이 읽을 때 한 번만 m, rad, s 로 바꾼다.
    다른 모듈은 변환하지 않는다. 그래서 이 파일의 속성 이름은 _m, _rad, _s 로 끝난다.
[설계서와의 차이]
    1) task.yaml에 robot_disconnect_timeout_s 키를 더했다. D06 8절 5번의 '1초'를
       코드에 숫자로 쓰지 않기 위해서다(제안).
    2) cell.yaml의 실측 전 값(null)은 None으로 둔다. 쓰는 쪽(node.py)이 임시 처리한다.
    3) task.yaml reobserve.same_xy_tol_mm 이 null 이면 재관찰에서 위치 비교를 하지 않는다
       (제안). D10 9.3은 이 값을 null 로 두고 C가 정한다고 적었다.
    4) boxes.yaml structure 의 벽 두께(grip.wall_thickness_mm)가 null 인 동안 상자를 집고
       놓는 Goal 의 expected_width_mm 에는 0을 넣는다 (제안, BoxStructure.grip_width_mm).
    5) boxes.yaml 의 n_2x2 가 구멍 표의 2x2 구멍 수와 다르면 노드를 시작하지 않는다 (제안).
    6) boxes.yaml structure 의 끼운 높이는 크기별 표 seated_top_by_size_mm 로 읽는다.
       D10 9.2는 한 값 seated_top_mm 이지만, 11/26 실측에서 2x2 가 다른 크기보다 낮게 앉아
       설정 파일의 키가 크기별로 바뀌었다. 11/27 BASIC 2x2 구멍에 4 mm 판을 깔아 세 크기의
       값이 같아졌지만 키는 크기별 그대로다 (boxes.yaml 머리말). C는 이 값을 계산에 쓰지 않고
       파일이 새 형식인지만 확인한다.
==============================================================================
"""

from __future__ import annotations

import math
import os

# dataclass: 필드 선언만으로 __init__ 등을 만들어 주는 데코레이터.
# frozen=True 면 만든 뒤 값을 바꿀 수 없다(설정은 읽기 전용이어야 하므로).
from dataclasses import dataclass
from typing import Any, Mapping

import yaml

#: 품목 크기와 구멍 크기에 쓸 수 있는 값 (D07 2절)
SIZES = ("1x1", "1x2", "2x2")


class ConfigError(Exception):
    """설정 파일이 없거나 값이 맞지 않을 때 낸다. 노드는 이 예외로 시작을 멈춘다 (D10 9.3)."""


# ---------------- 단위 변환 (CONVENTIONS 3절) ----------------
def mm_to_m(value_mm: float) -> float:
    """mm → m."""
    return float(value_mm) / 1000.0


def m_to_mm(value_m: float) -> float:
    """m → mm. 이름이 _mm 로 끝나는 메시지 필드(단위 예외, D07 2절)를 채울 때만 쓴다."""
    return float(value_m) * 1000.0


def deg_to_rad(value_deg: float) -> float:
    """deg → rad."""
    return math.radians(float(value_deg))


# ---------------- 설정 객체 ----------------
@dataclass(frozen=True)
class Product:
    """품목 하나 (products.yaml의 한 항목, D10 9.1)."""

    #: 품목 코드 <크기>_<색>. 예: "1x2_purple"
    item_code: str
    #: "1x1" | "1x2" | "2x2"
    size: str
    color: str
    #: 기록과 보고서에 쓰는 품목 이름. 예: "1x2 보라" (D10 9.1)
    name: str
    #: 이 품목을 두는 보관 자리 (S1~S9). 품목 하나에 자리 하나 (FR-201)
    slot_id: str
    #: 자리에 쌓을 수 있는 최대 개수. 1x1·1x2는 4, 2x2는 2
    capacity: int
    #: 이 개수 이하이면 경고(노랑). 비율이 아니라 개수 기준이다 (11/23 확정)
    warn_at: int
    #: 이 개수 이하이면 위험(빨강 + 팝업)
    critical_at: int
    #: 한 개를 쌓을 때 늘어나는 높이 (m). YAML은 stack_height_mm (25 또는 50)
    stack_height_m: float
    #: 잡는 폭 (m). YAML은 grip_width_mm (모두 25)
    grip_width_m: float
    #: 화면에 보이는 상품 이름. 예: "저염 햄" (D10 9.1, 7.4). YAML에 없으면 name 과 같다 (제안)
    display_name: str = ""

    @property  # @property: 괄호 없이 product.label 처럼 읽게 해 준다.
    def label(self) -> str:
        """문장에 쓰는 품목 표기: "저염 햄 1x2 보라" (상품 이름과 품목 이름, D11 6절 그림).

        [반환] display_name 이 없거나 name 과 같으면 name 만 (제안)
        [주의] 크기는 products.yaml 의 name 그대로 1x2, 2x2 로 적는다. 2×1, 4×1 은 화면이
               품목 목록에 쓰는 표기다 (D11 4.1). C의 문장은 D10 7.4의 예처럼 1x1 꼴이다 (제안)
        """
        if not self.display_name or self.display_name == self.name:
            return self.name
        return f"{self.display_name} {self.name}"


@dataclass(frozen=True)
class HoleSpec:
    """상자 구멍 하나 (boxes.yaml holes의 한 항목, D10 9.2)."""

    #: 구멍 번호 0부터. 끼우는 순서와 같다 (FR-307)
    hole_index: int
    #: "1x1" | "1x2" | "2x2"
    hole_size: str
    #: 상자 좌표(상자 안 마커 중심 원점, x는 긴 변을 따라 1x1 쪽) 위치 (m). YAML은 xy_mm
    xy_m: tuple[float, float]
    #: 구멍의 긴 축 방향 (rad). YAML은 yaw_deg
    yaw_rad: float
    #: 카메라 방향 제약. 상자 구멍은 null → None (D12 6.3)
    camera_side: str | None


@dataclass(frozen=True)
class BoxStructure:
    """두 상자가 함께 쓰는 구조 (boxes.yaml structure, D10 9.2, 11/24 확정).

    윗판이 없다. 2x2는 상자 바닥, 1x1·1x2는 받침판 위에 놓이고 받침판 위 가이드 벽이
    구멍을 나눈다 (D12 6.1). 높이와 벽 두께는 실측 전에 None 이 남는다.
    """

    #: 받침판 윗면 높이 (m, 상자 바닥 위). YAML은 plate_above_floor_mm. 실측 전 None
    plate_above_floor_m: float | None
    #: 받침판 위 가이드 벽 높이 (m). YAML은 guide_wall_mm. 실측 전 None
    guide_wall_m: float | None
    #: 구멍 크기 → 가이드 벽 윗면에서 블록이 놓이는 면까지 (m). YAML은 depth_by_size_mm.
    #: 크기마다 실측 전 None
    depth_by_size_m: Mapping[str, float | None]
    #: 구멍 크기 → 제대로 끼웠을 때 블록 윗면 높이 (m, 받침판 윗면 = 마커 면 기준).
    #: YAML은 seated_top_by_size_mm. 11/26 실측에서 2x2가 낮게 앉아 크기별 표가 되었고,
    #: 11/27 BASIC 2x2 구멍에 4 mm 판을 깐 뒤로는 세 크기의 값이 같다. 크기마다 실측 전 None
    seated_top_by_size_m: Mapping[str, float | None]
    #: 상자를 잡는 곳. YAML은 grip.at ("long_wall_center": 긴 벽 가운데, 11/24 확정)
    grip_at: str
    #: 상자 긴 벽 두께 (m). YAML은 grip.wall_thickness_mm. 실측 전 None
    wall_thickness_m: float | None

    @property
    def grip_width_mm(self) -> float:
        """Pick(SOURCE_BOX)·Place(TARGET_JIG) Goal 의 expected_width_mm 에 넣을 값 (mm).

        [반환] 벽 두께 (D07 7절). 실측 전(null)이면 0.0 (제안): B가 잰 값을 넣기 전까지
               어림값을 보내지 않기 위해서다. 노드는 시작할 때 이 상태를 한 번 경고한다.
        """
        return 0.0 if self.wall_thickness_m is None else m_to_mm(self.wall_thickness_m)


@dataclass(frozen=True)
class BoxSpec:
    """키트 한 종류 (boxes.yaml boxes의 한 항목)."""

    #: "BASIC" | "PREMIUM"
    box_type: str
    #: 상자 안 ArUco 마커 번호 (D08 6절, 11/23 확정)
    marker_id: int
    #: 2x2 구멍 수. A가 마커와 함께 상자 종류를 확인하는 데 쓴다 (K2, D08 5.4).
    #: 구멍 표의 2x2 구멍 수와 같아야 한다 (check_config)
    n_2x2: int
    #: hole_index 순서로 정렬된 구멍 목록
    holes: tuple[HoleSpec, ...]


@dataclass(frozen=True)
class SlotSpec:
    """보관 자리 하나 (cell.yaml slots의 한 항목, D09 9.1). 실측 전에는 None이 남는다."""

    slot_id: str
    #: 자리 중심 (m, base_link). 실측 전 None
    center_xy_m: tuple[float | None, float | None]
    #: 자리 바닥 높이 (m, base_link z). C는 개수 계산에 쓰지 않고(개수는 A가 센다,
    #: D10 7.1), 자리가 비었을 때 재고의 top_height 로만 쓴다. 실측 전 None
    floor_z_m: float | None
    #: 자리의 블록 긴 축 방향 (rad). 실측 전 None
    yaw_rad: float | None
    #: 집을 때 카메라가 향할 바깥쪽: "+x" | "-x" | "+y" | "-y" (FR-306). B가 쓴다
    camera_side: str | None


@dataclass(frozen=True)
class BoxPlace:
    """상자를 두는 곳 하나의 기준 자세 (cell.yaml box_stage.<종류>, box_jig, D09 9.1).

    상자 좌표의 원점(상자 안 마커 중심)이 놓이는 위치와 방향이다. 실측 전에는 None 이 남는다.
    """

    #: 위치 [x, y, z] (m, base_link). 실측 전 None
    xyz_m: tuple[float | None, float | None, float | None]
    #: 상자가 놓인 방향 (rad, base_link). 실측 전 None
    yaw_rad: float | None

    @property  # @property: 괄호 없이 place.measured 처럼 읽게 해 준다.
    def measured(self) -> bool:
        """네 값이 모두 채워졌는지 (실측을 마쳤는지)."""
        return self.yaw_rad is not None and all(v is not None for v in self.xyz_m)

    @property
    def xyz_or_zero(self) -> tuple[float, float, float]:
        """위치 (m). 실측 전(null)인 값은 0.0 으로 본다 (제안, 임시).

        [주의] 실측 전에도 가짜 모드로 주문 흐름을 돌리기 위해서다. 실물에서는 B의 CheckReach 가
               208로 막는다 (D09 9절: null 값이 필요한 동작은 움직이지 않고 208).
        """
        x, y, z = (0.0 if v is None else float(v) for v in self.xyz_m)
        return (x, y, z)

    @property
    def yaw_or_zero(self) -> float:
        """방향 (rad). 실측 전(null)이면 0.0 으로 본다 (제안, 임시)."""
        return 0.0 if self.yaw_rad is None else float(self.yaw_rad)


@dataclass(frozen=True)
class Timeouts:
    """C가 호출할 때 적용하는 시간 제한 (s). 넘으면 206 NODE_TIMEOUT (D07 2절, 제안)."""

    vision_s: float
    go_pose_s: float
    pick_s: float
    place_s: float
    #: 재고 스캔 전체
    scan_s: float


@dataclass(frozen=True)
class TaskConfig:
    """task.yaml 전체 (D10 9.3)."""

    #: 구멍마다 최대 시도 수 (첫 시도 포함). YAML 키는 attempts.
    #: 3 = 첫 시도 1번 + 재시도 2번 (11/23 확정)
    max_attempts: int
    #: 06 품질검사 최대 횟수 (D06 4.3, 11/18 확정: 최대 3번). 곧 07 복구는 최대 2번이다
    kit_inspections: int
    #: 07 복구에서 구멍마다 더 시도하는 수 (범위 0 ~ 3, 기본 1, 11/23 확정).
    #: 07에서는 attempt 를 0으로 되돌리지 않고 이만큼만 더 준다. 0이면 07에서 고치지 않는다
    recovery_attempts: int
    #: 끼운 직후 확인을 구멍마다 할지 (11/23 확정: 켬)
    post_insert_check: bool
    #: 이송 중 웹캠(C922 Pro Stream) 확인을 쓸지. M3까지 끈다 (11/23 확정)
    use_webcam: bool
    #: 행동 트리 tick 주기 (Hz)
    tick_hz: float
    #: 바뀌지 않아도 /task/state 를 다시 발행하는 간격 (s)
    state_period_s: float
    timeouts: Timeouts
    #: 재관찰 판정: 집은 위치에 ±이 값 × h 안의 윗면이 있으면 블록이 그대로(105) (D10 5.2).
    #: YAML은 reobserve.same_height_tol (0.5)
    reobserve_same_height_tol: float
    #: 재관찰 판정: 집은 위치로 볼 거리 (m). YAML은 reobserve.same_xy_tol_mm.
    #: 정하기 전(null)에는 None 이고, 그동안은 위치 비교를 하지 않는다 (제안)
    reobserve_same_xy_tol_m: float | None
    #: SlotStock.offset_mm 이 이만큼을 넘으면 WARN (m). YAML은 stock_offset_warn_mm (D10 7.5)
    stock_offset_warn_m: float
    #: 포장 위 남는 블록을 집을 수 있다고 보는 최대 기울기 (rad). YAML은 _deg
    extra_block_max_tilt_rad: float
    #: RobotStatus.connected 가 이만큼 넘게 false면 즉시 정지 (s) (D06 8절 5번, 제안)
    robot_disconnect_timeout_s: float
    #: 마지막 주문 번호를 적어 두는 파일. '~'는 홈 폴더로 바뀐 상태다 (D10 3.1)
    state_file: str
    #: 시연 모드 (12-02 박봉현, 문서 밖 추가). true 면 어떤 주문이 와도 demo_sequence 순서로
    #: 고정 자세 Pick(SOURCE_SLOT)·Place(TARGET_HOLE) 만 한다. 비전 단계와 06 검사는 건너뛴다.
    #: 시작할 때의 자가 점검과 재고파악은 그대로 한다. YAML 에 없으면 false (원래 흐름)
    demo_mode: bool = False
    #: 시연 모드에서 쓸 상자 종류 (boxes.yaml). 주문의 box_type 대신 이것으로 구멍을 본다
    demo_box_type: str = "PREMIUM"
    #: 시연 모드의 (slot_id, hole_index) 순서. 이 순서 그대로 끼운다
    demo_sequence: tuple[tuple[str, int], ...] = ()
    #: 시연 모드에서 주문을 받으면 블록 전에 상자를 꺼내 지그에 놓을지 (12-02 박봉현, 문서 밖 추가).
    #: Pick(SOURCE_BOX)·Place(TARGET_JIG) 를 좌표 없이 보내 kitting_motion 의 고정 자세
    #: (BOX_ABOVE_<종류>·BOX_PICK_<종류>, (TRANSIT), JIG_ABOVE·JIG_PLACE)로 옮긴다. LocateBox 는 쓰지 않는다.
    #: YAML 에 없으면 false (상자는 사람이 지그에 미리 둔다)
    demo_box_pick: bool = False


@dataclass(frozen=True)
class NgTray:
    """NG 트레이 위치 (cell.yaml ng_tray, D09 9.1). 실측 전 None."""

    center_xy_m: tuple[float | None, float | None]
    floor_z_m: float | None


@dataclass(frozen=True)
class KittingConfig:
    """C가 읽는 설정 전체."""

    #: item_code → Product
    products: Mapping[str, Product]
    #: box_type → BoxSpec
    boxes: Mapping[str, BoxSpec]
    #: 두 상자가 함께 쓰는 구조 (boxes.yaml structure)
    box_structure: BoxStructure
    #: slot_id → SlotSpec
    slots: Mapping[str, SlotSpec]
    ng_tray: NgTray
    #: box_type → 상자 대기 자리에서 그 상자가 놓이는 곳 (cell.yaml box_stage)
    box_stage: Mapping[str, BoxPlace]
    #: 작업대 지그에서 상자가 놓이는 곳 (cell.yaml box_jig). 04 순서 계획이 구멍 위치를 계산한다
    box_jig: BoxPlace
    task: TaskConfig

    def product_in_slot(self, slot_id: str) -> Product | None:
        """그 자리에 두는 품목을 찾는다. 없으면 None."""
        for product in self.products.values():
            if product.slot_id == slot_id:
                return product
        return None


# ---------------- 파일 읽기 ----------------
def _read_yaml(config_dir: str, file_name: str) -> dict[str, Any]:
    """YAML 파일 하나를 읽어 dict로 돌려준다.

    [예외] 파일이 없거나 맨 위가 dict가 아니면 ConfigError
    """
    path = os.path.join(config_dir, file_name)
    if not os.path.isfile(path):
        raise ConfigError(f"설정 파일이 없습니다: {path}")
    # with: 블록을 나갈 때 파일을 자동으로 닫는다.
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ConfigError(f"{file_name}: 맨 위는 '키: 값' 형식이어야 합니다")
    return data


def _need(data: Mapping[str, Any], key: str, where: str) -> Any:
    """꼭 있어야 하는 키를 꺼낸다. 없거나 null이면 어느 파일 어느 키인지 알려 준다."""
    if key not in data or data[key] is None:
        raise ConfigError(f"{where}: '{key}' 값이 없습니다")
    return data[key]


def _key(data: Mapping[str, Any], key: str, where: str) -> Any:
    """값은 null 이어도 되지만 키는 꼭 있어야 하는 항목을 꺼낸다 (실측 후 기입하는 값)."""
    if key not in data:
        raise ConfigError(f"{where}: '{key}' 키가 없습니다")
    return data[key]


def _opt_float(value: Any) -> float | None:
    """실측 전 null을 허용하는 숫자. null이면 None."""
    return None if value is None else float(value)


def _opt_mm(value_mm: Any) -> float | None:
    """실측 전 null을 허용하는 길이. mm 를 m 로 바꾸고, null이면 None."""
    return None if value_mm is None else mm_to_m(value_mm)


# ---------------- 파일별 해석 ----------------
def parse_products(data: Mapping[str, Any]) -> dict[str, Product]:
    """products.yaml 내용을 Product 사전으로 바꾼다 (D10 9.1)."""
    products: dict[str, Product] = {}
    for i, row in enumerate(_need(data, "products", "products.yaml")):
        where = f"products.yaml products[{i}]"
        item_code = str(_need(row, "item_code", where))
        size = str(_need(row, "size", where))
        if size not in SIZES:
            raise ConfigError(f"{where}: size '{size}'는 {SIZES} 중 하나여야 합니다")
        if item_code in products:
            raise ConfigError(f"{where}: item_code '{item_code}'가 두 번 나옵니다")
        products[item_code] = Product(
            item_code=item_code,
            size=size,
            color=str(_need(row, "color", where)),
            name=str(_need(row, "name", where)),
            slot_id=str(_need(row, "slot_id", where)),
            capacity=int(_need(row, "capacity", where)),
            warn_at=int(_need(row, "warn_at", where)),
            critical_at=int(_need(row, "critical_at", where)),
            stack_height_m=mm_to_m(_need(row, "stack_height_mm", where)),
            grip_width_m=mm_to_m(_need(row, "grip_width_mm", where)),
            # display_name 이 없는 품목은 name 을 쓴다 (제안)
            display_name=str(row.get("display_name") or _need(row, "name", where)),
        )
    return products


def parse_boxes(data: Mapping[str, Any]) -> dict[str, BoxSpec]:
    """boxes.yaml 내용을 BoxSpec 사전으로 바꾼다 (D10 9.2)."""
    boxes: dict[str, BoxSpec] = {}
    for box_type, box in _need(data, "boxes", "boxes.yaml").items():
        where = f"boxes.yaml boxes.{box_type}"
        holes: list[HoleSpec] = []
        for row in _need(box, "holes", where):
            hwhere = f"{where}.holes[{row.get('hole_index', '?')}]"
            hole_size = str(_need(row, "hole_size", hwhere))
            if hole_size not in SIZES:
                raise ConfigError(f"{hwhere}: hole_size '{hole_size}'는 {SIZES} 중 하나여야 합니다")
            xy_mm = _need(row, "xy_mm", hwhere)
            holes.append(
                HoleSpec(
                    hole_index=int(_need(row, "hole_index", hwhere)),
                    hole_size=hole_size,
                    xy_m=(mm_to_m(xy_mm[0]), mm_to_m(xy_mm[1])),
                    yaw_rad=deg_to_rad(_need(row, "yaw_deg", hwhere)),
                    camera_side=row.get("camera_side"),
                )
            )
        # lambda: 이름 없는 한 줄 함수. 여기서는 정렬 기준(hole_index)을 꺼낸다.
        holes.sort(key=lambda h: h.hole_index)
        # hole_index는 0부터 빠짐없이 한 번씩 나와야 한다 (D10 3.1의 3번 검사와 같은 규칙)
        if [h.hole_index for h in holes] != list(range(len(holes))):
            raise ConfigError(f"{where}: hole_index가 0부터 빠짐없이 한 번씩 나와야 합니다")
        boxes[str(box_type)] = BoxSpec(
            box_type=str(box_type),
            marker_id=int(_need(box, "marker_id", where)),
            n_2x2=int(_need(box, "n_2x2", where)),
            holes=tuple(holes),
        )
    return boxes


def parse_box_structure(data: Mapping[str, Any]) -> BoxStructure:
    """boxes.yaml 의 structure 블록을 BoxStructure 로 바꾼다 (D10 9.2).

    [주의] 키는 꼭 있어야 하고 값은 null 이어도 된다 (실측 후 기입, D12 6.3).
           키가 빠졌으면 파일이 옛 형식이라는 뜻이므로 ConfigError 를 낸다.
    """
    where = "boxes.yaml structure"
    structure = _need(data, "structure", "boxes.yaml")
    keys = (
        "plate_above_floor_mm",
        "guide_wall_mm",
        "depth_by_size_mm",
        "seated_top_by_size_mm",
        "grip",
    )
    for key in keys:
        if key not in structure:
            raise ConfigError(f"{where}: '{key}' 키가 없습니다")
    depth = _need(structure, "depth_by_size_mm", where)
    seated = _need(structure, "seated_top_by_size_mm", where)
    grip = _need(structure, "grip", where)
    # 크기별 표 둘은 세 크기를 모두 가져야 한다
    for size in SIZES:
        if size not in depth:
            raise ConfigError(f"{where}.depth_by_size_mm: '{size}' 키가 없습니다")
        if size not in seated:
            raise ConfigError(f"{where}.seated_top_by_size_mm: '{size}' 키가 없습니다")
    if "wall_thickness_mm" not in grip:
        raise ConfigError(f"{where}.grip: 'wall_thickness_mm' 키가 없습니다")
    return BoxStructure(
        plate_above_floor_m=_opt_mm(structure["plate_above_floor_mm"]),
        guide_wall_m=_opt_mm(structure["guide_wall_mm"]),
        depth_by_size_m={size: _opt_mm(depth[size]) for size in SIZES},
        seated_top_by_size_m={size: _opt_mm(seated[size]) for size in SIZES},
        grip_at=str(_need(grip, "at", f"{where}.grip")),
        wall_thickness_m=_opt_mm(grip["wall_thickness_mm"]),
    )


def _parse_box_place(row: Any) -> BoxPlace:
    """cell.yaml 의 {xyz_m: [x, y, z], yaw_deg: a} 를 BoxPlace 로 바꾼다. 없거나 null 이면 None."""
    row = row if isinstance(row, Mapping) else {}
    xyz = row.get("xyz_m") or [None, None, None]
    yaw_deg = row.get("yaw_deg")
    return BoxPlace(
        xyz_m=(_opt_float(xyz[0]), _opt_float(xyz[1]), _opt_float(xyz[2])),
        yaw_rad=None if yaw_deg is None else deg_to_rad(yaw_deg),
    )


def parse_box_places(data: Mapping[str, Any]) -> tuple[dict[str, BoxPlace], BoxPlace]:
    """cell.yaml에서 상자 대기 자리(box_stage)와 지그(box_jig)의 기준 자세를 꺼낸다 (D09 9.1).

    [반환] (box_type → 대기 자리의 자세, 지그의 자세). 키가 없거나 값이 null 이면 None 으로 둔다
    """
    stage_rows = data.get("box_stage")
    stage_rows = stage_rows if isinstance(stage_rows, Mapping) else {}
    stage = {str(box_type): _parse_box_place(row) for box_type, row in stage_rows.items()}
    return stage, _parse_box_place(data.get("box_jig"))


def parse_cell(data: Mapping[str, Any]) -> tuple[dict[str, SlotSpec], NgTray]:
    """cell.yaml에서 C가 쓰는 slots와 ng_tray만 꺼낸다 (D09 9.1).

    [주의] cell.yaml은 주로 B가 고친다. 자세(poses_deg) 같은 나머지 키는 C가 읽지 않는다.
    """
    slots: dict[str, SlotSpec] = {}
    for slot_id, row in _need(data, "slots", "cell.yaml").items():
        row = row or {}
        center = row.get("center_xy_m") or [None, None]
        yaw_deg = row.get("yaw_deg")
        slots[str(slot_id)] = SlotSpec(
            slot_id=str(slot_id),
            center_xy_m=(_opt_float(center[0]), _opt_float(center[1])),
            floor_z_m=_opt_float(row.get("floor_z_m")),
            yaw_rad=None if yaw_deg is None else deg_to_rad(yaw_deg),
            camera_side=row.get("camera_side"),
        )
    tray = data.get("ng_tray") or {}
    tray_center = tray.get("center_xy_m") or [None, None]
    ng_tray = NgTray(
        center_xy_m=(_opt_float(tray_center[0]), _opt_float(tray_center[1])),
        floor_z_m=_opt_float(tray.get("floor_z_m")),
    )
    return slots, ng_tray


def parse_task(data: Mapping[str, Any]) -> TaskConfig:
    """task.yaml 내용을 TaskConfig로 바꾼다 (D10 9.3)."""
    where = "task.yaml"
    t = _need(data, "timeouts_s", where)
    r = _need(data, "reobserve", where)
    return TaskConfig(
        max_attempts=int(_need(data, "attempts", where)),
        kit_inspections=int(_need(data, "kit_inspections", where)),
        recovery_attempts=int(_need(data, "recovery_attempts", where)),
        post_insert_check=bool(_need(data, "post_insert_check", where)),
        use_webcam=bool(_need(data, "use_webcam", where)),
        tick_hz=float(_need(data, "tick_hz", where)),
        state_period_s=float(_need(data, "state_period_s", where)),
        timeouts=Timeouts(
            vision_s=float(_need(t, "vision", "task.yaml timeouts_s")),
            go_pose_s=float(_need(t, "go_pose", "task.yaml timeouts_s")),
            pick_s=float(_need(t, "pick", "task.yaml timeouts_s")),
            place_s=float(_need(t, "place", "task.yaml timeouts_s")),
            scan_s=float(_need(t, "scan", "task.yaml timeouts_s")),
        ),
        reobserve_same_height_tol=float(_need(r, "same_height_tol", "task.yaml reobserve")),
        reobserve_same_xy_tol_m=_opt_mm(_key(r, "same_xy_tol_mm", "task.yaml reobserve")),
        stock_offset_warn_m=mm_to_m(_need(data, "stock_offset_warn_mm", where)),
        extra_block_max_tilt_rad=deg_to_rad(_need(data, "extra_block_max_tilt_deg", where)),
        robot_disconnect_timeout_s=float(_need(data, "robot_disconnect_timeout_s", where)),
        state_file=os.path.expanduser(str(_need(data, "state_file", where))),
        demo_mode=bool(data.get("demo_mode", False)),
        demo_box_type=str(data.get("demo_box_type", "PREMIUM")),
        demo_sequence=_parse_demo_sequence(data.get("demo_sequence")),
        demo_box_pick=bool(data.get("demo_box_pick", False)),
    )


def _parse_demo_sequence(value: Any) -> tuple[tuple[str, int], ...]:
    """task.yaml demo_sequence: [{slot: S2, hole: 8}, ...] → (("S2", 8), ...).

    형식만 본다. 자리·구멍·크기가 맞는지는 check_config 가 본다.
    """
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ConfigError("task.yaml demo_sequence 는 [{slot: S2, hole: 8}, ...] 목록이어야 합니다")
    steps: list[tuple[str, int]] = []
    for i, item in enumerate(value):
        if not isinstance(item, Mapping) or "slot" not in item or "hole" not in item:
            raise ConfigError(f"task.yaml demo_sequence[{i}]: slot 과 hole 이 필요합니다 ({item!r})")
        hole = item["hole"]
        if isinstance(hole, bool) or not isinstance(hole, int):
            raise ConfigError(f"task.yaml demo_sequence[{i}]: hole 은 hole_index 정수입니다 ({hole!r})")
        steps.append((str(item["slot"]).strip().upper(), int(hole)))
    return tuple(steps)


# ---------------- 파일 사이 검사 (D10 9.3) ----------------
def check_config(cfg: KittingConfig) -> None:
    """파일끼리 맞지 않는 곳을 찾는다. 하나라도 있으면 ConfigError로 모두 알려 준다.

    [순서] 1) 품목의 slot_id가 cell.yaml에 있는지
           2) 자리 하나에 품목이 둘 이상 놓이지 않는지 (FR-201)
           3) 상자 구멍 크기마다 맞는 품목이 하나는 있는지
           4) warn_at 이 critical_at 보다 작지 않은지
           5) 상자마다 n_2x2 가 구멍 표의 2x2 구멍 수와 같은지 (제안)
           6) task.yaml 값의 범위
    """
    problems: list[str] = []
    used_slots: dict[str, str] = {}
    for p in cfg.products.values():
        if p.slot_id not in cfg.slots:
            problems.append(f"{p.item_code}: slot_id '{p.slot_id}'가 cell.yaml slots에 없습니다")
        if p.slot_id in used_slots:
            problems.append(
                f"{p.item_code}: 자리 {p.slot_id}에 이미 {used_slots[p.slot_id]}가 있습니다"
            )
        used_slots[p.slot_id] = p.item_code
        if p.warn_at < p.critical_at:
            problems.append(f"{p.item_code}: warn_at({p.warn_at}) < critical_at({p.critical_at})")
        if p.capacity < 1 or p.stack_height_m <= 0:
            problems.append(f"{p.item_code}: capacity와 stack_height_mm은 0보다 커야 합니다")

    # {…}: 집합(set). 품목들이 가진 크기를 겹치지 않게 모은다.
    product_sizes = {p.size for p in cfg.products.values()}
    for box in cfg.boxes.values():
        # A는 n_2x2 로 상자 종류를 확인한다 (K2). 구멍 표와 다르면 맞는 상자도 204가 된다
        count_2x2 = sum(1 for hole in box.holes if hole.hole_size == "2x2")
        if box.n_2x2 != count_2x2:
            problems.append(
                f"{box.box_type}: n_2x2({box.n_2x2})가 "
                f"구멍 표의 2x2 구멍 수({count_2x2})와 다릅니다"
            )
        for hole in box.holes:
            if hole.hole_size not in product_sizes:
                problems.append(
                    f"{box.box_type} 구멍 {hole.hole_index}: "
                    f"크기 {hole.hole_size}에 맞는 품목이 products.yaml에 없습니다"
                )

    task = cfg.task
    if task.max_attempts < 1:
        problems.append("task.yaml attempts는 1 이상이어야 합니다")
    if task.kit_inspections < 1:
        problems.append("task.yaml kit_inspections는 1 이상이어야 합니다")
    if task.recovery_attempts < 0:
        problems.append("task.yaml recovery_attempts는 0 이상이어야 합니다")
    if task.tick_hz <= 0:
        problems.append("task.yaml tick_hz는 0보다 커야 합니다")
    # 1 이상이면 '그대로'와 '한 개 줄어듦'의 높이 범위가 겹친다 (policy.judge_reobserve)
    if not 0 < task.reobserve_same_height_tol < 1:
        problems.append("task.yaml reobserve: 0 < same_height_tol < 1 이어야 합니다")
    if task.reobserve_same_xy_tol_m is not None and task.reobserve_same_xy_tol_m <= 0:
        problems.append("task.yaml reobserve: same_xy_tol_mm은 null 이거나 0보다 커야 합니다")
    if task.demo_mode:
        problems += _demo_problems(cfg)

    if problems:
        raise ConfigError("설정이 맞지 않습니다:\n  - " + "\n  - ".join(problems))


def _demo_problems(cfg: KittingConfig) -> list[str]:
    """시연 모드 순서표 검사: 상자 종류, 자리 품목, 구멍 번호, 크기, 구멍 중복 (12-02 박봉현)."""
    task = cfg.task
    where = "task.yaml demo_sequence"
    box = cfg.boxes.get(task.demo_box_type)
    if box is None:
        return [f"task.yaml demo_box_type '{task.demo_box_type}'가 boxes.yaml에 없습니다"]
    if not task.demo_sequence:
        return [f"{where}: demo_mode 가 true 인데 순서가 비어 있습니다"]
    problems: list[str] = []
    holes = {hole.hole_index: hole for hole in box.holes}
    used: set[int] = set()
    for i, (slot_id, hole_index) in enumerate(task.demo_sequence):
        product = cfg.product_in_slot(slot_id)
        hole = holes.get(hole_index)
        if product is None:
            problems.append(f"{where}[{i}]: 자리 {slot_id}에 둔 품목이 products.yaml에 없습니다")
        if hole is None:
            problems.append(f"{where}[{i}]: {box.box_type}에 구멍 {hole_index}가 없습니다")
        if product is not None and hole is not None and product.size != hole.hole_size:
            problems.append(
                f"{where}[{i}]: {slot_id}({product.size})를 {hole.hole_size} 구멍 {hole_index}에 넣을 수 없습니다"
            )
        if hole_index in used:
            problems.append(f"{where}[{i}]: 구멍 {hole_index}가 두 번 나옵니다")
        used.add(hole_index)
    return problems


def load_config(config_dir: str) -> KittingConfig:
    """설정 폴더의 네 파일을 읽고 검사해 돌려준다.

    [호출] node.py가 시작할 때 한 번
    [인자] config_dir: kitting_bringup/config 의 절대 경로
    [예외] ConfigError — 노드는 이유를 로그로 남기고 시작하지 않는다 (D10 9.3)
    """
    cell_data = _read_yaml(config_dir, "cell.yaml")
    slots, ng_tray = parse_cell(cell_data)
    box_stage, box_jig = parse_box_places(cell_data)
    boxes_data = _read_yaml(config_dir, "boxes.yaml")
    cfg = KittingConfig(
        products=parse_products(_read_yaml(config_dir, "products.yaml")),
        boxes=parse_boxes(boxes_data),
        box_structure=parse_box_structure(boxes_data),
        slots=slots,
        ng_tray=ng_tray,
        box_stage=box_stage,
        box_jig=box_jig,
        task=parse_task(_read_yaml(config_dir, "task.yaml")),
    )
    check_config(cfg)
    return cfg
