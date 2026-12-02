"""
==============================================================================
test_stock.py (kitting_vision)
색 분할(color_segmentation), 블록 판정(block_analyzer), 자리 관찰(detect_block),
재고(estimate_stock)를 합성 영상으로 확인한다.

[단계] 3단계 (→ /vision/detect_block, /vision/estimate_stock)
[사용] cd src/kitting_vision && python3 -m pytest -q test/test_stock.py
[근거] D08 4.1 ~ 4.4 (색, 윗면, 크기, 개수), D08 5.2 (판정 순서 101 → 301 → 101 → 201 → 102 → OK),
       D08 5.3 (재고, LEVEL_EMPTY·LEVEL_UNKNOWN, 자리 밖 블록), D02 7절 P1 ~ P4
[주의] 자리 위치·방향은 cell.yaml 실측 전이라 시험 값을 넣는다 (SLOTS_ONE_ROW 등).
       블록 색은 vision.yaml 색 범위의 한가운데로 만든다 (synth_scene.color_for). 그래서 색 범위를
       실측 값으로 바꿔도 이 시험은 그대로 맞아야 한다. 틀리면 두 색 범위가 너무 가깝다는 뜻이다.
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  np: 배열 계산 패키지 NumPy 를 부르는 관례 별명 (import numpy as np)
  dtype: 배열 칸의 자료형(data type). 이름 끝 숫자는 비트 수 (uint8 은 8비트)
  uint, int, float: dtype 이름. 부호 없는 정수(uint8 은 0~255), 정수, 실수
  x, y, z: 3차원 좌표 성분 (m). 어느 좌표계인지는 변수 이름이나 주석에 적었다
  yaw: z 축(위쪽) 둘레 회전각 (rad). 위에서 내려다볼 때 반시계 방향이 +
  BGR, RGB: 픽셀 색을 담는 순서. BGR 파랑·초록·빨강(OpenCV 기본), RGB 빨강·초록·파랑
  ID, _id: 식별 번호(identifier). 예: slot_id 자리 이름(S1 등)
  이름 끝 단위: _m 미터, _deg 도
  pytest.approx: 작은 오차를 허용하는 같음 비교 (approximately). abs 는 허용 오차
  @pytest.mark.parametrize: 같은 시험을 주어진 값마다 한 번씩 돌린다
  @pytest.fixture: 시험 함수가 인자 이름으로 받아 쓰는 준비물을 만든다
  dataclasses.replace: 바꿀 수 없는(frozen) dataclass 를 몇 필드만 바꾼 새 객체로 복사한다
==============================================================================
"""

import dataclasses
import math

import numpy as np
import pytest
from synth_scene import Scene, color_for

from kitting_vision import codes, color_segmentation, debug_view, stock
from kitting_vision.config import SlotSpecification

#: 블록 한 변 (m)
UNIT_M = 0.025


# ---------------- 준비 ----------------
@pytest.fixture(scope="module")
def config(vision_config):
    """S1(1x1_yellow)과 S4(2x2_red) 자리만 시험 값으로 채운 설정."""
    slots = dict(vision_config.slots)
    slots["S1"] = SlotSpecification("S1", (0.40, 0.0), 0.0, 0.0, "+x")
    slots["S4"] = SlotSpecification("S4", (0.40, 0.075), 0.0, 0.0, "+x")
    return dataclasses.replace(vision_config, slots=slots)


def _detect(config, build, slot="S1", item="1x1_yellow", camera_xyz=(0.40, 0.0, 0.30)):
    """build(scene) 로 장면을 만들고 자리 위 0.3 m 에서 찍어 detect_block 을 부른다."""
    scene = Scene((0.28, 0.52), (-0.12, 0.17))
    build(scene)
    bundle = scene.render(camera_xyz)
    labels = color_segmentation.label_image(bundle.color_bgr, config.colors)
    return stock.detect_block(bundle, labels, config, slot, item)


