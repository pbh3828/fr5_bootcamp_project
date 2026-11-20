"""
==============================================================================
held_block.py
웹캠 영상의 판단 영역(ROI)에서 '로봇이 무엇을 들고 있는지'를 색과 넓이로 판정한다.

/webcam/check_held_block (CheckHeldBlock) 의 판단 부분이다. rclpy 도 cv2 도 쓰지 않고
numpy 배열만 받는다. 그래서 만든 배열로 ROS 없이 시험한다 (CONVENTIONS 3절).
영상을 읽고 HSV 로 바꾸는 일은 camera.py(cv2)가, 서비스에 잇는 일은 node.py 가 한다.

[순서] observe(): 판단 영역의 HSV 픽셀에서 색마다 픽셀 수를 센다
         1) 채도·밝기가 기준(s_min, v_min)보다 낮은 픽셀은 배경으로 뺀다 (작업대, 그리퍼)
         2) 색 픽셀 합이 min_block_area_px 보다 적으면 '블록이 보이지 않음'
         3) 가장 많은 색의 비율이 dominant_ratio_min 이상이면 그 색, 아니면 모름
       decide(): 관찰 결과와 기대 품목을 견줘 결과 코드를 정한다
         블록이 보이지 않음            → 103 EMPTY_GRASP (C는 T3, 203으로 정지, D10 5.2)
         색을 모름                     → 106 HELD_BLOCK_MISMATCH, detected_item ""
         색으로 크기가 정해짐(2x2 세 색) → 품목 코드를 만들어 기대 품목과 견줌
         같은 색이 두 크기에 있음(1x1·1x2의 노랑·주황·보라)
           넓이 기준이 있음            → 넓이로 크기를 정해 견줌. 어느 크기에도 안 맞으면 106
           넓이 기준이 없음(null)      → 색만 본다. 색이 같으면 OK
         기대 품목과 같음              → 0 OK / 다름 → 106 (T4: NG 트레이에 놓고 재시도)
       영상이 없거나 기준이 실측 전(null) → 206 NODE_TIMEOUT (node.py 가 unavailable() 사용)
[사용] result = check_held_block("1x2_purple", hsv_roi, cfg.check, cfg.items)
[근거] D07 6.2 (CheckHeldBlock 의 code 네 가지와 필드), D07 3절 (103, 106, 206),
       D02 7절 T3·T4, D06 4.2 (검사 지점 2), D08 4.1 (색 판정, 60% 기준), FR-305
[설계서와의 차이] 웹캠 판정 방법은 설계서에 없다 (이송 확인 사용 자체가 미정, D06 11절
    6번). 아래는 모두 제안이며 V4 시험 결과로 고친다.
    1) 크기는 판단 영역 안 색 픽셀 수(넓이)로 가린다. 기준이 null 이면 색만 본다.
    2) 색을 모를 때(여러 색이 섞임)는 106 으로 돌려준다. 확인하지 못한 블록을 그대로
       끼우는 것보다 NG 트레이에 놓고 다시 집는 쪽이 안전하다고 보았다.
    3) 기준이 실측 전이면 OK 가 아니라 206 을 돌려준다 (모르면 멈춤). 이송 확인을 쓰지
       않으려면 task.yaml 의 use_webcam 을 끈다.
==============================================================================
"""

from __future__ import annotations

# dataclass: 필드 선언만으로 __init__ 등을 만들어 주는 데코레이터.
from dataclasses import dataclass, field

# IntEnum: 이름 붙은 정수 묶음. ResultCode.OK == 0 처럼 숫자와 바로 비교할 수 있다.
from enum import IntEnum
from typing import Mapping

import numpy as np


