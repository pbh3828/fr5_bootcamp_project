"""
==============================================================================
config.py (kitting_vision)
설정 파일 다섯 개를 읽어 검사하고, SI 단위로 바꿔 돌려준다.

노드(node.py)는 시작할 때 load_vision_config()를 한 번 부르고, 그 뒤로는 여기서 만든
객체만 읽는다. 실행 중에 YAML을 고쳐도 노드를 다시 켜야 반영된다 (vision.yaml 머리말 4번).

[설정] kitting_bringup/config 의
       vision.yaml   전체 (frames, camera, processing, block, guides, stock, inspect,
                     calibration, markers, colors)
       hand_eye.yaml 전체
       cell.yaml     slots, ref_marker, box_stage, box_jig      (B 파일, 읽기만 함)
       boxes.yaml    structure, boxes                           (D 파일, 읽기만 함)
       products.yaml products                                   (D 파일, 읽기만 함)
[사용] config = load_vision_config("/path/to/kitting_bringup/config")
       for reason in config.not_ready():
           print(reason)
[근거] D08 2.1 (설정 다섯 개), D08 8절 (vision.yaml 키), D06 2.4 (hand_eye.yaml 형식), D06 6절,
       D09 9.1 (cell.yaml), D10 9.1·9.2 (products.yaml, boxes.yaml), CONVENTIONS 3절 (설정 키 단위)
[!] YAML 키는 _mm, _deg, _s 로 끝나고, 이 파일이 읽을 때 한 번만 m, rad, s 로 바꾼다.
    다른 모듈은 변환하지 않는다. 그래서 이 파일의 속성 이름은 _m, _rad, _s 로 끝난다.
    cell.yaml 은 위치를 이미 m 로 적으므로(_m 키) 그대로 쓰고, 각도(_deg)만 rad 로 바꾼다.
[!] rclpy 를 import 하지 않는다. 로봇·카메라 없이 pytest 로 시험하기 위해서다
    (D08 2.2, CONVENTIONS 3절 '판단 로직').
[주의] 다른 파트의 파일(cell, boxes, products)에서 아직 재지 않은 값(null)은 오류로 멈추지 않고
       None 으로 둔다. not_ready() 가 시작 로그에 알리고, 그 값이 필요한 서비스만 206 으로 답한다
       (cell.yaml 머리말 1번과 같은 방식).
[설계서와의 차이]
    1) hand_eye.yaml 의 translation_m·rotation_quat_xyzw 가 둘 다 null 이면 오류로 멈추지
       않고 '준비 안 됨'으로 둔다. 보정 전에도 노드를 띄워 서비스 연결을 확인하기 위해서다
       (hand_eye.yaml [실측 필요]). 하나만 채워졌으면 잘못 옮긴 것이라 시작하지 않는다.
    2) vision.yaml processing.block_min_height_mm(3단계)와 markers.corner_refine(2단계)은 D08 8절
       예시에 있었지만 저장소 파일에 빠져 있어 다음 단계에서 더한다 (키 추가, 4명 알림).
    3) camera.exposure·gain·white_balance 는 읽지 않는다. launch 가 드라이버에 넘긴다
       (README 7.2.5).
    4) 기대 품목과 본 블록은 item_code 가 아니라 '<크기>_<색>'(block_kind)으로 견준다.
       같은 크기·색을 두 자리에 두면(12-02 S5 1x2_yellow_2, S6 1x2_yellow) item_code 가 달라도
       같은 블록이기 때문이다. products.yaml 에 같은 item_code 가 두 번 나오면 시작하지 않는다
       (C 노드와 같은 규칙).
       [이력] 12-02 문강호 PREMIUM 9구멍 마일스톤 (S5 2x2_blue -> 1x2_yellow_2)
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  ArUco: 흑백 칸 무늬로 번호를 나타내는 정사각 인식 마커 (OpenCV aruco 모듈)
  CORNER_REFINE_*: 마커 모서리 위치를 픽셀보다 잘게 다듬는 방법 (cornerRefinementMethod 인자)
  x, y, z: 3차원 좌표 성분 (m). 어느 좌표계인지는 변수 이름이나 주석에 적었다
  qx, qy, qz, qw (xyzw): 쿼터니언(quaternion, 사원수) 성분. 회전을 숫자 4개로, w 가 실수부
  K: 카메라 행렬(camera matrix). fx, fy, cx, cy 를 담은 3×3 (camera_info 의 k 필드)
  yaw: z 축(위쪽) 둘레 회전각 (rad). 위에서 내려다볼 때 반시계 방향이 +
  HSV: 색상(Hue, H)·채도(Saturation, S)·명도(Value, V) 로 나눈 색. OpenCV 는 H 0~179, S·V 0~255
  h_ranges, s_min, v_min: 색마다 H 범위, S 최솟값, V 최솟값 (vision.yaml 색 키를 따름)
  rclpy: ROS 2 의 Python 클라이언트 라이브러리 (ROS Client Library for Python)
  TF: ROS 2 의 좌표 변환(transform) 체계. 좌표계 사이 자세를 /tf, /tf_static 으로 나눈다
  16UC1, 32FC1, bgr8: ROS 영상 인코딩. 16비트 부호 없는 정수 1채널, 32비트 실수 1채널, 8비트 BGR
  ROI: 관심 영역(region of interest). 영상이나 지도에서 실제로 살펴보는 부분
  ID, _id: 식별 번호(identifier). 예: marker_id 마커 번호, slot_id 자리 이름(S1 등)
  이름 끝 단위: _m 미터, _mm 밀리미터, _rad 라디안, _deg 도, _s 초, _px 픽셀
  단위 바꾸기 함수: mm_to_m 밀리미터 → 미터, deg_to_rad 도 → 라디안
  공유 yaml 키를 따른 짧은 이름: n 개수(number), ref 기준(reference), quat 쿼터니언, sync 동기화,
    slop 허용 시각 차, warn 경고(warning), erode 깎기
  타입 힌트: Mapping 키 → 값 사전, Any 아무 타입
==============================================================================
"""

from __future__ import annotations

import math
import os

# dataclass: 필드 선언만으로 __init__ 등을 만들어 주는 데코레이터.
# frozen=True 면 만든 뒤 값을 바꿀 수 없다 (설정은 읽기 전용이어야 하므로).
from dataclasses import dataclass, field
from typing import Any, Mapping

import yaml

#: 설정 파일 이름 (kitting_bringup/config 안)
VISION_FILE = "vision.yaml"
HAND_EYE_FILE = "hand_eye.yaml"
CELL_FILE = "cell.yaml"
BOXES_FILE = "boxes.yaml"
PRODUCTS_FILE = "products.yaml"

#: OpenCV HSV 의 H 범위 (0 ~ 179). S, V 는 0 ~ 255 (D08 4.1)
HUE_MAX = 179
SATURATION_VALUE_MAX = 255

#: 쿼터니언 크기가 1 에서 이만큼 넘게 벗어나면 잘못 옮긴 값으로 본다 (제안)
QUATERNION_NORM_TOLERANCE = 1e-3

#: 블록 크기 이름 (D07 2절, products.yaml size, boxes.yaml hole_size)
SIZES = ("1x1", "1x2", "2x2")

#: stock.allowed_colors 가 없을 때 크기마다 재고로 셀 색 (12-02 문강호, 11/19 확정 색과 같음)
DEFAULT_ALLOWED_COLORS = {
    "1x1": ("yellow", "orange", "purple"),
    "1x2": ("yellow", "orange", "purple"),
    "2x2": ("red", "green", "blue"),
}
#: stock.shelf_margin_mm 가 없을 때 보관대 범위의 여유 (m, 12-02 추가, 제안).
#: 자리 영역(중심 ± roi_half_size)을 모두 감싼 사각형에서 이만큼 넓힌 곳이 보관대다
DEFAULT_SHELF_MARGIN_M = 0.020

