"""
==============================================================================
test_geometry.py (kitting_vision)
geometry.py 의 좌표 변환·투영·평면 맞춤·사각형 맞춤·높이 지도가 맞는지 확인한다.

[단계] 1단계 (공통 기반). 다른 판정 모듈이 모두 이 함수들을 쓰므로 가장 먼저 시험한다.
[사용] cd src/kitting_vision && python3 -m pytest -q test/test_geometry.py
[근거] D08 2.3 (요청 하나의 처리 순서), D08 4.2 (높이 지도·사각형), D08 6 (마커 평면)
[주의] ROS 없이 돈다. 합성 장면은 test/synth_scene.py 로 만든다.
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  np: 배열 계산 패키지 NumPy 를 부르는 관례 별명 (import numpy as np)
  nan: 값 없음 표시(not a number). 깊이가 빈 픽셀처럼 잴 수 없는 칸. nanmedian 은 nan 을 뺀 중앙값
  isfinite: nan 이나 무한대가 아닌 보통 숫자인지 (is finite)
  np.linalg: 선형대수(linear algebra) 함수 모음. norm 벡터 길이
  meshgrid: 가로·세로 좌표 목록으로 격자 모양 좌표 배열 두 개를 만든다
  ravel: 여러 차원 배열을 한 줄로 편다
  default_rng: 난수 생성기(random number generator)를 만든다. 같은 seed 면 같은 난수
  PnP: 점 n 개의 3차원 위치와 영상 위치로 카메라 자세를 구하는 문제 (Perspective-n-Point)
  atan2: 두 성분 (y, x) 로 구하는 각도 (−π ~ π)
  x, y, z: 3차원 좌표 성분 (m). 어느 좌표계인지는 변수 이름이나 주석에 적었다
  u, v: 2차원 좌표 성분. 영상에서는 픽셀 열·행 번호, 높이 지도에서는 지도 가로·세로 (m)
  qx, qy, qz, qw (xyzw): 쿼터니언(quaternion, 사원수) 성분. 회전을 숫자 4개로, w 가 실수부
  yaw: z 축(위쪽) 둘레 회전각 (rad). 위에서 내려다볼 때 반시계 방향이 +
  RMS: 제곱 평균 제곱근(root mean square). 여러 오차를 크기 하나로 나타낸다
  이름 끝 단위: _m 미터
  _: 받기만 하고 쓰지 않는 값 자리 (Python 관례)
  pytest.approx: 작은 오차를 허용하는 같음 비교 (approximately). abs 는 허용 오차
  @pytest.mark.parametrize: 같은 시험을 주어진 값마다 한 번씩 돌린다
==============================================================================
"""

import math

import numpy as np
import pytest
from synth_scene import Scene

from kitting_vision.geometry import (
    PlanarPose,
    RigidTransform,
    build_height_map,
    deproject_image,
    fit_plane,
    fit_rectangle,
    matrix_to_quaternion,
    project_camera_points,
    quaternion_to_matrix,
    wrap_half_pi,
    wrap_pi,
)


# ---------------- 회전·변환 ----------------
def test_quaternion_roundtrip():
    """쿼터니언 → 회전 행렬 → 쿼터니언이 같은 회전이다 (부호는 달라도 된다)."""
    random_generator = np.random.default_rng(1)
    for _ in range(20):
        quaternion = random_generator.normal(size=4)
        quaternion /= np.linalg.norm(quaternion)
        quaternion_roundtrip = np.asarray(matrix_to_quaternion(quaternion_to_matrix(quaternion)))
        # q 와 −q 는 같은 회전이므로 둘 중 가까운 쪽과 비교한다
        assert (
            min(
                np.linalg.norm(quaternion - quaternion_roundtrip),
                np.linalg.norm(quaternion + quaternion_roundtrip),
            )
            < 1e-9
        )


def test_rigid_transform_inverse_and_compose():
    """T · T⁻¹ = I, 그리고 compose 는 '오른쪽 먼저' 순서다 (a.compose(b).apply(p) = a(b(p)))."""
    first_transform = RigidTransform.from_yaw(0.1, -0.2, 0.3, math.radians(30))
    second_transform = RigidTransform.from_quaternion(
        (0.0, 0.05, 0.0), (0.0, 0.0, math.sin(0.2), math.cos(0.2))
    )
    points_original = np.array([[0.01, 0.02, 0.03], [0.5, -0.1, 0.2]])
    assert np.allclose(
        first_transform.compose(first_transform.inverse()).apply(points_original), points_original
    )
    assert np.allclose(
        first_transform.compose(second_transform).apply(points_original),
        first_transform.apply(second_transform.apply(points_original)),
    )


def test_planar_pose_quaternion_is_yaw_only():
    """PlanarPose 의 쿼터니언은 z 축 회전 하나다 (서비스 응답 Pose.orientation 으로 쓴다)."""
    pose = PlanarPose(0.4, 0.0, 0.05, math.radians(-40))
    qx, qy, qz, qw = pose.quaternion_xyzw()
    assert qx == pytest.approx(0.0) and qy == pytest.approx(0.0)
    assert 2.0 * math.atan2(qz, qw) == pytest.approx(math.radians(-40))


