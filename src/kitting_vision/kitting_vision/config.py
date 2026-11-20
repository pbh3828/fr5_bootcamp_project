"""
==============================================================================
config.py
kitting_bringup/config 의 YAML을 읽어 검사하고, SI 단위로 바꿔 돌려준다.

노드는 시작할 때 load_config()를 한 번 부르고, 그 뒤로는 여기서 만든 객체만
읽는다. 실행 중에 YAML을 고쳐도 노드를 다시 켜야 반영된다 (D06 6절).

[설정] vision.yaml(관리 A), hand_eye.yaml(관리 A), products.yaml(관리 D),
       boxes.yaml(관리 D), cell.yaml(관리 B, slots 와 ref_marker 만 읽음)
[순서] 1) convert_units : 키 끝의 단위를 보고 값을 SI로 바꾼다 (_mm → _m, _deg → _rad)
       2) parse_*       : 파일마다 설정 객체로 옮긴다. 빠진 키는 ConfigError
       3) check_config  : 값의 범위와 파일 사이의 어긋남을 검사한다
[사용] cfg = load_config("/path/to/kitting_bringup/config")
[근거] D08 8절, D06 2.4·6절, D09 9.1, D10 9.1·9.2, CONVENTIONS 3절, NFR-08
[!] YAML 키는 _mm, _deg, _s 로 끝나고, 이 파일이 읽을 때 한 번만 m, rad, s 로 바꾼다.
    다른 모듈은 변환하지 않는다. 그래서 이 파일의 속성 이름은 _m, _rad, _s 로 끝난다.
[설계서와의 차이]
    1) D08 2.2 모듈 표에 없는 파일이다. D08은 '설정 읽기'를 node.py 에 두지만, ROS 없이
       시험하려고 순수 모듈로 나눴다 (제안).
    2) 실측 전 값(null)은 None 으로 두고 시작을 막지 않는다. 대신 warnings 에 모아
       노드가 경고 로그로 알리고, 그 값이 필요한 서비스는 206으로 응답한다.
    3) cell.yaml 에 slots 가 아직 없어도 읽는다 (B가 채우는 중일 수 있다). 경고만 남긴다.
==============================================================================
"""

from __future__ import annotations

import math
import os

# dataclass: 필드 선언만으로 __init__ 등을 만들어 주는 데코레이터.
# frozen=True 면 만든 뒤 값을 바꿀 수 없다 (설정은 읽기 전용이어야 하므로).
# fields(): dataclass 의 필드 목록을 돌려준다. YAML 구역을 객체로 옮길 때 쓴다.
from dataclasses import dataclass, fields
from typing import Any, Mapping

import yaml

from kitting_vision.color_seg import H_MAX, SV_MAX, ColorRange, h_overlaps

#: 품목 크기와 구멍 크기에 쓸 수 있는 값 (D07 2절)
SIZES = ("1x1", "1x2", "2x2")

#: 크기별 (손가락이 닫히는 방향, 그와 직각 방향)의 블록 한 변 개수.
#: 1x2는 긴 쪽이 손가락과 직각이고, 2x2는 바탕 기준이다 (D12 5.4, 6.3)
SIZE_UNITS: dict[str, tuple[int, int]] = {"1x1": (1, 1), "1x2": (1, 2), "2x2": (2, 2)}


class ConfigError(Exception):
    """설정 파일이 없거나 값이 맞지 않을 때 낸다. 노드는 이 예외로 시작을 멈춘다."""