# ---------------- 색 분할 (D08 4.1) ----------------
def test_label_image_each_color(vision_config):
    """색 범위 한가운데 색은 그 이름으로, 바닥(채도 낮음)은 배경(-1)으로 나뉜다."""
    names = list(vision_config.colors)
    image = np.zeros((10, 10 * (len(names) + 1), 3), dtype=np.uint8)
    for index, name in enumerate(names):
        image[:, 10 * index : 10 * (index + 1)] = color_for(vision_config, name)
    image[:, -10:] = (165, 172, 178)
    labels = color_segmentation.label_image(image, vision_config.colors)
    for index, name in enumerate(names):
        assert labels.names[labels.labels[5, 10 * index + 5]] == name
    assert labels.labels[5, -5] == color_segmentation.BACKGROUND


# ---------------- detect_block (D08 5.2) ----------------
def test_detect_ok_counts_stack(config):
    """펼친 1x1 세 개 + 그 하나 위에 한 개 = 4개. 가장 높은 것(겹친 위)을 고른다."""
    yellow_bgr = color_for(config, "yellow")

    def build(scene):
        scene.add_block(0.385, -0.015, math.radians(5), (UNIT_M, UNIT_M), 0.0, yellow_bgr)
        scene.add_block(0.420, 0.012, 0.0, (UNIT_M, UNIT_M), 0.0, yellow_bgr)
        scene.add_block(0.385, 0.022, math.radians(-8), (UNIT_M, UNIT_M), 0.0, yellow_bgr)
        scene.add_block(0.386, 0.023, math.radians(-8), (UNIT_M, UNIT_M), UNIT_M, yellow_bgr)

    result = _detect(config, build)
    assert result.code == codes.OK, result.detail
    assert result.found and result.matches and result.detected_item == "1x1_yellow"
    assert result.count_estimate == 4
    pose = result.chosen.pose
    assert (pose.x, pose.y, pose.z) == pytest.approx((0.386, 0.023, 0.050), abs=0.002)
    # 1x1 은 정사각형이라 잡는 방향은 90도마다 같다: −8도 또는 82도
    assert math.sin(2 * (pose.yaw - math.radians(-8))) == pytest.approx(0.0, abs=0.05)


def test_detect_empty(config):
    """바닥만 보이면 301 OUT_OF_STOCK, 개수 0 (P1)."""
    result = _detect(config, lambda scene: None)
    assert result.code == codes.OUT_OF_STOCK
    assert result.count_estimate == 0 and not result.found


def test_detect_wrong_item(config):
    """1x1_yellow 자리에 1x1_orange: 201 SLOT_STOCK_MISMATCH, detected_item 을 알려 준다 (P2)."""
    orange_bgr = color_for(config, "orange")
    result = _detect(
        config, lambda scene: scene.add_block(0.40, 0.0, 0.0, (UNIT_M, UNIT_M), 0.0, orange_bgr)
    )
    assert result.code == codes.SLOT_STOCK_MISMATCH
    assert result.found and not result.matches and result.detected_item == "1x1_orange"


def test_detect_tilted(config):
    """12도 기운 블록 하나뿐: 102 BLOCK_NOT_GRASPABLE (P4, 기울기 기준 vision.yaml block)."""
    yellow_bgr = color_for(config, "yellow")
    result = _detect(
        config,
        lambda scene: scene.add_block(
            0.40, 0.0, 0.0, (UNIT_M, UNIT_M), 0.0, yellow_bgr, tilt_deg=12
        ),
    )
    assert result.code == codes.BLOCK_NOT_GRASPABLE
    assert result.matches and result.chosen is None


def test_detect_touching_pair(config):
    """맞붙은 1x1 두 개를 50 mm 하나(1x2)로 보지 않고 두 개로 나눈다."""
    yellow_bgr = color_for(config, "yellow")

    def build(scene):
        scene.add_block(0.40, 0.0, 0.0, (UNIT_M, UNIT_M), 0.0, yellow_bgr)
        scene.add_block(0.425, 0.0, 0.0, (UNIT_M, UNIT_M), 0.0, yellow_bgr)

    result = _detect(config, build)
    assert result.code == codes.OK, result.detail
    assert result.count_estimate == 2
    assert result.detected_item == "1x1_yellow"


