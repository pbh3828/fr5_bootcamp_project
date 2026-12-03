"""
==============================================================================
test_locate_box.py (kitting_vision)
상자 안 마커(15 mm, id 10 BASIC, 11 PREMIUM)로 상자를 찾는 locate_box 를 합성 영상으로 확인한다.

[단계] 4단계 (상자 마커, 2x2 구멍 → /vision/locate_box)
[사용] cd src/kitting_vision && python3 -m pytest -q test/test_locate_box.py
[근거] D08 5.4, D07 6.1 LocateBox.srv (두 번 부름: BOX_STAGE_VIEW, BOX_VIEW), D02 7절 K1, K2, T6
[주의] 상자 모양은 boxes.yaml 값(구멍 xy, 받침판 25 mm, 가이드 벽 11 mm)으로 그린다
       (synth_scene.add_kit_box). 대기 자리·지그 위치는 cell.yaml 실측 전이라 시험 값을 넣는다.
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  x, y, z: 3차원 좌표 성분 (m). 어느 좌표계인지는 변수 이름이나 주석에 적었다
  yaw: z 축(위쪽) 둘레 회전각 (rad). 위에서 내려다볼 때 반시계 방향이 +
  BGR, RGB: 픽셀 색을 담는 순서. BGR 파랑·초록·빨강(OpenCV 기본), RGB 빨강·초록·파랑
  이름 끝 단위: _m 미터
  공유 yaml 키를 따른 짧은 이름: n 개수(number)
  _: 받기만 하고 쓰지 않는 값 자리 (Python 관례)
  pytest.approx: 작은 오차를 허용하는 같음 비교 (approximately). abs 는 허용 오차
  @pytest.mark.parametrize: 같은 시험을 주어진 값마다 한 번씩 돌린다
  @pytest.fixture: 시험 함수가 인자 이름으로 받아 쓰는 준비물을 만든다
  dataclasses.replace: 바꿀 수 없는(frozen) dataclass 를 몇 필드만 바꾼 새 객체로 복사한다
==============================================================================
"""

import dataclasses
import math

import pytest
from synth_scene import Scene, add_kit_box

from kitting_vision import codes, debug_view, marker
from kitting_vision.config import BoxPlace

#: 상자 바닥 높이 (base z, m). 받침판 윗면(마커 면)이 z = 0 이 되게 25 mm 아래
FLOOR_Z = -0.029
#: 시험용 상자 대기 자리 (두 상자, y 로 나란히) 와 지그
STAGE = {"BASIC": (0.40, -0.085, 0.0), "PREMIUM": (0.40, 0.085, 0.0)}
JIG = (0.40, 0.0, 0.0)


def _stage_scene(config, boxes=("BASIC", "PREMIUM"), blocked=()):
    """상자 대기 자리 장면 (BOX_STAGE_VIEW, 위 0.42 m)."""
    scene = Scene((0.25, 0.55), (-0.17, 0.17), floor_z=FLOOR_Z)
    yaw = {"BASIC": math.radians(2), "PREMIUM": math.radians(-1)}
    for name in boxes:
        add_kit_box(
            scene,
            config,
            name,
            STAGE[name],
            yaw[name],
            blocked_2x2=blocked if name == "BASIC" else (),
        )
    return scene.render((0.40, 0.0, 0.42))


def _jig_scene(config, box_type="PREMIUM", contents=None, marker_turn=None):
    """지그 장면 (BOX_VIEW, 위 0.36 m). marker_turn: add_kit_box 와 같음 (None = 설정대로)."""
    scene = Scene((0.22, 0.58), (-0.14, 0.14), floor_z=FLOOR_Z)
    add_kit_box(
        scene, config, box_type, JIG, math.radians(1.5), contents or {}, marker_turn=marker_turn
    )
    return scene.render((0.40, 0.0, 0.36))


@pytest.fixture(scope="module")
def config_with_places(vision_config):
    """대기 자리와 지그 위치를 채운 설정 (카메라가 어느 쪽에 가까운지로 보는 곳을 가린다)."""
    far_jig = BoxPlace((0.40, 0.40, 0.0), 0.0)
    stage = {box_type: BoxPlace(xyz, 0.0) for box_type, xyz in STAGE.items()}
    return dataclasses.replace(vision_config, box_stage=stage, box_jig=far_jig)


