"""
==============================================================================
pose_conv.py
인터페이스 단위(m, rad, 쿼터니언)와 Command Server 단위(mm, 도, 오일러 각)를 서로 바꾼다.
잡는 방향(180° 차이 나는 두 후보) 고르기도 여기서 한다.

[!] 로봇 명령용 mm·도 변환 코드는 저장소 전체에서 이 파일 한 곳에만 둔다
    (11/18 확정, D06 2.3, CONVENTIONS 3절). 다른 모듈은 여기 함수만 부른다.
[!] 컨트롤러 rx, ry, rz 의 오일러 각 순서는 미정이다 (D09 11절 2번).
    지금은 제안값(고정축 X, Y, Z = R = Rz·Ry·Rx)이며, RT-13으로 확인한 뒤
    EULER_SEQ 하나만 바꾼다.
[사용] v = pose_to_cmd((0.3, 0.1, 0.2), top_down_quat(0.0))   # → [300, 100, 200, 180, 0, 0]
       p_m, q_xyzw = cmd_to_pose(v)
       choice = select_grasp_yaw(grasp_yaw, "+x", "+y")
[근거] D09 4절 (4.1 변환, 4.3 TCP 기준 목표, 4.4 잡는 방향), D06 2.3·2.5, FR-306,
       시험 RT-1 (왕복 변환), RT-5 (잡는 방향), RT-13 (실물 오일러 순서)
[설계서와의 차이]
    1) D09 4.1 예시는 scipy 를 쓰지만 numpy 만으로 같은 계산을 한다. 의존성을 줄이고
       ry ±90° 근처(짐벌 락) 처리를 직접 정하기 위해서다. 결과는 scipy 의
       as_euler/from_euler 와 같은 규칙(소문자 = 고정축, 대문자 = 회전축)이다.
    2) 카메라가 tcp 의 어느 축 쪽으로 튀어나왔는지(camera_axis)를 인자로 받는다.
       D09에 없는 값이라 cell.yaml tcp.camera_axis 로 더했다 (제안, [실물 확인]).
==============================================================================
"""

from __future__ import annotations

import math

# dataclass: 필드 선언만으로 __init__ 등을 만들어 주는 데코레이터.
# frozen=True 면 만든 뒤 값을 바꿀 수 없다.
from dataclasses import dataclass
from typing import Sequence

import numpy as np

# ---------------- 오일러 각 순서 (D09 4.1, 11절 2번 미정) ----------------
#: 컨트롤러 [rx, ry, rz] 를 곱하는 순서. 소문자 = 고정축, 대문자 = 회전축 (scipy 와 같은 표기).
#: "xyz" = 고정축 X → Y → Z 순서, 곧 R = Rz(rz)·Ry(ry)·Rx(rx). 제안값 (D09 4.1).
#: TODO(B): [실물 확인] RT-13(D09 4.2의 자세 5곳)으로 확인한 뒤 이 값 하나만 바꾸고,
#:          확정일을 여기와 D09 4.1, D06 2.3에 적는다. 설정 파일이 아니라 코드에 두는
#:          유일한 예외다 (D09 9절).
EULER_SEQ = "xyz"

#: 짐벌 락으로 보는 기준. |sin(가운데 각)| 이 이 값보다 크면 세 번째 각을 0으로 둔다.
_GIMBAL_EPS = 1.0 - 1e-9

#: 축 이름 → 번호
_AXIS_INDEX = {"x": 0, "y": 1, "z": 2}

#: camera_side 와 camera_axis 에 쓸 수 있는 값 → 단위 벡터 (x, y) (D09 9.1)
SIDE_VECTORS: dict[str, tuple[float, float]] = {
    "+x": (1.0, 0.0),
    "-x": (-1.0, 0.0),
    "+y": (0.0, 1.0),
    "-y": (0.0, -1.0),
}

#: 두 후보의 '카메라가 바깥을 향하는 정도'가 이 값보다 적게 차이 나면 구별하지 못한 것으로
#: 본다 (camera_side 가 닫히는 축과 나란한 경우). cos 값이라 단위가 없다.
_SIDE_TIE_EPS = 1e-6


