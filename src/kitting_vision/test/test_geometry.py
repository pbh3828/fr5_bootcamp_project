"""
==============================================================================
test_geometry.py
좌표 변환과 맞춤(geometry.py)의 단위 시험이다. ROS 없이 돌아간다.

[사용] cd src/kitting_vision && python3 -m pytest test/test_geometry.py -q
[근거] D08 2.3 (깊이 중앙값), 4.2 (윗면 찾기), 7.1 (VT-3 목표: 중심 ±3 mm, yaw ±3도),
       D06 2.2 (p_base = T_base_cam · p_camera)
==============================================================================
"""

import math

import numpy as np
import pytest
from synth import Camera, Patch, render, render_depth

from kitting_vision import geometry


# ---------------- 각도와 변환 ----------------
# @pytest.mark.parametrize: 같은 시험을 값만 바꿔 여러 번 돌린다.
@pytest.mark.parametrize(
    "angle, expected",
    [(0.0, 0.0), (math.pi, 0.0), (math.pi / 2, math.pi / 2), (-math.pi / 2, math.pi / 2)],
)
def test_wrap_half_pi_range(angle, expected):
    """grasp_yaw 범위는 -π/2 초과 ~ +π/2 이하다 (D07 2절). -π/2 는 +π/2 로 옮긴다."""
    assert geometry.wrap_half_pi(angle) == pytest.approx(expected, abs=1e-9)


def test_wrap_half_pi_keeps_axis():
    """180도 돌린 방향은 같은 축이다."""
    assert geometry.wrap_half_pi(math.radians(100)) == pytest.approx(math.radians(-80))
    assert geometry.axis_angle_diff(math.radians(100), math.radians(-80)) == pytest.approx(0.0)


def test_quaternion_roundtrip():
    """회전 행렬 → 쿼터니언 → 회전 행렬이 같다. 메시지로 내보낼 때 쓰는 변환이다."""
    for yaw in (-2.5, -0.3, 0.0, 1.2, 3.0):
        rot = geometry.rot_z(yaw) @ np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], dtype=float)
        back = geometry.quat_to_matrix(geometry.matrix_to_quat(rot))
        assert np.allclose(back, rot, atol=1e-9)


def test_invert_and_transform_points():
    """T_a_b 와 그 역변환을 차례로 적용하면 원래 점이 된다 (D06 2.2)."""
    t = geometry.make_transform(geometry.rot_z(0.7), np.array([0.3, -0.1, 0.5]))
    pts = np.array([[0.1, 0.2, 0.3], [0.0, 0.0, 0.0]])
    moved = geometry.transform_points(t, pts)
    assert np.allclose(geometry.transform_points(geometry.invert_transform(t), moved), pts)
    assert geometry.rotation_angle(np.eye(3), t[:3, :3]) == pytest.approx(0.7)


# ---------------- 깊이 → 점 (D08 2.3, 4.2) ----------------
def test_median_depth_ignores_zero():
    """깊이는 픽셀마다 중앙값을 쓰고, 0(측정 실패)은 뺀다 (D08 2.3의 2)."""
    frames = [np.array([[0.30, 0.0]]), np.array([[0.31, 0.0]]), np.array([[0.50, 0.40]])]
    merged = geometry.median_depth(frames)
    assert merged[0, 0] == pytest.approx(0.31)
    assert merged[0, 1] == pytest.approx(0.40)  # 한 장만 쟀으면 그 값
    assert geometry.median_depth([np.zeros((1, 1))] * 3)[0, 0] == 0.0  # 모두 실패면 0


def test_depth_to_points_and_project_roundtrip():
    """깊이 → base_link 점 → 다시 픽셀로 투영하면 같은 픽셀이 나온다."""
    cam = Camera((0.3, 0.1), 0.37, width=64, rows=48, focal=200.0)
    depth, _ = render_depth(cam, [], floor_z=0.02)
    points = geometry.depth_to_points(depth, cam.intr, cam.t_base_cam)
    assert np.allclose(points[..., 2], 0.02, atol=1e-5)  # 모든 점이 바닥 높이
    px = geometry.project_points(
        points[10, 20][None], cam.intr, geometry.invert_transform(cam.t_base_cam)
    )
    assert px[0] == pytest.approx([20.0, 10.0], abs=1e-3)


def test_depth_zero_becomes_nan():
    """깊이 0인 픽셀은 NaN 점이 되어 뒤 계산에서 빠진다."""
    cam = Camera((0.0, 0.0), 0.3, width=8, rows=8, focal=100.0)
    depth = np.full((8, 8), 0.3, dtype=np.float32)
    depth[2, 3] = 0.0
    points = geometry.depth_to_points(depth, cam.intr, cam.t_base_cam)
    assert np.isnan(points[2, 3]).all() and np.isfinite(points[0, 0]).all()


