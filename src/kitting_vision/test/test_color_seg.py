"""
==============================================================================
test_color_seg.py
색 판정(color_seg.py)의 단위 시험이다 (VT-1의 pytest 부분). ROS 없이 돌아간다.

[사용] cd src/kitting_vision && python3 -m pytest test/test_color_seg.py -q
[근거] D08 4.1 (색 범위와 60% 규칙), 9절 VT-1, D13 6.3
[주의] 여기서는 vision.yaml 의 범위가 규칙대로 쓰이는지만 본다. 범위 값 자체가 셀
       조명에 맞는지는 실물 VT-1(9품목 × 10번)로 확인한다.
       TODO(A): [실측 필요] 실물 영상으로 VT-1을 돌리고 colors.measured_on 을 적는다
==============================================================================
"""

import numpy as np
import pytest
from synth import HSV_OF

from kitting_vision import color_seg

COLOR_NAMES = ["red", "orange", "yellow", "green", "blue", "purple"]


def _pixels(hsv: tuple[int, int, int], count: int) -> np.ndarray:
    """같은 HSV 값의 픽셀 count 개를 만든다."""
    return np.tile(np.array(hsv, dtype=np.uint8), (count, 1))


# @pytest.mark.parametrize: 같은 시험을 값만 바꿔 여러 번 돌린다 (색마다 한 번).
@pytest.mark.parametrize("name", COLOR_NAMES)
def test_vt1_each_color_is_named(cfg, name):
    """VT-1: 여섯 색의 대표 HSV 값이 제 이름으로 판정된다."""
    color, share = color_seg.dominant_color(
        _pixels(HSV_OF[name], 100), cfg.vision.colors.ranges, cfg.vision.block.color_min_share
    )
    assert color == name and share == pytest.approx(1.0)


def test_vt1_red_has_two_hue_ranges(cfg):
    """VT-1: 빨강은 H 0 근처와 179 근처가 모두 빨강이다 (D08 4.1)."""
    ranges = cfg.vision.colors.ranges
    for hue in (2, 175):
        assert color_seg.dominant_color(_pixels((hue, 200, 200), 10), ranges, 0.6)[0] == "red"


def test_vt1_orange_yellow_boundary(cfg):
    """VT-1: 주황과 노랑의 경계(H 20과 21)가 D08 4.1 표대로 갈린다."""
    ranges = cfg.vision.colors.ranges
    assert color_seg.dominant_color(_pixels((20, 200, 200), 10), ranges, 0.6)[0] == "orange"
    assert color_seg.dominant_color(_pixels((21, 200, 200), 10), ranges, 0.6)[0] == "yellow"


def test_low_saturation_is_background(cfg):
    """채도나 밝기가 낮은 픽셀(테이블, 그림자)은 배경이다 (D08 4.1)."""
    labels = color_seg.classify_pixels(
        np.array([[28, 30, 200], [28, 200, 30], [0, 0, 120]], dtype=np.uint8),
        cfg.vision.colors.ranges,
    )
    assert (labels == color_seg.BACKGROUND).all()


def test_color_needs_min_share(cfg):
    """가장 많은 색이 60% 미만이면 모름("")이다 (D08 4.1). 분모는 배경까지 넣은 전체다."""
    ranges = cfg.vision.colors.ranges
    mixed = np.vstack([_pixels(HSV_OF["yellow"], 59), _pixels(HSV_OF["gray"], 41)])
    color, share = color_seg.dominant_color(mixed, ranges, 0.6)
    assert color == "" and share == pytest.approx(0.59)
    enough = np.vstack([_pixels(HSV_OF["yellow"], 60), _pixels(HSV_OF["purple"], 40)])
    assert color_seg.dominant_color(enough, ranges, 0.6)[0] == "yellow"


def test_no_pixels_is_unknown(cfg):
    """픽셀이 없으면 모름("")이다."""
    empty = np.zeros((0, 3), dtype=np.uint8)
    assert color_seg.dominant_color(empty, cfg.vision.colors.ranges, 0.6) == ("", 0.0)


def test_bgr_to_hsv_known_values():
    """BGR → HSV 변환이 OpenCV 방식(H 0 ~ 179)과 같다."""
    bgr = np.array(
        [[0, 0, 255], [0, 255, 0], [255, 0, 0], [0, 255, 255], [128, 128, 128], [0, 0, 0]],
        dtype=np.uint8,
    )
    hsv = color_seg.bgr_to_hsv(bgr)
    assert hsv.tolist() == [
        [0, 255, 255],  # 빨강
        [60, 255, 255],  # 초록
        [120, 255, 255],  # 파랑
        [30, 255, 255],  # 노랑
        [0, 0, 128],  # 회색: 채도 0
        [0, 0, 0],  # 검정
    ]


def test_bgr_to_hsv_matches_opencv():
    """OpenCV 가 있으면 무작위 색에서 두 변환의 차이가 1 이하다 (ROS PC에서만 실행)."""
    cv2 = pytest.importorskip("cv2")  # importorskip: 그 모듈이 없으면 이 시험을 건너뛴다
    rng = np.random.default_rng(1)
    bgr = rng.integers(0, 256, size=(32, 32, 3), dtype=np.uint8)
    ours = color_seg.bgr_to_hsv(bgr).astype(int)
    theirs = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV).astype(int)
    hue_diff = np.abs(ours[..., 0] - theirs[..., 0])
    hue_diff = np.minimum(hue_diff, 180 - hue_diff)  # H는 0과 179가 이웃이다
    # 채도가 아주 낮은 픽셀은 H가 불안정하므로 비교에서 뺀다
    stable = theirs[..., 1] > 20
    assert hue_diff[stable].max() <= 1
    assert np.abs(ours[..., 1:] - theirs[..., 1:]).max() <= 1


def test_h_overlaps_finds_clash():
    """H 구간이 겹치는 색 쌍을 찾는다. 설정 검사가 이 함수를 쓴다."""
    a = color_seg.ColorRange("a", ((0, 10),), 0, 0)
    b = color_seg.ColorRange("b", ((10, 20),), 0, 0)
    c = color_seg.ColorRange("c", ((21, 30),), 0, 0)
    assert color_seg.h_overlaps((a, b, c)) == [("a", "b")]