# ---------------- 단위 변환 (CONVENTIONS 3절) ----------------
def mm_to_m(value_mm: float) -> float:
    """mm → m."""
    return float(value_mm) / 1000.0


def m_to_mm(value_m: float) -> float:
    """m → mm."""
    return float(value_m) * 1000.0


def deg_to_rad(value_deg: float) -> float:
    """도 → rad."""
    return math.radians(float(value_deg))


def rad_to_deg(value_rad: float) -> float:
    """rad → 도."""
    return math.degrees(float(value_rad))


def joints_to_cmd(joints_rad: Sequence[float]) -> list[float]:
    """관절값 rad → 도. JNTPoint 에 넣을 값을 만든다 (D09 3.2)."""
    return [rad_to_deg(v) for v in joints_rad]


def joints_from_cmd(joints_deg: Sequence[float]) -> tuple[float, ...]:
    """관절값 도 → rad. /nonrt_state_data 의 j1~j6_cur_pos 를 바꾼다 (D09 8.2)."""
    return tuple(deg_to_rad(v) for v in joints_deg)


def wrap_pi(angle_rad: float) -> float:
    """각도를 −π 초과 +π 이하로 맞춘다."""
    wrapped = math.fmod(angle_rad + math.pi, 2.0 * math.pi)
    if wrapped <= 0.0:
        wrapped += 2.0 * math.pi
    return wrapped - math.pi


# ---------------- 쿼터니언과 회전 행렬 ----------------
def quat_normalize(q_xyzw: Sequence[float]) -> np.ndarray:
    """쿼터니언 (x, y, z, w)의 길이를 1로 맞춘다.

    [예외] 길이가 0에 가까우면 ValueError (메시지를 채우지 않은 Pose 가 온 경우)
    """
    q = np.asarray(q_xyzw, dtype=float)
    norm = float(np.linalg.norm(q))
    if norm < 1e-9:
        raise ValueError("쿼터니언 길이가 0입니다 (orientation 을 채우지 않은 Pose)")
    return q / norm


def quat_to_matrix(q_xyzw: Sequence[float]) -> np.ndarray:
    """쿼터니언 (x, y, z, w) → 3×3 회전 행렬."""
    x, y, z, w = quat_normalize(q_xyzw)
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def matrix_to_quat(rot: np.ndarray) -> np.ndarray:
    """3×3 회전 행렬 → 쿼터니언 (x, y, z, w). w ≥ 0 으로 맞춘다.

    [주의] 대각합이 작을 때도 값이 흔들리지 않게 가장 큰 성분부터 구한다 (Shepperd 방법).
    """
    m = np.asarray(rot, dtype=float)
    trace = m[0, 0] + m[1, 1] + m[2, 2]
    if trace > 0.0:
        s = math.sqrt(trace + 1.0) * 2.0
        q = [(m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s, 0.25 * s]
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2.0
        q = [0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s, (m[2, 1] - m[1, 2]) / s]
    elif m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2.0
        q = [(m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s, (m[0, 2] - m[2, 0]) / s]
    else:
        s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2.0
        q = [(m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s, (m[1, 0] - m[0, 1]) / s]
    quat = quat_normalize(q)
    return -quat if quat[3] < 0.0 else quat


def quat_multiply(q1_xyzw: Sequence[float], q2_xyzw: Sequence[float]) -> np.ndarray:
    """쿼터니언 곱 q1·q2 (q2 를 먼저 돌리고 q1 을 돌린 회전)."""
    x1, y1, z1, w1 = q1_xyzw
    x2, y2, z2, w2 = q2_xyzw
    return np.array(
        [
            w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
            w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
        ]
    )


def quat_inverse(q_xyzw: Sequence[float]) -> np.ndarray:
    """단위 쿼터니언의 역 (켤레)."""
    x, y, z, w = quat_normalize(q_xyzw)
    return np.array([-x, -y, -z, w])


def quat_angle(q1_xyzw: Sequence[float], q2_xyzw: Sequence[float]) -> float:
    """두 자세 사이의 회전 각 (rad, 0 ~ π). 도착 판정의 자세 오차에 쓴다 (D09 3.4)."""
    dot = abs(float(np.dot(quat_normalize(q1_xyzw), quat_normalize(q2_xyzw))))
    return 2.0 * math.acos(min(1.0, dot))


def _axis_matrix(axis: int, angle_rad: float) -> np.ndarray:
    """한 축(0 = x, 1 = y, 2 = z)을 angle_rad 만큼 도는 회전 행렬."""
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    if axis == 0:
        return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]])
    if axis == 1:
        return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]])
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def _fixed_axes(seq: str) -> tuple[tuple[int, int, int], bool]:
    """오일러 순서 문자열을 '고정축 순서'로 바꾼다.

    [반환] (고정축 번호 3개, 각도 배열을 뒤집어야 하는지)
           회전축 "ABC" 의 각 (a, b, c)는 고정축 "cba" 의 각 (c, b, a)와 같은 회전이다.
    [예외] 서로 다른 세 축(x, y, z 한 번씩)이 아니거나 대소문자가 섞이면 ValueError
    """
    if len(seq) != 3 or sorted(seq.lower()) != ["x", "y", "z"]:
        raise ValueError(f"EULER_SEQ '{seq}' 는 x, y, z 를 한 번씩 써야 합니다")
    if seq.islower():
        axes, flip = seq, False
    elif seq.isupper():
        axes, flip = seq.lower()[::-1], True
    else:
        raise ValueError(f"EULER_SEQ '{seq}' 는 모두 소문자(고정축)거나 대문자(회전축)여야 합니다")
    return (_AXIS_INDEX[axes[0]], _AXIS_INDEX[axes[1]], _AXIS_INDEX[axes[2]]), flip


