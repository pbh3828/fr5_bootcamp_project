"""
==============================================================================
test_marker.py
마커 자세 계산(marker.py)의 단위 시험이다: 깊이 보정, 보정 오차(VT-4), 구멍 자세(VT-5).

numpy 만 쓰는 계산은 ROS 와 OpenCV 없이 돌아간다. ArUco 검출과 solvePnP 시험은
OpenCV 가 있을 때만 돌고, 없으면 건너뛴다(skip).

[사용] cd src/kitting_vision && python3 -m pytest test/test_marker.py -q
[근거] D08 5.1 (CheckCalibration), 5.4 (구멍 위치), 6절 (마커), 9절 VT-4·VT-5, NFR-01
[주의] 실물 VT-4(다른 자세 5곳에서 3 mm 이내)와 VT-5(자로 잰 값과 ±1.5 mm)는 로봇과
       카메라가 있어야 한다.  TODO(A): [실측 필요] M1·M3에 실물로 확인해 QA Sheet 에 기록
==============================================================================
"""

import math

import numpy as np
import pytest

from kitting_vision import geometry, marker
from kitting_vision.config import RefMarker
from kitting_vision.geometry import Intrinsics

INTR = Intrinsics(600.0, 600.0, 320.0, 240.0, 640, 480)


# ---------------- 깊이로 거리 보정 (D08 6절) ----------------
def test_refine_with_depth_moves_along_ray():
    """PnP가 거리를 3 cm 멀게 풀어도, 마커 면의 깊이로 시선 위에서 거리만 바로잡는다."""
    true_center = np.array([0.02, -0.01, 0.30])
    pnp = geometry.make_transform(np.eye(3), true_center * 1.1)  # 같은 시선, 10% 먼 거리
    xs, ys = np.meshgrid(np.linspace(-0.02, 0.02, 15), np.linspace(-0.02, 0.02, 15))
    plane_points = np.stack([xs.ravel() + 0.02, ys.ravel() - 0.01, np.full(xs.size, 0.30)], axis=1)
    refined = marker.refine_with_depth(pnp, plane_points)
    assert refined[:3, 3] == pytest.approx(true_center, abs=1e-6)
    assert np.allclose(refined[:3, :3], pnp[:3, :3])  # 방향은 PnP 값 그대로


def test_refine_with_depth_needs_points():
    """마커 안쪽 깊이가 비어 있으면 PnP 결과를 그대로 쓴다."""
    pnp = geometry.make_transform(np.eye(3), np.array([0.0, 0.0, 0.3]))
    assert marker.refine_with_depth(pnp, np.full((50, 3), np.nan)) is pnp
    assert marker.refine_with_depth(pnp, np.zeros((0, 3))) is pnp


def test_polygon_mask_inside_marker():
    """마커 모서리 4개 안쪽 픽셀만 True 다. 모서리가 도는 방향과 상관없다."""
    corners = np.array([[10, 10], [30, 10], [30, 30], [10, 30]], dtype=float)
    mask = marker.polygon_mask((40, 40), corners)
    assert mask[20, 20] and mask[10, 10] and not mask[5, 20] and not mask[20, 35]
    assert mask.sum() == 21 * 21
    assert (marker.polygon_mask((40, 40), corners[::-1]) == mask).all()
    assert not marker.polygon_mask((40, 40), corners + 100).any()  # 화면 밖


# ---------------- VT-4 보정 오차 (D08 5.1) ----------------
def test_vt4_calibration_error_position_and_tilt():
    """VT-4: 기준 마커를 잰 위치와 기록값의 차이(m), 마커 법선이 수직에서 기운 각도(rad)."""
    ref = RefMarker(marker_id=0, xyz_m=(0.40, -0.20, 0.0), yaw_rad=None)
    exact = geometry.make_transform(geometry.rot_z(0.5), np.array([0.40, -0.20, 0.0]))
    assert marker.calibration_error(exact, ref) == pytest.approx((0.0, 0.0), abs=1e-9)

    tilt = math.radians(1.5)
    rot_x = np.array(
        [[1, 0, 0], [0, math.cos(tilt), -math.sin(tilt)], [0, math.sin(tilt), math.cos(tilt)]]
    )
    off = geometry.make_transform(rot_x, np.array([0.402, -0.199, 0.002]))
    pos_err, ang_err = marker.calibration_error(off, ref)
    assert pos_err == pytest.approx(0.003, abs=1e-9)  # (2, 1, 2) mm → 3 mm
    assert ang_err == pytest.approx(tilt, abs=1e-9)


def test_vt4_calibration_error_uses_yaw_when_recorded():
    """VT-4: cell.yaml 에 기준 방향(yaw_deg)이 있으면 그 차이도 보고 큰 쪽을 돌려준다."""
    ref = RefMarker(marker_id=0, xyz_m=(0.4, -0.2, 0.0), yaw_rad=math.radians(90))
    meas = geometry.make_transform(geometry.rot_z(math.radians(93)), np.array([0.4, -0.2, 0.0]))
    assert marker.calibration_error(meas, ref)[1] == pytest.approx(math.radians(3))