@pytest.fixture(scope="module")
def config_with_jig(vision_config):
    """지그 위치만 채운 설정 (지그 근처 마커 → 지그로 봄)."""
    return dataclasses.replace(vision_config, box_jig=BoxPlace(JIG, 0.0))


@pytest.fixture(scope="module")
def stage_bundle(vision_config):
    return _stage_scene(vision_config)


# ---------------- 상자 대기 자리 (BOX_STAGE_VIEW) ----------------
@pytest.mark.parametrize("box_type, n_2x2", [("BASIC", 1), ("PREMIUM", 2)])
def test_stage_finds_ordered_box(vision_config, stage_bundle, box_type, n_2x2):
    """두 상자 중 주문한 종류를 찾고, 2x2 구멍 수로 확인한다. holes 는 비운다."""
    result = marker.locate_box(stage_bundle, vision_config, box_type)
    assert result.code == codes.OK, result.detail
    assert result.view == "stage"
    assert result.box_type == box_type and result.n_2x2 == n_2x2
    assert result.holes == []
    x, y, _ = STAGE[box_type]
    assert (result.box_pose.x, result.box_pose.y) == pytest.approx((x, y), abs=0.002)


def test_stage_k1_marker_missing(config_with_places):
    """K1: 대기 자리에 주문한 종류의 마커가 없으면 204, box_type 은 빈 문자열."""
    bundle = _stage_scene(config_with_places, boxes=("BASIC",))
    result = marker.locate_box(bundle, config_with_places, "PREMIUM")
    assert result.view == "stage"  # 카메라가 대기 자리에 더 가까움
    assert result.code == codes.BOX_PROBLEM and result.box_type == ""
    assert "K1" in result.detail


def test_stage_k2_pocket_count(vision_config):
    """K2: BASIC 마커인데 2x2 구멍이 막혀 0개 → 204 (마커와 구멍 수가 다름)."""
    bundle = _stage_scene(vision_config, blocked=(0,))
    result = marker.locate_box(bundle, vision_config, "BASIC")
    assert result.code == codes.BOX_PROBLEM
    assert result.n_2x2 == 0 and "K2" in result.detail


# ---------------- 지그 (BOX_VIEW) ----------------
def test_jig_holes_and_occupancy(config_with_jig):
    """지그 상자의 구멍 9개 위치·방향과, 이미 찬 구멍(3)을 알려 준다 (T6 판단은 C)."""
    bundle = _jig_scene(config_with_jig, contents={3: ("1x2_purple", "ok")})
    result = marker.locate_box(bundle, config_with_jig, "PREMIUM")
    assert result.code == codes.OK, result.detail
    assert result.view == "jig"
    assert [hole.hole_index for hole in result.holes] == list(range(9))
    assert [hole.hole_index for hole in result.holes if hole.occupied] == [3]
    # 구멍 높이는 가이드 벽 윗면 = 받침판 + 11 mm
    structure = config_with_jig.box_structure
    assert all(
        hole.pose.z == pytest.approx(structure.guide_wall_m, abs=0.002) for hole in result.holes
    )
    # 구멍 7 (상자 x +76 mm, y 0) 은 상자 yaw 1.5도로 돈 자리에 있다
    hole_7 = result.holes[7]
    cos_yaw, sin_yaw = math.cos(math.radians(1.5)), math.sin(math.radians(1.5))
    assert (hole_7.pose.x, hole_7.pose.y) == pytest.approx(
        (0.40 + 0.076 * cos_yaw, 0.076 * sin_yaw), abs=0.003
    )


def test_jig_wrong_box(config_with_jig):
    """지그에 BASIC 이 있는데 PREMIUM 을 주문: 204, box_type 에 실제 종류 (K1 과 같은 정지)."""
    bundle = _jig_scene(config_with_jig, box_type="BASIC")
    result = marker.locate_box(bundle, config_with_jig, "PREMIUM")
    assert result.code == codes.BOX_PROBLEM
    assert result.box_type == "BASIC"