def euler_to_matrix(angles_rad: Sequence[float], seq: str = EULER_SEQ) -> np.ndarray:
    """오일러 각 3개 → 회전 행렬.

    [인자] angles_rad: seq 에 적힌 축 순서대로의 각 (rad)
           seq: 소문자 = 고정축, 대문자 = 회전축
    [반환] 고정축 "ijk" 면 R = Rk(c)·Rj(b)·Ri(a)
    """
    (i, j, k), flip = _fixed_axes(seq)
    a, b, c = (angles_rad[2], angles_rad[1], angles_rad[0]) if flip else angles_rad
    return _axis_matrix(k, c) @ _axis_matrix(j, b) @ _axis_matrix(i, a)


def matrix_to_euler(rot: np.ndarray, seq: str = EULER_SEQ) -> tuple[float, float, float]:
    """회전 행렬 → 오일러 각 3개 (rad). euler_to_matrix 의 역이다.

    [반환] seq 에 적힌 축 순서대로의 각. 가운데 각은 −π/2 ~ +π/2
    [주의] 가운데 각이 ±90° 에 가까우면(짐벌 락) 첫 각과 셋째 각을 나눌 수 없다.
           그때는 고정축 기준 셋째 각을 0으로 두고 나머지를 첫 각에 몰아 준다.
           각도 값은 달라져도 같은 회전이므로 왕복 변환은 맞는다 (RT-1).
    """
    (i, j, k), flip = _fixed_axes(seq)
    m = np.asarray(rot, dtype=float)
    # 축 순서가 x→y→z 처럼 돌아가는 순서면 +1, 거꾸로면 −1
    sign = 1.0 if (j - i) % 3 == 1 else -1.0
    sin_b = -sign * m[k, i]
    if abs(sin_b) > _GIMBAL_EPS:
        b = math.copysign(math.pi / 2.0, sin_b)
        a = math.atan2(-sign * m[j, k], m[j, j])
        c = 0.0
    else:
        b = math.asin(sin_b)
        a = math.atan2(sign * m[k, j], m[k, k])
        c = math.atan2(sign * m[j, i], m[i, i])
    return (c, b, a) if flip else (a, b, c)