@pytest.mark.parametrize("degrees", [100.0, -95.0, 270.0, 45.0, -181.0])
def test_angle_wraps(degrees):
    """wrap_half_pi 는 −π/2 ~ π/2 (π 차이는 같은 방향, BlockDetection.grasp_yaw),
    wrap_pi 는 −π ~ π (2π 차이는 같은 방향)."""
    angle = math.radians(degrees)
    half, full = wrap_half_pi(angle), wrap_pi(angle)
    assert -math.pi / 2 - 1e-9 <= half <= math.pi / 2 + 1e-9
    assert -math.pi - 1e-9 <= full <= math.pi + 1e-9
    # 차이가 π(또는 2π)의 정수배인지: sin 으로 보면 0 이다
    assert math.sin(angle - half) == pytest.approx(0.0, abs=1e-9)
    assert math.sin((angle - full) / 2.0) == pytest.approx(0.0, abs=1e-9)


# ---------------- 투영 ----------------
def test_deproject_then_project():
    """깊이 영상 → 3D 점 → 다시 픽셀이 원래 자리로 돌아온다 (핀홀 모델)."""
    scene = Scene((0.35, 0.45), (-0.05, 0.05))
    bundle = scene.render((0.40, 0.0, 0.30), depth_noise_m=0.0)
    points = deproject_image(bundle.depth_m, bundle.intrinsics)
    v, u = 300, 400
    uv, front = project_camera_points(points[v, u][None, :], bundle.intrinsics)
    assert front[0]
    assert uv[0] == pytest.approx([u, v], abs=1e-6)


def test_bundle_points_in_base():
    """합성 카메라(바닥 위 0.30 m)에서 본 바닥 점이 base z = 0 에 온다."""
    scene = Scene((0.30, 0.50), (-0.10, 0.10))
    bundle = scene.render((0.40, 0.0, 0.30), depth_noise_m=0.0)
    z = bundle.points_base()[..., 2]
    assert np.nanmedian(z) == pytest.approx(0.0, abs=1e-4)
    assert bundle.camera_position() == pytest.approx([0.40, 0.0, 0.30])


# ---------------- 평면·사각형 ----------------
def test_fit_plane_tilted():
    """5도 기운 평면에 맞춘 법선이 5도 기울어 있고, 법선은 위(+z)를 향한다."""
    random_generator = np.random.default_rng(2)
    xy = random_generator.uniform(-0.02, 0.02, size=(500, 2))
    z = np.tan(math.radians(5)) * xy[:, 0] + random_generator.normal(0.0, 0.0002, 500)
    plane = fit_plane(np.column_stack([xy, z]))
    assert plane is not None
    assert plane.normal[2] > 0
    tilt = math.degrees(math.acos(plane.normal[2]))
    assert tilt == pytest.approx(5.0, abs=0.2)
    assert plane.rms < 0.0005


def test_fit_plane_too_few_points():
    """점이 너무 적으면 None (마커 평면 맞춤이 PnP 로 돌아간다)."""
    assert fit_plane(np.zeros((3, 3))) is None


def test_fit_rectangle_short_axis():
    """30도 돌린 25×50 mm 사각형: 짧은 축은 30 − 90 = −60도, 길이는 25·50 mm."""
    yaw = math.radians(30)
    u, v = np.meshgrid(np.linspace(-0.025, 0.025, 60), np.linspace(-0.0125, 0.0125, 30))
    cos_yaw, sin_yaw = math.cos(yaw), math.sin(yaw)
    xy = np.column_stack([(cos_yaw * u - sin_yaw * v).ravel(), (sin_yaw * u + cos_yaw * v).ravel()])
    rectangle = fit_rectangle(xy)
    assert rectangle is not None
    assert rectangle.long_m == pytest.approx(0.050, abs=0.001)
    assert rectangle.short_m == pytest.approx(0.025, abs=0.001)
    assert wrap_half_pi(rectangle.short_axis - math.radians(-60)) == pytest.approx(0.0, abs=0.02)


# ---------------- 높이 지도 ----------------
def test_height_map_block_top():
    """블록 윗면(25 mm)은 칸 높이 25 mm, 바닥은 0 으로 나온다."""
    scene = Scene((0.34, 0.46), (-0.06, 0.06))
    scene.add_block(0.40, 0.0, 0.0, (0.025, 0.025), 0.0, (0, 200, 250))
    bundle = scene.render((0.40, 0.0, 0.30))
    height_map = build_height_map(bundle, (0.40, 0.0), 0.0, 0.04, 0.04, 0.002)
    center_z = height_map.z[height_map.cell_count_v // 2, height_map.cell_count_u // 2]
    corner = height_map.z[2, 2]
    assert center_z == pytest.approx(0.025, abs=0.001)
    assert corner == pytest.approx(0.0, abs=0.001)


def test_height_map_exclude():
    """exclude 함수로 고른 점(여기서는 v > 0 쪽 전부)은 지도에서 빠진다 (자리 가이드 빼기)."""
    scene = Scene((0.34, 0.46), (-0.06, 0.06))
    bundle = scene.render((0.40, 0.0, 0.30))
    height_map = build_height_map(
        bundle, (0.40, 0.0), 0.0, 0.04, 0.04, 0.002, lambda u, v, z: v > 0
    )
    _, v = height_map.local_centers()
    assert np.all(np.isnan(height_map.z[v > 0.002]))
    assert np.all(np.isfinite(height_map.z[v < -0.002]))