def test_unknown_box_type(vision_config, stage_bundle):
    """boxes.yaml 에 없는 종류면 204."""
    result = marker.locate_box(stage_bundle, vision_config, "DELUXE")
    assert result.code == codes.BOX_PROBLEM


# ---------------- debug_image 그림 ----------------
def test_debug_locate_image(vision_config, stage_bundle):
    """상자 찾기 결과 그림 (/vision/debug_image)."""
    result = marker.locate_box(stage_bundle, vision_config, "BASIC")
    image = debug_view.draw_locate(stage_bundle, vision_config, result)
    assert image.shape == stage_bundle.color_bgr.shape


# ---------------- 마커를 붙인 방향 (vision.yaml markers.box_marker_yaw_deg, 12-01) ----------------
def _with_marker_turn(config, turn_deg: float):
    """PREMIUM(11)·BASIC(10) 마커 방향을 turn_deg 로 둔 설정."""
    markers = dataclasses.replace(
        config.markers, box_marker_yaw_rad={10: math.radians(turn_deg), 11: math.radians(turn_deg)}
    )
    return dataclasses.replace(config, markers=markers)


@pytest.mark.parametrize("turn_deg", [0.0, 180.0])
def test_jig_marker_turn_follows_setting(config_with_jig, turn_deg):
    """마커를 거꾸로(180°) 붙인 상자도 설정에 180 을 적으면 구멍이 제자리에 나온다."""
    config = _with_marker_turn(config_with_jig, turn_deg)
    bundle = _jig_scene(config, contents={3: ("1x2_purple", "ok")})
    result = marker.locate_box(bundle, config, "PREMIUM")
    assert result.code == codes.OK, result.detail
    # 상자 yaw 는 마커와 상관없이 1.5° (구멍 7 은 상자 +x 76 mm, 1x1 쪽)
    # 15 mm 마커 yaw 는 합성 영상에서도 1 ~ 2° 흔들린다 (vision.yaml corner_refine 주석)
    assert math.degrees(result.box_pose.yaw) == pytest.approx(1.5, abs=2.5)
    hole_7 = result.holes[7]
    cos_yaw, sin_yaw = math.cos(math.radians(1.5)), math.sin(math.radians(1.5))
    assert (hole_7.pose.x, hole_7.pose.y) == pytest.approx(
        (0.40 + 0.076 * cos_yaw, 0.076 * sin_yaw), abs=0.003
    )
    assert [hole.hole_index for hole in result.holes if hole.occupied] == [3]
    assert "[!]" not in result.detail


def test_jig_marker_turn_wrong_setting_hinted(config_with_jig):
    """설정은 0 인데 실제로는 거꾸로 붙인 상자: 구멍이 뒤집히고, detail 에 방향 알림이 붙는다."""
    config = _with_marker_turn(config_with_jig, 0.0)
    bundle = _jig_scene(config, marker_turn=math.pi)
    result = marker.locate_box(bundle, config, "PREMIUM")
    assert result.code == codes.OK, result.detail
    assert abs(math.degrees(result.box_pose.yaw)) == pytest.approx(178.5, abs=2.5)
    assert "box_marker_yaw_deg" in result.detail


def test_stage_marker_turn_wrong_setting_hinted(config_with_places):
    """상자 대기 자리 K2 에서도 마커 방향이 반대로 보이면 알린다."""
    config = _with_marker_turn(config_with_places, 0.0)
    scene = Scene((0.25, 0.55), (-0.17, 0.17), floor_z=FLOOR_Z)
    add_kit_box(scene, config, "PREMIUM", STAGE["PREMIUM"], math.radians(-1), marker_turn=math.pi)
    add_kit_box(scene, config, "BASIC", STAGE["BASIC"], math.radians(2))
    bundle = scene.render((0.40, 0.0, 0.42))
    result = marker.locate_box(bundle, config, "PREMIUM")
    assert result.view == "stage"
    assert result.code == codes.BOX_PROBLEM
    assert "K2" in result.detail and "box_marker_yaw_deg" in result.detail