# ---------------- Pose ↔ Command Server 값 (D09 4.1) ----------------
def pose_to_cmd(p_m: Sequence[float], q_xyzw: Sequence[float], seq: str = EULER_SEQ) -> list[float]:
    """Pose(위치 m, 쿼터니언) → Command Server 값 [x, y, z, rx, ry, rz] (mm, 도).

    [호출] motions.py 가 CARTPoint 를 만들기 직전에
    [인자] p_m: (x, y, z) m, base_link. q_xyzw: 쿼터니언 (x, y, z, w)
    [반환] [x, y, z, rx, ry, rz]. rx, ry, rz 는 컨트롤러 표기 그대로다 (seq 에 따라 해석)
    [주의] seq 가 "xyz"(고정축)면 각 배열이 [rx, ry, rz] 순서다. 다른 순서로 정해지면
           배열의 뜻도 그 순서를 따른다 (scipy as_euler 와 같은 규칙, D09 4.1).
    """
    angles = matrix_to_euler(quat_to_matrix(q_xyzw), seq)
    return [m_to_mm(v) for v in p_m] + [rad_to_deg(v) for v in angles]


def cmd_to_pose(
    values: Sequence[float], seq: str = EULER_SEQ
) -> tuple[tuple[float, float, float], tuple[float, float, float, float]]:
    """Command Server 값 [x, y, z, rx, ry, rz] (mm, 도) → Pose(위치 m, 쿼터니언).

    [호출] 도착 판정과 SAFE_LIFT 가 /nonrt_state_data 의 TCP 자세를 읽을 때
    [반환] ((x, y, z) m, (x, y, z, w))
    """
    p_m = tuple(mm_to_m(v) for v in values[:3])
    rot = euler_to_matrix([deg_to_rad(v) for v in values[3:6]], seq)
    q = matrix_to_quat(rot)
    return (p_m[0], p_m[1], p_m[2]), (float(q[0]), float(q[1]), float(q[2]), float(q[3]))


# ---------------- TCP 기준 목표 (D09 4.3) ----------------
def top_down_quat(yaw_rad: float) -> tuple[float, float, float, float]:
    """내려다보는 자세의 쿼터니언을 만든다: q = Rz(yaw)·Rx(180°) (D09 4.3).

    tcp z축이 아래(base −z)를 향하고, tcp x축(손가락이 닫히는 방향, D13 5.1)이
    base XY 평면에서 yaw 방향을 향한다. 이때 tcp y축은 (sin yaw, −cos yaw) 다.
    [반환] (x, y, z, w)
    """
    half = yaw_rad / 2.0
    # Rz(yaw) = (0, 0, sin, cos), Rx(180°) = (1, 0, 0, 0) 의 곱
    return (math.cos(half), math.sin(half), 0.0, 0.0)


def tcp_to_flange(
    p_tcp_m: Sequence[float],
    q_tcp_xyzw: Sequence[float],
    tcp_xyz_m: Sequence[float],
    tcp_q_xyzw: Sequence[float],
) -> tuple[tuple[float, float, float], tuple[float, float, float, float]]:
    """base 기준 tcp 목표를 손목 끝 링크(플랜지) 목표로 바꾼다 (D06 2.5).

    MoveIt 은 URDF 에 있는 링크만 알기 때문에, CheckReach 의 IK 는 손목 끝 링크 기준으로
    부른다. T_base_flange = T_base_tcp · inv(T_flange_tcp).
    [인자] tcp_xyz_m, tcp_q_xyzw: 손목 끝 링크에서 본 tcp (cell.yaml tcp)
    [반환] (위치 m, 쿼터니언)
    """
    q_flange = quat_multiply(quat_normalize(q_tcp_xyzw), quat_inverse(tcp_q_xyzw))
    offset = quat_to_matrix(q_flange) @ np.asarray(tcp_xyz_m, dtype=float)
    p = np.asarray(p_tcp_m, dtype=float) - offset
    q = quat_normalize(q_flange)
    return (float(p[0]), float(p[1]), float(p[2])), (
        float(q[0]),
        float(q[1]),
        float(q[2]),
        float(q[3]),
    )


