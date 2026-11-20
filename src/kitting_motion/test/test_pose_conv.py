"""
==============================================================================
test_pose_conv.py
자세 변환(RT-1)과 잡는 방향 고르기(RT-5)의 단위 시험이다. ROS 없이 돌아간다.

[사용] cd src/kitting_motion && python3 -m pytest test/test_pose_conv.py -q
[근거] D09 10.1 RT-1, RT-5 / D09 4.1, 4.3, 4.4
[주의] 오일러 각 순서가 실물에서 확정되면(RT-13) D09 4.2의 자세 5곳(관절값과 컨트롤러
       TCP 자세)을 이 파일에 정답으로 더한다. TODO(B): [실물 확인]
==============================================================================
"""

import math
import random

import numpy as np
import pytest

from kitting_motion import pose_conv as pc


def _random_quat(rng: random.Random) -> np.ndarray:
    """고르게 퍼진 무작위 단위 쿼터니언."""
    q = np.array([rng.gauss(0, 1) for _ in range(4)])
    return q / np.linalg.norm(q)


# ---------------- RT-1 왕복 변환 (D09 4.1) ----------------
def test_rt1_round_trip_random_poses():
    """RT-1: 무작위 자세 1,000개를 왕복 변환하면 위치 0.01 mm, 각도 0.01° 안에서 같다."""
    rng = random.Random(1)
    for _ in range(1000):
        p = [rng.uniform(-1.0, 1.0) for _ in range(3)]
        q = _random_quat(rng)
        p2, q2 = pc.cmd_to_pose(pc.pose_to_cmd(p, q))
        assert math.dist(p, p2) < 0.01e-3
        assert math.degrees(pc.quat_angle(q, q2)) < 0.01


# @pytest.mark.parametrize: 같은 시험을 값만 바꿔 여러 번 돌린다.
@pytest.mark.parametrize("ry_deg", [90.0, -90.0, 89.9999, -89.9999, 89.5, -89.5, 90.0001])
def test_rt1_round_trip_near_gimbal_lock(ry_deg):
    """RT-1: ry ±90° 근처(짐벌 락)에서도 왕복 변환한 회전이 같다."""
    rng = random.Random(2)
    for _ in range(50):
        cmd = [100.0, -200.0, 300.0, rng.uniform(-180, 180), ry_deg, rng.uniform(-180, 180)]
        p, q = pc.cmd_to_pose(cmd)
        p2, q2 = pc.cmd_to_pose(pc.pose_to_cmd(p, q))
        assert math.dist(p, p2) < 0.01e-3
        assert math.degrees(pc.quat_angle(q, q2)) < 0.01


def test_rt1_known_values_fixed_xyz():
    """RT-1: 제안 순서(고정축 xyz, R = Rz·Ry·Rx)에서 손으로 계산한 값과 같다."""
    assert pc.EULER_SEQ == "xyz"  # 순서를 바꾸면 이 시험의 정답도 함께 바꾼다 (RT-13)
    cmd = pc.pose_to_cmd((0.3, -0.1, 0.25), pc.top_down_quat(math.radians(30.0)))
    assert cmd == pytest.approx([300.0, -100.0, 250.0, 180.0, 0.0, 30.0], abs=1e-6)
    # 단위 자세는 모두 0, z축 90° 회전은 rz 만 90
    assert pc.pose_to_cmd((0, 0, 0), (0, 0, 0, 1)) == pytest.approx([0] * 6, abs=1e-9)
    half = math.sqrt(0.5)
    assert pc.pose_to_cmd((0, 0, 0), (0, 0, half, half))[3:] == pytest.approx([0, 0, 90], abs=1e-6)
    # R = Rz(rz)·Ry(ry)·Rx(rx) 인지 행렬로 확인한다
    rx, ry, rz = math.radians(10), math.radians(20), math.radians(30)
    expected = pc._axis_matrix(2, rz) @ pc._axis_matrix(1, ry) @ pc._axis_matrix(0, rx)
    assert np.allclose(pc.euler_to_matrix((rx, ry, rz), "xyz"), expected)


