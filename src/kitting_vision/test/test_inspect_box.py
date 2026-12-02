"""
==============================================================================
test_inspect_box.py (kitting_vision)
상자 구멍 검사 inspect_box 의 구멍별 판정(verdict)과 상자 위 블록, 상자 움직임을 합성 영상으로
확인한다.

[단계] 5단계 (→ /vision/inspect_box)
[사용] cd src/kitting_vision && python3 -m pytest -q test/test_inspect_box.py
[근거] D08 5.5 (판정 순서 EMPTY → WRONG_SIZE → NOT_SEATED → WRONG_COLOR → OK),
       D07 6.1 InspectBox.srv (A 는 verdict 만, 코드 107·108·109·203 은 C), D02 7절 Q1 ~ Q6
[주의] 기준 자세(BoxReference)는 node.py 가 지그 LocateBox 결과로 기억하는 것과 같다.
       여기서는 locate_box 를 먼저 불러 만든다 (InspectBox.srv [순서]와 같은 순서).
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  x, y, z: 3차원 좌표 성분 (m). 어느 좌표계인지는 변수 이름이나 주석에 적었다
  yaw: z 축(위쪽) 둘레 회전각 (rad). 위에서 내려다볼 때 반시계 방향이 +
  BGR, RGB: 픽셀 색을 담는 순서. BGR 파랑·초록·빨강(OpenCV 기본), RGB 빨강·초록·파랑
  _: 받기만 하고 쓰지 않는 값 자리 (Python 관례)
  pytest.approx: 작은 오차를 허용하는 같음 비교 (approximately). abs 는 허용 오차
  @pytest.fixture: 시험 함수가 인자 이름으로 받아 쓰는 준비물을 만든다
  dataclasses.replace: 바꿀 수 없는(frozen) dataclass 를 몇 필드만 바꾼 새 객체로 복사한다
==============================================================================
"""

import dataclasses
import math

import pytest
from synth_scene import Scene, add_kit_box, color_for

from kitting_vision import codes, color_segmentation, debug_view, inspector, marker
from kitting_vision.config import BoxPlace

FLOOR_Z = -0.029
JIG = (0.40, 0.0, 0.0)
YAW = math.radians(1.5)
#: PREMIUM 주문 하나 (구멍 0 ~ 8). 2x2 는 0·1, 1x2 는 2 ~ 5, 1x1 은 6 ~ 8
#! [이력] 12-02 문강호 PREMIUM 9구멍 마일스톤: 2x2_blue 를 products.yaml 에서 뺐다.
#         구멍 1 은 2x2_green, 구멍 5 는 S5 의 1x2_yellow_2 (같은 노랑 1x2 를 색으로 보는지)
ORDER = {
    0: "2x2_red",
    # 1: "2x2_blue",    # 12-02 전
    1: "2x2_green",
    2: "1x2_yellow",
    3: "1x2_purple",
    4: "1x2_orange",
    # 5: "1x2_yellow",    # 12-02 전
    5: "1x2_yellow_2",
    6: "1x1_yellow",
    7: "1x1_purple",
    8: "1x1_orange",
}
EXPECTED = sorted(ORDER.items())


@pytest.fixture(scope="module")
def config(vision_config):
    return dataclasses.replace(vision_config, box_jig=BoxPlace(JIG, 0.0))


def _render(config, contents, shift=0.0, extra=()):
    """지그 위 PREMIUM 상자를 찍는다.

    [인자] extra: [(상자 x, 상자 y, 밑면 z), ...] 자리에 1x1 노랑을 더 둔다 (상자 좌표, m)
    """
    scene = Scene((0.22, 0.58), (-0.14, 0.14), floor_z=FLOOR_Z)
    origin = (JIG[0] + shift, JIG[1], JIG[2])
    add_kit_box(scene, config, "PREMIUM", origin, YAW, contents)
    cos_yaw, sin_yaw = math.cos(YAW), math.sin(YAW)
    for block_x, block_y, bottom_z in extra:
        x = origin[0] + cos_yaw * block_x - sin_yaw * block_y
        y = origin[1] + sin_yaw * block_x + cos_yaw * block_y
        scene.add_block(x, y, YAW, (0.025, 0.025), bottom_z, color_for(config, "yellow"))
    return scene.render((0.40, 0.0, 0.36))


@pytest.fixture(scope="module")
def reference(config):
    """빈 상자를 지그에서 LocateBox 로 재서 기억한 기준 자세."""
    result = marker.locate_box(_render(config, {}), config, "PREMIUM")
    assert result.code == codes.OK, result.detail
    return inspector.BoxReference("PREMIUM", result.box_pose)


def _inspect(config, reference, contents, skipped=(), **render_options):
    bundle = _render(config, contents, **render_options)
    labels = color_segmentation.label_image(bundle.color_bgr, config.colors)
    return inspector.inspect_box(bundle, labels, config, EXPECTED, set(skipped), reference)


def _verdicts(result):
    return {hole.hole_index: hole.verdict for hole in result.holes}