def rpy_to_quat(angles_rad: Sequence[float], seq: str = EULER_SEQ) -> tuple[float, ...]:
    """cell.yaml tcp.rpy_deg(SI로 바꾼 값) → 쿼터니언. 컨트롤러 Tool 1과 같은 규칙이다."""
    q = matrix_to_quat(euler_to_matrix(angles_rad, seq))
    return (float(q[0]), float(q[1]), float(q[2]), float(q[3]))


# ---------------- 잡는 방향 고르기 (D09 4.4, FR-306) ----------------
@dataclass(frozen=True)
class YawChoice:
    """select_grasp_yaw() 의 답."""

    #: 고른 TCP yaw (rad, −π 초과 +π 이하). top_down_quat() 에 그대로 넣는다
    yaw_rad: float
    #: 고른 후보 번호. 0 = 받은 yaw 그대로, 1 = 180° 돌린 쪽
    index: int
    #: 규칙 1(camera_side)의 우선 후보 번호. camera_side 가 없거나 구별되지 않으면 None
    preferred: int | None
    #: 고른 후보의 J6가 범위 안인가. J6 값을 모르면 True 로 둔다 (판정하지 않음)
    j6_ok: bool
    #: 기록에 남길 한 줄 설명 (D09 4.4의 2번 '벗어나면 다른 후보를 쓰고 기록')
    note: str


def yaw_candidates(closing_yaw_rad: float) -> tuple[float, float]:
    """닫히는 방향 하나에 대한 TCP yaw 후보 두 개를 만든다 (D09 4.4).

    두 후보는 손가락이 닫히는 축이 같고, 카메라가 튀어나온 쪽만 반대다.
    [반환] (받은 방향, 180° 돌린 방향). 둘 다 −π 초과 +π 이하
    """
    return wrap_pi(closing_yaw_rad), wrap_pi(closing_yaw_rad + math.pi)


def camera_dir_xy(tcp_yaw_rad: float, camera_axis: str) -> tuple[float, float]:
    """내려다보는 자세에서 카메라가 튀어나온 방향을 base XY 벡터로 돌려준다.

    [인자] tcp_yaw_rad: top_down_quat() 에 넣는 yaw
           camera_axis: tcp 좌표에서 카메라가 튀어나온 축 "+x" | "-x" | "+y" | "-y"
    [예외] camera_axis 가 네 값이 아니면 ValueError
    """
    if camera_axis not in SIDE_VECTORS:
        raise ValueError(
            f"camera_axis '{camera_axis}' 는 {sorted(SIDE_VECTORS)} 중 하나여야 합니다"
        )
    ax, ay = SIDE_VECTORS[camera_axis]
    c, s = math.cos(tcp_yaw_rad), math.sin(tcp_yaw_rad)
    # tcp x축 = (c, s), tcp y축 = (s, −c)  (top_down_quat 설명 참고)
    return (ax * c + ay * s, ax * s - ay * c)


def preferred_candidate(
    candidates_rad: Sequence[float], camera_side: str | None, camera_axis: str | None
) -> int | None:
    """규칙 1: 카메라가 자리 바깥쪽(camera_side)을 향하는 후보 번호를 고른다 (11/18 확정).

    [인자] camera_side: base 축으로 적은 바깥쪽 "+x" | "-x" | "+y" | "-y". 상자 구멍은 None
           camera_axis: cell.yaml tcp.camera_axis. 모르면 None
    [반환] 0 또는 1. 제약이 없거나(None) 두 후보가 구별되지 않으면 None
    [예외] camera_side 가 네 값도 None 도 아니면 ValueError
    """
    if camera_side is None or camera_axis is None:
        return None
    if camera_side not in SIDE_VECTORS:
        raise ValueError(
            f"camera_side '{camera_side}' 는 {sorted(SIDE_VECTORS)} 중 하나여야 합니다"
        )
    sx, sy = SIDE_VECTORS[camera_side]
    scores = []
    for yaw in candidates_rad:
        cx, cy = camera_dir_xy(yaw, camera_axis)
        scores.append(cx * sx + cy * sy)
    if abs(scores[0] - scores[1]) < _SIDE_TIE_EPS:
        return None  # 닫히는 축이 camera_side 와 나란해 어느 쪽도 바깥을 향하지 않는다
    return 0 if scores[0] > scores[1] else 1


