"""
==============================================================================
geometry.py
픽셀과 깊이를 base_link 좌표로 바꾸고, 평면·사각형 맞춤과 자세 변환을 한다 (D08 2.2).

p_base = T_base_cam · p_camera (D06 2.2). T_base_cam 은 영상 시각의 TF
(base_link → 손목 끝 링크 → camera_link → 광학 좌표계)이고 frame_source.py 가 구해 준다.
이 파일은 ROS 를 모르며 numpy 만 쓴다. 변환은 4×4 동차 변환 행렬로 다루고,
메시지로 내보낼 때만 node.py 가 Pose 로 바꾼다 (D06 2.3).

[순서] 1) median_depth    : 프레임 여러 장의 깊이를 픽셀마다 중앙값으로 합친다 (D08 2.3의 2)
       2) depth_to_points : 깊이 영상 → base_link 점 (H×W×3, 못 잰 픽셀은 NaN)
       3) project_bbox    : base_link 의 영역 → 영상의 관심 영역 (D08 4.2의 1)
       4) label_components, fit_plane, min_area_rect : 윗면 찾기와 맞춤 (D08 4.2의 3~5)
[사용] scene = Scene(depth_to_points(depth_m, intr, T_base_cam), hsv, intr, T_base_cam)
[근거] D08 2.2·2.3·4.2·4.3, D06 2.1~2.3 (좌표계와 단위), 시험 VT-3
[!] 길이는 m, 각도는 rad 만 쓴다. mm·도 변환은 config.py 가 읽을 때 한 번만 한다.
[설계서와의 차이]
    1) 최소 면적 사각형과 덩어리 나누기를 numpy 로 직접 구현했다. OpenCV 가 없는 PC에서도
       판단 모듈을 pytest 로 시험하려는 것이다. 덩어리 나누기는 OpenCV 가 있으면 그것을 쓴다.
    2) 최소 면적 사각형은 각도를 0.5도씩 돌려 찾고 0.05도로 다듬는다 (목표 ±3도, D08 7.1).
==============================================================================
"""

from __future__ import annotations

import math
import warnings

# dataclass: 필드 선언만으로 __init__ 등을 만들어 주는 데코레이터.
from dataclasses import dataclass
from typing import Any

import numpy as np

#: 평면을 맞추는 데 필요한 최소 점 수. 이보다 적으면 맞추지 않는다 (알고리즘 하한)
MIN_PLANE_POINTS = 10
#: 사각형을 맞출 때 처음 훑는 각도 간격 (rad). 0.5도
_RECT_COARSE_STEP = math.radians(0.5)
#: 다듬을 때의 각도 간격 (rad). 0.05도
_RECT_FINE_STEP = math.radians(0.05)
#: 사각형으로 인정하는 가장 짧은 변 (m). 이보다 짧으면 점이 한 줄로 선 것으로 본다
_RECT_MIN_SIDE = 1e-6


def _cv2() -> Any:
    """OpenCV 를 쓸 수 있으면 모듈을, 없으면 None 을 돌려준다.

    [주의] 파일 맨 위에서 import 하지 않는다. OpenCV 가 없는 PC에서도 이 파일을
           import 할 수 있어야 pytest 가 돈다.
    """
    try:
        import cv2
    except ImportError:
        return None
    return cv2


# ---------------- 자료형 ----------------
@dataclass(frozen=True)
class Intrinsics:
    """핀홀 카메라 내부 값 (camera_info 의 K와 영상 크기)."""

    #: 초점 거리 (픽셀)
    fx: float
    fy: float
    #: 주점 (픽셀)
    cx: float
    cy: float
    #: 영상 크기 (픽셀)
    width: int
    height: int


@dataclass(frozen=True)
class Pose3:
    """자세 하나. geometry_msgs/Pose 와 같은 내용이다 (위치 m, 방향 쿼터니언)."""

    #: 위치 (x, y, z), m
    position: tuple[float, float, float]
    #: 방향 쿼터니언 (x, y, z, w)
    quat_xyzw: tuple[float, float, float, float]


