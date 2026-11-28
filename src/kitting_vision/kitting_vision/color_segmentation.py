"""
==============================================================================
color_segmentation.py (kitting_vision)
HSV 색 분할과 윗면 색 이름 판정을 한다 (D08 4.1).

[단계] 3단계 (detect_block, estimate_stock). 5단계의 inspect_box 도 쓴다.
[순서]
  1) label_image: 영상 전체를 HSV 로 바꾸고 픽셀마다 색 번호를 붙인다.
     S < s_min 이거나 V < v_min 이거나 어느 H 범위에도 없으면 배경(-1)이다.
  2) majority_color: 윗면 픽셀(영상 마스크)을 가장자리에서 edge_erode_px 만큼 줄이고,
     가장 많은 색이 color_min_share(0.6) 이상이면 그 색, 아니면 모름("")이다.
     비율의 분모는 줄인 윗면의 모든 픽셀이다 (배경 픽셀 포함).
[사용]
  labels = label_image(bundle.color_bgr, config.colors)
  name, share = majority_color(labels, mask, config)
[근거] D08 4.1, vision.yaml colors·processing.edge_erode_px·block.color_min_share,
       hsv_check.py (같은 HSV 규칙으로 색 범위를 잰 도구, D13 6.3)
[!] rclpy 를 import 하지 않는다 (D08 2.2).
[!] OpenCV HSV 는 H 0 ~ 179 이다 (다른 프로그램의 0 ~ 360 과 다름).
[주의] 색끼리 H 범위가 겹치지 않는 것은 config.py 가 시작할 때 이미 확인했다.
       그래서 픽셀 하나는 많아야 색 하나에 든다.
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  np.ndarray: NumPy 의 n차원 배열(n-dimensional array). 같은 자료형 숫자를 표처럼 칸마다 담는다
  np: 배열 계산 패키지 NumPy 를 부르는 관례 별명 (import numpy as np)
  (H, W), (N, 3): 배열 모양. H 세로 픽셀 수, W 가로 픽셀 수, N·M 개수, 3 은 x·y·z 세 성분
  dtype: 배열 칸의 자료형(data type). 이름 끝 숫자는 비트 수 (uint8 은 8비트)
  uint, int, float: dtype 이름. 부호 없는 정수(uint8 은 0~255), 정수, 실수
  arg 붙은 함수: 값 대신 그 위치 번호(argument)를 돌려준다. argmax 가장 큰 값의 번호
  bincount: 0, 1, 2 … 각 정수가 몇 번 나오는지 센다 (bin 은 셈 칸)
  cv2: 영상 처리 패키지 OpenCV 의 Python 모듈 이름 (판 번호와 상관없이 cv2)
  cvtColor: 색 공간 바꾸기(convert color). COLOR_BGR2HSV 는 BGR → HSV (2 는 to)
  형태학 연산: erode 는 덩어리 가장자리를 깎는다(침식)
  BGR, RGB: 픽셀 색을 담는 순서. BGR 파랑·초록·빨강(OpenCV 기본), RGB 빨강·초록·파랑
  HSV: 색상(Hue, H)·채도(Saturation, S)·명도(Value, V) 로 나눈 색. OpenCV 는 H 0~179, S·V 0~255
  h_ranges, s_min, v_min: 색마다 H 범위, S 최솟값, V 최솟값 (vision.yaml 색 키를 따름)
  rclpy: ROS 2 의 Python 클라이언트 라이브러리 (ROS Client Library for Python)
  이름 끝 단위: _px 픽셀
  공유 yaml 키를 따른 짧은 이름: erode 깎기
  타입 힌트: Mapping 키 → 값 사전
==============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import cv2
import numpy as np

from kitting_vision.config import ColorRange, VisionConfig

#: 배경 픽셀의 색 번호
BACKGROUND = -1


@dataclass(frozen=True)
class ColorLabels:
    """영상 전체의 색 번호."""

    #: (H, W) int8. 색 번호 = names 의 순서, 배경 = -1
    labels: np.ndarray
    #: 색 이름 (vision.yaml colors 순서)
    names: tuple[str, ...]


def label_image(bgr: np.ndarray, colors: Mapping[str, ColorRange]) -> ColorLabels:
    """영상 픽셀마다 색 번호를 붙인다 (D08 4.1).

    [인자] bgr: (H, W, 3) uint8, colors: vision.yaml colors (config.py)
    """
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    hue, saturation, value = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    labels = np.full(hue.shape, BACKGROUND, dtype=np.int8)
    names = tuple(colors)
    for index, name in enumerate(names):
        color_range = colors[name]
        in_hue = np.zeros(hue.shape, dtype=bool)
        for low, high in color_range.h_ranges:
            in_hue |= (hue >= low) & (hue <= high)
        labels[in_hue & (saturation >= color_range.s_min) & (value >= color_range.v_min)] = index
    return ColorLabels(labels, names)


def erode_mask(mask: np.ndarray, pixels: int) -> np.ndarray:
    """영상 마스크를 가장자리에서 pixels 픽셀만큼 줄인다. 다 없어지면 원래 마스크를 돌려준다.

    작은 윗면(멀리서 본 1x1)에서 줄이다 모두 사라지면 색을 볼 수 없으므로 줄이지 않는다.
    """
    if pixels <= 0 or not mask.any():
        return mask
    # 계산을 줄이려고 마스크가 있는 사각형만 잘라 줄인다
    rows, columns = np.nonzero(mask)
    row_start, row_stop = (
        max(0, rows.min() - pixels - 1),
        min(mask.shape[0], rows.max() + pixels + 2),
    )
    column_start, column_stop = (
        max(0, columns.min() - pixels - 1),
        min(mask.shape[1], columns.max() + pixels + 2),
    )
    crop = mask[row_start:row_stop, column_start:column_stop].astype(np.uint8)
    kernel = np.ones((2 * pixels + 1, 2 * pixels + 1), dtype=np.uint8)
    small = cv2.erode(crop, kernel).astype(bool)
    if not small.any():
        return mask
    out = np.zeros_like(mask)
    out[row_start:row_stop, column_start:column_stop] = small
    return out


def majority_color(
    labels: ColorLabels, mask: np.ndarray, config: VisionConfig
) -> tuple[str, float]:
    """윗면 영역에서 가장 많은 색을 고른다 (D08 4.1).

    [인자] mask: 윗면 픽셀 (H, W) bool (block_analyzer 가 높이 지도 점에서 만든다)
    [반환] (색 이름 또는 "", 그 색의 비율 0 ~ 1). 비율이 color_min_share 보다 낮으면 이름은 ""
    """
    shrunk = erode_mask(mask, config.processing.edge_erode_px)
    values = labels.labels[shrunk]
    if values.size == 0:
        return "", 0.0
    counts = np.bincount(values[values >= 0].astype(np.int64), minlength=len(labels.names))
    if counts.sum() == 0:
        return "", 0.0
    best = int(np.argmax(counts))
    share = float(counts[best]) / float(values.size)
    if share < config.block.color_min_share:
        return "", share
    return labels.names[best], share