@pytest.mark.parametrize("stacked, count, top_z", [(1, 1, 0.050), (2, 2, 0.100)])
def test_detect_2x2(config, stacked, count, top_z):
    """2x2 손잡이: 윗면은 손잡이(25×25), 높이 50 mm 에 1개로 센다 (D08 4.3, 4.4)."""
    red_bgr = color_for(config, "red")

    def build(scene):
        for layer in range(stacked):
            scene.add_2x2(0.40, 0.075, math.radians(3), 0.050 * layer, red_bgr)

    result = _detect(config, build, slot="S4", item="2x2_red", camera_xyz=(0.40, 0.075, 0.30))
    assert result.code == codes.OK, result.detail
    assert result.count_estimate == count
    assert result.chosen.pose.z == pytest.approx(top_z, abs=0.002)


def test_detect_second_yellow_slot(config):
    """S5 노랑 1x2(품목 1x2_yellow_2): 같은 크기·색인 S6 품목과 코드가 달라도 201 이 아니다.

    [이력] 12-02 문강호 PREMIUM 9구멍 마일스톤 (S5 2x2_blue -> 1x2_yellow_2) 시험 추가.
           detected_item 은 C 가 보낸 기대 품목 코드 그대로 돌아온다.
    """
    slots = dict(config.slots)
    slots["S5"] = SlotSpecification("S5", (0.40, 0.075), 0.0, 0.0, "+x")
    slot_config = dataclasses.replace(config, slots=slots)
    yellow_bgr = color_for(config, "yellow")

    def build(scene):
        scene.add_block(0.40, 0.075, 0.0, (UNIT_M, 2 * UNIT_M), 0.0, yellow_bgr)

    for item in ("1x2_yellow_2", ""):  # 빈 기대 품목은 자리 품목(products.yaml S5)을 쓴다
        result = _detect(slot_config, build, slot="S5", item=item, camera_xyz=(0.40, 0.075, 0.30))
        assert result.code == codes.OK, result.detail
        assert result.matches and result.detected_item == "1x2_yellow_2"
        assert result.count_estimate == 1


def test_block_kind_of(vision_config):
    """품목 코드 → 블록 이름 '<크기>_<색>'. 없는 코드는 그대로 (12-02)."""
    assert vision_config.block_kind_of("1x2_yellow_2") == "1x2_yellow"
    assert vision_config.block_kind_of("1x2_yellow") == "1x2_yellow"
    assert vision_config.block_kind_of("2x2_blue") == "2x2_blue"
    assert vision_config.product_for_slot("S5").item_code == "1x2_yellow_2"
    assert "2x2_blue" not in vision_config.known_block_kinds()


def test_detect_slot_not_measured(vision_config):
    """cell.yaml 자리 값이 null 이면 206.

    [주의] 저장소 cell.yaml 의 S1 은 12-01 부터 값이 들어 있다. 그래서 S1 만 null 로 바꾼
           사본 설정으로 본다 (저장소 값이 바뀌어도 이 시험은 그대로 맞는다).
    """
    unmeasured = dataclasses.replace(vision_config.slots["S1"], center_xy_m=None, floor_z_m=None)
    config = dataclasses.replace(vision_config, slots={**vision_config.slots, "S1": unmeasured})
    scene = Scene((0.28, 0.52), (-0.12, 0.17))
    bundle = scene.render((0.40, 0.0, 0.30))
    labels = color_segmentation.label_image(bundle.color_bgr, config.colors)
    result = stock.detect_block(bundle, labels, config, "S1", "1x1_yellow")
    assert result.code == codes.NODE_TIMEOUT


# ---------------- estimate_stock (D08 5.3) ----------------
#: 자리 아홉 개를 두 줄로 (75 mm 간격). 실물 배치는 cell.yaml 실측 값을 따른다
ROW_X = [0.30, 0.375, 0.45, 0.525, 0.60]