@dataclass(frozen=True)
class Roi:
    """영상 안의 관심 영역. 픽셀 [v0:v1, u0:u1] 이다 (끝은 포함하지 않음)."""

    u0: int
    v0: int
    u1: int
    v1: int
    #: 영역 가운데 화면 안에 들어온 비율 (0 ~ 1). EstimateStock 이 쓴다 (D08 5.3)
    visible_ratio: float

    # @property: 괄호 없이 값처럼 읽는 함수. roi.empty 로 쓴다.
    @property
    def empty(self) -> bool:
        """화면 안에 들어온 픽셀이 하나도 없는지."""
        return self.u1 <= self.u0 or self.v1 <= self.v0


@dataclass(frozen=True)
class RectFit:
    """XY 평면에서 맞춘 최소 면적 사각형 (D08 4.2의 4)."""

    #: 중심 (x, y), m
    center_xy: tuple[float, float]
    #: 긴 변과 짧은 변 (m)
    long_m: float
    short_m: float
    #: 긴 변의 방향 (rad). 범위 -π/2 초과 ~ +π/2 이하. 짧은 축은 이 값에 π/2 를 더한다
    long_angle: float

    @property
    def area(self) -> float:
        """사각형 넓이 (m²)."""
        return self.long_m * self.short_m


@dataclass
class Scene:
    """한 번의 관찰. 서비스 처리에 필요한 영상 자료를 한 묶음으로 든다."""

    #: base_link 점 (H, W, 3) float32, m. 깊이를 못 잰 픽셀은 NaN
    points: np.ndarray
    #: OpenCV HSV 영상 (H, W, 3) uint8. points 와 픽셀이 맞는다 (깊이를 컬러에 맞췄으므로)
    hsv: np.ndarray
    #: 카메라 내부 값
    intr: Intrinsics
    #: base_link 에서 본 카메라 광학 좌표계 (4×4)
    T_base_cam: np.ndarray

    @property
    def valid(self) -> np.ndarray:
        """깊이를 잰 픽셀 (H, W) bool."""
        return np.isfinite(self.points[..., 2])


# ---------------- 각도와 회전 ----------------
def wrap_half_pi(angle: float) -> float:
    """각도를 -π/2 초과 ~ +π/2 이하로 맞춘다. 축의 방향은 180도 돌려도 같기 때문이다.

    [호출] grasp_yaw 와 구멍 yaw 를 만들 때 (D07 2절 '잡는 방향')
    """
    wrapped = (angle + math.pi / 2.0) % math.pi - math.pi / 2.0
    # 나머지 연산은 -π/2 를 돌려주므로 +π/2 로 옮겨 범위를 한쪽만 닫는다
    return wrapped + math.pi if wrapped <= -math.pi / 2.0 + 1e-12 else wrapped


def axis_angle_diff(a: float, b: float) -> float:
    """두 축 방향의 차이 (rad, 0 ~ π/2). 180도 차이는 같은 축으로 본다."""
    return abs(wrap_half_pi(a - b))


def rot_z(yaw: float) -> np.ndarray:
    """z축 둘레로 yaw(rad)만큼 도는 3×3 회전 행렬."""
    c, s = math.cos(yaw), math.sin(yaw)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def quat_to_matrix(quat_xyzw: tuple[float, float, float, float]) -> np.ndarray:
    """쿼터니언 (x, y, z, w) → 3×3 회전 행렬. 크기가 1이 아니어도 맞춰서 쓴다."""
    q = np.asarray(quat_xyzw, dtype=float)
    x, y, z, w = q / np.linalg.norm(q)
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def matrix_to_quat(rotation: np.ndarray) -> tuple[float, float, float, float]:
    """3×3 회전 행렬 → 쿼터니언 (x, y, z, w). w 가 0 이상인 쪽을 돌려준다."""
    m = np.asarray(rotation, dtype=float)
    trace = m[0, 0] + m[1, 1] + m[2, 2]
    if trace > 0:
        s = 2.0 * math.sqrt(trace + 1.0)
        w, x, y, z = (
            0.25 * s,
            (m[2, 1] - m[1, 2]) / s,
            (m[0, 2] - m[2, 0]) / s,
            (m[1, 0] - m[0, 1]) / s,
        )
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = 2.0 * math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2])
        w, x, y, z = (
            (m[2, 1] - m[1, 2]) / s,
            0.25 * s,
            (m[0, 1] + m[1, 0]) / s,
            (m[0, 2] + m[2, 0]) / s,
        )
    elif m[1, 1] > m[2, 2]:
        s = 2.0 * math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2])
        w, x, y, z = (
            (m[0, 2] - m[2, 0]) / s,
            (m[0, 1] + m[1, 0]) / s,
            0.25 * s,
            (m[1, 2] + m[2, 1]) / s,
        )
    else:
        s = 2.0 * math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1])
        w, x, y, z = (
            (m[1, 0] - m[0, 1]) / s,
            (m[0, 2] + m[2, 0]) / s,
            (m[1, 2] + m[2, 1]) / s,
            0.25 * s,
        )
    if w < 0:
        x, y, z, w = -x, -y, -z, -w
    return float(x), float(y), float(z), float(w)