# ---------------- 결과 코드 (D07 3절, msg/ResultCode.msg 의 거울) ----------------
class ResultCode(IntEnum):
    """CheckHeldBlock 이 돌려주는 네 가지 (D07 6.2).

    [!] 숫자를 직접 고치지 않는다. D07 → kitting_interfaces → 이 파일 순서로 고친다.
        test/test_codes_sync.py 가 실제 메시지 상수와 같은지 확인한다 (ROS 환경에서만).
    """

    OK = 0  # 기대한 품목을 들고 있음
    EMPTY_GRASP = 103  # 손에 블록이 보이지 않음
    HELD_BLOCK_MISMATCH = 106  # T4 색·크기가 주문과 다름
    NODE_TIMEOUT = 206  # S1 웹캠 영상이 없음, 판정 기준이 실측 전


# ---------------- 설정 객체 (webcam.yaml, config.py 가 만든다) ----------------
@dataclass(frozen=True)
class Roi:
    """판단 영역: 영상 안의 네모 (픽셀). x, y 는 왼쪽 위 모서리다."""

    x: int
    y: int
    width: int
    height: int


@dataclass(frozen=True)
class ColorRange:
    """색 하나의 HSV 범위 (OpenCV HSV: H 0~179, S·V 0~255)."""

    #: H 구간들 ((아래, 위), ...). 빨강은 0 근처와 179 근처 두 구간이다
    h_ranges: tuple[tuple[int, int], ...]
    #: 이보다 채도가 낮으면 배경으로 본다
    s_min: int
    #: 이보다 어두우면 배경으로 본다
    v_min: int


@dataclass(frozen=True)
class CheckConfig:
    """이송 중 확인의 기준 (webcam.yaml 의 held_block_check 와 colors)."""

    #: 판단 영역. 실측 전이면 None
    roi: Roi | None
    #: {색 이름: 범위}
    colors: Mapping[str, ColorRange]
    #: 색 픽셀이 이 수보다 적으면 블록이 보이지 않는다고 본다 (픽셀). 실측 전이면 None
    min_block_area_px: float | None
    #: 가장 많은 색의 비율이 이 값 이상이어야 그 색으로 판정한다. 범위 0.5 ~ 1 (default: 0.6)
    dominant_ratio_min: float = 0.6
    #: {크기: 든 블록의 색 픽셀 수}. 실측한 크기만 들어 있다 (없으면 넓이로 가리지 않는다)
    size_area_px: Mapping[str, float] = field(default_factory=dict)
    #: 넓이가 기준에서 이 비율 안이어야 그 크기로 본다. 범위 0.1 ~ 0.5 (default: 0.3)
    size_tolerance: float = 0.3
    #: 이보다 오래된 영상으로는 판정하지 않는다 (s, default: 1.0). node.py 가 쓴다
    frame_max_age_s: float = 1.0

    # @property: 함수를 속성처럼 읽게 한다 (cfg.ready)
    @property
    def ready(self) -> bool:
        """판정에 꼭 필요한 값(판단 영역, 최소 넓이)이 실측되어 있나."""
        return not self.missing()

    def missing(self) -> list[str]:
        """실측 전(null)이라 판정을 막는 webcam.yaml 키 이름들. 로그에 그대로 적는다."""
        keys = []
        if self.roi is None:
            keys.append("held_block_check.roi_px")
        if self.min_block_area_px is None:
            keys.append("held_block_check.min_block_area_px")
        return keys


# ---------------- 판정 결과 ----------------
@dataclass(frozen=True)
class Observation:
    """판단 영역에서 본 것 (기대 품목과 견주기 전)."""

    #: 블록 색 픽셀이 최소 넓이 이상인가
    block_visible: bool
    #: 판정한 색 이름. 모르면 ""
    color: str
    #: 그 색의 픽셀 수 (넓이). 색을 모르면 가장 많은 색의 픽셀 수
    area_px: int
    #: 모든 색의 픽셀 수 합
    total_px: int
    #: 가장 많은 색의 비율 (0 ~ 1). 색 픽셀이 없으면 0
    ratio: float


@dataclass(frozen=True)
class HeldBlockResult:
    """CheckHeldBlock 응답에 그대로 옮길 값 (D07 6.2)."""

    #: ResultCode 숫자: 0, 103, 106, 206
    code: int
    block_visible: bool
    #: 인식한 품목 코드. 모르면 ""
    detected_item: str
    #: 인식 신뢰도 0 ~ 1
    confidence: float


