"""
==============================================================================
color_seg.py
HSV 색 분할과 색 이름 판정이다 (D08 4.1). ROS 와 OpenCV 없이 numpy 만 쓴다.

색마다 H 구간과 S·V 하한을 두고, 어느 범위에도 들지 않는 픽셀(테이블, 그림자)은
배경으로 본다. 윗면 픽셀 중 가장 많은 색이 정한 비율 이상이면 그 색으로 판정한다.

[순서] 1) classify_pixels : 픽셀마다 색 번호를 붙인다 (배경은 -1)
       2) dominant_color  : 가장 많은 색과 그 비율을 구한다. 비율이 모자라면 ""
[사용] name, share = dominant_color(hsv[top_mask], cfg.colors.ranges, 0.6)
[설정] vision.yaml colors (H 0 ~ 179, S·V 0 ~ 255, OpenCV 기준), block.color_min_share
[근거] D08 4.1, D13 6.3, FR-301, 시험 VT-1
[주의] 색 범위 값은 D08 4.1의 시작값이다.
       TODO(A): [실측 필요] 셀 조명에서 실물 블록을 찍어 vision.yaml colors 를 맞춘다 (D13 6.3)
[설계서와의 차이] bgr_to_hsv 를 numpy 로 한 번 더 구현했다. OpenCV 가 없는 PC에서도
    pytest 가 돌게 하려는 것이다. 노드는 cv2.cvtColor 를 쓴다 (결과는 반올림 차이뿐이다).
==============================================================================
"""

from __future__ import annotations

# dataclass: 필드 선언만으로 __init__ 등을 만들어 주는 데코레이터.
# frozen=True 면 만든 뒤 값을 바꿀 수 없다 (설정은 읽기 전용이어야 하므로).
from dataclasses import dataclass

import numpy as np

#: OpenCV 8비트 HSV에서 H의 최댓값 (H는 0 ~ 179, 실제 각도의 절반)
H_MAX = 179
#: S와 V의 최댓값
SV_MAX = 255
#: 배경(어느 색 범위에도 들지 않음)을 뜻하는 색 번호
BACKGROUND = -1


@dataclass(frozen=True)
class ColorRange:
    """색 하나의 HSV 범위 (vision.yaml colors 의 한 항목)."""

    #: 색 이름. 품목 코드의 색 부분과 같다. 예: "purple"
    name: str
    #: H 구간 목록 ((시작, 끝), ...). 양 끝 포함, 범위 0 ~ 179. 빨강은 두 구간이다
    h_ranges: tuple[tuple[int, int], ...]
    #: 채도 하한. 범위 0 ~ 255
    s_min: int
    #: 밝기 하한. 범위 0 ~ 255
    v_min: int


# ---------------- 색 공간 변환 ----------------
def bgr_to_hsv(bgr: np.ndarray) -> np.ndarray:
    """BGR 8비트 영상을 OpenCV 방식 HSV(H 0 ~ 179, S·V 0 ~ 255)로 바꾼다.

    [호출] 시험과 도구. 노드는 같은 결과를 내는 cv2.cvtColor 를 쓴다
    [인자] bgr: (..., 3) uint8
    [반환] 같은 모양의 uint8 배열
    """
    arr = np.asarray(bgr, dtype=np.float32)
    b, g, r = arr[..., 0], arr[..., 1], arr[..., 2]
    v = np.maximum(np.maximum(b, g), r)
    delta = v - np.minimum(np.minimum(b, g), r)
    # delta 가 0인 회색 픽셀은 H를 0으로 둔다 (0으로 나누지 않게 1로 바꿔 계산)
    safe = np.where(delta > 0, delta, 1.0)
    h = np.where(
        v == r,
        (g - b) / safe,
        np.where(v == g, 2.0 + (b - r) / safe, 4.0 + (r - g) / safe),
    )
    h = np.where(delta > 0, (h * 30.0) % 180.0, 0.0)  # 60도 단위 → OpenCV의 절반 각도
    s = np.where(v > 0, delta / np.where(v > 0, v, 1.0) * SV_MAX, 0.0)
    out = np.stack([np.round(h) % 180, np.round(s), v], axis=-1)
    return out.astype(np.uint8)


# ---------------- 색 판정 (D08 4.1) ----------------
def classify_pixels(hsv: np.ndarray, ranges: tuple[ColorRange, ...]) -> np.ndarray:
    """픽셀마다 색 번호(ranges 의 순번)를 붙인다. 어느 범위에도 안 들면 BACKGROUND(-1).

    [인자] hsv: (..., 3) uint8, OpenCV HSV
    [반환] hsv 의 앞 차원과 같은 모양의 int8 배열
    [주의] 색끼리 H 구간이 겹치지 않아야 한다 (config.py 가 시작할 때 검사한다).
    """
    hsv = np.asarray(hsv)
    h = hsv[..., 0].astype(np.int16)
    s = hsv[..., 1]
    v = hsv[..., 2]
    labels = np.full(h.shape, BACKGROUND, dtype=np.int8)
    for index, color in enumerate(ranges):
        in_h = np.zeros(h.shape, dtype=bool)
        for lo, hi in color.h_ranges:
            in_h |= (h >= lo) & (h <= hi)
        labels[in_h & (s >= color.s_min) & (v >= color.v_min)] = index
    return labels


def dominant_color(
    hsv_pixels: np.ndarray, ranges: tuple[ColorRange, ...], min_share: float
) -> tuple[str, float]:
    """픽셀 묶음에서 가장 많은 색을 고른다.

    [호출] block_analyzer.analyze_top (윗면 픽셀을 넘겨받는다)
    [인자] hsv_pixels: (N, 3) uint8. 윗면을 가장자리에서 줄인 영역의 픽셀
           min_share: 이 비율 이상이어야 그 색으로 본다 (vision.yaml color_min_share)
    [반환] (색 이름, 비율). 비율이 모자라거나 픽셀이 없으면 색 이름은 "" (모름)
    [주의] 비율의 분모는 배경으로 판정된 픽셀까지 넣은 전체 픽셀 수다 (D08 4.1
           '윗면 픽셀 중 가장 많은 색이 60% 이상').
    """
    pixels = np.asarray(hsv_pixels).reshape(-1, 3)
    if pixels.shape[0] == 0 or not ranges:
        return "", 0.0
    labels = classify_pixels(pixels, ranges)
    counts = np.array([(labels == i).sum() for i in range(len(ranges))])
    best = int(counts.argmax())
    share = float(counts[best]) / float(pixels.shape[0])
    if share < min_share:
        return "", share
    return ranges[best].name, share


def h_overlaps(ranges: tuple[ColorRange, ...]) -> list[tuple[str, str]]:
    """H 구간이 서로 겹치는 색 쌍을 찾는다. 설정 검사에 쓴다 (D13 6.3의 2).

    [반환] 겹치는 (색 이름, 색 이름) 목록. 없으면 빈 목록
    """
    pairs: list[tuple[str, str]] = []
    for i, a in enumerate(ranges):
        for b in ranges[i + 1 :]:
            if any(
                lo_a <= hi_b and lo_b <= hi_a
                for lo_a, hi_a in a.h_ranges
                for lo_b, hi_b in b.h_ranges
            ):
                pairs.append((a.name, b.name))
    return pairs
