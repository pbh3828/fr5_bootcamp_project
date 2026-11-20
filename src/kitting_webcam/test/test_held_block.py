"""
==============================================================================
test_held_block.py
든 블록의 색·크기 판정(held_block.py)의 단위 시험이다. ROS 와 cv2 없이 돌아간다.

실제 영상 대신 HSV 값을 직접 넣은 배열을 쓴다. 색 범위는 저장소의 webcam.yaml 값을
그대로 읽으므로, 그 값을 잘못 고치면 이 시험이 먼저 알려 준다.

[사용] cd src/kitting_webcam && python3 -m pytest test/test_held_block.py -q
[근거] D07 6.2 (CheckHeldBlock 의 code 네 가지), D02 7절 T3(빈손)·T4(다른 블록),
       D08 4.1 (색 범위, 60% 기준), D12 4.2 (품목 9종의 크기와 색)
[주의] 실물 판정 성공률은 확인 시험 V4 에서 잰다 (SRS). 여기서는 판정 규칙만 확인한다.
==============================================================================
"""

from dataclasses import replace

import numpy as np
import pytest

from kitting_webcam import held_block as hb
from kitting_webcam.held_block import ResultCode as RC

#: 시험에 쓰는 색의 HSV 값 (OpenCV HSV: H 0~179). webcam.yaml 범위의 가운데쯤이다.
HSV = {
    "red": (3, 200, 200),
    "red_high": (175, 200, 200),  # 빨강의 두 번째 구간 (170~179)
    "orange": (15, 200, 200),
    "yellow": (28, 200, 200),
    "green": (60, 200, 200),
    "blue": (100, 200, 200),
    "purple": (140, 200, 200),
}
#: 배경: 채도가 낮은 회색 (작업대, 그리퍼)
BACKGROUND = (0, 10, 120)


def scene(**pixels: int) -> np.ndarray:
    """100×100 판단 영역을 만든다. 예: scene(yellow=600) 은 노랑 600픽셀, 나머지는 배경.

    [인자] pixels: 색 이름 = 픽셀 수. ** 는 이름 붙은 인자를 dict 로 받는다
    """
    flat = np.empty((100 * 100, 3), dtype=np.uint8)
    flat[:] = BACKGROUND
    start = 0
    for name, count in pixels.items():
        flat[start : start + count] = HSV[name]
        start += count
    return flat.reshape(100, 100, 3)


# ---------------- 색 세기 ----------------
@pytest.mark.parametrize("name", ["red", "orange", "yellow", "green", "blue", "purple"])
def test_each_color_is_counted_as_itself(measured, name) -> None:
    """webcam.yaml 의 색 범위: 여섯 색이 서로 섞이지 않고 제 이름으로 세어진다."""
    counts = hb.count_colors(scene(**{name: 500}), measured.colors)
    assert counts[name] == 500
    assert sum(counts.values()) == 500  # 배경(채도 낮음)은 어느 색에도 세지 않는다


def test_red_has_two_hue_ranges(measured) -> None:
    """빨강은 H 0 근처와 179 근처 두 구간을 모두 센다."""
    counts = hb.count_colors(scene(red=300, red_high=200), measured.colors)
    assert counts["red"] == 500


def test_dark_or_pale_pixels_are_background(measured) -> None:
    """채도나 밝기가 기준보다 낮으면 색으로 세지 않는다 (그림자, 금속 그리퍼)."""
    image = scene()
    image[:10, :, :] = (28, 200, 30)  # 노랑 색상이지만 너무 어둡다
    image[10:20, :, :] = (28, 20, 200)  # 노랑 색상이지만 채도가 낮다
    assert sum(hb.count_colors(image, measured.colors).values()) == 0