#: markers.corner_refine 로 쓸 수 있는 값 (cv2.aruco.CORNER_REFINE_<이름>)
CORNER_REFINES = ("NONE", "SUBPIX", "CONTOUR", "APRILTAG")

#: camera_side 로 쓸 수 있는 값과 base XY 방향 (cell.yaml slots, D09 4.4)
CAMERA_SIDES = {"+x": (1.0, 0.0), "-x": (-1.0, 0.0), "+y": (0.0, 1.0), "-y": (0.0, -1.0)}

#: processing.live_view_hz 가 없을 때의 실시간 검출 주기 (Hz, 12-02 추가, 제안)
DEFAULT_LIVE_VIEW_HZ = 2.0
#: processing.live_view_hz 상한 (Hz). 판정 한 번이 약 0.2초라 이보다 빠르면 서비스가 느려진다 (제안)
MAX_LIVE_VIEW_HZ = 5.0
#: processing.live_view_fps 가 없을 때의 실시간 영상 발행 주기 (장/s, 12-02 추가).
#: 컬러 카메라 15 fps 와 같게 둔다 (제안)
DEFAULT_LIVE_VIEW_FPS = 15.0
#: processing.live_view_fps 상한 (장/s). D435 컬러 최대 30 fps (제안)
MAX_LIVE_VIEW_FPS = 30.0


class VisionConfigError(Exception):
    """설정 파일이 없거나 값이 맞지 않을 때 낸다. 노드는 이 예외로 시작을 멈춘다."""


# ---------------- 단위 변환 (CONVENTIONS 3절) ----------------
def mm_to_m(value_mm: float) -> float:
    """mm → m."""
    return float(value_mm) / 1000.0


def deg_to_rad(value_deg: float) -> float:
    """도 → rad."""
    return math.radians(float(value_deg))


# ---------------- vision.yaml 묶음 (읽기 전용) ----------------
@dataclass(frozen=True)
class CameraTopics:
    """RealSense 드라이버가 내는 토픽 이름 (vision.yaml camera.*_topic, D08 3.1)."""

    #: 컬러 영상 (sensor_msgs/Image)
    color: str
    #: 컬러에 맞춘 깊이 영상 (sensor_msgs/Image, 16UC1)
    depth: str
    #: 컬러 camera_info (내부 파라미터 K)
    camera_info: str


@dataclass(frozen=True)
class Processing:
    """요청 하나를 처리하는 방법 (vision.yaml processing, D08 2.3, 4.2)."""

    #: 요청 시각 + 이 시간 뒤에 찍힌 프레임만 쓴다 (s)
    settle_time_s: float
    #: 깊이 중앙값에 쓰는 프레임 수 (장, 1 이상)
    n_frames: int
    #: 프레임을 기다리는 최대 시간 (s). 넘으면 206
    frame_timeout_s: float
    #: TF 를 기다리는 최대 시간 (s). 넘으면 206
    tf_timeout_s: float
    #: 컬러·깊이 시각 차 허용 (s)
    sync_slop_s: float
    #: /vision/debug_image 발행 여부
    publish_debug_image: bool
    #: 자리 중심에서 사방 이 거리까지가 관심 영역 (m)
    roi_half_size_m: float
    #: 자리 바닥보다 이만큼 넘게 높은 점이 블록 점 (m) (D08 4.2의 2)
    block_min_height_m: float
    #: 맨 위 높이로 볼 백분위수 (90 ~ 100)
    top_percentile: float
    #: 맨 위 높이에서 이 안쪽이면 같은 윗면 (m)
    top_band_m: float
    #: 관심 영역의 빈 깊이 비율이 이보다 크면 101 (0 ~ 1)
    max_invalid_depth_ratio: float
    #: 색을 볼 때 윗면을 가장자리에서 줄이는 픽셀 수
    edge_erode_px: int
    #: /vision/live_image (대시보드 실시간 검출 표시) 의 검출 주기 (Hz). 0 이면 끈다 (12-02 추가)
    live_view_hz: float = DEFAULT_LIVE_VIEW_HZ
    #: /vision/live_image 영상 발행 주기 (장/s). 마지막 검출 표시를 새 컬러 장마다 덧그린다
    live_view_fps: float = DEFAULT_LIVE_VIEW_FPS


@dataclass(frozen=True)
class BlockRules:
    """블록 인식 기준 (vision.yaml block, D08 4.3)."""

    #: 블록 한 변 (m). 25 mm
    unit_m: float
    #: 윗면 변 길이 허용치 (m, ±)
    size_tolerance_m: float
    #: 이보다 더 기울면 tilted (rad)
    tilt_max_rad: float
    #: 자리 경계를 이보다 더 벗어나면 로그 (m)
    offset_warn_m: float
    #: 가장 많은 색이 이 비율 이상이어야 그 색 (0 ~ 1)
    color_min_share: float
    #: 손가락 두께, 닫히는 방향 (m)
    finger_thickness_m: float
    #: 손가락이 윗면 아래로 들어가는 깊이 (m)
    finger_depth_m: float
    #: 2x2 손잡이를 잡는 깊이 (m)
    finger_depth_2x2_m: float
    #: 틈 검사 띠를 블록 가장자리에서 띄우는 거리 (m)
    gap_edge_margin_m: float
    #: 2x2 손잡이 윗면에서 바탕 윗면까지 (m)
    handle_drop_m: float
    #: 손잡이 둘레 띠에서 바탕 높이 점의 최소 비율 (0 ~ 1)
    handle_ring_min_share: float


@dataclass(frozen=True)
class GuideRules:
    """자리 가이드를 판정에서 빼는 기준 (vision.yaml guides, D12 5.4)."""

    #: 가이드 높이 (m). 0 이면 빼지 않는다
    height_m: float
    #: 블록 면에서 가이드 안쪽 면까지 한쪽 여유 (m)
    inner_margin_m: float


@dataclass(frozen=True)
class StockRules:
    """재고 추정 기준 (vision.yaml stock, D08 4.4, 5.3)."""

    #: 높이 나머지가 이보다 크면 LEVEL_UNKNOWN (m)
    height_tolerance_m: float
    #: 자리 영역이 화면 안에 든 최소 비율 (0 ~ 1)
    min_visible_ratio: float
    #: 자리 영역의 깊이 유효 픽셀 최소 비율 (0 ~ 1)
    min_valid_depth_ratio: float
    #: 자리 밖 블록으로 볼 테이블 위 최소 높이 (m)
    stray_min_height_m: float
    #: 자리 밖 블록을 찾는 범위의 여유 (m)
    stray_search_margin_m: float
    #: True 면 보관대 범위 안의 블록을 위치와 상관없이 크기·색으로 그 품목 자리에 센다 (12-02 추가).
    #: False 면 예전처럼 자리 영역(중심 ± roi_half_size) 안 블록만 그 자리에 센다
    count_whole_shelf: bool = True
    #: 보관대 범위 = 모든 자리 영역을 감싼 사각형 + 이 여유 (m, 12-02 추가)
    shelf_margin_m: float = DEFAULT_SHELF_MARGIN_M
    #: 크기 → 재고로 셀 색 (12-02 추가). 여기 없는 크기·색 조합은 세지 않고 자리 밖 블록으로 알린다
    allowed_colors: Mapping[str, tuple[str, ...]] = field(
        default_factory=lambda: dict(DEFAULT_ALLOWED_COLORS)
    )