def rotation_angle(rot_a: np.ndarray, rot_b: np.ndarray) -> float:
    """두 회전 사이의 각도 (rad, 0 ~ π). 상자가 움직였는지 볼 때 쓴다 (D08 5.5)."""
    cos = (np.trace(np.asarray(rot_a).T @ np.asarray(rot_b)) - 1.0) / 2.0
    return float(math.acos(min(1.0, max(-1.0, cos))))


def yaw_of(rotation: np.ndarray) -> float:
    """회전 행렬의 x축이 base XY 평면에서 가리키는 방향 (rad)."""
    return float(math.atan2(rotation[1, 0], rotation[0, 0]))


# ---------------- 동차 변환 (D06 2.2) ----------------
def make_transform(rotation: np.ndarray, translation: np.ndarray) -> np.ndarray:
    """3×3 회전과 위치로 4×4 동차 변환 행렬을 만든다."""
    t = np.eye(4)
    t[:3, :3] = rotation
    t[:3, 3] = np.asarray(translation, dtype=float).reshape(3)
    return t


def transform_from_quat(
    translation: tuple[float, float, float], quat_xyzw: tuple[float, float, float, float]
) -> np.ndarray:
    """위치와 쿼터니언으로 4×4 변환을 만든다 (TF 메시지와 hand_eye.yaml 값에 쓴다)."""
    return make_transform(quat_to_matrix(quat_xyzw), np.asarray(translation, dtype=float))


def invert_transform(transform: np.ndarray) -> np.ndarray:
    """4×4 강체 변환의 역변환. T_a_b → T_b_a."""
    rot = transform[:3, :3]
    inv = np.eye(4)
    inv[:3, :3] = rot.T
    inv[:3, 3] = -rot.T @ transform[:3, 3]
    return inv


def transform_points(transform: np.ndarray, points: np.ndarray) -> np.ndarray:
    """점 (..., 3)을 다른 좌표계로 옮긴다. NaN 은 NaN 으로 남는다.

    [인자] transform: T_a_b (4×4), points: b 좌표계의 점
    [반환] a 좌표계의 점. 모양과 dtype 은 points 와 같다
    """
    pts = np.asarray(points)
    rot = transform[:3, :3].astype(pts.dtype if pts.dtype.kind == "f" else float)
    trans = transform[:3, 3].astype(rot.dtype)
    return pts @ rot.T + trans


def pose_from_matrix(transform: np.ndarray) -> Pose3:
    """4×4 변환 → Pose3 (메시지로 내보내기 직전에 쓴다)."""
    x, y, z = (float(v) for v in transform[:3, 3])
    return Pose3((x, y, z), matrix_to_quat(transform[:3, :3]))


def pose_xyz_yaw(x: float, y: float, z: float, yaw: float) -> Pose3:
    """위치와 z축 둘레 회전만으로 자세를 만든다. z는 위, x는 yaw 방향이다 (D06 2.1 top_pose)."""
    return Pose3((float(x), float(y), float(z)), matrix_to_quat(rot_z(yaw)))


# ---------------- 깊이 → 점 (D08 2.3, 4.2) ----------------
def median_depth(frames: list[np.ndarray]) -> np.ndarray:
    """깊이 영상 여러 장을 픽셀마다 중앙값으로 합친다. 0(측정 실패)은 빼고 센다.

    [호출] frame_source.py 가 프레임 n_frames 장을 모은 뒤 (D08 2.3의 2)
    [인자] frames: (H, W) 깊이 영상 목록 (m). 0 이하나 NaN 은 측정 실패
    [반환] (H, W) float32. 모든 장에서 실패한 픽셀은 0
    """
    stack = np.stack([np.asarray(f, dtype=np.float32) for f in frames])
    stack[~(stack > 0)] = np.nan
    # with: 블록 안에서만 경고 설정을 바꾼다. 모든 장이 NaN 인 픽셀의 경고를 끈다.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        merged = np.nanmedian(stack, axis=0)
    return np.nan_to_num(merged, nan=0.0).astype(np.float32)


