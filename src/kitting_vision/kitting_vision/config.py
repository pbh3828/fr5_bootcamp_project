"""
==============================================================================
config.py (kitting_vision)
vision.yaml 과 hand_eye.yaml 을 읽어 검사하고, SI 단위로 바꿔 돌려준다.

노드(node.py)는 시작할 때 load_vision_config()를 한 번 부르고, 그 뒤로는 여기서 만든
객체만 읽는다. 실행 중에 YAML을 고쳐도 노드를 다시 켜야 반영된다 (vision.yaml 머리말 4번).

[설정] kitting_bringup/config 의
       vision.yaml   frames, camera(토픽·깊이), processing, calibration, markers, colors
       hand_eye.yaml 전체
[사용] cfg = load_vision_config("/path/to/kitting_bringup/config")
       for reason in cfg.not_ready():
           print(reason)
[근거] D08 2.2 (설정 읽기), D08 8절 (키 구성), D06 2.4 (hand_eye.yaml 형식), D06 6절,
       CONVENTIONS 3절 (설정 키 단위)
[!] YAML 키는 _mm, _deg, _s 로 끝나고, 이 파일이 읽을 때 한 번만 m, rad, s 로 바꾼다.
    다른 모듈은 변환하지 않는다. 그래서 이 파일의 속성 이름은 _m, _rad, _s 로 끝난다.
[!] rclpy 를 import 하지 않는다. 로봇·카메라 없이 pytest 로 시험하기 위해서다
    (D08 2.2, CONVENTIONS 3절 '판단 로직').
[설계서와의 차이]
    1) 첫 단계(빈 틀, 11-27)라 vision.yaml 중 노드가 지금 쓰는 묶음만 읽는다.
       block·guides·stock·inspect 묶음과 camera.exposure·gain·white_balance 는 읽지 않는다.
       앞의 넷은 그 판정을 만드는 PR에서 더하고, 뒤의 셋은 launch 가 드라이버에 넘긴다
       (README 7.2.5) (제안).
    2) hand_eye.yaml 의 translation_m·rotation_quat_xyzw 가 둘 다 null 이면 오류로 멈추지
       않고 '준비 안 됨'으로 둔다. 보정 전에도 노드를 띄워 서비스 연결을 확인하기 위해서다
       (hand_eye.yaml [실측 필요]). 하나만 채워졌으면 잘못 옮긴 것이라 시작하지 않는다.
==============================================================================
"""

from __future__ import annotations

import math
import os

# dataclass: 필드 선언만으로 __init__ 등을 만들어 주는 데코레이터.
# frozen=True 면 만든 뒤 값을 바꿀 수 없다 (설정은 읽기 전용이어야 하므로).
from dataclasses import dataclass
from typing import Any, Mapping

import yaml

#: 설정 파일 이름 (kitting_bringup/config 안)
VISION_FILE = "vision.yaml"
HAND_EYE_FILE = "hand_eye.yaml"

#: OpenCV HSV 의 H 범위 (0 ~ 179). S, V 는 0 ~ 255 (D08 4.1)
H_MAX = 179
SV_MAX = 255

#: 쿼터니언 크기가 1 에서 이만큼 넘게 벗어나면 잘못 옮긴 값으로 본다 (제안)
QUAT_NORM_TOL = 1e-3


class VisionConfigError(Exception):
    """설정 파일이 없거나 값이 맞지 않을 때 낸다. 노드는 이 예외로 시작을 멈춘다."""


# ---------------- 단위 변환 (CONVENTIONS 3절) ----------------
def mm_to_m(value_mm: float) -> float:
    """mm → m."""
    return float(value_mm) / 1000.0


def deg_to_rad(value_deg: float) -> float:
    """도 → rad."""
    return math.radians(float(value_deg))


# ---------------- 설정 묶음 (읽기 전용) ----------------
@dataclass(frozen=True)
class CameraTopics:
    """RealSense 드라이버가 내는 토픽 이름 (vision.yaml camera.*_topic, D08 3.1)."""

    #: 컬러 영상 (sensor_msgs/Image)
    color: str
    #: 컬러에 맞춘 깊이 영상 (sensor_msgs/Image, 16UC1)
    depth: str
    #: 컬러 camera_info (내부 파라미터 K)
    info: str


@dataclass(frozen=True)
class Processing:
    """요청 하나를 처리하는 방법 (vision.yaml processing, D08 2.3)."""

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


