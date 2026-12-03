"""
==============================================================================
test_marker.py (kitting_vision)
marker.py 의 마커 찾기·자세 재기와 check_calibration(00 자가 점검)을 합성 영상으로 확인한다.
codes.py 의 상수가 메시지 상수와 같은지 맞춰 보는 함수도 여기서 시험한다.

[단계] 2단계 (기준 마커 → /vision/check_calibration)
[사용] cd src/kitting_vision && python3 -m pytest -q test/test_marker.py
[근거] D08 5.1 (보정 점검: 3 mm, 2°, 211), D08 6 (마커), D13 8.2 (기준 마커 위치)
[주의] 합성 카메라는 바로 내려다본다. 실물은 비스듬히 볼 수 있으므로 기준(3 mm)보다 훨씬
       작은 오차(1 mm 아래)만 기대한다.
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  yaw: z 축(위쪽) 둘레 회전각 (rad). 위에서 내려다볼 때 반시계 방향이 +
  BGR, RGB: 픽셀 색을 담는 순서. BGR 파랑·초록·빨강(OpenCV 기본), RGB 빨강·초록·파랑
  ID, _id: 식별 번호(identifier). 예: marker_id 마커 번호
  이름 끝 단위: _m 미터, _rad 라디안, _deg 도
  공유 yaml 키를 따른 짧은 이름: ref 기준(reference)
  pytest.approx: 작은 오차를 허용하는 같음 비교 (approximately). abs 는 허용 오차
  @pytest.mark.parametrize: 같은 시험을 주어진 값마다 한 번씩 돌린다
  @pytest.fixture: 시험 함수가 인자 이름으로 받아 쓰는 준비물을 만든다
  SimpleNamespace: 속성만 담는 빈 객체. 시험에서 메시지 종류를 흉내 낼 때 쓴다
  dataclasses.replace: 바꿀 수 없는(frozen) dataclass 를 몇 필드만 바꾼 새 객체로 복사한다
==============================================================================
"""

import dataclasses
import math
from types import SimpleNamespace

import pytest
from synth_scene import Scene

from kitting_vision import codes, debug_view, marker
from kitting_vision.config import ReferenceMarker

#: 시험용 기준 마커 자리 (base, m). 실물 값은 B 가 cell.yaml ref_marker.xyz_m 에 적는다
REFERENCE_MARKER_XYZ = (0.45, 0.02, 0.0)


def _scene_with_ref(config, yaw_deg: float = 10.0, marker_id: int | None = None):
    """기준 마커(40 mm) 하나를 REFERENCE_MARKER_XYZ 에 둔 장면을 바로 위 0.30 m 에서 찍는다."""
    scene = Scene((0.33, 0.57), (-0.10, 0.14))
    chosen_marker_id = config.calibration.ref_marker_id if marker_id is None else marker_id
    scene.add_marker(
        REFERENCE_MARKER_XYZ[0],
        REFERENCE_MARKER_XYZ[1],
        math.radians(yaw_deg),
        config.markers.ref_marker_size_m,
        chosen_marker_id,
        0.0,
    )
    return scene.render((0.46, 0.03, 0.30))


@pytest.fixture(scope="module")
def calibration_config(vision_config):
    """기준 마커 위치를 채운 설정 (cell.yaml 실측 전이라 시험 값을 넣는다).

    [이력] 12-02 문강호 저장소 vision.yaml 이 점검을 껐어도(check_enabled: false) 판정 시험은
           켠 상태로 한다
    """
    return dataclasses.replace(
        vision_config,
        ref_marker=ReferenceMarker(vision_config.calibration.ref_marker_id, REFERENCE_MARKER_XYZ),
        calibration=dataclasses.replace(vision_config.calibration, check_enabled=True),
    )


# ---------------- 마커 찾기 ----------------
@pytest.mark.parametrize("refine", ["NONE", "SUBPIX", "CONTOUR"])
def test_detect_marker_each_refine(calibration_config, refine):
    """corner_refine 값마다 마커를 찾는다 (OpenCV 4.5 / 4.7 이상 모두, marker.detect_markers)."""
    bundle = _scene_with_ref(calibration_config)
    detections = marker.detect_markers(
        bundle.color_bgr, calibration_config.markers.dictionary, refine
    )
    assert [detection.marker_id for detection in detections] == [
        calibration_config.calibration.ref_marker_id
    ]