# ---------------- 단위 변환 (CONVENTIONS 3절) ----------------
def _scale(value: Any, factor: float) -> Any:
    """숫자, 숫자 목록, None 에 배율을 곱한다. None 은 '아직 안 잼'이라 그대로 둔다."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return float(value) * factor
    if isinstance(value, (list, tuple)):
        return [_scale(v, factor) for v in value]
    return value


def convert_units(node: Any) -> Any:
    """YAML에서 읽은 값을 돌며 키 끝의 단위를 SI로 바꾼다.

    [호출] _read_yaml 이 파일을 읽은 직후 한 번
    [인자] node: yaml.safe_load 결과 (dict, list, 값)
    [반환] 같은 구조의 새 객체. 키 이름도 함께 바뀐다
           _mm → _m (÷ 1000), _deg → _rad (π/180), _s 와 _m 은 그대로
    [주의] 값이 dict 인 키(예: timeouts_s)는 이름을 바꾸지 않고 안쪽만 돈다.
    """
    if isinstance(node, list):
        return [convert_units(v) for v in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for key, value in node.items():
        name = str(key)
        if isinstance(value, dict):
            out[name] = convert_units(value)
        elif name.endswith("_mm"):
            out[name[:-3] + "_m"] = _scale(value, 0.001)
        elif name.endswith("_deg"):
            out[name[:-4] + "_rad"] = _scale(value, math.pi / 180.0)
        else:
            out[name] = convert_units(value)
    return out


# ---------------- vision.yaml 구역별 설정 (D08 8절) ----------------
# 아래 클래스의 필드 이름은 '단위를 바꾼 뒤의' YAML 키 이름과 같다.
# 뜻, 범위, 기본값은 vision.yaml 의 주석에 있다. 여기에는 단위와 쓰는 곳만 적는다.
@dataclass(frozen=True)
class FramesCfg:
    """vision.yaml frames."""

    #: 결과를 내보내는 기준 좌표계 이름 (default: base_link)
    base_frame: str


@dataclass(frozen=True)
class CameraCfg:
    """vision.yaml camera (D08 3.1)."""

    #: 컬러 영상 토픽
    color_topic: str
    #: 컬러에 맞춘 깊이 영상 토픽
    depth_topic: str
    #: 컬러 camera_info 토픽
    info_topic: str
    #: 고정 노출값. 실측 전 None
    exposure: float | None
    #: 고정 화이트밸런스. 실측 전 None
    white_balance: float | None
    #: 깊이 치우침 (m). 읽은 깊이에서 뺀다. YAML은 depth_offset_mm
    depth_offset_m: float
    #: 16UC1 값 1의 거리 (m). YAML은 depth_unit_mm
    depth_unit_m: float


@dataclass(frozen=True)
class ProcessingCfg:
    """vision.yaml processing (D08 2.3, 4.2)."""

    #: 요청 뒤 이 시간이 지난 프레임부터 쓴다 (s)
    settle_time_s: float
    #: 모을 프레임 수
    n_frames: int
    #: 프레임을 기다리는 최대 시간 (s). 넘으면 206
    frame_timeout_s: float
    #: TF를 기다리는 최대 시간 (s). 넘으면 206
    tf_timeout_s: float
    #: 컬러·깊이·camera_info 시각 차이 허용 (s)
    sync_slop_s: float
    #: 자리 관심 영역의 반쪽 크기 (m). YAML은 roi_half_size_mm
    roi_half_size_m: float
    #: 맨 위 높이로 보는 z의 백분위수 (0 ~ 100)
    top_percentile: float
    #: 맨 위 높이에서 윗면으로 보는 두께 (m). YAML은 top_band_mm
    top_band_m: float
    #: 관심 영역에서 깊이가 빈 픽셀의 최대 비율 (0 ~ 1). 넘으면 101
    max_invalid_depth_ratio: float
    #: 색을 볼 때 윗면 가장자리에서 줄이는 픽셀 수
    edge_erode_px: int
    #: /vision/debug_image 를 발행할지
    publish_debug_image: bool


@dataclass(frozen=True)
class BlockCfg:
    """vision.yaml block (D08 4.3)."""

    #: 블록 한 변 (m). YAML은 unit_mm (25)
    unit_m: float
    #: 윗면 변 길이 허용치 (m, ±)
    size_tolerance_m: float
    #: 이보다 더 기울면 tilted (rad). YAML은 tilt_max_deg
    tilt_max_rad: float
    #: 자리 중심에서 이보다 더 어긋나면 로그로 남긴다 (m)
    offset_warn_m: float
    #: 색으로 인정하는 최소 비율 (0 ~ 1)
    color_min_share: float
    #: 손가락 두께 (m)
    finger_thickness_m: float
    #: 손가락 삽입 깊이 (m). 1x1과 1x2
    finger_depth_m: float
    #: 2x2 손잡이의 삽입 깊이 (m). YAML은 finger_depth_2x2_mm
    finger_depth_2x2_m: float
    #: 틈 검사 띠를 블록 가장자리에서 띄우는 거리 (m)
    gap_edge_margin_m: float
    #: 2x2 손잡이 윗면에서 바탕 윗면까지 (m)
    handle_drop_m: float
    #: 손잡이 둘레 띠에서 바탕 높이인 점의 최소 비율 (0 ~ 1)
    handle_ring_min_share: float


@dataclass(frozen=True)
class GuideCfg:
    """vision.yaml guides (D12 5.4)."""

    #: 가이드 높이 (m). 0이면 가이드를 빼지 않는다
    height_m: float
    #: 블록 면에서 가이드 안쪽 면까지 한쪽 여유 (m)
    inner_margin_m: float


@dataclass(frozen=True)
class StockCfg:
    """vision.yaml stock (D08 4.4, 5.3)."""

    #: 높이 나머지 허용치 (m). 넘으면 LEVEL_UNKNOWN
    height_tolerance_m: float
    #: 자리 영역이 화면에 들어온 최소 비율 (0 ~ 1)
    min_visible_ratio: float
    #: 자리 영역의 깊이 유효 픽셀 최소 비율 (0 ~ 1)
    min_valid_depth_ratio: float
    #: 자리 밖 블록으로 보는 최소 높이 (m, 테이블 기준)
    stray_min_height_m: float
    #: 자리 밖 블록을 찾는 범위의 여유 (m)
    stray_search_margin_m: float


@dataclass(frozen=True)
class InspectCfg:
    """vision.yaml inspect (D08 5.4, 5.5)."""

    #: 구멍 바닥 + 이 값 이하이면 빈 구멍 (m)
    empty_margin_m: float
    #: 기대 높이보다 이만큼 넘게 높으면 덜 끼움 (m)
    seat_tolerance_m: float
    #: 상자 윗면보다 이만큼 넘게 높으면 남는 블록 (m)
    extra_min_height_m: float
    #: 구멍 바닥보다 이만큼 넘게 높으면 occupied (m)
    occupied_min_height_m: float
    #: 구멍이 블록보다 큰 만큼 (m, 양쪽 합)
    hole_clearance_m: float
    #: 구멍 안 높이를 잴 때 가장자리에서 안쪽으로 들이는 거리 (m)
    hole_edge_margin_m: float
    #: 남는 블록을 찾는 범위의 여유 (m)
    extra_search_margin_m: float
    #: 상자가 움직였다고 보는 거리 (m)
    box_move_tolerance_m: float
    #: 상자가 움직였다고 보는 각도 (rad). YAML은 box_move_tolerance_deg
    box_move_tolerance_rad: float


@dataclass(frozen=True)
class CalibrationCfg:
    """vision.yaml calibration (D08 5.1)."""

    #: 기준 마커 번호
    ref_marker_id: int
    #: 통과 기준 위치 오차 (m). YAML은 max_position_error_mm (3.0, NFR-01)
    max_position_error_m: float
    #: 통과 기준 각도 오차 (rad). YAML은 max_angle_error_deg (2.0)
    max_angle_error_rad: float
    #: 점검 실패 때 돌려줄 결과 코드 (제안 211, 미정)
    fail_code: int


@dataclass(frozen=True)
class MarkerCfg:
    """vision.yaml markers (D08 6절)."""

    #: cv2.aruco 사전 상수 이름. 예: "DICT_4X4_50"
    dictionary: str
    #: 기준 마커 한 변 (m). YAML은 ref_marker_size_mm
    ref_marker_size_m: float
    #: 상자 마커 한 변 (m). YAML은 box_marker_size_mm
    box_marker_size_m: float


@dataclass(frozen=True)
class ColorsCfg:
    """vision.yaml colors (D08 4.1)."""

    #: 색 범위를 맞춘 날짜. 아직 맞추지 않았으면 None
    measured_on: str | None
    #: 색별 HSV 범위. YAML에 적은 순서
    ranges: tuple[ColorRange, ...]


@dataclass(frozen=True)
class VisionConfig:
    """vision.yaml 전체."""

    frames: FramesCfg
    camera: CameraCfg
    processing: ProcessingCfg
    block: BlockCfg
    guides: GuideCfg
    stock: StockCfg
    inspect: InspectCfg
    calibration: CalibrationCfg
    markers: MarkerCfg
    colors: ColorsCfg


# ---------------- 그 밖의 설정 객체 ----------------
@dataclass(frozen=True)
class HandEye:
    """hand_eye.yaml (D06 2.4). 손목 끝 링크에서 본 camera_link 의 자세."""

    #: 손목 끝 링크 이름 (정적 TF의 부모). 미정, 초기값 tool0
    parent_frame: str
    #: 카메라 좌표계 이름 (정적 TF의 자식)
    child_frame: str
    #: 위치 (m). 보정 전 None
    translation_m: tuple[float, float, float] | None
    #: 방향 쿼터니언 (x, y, z, w). 보정 전 None
    rotation_quat_xyzw: tuple[float, float, float, float] | None
    #: 보정한 날짜. 보정 전 None
    measured_on: str | None
    #: 보정에 쓴 자세 수. 보정 전 None
    n_poses: int | None
    #: VT-4에서 잰 기준 마커 오차 (m). YAML은 verify_error_mm. 보정 전 None
    verify_error_m: float | None

    # @property: 괄호 없이 값처럼 읽는 함수. hand_eye.measured 로 쓴다.
    @property
    def measured(self) -> bool:
        """변환 값이 채워져 있어 정적 TF를 발행할 수 있는지."""
        return self.translation_m is not None and self.rotation_quat_xyzw is not None


@dataclass(frozen=True)
class Product:
    """품목 하나 (products.yaml의 한 항목, D10 9.1). 비전이 쓰는 키만 옮긴다."""

    #: 품목 코드 <크기>_<색>. 예: "1x2_purple"
    item_code: str
    #: "1x1" | "1x2" | "2x2"
    size: str
    #: 색 이름. vision.yaml colors 의 이름 가운데 하나
    color: str
    #: 이 품목을 두는 보관 자리 (S1~S9)
    slot_id: str
    #: 자리에 쌓을 수 있는 최대 개수
    capacity: int
    #: 한 개를 쌓을 때 늘어나는 높이 (m). YAML은 stack_height_mm (25 또는 50)
    stack_height_m: float


@dataclass(frozen=True)
class HoleSpec:
    """상자 구멍 하나 (boxes.yaml holes의 한 항목, D12 6.3)."""

    #: 구멍 번호 0부터
    hole_index: int
    #: "1x1" | "1x2" | "2x2"
    hole_size: str
    #: 상자 좌표(윗판 마커 중심 원점)에서의 구멍 중심 (m). YAML은 xy_mm
    xy_m: tuple[float, float]
    #: 손가락이 닫히는 방향이 상자 x축과 이루는 각 (rad). YAML은 yaw_deg (D12 6.3)
    yaw_rad: float
    #: 윗판에서 블록 바닥까지의 깊이 (m). YAML은 depth_mm
    depth_m: float
    #: 제대로 끼웠을 때 윗판에서 블록 윗면까지 (m). YAML은 seated_top_mm (모두 10)
    seated_top_m: float


@dataclass(frozen=True)
class BoxSpec:
    """키트 한 종류 (boxes.yaml boxes의 한 항목)."""

    #: "BASIC" | "PREMIUM"
    box_type: str
    #: 상자 윗판 ArUco 마커 번호 (D08 6절)
    marker_id: int
    #: hole_index 순서로 정렬된 구멍 목록
    holes: tuple[HoleSpec, ...]


@dataclass(frozen=True)
class SlotSpec:
    """보관 자리 하나 (cell.yaml slots의 한 항목, D09 9.1). 실측 전에는 None이 남는다."""

    slot_id: str
    #: 자리 중심 (m, base_link). 실측 전 None
    center_xy_m: tuple[float, float] | None
    #: 자리 바닥 높이 (m, base_link z). 개수 계산의 기준 (D08 4.4). 실측 전 None
    floor_z_m: float | None
    #: 손가락이 닫히는 방향 (rad, base_link). YAML은 yaw_deg (D12 3.1). 실측 전 None
    yaw_rad: float | None

    @property
    def measured(self) -> bool:
        """중심과 바닥 높이가 채워져 있어 관찰에 쓸 수 있는지. yaw 는 없어도 된다."""
        return self.center_xy_m is not None and self.floor_z_m is not None


@dataclass(frozen=True)
class RefMarker:
    """작업대 기준 마커 (cell.yaml ref_marker, D09 9.1)."""

    #: 마커 번호
    marker_id: int
    #: 마커 중심 (m, base_link). 실측 전 None
    xyz_m: tuple[float, float, float] | None
    #: 마커 x축의 방향 (rad, base_link). YAML은 yaw_deg. 없으면 None (D09 9.1에 없는 선택 키)
    yaw_rad: float | None


@dataclass(frozen=True)
class KittingVisionConfig:
    """비전 노드가 읽는 설정 전체."""

    vision: VisionConfig
    hand_eye: HandEye
    #: item_code → Product
    products: dict[str, Product]
    #: box_type → BoxSpec
    boxes: dict[str, BoxSpec]
    #: slot_id → SlotSpec. cell.yaml 에 slots 가 아직 없으면 빈 사전
    slots: dict[str, SlotSpec]
    #: 기준 마커. cell.yaml 에 ref_marker 가 아직 없으면 None
    ref_marker: RefMarker | None
    #: 실측 전 값 등 '시작은 하되 알려야 할 것'. 노드가 경고 로그로 남긴다
    warnings: tuple[str, ...]

    def product_for_slot(self, slot_id: str) -> Product | None:
        """그 자리에 두는 품목을 찾는다. 없으면 None."""
        for product in self.products.values():
            if product.slot_id == slot_id:
                return product
        return None

    def box_for_marker(self, marker_id: int) -> BoxSpec | None:
        """상자 마커 번호로 키트 종류를 찾는다 (D08 5.4의 1). 없으면 None."""
        for box in self.boxes.values():
            if box.marker_id == marker_id:
                return box
        return None


# ---------------- 읽기 도우미 ----------------
def _need(data: Mapping[str, Any] | None, key: str, where: str) -> Any:
    """꼭 있어야 하는 키를 꺼낸다. 없으면 어디의 무슨 키인지 알려 준다."""
    if not isinstance(data, Mapping) or key not in data:
        raise ConfigError(f"{where}: 키 '{key}'가 없습니다")
    return data[key]


def _read_yaml(config_dir: str, name: str) -> dict[str, Any]:
    """YAML 파일 하나를 읽어 단위를 바꾼 dict 로 돌려준다. 주석만 있는 파일은 빈 dict."""
    path = os.path.join(config_dir, name)
    if not os.path.isfile(path):
        raise ConfigError(f"설정 파일이 없습니다: {path}")
    # with: 블록이 끝나면 파일을 자동으로 닫는다.
    with open(path, encoding="utf-8") as f:
        try:
            data = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise ConfigError(f"{name}: YAML 문법 오류: {e}") from e
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{name}: 맨 위는 '키: 값' 형식이어야 합니다")
    return convert_units(data)


def _cast(value: Any, type_name: str, where: str) -> Any:
    """필드 타입 이름에 맞춰 값을 바꾼다. null 을 허용하지 않는 필드에 null 이면 오류."""
    optional = type_name.endswith("| None")
    base = type_name.replace("| None", "").strip()
    if value is None:
        if optional:
            return None
        raise ConfigError(f"{where}: 값이 비어 있습니다 (null)")
    try:
        if base == "bool":
            if not isinstance(value, bool):
                raise ValueError("true 또는 false 여야 합니다")
            return value
        if base == "int":
            if isinstance(value, bool) or float(value) != int(value):
                raise ValueError("정수여야 합니다")
            return int(value)
        if base == "float":
            if isinstance(value, bool):
                raise ValueError("숫자여야 합니다")
            return float(value)
        return str(value)
    except (TypeError, ValueError) as e:
        raise ConfigError(f"{where}: 값 {value!r}가 맞지 않습니다 ({e})") from e


def _section(cls: type, data: Mapping[str, Any] | None, where: str) -> Any:
    """YAML 구역 하나를 dataclass 로 옮긴다. 필드마다 같은 이름의 키가 있어야 한다.

    [주의] `from __future__ import annotations` 때문에 f.type 은 "float | None" 같은
           문자열이다. _cast 가 그 이름을 보고 값을 바꾼다.
    """
    if not isinstance(data, Mapping):
        raise ConfigError(f"{where}: 구역이 없거나 '키: 값' 형식이 아닙니다")
    values = {
        f.name: _cast(_need(data, f.name, where), str(f.type), f"{where}.{f.name}")
        for f in fields(cls)
    }
    return cls(**values)


def _vector(value: Any, length: int, where: str) -> tuple[float, ...] | None:
    """길이가 정해진 숫자 목록을 읽는다. 목록이 없거나 null 이 섞여 있으면 None(실측 전)."""
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != length:
        raise ConfigError(f"{where}: 숫자 {length}개의 목록이어야 합니다")
    if any(v is None for v in value):
        return None
    try:
        return tuple(float(v) for v in value)
    except (TypeError, ValueError) as e:
        raise ConfigError(f"{where}: 숫자가 아닌 값이 있습니다 ({value!r})") from e


# ---------------- 파일별 읽기 ----------------
def parse_colors(data: Mapping[str, Any] | None) -> ColorsCfg:
    """vision.yaml colors 를 읽는다. measured_on 을 뺀 나머지 키가 색 이름이다."""
    where = "vision.yaml colors"
    if not isinstance(data, Mapping):
        raise ConfigError(f"{where}: 구역이 없습니다")
    ranges: list[ColorRange] = []
    for name, row in data.items():
        if name == "measured_on":
            continue
        cwhere = f"{where}.{name}"
        h_list = _need(row, "h", cwhere)
        if not isinstance(h_list, list) or not h_list:
            raise ConfigError(f"{cwhere}.h: [[시작, 끝], ...] 형식이어야 합니다")
        h_ranges: list[tuple[int, int]] = []
        for pair in h_list:
            if not isinstance(pair, list) or len(pair) != 2:
                raise ConfigError(f"{cwhere}.h: 구간은 [시작, 끝] 두 값이어야 합니다")
            h_ranges.append((int(pair[0]), int(pair[1])))
        ranges.append(
            ColorRange(
                name=str(name),
                h_ranges=tuple(h_ranges),
                s_min=int(_need(row, "s_min", cwhere)),
                v_min=int(_need(row, "v_min", cwhere)),
            )
        )
    measured_on = data.get("measured_on")
    return ColorsCfg(
        measured_on=None if measured_on in (None, "") else str(measured_on),
        ranges=tuple(ranges),
    )


def parse_vision(data: Mapping[str, Any]) -> VisionConfig:
    """vision.yaml 내용을 VisionConfig 로 바꾼다 (D08 8절)."""
    w = "vision.yaml"
    return VisionConfig(
        frames=_section(FramesCfg, data.get("frames"), f"{w} frames"),
        camera=_section(CameraCfg, data.get("camera"), f"{w} camera"),
        processing=_section(ProcessingCfg, data.get("processing"), f"{w} processing"),
        block=_section(BlockCfg, data.get("block"), f"{w} block"),
        guides=_section(GuideCfg, data.get("guides"), f"{w} guides"),
        stock=_section(StockCfg, data.get("stock"), f"{w} stock"),
        inspect=_section(InspectCfg, data.get("inspect"), f"{w} inspect"),
        calibration=_section(CalibrationCfg, data.get("calibration"), f"{w} calibration"),
        markers=_section(MarkerCfg, data.get("markers"), f"{w} markers"),
        colors=parse_colors(data.get("colors")),
    )


def parse_hand_eye(data: Mapping[str, Any]) -> HandEye:
    """hand_eye.yaml 내용을 HandEye 로 바꾼다 (D06 2.4)."""
    w = "hand_eye.yaml"
    measured_on = data.get("measured_on")
    n_poses = data.get("n_poses")
    verify = data.get("verify_error_m")  # YAML의 verify_error_mm 을 이미 m 로 바꾼 값
    return HandEye(
        parent_frame=str(_need(data, "parent_frame", w)),
        child_frame=str(_need(data, "child_frame", w)),
        translation_m=_vector(_need(data, "translation_m", w), 3, f"{w} translation_m"),
        rotation_quat_xyzw=_vector(
            _need(data, "rotation_quat_xyzw", w), 4, f"{w} rotation_quat_xyzw"
        ),
        measured_on=None if measured_on in (None, "") else str(measured_on),
        n_poses=None if n_poses is None else int(n_poses),
        verify_error_m=None if verify is None else float(verify),
    )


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
            slot_id=str(_need(row, "slot_id", where)),
            capacity=int(_need(row, "capacity", where)),
            stack_height_m=float(_need(row, "stack_height_m", where)),
        )
    return products


def parse_boxes(data: Mapping[str, Any]) -> dict[str, BoxSpec]:
    """boxes.yaml 내용을 BoxSpec 사전으로 바꾼다 (D10 9.2, D12 6.3)."""
    boxes: dict[str, BoxSpec] = {}
    for box_type, box in _need(data, "boxes", "boxes.yaml").items():
        where = f"boxes.yaml boxes.{box_type}"
        holes: list[HoleSpec] = []
        for row in _need(box, "holes", where):
            hwhere = f"{where}.holes[{row.get('hole_index', '?')}]"
            hole_size = str(_need(row, "hole_size", hwhere))
            if hole_size not in SIZES:
                raise ConfigError(f"{hwhere}: hole_size '{hole_size}'는 {SIZES} 중 하나여야 합니다")
            xy = _vector(_need(row, "xy_m", hwhere), 2, f"{hwhere}.xy_mm")
            if xy is None:
                raise ConfigError(f"{hwhere}: xy_mm 이 비어 있습니다")
            holes.append(
                HoleSpec(
                    hole_index=int(_need(row, "hole_index", hwhere)),
                    hole_size=hole_size,
                    xy_m=(xy[0], xy[1]),
                    yaw_rad=float(_need(row, "yaw_rad", hwhere)),
                    depth_m=float(_need(row, "depth_m", hwhere)),
                    seated_top_m=float(_need(row, "seated_top_m", hwhere)),
                )
            )
        # lambda: 이름 없는 한 줄 함수. 여기서는 정렬 기준(hole_index)을 꺼낸다.
        holes.sort(key=lambda h: h.hole_index)
        if [h.hole_index for h in holes] != list(range(len(holes))):
            raise ConfigError(f"{where}: hole_index가 0부터 빠짐없이 한 번씩 나와야 합니다")
        boxes[str(box_type)] = BoxSpec(
            box_type=str(box_type),
            marker_id=int(_need(box, "marker_id", where)),
            holes=tuple(holes),
        )
    return boxes


def parse_cell(data: Mapping[str, Any]) -> tuple[dict[str, SlotSpec], RefMarker | None]:
    """cell.yaml에서 비전이 쓰는 slots 와 ref_marker 만 꺼낸다 (D09 9.1).

    [주의] cell.yaml은 B가 관리한다. 자세(poses_deg) 같은 나머지 키는 읽지 않는다.
           slots 나 ref_marker 가 아직 없어도 오류로 보지 않는다 (load_config 가 경고).
    """
    slots: dict[str, SlotSpec] = {}
    for slot_id, row in (data.get("slots") or {}).items():
        row = row or {}
        where = f"cell.yaml slots.{slot_id}"
        center = _vector(row.get("center_xy_m"), 2, f"{where}.center_xy_m")
        floor = row.get("floor_z_m")
        yaw = row.get("yaw_rad")  # YAML의 yaw_deg 를 이미 rad 로 바꾼 값
        slots[str(slot_id)] = SlotSpec(
            slot_id=str(slot_id),
            center_xy_m=None if center is None else (center[0], center[1]),
            floor_z_m=None if floor is None else float(floor),
            yaw_rad=None if yaw is None else float(yaw),
        )
    ref = data.get("ref_marker")
    ref_marker: RefMarker | None = None
    if isinstance(ref, Mapping):
        xyz = _vector(ref.get("xyz_m"), 3, "cell.yaml ref_marker.xyz_m")
        yaw = ref.get("yaw_rad")
        ref_marker = RefMarker(
            marker_id=int(_need(ref, "id", "cell.yaml ref_marker")),
            xyz_m=None if xyz is None else (xyz[0], xyz[1], xyz[2]),
            yaw_rad=None if yaw is None else float(yaw),
        )
    return slots, ref_marker


# ---------------- 검사 ----------------
def _check_vision(v: VisionConfig, problems: list[str]) -> None:
    """vision.yaml 값의 범위를 검사한다. 어긋난 곳을 problems 에 더한다."""
    ratios = {
        "processing.max_invalid_depth_ratio": v.processing.max_invalid_depth_ratio,
        "block.color_min_share": v.block.color_min_share,
        "block.handle_ring_min_share": v.block.handle_ring_min_share,
        "stock.min_visible_ratio": v.stock.min_visible_ratio,
        "stock.min_valid_depth_ratio": v.stock.min_valid_depth_ratio,
    }
    for name, value in ratios.items():
        if not 0.0 <= value <= 1.0:
            problems.append(f"vision.yaml {name}: 0 ~ 1 이어야 합니다 ({value})")
    positives = {
        "camera.depth_unit_mm": v.camera.depth_unit_m,
        "processing.frame_timeout_s": v.processing.frame_timeout_s,
        "processing.tf_timeout_s": v.processing.tf_timeout_s,
        "processing.roi_half_size_mm": v.processing.roi_half_size_m,
        "processing.top_band_mm": v.processing.top_band_m,
        "block.unit_mm": v.block.unit_m,
        "block.size_tolerance_mm": v.block.size_tolerance_m,
        "block.tilt_max_deg": v.block.tilt_max_rad,
        "block.finger_thickness_mm": v.block.finger_thickness_m,
        "block.finger_depth_mm": v.block.finger_depth_m,
        "block.finger_depth_2x2_mm": v.block.finger_depth_2x2_m,
        "block.handle_drop_mm": v.block.handle_drop_m,
        "stock.height_tolerance_mm": v.stock.height_tolerance_m,
        "stock.stray_min_height_mm": v.stock.stray_min_height_m,
        "inspect.empty_margin_mm": v.inspect.empty_margin_m,
        "inspect.seat_tolerance_mm": v.inspect.seat_tolerance_m,
        "inspect.extra_min_height_mm": v.inspect.extra_min_height_m,
        "inspect.occupied_min_height_mm": v.inspect.occupied_min_height_m,
        "inspect.box_move_tolerance_mm": v.inspect.box_move_tolerance_m,
        "inspect.box_move_tolerance_deg": v.inspect.box_move_tolerance_rad,
        "calibration.max_position_error_mm": v.calibration.max_position_error_m,
        "calibration.max_angle_error_deg": v.calibration.max_angle_error_rad,
        "markers.ref_marker_size_mm": v.markers.ref_marker_size_m,
        "markers.box_marker_size_mm": v.markers.box_marker_size_m,
    }
    for name, value in positives.items():
        if value <= 0:
            problems.append(f"vision.yaml {name}: 0보다 커야 합니다 ({value})")
    non_negatives = {
        "processing.settle_time_s": v.processing.settle_time_s,
        "processing.sync_slop_s": v.processing.sync_slop_s,
        "processing.edge_erode_px": v.processing.edge_erode_px,
        "block.gap_edge_margin_mm": v.block.gap_edge_margin_m,
        "guides.height_mm": v.guides.height_m,
        "guides.inner_margin_mm": v.guides.inner_margin_m,
        "stock.stray_search_margin_mm": v.stock.stray_search_margin_m,
        "inspect.hole_clearance_mm": v.inspect.hole_clearance_m,
        "inspect.hole_edge_margin_mm": v.inspect.hole_edge_margin_m,
        "inspect.extra_search_margin_mm": v.inspect.extra_search_margin_m,
    }
    for name, value in non_negatives.items():
        if value < 0:
            problems.append(f"vision.yaml {name}: 0 이상이어야 합니다 ({value})")
    if v.processing.n_frames < 1:
        problems.append("vision.yaml processing.n_frames: 1 이상이어야 합니다")
    if not 0.0 < v.processing.top_percentile <= 100.0:
        problems.append("vision.yaml processing.top_percentile: 0 초과 100 이하여야 합니다")
    # 한 변 허용치가 블록 반 변보다 크면 1x1(25)과 1x2(50)를 가를 수 없다
    if v.block.size_tolerance_m >= v.block.unit_m / 2.0:
        problems.append("vision.yaml block.size_tolerance_mm: unit_mm 의 절반보다 작아야 합니다")
    # 가장자리를 들인 뒤에도 1x1 구멍 안쪽에 볼 영역이 남아야 한다
    if 2.0 * v.inspect.hole_edge_margin_m >= v.block.unit_m:
        problems.append(
            "vision.yaml inspect.hole_edge_margin_mm: unit_mm 의 절반보다 작아야 합니다"
        )
    if not v.markers.dictionary.startswith("DICT_"):
        problems.append("vision.yaml markers.dictionary: DICT_ 로 시작하는 이름이어야 합니다")
    # 2xx가 아니면 C가 '즉시 정지'로 다루지 않는다 (D08 5.1)
    if not 200 <= v.calibration.fail_code <= 299:
        problems.append("vision.yaml calibration.fail_code: 2xx 코드여야 합니다 (D08 5.1)")

    if not v.colors.ranges:
        problems.append("vision.yaml colors: 색이 하나도 없습니다")
    for color in v.colors.ranges:
        for lo, hi in color.h_ranges:
            if not 0 <= lo <= hi <= H_MAX:
                problems.append(f"vision.yaml colors.{color.name}.h: 0 ~ {H_MAX}, 시작 ≤ 끝")
        if not (0 <= color.s_min <= SV_MAX and 0 <= color.v_min <= SV_MAX):
            problems.append(f"vision.yaml colors.{color.name}: s_min, v_min 은 0 ~ {SV_MAX}")
    for a, b in h_overlaps(v.colors.ranges):
        problems.append(f"vision.yaml colors: {a}와 {b}의 h 구간이 겹칩니다 (D13 6.3)")


def check_config(cfg: KittingVisionConfig) -> None:
    """값의 범위와 파일 사이의 어긋남을 찾는다. 하나라도 있으면 ConfigError 로 모두 알린다.

    [순서] 1) vision.yaml 값의 범위, 색 구간 겹침
           2) hand_eye.yaml 쿼터니언의 크기 (보정한 경우)
           3) 품목의 색이 vision.yaml colors 에 있는지, 품목 높이·개수
           4) 자리 하나에 품목이 둘 이상 놓이지 않는지 (FR-201)
           5) 상자 마커 번호가 서로, 그리고 기준 마커 번호와 겹치지 않는지 (D08 6절)
           6) 기준 마커 번호가 cell.yaml 과 vision.yaml 에서 같은지
    """
    problems: list[str] = []
    _check_vision(cfg.vision, problems)

    quat = cfg.hand_eye.rotation_quat_xyzw
    if quat is not None and abs(math.sqrt(sum(q * q for q in quat)) - 1.0) > 1e-3:
        problems.append("hand_eye.yaml rotation_quat_xyzw: 크기가 1이어야 합니다")
    if not cfg.hand_eye.parent_frame or not cfg.hand_eye.child_frame:
        problems.append("hand_eye.yaml: parent_frame 과 child_frame 이 비어 있습니다")

    color_names = {c.name for c in cfg.vision.colors.ranges}  # {…}: 집합(set)
    used_slots: dict[str, str] = {}
    for p in cfg.products.values():
        if p.color not in color_names:
            problems.append(f"{p.item_code}: 색 '{p.color}'가 vision.yaml colors 에 없습니다")
        if p.capacity < 1 or p.stack_height_m <= 0:
            problems.append(f"{p.item_code}: capacity와 stack_height_mm은 0보다 커야 합니다")
        if p.slot_id in used_slots:
            problems.append(
                f"{p.item_code}: 자리 {p.slot_id}에 이미 {used_slots[p.slot_id]}가 있습니다"
            )
        used_slots[p.slot_id] = p.item_code
        # cell.yaml 에 slots 가 채워진 뒤에만 이름을 맞춰 본다
        if cfg.slots and p.slot_id not in cfg.slots:
            problems.append(f"{p.item_code}: slot_id '{p.slot_id}'가 cell.yaml slots에 없습니다")

    ref_id = cfg.vision.calibration.ref_marker_id
    seen: dict[int, str] = {}
    for box in cfg.boxes.values():
        if box.marker_id == ref_id:
            problems.append(f"{box.box_type}: marker_id {box.marker_id}가 기준 마커와 같습니다")
        if box.marker_id in seen:
            problems.append(
                f"{box.box_type}: marker_id {box.marker_id}가 {seen[box.marker_id]}와 같습니다"
            )
        seen[box.marker_id] = box.box_type
    if cfg.ref_marker is not None and cfg.ref_marker.marker_id != ref_id:
        problems.append(
            f"기준 마커 번호가 다릅니다: cell.yaml ref_marker.id {cfg.ref_marker.marker_id}, "
            f"vision.yaml calibration.ref_marker_id {ref_id}"
        )

    if problems:
        raise ConfigError("설정이 맞지 않습니다:\n  - " + "\n  - ".join(problems))


def _collect_warnings(
    vision: VisionConfig,
    hand_eye: HandEye,
    slots: dict[str, SlotSpec],
    ref_marker: RefMarker | None,
) -> tuple[str, ...]:
    """실측 전이라 비어 있는 값을 모은다. 시작은 막지 않고 노드가 경고로 알린다."""
    notes: list[str] = []
    if not hand_eye.measured:
        notes.append(
            "[실측 필요] hand_eye.yaml: Hand-Eye 보정 전이다. 정적 TF를 발행하지 않으며 "
            "모든 서비스가 206으로 응답한다 (D13 7절)"
        )
    if vision.colors.measured_on is None:
        notes.append("[실측 필요] vision.yaml colors: 색 범위가 D08 4.1의 시작값이다 (D13 6.3)")
    if vision.camera.exposure is None or vision.camera.white_balance is None:
        notes.append(
            "[실측 필요] vision.yaml camera: exposure, white_balance 가 비어 있다 (D13 6.2)"
        )
    if not slots:
        notes.append("[실측 필요] cell.yaml: slots 가 없다. 자리 관찰 서비스는 206으로 응답한다")
    unmeasured = [s.slot_id for s in slots.values() if not s.measured]
    if unmeasured:
        notes.append(
            "[실측 필요] cell.yaml slots: 중심·바닥 높이가 비어 있는 자리 " + ", ".join(unmeasured)
        )
    no_yaw = [s.slot_id for s in slots.values() if s.measured and s.yaw_rad is None]
    if no_yaw:
        notes.append(
            "[실측 필요] cell.yaml slots: yaw_deg 가 없어 가이드를 빼지 못하는 자리 "
            + ", ".join(no_yaw)
        )
    if ref_marker is None or ref_marker.xyz_m is None:
        notes.append(
            "[실측 필요] cell.yaml ref_marker.xyz_m 이 비어 있다. "
            "CheckCalibration 은 실패 코드로 응답한다 (D13 8절)"
        )
    return tuple(notes)


def load_config(config_dir: str) -> KittingVisionConfig:
    """설정 폴더의 다섯 파일을 읽고 검사해 돌려준다.

    [호출] node.py가 시작할 때 한 번
    [인자] config_dir: kitting_bringup/config 의 절대 경로
    [예외] ConfigError — 노드는 이유를 로그로 남기고 시작하지 않는다
    """
    vision = parse_vision(_read_yaml(config_dir, "vision.yaml"))
    hand_eye = parse_hand_eye(_read_yaml(config_dir, "hand_eye.yaml"))
    slots, ref_marker = parse_cell(_read_yaml(config_dir, "cell.yaml"))
    cfg = KittingVisionConfig(
        vision=vision,
        hand_eye=hand_eye,
        products=parse_products(_read_yaml(config_dir, "products.yaml")),
        boxes=parse_boxes(_read_yaml(config_dir, "boxes.yaml")),
        slots=slots,
        ref_marker=ref_marker,
        warnings=_collect_warnings(vision, hand_eye, slots, ref_marker),
    )
    check_config(cfg)
    return cfg