@dataclass(frozen=True)
class InspectRules:
    """상자 확인과 품질검사 기준 (vision.yaml inspect, D08 5.4, 5.5)."""

    #: 구멍 바닥 + 이 값 이하이면 EMPTY (m)
    empty_margin_m: float
    #: 기대 높이보다 이만큼 넘게 높으면 NOT_SEATED (m)
    seat_tolerance_m: float
    #: 끼운 윗면보다 이만큼 넘게 높으면 남는 블록 (m)
    extra_min_height_m: float
    #: 구멍 바닥보다 이만큼 넘게 높으면 occupied (m)
    occupied_min_height_m: float
    #: 구멍이 블록보다 큰 만큼, 양쪽 합 (m)
    hole_clearance_m: float
    #: 구멍 가장자리에서 이만큼 안쪽만 본다 (m)
    hole_edge_margin_m: float
    #: 남는 블록 찾는 범위의 여유 (m)
    extra_search_margin_m: float
    #: 상자가 이만큼 넘게 움직였으면 204 (m)
    box_move_tolerance_m: float
    #: 같은 판정의 각도 기준 (rad)
    box_move_tolerance_rad: float


@dataclass(frozen=True)
class Calibration:
    """00 자가 점검 기준 (vision.yaml calibration, D08 5.1)."""

    #: 작업대 기준 마커 id (DICT_4X4_50)
    ref_marker_id: int
    #: 위치 오차 합격 기준 (m). yaml 은 mm
    max_position_error_m: float
    #: 각도 오차 합격 기준 (rad). yaml 은 deg
    max_angle_error_rad: float
    #: 실패일 때 돌려줄 결과 코드 (211 CALIBRATION_ERROR, ResultCode.msg)
    fail_code: int
    #: 기준 마커 점검을 할지. False 면 check_calibration 이 영상 없이 바로 OK 로 답한다
    #: (vision.yaml calibration.check_enabled, 키가 없으면 True).
    #: [이력] 12-02 문강호 추가 (기준 마커가 떨어져 다시 재기 전까지 끄려고)
    check_enabled: bool = True


@dataclass(frozen=True)
class Markers:
    """ArUco 마커 규격 (vision.yaml markers, D08 6절)."""

    #: OpenCV 사전 이름. 예: DICT_4X4_50
    dictionary: str
    #: 작업대 기준 마커 한 변 (m)
    ref_marker_size_m: float
    #: 상자 안 마커 한 변 (m)
    box_marker_size_m: float
    #: 모서리 다듬기 방법: SUBPIX | CONTOUR | APRILTAG | NONE (cv2.aruco CORNER_REFINE_*)
    corner_refine: str
    #: 상자 마커 번호 → 마커 +x 에서 상자 +x(1x1 쪽)까지 돈 각 (rad, 위에서 볼 때 반시계 +).
    #: 마커를 설계대로 붙였으면 0, 거꾸로 붙였으면 π. 표에 없는 번호는 0 (vision.yaml
    #: markers.box_marker_yaw_deg, 12-01 추가).
    #: field(default_factory=dict): 객체마다 새 빈 사전을 만들어 기본값으로 쓴다
    box_marker_yaw_rad: Mapping[int, float] = field(default_factory=dict)


@dataclass(frozen=True)
class ColorRange:
    """색 하나의 HSV 범위 (vision.yaml colors.<색>, D08 4.1)."""

    #: 색 이름. 예: red (products.yaml 품목 코드의 색 부분)
    name: str
    #: H 범위 목록 [(시작, 끝), ...]. 양 끝 포함. 빨강처럼 0 과 179 를 넘나들면 둘로 나눈다
    h_ranges: tuple[tuple[int, int], ...]
    #: S 최솟값 (0 ~ 255). 이보다 낮으면 배경으로 본다
    s_min: int
    #: V 최솟값 (0 ~ 255)
    v_min: int

    def contains_hue(self, hue: int) -> bool:
        """H 값 하나가 이 색 범위에 드는지."""
        return any(low <= hue <= high for low, high in self.h_ranges)


@dataclass(frozen=True)
class HandEye:
    """Hand-Eye 보정 결과 (hand_eye.yaml, D06 2.4, D13 7절)."""

    #: 정적 TF 의 부모 좌표계. 11-26 부터 flange (hand_eye.yaml [이력])
    parent_frame: str
    #: 정적 TF 의 자식 좌표계. default: camera_link
    child_frame: str
    #: parent 에서 본 child 원점 [x, y, z] (m). 보정 전이면 None
    translation_m: tuple[float, float, float] | None
    #: 같은 변환의 방향 쿼터니언 [x, y, z, w]. 보정 전이면 None
    rotation_quat_xyzw: tuple[float, float, float, float] | None
    #: 보정한 날짜 "YYYY-MM-DD". 보정 전이면 None
    measured_on: str | None

    @property
    def ready(self) -> bool:
        """정적 TF 를 발행할 수 있는지 (위치와 방향이 모두 있는지).

        @property: 함수를 괄호 없이 값처럼 읽게 하는 데코레이터 (hand_eye.ready).
        """
        return self.translation_m is not None and self.rotation_quat_xyzw is not None


# ---------------- 다른 파트 파일에서 읽는 묶음 ----------------
@dataclass(frozen=True)
class SlotSpecification:
    """보관 자리 하나 (cell.yaml slots.<Sn>, D12 3.1). 재지 않은 값은 None."""

    slot_id: str
    #: 자리 바닥 중심 [x, y] (m, base_link)
    center_xy_m: tuple[float, float] | None
    #: 자리 바닥 높이 (m, base_link z)
    floor_z_m: float | None
    #: 손가락이 닫히는 방향 (rad, base_link). 가이드는 이 방향과 직각인 두 면에 있다 (D12 5.4)
    yaw_rad: float | None
    #: 집을 때 카메라가 향할 바깥쪽 "+x" | "-x" | "+y" | "-y"
    camera_side: str | None

    @property
    def measured(self) -> bool:
        """자리 영역을 정할 수 있는지 (중심과 바닥 높이가 있는지)."""
        return self.center_xy_m is not None and self.floor_z_m is not None


@dataclass(frozen=True)
class ReferenceMarker:
    """작업대 기준 마커 (cell.yaml ref_marker, D12 7.3)."""

    #: ArUco 번호. vision.yaml calibration.ref_marker_id 와 같아야 한다
    marker_id: int
    #: 마커 중심 [x, y, z] (m, base_link). 재지 않았으면 None
    xyz_m: tuple[float, float, float] | None


@dataclass(frozen=True)
class BoxPlace:
    """상자를 두는 자리 (cell.yaml box_stage.<종류>, box_jig). 재지 않았으면 None."""

    #: 상자 기준 자세의 위치 [x, y, z] (m, base_link)
    xyz_m: tuple[float, float, float] | None
    #: 상자 방향 (rad)
    yaw_rad: float | None


@dataclass(frozen=True)
class HoleSpecification:
    """상자 구멍 하나 (boxes.yaml boxes.<종류>.holes, D12 6.3)."""

    #: 구멍 번호 0부터. 끼우는 순서 (FR-307)
    hole_index: int
    #: 1x1 | 1x2 | 2x2
    hole_size: str
    #: 상자 좌표(상자 안 마커 중심)의 구멍 중심 (m)
    x_m: float
    y_m: float
    #: 구멍 방향 (rad). boxes.yaml 은 손가락 축으로 적었다 (cell.yaml place_yaw_offset_deg [!])
    yaw_rad: float


@dataclass(frozen=True)
class BoxSpecification:
    """키트 상자 하나 (boxes.yaml boxes.<종류>)."""

    #: BASIC | PREMIUM
    box_type: str
    #: 상자 안 마커 번호 (DICT_4X4_50)
    marker_id: int
    #: 2x2 구멍 수 (K2 확인)
    n_2x2: int
    #: 받침판 윗면에서 바깥 벽 윗면까지 (m)
    wall_top_m: float
    holes: tuple[HoleSpecification, ...]

    def hole(self, hole_index: int) -> HoleSpecification | None:
        """번호로 구멍을 찾는다. 없으면 None."""
        for hole in self.holes:
            if hole.hole_index == hole_index:
                return hole
        return None