def unavailable() -> HeldBlockResult:
    """판정할 수 없을 때의 응답: 206 NODE_TIMEOUT (영상 없음, 기준이 실측 전)."""
    return HeldBlockResult(int(ResultCode.NODE_TIMEOUT), False, "", 0.0)


# ---------------- 영상 자르기 ----------------
def crop(image: np.ndarray, roi: Roi) -> np.ndarray:
    """영상에서 판단 영역만 잘라 낸다.

    [인자] image: (높이, 너비, 3) 배열 / roi: 판단 영역 (영상 밖으로 나간 부분은 잘린다)
    [예외] 판단 영역이 영상과 전혀 겹치지 않으면 ValueError (webcam.yaml 의 roi_px 가
           영상 크기와 맞지 않는 경우. node.py 가 206 으로 돌려준다)
    """
    height, width = image.shape[:2]
    x0, y0 = max(0, roi.x), max(0, roi.y)
    x1, y1 = min(width, roi.x + roi.width), min(height, roi.y + roi.height)
    if x0 >= x1 or y0 >= y1:
        raise ValueError(f"판단 영역 {roi} 이 영상 {width}x{height} 밖에 있습니다")
    return image[y0:y1, x0:x1]


# ---------------- 색 세기 (D08 4.1 과 같은 방법) ----------------
def count_colors(hsv: np.ndarray, colors: Mapping[str, ColorRange]) -> dict[str, int]:
    """HSV 영상에서 색마다 픽셀 수를 센다.

    [인자] hsv: (높이, 너비, 3) uint8 배열, OpenCV HSV (H 0~179)
    [반환] {색 이름: 픽셀 수}. 채도·밝기가 기준보다 낮은 픽셀은 어느 색에도 세지 않는다
    """
    h = hsv[..., 0].astype(np.int32)
    s = hsv[..., 1].astype(np.int32)
    v = hsv[..., 2].astype(np.int32)
    counts: dict[str, int] = {}
    for name, rng in colors.items():
        in_hue = np.zeros(h.shape, dtype=bool)
        for low, high in rng.h_ranges:
            in_hue |= (h >= low) & (h <= high)  # |= : 구간 가운데 하나라도 맞으면 참
        counts[name] = int(np.count_nonzero(in_hue & (s >= rng.s_min) & (v >= rng.v_min)))
    return counts


def observe(hsv_roi: np.ndarray, cfg: CheckConfig) -> Observation:
    """판단 영역의 HSV 픽셀에서 블록이 보이는지와 색을 판정한다 (머리말 [순서]).

    [인자] hsv_roi: 판단 영역만 자른 HSV 배열 / cfg: 기준. cfg.ready 여야 한다
    [예외] cfg.min_block_area_px 가 None 이면 ValueError (부르기 전에 cfg.ready 를 확인한다)
    """
    if cfg.min_block_area_px is None:
        raise ValueError("min_block_area_px 가 실측 전(null)입니다")
    counts = count_colors(hsv_roi, cfg.colors)
    total = sum(counts.values())
    # max(..., key=...): 픽셀 수가 가장 많은 색 이름을 고른다.
    best = max(counts, key=lambda name: counts[name]) if counts else ""
    area = counts.get(best, 0)
    ratio = area / total if total else 0.0
    visible = total >= cfg.min_block_area_px
    color = best if visible and ratio >= cfg.dominant_ratio_min else ""
    return Observation(visible, color, area, total, ratio)


# ---------------- 크기와 품목 ----------------
def match_size(
    area_px: float, size_area_px: Mapping[str, float], sizes: list[str], tolerance: float
) -> tuple[str, float]:
    """넓이가 어느 크기의 기준에 가장 가까운지 본다.

    [인자] sizes: 후보 크기들 (모두 size_area_px 에 있어야 한다)
    [반환] (크기, 상대 오차). 가장 가까운 기준에서도 tolerance 를 넘으면 크기는 "" 이다
    """
    best_size, best_error = "", float("inf")
    for size in sizes:
        error = abs(area_px - size_area_px[size]) / size_area_px[size]
        if error < best_error:
            best_size, best_error = size, error
    return (best_size if best_error <= tolerance else ""), best_error