def test_marker_pose(calibration_config):
    """마커 중심·방향·법선을 잰다. 깊이 평면 맞춤(depth_plane)이 쓰인다."""
    bundle = _scene_with_ref(calibration_config, yaw_deg=10.0)
    sizes = {
        calibration_config.calibration.ref_marker_id: calibration_config.markers.ref_marker_size_m
    }
    found = marker.measure_markers(bundle, sizes, calibration_config.markers.dictionary)
    pose = found[calibration_config.calibration.ref_marker_id]
    assert pose.method == "depth_plane"
    assert pose.center == pytest.approx(REFERENCE_MARKER_XYZ, abs=0.001)
    assert math.degrees(pose.yaw) == pytest.approx(10.0, abs=1.0)
    assert pose.normal[2] == pytest.approx(1.0, abs=1e-3)


# ---------------- check_calibration (D08 5.1) ----------------
def test_calibration_ok(calibration_config):
    """제자리 마커: OK, 오차는 기준보다 훨씬 작다."""
    result = marker.check_calibration(_scene_with_ref(calibration_config), calibration_config)
    assert result.code == codes.OK, result.detail
    assert result.position_error_m < 0.001
    assert result.angle_error_rad < math.radians(0.5)


def test_calibration_moved(calibration_config):
    """cell.yaml 값과 5 mm 다르면 211 CALIBRATION_ERROR (기준 3 mm)."""
    moved = dataclasses.replace(
        calibration_config,
        ref_marker=ReferenceMarker(calibration_config.ref_marker.marker_id, (0.455, 0.02, 0.0)),
    )
    result = marker.check_calibration(_scene_with_ref(calibration_config), moved)
    assert result.code == codes.CALIBRATION_ERROR
    assert result.position_error_m == pytest.approx(0.005, abs=0.001)


def test_calibration_marker_missing(calibration_config):
    """기준 마커가 안 보이면(다른 번호만 보임) 211."""
    result = marker.check_calibration(
        _scene_with_ref(calibration_config, marker_id=7), calibration_config
    )
    assert result.code == codes.CALIBRATION_ERROR
    assert "찾지 못함" in result.detail


def test_calibration_not_measured(vision_config):
    """cell.yaml ref_marker.xyz_m 이 null 이면 206 (비교할 기준이 없다).

    [!] 저장소 cell.yaml 에는 12-01 부터 실측 값이 있으므로 시험 안에서 null 로 바꾼다.
    """
    unmeasured = dataclasses.replace(
        vision_config,
        ref_marker=dataclasses.replace(vision_config.ref_marker, xyz_m=None),
        calibration=dataclasses.replace(vision_config.calibration, check_enabled=True),  # 12-02
    )
    result = marker.check_calibration(_scene_with_ref(unmeasured), unmeasured)
    assert result.code == codes.NODE_TIMEOUT


def test_calibration_disabled_skips_marker(calibration_config):
    """점검을 끄면(check_enabled: false) 마커가 안 보이거나 기준 위치가 null 이어도 OK (12-02)."""
    disabled = dataclasses.replace(
        calibration_config,
        ref_marker=dataclasses.replace(calibration_config.ref_marker, xyz_m=None),
        calibration=dataclasses.replace(calibration_config.calibration, check_enabled=False),
    )
    result = marker.check_calibration(_scene_with_ref(disabled, marker_id=7), disabled)
    assert result.code == codes.OK
    assert "건너뜀" in result.detail
    assert result.position_error_m == 0.0 and result.angle_error_rad == 0.0


# ---------------- codes.py ↔ 메시지 상수 ----------------
def _fake_msg_types(**override):
    """kitting_interfaces 메시지 대신 같은 이름의 상수를 가진 가짜 객체 (ROS 없이 시험)."""
    result_codes = {name: getattr(codes, name) for name in dir(codes) if name.isupper()}
    result_codes.update(override)
    fake_msg_type = SimpleNamespace(**result_codes)
    return {
        "ResultCode": fake_msg_type,
        "SlotStock": fake_msg_type,
        "HoleInspection": fake_msg_type,
    }


def test_codes_match():
    """값이 모두 같으면 빈 목록."""
    assert codes.check_against_interfaces(_fake_msg_types()) == []


def test_codes_mismatch_reported():
    """다른 값이 있으면 이름과 두 값을 알려 준다 (노드가 시작하지 않는다)."""
    wrong = codes.check_against_interfaces(_fake_msg_types(CALIBRATION_ERROR=210))
    assert len(wrong) == 1 and "CALIBRATION_ERROR" in wrong[0] and "210" in wrong[0]


# ---------------- debug_image 그림 ----------------
def test_debug_calibration_image(calibration_config):
    """보정 결과 그림이 원본과 같은 크기의 BGR 영상으로 나온다 (/vision/debug_image)."""
    bundle = _scene_with_ref(calibration_config)
    image = debug_view.draw_calibration(
        bundle, marker.check_calibration(bundle, calibration_config)
    )
    assert image.shape == bundle.color_bgr.shape
    assert (image != bundle.color_bgr).any()
