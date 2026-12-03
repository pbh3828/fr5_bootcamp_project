"""
==============================================================================
test_stock.py (kitting_vision)
색 분할(color_segmentation), 블록 판정(block_analyzer), 자리 관찰(detect_block),
재고(estimate_stock)를 합성 영상으로 확인한다.

[단계] 3단계 (→ /vision/detect_block, /vision/estimate_stock)
[사용] cd src/kitting_vision && python3 -m pytest -q test/test_stock.py
[근거] D08 4.1 ~ 4.4 (색, 윗면, 크기, 개수), D08 5.2 (판정 순서 101 → 301 → 101 → 201 → 102 → OK),
       D08 5.3 (재고, LEVEL_EMPTY·LEVEL_UNKNOWN, 자리 밖 블록), D02 7절 P1 ~ P4
[이력] 12-02 문강호 보관대 전체 세기(stock.count_whole_shelf) 시험 추가. 같은 장면을 예전 방식
       (자리 영역만)과 새 방식으로 각각 잰다. 자리 밖 블록은 보관대를 완전히 벗어난 곳으로 옮겼다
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
from kitting_vision.config import GuideRules, SlotSpecification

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


#: 시험 장면의 가이드 빼기 기준 (높이 25 mm, 여유 1 mm). vision.yaml 값과 상관없이 고정한다
SCENE_GUIDES = GuideRules(height_m=0.025, inner_margin_m=0.001)
#: 자리 밖 1x2 주황 블록 (x, y). 보관대 범위(y 0.13 까지)를 완전히 벗어난 곳 (12-02 옮김)
STRAY_XY = (0.45, 0.145)


def _shelf_slots(vision_config):
    """자리 아홉 개 (S1 ~ S5 는 y 0, S6 ~ S9 는 y 0.07)."""
    slots = dict(vision_config.slots)
    for index, slot_id in enumerate(["S1", "S2", "S3", "S4", "S5"]):
        slots[slot_id] = SlotSpecification(slot_id, (ROW_X[index], 0.0), 0.0, 0.0, "-y")
    for index, slot_id in enumerate(["S6", "S7", "S8", "S9"]):
        slots[slot_id] = SlotSpecification(slot_id, (ROW_X[index], 0.07), 0.0, 0.0, "+y")
    return slots


def _by_slot(config):
    """예전 방식(자리 영역 안 블록만 그 자리에 셈)으로 바꾼 설정."""
    return dataclasses.replace(
        config, stock=dataclasses.replace(config.stock, count_whole_shelf=False)
    )


@pytest.fixture(scope="module")
def shelf_scene(vision_config):
    """보관 테이블 전체 장면 하나 (모듈에서 한 번). (영상 묶음, 색 라벨, 설정) 을 돌려준다.

    S1 노랑 1x1 3개(하나는 겹침), S2 보라 1x1 1개, S3 비어 있음, S4 빨강 2x2 2개 겹침,
    S5 노랑 1x2 1개(품목 1x2_yellow_2, 12-02), S6 노랑 1x2 2개(15 mm 간격 → 손가락이 못 들어감),
    S7 보라 1x2 2개 겹침, (12-02 전에는 S5 파랑 2x2 1개)
    S8 주황 자리에 노랑 1x2(틀림), S9 초록 2x2 1개, 그리고 보관대 밖에 주황 1x2 하나.
    S1 ~ S3 에는 자리 가이드(높이 20 mm)를 세운다 (가이드 빼기 기준은 SCENE_GUIDES).
    """
    slots = _shelf_slots(vision_config)
    config = dataclasses.replace(vision_config, slots=slots, guides=SCENE_GUIDES)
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
    #! [이력] 12-02 문강호 자리 밖 블록을 (0.66, 0.13, yaw 0.5) 에서 STRAY_XY 로 옮김.
    #         예전 자리는 보관대 범위 모서리라 보관대 전체 세기에서 안·밖이 애매했다
    scene.add_block(*STRAY_XY, 0.0, (2 * UNIT_M, UNIT_M), 0.0, colors_bgr["orange"])  # 보관대 밖
    bundle = scene.render((0.45, 0.035, 0.50))
    labels = color_segmentation.label_image(bundle.color_bgr, config.colors)
    return bundle, labels, config


@pytest.fixture(scope="module")
def shelf(shelf_scene):
    """보관대 전체 세기(기본, 12-02)로 잰 결과."""
    return stock.estimate_stock(*shelf_scene, [])


@pytest.fixture(scope="module")
def shelf_by_slot(shelf_scene):
    """예전 방식(stock.count_whole_shelf: false)으로 잰 결과."""
    bundle, labels, config = shelf_scene
    return stock.estimate_stock(bundle, labels, _by_slot(config), [])


def _check_rows(result, slot_id, level, count, matches, detected):
    """한 자리의 (단계, 개수, 품목 일치, 다른 품목) 을 견준다. 기울어진 블록은 없어야 한다."""
    assert result.code == codes.OK
    row = {slot.slot_id: slot for slot in result.slots}[slot_id]
    assert (row.level, row.count, row.item_matches, row.detected_item) == (
        level,
        count,
        matches,
        detected,
    ), row.detail
    assert not row.tilted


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
def test_shelf_slot_by_slot(shelf_by_slot, slot_id, level, count, matches, detected):
    """예전 방식: 자리마다 개수·단계·품목 일치를 맞게 잰다 (가이드는 판정에서 빠진다).

    S8 자리의 노랑 1x2 는 '다른 품목'(item_matches false)으로 알린다 (C 가 S8 을 UNKNOWN 으로 둠).
    """
    _check_rows(shelf_by_slot, slot_id, level, count, matches, detected)


@pytest.mark.parametrize(
    "slot_id, level, count, matches, detected",
    [
        ("S1", codes.LEVEL_OK, 3, True, ""),
        ("S2", codes.LEVEL_OK, 1, True, ""),
        ("S3", codes.LEVEL_EMPTY, 0, True, ""),
        ("S4", codes.LEVEL_OK, 2, True, ""),
        ("S5", codes.LEVEL_OK, 1, True, ""),
        ("S6", codes.LEVEL_OK, 3, True, ""),
        ("S7", codes.LEVEL_OK, 2, True, ""),
        ("S8", codes.LEVEL_EMPTY, 0, True, ""),
        ("S9", codes.LEVEL_OK, 1, True, ""),
    ],
)
def test_shelf_slot(shelf, slot_id, level, count, matches, detected):
    """보관대 전체 세기: S8 자리의 노랑 1x2 는 같은 종류 자리 중 가까운 S6 에 센다 (12-02).

    S5(1x2_yellow_2)와 S6(1x2_yellow)은 같은 노랑 1x2 다. S8 블록 (0.45, 0.07) 은
    S6 (0.30, 0.07) 까지 0.15 m, S5 (0.60, 0.0) 까지 0.166 m 라 S6 에 센다.
    S8 은 비었다(EMPTY)고 알리고 '다른 품목'으로 보내지 않는다 (detail 에만 적음).
    """
    _check_rows(shelf, slot_id, level, count, matches, detected)
    if slot_id == "S8":
        row = {slot.slot_id: slot for slot in shelf.slots}["S8"]
        assert "다른 품목: 1x2_yellow" in row.detail


@pytest.mark.parametrize("mode", ["shelf", "shelf_by_slot"])
def test_shelf_heights(request, mode):
    """top_height 는 가장 높은 윗면 (m): S4 2x2 두 개 = 100 mm, S3 빈 자리 = 바닥 0."""
    rows = {slot.slot_id: slot for slot in request.getfixturevalue(mode).slots}
    assert rows["S4"].top_height == pytest.approx(0.100, abs=0.002)
    assert rows["S7"].top_height == pytest.approx(0.050, abs=0.002)
    assert rows["S3"].top_height == pytest.approx(0.0, abs=0.002)


@pytest.mark.parametrize("mode", ["shelf", "shelf_by_slot"])
def test_shelf_stray(request, mode):
    """보관대 밖에 떨어진 블록 하나를 stray_blocks 로 알려 준다 (두 방식 모두)."""
    strays = request.getfixturevalue(mode).strays
    assert len(strays) == 1
    pose = strays[0]
    assert (pose.x, pose.y, pose.z) == pytest.approx((*STRAY_XY, 0.025), abs=0.003)


# ---------------- 보관대 전체 세기 (12-02) ----------------
@pytest.fixture(scope="module")
def misplaced_scene(vision_config):
    """블록이 제 자리를 벗어난 장면 (가이드 없음, 실물 보관대처럼 guides 높이 0).

    - 노랑 1x1 (S1 품목) 이 S6 자리 영역 안에 있음      → S1 에 1개
    - 보라 1x1 (S2 품목) 이 자리 영역 밖, 보관대 여유 안 → S2 에 1개
      (가장자리 2.5 mm 가 S3 자리 영역에 걸친다 → S3 을 '윗면 못 찾음'으로 보지 않아야 함)
    - 주황 1x1 (S3 품목) 이 S9 자리 한가운데에 있음      → S3 에 1개
    - 빨강 1x1 (1x1 허용 색 아님) 이 S1 자리에 있음      → 세지 않고 자리 밖 블록으로 알림
    - 파랑 2x2 (자리가 없는 종류) 가 S4 자리에 있음      → 세지 않고 자리 밖 블록으로 알림
    - 주황 1x2 가 보관대 밖(STRAY_XY)에 있음             → 자리 밖 블록
    """
    slots = _shelf_slots(vision_config)
    config = dataclasses.replace(
        vision_config, slots=slots, guides=GuideRules(height_m=0.0, inner_margin_m=0.001)
    )
    colors_bgr = {color_name: color_for(config, color_name) for color_name in config.colors}
    scene = Scene((0.22, 0.68), (-0.09, 0.16), resolution=0.0004)
    one = (UNIT_M, UNIT_M)
    scene.add_block(0.30, 0.095, 0.0, one, 0.0, colors_bgr["yellow"])  # S6 영역 (y 0.03 ~ 0.11)
    scene.add_block(0.45, -0.05, 0.0, one, 0.0, colors_bgr["purple"])  # 보관대 여유 (y -0.06 ~)
    scene.add_block(0.525, 0.07, 0.0, one, 0.0, colors_bgr["orange"])  # S9 한가운데
    scene.add_block(0.30, 0.0, 0.0, one, 0.0, colors_bgr["red"])  # S1, 허용 색 아님
    scene.add_2x2(0.525, 0.0, 0.0, 0.0, colors_bgr["blue"])  # S4, 자리 없는 종류
    scene.add_block(*STRAY_XY, 0.0, (2 * UNIT_M, UNIT_M), 0.0, colors_bgr["orange"])  # 보관대 밖
    bundle = scene.render((0.45, 0.035, 0.50))
    labels = color_segmentation.label_image(bundle.color_bgr, config.colors)
    return bundle, labels, config


@pytest.fixture(scope="module")
def misplaced(misplaced_scene):
    """보관대 전체 세기로 잰 결과."""
    return stock.estimate_stock(*misplaced_scene, [])


@pytest.mark.parametrize(
    "slot_id, level, count",
    [
        ("S1", codes.LEVEL_OK, 1),  # S6 영역의 노랑 1x1
        ("S2", codes.LEVEL_OK, 1),  # 보관대 여유의 보라 1x1
        ("S3", codes.LEVEL_OK, 1),  # S9 한가운데의 주황 1x1
        ("S4", codes.LEVEL_EMPTY, 0),  # 파랑 2x2 는 세지 않음
        ("S6", codes.LEVEL_EMPTY, 0),
        ("S9", codes.LEVEL_EMPTY, 0),
    ],
)
def test_misplaced_counted_for_own_item(misplaced, slot_id, level, count):
    """허용 색 블록은 보관대 어디에 있든 그 품목 자리에 센다 (12-02 문강호 요청)."""
    _check_rows(misplaced, slot_id, level, count, True, "")


def test_misplaced_offset_reported(misplaced):
    """제 자리를 벗어난 만큼 offset_mm 으로 알린다 (C 가 경고. 시연 집기는 고정 좌표라서)."""
    rows = {slot.slot_id: slot for slot in misplaced.slots}
    # S3 (0.45, 0) 영역 끝 x 0.49 에서 S9 한가운데 주황 1x1 의 먼 모서리 x 0.5375 까지 47.5 mm
    assert rows["S3"].offset_mm == pytest.approx(47.5, abs=3.0)
    # S2 (0.375, 0) 영역 끝 x 0.415 에서 보라 1x1 의 먼 모서리 x 0.4625 까지 47.5 mm
    assert rows["S2"].offset_mm == pytest.approx(47.5, abs=3.0)


def test_misplaced_strays(misplaced):
    """허용 색이 아닌 블록·자리가 없는 종류·보관대 밖 블록을 자리 밖 블록으로 알린다."""
    expected = [(0.30, 0.0), (0.525, 0.0), STRAY_XY]  # 빨강 1x1, 파랑 2x2, 보관대 밖 주황 1x2
    assert len(misplaced.strays) == len(expected)
    for x, y in expected:
        assert any(math.hypot(pose.x - x, pose.y - y) < 0.005 for pose in misplaced.strays), (x, y)
    assert "1x1_red" in misplaced.detail and "2x2_blue" in misplaced.detail


def test_misplaced_by_slot(misplaced_scene):
    """같은 장면을 예전 방식으로 재면: 제 자리 밖 블록은 안 세고, 자리 안이면 색을 안 가린다."""
    bundle, labels, config = misplaced_scene
    result = stock.estimate_stock(bundle, labels, _by_slot(config), [])
    rows = {slot.slot_id: slot for slot in result.slots}
    assert rows["S3"].count == 0  # S9 에 있는 주황 1x1 을 세지 않음
    assert rows["S3"].level == codes.LEVEL_UNKNOWN  # 보라 1x1 가장자리만 걸침 → 윗면 못 찾음
    assert (rows["S9"].item_matches, rows["S9"].detected_item) == (False, "1x1_orange")
    # S6 영역의 노랑 1x1 은 세지 않고, S1 자리의 빨강 1x1(허용 색 아님)을 1개로 센다
    assert rows["S1"].count == 1 and "1x1_red" in rows["S1"].detail


def _shelf_only(vision_config, build):
    """build(scene, 색 BGR 사전) 로 만든 장면을 보관대 전체 세기(가이드 없음)로 잰다."""
    config = dataclasses.replace(
        vision_config,
        slots=_shelf_slots(vision_config),
        guides=GuideRules(height_m=0.0, inner_margin_m=0.001),
    )
    colors_bgr = {color_name: color_for(config, color_name) for color_name in config.colors}
    scene = Scene((0.22, 0.68), (-0.09, 0.16), resolution=0.0004)
    build(scene, colors_bgr)
    bundle = scene.render((0.45, 0.035, 0.50))
    labels = color_segmentation.label_image(bundle.color_bgr, config.colors)
    result = stock.estimate_stock(bundle, labels, config, [])
    return {slot.slot_id: slot for slot in result.slots}, result


def test_2x2_base_not_counted_apart(vision_config):
    """2x2 바탕(1층)은 따로 세지 않는다: 붙은 2x2 두 개 = 2, 1x1 자리로 간 2x2 = 1 (12-02).

    붙은 두 바탕은 100 × 50 한 덩어리로 보이지만 손잡이 블록 바로 아래라 빠진다.
    """

    def build(scene, colors_bgr):
        scene.add_2x2(0.50, 0.0, 0.0, 0.0, colors_bgr["red"])  # S4 (0.525, 0) 에 붙은 두 개
        scene.add_2x2(0.55, 0.0, 0.0, 0.0, colors_bgr["red"])
        scene.add_2x2(0.30, 0.07, 0.4, 0.0, colors_bgr["green"])  # S6 자리(1x2)로 간 초록 2x2

    rows, result = _shelf_only(vision_config, build)
    assert (rows["S4"].level, rows["S4"].count) == (codes.LEVEL_OK, 2), rows["S4"].detail
    assert (rows["S9"].level, rows["S9"].count) == (codes.LEVEL_OK, 1), rows["S9"].detail
    assert rows["S6"].count == 0 and not result.strays


def test_2x2_handle_only_counted(vision_config):
    """바탕 둘레 깊이가 비어 손잡이가 1x1 빨강으로 읽혀도 S4 2x2 빨강 1개로 센다 (12-02).

    1단 1x1 빨강(바닥 + 25 mm)은 그대로 허용 색이 아닌 블록이다 (test_misplaced_strays).
    """

    def build(scene, colors_bgr):
        scene.add_2x2(0.525, 0.0, 0.0, 0.0, colors_bgr["red"])
        # 바탕 둘레 4분의 3 을 깊이 없음으로 (비스듬히 볼 때 손잡이 그림자처럼)
        ring = scene.rectangle(0.525, 0.0, 0.0, 0.050, 0.050) & ~scene.rectangle(
            0.525, 0.0, 0.0, 0.026, 0.026
        )
        scene.z[ring & ~scene.rectangle(0.5375, 0.0, 0.0, 0.025, 0.050)] = np.nan

    rows, result = _shelf_only(vision_config, build)
    assert (rows["S4"].level, rows["S4"].count) == (codes.LEVEL_OK, 1), rows["S4"].detail
    assert not result.strays


def test_shelf_area_default_margin(shelf_scene):
    """보관대 범위 = 자리 영역(중심 ± roi_half_size) 을 감싼 사각형 + shelf_margin (기본 20 mm)."""
    _, _, config = shelf_scene
    area = stock.shelf_area(config)
    half = config.processing.roi_half_size_m
    margin = config.stock.shelf_margin_m
    assert area.center_xy == pytest.approx((0.45, 0.035))
    assert area.half_x == pytest.approx((0.60 - 0.30) / 2.0 + half + margin)
    assert area.half_y == pytest.approx(0.07 / 2.0 + half + margin)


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