@dataclass(frozen=True)
class BoxStructure:
    """두 상자 공통 구조 (boxes.yaml structure). 높이는 모두 받침판 윗면(= 마커 면) 기준."""

    #: 받침판 윗면 높이 = 상자 안 바닥에서 (m). 2x2 가 놓이는 면은 마커 면 −이 값
    plate_above_floor_m: float
    #: 가이드 벽 높이 (m). HoleTarget.pose 높이 (HoleTarget.msg)
    guide_wall_m: float
    #: 제대로 끼웠을 때 블록 윗면 높이 (크기별, m)
    seated_top_by_size_m: dict[str, float]

    def seat_z(self, size: str) -> float:
        """블록이 놓이는 면의 높이 (마커 면 기준, m). 2x2 는 상자 바닥, 나머지는 받침판."""
        return -self.plate_above_floor_m if size == "2x2" else 0.0


@dataclass(frozen=True)
class ProductSpecification:
    """품목 하나 (products.yaml products)."""

    #: <크기>_<색>. 예: 1x1_yellow. 같은 크기·색을 두 자리에 둘 때만 뒤에 _2 (예: 1x2_yellow_2)
    item_code: str
    size: str
    color: str
    slot_id: str
    capacity: int
    #: 블록 높이 (m). 2x2 는 손잡이까지 50 mm (D08 4.4)
    stack_height_m: float

    @property
    def block_kind(self) -> str:
        """비전이 보는 블록 이름 '<크기>_<색>'. 예: 1x2_yellow_2 → 1x2_yellow (12-02)."""
        return f"{self.size}_{self.color}"


@dataclass(frozen=True)
class VisionConfig:
    """노드가 쓰는 설정 전체. load_vision_config() 가 만든다."""

    #: 읽은 설정 폴더 (로그용)
    config_dir: str
    #: 결과 좌표계. default: base_link (D07 2절)
    base_frame: str
    #: 카메라 토픽
    topics: CameraTopics
    #: 깊이 보정값 (m). 실측 전 0 (매뉴얼 3.4, D13 6.4)
    depth_offset_m: float
    #: 깊이 영상 한 칸의 크기 (m). D435 기본 1 mm
    depth_unit_m: float
    processing: Processing
    block: BlockRules
    guides: GuideRules
    stock: StockRules
    inspect: InspectRules
    calibration: Calibration
    markers: Markers
    #: 색 이름 → 범위. vision.yaml 에 적힌 순서
    colors: dict[str, ColorRange]
    #: 색 범위를 맞춘 날짜. None 이면 아직 시작값 (매뉴얼 3.3, D13 6.3)
    colors_measured_on: str | None
    hand_eye: HandEye
    #: 자리 이름 → 자리 (cell.yaml)
    slots: dict[str, SlotSpecification]
    ref_marker: ReferenceMarker
    #: 상자 종류 → 상자 대기 자리 (cell.yaml box_stage)
    box_stage: dict[str, BoxPlace]
    #: 작업대 지그 (cell.yaml box_jig)
    box_jig: BoxPlace
    box_structure: BoxStructure
    #: 상자 종류 → 상자 (boxes.yaml)
    boxes: dict[str, BoxSpecification]
    #: 품목 코드 → 품목 (products.yaml)
    products: dict[str, ProductSpecification]

    def product_for_slot(self, slot_id: str) -> ProductSpecification | None:
        """자리에 두는 품목. 없으면 None."""
        for product in self.products.values():
            if product.slot_id == slot_id:
                return product
        return None

    def block_kind_of(self, item_code: str) -> str:
        """품목 코드 → 비전이 보는 블록 이름 '<크기>_<색>'. products.yaml 에 없는 코드는 그대로.

        [호출] stock.detect_block·stock_of_view 가 기대 품목과 본 블록을 견줄 때
        [!] item_code 가 달라도 크기·색이 같으면 같은 블록이다 (S5 1x2_yellow_2 = 1x2_yellow, 12-02)
        """
        product = self.products.get(item_code)
        return product.block_kind if product else item_code

    def known_block_kinds(self) -> frozenset[str]:
        """products.yaml 에 있는 블록 이름 '<크기>_<색>' 모음.

        [호출] block_analyzer.find_blocks 가 본 블록에 이름을 붙일 때 (없는 조합이면 "")
        """
        return frozenset(product.block_kind for product in self.products.values())

    def box_by_marker(self, marker_id: int) -> BoxSpecification | None:
        """마커 번호로 상자 종류를 찾는다. 상자 마커가 아니면 None."""
        for box in self.boxes.values():
            if box.marker_id == marker_id:
                return box
        return None

    def not_ready(self) -> list[str]:
        """실측 전이라 결과를 믿을 수 없는 항목을 사람이 읽는 문장으로 돌려준다.

        [호출] node.py 가 시작할 때 한 번 (경고 로그)
        [반환] 빈 목록이면 모두 실측됨
        """
        reasons = []
        if not self.hand_eye.ready:
            reasons.append(
                f"{HAND_EYE_FILE}: translation_m·rotation_quat_xyzw 가 null 이다 "
                "(Hand-Eye 보정 전, 매뉴얼 4절). 정적 TF 를 발행하지 않는다"
            )
        if self.colors_measured_on is None:
            reasons.append(
                f"{VISION_FILE}: colors.measured_on 이 null 이다 "
                "(색 범위가 D08 4.1 시작값, 매뉴얼 3.3)"
            )
        missing = [slot.slot_id for slot in self.slots.values() if not slot.measured]
        if missing:
            reasons.append(
                f"{CELL_FILE}: 자리 {', '.join(missing)} 의 center_xy_m·floor_z_m 이 null 이다. "
                "그 자리의 detect_block·estimate_stock 은 206 으로 답한다"
            )
        slots_without_yaw = [
            slot.slot_id for slot in self.slots.values() if slot.measured and slot.yaw_rad is None
        ]
        if slots_without_yaw and self.guides.height_m > 0.0:
            reasons.append(
                f"{CELL_FILE}: 자리 {', '.join(slots_without_yaw)} 의 yaw_deg 가 null 이라 "
                "가이드를 판정에서 빼지 못한다 (vision.yaml guides)"
            )
        if not self.calibration.check_enabled:
            # [이력] 12-02 문강호 기준 마커 점검을 끈 상태를 시작 로그에 남긴다
            reasons.append(
                f"{VISION_FILE}: calibration.check_enabled 가 false 다. check_calibration 은 "
                "기준 마커(cell.yaml ref_marker)를 보지 않고 OK 로 답한다 (자가 점검 건너뜀)"
            )
        elif self.ref_marker.xyz_m is None:
            reasons.append(
                f"{CELL_FILE}: ref_marker.xyz_m 이 null 이다. check_calibration 은 206 으로 답한다"
            )
        if self.box_jig.xyz_m is None:
            reasons.append(
                f"{CELL_FILE}: box_jig 가 null 이다. locate_box 는 상자 대기 자리와 지그를 "
                "보이는 마커 수로 가린다 (marker.choose_box_view)"
            )
        return reasons


# ---------------- 파일 읽기 ----------------
def _read_yaml(config_dir: str, file_name: str) -> dict[str, Any]:
    """YAML 파일 하나를 읽어 dict 로 돌려준다.

    [예외] 파일이 없거나 맨 위가 '키: 값' 형식이 아니면 VisionConfigError
    """
    path = os.path.join(config_dir, file_name)
    if not os.path.isfile(path):
        raise VisionConfigError(f"설정 파일이 없습니다: {path}")
    # with: 블록을 나갈 때 파일을 자동으로 닫는다.
    with open(path, encoding="utf-8") as file:
        data = yaml.safe_load(file)
    if not isinstance(data, dict):
        raise VisionConfigError(f"{file_name}: 맨 위는 '키: 값' 형식이어야 합니다")
    return data