@pytest.fixture(scope="module")
def shelf(vision_config):
    """보관 테이블 전체 장면 하나를 만들고 estimate_stock 결과를 돌려준다 (모듈에서 한 번).

    S1 노랑 1x1 3개(하나는 겹침), S2 보라 1x1 1개, S3 비어 있음, S4 빨강 2x2 2개 겹침,
    S5 노랑 1x2 1개(품목 1x2_yellow_2, 12-02), S6 노랑 1x2 2개(15 mm 간격 → 손가락이 못 들어감),
    S7 보라 1x2 2개 겹침, (12-02 전에는 S5 파랑 2x2 1개)
    S8 주황 자리에 노랑 1x2(틀림), S9 초록 2x2 1개, 그리고 자리 밖에 주황 1x2 하나.
    S1 ~ S3 에는 자리 가이드(높이 20 mm)를 세운다.
    """
    slots = dict(vision_config.slots)
    for index, slot_id in enumerate(["S1", "S2", "S3", "S4", "S5"]):
        slots[slot_id] = SlotSpecification(slot_id, (ROW_X[index], 0.0), 0.0, 0.0, "-y")
    for index, slot_id in enumerate(["S6", "S7", "S8", "S9"]):
        slots[slot_id] = SlotSpecification(slot_id, (ROW_X[index], 0.07), 0.0, 0.0, "+y")
    config = dataclasses.replace(vision_config, slots=slots)
    colors_bgr = {color_name: color_for(config, color_name) for color_name in config.colors}
    scene = Scene((0.22, 0.68), (-0.09, 0.16), resolution=0.0004)
    guide_bgr = (200, 205, 210)
    for slot_id in ["S1", "S2", "S3"]:
        x, yellow_bgr = slots[slot_id].center_xy_m
        scene.fill(x, yellow_bgr + 0.016, 0.0, 0.020, 0.005, 0.020, guide_bgr)
        scene.fill(x, yellow_bgr - 0.016, 0.0, 0.020, 0.005, 0.020, guide_bgr)

    def at(slot_id):
        return slots[slot_id].center_xy_m

    x, yellow_bgr = at("S1")
    scene.add_block(x - 0.015, yellow_bgr, 0.0, (UNIT_M, UNIT_M), 0.0, colors_bgr["yellow"])
    scene.add_block(x + 0.015, yellow_bgr, 0.0, (UNIT_M, UNIT_M), 0.0, colors_bgr["yellow"])
    scene.add_block(x + 0.015, yellow_bgr, 0.0, (UNIT_M, UNIT_M), UNIT_M, colors_bgr["yellow"])
    x, yellow_bgr = at("S2")
    scene.add_block(x, yellow_bgr, 0.1, (UNIT_M, UNIT_M), 0.0, colors_bgr["purple"])
    x, yellow_bgr = at("S4")
    scene.add_2x2(x, yellow_bgr, 0.0, 0.0, colors_bgr["red"])
    scene.add_2x2(x, yellow_bgr, 0.0, 0.050, colors_bgr["red"])
    #! [이력] 12-02 문강호 S5 파랑 2x2 -> 노랑 1x2
    #         (PREMIUM 9구멍 마일스톤, products.yaml S5 1x2_yellow_2)
    x, yellow_bgr = at("S5")
    # scene.add_2x2(x, yellow_bgr, 0.2, 0.0, colors_bgr["blue"])    # 12-02 전
    scene.add_block(x, yellow_bgr, 0.2, (UNIT_M, 2 * UNIT_M), 0.0, colors_bgr["yellow"])
    x, yellow_bgr = at("S6")
    scene.add_block(x - 0.020, yellow_bgr, 0.0, (UNIT_M, 2 * UNIT_M), 0.0, colors_bgr["yellow"])
    scene.add_block(x + 0.020, yellow_bgr, 0.0, (UNIT_M, 2 * UNIT_M), 0.0, colors_bgr["yellow"])
    x, yellow_bgr = at("S7")
    scene.add_block(x, yellow_bgr, 0.0, (UNIT_M, 2 * UNIT_M), 0.0, colors_bgr["purple"])
    scene.add_block(x, yellow_bgr, 0.0, (UNIT_M, 2 * UNIT_M), UNIT_M, colors_bgr["purple"])
    x, yellow_bgr = at("S8")
    scene.add_block(x, yellow_bgr, 0.0, (UNIT_M, 2 * UNIT_M), 0.0, colors_bgr["yellow"])
    x, yellow_bgr = at("S9")
    scene.add_2x2(x, yellow_bgr, 0.0, 0.0, colors_bgr["green"])
    scene.add_block(0.66, 0.13, 0.5, (UNIT_M, 2 * UNIT_M), 0.0, colors_bgr["orange"])  # 자리 밖
    bundle = scene.render((0.45, 0.035, 0.50))
    labels = color_segmentation.label_image(bundle.color_bgr, config.colors)
    return stock.estimate_stock(bundle, labels, config, [])