def test_project_bbox_visible_ratio():
    """영역이 화면 밖으로 반쯤 나가면 visible_ratio 가 그만큼 줄어든다 (D08 5.3)."""
    cam = Camera((0.0, 0.0), 0.4, width=200, rows=200, focal=400.0)
    t_cam_base = geometry.invert_transform(cam.t_base_cam)
    inside = geometry.project_bbox(
        geometry.square_prism((0.0, 0.0), 0.04, 0.0, 0.0), cam.intr, t_cam_base
    )
    assert inside.visible_ratio == pytest.approx(1.0) and not inside.empty
    half = geometry.project_bbox(
        geometry.square_prism((0.1, 0.0), 0.04, 0.0, 0.0), cam.intr, t_cam_base
    )
    assert 0.4 < half.visible_ratio < 0.6
    outside = geometry.project_bbox(
        geometry.square_prism((0.5, 0.0), 0.04, 0.0, 0.0), cam.intr, t_cam_base
    )
    assert outside.empty and outside.visible_ratio == 0.0


# ---------------- 마스크, 평면, 사각형 (D08 4.2의 3~5) ----------------
def test_label_components_pure_matches_expectation():
    """OpenCV 없이도 떨어진 덩어리를 따로 세고, 가장 큰 덩어리만 남긴다."""
    mask = np.zeros((10, 10), dtype=bool)
    mask[1:4, 1:4] = True  # 9픽셀
    mask[6:8, 6:8] = True  # 4픽셀, 대각선으로도 닿지 않음
    labels, count = geometry.label_components(mask, use_cv=False)
    assert count == 2 and labels[2, 2] != labels[6, 6]
    biggest = geometry.largest_component(mask, use_cv=False)
    assert biggest.sum() == 9 and biggest[2, 2] and not biggest[6, 6]
    assert not geometry.largest_component(np.zeros((3, 3), dtype=bool), use_cv=False).any()


def test_label_components_cv_agrees_with_pure():
    """OpenCV 가 있으면 두 구현의 덩어리 수가 같다 (ROS PC에서만 실행)."""
    pytest.importorskip("cv2")  # importorskip: 그 모듈이 없으면 이 시험을 건너뛴다
    rng = np.random.default_rng(0)
    mask = rng.random((40, 40)) > 0.6
    assert geometry.label_components(mask, True)[1] == geometry.label_components(mask, False)[1]


def test_erode_shrinks_by_pixels():
    """가장자리에서 3픽셀 줄이면 10×10 영역이 4×4가 된다 (D08 4.1)."""
    mask = np.zeros((20, 20), dtype=bool)
    mask[5:15, 5:15] = True
    assert geometry.erode(mask, 3).sum() == 16
    assert geometry.erode(mask, 0).sum() == 100


def test_fit_plane_tilt():
    """10도 기운 평면의 기울기를 0.1도 안으로 맞춘다 (D08 4.2의 5)."""
    slope = math.tan(math.radians(10))
    xs, ys = np.meshgrid(np.linspace(0, 0.025, 20), np.linspace(0, 0.025, 20))
    pts = np.stack([xs.ravel(), ys.ravel(), 0.1 + slope * xs.ravel()], axis=1)
    plane = geometry.fit_plane(pts)
    assert plane is not None
    assert math.degrees(geometry.tilt_from_normal(plane[1])) == pytest.approx(10.0, abs=0.1)
    assert geometry.fit_plane(pts[:5]) is None  # 점이 모자라면 맞추지 않는다


@pytest.mark.parametrize("yaw_deg", [-80, -30, 0, 17, 45, 89])
def test_vt3_min_area_rect_size_center_yaw(yaw_deg):
    """VT-3: 돌려 놓은 25×50 사각형의 크기 ±1 mm, 중심 ±1 mm, 긴 축 ±1도를 맞춘다."""
    yaw = math.radians(yaw_deg)
    a, b = np.meshgrid(np.linspace(-0.025, 0.025, 60), np.linspace(-0.0125, 0.0125, 30))
    x = 0.31 + a * math.cos(yaw) - b * math.sin(yaw)
    y = 0.12 + a * math.sin(yaw) + b * math.cos(yaw)
    rect = geometry.min_area_rect(np.stack([x.ravel(), y.ravel()], axis=1))
    assert rect is not None
    assert rect.long_m == pytest.approx(0.050, abs=0.001)
    assert rect.short_m == pytest.approx(0.025, abs=0.001)
    assert rect.center_xy == pytest.approx((0.31, 0.12), abs=0.001)
    assert geometry.axis_angle_diff(rect.long_angle, yaw) < math.radians(1.0)
    assert -math.pi / 2 < rect.long_angle <= math.pi / 2


def test_min_area_rect_needs_points():
    """점이 3개보다 적거나 한 줄로 서 있으면 None 이다."""
    assert geometry.min_area_rect(np.zeros((2, 2))) is None
    assert geometry.min_area_rect(np.array([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0]])) is None


def test_pixel_area_of_rendered_patch():
    """그린 25×25 면의 넓이를 5% 안으로 어림한다 (confidence 의 맞춤 정도에 쓴다)."""
    cam = Camera((0.3, 0.1), 0.37)
    scene = render(cam, [Patch((0.3, 0.1), (0.025, 0.025), 0.045, "yellow")], floor_z=0.02)
    mask = scene.points[..., 2] > 0.04
    assert geometry.pixel_area(scene.points, mask) == pytest.approx(0.025 * 0.025, rel=0.05)