@dataclass(frozen=True)
class Markers:
    """ArUco 마커 규격 (vision.yaml markers, D08 6절)."""

    #: OpenCV 사전 이름. 예: DICT_4X4_50
    dictionary: str
    #: 작업대 기준 마커 한 변 (m)
    ref_marker_size_m: float
    #: 상자 안 마커 한 변 (m)
    box_marker_size_m: float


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

    def contains_h(self, h: int) -> bool:
        """H 값 하나가 이 색 범위에 드는지."""
        return any(lo <= h <= hi for lo, hi in self.h_ranges)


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

        @property: 함수를 괄호 없이 값처럼 읽게 하는 데코레이터 (he.ready).
        """
        return self.translation_m is not None and self.rotation_quat_xyzw is not None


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
    calibration: Calibration
    markers: Markers
    #: 색 이름 → 범위. vision.yaml 에 적힌 순서
    colors: dict[str, ColorRange]
    #: 색 범위를 맞춘 날짜. None 이면 아직 시작값 (매뉴얼 3.3, D13 6.3)
    colors_measured_on: str | None
    hand_eye: HandEye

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
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise VisionConfigError(f"{file_name}: 맨 위는 '키: 값' 형식이어야 합니다")
    return data


def _need(data: Mapping[str, Any], key: str, where: str) -> Any:
    """꼭 있어야 하는 키를 꺼낸다. 없거나 null 이면 어느 파일 어느 키인지 알려 준다."""
    if not isinstance(data, Mapping) or key not in data or data[key] is None:
        raise VisionConfigError(f"{where}: '{key}' 값이 없습니다")
    return data[key]


def _key(data: Mapping[str, Any], key: str, where: str) -> Any:
    """값은 null 이어도 되지만 키는 꼭 있어야 하는 항목을 꺼낸다 (실측 후 기입하는 값)."""
    if not isinstance(data, Mapping) or key not in data:
        raise VisionConfigError(f"{where}: '{key}' 키가 없습니다")
    return data[key]


def _opt_str(value: Any) -> str | None:
    """null 을 허용하는 문자열. YAML 이 날짜(2026-11-27)를 date 로 읽어도 문자열로 바꾼다."""
    return None if value is None else str(value)


def _positive(value: Any, where: str) -> float:
    """0 보다 큰 숫자인지 확인하고 float 로 돌려준다."""
    number = float(value)
    if number <= 0.0:
        raise VisionConfigError(f"{where}: 0 보다 커야 합니다 (지금 {value})")
    return number


def _floats(value: Any, length: int, where: str) -> tuple[float, ...]:
    """길이가 정해진 숫자 목록을 tuple 로 바꾼다. 예: [x, y, z]."""
    if not isinstance(value, (list, tuple)) or len(value) != length:
        raise VisionConfigError(f"{where}: 숫자 {length}개의 목록이어야 합니다 (지금 {value})")
    return tuple(float(v) for v in value)


# ---------------- 파일별 해석 ----------------
def parse_colors(data: Mapping[str, Any]) -> tuple[dict[str, ColorRange], str | None]:
    """vision.yaml colors 를 읽는다.

    [반환] (색 이름 → ColorRange, measured_on)
    [예외] H 가 0 ~ 179 밖이거나, S·V 가 0 ~ 255 밖이거나, 두 색의 H 범위가 겹치면
           VisionConfigError. 겹치면 한 픽셀이 두 색이 되므로 시작하지 않는다
           (vision.yaml colors 머리말).
    """
    where = f"{VISION_FILE} colors"
    measured_on = _opt_str(_key(data, "measured_on", where))
    colors: dict[str, ColorRange] = {}
    for name, row in data.items():
        if name == "measured_on":
            continue
        here = f"{where}.{name}"
        ranges = []
        for pair in _need(row, "h", here):
            lo, hi = (int(v) for v in _floats(pair, 2, f"{here}.h"))
            if not 0 <= lo <= hi <= H_MAX:
                raise VisionConfigError(f"{here}.h: 0 ≤ 시작 ≤ 끝 ≤ {H_MAX} 이어야 합니다 ({pair})")
            ranges.append((lo, hi))
        s_min = int(_need(row, "s_min", here))
        v_min = int(_need(row, "v_min", here))
        if not (0 <= s_min <= SV_MAX and 0 <= v_min <= SV_MAX):
            raise VisionConfigError(f"{here}: s_min·v_min 은 0 ~ {SV_MAX} 입니다")
        colors[str(name)] = ColorRange(str(name), tuple(ranges), s_min, v_min)
    if not colors:
        raise VisionConfigError(f"{where}: 색이 하나도 없습니다")
    # 두 색의 H 범위가 겹치는지 본다. H 는 0 ~ 179 정수라 하나씩 세는 것이 가장 단순하다.
    owner: dict[int, str] = {}
    for color in colors.values():
        for lo, hi in color.h_ranges:
            for h in range(lo, hi + 1):
                if h in owner and owner[h] != color.name:
                    raise VisionConfigError(
                        f"{where}: H {h} 가 {owner[h]} 와 {color.name} 에 함께 들어 있습니다"
                    )
                owner[h] = color.name
    return colors, measured_on


def parse_hand_eye(data: Mapping[str, Any]) -> HandEye:
    """hand_eye.yaml 을 읽는다.

    [반환] HandEye. translation_m·rotation_quat_xyzw 가 둘 다 null 이면 ready=False
    [예외] 하나만 채워졌거나, 길이가 틀리거나, 쿼터니언 크기가 1 이 아니면 VisionConfigError
    """
    where = HAND_EYE_FILE
    parent = str(_need(data, "parent_frame", where))
    child = str(_need(data, "child_frame", where))
    t_raw = _key(data, "translation_m", where)
    q_raw = _key(data, "rotation_quat_xyzw", where)
    if (t_raw is None) != (q_raw is None):
        # 위치와 방향은 한 번의 보정에서 함께 나온다. 하나만 있으면 옮기다 빠뜨린 것이다.
        raise VisionConfigError(
            f"{where}: translation_m 과 rotation_quat_xyzw 는 함께 채우거나 함께 null 로 둡니다"
        )
    translation = None if t_raw is None else _floats(t_raw, 3, f"{where} translation_m")
    rotation = None if q_raw is None else _floats(q_raw, 4, f"{where} rotation_quat_xyzw")
    if rotation is not None:
        norm = math.sqrt(sum(v * v for v in rotation))
        if abs(norm - 1.0) > QUAT_NORM_TOL:
            raise VisionConfigError(
                f"{where} rotation_quat_xyzw: 크기가 1 이어야 합니다 (지금 {norm:.4f}). "
                "순서가 [x, y, z, w] 인지 확인합니다"
            )
    return HandEye(
        parent_frame=parent,
        child_frame=child,
        translation_m=translation,  # type: ignore[arg-type]
        rotation_quat_xyzw=rotation,  # type: ignore[arg-type]
        measured_on=_opt_str(_key(data, "measured_on", where)),
    )


def parse_vision(data: Mapping[str, Any]) -> dict[str, Any]:
    """vision.yaml 중 노드가 지금 쓰는 묶음을 읽어 VisionConfig 의 필드로 돌려준다.

    [반환] VisionConfig(**값, hand_eye=..., config_dir=...) 에 넣을 dict
           (**: dict 를 '키=값' 인자로 펼쳐 넣는 문법)
    """
    w = VISION_FILE
    frames = _need(data, "frames", w)
    camera = _need(data, "camera", w)
    proc = _need(data, "processing", w)
    cal = _need(data, "calibration", w)
    markers = _need(data, "markers", w)
    colors, measured_on = parse_colors(_need(data, "colors", w))

    n_frames = int(_need(proc, "n_frames", f"{w} processing"))
    if n_frames < 1:
        raise VisionConfigError(f"{w} processing.n_frames: 1 이상이어야 합니다")

    return {
        "base_frame": str(_need(frames, "base_frame", f"{w} frames")),
        "topics": CameraTopics(
            color=str(_need(camera, "color_topic", f"{w} camera")),
            depth=str(_need(camera, "depth_topic", f"{w} camera")),
            info=str(_need(camera, "info_topic", f"{w} camera")),
        ),
        "depth_offset_m": mm_to_m(_need(camera, "depth_offset_mm", f"{w} camera")),
        "depth_unit_m": mm_to_m(
            _positive(_need(camera, "depth_unit_mm", f"{w} camera"), f"{w} camera.depth_unit_mm")
        ),
        "processing": Processing(
            settle_time_s=float(_need(proc, "settle_time_s", f"{w} processing")),
            n_frames=n_frames,
            frame_timeout_s=_positive(
                _need(proc, "frame_timeout_s", f"{w} processing"), f"{w} frame_timeout_s"
            ),
            tf_timeout_s=_positive(
                _need(proc, "tf_timeout_s", f"{w} processing"), f"{w} tf_timeout_s"
            ),
            sync_slop_s=_positive(
                _need(proc, "sync_slop_s", f"{w} processing"), f"{w} sync_slop_s"
            ),
            publish_debug_image=bool(_need(proc, "publish_debug_image", f"{w} processing")),
        ),
        "calibration": Calibration(
            ref_marker_id=int(_need(cal, "ref_marker_id", f"{w} calibration")),
            max_position_error_m=mm_to_m(_need(cal, "max_position_error_mm", f"{w} calibration")),
            max_angle_error_rad=deg_to_rad(_need(cal, "max_angle_error_deg", f"{w} calibration")),
            fail_code=int(_need(cal, "fail_code", f"{w} calibration")),
        ),
        "markers": Markers(
            dictionary=str(_need(markers, "dictionary", f"{w} markers")),
            ref_marker_size_m=mm_to_m(
                _positive(_need(markers, "ref_marker_size_mm", f"{w} markers"), f"{w} markers")
            ),
            box_marker_size_m=mm_to_m(
                _positive(_need(markers, "box_marker_size_mm", f"{w} markers"), f"{w} markers")
            ),
        ),
        "colors": colors,
        "colors_measured_on": measured_on,
    }


def load_vision_config(config_dir: str) -> VisionConfig:
    """설정 폴더에서 vision.yaml 과 hand_eye.yaml 을 읽어 VisionConfig 를 만든다.

    [호출] node.py 가 시작할 때 한 번, 시험(test/test_config.py)
    [예외] 파일이 없거나 값이 틀리면 VisionConfigError. 노드는 시작하지 않는다
    """
    vision = parse_vision(_read_yaml(config_dir, VISION_FILE))
    hand_eye = parse_hand_eye(_read_yaml(config_dir, HAND_EYE_FILE))
    return VisionConfig(config_dir=config_dir, hand_eye=hand_eye, **vision)