def _required(data: Mapping[str, Any], key: str, where: str) -> Any:
    """꼭 있어야 하는 키를 꺼낸다. 없거나 null 이면 어느 파일 어느 키인지 알려 준다."""
    if not isinstance(data, Mapping) or key not in data or data[key] is None:
        raise VisionConfigError(f"{where}: '{key}' 값이 없습니다")
    return data[key]


def _key(data: Mapping[str, Any], key: str, where: str) -> Any:
    """값은 null 이어도 되지만 키는 꼭 있어야 하는 항목을 꺼낸다 (실측 후 기입하는 값)."""
    if not isinstance(data, Mapping) or key not in data:
        raise VisionConfigError(f"{where}: '{key}' 키가 없습니다")
    return data[key]


def _optional_string(value: Any) -> str | None:
    """null 을 허용하는 문자열. YAML 이 날짜(2026-11-27)를 date 로 읽어도 문자열로 바꾼다."""
    return None if value is None else str(value)


def _positive(value: Any, where: str) -> float:
    """0 보다 큰 숫자인지 확인하고 float 로 돌려준다."""
    number = float(value)
    if number <= 0.0:
        raise VisionConfigError(f"{where}: 0 보다 커야 합니다 (지금 {value})")
    return number


def _ratio(value: Any, where: str) -> float:
    """0 ~ 1 사이 비율인지 확인한다."""
    number = float(value)
    if not 0.0 <= number <= 1.0:
        raise VisionConfigError(f"{where}: 0 ~ 1 이어야 합니다 (지금 {value})")
    return number


def _floats(value: Any, length: int, where: str) -> tuple[float, ...]:
    """길이가 정해진 숫자 목록을 tuple 로 바꾼다. 예: [x, y, z]."""
    if not isinstance(value, (list, tuple)) or len(value) != length:
        raise VisionConfigError(f"{where}: 숫자 {length}개의 목록이어야 합니다 (지금 {value})")
    return tuple(float(element) for element in value)


def _optional_floats(value: Any, length: int, where: str) -> tuple[float, ...] | None:
    """재지 않은 값(null 이나 [null, null])을 허용하는 숫자 목록. 하나라도 null 이면 None."""
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != length:
        raise VisionConfigError(f"{where}: 숫자 {length}개의 목록이어야 합니다 (지금 {value})")
    if any(element is None for element in value):
        return None
    return tuple(float(element) for element in value)


def _optional_switch(value: Any, where: str) -> bool:
    """켜고 끄는 키 (true | false). 없거나 null 이면 True (켬). 다른 값이면 시작하지 않는다.

    [!] YAML 의 "false" 따옴표 문자열이나 0 은 받지 않는다.
        잘못 적은 값이 켬으로 읽히지 않게 하려고다.
    [이력] 12-02 문강호 추가 (calibration.check_enabled). 같은 날 stock.count_whole_shelf 도 씀
    """
    if value is None:
        return True
    if not isinstance(value, bool):
        raise VisionConfigError(f"{where} 는 true 또는 false 여야 한다: {value!r}")
    return value


def _optional_float(value: Any) -> float | None:
    """null 을 허용하는 숫자."""
    return None if value is None else float(value)


def _corner_refine(value: Any) -> str:
    """markers.corner_refine 값 확인. 대문자로 돌려준다."""
    name = str(value).upper()
    if name not in CORNER_REFINES:
        raise VisionConfigError(
            f"{VISION_FILE} markers.corner_refine: {CORNER_REFINES} 중 하나 (지금 {value})"
        )
    return name


def _box_marker_yaw(data: Any, where: str) -> dict[int, float]:
    """markers.box_marker_yaw_deg 확인. {마커 번호: 도} → {마커 번호: rad}.

    [인자] data: yaml 값. 키가 없거나 null 이면 빈 사전 (모든 상자 마커 0°)
    [예외] 사전이 아니거나, 번호·각이 숫자가 아니거나, 각이 −360 ~ 360 밖이면 VisionConfigError
    """
    if data is None:
        return {}
    if not isinstance(data, Mapping):
        raise VisionConfigError(f"{where}: {{마커 번호: 각(도)}} 사전이어야 합니다 (지금 {data})")
    table = {}
    for marker_id, angle_deg in data.items():
        try:
            number, angle = int(marker_id), float(angle_deg)
        except (TypeError, ValueError) as error:
            raise VisionConfigError(
                f"{where}: {marker_id}: {angle_deg} 는 숫자가 아닙니다"
            ) from error
        if not -360.0 <= angle <= 360.0:
            raise VisionConfigError(f"{where}: {number} 의 각 {angle} 는 −360 ~ 360 밖입니다")
        table[number] = deg_to_rad(angle)
    return table


def _size_table_mm_to_m(data: Mapping[str, Any], where: str) -> dict[str, float]:
    """{1x1: 25.0, 1x2: 25.0, 2x2: 25.0} 꼴의 크기별 mm 표 → m 표. 세 크기가 다 있어야 한다."""
    out = {}
    for size in SIZES:
        out[size] = mm_to_m(_required(data, size, where))
    return out


def _shelf_margin(value: Any, where: str) -> float:
    """vision.yaml stock.shelf_margin_mm → m. 없으면 DEFAULT_SHELF_MARGIN_M (12-02 추가).

    [예외] 숫자가 아니거나 0 ~ 200 mm 밖이면 VisionConfigError
    """
    if value is None:
        return DEFAULT_SHELF_MARGIN_M
    try:
        margin_mm = float(value)
    except (TypeError, ValueError):
        raise VisionConfigError(
            f"{where}.shelf_margin_mm: 숫자여야 합니다 (지금 {value!r})"
        ) from None
    if not 0.0 <= margin_mm <= 200.0:
        raise VisionConfigError(
            f"{where}.shelf_margin_mm: 0 ~ 200 이어야 합니다 (지금 {margin_mm:g})"
        )
    return mm_to_m(margin_mm)


def _allowed_colors(
    value: Any, colors: Mapping[str, Any], where: str
) -> dict[str, tuple[str, ...]]:
    """vision.yaml stock.allowed_colors (크기 → 색 목록). 없으면 DEFAULT_ALLOWED_COLORS.

    [이력] 12-02 문강호 추가 (보관대 전체 세기)

    [예외] 크기가 1x1·1x2·2x2 가 아니거나, vision.yaml colors 에 없는 색이면 VisionConfigError
    """
    if value is None:
        return dict(DEFAULT_ALLOWED_COLORS)
    if not isinstance(value, Mapping):
        raise VisionConfigError(f"{where}.allowed_colors: 크기마다 색 목록을 적어야 합니다")
    out: dict[str, tuple[str, ...]] = {}
    for size, names in value.items():
        size = str(size)
        if size not in SIZES:
            raise VisionConfigError(
                f"{where}.allowed_colors: 모르는 크기 {size} ({', '.join(SIZES)})"
            )
        listed = tuple(str(name) for name in (names or []))
        unknown = [name for name in listed if name not in colors]
        if unknown:
            raise VisionConfigError(
                f"{where}.allowed_colors.{size}: colors 에 없는 색 {', '.join(unknown)}"
            )
        out[size] = listed
    return out