def depth_to_points(depth_m: np.ndarray, intr: Intrinsics, t_base_cam: np.ndarray) -> np.ndarray:
    """깊이 영상을 base_link 점으로 바꾼다 (D08 4.2의 2).

    [인자] depth_m: (H, W) 광학 좌표계 z 거리 (m). 0 이하는 측정 실패
           t_base_cam: base_link 에서 본 광학 좌표계 (z 앞, x 오른쪽, y 아래, D06 2.1)
    [반환] (H, W, 3) float32. 측정 실패 픽셀은 NaN
    """
    depth = np.asarray(depth_m, dtype=np.float32)
    height, width = depth.shape
    z = np.where(depth > 0, depth, np.nan)
    u = np.arange(width, dtype=np.float32)[None, :]
    v = np.arange(height, dtype=np.float32)[:, None]
    cam = np.stack([(u - intr.cx) / intr.fx * z, (v - intr.cy) / intr.fy * z, z], axis=-1)
    return transform_points(t_base_cam, cam).astype(np.float32)


def project_points(points_base: np.ndarray, intr: Intrinsics, t_cam_base: np.ndarray) -> np.ndarray:
    """base_link 점 (N, 3)을 픽셀 (N, 2)로 투영한다. 카메라 뒤의 점은 NaN."""
    cam = transform_points(t_cam_base, np.asarray(points_base, dtype=float).reshape(-1, 3))
    z = np.where(cam[:, 2] > 1e-6, cam[:, 2], np.nan)
    return np.stack([cam[:, 0] / z * intr.fx + intr.cx, cam[:, 1] / z * intr.fy + intr.cy], axis=1)


def project_bbox(corners_base: np.ndarray, intr: Intrinsics, t_cam_base: np.ndarray) -> Roi:
    """base_link 의 꼭짓점들을 투영해 그 점들을 감싸는 픽셀 사각형을 구한다.

    [호출] 자리나 구멍의 영역을 영상의 관심 영역으로 바꿀 때 (D08 4.2의 1)
    [반환] 화면 안으로 자른 Roi. visible_ratio 는 자르기 전 넓이에 대한 비율이다.
           꼭짓점이 하나라도 카메라 뒤에 있으면 빈 Roi(visible_ratio 0)
    """
    px = project_points(corners_base, intr, t_cam_base)
    if not np.all(np.isfinite(px)):
        return Roi(0, 0, 0, 0, 0.0)
    u_min, v_min = np.floor(px.min(axis=0))
    u_max, v_max = np.ceil(px.max(axis=0)) + 1
    full_area = max(1.0, float((u_max - u_min) * (v_max - v_min)))
    u0, v0 = int(max(0, u_min)), int(max(0, v_min))
    u1, v1 = int(min(intr.width, u_max)), int(min(intr.height, v_max))
    if u1 <= u0 or v1 <= v0:
        return Roi(0, 0, 0, 0, 0.0)
    return Roi(u0, v0, u1, v1, float((u1 - u0) * (v1 - v0)) / full_area)


def square_prism(
    center_xy: tuple[float, float], half: float, z_low: float, z_high: float
) -> np.ndarray:
    """base 축에 나란한 정사각 기둥의 꼭짓점 8개 (8, 3)를 만든다.

    [주의] 바닥 높이와 가장 높은 더미 높이를 함께 넣는다. 비스듬히 볼 때 높은 더미의
           윗면이 영상에서 옆으로 밀려 보여도 관심 영역 안에 들어오게 하려는 것이다.
    """
    cx, cy = center_xy
    corners = [
        (cx + sx * half, cy + sy * half, z)
        for z in (z_low, z_high)
        for sx in (-1.0, 1.0)
        for sy in (-1.0, 1.0)
    ]
    return np.array(corners, dtype=float)