# ---------------- 판정 ----------------
def test_all_ok(config, reference):
    """주문대로 모두 끼웠으면 9개 모두 VERDICT_OK, 상자 위 블록 없음."""
    full = {hole_index: (item_code, "ok") for hole_index, item_code in ORDER.items()}
    result = _inspect(config, reference, full)
    assert result.code == codes.OK, result.detail
    assert set(_verdicts(result).values()) == {codes.VERDICT_OK}
    assert result.extras == []
    # 1x1 윗면 높이 = 받침판 + 25 mm (seated_top_by_size_mm)
    assert result.holes[6].top_height == pytest.approx(0.025, abs=0.002)


def test_each_verdict(config, reference):
    """구멍마다 다른 문제를 하나씩 넣어 verdict 가 맞는지 본다.

    1: 2x2 구멍 바닥에 1x2 (25 mm 낮음)       → WRONG_SIZE
    2: 8 mm 덜 끼움                          → NOT_SEATED
    4: 비어 있음                             → EMPTY
    5: 1x2 구멍에 1x1 (한쪽 끝)              → WRONG_SIZE
    7: 1x1_purple 자리에 1x1_yellow          → WRONG_COLOR
    """
    bad = {hole_index: (item_code, "ok") for hole_index, item_code in ORDER.items()}
    bad.pop(4)
    bad[1] = ("1x2_orange", "bottom")
    bad[2] = ("1x2_yellow", "high")
    bad[5] = ("1x1_yellow", "small")
    bad[7] = ("1x1_yellow", "ok")
    result = _inspect(config, reference, bad)
    assert result.code == codes.OK, result.detail
    verdicts = _verdicts(result)
    assert verdicts == {
        0: codes.VERDICT_OK,
        1: codes.VERDICT_WRONG_SIZE,
        2: codes.VERDICT_NOT_SEATED,
        3: codes.VERDICT_OK,
        4: codes.VERDICT_EMPTY,
        5: codes.VERDICT_WRONG_SIZE,
        6: codes.VERDICT_OK,
        7: codes.VERDICT_WRONG_COLOR,
        8: codes.VERDICT_OK,
    }, result.detail
    assert {hole.hole_index: hole.detected_item for hole in result.holes}[7] == "1x1_yellow"


def test_skipped_hole(config, reference):
    """skipped_holes 에 넣은 구멍은 보지 않고 VERDICT_SKIPPED (비어 있어도)."""
    contents = {
        hole_index: (item_code, "ok") for hole_index, item_code in ORDER.items() if hole_index != 8
    }
    result = _inspect(config, reference, contents, skipped=(8,))
    assert _verdicts(result)[8] == codes.VERDICT_SKIPPED


# ---------------- 상자 위 블록 (Q5) ----------------
def test_extra_blocks(config, reference):
    """구멍 밖 판 위의 블록과, 끼운 블록 위에 얹힌 블록을 extra 로 알려 준다."""
    full = {hole_index: (item_code, "ok") for hole_index, item_code in ORDER.items()}
    # 상자 (0, +50 mm): 구멍 사이 판 위. 구멍 7(76, 0) 위: 끼운 1x1 위에 얹힘
    extra = [(0.0, 0.050, 0.0), (0.076, 0.0, 0.025)]
    result = _inspect(config, reference, full, extra=extra)
    assert result.code == codes.OK, result.detail
    assert len(result.extras) == 2
    tops = sorted(round(pose.z, 3) for pose, _ in result.extras)
    assert tops == pytest.approx([0.025, 0.050], abs=0.002)


# ---------------- 상자 문제 (Q6) ----------------
def test_box_moved(config, reference):
    """LocateBox 때보다 5 mm 움직였으면 204 (기준 3 mm)."""
    full = {hole_index: (item_code, "ok") for hole_index, item_code in ORDER.items()}
    result = _inspect(config, reference, full, shift=0.005)
    assert result.code == codes.BOX_PROBLEM
    assert "움직임" in result.detail


def test_marker_hidden(config, reference):
    """상자 마커가 가려지면 204 (마커 위에 블록)."""
    full = {hole_index: (item_code, "ok") for hole_index, item_code in ORDER.items()}
    result = _inspect(config, reference, full, extra=[(0.0, 0.0, 0.0)])
    assert result.code == codes.BOX_PROBLEM


# ---------------- debug_image 그림 ----------------
def test_debug_inspect_image(config, reference):
    """검사 결과 그림 (/vision/debug_image). 구멍 4 는 비어 EMPTY 로 그린다."""
    contents = {
        hole_index: (item_code, "ok") for hole_index, item_code in ORDER.items() if hole_index != 4
    }
    bundle = _render(config, contents)
    labels = color_segmentation.label_image(bundle.color_bgr, config.colors)
    result = inspector.inspect_box(bundle, labels, config, EXPECTED, set(), reference)
    image = debug_view.draw_inspect(bundle, config, result)
    assert image.shape == bundle.color_bgr.shape