# ---------------- 파일별 해석 ----------------
def parse_colors(data: Mapping[str, Any]) -> tuple[dict[str, ColorRange], str | None]:
    """vision.yaml colors 를 읽는다.

    [반환] (색 이름 → ColorRange, measured_on)
    [예외] H 가 0 ~ 179 밖이거나, S·V 가 0 ~ 255 밖이거나, 두 색의 H 범위가 겹치면
           VisionConfigError. 겹치면 한 픽셀이 두 색이 되므로 시작하지 않는다
           (vision.yaml colors 머리말).
    """
    where = f"{VISION_FILE} colors"
    measured_on = _optional_string(_key(data, "measured_on", where))
    colors: dict[str, ColorRange] = {}
    for name, row in data.items():
        if name == "measured_on":
            continue
        here = f"{where}.{name}"
        ranges = []
        for pair in _required(row, "h", here):
            low, high = (int(element) for element in _floats(pair, 2, f"{here}.h"))
            if not 0 <= low <= high <= HUE_MAX:
                raise VisionConfigError(
                    f"{here}.h: 0 ≤ 시작 ≤ 끝 ≤ {HUE_MAX} 이어야 합니다 ({pair})"
                )
            ranges.append((low, high))
        s_min = int(_required(row, "s_min", here))
        v_min = int(_required(row, "v_min", here))
        if not (0 <= s_min <= SATURATION_VALUE_MAX and 0 <= v_min <= SATURATION_VALUE_MAX):
            raise VisionConfigError(f"{here}: s_min·v_min 은 0 ~ {SATURATION_VALUE_MAX} 입니다")
        colors[str(name)] = ColorRange(str(name), tuple(ranges), s_min, v_min)
    if not colors:
        raise VisionConfigError(f"{where}: 색이 하나도 없습니다")
    # 두 색의 H 범위가 겹치는지 본다. H 는 0 ~ 179 정수라 하나씩 세는 것이 가장 단순하다.
    owner: dict[int, str] = {}
    for color in colors.values():
        for low, high in color.h_ranges:
            for hue in range(low, high + 1):
                if hue in owner and owner[hue] != color.name:
                    raise VisionConfigError(
                        f"{where}: H {hue} 가 {owner[hue]} 와 {color.name} 에 함께 들어 있습니다"
                    )
                owner[hue] = color.name
    return colors, measured_on


def parse_hand_eye(data: Mapping[str, Any]) -> HandEye:
    """hand_eye.yaml 을 읽는다.

    [반환] HandEye. translation_m·rotation_quat_xyzw 가 둘 다 null 이면 ready=False
    [예외] 하나만 채워졌거나, 길이가 틀리거나, 쿼터니언 크기가 1 이 아니면 VisionConfigError
    """
    where = HAND_EYE_FILE
    parent = str(_required(data, "parent_frame", where))
    child = str(_required(data, "child_frame", where))
    translation_raw = _key(data, "translation_m", where)
    rotation_raw = _key(data, "rotation_quat_xyzw", where)
    if (translation_raw is None) != (rotation_raw is None):
        # 위치와 방향은 한 번의 보정에서 함께 나온다. 하나만 있으면 옮기다 빠뜨린 것이다.
        raise VisionConfigError(
            f"{where}: translation_m 과 rotation_quat_xyzw 는 함께 채우거나 함께 null 로 둡니다"
        )
    translation = (
        None if translation_raw is None else _floats(translation_raw, 3, f"{where} translation_m")
    )
    rotation = (
        None if rotation_raw is None else _floats(rotation_raw, 4, f"{where} rotation_quat_xyzw")
    )
    if rotation is not None:
        norm = math.sqrt(sum(component * component for component in rotation))
        if abs(norm - 1.0) > QUATERNION_NORM_TOLERANCE:
            raise VisionConfigError(
                f"{where} rotation_quat_xyzw: 크기가 1 이어야 합니다 (지금 {norm:.4f}). "
                "순서가 [x, y, z, w] 인지 확인합니다"
            )
    return HandEye(
        parent_frame=parent,
        child_frame=child,
        translation_m=translation,  # type: ignore[arg-type]
        rotation_quat_xyzw=rotation,  # type: ignore[arg-type]
        measured_on=_optional_string(_key(data, "measured_on", where)),
    )


def _parse_processing(processing: Mapping[str, Any]) -> Processing:
    """vision.yaml processing."""
    where = f"{VISION_FILE} processing"
    n_frames = int(_required(processing, "n_frames", where))
    if n_frames < 1:
        raise VisionConfigError(f"{where}.n_frames: 1 이상이어야 합니다")
    percentile = float(_required(processing, "top_percentile", where))
    if not 50.0 <= percentile <= 100.0:
        raise VisionConfigError(
            f"{where}.top_percentile: 50 ~ 100 이어야 합니다 (지금 {percentile})"
        )
    return Processing(
        settle_time_s=float(_required(processing, "settle_time_s", where)),
        n_frames=n_frames,
        frame_timeout_s=_positive(
            _required(processing, "frame_timeout_s", where), f"{where}.frame_timeout_s"
        ),
        tf_timeout_s=_positive(
            _required(processing, "tf_timeout_s", where), f"{where}.tf_timeout_s"
        ),
        sync_slop_s=_positive(_required(processing, "sync_slop_s", where), f"{where}.sync_slop_s"),
        publish_debug_image=bool(_required(processing, "publish_debug_image", where)),
        roi_half_size_m=mm_to_m(
            _positive(_required(processing, "roi_half_size_mm", where), f"{where}.roi_half_size_mm")
        ),
        block_min_height_m=mm_to_m(
            _positive(
                _required(processing, "block_min_height_mm", where), f"{where}.block_min_height_mm"
            )
        ),
        top_percentile=percentile,
        top_band_m=mm_to_m(
            _positive(_required(processing, "top_band_mm", where), f"{where}.top_band_mm")
        ),
        max_invalid_depth_ratio=_ratio(
            _required(processing, "max_invalid_depth_ratio", where),
            f"{where}.max_invalid_depth_ratio",
        ),
        edge_erode_px=int(_required(processing, "edge_erode_px", where)),
        live_view_hz=_live_view_hz(processing.get("live_view_hz", DEFAULT_LIVE_VIEW_HZ), where),
        live_view_fps=_live_view_fps(
            processing.get("live_view_fps", DEFAULT_LIVE_VIEW_FPS), where
        ),
    )


def _live_view_hz(value: Any, where: str) -> float:
    """vision.yaml processing.live_view_hz (Hz). 키가 없으면 DEFAULT_LIVE_VIEW_HZ, 0 이면 끔.

    [예외] 숫자가 아니거나 0 ~ MAX_LIVE_VIEW_HZ 밖이면 VisionConfigError
    """
    try:
        hz = float(value)
    except (TypeError, ValueError):
        raise VisionConfigError(f"{where}.live_view_hz: 숫자여야 합니다 (지금 {value!r})") from None
    if not 0.0 <= hz <= MAX_LIVE_VIEW_HZ:
        raise VisionConfigError(
            f"{where}.live_view_hz: 0 ~ {MAX_LIVE_VIEW_HZ:g} 이어야 합니다 (지금 {hz:g})"
        )
    return hz


def _live_view_fps(value: Any, where: str) -> float:
    """vision.yaml processing.live_view_fps (장/s). 키가 없으면 DEFAULT_LIVE_VIEW_FPS.

    [예외] 숫자가 아니거나 0 이하이거나 MAX_LIVE_VIEW_FPS 보다 크면 VisionConfigError
    [주의] 실시간 표시를 끄는 것은 live_view_hz 0 이다. 이 키는 0 을 받지 않는다
    """
    try:
        fps = float(value)
    except (TypeError, ValueError):
        raise VisionConfigError(
            f"{where}.live_view_fps: 숫자여야 합니다 (지금 {value!r})"
        ) from None
    if not 0.0 < fps <= MAX_LIVE_VIEW_FPS:
        raise VisionConfigError(
            f"{where}.live_view_fps: 0 보다 크고 {MAX_LIVE_VIEW_FPS:g} 이하여야 합니다 "
            f"(지금 {fps:g})"
        )
    return fps