# ---------------- 마스크 다루기 (D08 4.1, 4.2의 3) ----------------
def erode(mask: np.ndarray, px: int) -> np.ndarray:
    """마스크를 가장자리에서 px 픽셀만큼 줄인다 (십자 모양, 영상 바깥은 False 로 본다).

    [호출] 색을 보기 전에 윗면의 모서리와 그림자를 뺄 때 (D08 4.1)
    """
    out = np.asarray(mask, dtype=bool).copy()
    for _ in range(max(0, int(px))):
        padded = np.pad(out, 1, constant_values=False)
        out = (
            padded[1:-1, 1:-1]
            & padded[:-2, 1:-1]
            & padded[2:, 1:-1]
            & padded[1:-1, :-2]
            & padded[1:-1, 2:]
        )
    return out


def _label_pure(mask: np.ndarray) -> tuple[np.ndarray, int]:
    """OpenCV 없이 4방향으로 이어진 덩어리에 번호를 붙인다 (깊이 우선 탐색)."""
    height, width = mask.shape
    labels = np.zeros((height, width), dtype=np.int32)
    count = 0
    rows, cols = np.nonzero(mask)
    for r0, c0 in zip(rows.tolist(), cols.tolist(), strict=True):
        if labels[r0, c0]:
            continue
        count += 1
        labels[r0, c0] = count
        stack = [(r0, c0)]
        while stack:
            r, c = stack.pop()
            for nr, nc in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
                if 0 <= nr < height and 0 <= nc < width and mask[nr, nc] and not labels[nr, nc]:
                    labels[nr, nc] = count
                    stack.append((nr, nc))
    return labels, count


def label_components(mask: np.ndarray, use_cv: bool = True) -> tuple[np.ndarray, int]:
    """마스크에서 4방향으로 이어진 덩어리마다 1부터 번호를 붙인다.

    [인자] use_cv: OpenCV 가 있으면 쓸지. 시험에서는 False 로 순수 구현을 확인한다
    [반환] (번호 영상 int32, 덩어리 수). 배경은 0
    """
    mask = np.asarray(mask, dtype=bool)
    cv2 = _cv2() if use_cv else None
    if cv2 is not None:
        count, labels = cv2.connectedComponents(mask.astype(np.uint8), connectivity=4)
        return labels.astype(np.int32), int(count) - 1
    return _label_pure(mask)


def largest_component(mask: np.ndarray, use_cv: bool = True) -> np.ndarray:
    """가장 큰 덩어리만 남긴 마스크를 돌려준다 (D08 4.2의 3). 덩어리가 없으면 모두 False."""
    labels, count = label_components(mask, use_cv)
    if count == 0:
        return np.zeros(np.asarray(mask).shape, dtype=bool)
    sizes = np.bincount(labels.ravel())[1:]
    return labels == (int(sizes.argmax()) + 1)


# ---------------- 평면과 사각형 맞춤 (D08 4.2의 4·5) ----------------
def fit_plane(points: np.ndarray) -> tuple[np.ndarray, np.ndarray] | None:
    """점들에 평면을 맞춘다 (최소 제곱).

    [인자] points: (N, 3). NaN 이 없어야 한다
    [반환] (평면 위의 한 점 = 무게중심, 단위 법선). 법선은 z 가 0 이상인 쪽.
           점이 MIN_PLANE_POINTS 보다 적으면 None
    """
    pts = np.asarray(points, dtype=float).reshape(-1, 3)
    if pts.shape[0] < MIN_PLANE_POINTS:
        return None
    centroid = pts.mean(axis=0)
    # 공분산 행렬의 가장 작은 고유값 방향이 법선이다 (점이 많아도 3×3 계산이라 빠르다)
    _, vectors = np.linalg.eigh(np.cov((pts - centroid).T))
    normal = vectors[:, 0]
    if normal[2] < 0:
        normal = -normal
    return centroid, normal / np.linalg.norm(normal)


def tilt_from_normal(normal: np.ndarray) -> float:
    """법선이 수직(base z)에서 기운 각도 (rad, 0 ~ π/2). D08 4.3 '기울기'."""
    return float(math.acos(min(1.0, abs(float(normal[2])))))