# ---------------- 0 OK ----------------
@pytest.mark.parametrize(
    "expected, pixels",
    [
        ("1x1_yellow", {"yellow": 600}),
        ("1x2_yellow", {"yellow": 1200}),
        ("1x2_purple", {"purple": 1150}),
        ("2x2_red", {"red": 1500}),
        ("2x2_blue", {"blue": 900}),  # 파랑은 2x2 뿐이라 넓이와 상관없이 2x2 다
    ],
)
def test_ok_when_color_and_size_match(measured, cfg, expected, pixels) -> None:
    """0 OK: 색과 크기가 기대 품목과 같다."""
    result = hb.check_held_block(expected, scene(**pixels), measured, cfg.items)
    assert result.code == RC.OK
    assert (result.block_visible, result.detected_item) == (True, expected)
    assert 0.5 < result.confidence <= 1.0


# ---------------- 106 HELD_BLOCK_MISMATCH (T4) ----------------
def test_t4_wrong_color(measured, cfg) -> None:
    """T4: 색이 다르면 106 이고 인식한 품목을 돌려준다."""
    result = hb.check_held_block("1x1_yellow", scene(orange=600), measured, cfg.items)
    assert (result.code, result.detected_item) == (RC.HELD_BLOCK_MISMATCH, "1x1_orange")
    assert result.block_visible is True


def test_t4_wrong_size_same_color(measured, cfg) -> None:
    """T4: 색은 같지만 넓이가 다른 크기면 106 이다 (1x1 을 기대했는데 1x2)."""
    result = hb.check_held_block("1x1_purple", scene(purple=1200), measured, cfg.items)
    assert (result.code, result.detected_item) == (RC.HELD_BLOCK_MISMATCH, "1x2_purple")


def test_t4_area_fits_no_size(measured, cfg) -> None:
    """넓이가 어느 크기의 기준에도 맞지 않으면 품목을 모름("")으로 두고 106 이다."""
    # 900 은 600 에서 +50 %, 1200 에서 −25 % → 1x2. 2500 은 어느 쪽에서도 30 % 를 넘는다
    result = hb.check_held_block("1x2_yellow", scene(yellow=2500), measured, cfg.items)
    assert (result.code, result.detected_item) == (RC.HELD_BLOCK_MISMATCH, "")


def test_t4_mixed_colors_are_unknown(measured, cfg) -> None:
    """가장 많은 색이 60 % 에 못 미치면 색을 모름으로 두고 106 이다 (D08 4.1)."""
    result = hb.check_held_block("1x1_yellow", scene(yellow=500, purple=500), measured, cfg.items)
    assert (result.code, result.detected_item) == (RC.HELD_BLOCK_MISMATCH, "")
    assert result.block_visible is True and result.confidence == 0.5


def test_small_other_color_does_not_disturb(measured, cfg) -> None:
    """다른 색이 조금 섞여도 60 % 이상이면 그 색으로 판정한다."""
    result = hb.check_held_block("1x1_yellow", scene(yellow=600, blue=100), measured, cfg.items)
    assert (result.code, result.detected_item) == (RC.OK, "1x1_yellow")


# ---------------- 103 EMPTY_GRASP (T3) ----------------
def test_t3_empty_hand(measured, cfg) -> None:
    """T3: 판단 영역에 블록 색이 없으면 103 이고 block_visible 은 false 다."""
    result = hb.check_held_block("1x1_yellow", scene(), measured, cfg.items)
    assert (result.code, result.block_visible, result.detected_item) == (RC.EMPTY_GRASP, False, "")
    assert result.confidence == 1.0


def test_t3_few_pixels_are_not_a_block(measured, cfg) -> None:
    """색 픽셀이 최소 넓이(200)보다 적으면 블록이 아니라고 본다 (잡음, 반사)."""
    below = hb.check_held_block("1x1_yellow", scene(yellow=199), measured, cfg.items)
    at = hb.check_held_block("2x2_green", scene(green=200), measured, cfg.items)
    assert below.code == RC.EMPTY_GRASP and 0.0 <= below.confidence < 0.1
    assert at.code == RC.OK