# ---------------- VT-5 구멍 위치 (D08 5.4의 2) ----------------
def test_vt5_hole_transform_positions(cfg):
    """VT-5: 상자 자세와 boxes.yaml 값으로 구한 구멍 중심이 손으로 계산한 값과 같다."""
    yaw = math.radians(30)
    t_base_box = geometry.make_transform(geometry.rot_z(yaw), np.array([0.5, 0.1, 0.04]))
    hole = cfg.boxes["BASIC"].holes[0]  # 상자 좌표 (-165, -86.5) mm
    t_hole = marker.hole_transform(t_base_box, hole)
    x = 0.5 + (-0.165) * math.cos(yaw) - (-0.0865) * math.sin(yaw)
    y = 0.1 + (-0.165) * math.sin(yaw) + (-0.0865) * math.cos(yaw)
    assert t_hole[:3, 3] == pytest.approx((x, y, 0.04), abs=1e-9)  # 구멍 윗면 = 윗판 높이
    assert geometry.yaw_of(t_hole[:3, :3]) == pytest.approx(yaw)


def test_vt5_hole_yaw_is_finger_axis_plus_90(cfg):
    """VT-5: HoleTarget.yaw 는 손가락 방향 + 90도다. 1x1도 같다 (marker.py 머리말 차이 2)."""
    for box_yaw_deg, expected_deg in ((0, 90), (30, -60), (-45, 45), (90, 0)):
        t_base_box = geometry.make_transform(geometry.rot_z(math.radians(box_yaw_deg)), np.zeros(3))
        for hole in cfg.boxes["PREMIUM"].holes:
            yaw = marker.hole_long_axis_yaw(marker.hole_transform(t_base_box, hole))
            assert math.degrees(yaw) == pytest.approx(expected_deg, abs=1e-6)
            assert -math.pi / 2 < yaw <= math.pi / 2


# ---------------- ArUco 검출과 PnP (OpenCV 가 있을 때만) ----------------
def _marker_image(cv2, marker_id: int, side_px: int) -> np.ndarray:
    """흰 바탕 640×480 가운데에 마커를 그린 흑백 영상을 만든다."""
    aruco = cv2.aruco
    if hasattr(aruco, "generateImageMarker"):  # OpenCV 4.7 이상
        tile = aruco.generateImageMarker(
            aruco.getPredefinedDictionary(aruco.DICT_4X4_50), marker_id, side_px
        )
    else:
        tile = aruco.drawMarker(aruco.Dictionary_get(aruco.DICT_4X4_50), marker_id, side_px)
    image = np.full((480, 640), 255, dtype=np.uint8)
    top, left = 240 - side_px // 2, 320 - side_px // 2
    image[top : top + side_px, left : left + side_px] = tile
    return image


def test_detect_and_solve_marker_pose():
    """마커 번호를 읽고, 정면에서 본 마커까지의 거리를 2% 안으로 푼다 (ROS PC에서만 실행)."""
    cv2 = pytest.importorskip("cv2")  # importorskip: 그 모듈이 없으면 이 시험을 건너뛴다
    if not hasattr(cv2, "aruco"):
        pytest.skip("cv2.aruco 가 없다")
    side_px, size_m = 200, 0.040
    found = marker.detect_markers(_marker_image(cv2, 10, side_px), "DICT_4X4_50")
    assert list(found) == [10]
    t_cam_marker = marker.solve_marker_pose(found[10], size_m, INTR, None)
    assert t_cam_marker is not None
    expected_z = INTR.fx * size_m / side_px  # 핀홀: 거리 = 초점 거리 × 실제 크기 ÷ 픽셀 크기
    assert t_cam_marker[2, 3] == pytest.approx(expected_z, rel=0.02)
    assert abs(t_cam_marker[0, 3]) < 0.002 and abs(t_cam_marker[1, 3]) < 0.002


def test_measure_markers_ignores_unknown_ids():
    """sizes_m 에 없는 번호의 마커는 무시한다 (ROS PC에서만 실행)."""
    cv2 = pytest.importorskip("cv2")
    if not hasattr(cv2, "aruco"):
        pytest.skip("cv2.aruco 가 없다")
    gray = _marker_image(cv2, 10, 200)
    bgr = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    depth = np.full(gray.shape, 0.12, dtype=np.float32)
    found = marker.measure_markers(bgr, depth, INTR, None, np.eye(4), {0: 0.04}, "DICT_4X4_50")
    assert found == {}
    found = marker.measure_markers(bgr, depth, INTR, None, np.eye(4), {10: 0.04}, "DICT_4X4_50")
    assert found[10][2, 3] == pytest.approx(0.12, abs=0.002)  # 깊이 평면으로 보정된 거리