def _extents(xy: np.ndarray, angles: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """각 방향으로 점들을 투영했을 때의 (최솟값, 최댓값)을 구한다. 메모리를 아끼려 나눠 계산한다."""
    lows = np.empty(len(angles))
    highs = np.empty(len(angles))
    chunk = 32
    for start in range(0, len(angles), chunk):
        part = angles[start : start + chunk]
        proj = np.cos(part)[:, None] * xy[None, :, 0] + np.sin(part)[:, None] * xy[None, :, 1]
        lows[start : start + chunk] = proj.min(axis=1)
        highs[start : start + chunk] = proj.max(axis=1)
    return lows, highs


def min_area_rect(xy: np.ndarray) -> RectFit | None:
    """XY 점들을 감싸는 최소 면적 사각형을 맞춘다 (D08 4.2의 4).

    [호출] block_analyzer.analyze_top (윗면 점), stock·inspector (덩어리 크기)
    [인자] xy: (N, 2), m
    [반환] RectFit. 점이 3개보다 적거나 넓이가 0이면 None
    [주의] 가장 바깥 점으로 맞추므로, 먼저 largest_component 로 떨어진 점을 뺀 뒤 부른다.
    """
    pts = np.asarray(xy, dtype=float).reshape(-1, 2)
    if pts.shape[0] < 3:
        return None

    def search(angles: np.ndarray) -> tuple[float, float, float, float, float]:
        """각도 후보마다 넓이를 구해 가장 작은 것의 (각도, 폭, 높이, 중심 a, 중심 b)를 돌려준다."""
        lo_a, hi_a = _extents(pts, angles)
        lo_b, hi_b = _extents(pts, angles + math.pi / 2.0)
        k = int(((hi_a - lo_a) * (hi_b - lo_b)).argmin())
        return (
            float(angles[k]),
            float(hi_a[k] - lo_a[k]),
            float(hi_b[k] - lo_b[k]),
            float((hi_a[k] + lo_a[k]) / 2.0),
            float((hi_b[k] + lo_b[k]) / 2.0),
        )

    # 1) 0 ~ 90도를 0.5도씩 훑고  2) 가장 좋은 각도 둘레를 0.05도로 다듬는다
    coarse = search(np.arange(0.0, math.pi / 2.0, _RECT_COARSE_STEP))
    fine = np.arange(-_RECT_COARSE_STEP, _RECT_COARSE_STEP + 1e-9, _RECT_FINE_STEP)
    theta, size_a, size_b, mid_a, mid_b = search(coarse[0] + fine)
    if min(size_a, size_b) <= _RECT_MIN_SIDE:
        return None  # 점이 한 줄로 서 있다
    cos, sin = math.cos(theta), math.sin(theta)
    center = (mid_a * cos - mid_b * sin, mid_a * sin + mid_b * cos)
    if size_a >= size_b:
        return RectFit(center, size_a, size_b, wrap_half_pi(theta))
    return RectFit(center, size_b, size_a, wrap_half_pi(theta + math.pi / 2.0))


def rect_coords(xy: np.ndarray, center_xy: tuple[float, float], axis_angle: float) -> np.ndarray:
    """XY 점을 '중심이 원점이고 첫 축이 axis_angle 방향'인 좌표로 옮긴다.

    [반환] (..., 2). [..., 0]은 axis_angle 방향, [..., 1]은 그와 직각 방향의 거리 (m)
    [주의] NaN 은 NaN 으로 남는다. 비교(<, <=)는 NaN 에서 False 가 되므로 그대로 쓸 수 있다.
    """
    d = np.asarray(xy, dtype=float) - np.asarray(center_xy, dtype=float)
    cos, sin = math.cos(axis_angle), math.sin(axis_angle)
    return np.stack(
        [d[..., 0] * cos + d[..., 1] * sin, -d[..., 0] * sin + d[..., 1] * cos], axis=-1
    )


def pixel_area(points: np.ndarray, mask: np.ndarray) -> float:
    """마스크 안 점들이 덮는 넓이를 어림한다 (m²): 점 수 × 이웃 픽셀 사이 거리의 곱.

    [호출] confidence 의 '윗면 점 면적 ÷ 사각형 면적'을 구할 때 (D08 4.3)
    """
    mask = np.asarray(mask, dtype=bool)
    count = int(mask.sum())
    if count < 4:
        return 0.0
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        pair_u = mask[:, 1:] & mask[:, :-1]
        pair_v = mask[1:, :] & mask[:-1, :]
        step_u = np.linalg.norm(points[:, 1:, :2] - points[:, :-1, :2], axis=-1)[pair_u]
        step_v = np.linalg.norm(points[1:, :, :2] - points[:-1, :, :2], axis=-1)[pair_v]
    if step_u.size == 0 or step_v.size == 0:
        return 0.0
    return float(count * np.median(step_u) * np.median(step_v))