@pytest.mark.parametrize(
    "seq", ["xyz", "xzy", "yxz", "yzx", "zxy", "zyx", "XYZ", "XZY", "YXZ", "YZX", "ZXY", "ZYX"]
)
def test_rt1_every_euler_sequence_round_trips(seq):
    """RT-1: EULER_SEQ 후보 12가지 모두 행렬 ↔ 오일러 각 왕복이 맞다 (RT-13 뒤 바꿔도 안전)."""
    rng = random.Random(3)
    for _ in range(100):
        rot = pc.quat_to_matrix(_random_quat(rng))
        back = pc.euler_to_matrix(pc.matrix_to_euler(rot, seq), seq)
        assert np.allclose(rot, back, atol=1e-9)
    for middle in (math.pi / 2, -math.pi / 2):  # 짐벌 락
        rot = pc.euler_to_matrix((0.4, middle, -1.1), seq)
        assert np.allclose(rot, pc.euler_to_matrix(pc.matrix_to_euler(rot, seq), seq), atol=1e-7)


def test_rt1_intrinsic_zyx_equals_fixed_xyz():
    """RT-1: 회전축 ZYX 의 (rz, ry, rx)는 고정축 xyz 의 (rx, ry, rz)와 같은 회전이다."""
    rx, ry, rz = 0.3, -0.5, 1.2
    assert np.allclose(pc.euler_to_matrix((rz, ry, rx), "ZYX"), pc.euler_to_matrix((rx, ry, rz)))


def test_bad_euler_sequence_and_zero_quaternion():
    """잘못된 순서 문자열과 길이 0 쿼터니언은 ValueError 다."""
    for seq in ("xyx", "xy", "xYz", "abc"):
        with pytest.raises(ValueError):
            pc.euler_to_matrix((0, 0, 0), seq)
    with pytest.raises(ValueError):
        pc.pose_to_cmd((0, 0, 0), (0, 0, 0, 0))


def test_unit_helpers():
    """mm·m, 도·rad 변환과 각도 감기."""
    assert pc.mm_to_m(1500) == 1.5 and pc.m_to_mm(0.025) == pytest.approx(25.0)
    assert pc.joints_to_cmd([math.pi, -math.pi / 2]) == pytest.approx([180.0, -90.0])
    assert pc.joints_from_cmd([180.0, -90.0]) == pytest.approx((math.pi, -math.pi / 2))
    assert pc.wrap_pi(3 * math.pi) == pytest.approx(math.pi)
    assert pc.wrap_pi(-math.pi) == pytest.approx(math.pi)
    assert pc.wrap_pi(0.5) == pytest.approx(0.5)


# ---------------- TCP 기준 목표 (D09 4.3) ----------------
@pytest.mark.parametrize("yaw_deg", [-170, -90, -30, 0, 45, 90, 180])
def test_top_down_quat_axes(yaw_deg):
    """D09 4.3: q = Rz(yaw)·Rx(180°). tcp z는 아래, x는 yaw 방향, y는 (sin, −cos)."""
    yaw = math.radians(yaw_deg)
    rot = pc.quat_to_matrix(pc.top_down_quat(yaw))
    assert np.allclose(rot[:, 2], [0, 0, -1], atol=1e-9)
    assert np.allclose(rot[:, 0], [math.cos(yaw), math.sin(yaw), 0], atol=1e-9)
    assert np.allclose(rot[:, 1], [math.sin(yaw), -math.cos(yaw), 0], atol=1e-9)


def test_tcp_to_flange_top_down():
    """내려다보는 자세에서 플랜지는 tcp 바로 위(오프셋 z만큼)에 있다 (D06 2.5)."""
    p, q = pc.tcp_to_flange((0.4, 0.1, 0.2), pc.top_down_quat(0.7), (0.0, 0.0, 0.15), (0, 0, 0, 1))
    assert p == pytest.approx((0.4, 0.1, 0.35))
    assert pc.quat_angle(q, pc.top_down_quat(0.7)) < 1e-9