# ---------------- 206 NODE_TIMEOUT ----------------
def test_unmeasured_config_gives_206(cfg) -> None:
    """실측 전(webcam.yaml 의 null)이면 OK 가 아니라 206 을 돌려준다 (모르면 멈춤)."""
    assert cfg.check.ready is False
    result = hb.check_held_block("1x1_yellow", scene(yellow=600), cfg.check, cfg.items)
    assert result == hb.unavailable()
    assert (result.code, result.block_visible, result.confidence) == (RC.NODE_TIMEOUT, False, 0.0)
    with pytest.raises(ValueError):
        hb.observe(scene(yellow=600), cfg.check)


# ---------------- 넓이 기준이 실측 전일 때 ----------------
def test_color_only_when_size_area_is_unmeasured(measured, cfg) -> None:
    """넓이 기준이 null 이면 색만 본다: 같은 색의 1x1 과 1x2 는 구별하지 않는다 (제안)."""
    color_only = replace(measured, size_area_px={})
    same = hb.check_held_block("1x1_purple", scene(purple=1200), color_only, cfg.items)
    other = hb.check_held_block("1x1_purple", scene(yellow=600), color_only, cfg.items)
    unique = hb.check_held_block("1x1_purple", scene(green=900), color_only, cfg.items)
    assert (same.code, same.detected_item) == (RC.OK, "1x1_purple")
    assert (other.code, other.detected_item) == (RC.HELD_BLOCK_MISMATCH, "")  # 어느 노랑인지 모름
    assert (unique.code, unique.detected_item) == (RC.HELD_BLOCK_MISMATCH, "2x2_green")


def test_partial_size_area_is_treated_as_unmeasured(measured, cfg) -> None:
    """두 크기 가운데 하나만 쟀으면 넓이로 가리지 않는다 (잘못 가리는 것보다 색만 보는 쪽)."""
    partial = replace(measured, size_area_px={"1x1": 600.0})
    result = hb.check_held_block("1x2_orange", scene(orange=1200), partial, cfg.items)
    assert (result.code, result.detected_item) == (RC.OK, "1x2_orange")


def test_works_without_products_yaml(measured) -> None:
    """품목 표가 없어도(products.yaml 없음) 기대 품목의 색으로 판단한다."""
    ok = hb.check_held_block("1x1_yellow", scene(yellow=600), measured, {})
    wrong = hb.check_held_block("1x1_yellow", scene(blue=600), measured, {})
    assert ok.code == RC.OK and ok.detected_item == "1x1_yellow"
    assert wrong.code == RC.HELD_BLOCK_MISMATCH and wrong.detected_item == ""


# ---------------- 도우미 ----------------
def test_match_size_and_split_item() -> None:
    """넓이로 크기 고르기와 품목 코드 나누기."""
    areas = {"1x1": 600.0, "1x2": 1200.0}
    assert hb.match_size(650, areas, ["1x1", "1x2"], 0.3)[0] == "1x1"
    assert hb.match_size(1000, areas, ["1x1", "1x2"], 0.3)[0] == "1x2"
    assert hb.match_size(3000, areas, ["1x1", "1x2"], 0.3)[0] == ""
    assert hb.split_item("1x2_purple") == ("1x2", "purple")
    assert hb.split_item("purple") == ("", "") and hb.split_item("") == ("", "")


def test_crop_clips_to_image() -> None:
    """판단 영역이 영상 밖으로 나가면 겹치는 부분만 자르고, 전혀 안 겹치면 오류다."""
    image = np.zeros((360, 640, 3), dtype=np.uint8)
    assert hb.crop(image, hb.Roi(10, 20, 100, 50)).shape == (50, 100, 3)
    assert hb.crop(image, hb.Roi(600, 340, 100, 50)).shape == (20, 40, 3)
    with pytest.raises(ValueError):
        hb.crop(image, hb.Roi(700, 0, 50, 50))