def _parse_block(data: Mapping[str, Any]) -> BlockRules:
    """vision.yaml block."""
    where = f"{VISION_FILE} block"
    return BlockRules(
        unit_m=mm_to_m(_positive(_required(data, "unit_mm", where), f"{where}.unit_mm")),
        size_tolerance_m=mm_to_m(_required(data, "size_tolerance_mm", where)),
        tilt_max_rad=deg_to_rad(_required(data, "tilt_max_deg", where)),
        offset_warn_m=mm_to_m(_required(data, "offset_warn_mm", where)),
        color_min_share=_ratio(
            _required(data, "color_min_share", where), f"{where}.color_min_share"
        ),
        finger_thickness_m=mm_to_m(_required(data, "finger_thickness_mm", where)),
        finger_depth_m=mm_to_m(_required(data, "finger_depth_mm", where)),
        finger_depth_2x2_m=mm_to_m(_required(data, "finger_depth_2x2_mm", where)),
        gap_edge_margin_m=mm_to_m(_required(data, "gap_edge_margin_mm", where)),
        handle_drop_m=mm_to_m(_required(data, "handle_drop_mm", where)),
        handle_ring_min_share=_ratio(
            _required(data, "handle_ring_min_share", where), f"{where}.handle_ring_min_share"
        ),
    )


def parse_vision(data: Mapping[str, Any]) -> dict[str, Any]:
    """vision.yaml 전체를 읽어 VisionConfig 의 필드로 돌려준다.

    [반환] VisionConfig(**값, ...) 에 넣을 dict (**: dict 를 '키=값' 인자로 펼쳐 넣는 문법)
    """
    where = VISION_FILE
    frames = _required(data, "frames", where)
    camera = _required(data, "camera", where)
    calibration_section = _required(data, "calibration", where)
    markers = _required(data, "markers", where)
    guides = _required(data, "guides", where)
    stock = _required(data, "stock", where)
    inspect_rules = _required(data, "inspect", where)
    colors, measured_on = parse_colors(_required(data, "colors", where))
    where_stock, where_inspect = f"{where} stock", f"{where} inspect"

    return {
        "base_frame": str(_required(frames, "base_frame", f"{where} frames")),
        "topics": CameraTopics(
            color=str(_required(camera, "color_topic", f"{where} camera")),
            depth=str(_required(camera, "depth_topic", f"{where} camera")),
            camera_info=str(_required(camera, "info_topic", f"{where} camera")),
        ),
        "depth_offset_m": mm_to_m(_required(camera, "depth_offset_mm", f"{where} camera")),
        "depth_unit_m": mm_to_m(
            _positive(
                _required(camera, "depth_unit_mm", f"{where} camera"),
                f"{where} camera.depth_unit_mm",
            )
        ),
        "processing": _parse_processing(_required(data, "processing", where)),
        "block": _parse_block(_required(data, "block", where)),
        "guides": GuideRules(
            height_m=mm_to_m(_required(guides, "height_mm", f"{where} guides")),
            inner_margin_m=mm_to_m(_required(guides, "inner_margin_mm", f"{where} guides")),
        ),
        "stock": StockRules(
            height_tolerance_m=mm_to_m(_required(stock, "height_tolerance_mm", where_stock)),
            min_visible_ratio=_ratio(
                _required(stock, "min_visible_ratio", where_stock), where_stock
            ),
            min_valid_depth_ratio=_ratio(
                _required(stock, "min_valid_depth_ratio", where_stock), where_stock
            ),
            stray_min_height_m=mm_to_m(_required(stock, "stray_min_height_mm", where_stock)),
            stray_search_margin_m=mm_to_m(_required(stock, "stray_search_margin_mm", where_stock)),
            count_whole_shelf=_optional_switch(
                stock.get("count_whole_shelf"), f"{where_stock}.count_whole_shelf"
            ),
            shelf_margin_m=_shelf_margin(stock.get("shelf_margin_mm"), where_stock),
            allowed_colors=_allowed_colors(stock.get("allowed_colors"), colors, where_stock),
        ),
        "inspect": InspectRules(
            empty_margin_m=mm_to_m(_required(inspect_rules, "empty_margin_mm", where_inspect)),
            seat_tolerance_m=mm_to_m(_required(inspect_rules, "seat_tolerance_mm", where_inspect)),
            extra_min_height_m=mm_to_m(
                _required(inspect_rules, "extra_min_height_mm", where_inspect)
            ),
            occupied_min_height_m=mm_to_m(
                _required(inspect_rules, "occupied_min_height_mm", where_inspect)
            ),
            hole_clearance_m=mm_to_m(_required(inspect_rules, "hole_clearance_mm", where_inspect)),
            hole_edge_margin_m=mm_to_m(
                _required(inspect_rules, "hole_edge_margin_mm", where_inspect)
            ),
            extra_search_margin_m=mm_to_m(
                _required(inspect_rules, "extra_search_margin_mm", where_inspect)
            ),
            box_move_tolerance_m=mm_to_m(
                _required(inspect_rules, "box_move_tolerance_mm", where_inspect)
            ),
            box_move_tolerance_rad=deg_to_rad(
                _required(inspect_rules, "box_move_tolerance_deg", where_inspect)
            ),
        ),
        "calibration": Calibration(
            ref_marker_id=int(
                _required(calibration_section, "ref_marker_id", f"{where} calibration")
            ),
            max_position_error_m=mm_to_m(
                _required(calibration_section, "max_position_error_mm", f"{where} calibration")
            ),
            max_angle_error_rad=deg_to_rad(
                _required(calibration_section, "max_angle_error_deg", f"{where} calibration")
            ),
            fail_code=int(_required(calibration_section, "fail_code", f"{where} calibration")),
            check_enabled=_optional_switch(
                calibration_section.get("check_enabled"), f"{where} calibration.check_enabled"
            ),
        ),
        "markers": Markers(
            dictionary=str(_required(markers, "dictionary", f"{where} markers")),
            ref_marker_size_m=mm_to_m(
                _positive(
                    _required(markers, "ref_marker_size_mm", f"{where} markers"), f"{where} markers"
                )
            ),
            box_marker_size_m=mm_to_m(
                _positive(
                    _required(markers, "box_marker_size_mm", f"{where} markers"), f"{where} markers"
                )
            ),
            corner_refine=_corner_refine(_required(markers, "corner_refine", f"{where} markers")),
            box_marker_yaw_rad=_box_marker_yaw(
                markers.get("box_marker_yaw_deg"), f"{where} markers.box_marker_yaw_deg"
            ),
        ),
        "colors": colors,
        "colors_measured_on": measured_on,
    }


def _parse_place(data: Any, where: str) -> BoxPlace:
    """cell.yaml 의 {xyz_m: [..], yaw_deg: ..} 한 줄."""
    yaw = _optional_float(_key(data, "yaw_deg", where))
    return BoxPlace(
        xyz_m=_optional_floats(_key(data, "xyz_m", where), 3, f"{where}.xyz_m"),  # type: ignore[arg-type]
        yaw_rad=None if yaw is None else math.radians(yaw),
    )