def split_item(item_code: str) -> tuple[str, str]:
    """품목 코드 "<크기>_<색>" 를 (크기, 색)으로 나눈다. 형식이 다르면 ("", "")."""
    size, sep, color = item_code.partition("_")  # partition: 첫 "_" 기준으로 세 토막
    return (size, color) if sep and size and color else ("", "")


def decide(
    expected_item: str,
    obs: Observation,
    cfg: CheckConfig,
    items: Mapping[str, tuple[str, str]],
) -> HeldBlockResult:
    """관찰 결과와 기대 품목을 견줘 응답을 정한다 (머리말 [순서]).

    [인자] expected_item: 들고 있어야 할 품목 코드 (예: "1x2_purple")
           obs: observe() 의 결과
           items: 품목 표 {item_code: (size, color)} (products.yaml). 비어 있으면 기대
                  품목의 크기·색만으로 판단한다
    [반환] HeldBlockResult (code 는 0, 103, 106 가운데 하나)
    """
    if not obs.block_visible:
        # 색 픽셀이 적을수록 '비었다'는 확신이 크다
        empty_confidence = 1.0 - min(1.0, obs.total_px / max(1.0, cfg.min_block_area_px or 1.0))
        return HeldBlockResult(int(ResultCode.EMPTY_GRASP), False, "", round(empty_confidence, 3))
    if not obs.color:
        # 블록은 보이는데 색이 섞여 있다 (머리말 [설계서와의 차이] 2)
        return HeldBlockResult(int(ResultCode.HELD_BLOCK_MISMATCH), True, "", round(obs.ratio, 3))

    expected_size, expected_color = split_item(expected_item)
    # 그 색을 가진 품목의 크기 후보. 품목 표가 없으면 기대 품목의 크기 하나로 본다
    sizes = sorted({size for size, color in items.values() if color == obs.color})
    if not items and expected_color == obs.color and expected_size:
        sizes = [expected_size]

    detected, confidence = "", obs.ratio
    if len(sizes) == 1:
        detected = f"{sizes[0]}_{obs.color}"  # 색으로 크기가 정해진다 (2x2 의 빨강·파랑·초록)
    elif sizes and all(size in cfg.size_area_px for size in sizes):
        size, error = match_size(obs.area_px, cfg.size_area_px, sizes, cfg.size_tolerance)
        if size:
            detected = f"{size}_{obs.color}"
            # 넓이가 기준에서 멀수록 신뢰도를 낮춘다 (허용치 끝에서 절반)
            confidence *= 1.0 - 0.5 * error / cfg.size_tolerance
    elif expected_color == obs.color:
        detected = expected_item  # 넓이 기준이 실측 전: 색만 본다 (머리말 차이 1)

    code = ResultCode.OK if detected == expected_item else ResultCode.HELD_BLOCK_MISMATCH
    return HeldBlockResult(int(code), True, detected, round(max(0.0, min(1.0, confidence)), 3))


def check_held_block(
    expected_item: str,
    hsv_roi: np.ndarray,
    cfg: CheckConfig,
    items: Mapping[str, tuple[str, str]],
) -> HeldBlockResult:
    """판단 영역의 HSV 픽셀 하나로 CheckHeldBlock 응답을 만든다 (observe → decide).

    [호출] node.py 의 서비스 콜백 (C가 GoPose(WEBCAM_CHECK) 뒤에 부른다)
    [반환] 기준이 실측 전이면 unavailable() (206). 그 밖에는 decide() 의 결과
    """
    if not cfg.ready:
        return unavailable()
    return decide(expected_item, observe(hsv_roi, cfg), cfg, items)