def j6_in_range(j6_rad: float, j6_ref_rad: float, j6_range_rad: float) -> bool:
    """J6가 기준 각도 ± 범위 안인가 (D09 4.4의 2번, 제안 ±90°). 경계는 안으로 본다."""
    return abs(j6_rad - j6_ref_rad) <= j6_range_rad + 1e-12


def select_grasp_yaw(
    closing_yaw_rad: float,
    camera_side: str | None,
    camera_axis: str | None,
    j6_rad: Sequence[float | None] = (None, None),
    j6_ref_rad: float | None = None,
    j6_range_rad: float = math.pi / 2.0,
) -> YawChoice:
    """180° 차이 나는 두 후보 가운데 하나를 고른다 (D09 4.4).

    [순서] 1) camera_side 가 있으면 카메라가 바깥을 향하는 후보를 우선한다 (11/18 확정).
           2) 그 후보의 J6가 기준 각도 ± 범위 밖이면 다른 후보를 쓰고 note 에 남긴다 (제안).
           3) camera_side 가 None(상자 구멍)이면 J6가 기준 각도에 더 가까운 후보를 고른다.
    [호출] node.py 가 Pick·Place 를 시작할 때, reach.py 가 CheckReach 에서
    [인자] closing_yaw_rad: 손가락이 닫히는 방향 (rad). Pick 은 grasp_yaw,
                            Place 는 구멍 긴 축 + 90° (부르는 쪽이 더해서 넘긴다)
           j6_rad: 후보 0, 1의 IK 해에서 읽은 J6 (rad). 모르면 None
           j6_ref_rad: cell.yaml robot.j6_ref_deg (미정, D09 11절 8번). 모르면 None
           j6_range_rad: 허용 범위 (기본 90°)
    [반환] YawChoice. 두 후보 모두 J6 범위 밖이면 우선 후보를 j6_ok=False 로 돌려준다
           (부르는 쪽이 J6_RANGE 로 처리한다).
    [주의] J6 값이나 기준 각도를 모르면 J6 규칙은 건너뛴다. 그때 camera_side 도 없으면
           후보 0(받은 방향 그대로)을 고른다.
    """
    candidates = yaw_candidates(closing_yaw_rad)
    preferred = preferred_candidate(candidates, camera_side, camera_axis)

    def in_range(index: int) -> bool | None:
        """그 후보의 J6가 범위 안인가. 모르면 None."""
        if j6_ref_rad is None or j6_rad[index] is None:
            return None
        return j6_in_range(float(j6_rad[index]), j6_ref_rad, j6_range_rad)

    if preferred is not None:
        other = 1 - preferred
        if in_range(preferred) is False and in_range(other) is not False:
            note = f"우선 후보 {preferred}의 J6가 범위 밖이라 후보 {other}를 씀"
            return YawChoice(candidates[other], other, preferred, True, note)
        ok = in_range(preferred) is not False
        note = "camera_side 우선 후보" if ok else "두 후보 모두 J6 범위 밖"
        return YawChoice(candidates[preferred], preferred, preferred, ok, note)

    # camera_side 가 없다: J6가 기준 각도에 가까운 쪽 (D09 4.4의 3번)
    if j6_ref_rad is not None and j6_rad[0] is not None and j6_rad[1] is not None:
        dist = [abs(float(j6_rad[0]) - j6_ref_rad), abs(float(j6_rad[1]) - j6_ref_rad)]
        index = 0 if dist[0] <= dist[1] else 1
        ok = in_range(index) is not False
        note = "J6 기준 각도에 가까운 후보" if ok else "두 후보 모두 J6 범위 밖"
        return YawChoice(candidates[index], index, None, ok, note)
    for index in (0, 1):
        if in_range(index) is not False:
            return YawChoice(candidates[index], index, None, True, "J6 값을 몰라 가능한 후보를 씀")
    return YawChoice(candidates[0], 0, None, False, "두 후보 모두 J6 범위 밖")