def parse_cell(data: Mapping[str, Any]) -> dict[str, Any]:
    """cell.yaml 중 A 가 읽는 묶음 (slots, ref_marker, box_stage, box_jig).

    [반환] VisionConfig 의 slots, ref_marker, box_stage, box_jig 필드
    [예외] 키가 없거나 camera_side 값이 틀리면 VisionConfigError. 값이 null 인 것은 괜찮다
    """
    where = CELL_FILE
    slots: dict[str, SlotSpecification] = {}
    for slot_id, row in _required(data, "slots", where).items():
        here = f"{where} slots.{slot_id}"
        side = _key(row, "camera_side", here)
        if side is not None and side not in CAMERA_SIDES:
            raise VisionConfigError(
                f"{here}.camera_side: {list(CAMERA_SIDES)} 중 하나 (지금 {side})"
            )
        yaw = _optional_float(_key(row, "yaw_deg", here))
        center = _optional_floats(_key(row, "center_xy_m", here), 2, f"{here}.center_xy_m")
        slots[str(slot_id)] = SlotSpecification(
            slot_id=str(slot_id),
            center_xy_m=center,  # type: ignore[arg-type]
            floor_z_m=_optional_float(_key(row, "floor_z_m", here)),
            yaw_rad=None if yaw is None else math.radians(yaw),
            camera_side=None if side is None else str(side),
        )
    reference_section = _required(data, "ref_marker", where)
    ref_marker = ReferenceMarker(
        marker_id=int(_required(reference_section, "id", f"{where} ref_marker")),
        xyz_m=_optional_floats(
            _key(reference_section, "xyz_m", f"{where} ref_marker"), 3, f"{where} ref_marker.xyz_m"
        ),  # type: ignore[arg-type]
    )
    stage = {
        str(name): _parse_place(row, f"{where} box_stage.{name}")
        for name, row in _required(data, "box_stage", where).items()
    }
    return {
        "slots": slots,
        "ref_marker": ref_marker,
        "box_stage": stage,
        "box_jig": _parse_place(_required(data, "box_jig", where), f"{where} box_jig"),
    }


def parse_boxes(data: Mapping[str, Any]) -> dict[str, Any]:
    """boxes.yaml (structure, boxes).

    [예외] 크기 이름이 틀리거나, hole_index 가 0 부터 빠짐없지 않거나, 마커 번호가 겹치거나,
           n_2x2 가 2x2 구멍 수와 다르면 VisionConfigError (상자를 잘못 알아보게 되므로)
    """
    where = BOXES_FILE
    structure_section = _required(data, "structure", where)
    structure = BoxStructure(
        plate_above_floor_m=mm_to_m(
            _required(structure_section, "plate_above_floor_mm", f"{where} structure")
        ),
        guide_wall_m=mm_to_m(_required(structure_section, "guide_wall_mm", f"{where} structure")),
        seated_top_by_size_m=_size_table_mm_to_m(
            _required(structure_section, "seated_top_by_size_mm", f"{where} structure"),
            f"{where} seated_top_by_size_mm",
        ),
    )
    boxes: dict[str, BoxSpecification] = {}
    for name, row in _required(data, "boxes", where).items():
        here = f"{where} boxes.{name}"
        holes = []
        for hole in _required(row, "holes", here):
            size = str(_required(hole, "hole_size", f"{here}.holes"))
            if size not in SIZES:
                raise VisionConfigError(f"{here}.holes: hole_size 는 {SIZES} 중 하나 (지금 {size})")
            x_mm, y_mm = _floats(
                _required(hole, "xy_mm", f"{here}.holes"), 2, f"{here}.holes.xy_mm"
            )
            holes.append(
                HoleSpecification(
                    hole_index=int(_required(hole, "hole_index", f"{here}.holes")),
                    hole_size=size,
                    x_m=mm_to_m(x_mm),
                    y_m=mm_to_m(y_mm),
                    yaw_rad=deg_to_rad(_required(hole, "yaw_deg", f"{here}.holes")),
                )
            )
        if sorted(hole.hole_index for hole in holes) != list(range(len(holes))):
            raise VisionConfigError(f"{here}.holes: hole_index 는 0 부터 빠짐없이 매긴다")
        box = BoxSpecification(
            box_type=str(name),
            marker_id=int(_required(row, "marker_id", here)),
            n_2x2=int(_required(row, "n_2x2", here)),
            wall_top_m=mm_to_m(_required(row, "wall_top_mm", here)),
            holes=tuple(sorted(holes, key=lambda hole: hole.hole_index)),
        )
        if box.n_2x2 != sum(1 for hole in box.holes if hole.hole_size == "2x2"):
            raise VisionConfigError(f"{here}: n_2x2 가 2x2 구멍 수와 다릅니다")
        if any(other_box.marker_id == box.marker_id for other_box in boxes.values()):
            raise VisionConfigError(f"{here}: marker_id {box.marker_id} 가 다른 상자와 겹칩니다")
        boxes[box.box_type] = box
    return {"box_structure": structure, "boxes": boxes}


def parse_products(data: Mapping[str, Any], colors: Mapping[str, ColorRange]) -> dict[str, Any]:
    """products.yaml.

    [예외] 크기나 색이 vision.yaml 에 없는 이름이면 VisionConfigError (그 품목을 알아볼 수 없음)
    """
    where = PRODUCTS_FILE
    products: dict[str, ProductSpecification] = {}
    for row in _required(data, "products", where):
        code = str(_required(row, "item_code", where))
        here = f"{where} {code}"
        size = str(_required(row, "size", here))
        color = str(_required(row, "color", here))
        if size not in SIZES:
            raise VisionConfigError(f"{here}: size 는 {SIZES} 중 하나 (지금 {size})")
        if color not in colors:
            raise VisionConfigError(f"{here}: 색 {color} 가 {VISION_FILE} colors 에 없습니다")
        if code in products:
            # 사전이라 그냥 두면 뒤 줄이 앞 줄을 덮어 한 자리가 품목 없음이 된다 (12-02)
            raise VisionConfigError(f"{here}: item_code 가 두 번 나옵니다 (품목 하나에 자리 하나)")
        products[code] = ProductSpecification(
            item_code=code,
            size=size,
            color=color,
            slot_id=str(_required(row, "slot_id", here)),
            capacity=int(_required(row, "capacity", here)),
            stack_height_m=mm_to_m(_positive(_required(row, "stack_height_mm", here), here)),
        )
    return {"products": products}


def load_vision_config(config_dir: str) -> VisionConfig:
    """설정 폴더에서 다섯 파일을 읽어 VisionConfig 를 만든다.

    [호출] node.py 가 시작할 때 한 번, 시험(test/test_config.py)
    [예외] 파일이 없거나 값이 틀리면 VisionConfigError. 노드는 시작하지 않는다
    """
    vision = parse_vision(_read_yaml(config_dir, VISION_FILE))
    hand_eye = parse_hand_eye(_read_yaml(config_dir, HAND_EYE_FILE))
    cell = parse_cell(_read_yaml(config_dir, CELL_FILE))
    boxes = parse_boxes(_read_yaml(config_dir, BOXES_FILE))
    products = parse_products(_read_yaml(config_dir, PRODUCTS_FILE), vision["colors"])
    config = VisionConfig(
        config_dir=config_dir, hand_eye=hand_eye, **vision, **cell, **boxes, **products
    )
    if config.ref_marker.marker_id != config.calibration.ref_marker_id:
        raise VisionConfigError(
            f"{CELL_FILE} ref_marker.id({config.ref_marker.marker_id}) 와 {VISION_FILE} "
            f"calibration.ref_marker_id({config.calibration.ref_marker_id}) 가 다릅니다"
        )
    box_marker_ids = {box.marker_id for box in config.boxes.values()}
    for marker_id in config.markers.box_marker_yaw_rad:
        if marker_id not in box_marker_ids:
            raise VisionConfigError(
                f"{VISION_FILE} markers.box_marker_yaw_deg: 마커 {marker_id} 는 {BOXES_FILE} "
                f"상자 마커({sorted(box_marker_ids)})에 없습니다"
            )
    for product in config.products.values():
        if product.slot_id not in config.slots:
            raise VisionConfigError(
                f"{PRODUCTS_FILE} {product.item_code}: 자리 {product.slot_id} 가 "
                f"{CELL_FILE} 에 없습니다"
            )
    return config