@pytest.mark.parametrize(
    "slot_id, level, count, matches, detected",
    [
        ("S1", codes.LEVEL_OK, 3, True, ""),
        ("S2", codes.LEVEL_OK, 1, True, ""),
        ("S3", codes.LEVEL_EMPTY, 0, True, ""),
        ("S4", codes.LEVEL_OK, 2, True, ""),
        ("S5", codes.LEVEL_OK, 1, True, ""),
        ("S6", codes.LEVEL_OK, 2, True, ""),
        ("S7", codes.LEVEL_OK, 2, True, ""),
        ("S8", codes.LEVEL_OK, 1, False, "1x2_yellow"),
        ("S9", codes.LEVEL_OK, 1, True, ""),
    ],
)
def test_shelf_slot(shelf, slot_id, level, count, matches, detected):
    """자리마다 개수·단계·품목 일치를 맞게 잰다 (가이드는 판정에서 빠진다)."""
    assert shelf.code == codes.OK
    row = {slot.slot_id: slot for slot in shelf.slots}[slot_id]
    assert (row.level, row.count, row.item_matches, row.detected_item) == (
        level,
        count,
        matches,
        detected,
    ), row.detail
    assert not row.tilted


def test_shelf_heights(shelf):
    """top_height 는 가장 높은 윗면 (m): S4 2x2 두 개 = 100 mm, S3 빈 자리 = 바닥 0."""
    rows = {slot.slot_id: slot for slot in shelf.slots}
    assert rows["S4"].top_height == pytest.approx(0.100, abs=0.002)
    assert rows["S7"].top_height == pytest.approx(0.050, abs=0.002)
    assert rows["S3"].top_height == pytest.approx(0.0, abs=0.002)


def test_shelf_stray(shelf):
    """자리 밖에 떨어진 블록 하나를 stray_blocks 로 알려 준다."""
    assert len(shelf.strays) == 1
    pose = shelf.strays[0]
    assert (pose.x, pose.y, pose.z) == pytest.approx((0.66, 0.13, 0.025), abs=0.003)


# ---------------- debug_image 그림 ----------------
def test_debug_stock_images(config):
    """자리 관찰·재고 결과 그림이 원본과 같은 크기로 나온다 (/vision/debug_image)."""
    yellow_bgr = color_for(config, "yellow")
    scene = Scene((0.28, 0.52), (-0.12, 0.17))
    scene.add_block(0.40, 0.0, 0.0, (UNIT_M, UNIT_M), 0.0, yellow_bgr)
    bundle = scene.render((0.40, 0.0, 0.30))
    labels = color_segmentation.label_image(bundle.color_bgr, config.colors)
    detection = stock.detect_block(bundle, labels, config, "S1", "1x1_yellow")
    estimate = stock.estimate_stock(bundle, labels, config, ["S1"])
    for image in (
        debug_view.draw_detect(bundle, config, "S1", detection),
        debug_view.draw_stock(bundle, config, estimate),
    ):
        assert image.shape == bundle.color_bgr.shape