# ---------------- RT-5 잡는 방향 (D09 4.4) ----------------
@pytest.mark.parametrize("side", ["+x", "-x", "+y", "-y"])
@pytest.mark.parametrize("axis", ["+y", "-y"])
@pytest.mark.parametrize("yaw_deg", [-80, -45, -10, 10, 30, 60, 85])
def test_rt5_camera_points_outward(side, axis, yaw_deg):
    """RT-5: camera_side 4방향, 여러 yaw 에서 고른 후보의 카메라가 바깥쪽을 향한다."""
    choice = pc.select_grasp_yaw(math.radians(yaw_deg), side, axis)
    cam = pc.camera_dir_xy(choice.yaw_rad, axis)
    out = pc.SIDE_VECTORS[side]
    assert cam[0] * out[0] + cam[1] * out[1] > 0
    assert choice.preferred == choice.index and choice.j6_ok
    # 두 후보는 닫히는 축이 같다 (180° 차이)
    diff = pc.wrap_pi(choice.yaw_rad - math.radians(yaw_deg))
    assert abs(diff) < 1e-9 or abs(abs(diff) - math.pi) < 1e-9


def test_rt5_explicit_cases():
    """RT-5: 손으로 따진 경우. camera_axis +y 면 카메라 방향은 (sin yaw, −cos yaw)."""
    up = math.pi / 2
    assert pc.select_grasp_yaw(up, "+x", "+y").index == 0  # yaw 90° → 카메라 +x
    assert pc.select_grasp_yaw(up, "-x", "+y").index == 1
    assert pc.select_grasp_yaw(0.0, "-y", "+y").index == 0  # yaw 0° → 카메라 −y
    assert pc.select_grasp_yaw(0.0, "+y", "+y").index == 1
    assert pc.select_grasp_yaw(0.0, "+y", "+y").yaw_rad == pytest.approx(math.pi)
    # camera_side 가 닫히는 축과 나란하면 구별할 수 없어 우선 후보가 없다
    assert pc.preferred_candidate(pc.yaw_candidates(0.0), "+x", "+y") is None


def test_rt5_j6_out_of_range_uses_other_candidate():
    """RT-5: 우선 후보의 J6가 기준 ±90° 밖이면 다른 후보를 쓰고 기록을 남긴다 (D09 4.4의 2번)."""
    ref, rng = 0.0, math.pi / 2
    ok = pc.select_grasp_yaw(0.0, "-y", "+y", (math.radians(80), math.radians(-100)), ref, rng)
    assert (ok.index, ok.j6_ok) == (0, True)
    edge = pc.select_grasp_yaw(0.0, "-y", "+y", (math.radians(90), 0.0), ref, rng)
    assert edge.index == 0  # 경계값 90°는 안으로 본다
    swapped = pc.select_grasp_yaw(0.0, "-y", "+y", (math.radians(100), math.radians(-80)), ref, rng)
    assert (swapped.index, swapped.preferred, swapped.j6_ok) == (1, 0, True)
    assert "후보 1" in swapped.note
    both = pc.select_grasp_yaw(0.0, "-y", "+y", (math.radians(100), math.radians(-100)), ref, rng)
    assert (both.index, both.j6_ok) == (0, False)


def test_rt5_null_camera_side_picks_j6_nearest_reference():
    """RT-5: camera_side 가 null(상자 구멍)이면 J6가 기준 각도에 가까운 후보를 고른다."""
    ref = math.radians(10)
    near0 = pc.select_grasp_yaw(0.3, None, "+y", (math.radians(20), math.radians(-160)), ref)
    assert (near0.index, near0.preferred) == (0, None)
    near1 = pc.select_grasp_yaw(0.3, None, "+y", (math.radians(170), math.radians(-10)), ref)
    assert near1.index == 1 and near1.yaw_rad == pytest.approx(pc.wrap_pi(0.3 + math.pi))
    # J6 값을 모르면 받은 방향 그대로 (후보 0)
    assert pc.select_grasp_yaw(0.3, None, None).index == 0
    # 두 후보 모두 범위 밖이면 j6_ok = False
    bad = pc.select_grasp_yaw(0.3, None, "+y", (math.radians(120), math.radians(-120)), 0.0)
    assert not bad.j6_ok


def test_rt5_bad_side_value():
    """camera_side 나 camera_axis 가 네 값이 아니면 ValueError 다."""
    with pytest.raises(ValueError):
        pc.select_grasp_yaw(0.0, "north", "+y")
    with pytest.raises(ValueError):
        pc.camera_dir_xy(0.0, "z")
