"""
==============================================================================
geometry.py (kitting_vision)
픽셀과 깊이 → 카메라 좌표 → base_link 좌표, 평면 맞춤, 자세 변환을 맡는다.

판정 모듈(block_analyzer·marker·stock·inspector)은 모두 이 파일의 함수로 좌표를 바꾼다.
좌표를 바꾸는 코드가 여러 곳에 흩어지면 한 곳만 고쳐 결과가 어긋나기 쉬워서 한데 모았다.

[단계] 1단계 (공통 기반). frame_source.py 가 만든 FrameBundle 을 판정 모듈에 넘긴다.
[좌표] (D06 2.1, 2.2)
  카메라 광학 좌표계 (camera_color_optical_frame): x 오른쪽, y 아래, z 앞(보는 방향). 단위 m
  base_link: 로봇 바닥. z 위. 모든 결과는 이 좌표계로 돌려준다
  FrameBundle.base_from_camera 는 '카메라 점을 base_link 점으로 바꾸는 변환'이다
  (TF 로 말하면 base_link → 광학 좌표계, frame_source.py 가 lookup_transform 으로 얻음).
[사용]
  points = bundle.points_base()         # (H, W, 3), 깊이가 빈 픽셀은 nan
  uv, front = project_base_points(bundle, points)
  plane = fit_plane(points)             # 법선은 늘 +z 쪽
[근거] D08 2.2 (geometry.py), D08 4.2 (윗면 점, 평면 맞춤), D08 6절 (마커 자세), D06 2.1·2.2
[!] rclpy 를 import 하지 않는다. 로봇·카메라 없이 pytest 로 시험하기 위해서다 (D08 2.2).
[!] 이 파일의 길이는 모두 m, 각도는 모두 rad 이다 (config.py 가 읽을 때 한 번 바꿈).
[주의] 렌즈 왜곡은 픽셀 → 점 변환에서 무시한다. D435 컬러의 camera_info D 는 0 에 가깝고,
       깊이는 이미 컬러에 맞춰 나온다 (align_depth). 마커 자세(solvePnP)에는 D 를 넘긴다
       (marker.py).
[설계서와의 차이] FrameBundle(영상 한 묶음)은 D08 2.2 에서 frame_source.py 의 일이지만, 판정 모듈이
       rclpy 없이 import 할 수 있도록 자료형만 이 파일에 두었다 (제안). 묶음을 만드는 일은
       여전히 frame_source.py 가 한다.
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  np.ndarray: NumPy 의 n차원 배열(n-dimensional array). 같은 자료형 숫자를 표처럼 칸마다 담는다
  np: 배열 계산 패키지 NumPy 를 부르는 관례 별명 (import numpy as np)
  (H, W), (N, 3): 배열 모양. H 세로 픽셀 수, W 가로 픽셀 수, N·M 개수, 3 은 x·y·z 세 성분
  (..., 3): 앞쪽 모양은 무엇이든 되고 마지막 차원만 3 인 배열
  dtype: 배열 칸의 자료형(data type). 이름 끝 숫자는 비트 수 (uint8 은 8비트)
  uint, int, float: dtype 이름. 부호 없는 정수(uint8 은 0~255), 정수, 실수
  nan: 값 없음 표시(not a number). 깊이가 빈 픽셀처럼 잴 수 없는 칸
  isfinite: nan 이나 무한대가 아닌 보통 숫자인지 (is finite)
  np.linalg: 선형대수(linear algebra) 함수 모음. norm 벡터 길이, svd 특이값 분해
  lexsort: 여러 열을 사전 순서(lexicographic)로 정렬한 번호를 돌려준다
  np.eye: 단위 행렬(identity matrix). 대각선만 1 이다
  np.errstate: 0 으로 나누기 같은 계산 경고를 잠시 끈다 (error state)
  ravel: 여러 차원 배열을 한 줄로 편다
  cv2: 영상 처리 패키지 OpenCV 의 Python 모듈 이름 (판 번호와 상관없이 cv2)
  minAreaRect: 점들을 감싸는 가장 작은 회전 사각형. boxPoints 는 그 네 꼭짓점
  PnP: 점 n 개의 3차원 위치와 영상 위치로 카메라 자세를 구하는 문제 (Perspective-n-Point)
  atan2: 두 성분 (y, x) 로 구하는 각도 (−π ~ π)
  math.remainder: 가장 가까운 배수를 뺀 나머지. 각도를 −π ~ π 로 접는 데 쓴다
  x, y, z: 3차원 좌표 성분 (m). 어느 좌표계인지는 변수 이름이나 주석에 적었다
  u, v: 2차원 좌표 성분. 영상에서는 픽셀 열·행 번호, 높이 지도에서는 지도 가로·세로 (m)
  qx, qy, qz, qw (xyzw): 쿼터니언(quaternion, 사원수) 성분. 회전을 숫자 4개로, w 가 실수부
  fx, fy, cx, cy: 카메라 내부 파라미터. 초점 거리와 영상 중심점(주점)의 x·y 값 (픽셀)
  K: 카메라 행렬(camera matrix). fx, fy, cx, cy 를 담은 3×3 (camera_info 의 k 필드)
  D: 렌즈 왜곡 계수(distortion coefficients) (camera_info 의 d 필드)
  yaw: z 축(위쪽) 둘레 회전각 (rad). 위에서 내려다볼 때 반시계 방향이 +
  Plane.d: 평면 식 n·p = d 의 상수항 (수식 기호라 한 글자로 둔다)
  BGR, RGB: 픽셀 색을 담는 순서. BGR 파랑·초록·빨강(OpenCV 기본), RGB 빨강·초록·파랑
  rclpy: ROS 2 의 Python 클라이언트 라이브러리 (ROS Client Library for Python)
  TF: ROS 2 의 좌표 변환(transform) 체계. 좌표계 사이 자세를 /tf, /tf_static 으로 나눈다
  RMS: 제곱 평균 제곱근(root mean square). 여러 오차를 크기 하나로 나타낸다
  이름 끝 단위: _m 미터, _m2 제곱미터, _s 초
  _: 받기만 하고 쓰지 않는 값 자리 (Python 관례)
  cls: classmethod 가 받는 클래스 자신 (Python 관례 이름. 보통 메서드의 self 와 같은 자리)
  타입 힌트: Sequence 순서 있는 묶음(list, tuple)
==============================================================================
"""

from __future__ import annotations

import math

# dataclass: 필드 선언만으로 __init__ 등을 만들어 주는 데코레이터 (config.py 와 같음)
from dataclasses import dataclass, field
from typing import Sequence

import cv2
import numpy as np

#: 평면 맞춤에 필요한 최소 점 수 (제안, 코드 상수). 이보다 적으면 평면을 믿지 않는다
MIN_PLANE_POINTS = 10
#: 평면 맞춤에 쓰는 최대 점 수 (제안, 코드 상수). 많으면 고르게 솎아 시간을 줄인다
MAX_PLANE_POINTS = 4000


# ---------------- 카메라 내부 파라미터 ----------------
@dataclass(frozen=True)
class Intrinsics:
    """camera_info 의 내부 파라미터 (컬러 카메라, 픽셀 단위)."""

    #: 초점 거리 x, y (픽셀). camera_info K[0], K[4]
    fx: float
    fy: float
    #: 주점 x, y (픽셀). camera_info K[2], K[5]
    cx: float
    cy: float
    #: 영상 크기 (픽셀)
    width: int
    height: int
    #: 왜곡 계수 camera_info D. solvePnP 에만 쓴다. 비면 왜곡 없음
    distortion: tuple[float, ...] = ()

    @classmethod
    def from_camera_matrix(
        cls,
        camera_matrix: Sequence[float],
        width: int,
        height: int,
        distortion: Sequence[float] = (),
    ) -> Intrinsics:
        """camera_info 의 K(9개, 행 우선)로 만든다.

        @classmethod: 객체 없이 클래스 이름으로 부르는 생성 함수
        (Intrinsics.from_camera_matrix(...)).
        [예외] K 가 9개가 아니거나 초점 거리가 0 이하이면 ValueError
        """
        if len(camera_matrix) != 9:
            raise ValueError(f"K 는 9개여야 합니다 (지금 {len(camera_matrix)}개)")
        if camera_matrix[0] <= 0.0 or camera_matrix[4] <= 0.0:
            raise ValueError(
                "camera_info K 의 초점 거리가 0 입니다 (드라이버가 아직 보정값을 안 냄)"
            )
        return cls(
            float(camera_matrix[0]),
            float(camera_matrix[4]),
            float(camera_matrix[2]),
            float(camera_matrix[5]),
            int(width),
            int(height),
            tuple(float(coefficient) for coefficient in distortion),
        )

    def matrix(self) -> np.ndarray:
        """3×3 행렬 K (OpenCV 함수에 넘길 때)."""
        return np.array(
            [[self.fx, 0.0, self.cx], [0.0, self.fy, self.cy], [0.0, 0.0, 1.0]], dtype=np.float64
        )

    def distortion_array(self) -> np.ndarray:
        """왜곡 계수 배열. 비어 있으면 0 다섯 개 (OpenCV 기본 모델)."""
        return np.array(self.distortion if self.distortion else (0.0,) * 5, dtype=np.float64)


# ---------------- 강체 변환 (회전 + 이동) ----------------
@dataclass(frozen=True)
class RigidTransform:
    """점 p 를 R·p + t 로 옮기는 변환. R 은 회전 행렬(rotation), t 는 이동(translation).

    'a_from_b' 이름이면 b 좌표의 점을 a 좌표로 바꾼다.
    """

    #: 회전 행렬 3×3
    rotation: np.ndarray
    #: 이동 [x, y, z] (m)
    translation: np.ndarray

    @staticmethod
    def identity() -> RigidTransform:
        """아무것도 바꾸지 않는 변환 (시험용).

        @staticmethod: self 없이 부르는 함수 (RigidTransform.identity()).
        """
        return RigidTransform(np.eye(3), np.zeros(3))

    @staticmethod
    def from_quaternion(
        translation: Sequence[float], quaternion_xyzw: Sequence[float]
    ) -> RigidTransform:
        """TF 처럼 이동과 쿼터니언 [x, y, z, w] 으로 만든다."""
        return RigidTransform(
            quaternion_to_matrix(quaternion_xyzw), np.asarray(translation, dtype=np.float64)
        )

    @staticmethod
    def from_yaw(x: float, y: float, z: float, yaw: float) -> RigidTransform:
        """z축 회전(yaw)만 있는 변환. 상자 좌표계(상자가 평평히 놓임)에 쓴다."""
        cos_yaw, sin_yaw = math.cos(yaw), math.sin(yaw)
        rotation = np.array([[cos_yaw, -sin_yaw, 0.0], [sin_yaw, cos_yaw, 0.0], [0.0, 0.0, 1.0]])
        return RigidTransform(rotation, np.array([x, y, z], dtype=np.float64))

    def apply(self, points: np.ndarray) -> np.ndarray:
        """점들 (..., 3) 을 옮긴다. nan 점은 nan 그대로 남는다.

        [!] '@' 는 행렬 곱이다. 점이 행마다 있으므로 R 의 전치(.T)를 오른쪽에 곱한다.
        """
        point_array = np.asarray(points, dtype=np.float64)
        return point_array @ self.rotation.T + self.translation

    def rotate(self, vectors: np.ndarray) -> np.ndarray:
        """방향 벡터 (..., 3) 를 돌리기만 한다 (이동 없음)."""
        return np.asarray(vectors, dtype=np.float64) @ self.rotation.T

    def inverse(self) -> RigidTransform:
        """반대 방향 변환. 회전 행렬의 역행렬은 전치다."""
        rotation_inverse = self.rotation.T
        return RigidTransform(rotation_inverse, -(rotation_inverse @ self.translation))

    def compose(self, other: RigidTransform) -> RigidTransform:
        """self ∘ other: other 를 먼저 적용하고 self 를 적용하는 변환.

        예: base_from_box = base_from_camera.compose(camera_from_box)
        """
        return RigidTransform(
            self.rotation @ other.rotation, self.rotation @ other.translation + self.translation
        )

    def quaternion_xyzw(self) -> tuple[float, float, float, float]:
        """회전을 쿼터니언 [x, y, z, w] 로."""
        return matrix_to_quaternion(self.rotation)

    def yaw(self) -> float:
        """x축을 base XY 평면에 내린 방향의 각 (rad, −π ~ π)."""
        return math.atan2(self.rotation[1, 0], self.rotation[0, 0])


@dataclass(frozen=True)
class PlanarPose:
    """위치와 z축 회전(yaw)만 있는 자세 (base_link). 블록 윗면, 상자, 구멍에 쓴다.

    방향은 'z 는 위, x 는 yaw 방향'이다 (D08 4.3 top_pose: x = 짧은 축).
    """

    x: float
    y: float
    z: float
    #: rad
    yaw: float

    def quaternion_xyzw(self) -> tuple[float, float, float, float]:
        """z축 회전만 있는 쿼터니언."""
        return yaw_quaternion(self.yaw)

    def transform(self) -> RigidTransform:
        """이 자세를 '자세 좌표 → base_link' 변환으로."""
        return RigidTransform.from_yaw(self.x, self.y, self.z, self.yaw)


# ---------------- 회전 표현 바꾸기 ----------------
def quaternion_to_matrix(quaternion: Sequence[float]) -> np.ndarray:
    """쿼터니언 [x, y, z, w] → 회전 행렬 3×3. 크기가 1 이 아니어도 먼저 1 로 맞춘다."""
    x, y, z, w = (float(component) for component in quaternion)
    norm = math.sqrt(x * x + y * y + z * z + w * w)
    if norm == 0.0:
        raise ValueError("쿼터니언 크기가 0 입니다")
    x, y, z, w = x / norm, y / norm, z / norm, w / norm
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def matrix_to_quaternion(rotation: np.ndarray) -> tuple[float, float, float, float]:
    """회전 행렬 3×3 → 쿼터니언 [x, y, z, w] (w ≥ 0 쪽).

    대각 성분 중 가장 큰 쪽으로 나눠 계산한다 (180° 가까운 회전에서도 숫자가 안정적).
    """
    matrix = np.asarray(rotation, dtype=np.float64)
    trace = matrix[0, 0] + matrix[1, 1] + matrix[2, 2]
    if trace > 0.0:
        scale = math.sqrt(trace + 1.0) * 2.0
        w, x = 0.25 * scale, (matrix[2, 1] - matrix[1, 2]) / scale
        y, z = (matrix[0, 2] - matrix[2, 0]) / scale, (matrix[1, 0] - matrix[0, 1]) / scale
    elif matrix[0, 0] > matrix[1, 1] and matrix[0, 0] > matrix[2, 2]:
        scale = math.sqrt(1.0 + matrix[0, 0] - matrix[1, 1] - matrix[2, 2]) * 2.0
        w, x = (matrix[2, 1] - matrix[1, 2]) / scale, 0.25 * scale
        y, z = (matrix[0, 1] + matrix[1, 0]) / scale, (matrix[0, 2] + matrix[2, 0]) / scale
    elif matrix[1, 1] > matrix[2, 2]:
        scale = math.sqrt(1.0 + matrix[1, 1] - matrix[0, 0] - matrix[2, 2]) * 2.0
        w, x = (matrix[0, 2] - matrix[2, 0]) / scale, (matrix[0, 1] + matrix[1, 0]) / scale
        y, z = 0.25 * scale, (matrix[1, 2] + matrix[2, 1]) / scale
    else:
        scale = math.sqrt(1.0 + matrix[2, 2] - matrix[0, 0] - matrix[1, 1]) * 2.0
        w, x = (matrix[1, 0] - matrix[0, 1]) / scale, (matrix[0, 2] + matrix[2, 0]) / scale
        y, z = (matrix[1, 2] + matrix[2, 1]) / scale, 0.25 * scale
    if w < 0.0:
        x, y, z, w = -x, -y, -z, -w
    return (float(x), float(y), float(z), float(w))


def yaw_quaternion(yaw: float) -> tuple[float, float, float, float]:
    """z축 회전 yaw(rad) 의 쿼터니언 [x, y, z, w]."""
    return (0.0, 0.0, math.sin(yaw / 2.0), math.cos(yaw / 2.0))


def wrap_pi(angle: float) -> float:
    """각을 −π ~ π 로."""
    return math.remainder(angle, 2.0 * math.pi)


def wrap_half_pi(angle: float) -> float:
    """방향이 180° 같은 축(손가락이 닫히는 축 등)의 각을 −π/2 ~ π/2 로 (D08 4.3 grasp_yaw)."""
    return math.remainder(angle, math.pi)


def axis_angle_difference(first: float, second: float) -> float:
    """180° 를 같게 보는 두 축 각의 차이 (0 ~ π/2)."""
    return abs(wrap_half_pi(first - second))


def angle_between(first_vector: np.ndarray, second_vector: np.ndarray) -> float:
    """두 벡터 사이 각 (rad, 0 ~ π)."""
    first = np.asarray(first_vector, dtype=np.float64)
    second = np.asarray(second_vector, dtype=np.float64)
    cos_angle = float(first @ second) / (np.linalg.norm(first) * np.linalg.norm(second))
    return math.acos(max(-1.0, min(1.0, cos_angle)))


# ---------------- 영상 한 묶음 ----------------
@dataclass
class FrameBundle:
    """요청 하나에 쓰는 영상 한 묶음 (D08 2.3). frame_source.py 가 만든다.

    [!] depth_m 은 n_frames 장의 픽셀별 중앙값에서 depth_offset 을 뺀 값이다 (m).
        깊이가 비었던 픽셀(0)은 nan 이다.
    """

    #: 컬러 영상 (H, W, 3) uint8, BGR 순서 (OpenCV 기본)
    color_bgr: np.ndarray
    #: 깊이 (H, W) float, m. 빈 픽셀은 nan
    depth_m: np.ndarray
    #: 컬러 camera_info
    intrinsics: Intrinsics
    #: 카메라 광학 좌표 → base_link (마지막 프레임 시각의 TF)
    base_from_camera: RigidTransform
    #: 마지막 프레임 시각 (s, ROS 시각)
    stamp_s: float = 0.0
    #: 광학 좌표계 이름 (로그용). 예: camera_color_optical_frame
    camera_frame: str = ""
    # field(default=None, repr=False): 기본값 None, print 할 때 보이지 않는 내부 저장 칸
    _points_base: np.ndarray | None = field(default=None, repr=False)
    _points_camera: np.ndarray | None = field(default=None, repr=False)

    @property
    def shape(self) -> tuple[int, int]:
        """영상 (높이, 너비)."""
        return (int(self.depth_m.shape[0]), int(self.depth_m.shape[1]))

    def valid_mask(self) -> np.ndarray:
        """깊이가 있는 픽셀 (H, W) bool."""
        return np.isfinite(self.depth_m)

    def points_camera(self) -> np.ndarray:
        """모든 픽셀의 카메라 좌표 점 (H, W, 3). 한 번 계산하면 저장해 다시 쓴다."""
        if self._points_camera is None:
            self._points_camera = deproject_image(self.depth_m, self.intrinsics)
        return self._points_camera

    def points_base(self) -> np.ndarray:
        """모든 픽셀의 base_link 점 (H, W, 3). 빈 픽셀은 nan."""
        if self._points_base is None:
            self._points_base = self.base_from_camera.apply(self.points_camera())
        return self._points_base

    def camera_position(self) -> np.ndarray:
        """카메라 광학 중심의 base_link 위치 [x, y, z]."""
        return np.asarray(self.base_from_camera.translation, dtype=np.float64)


# ---------------- 픽셀 ↔ 점 ----------------
def deproject_image(depth_m: np.ndarray, intrinsics: Intrinsics) -> np.ndarray:
    """깊이 영상 → 카메라 좌표 점 (H, W, 3). 핀홀 모델: X = (u − cx)·Z / fx.

    [인자] depth_m: (H, W) m, 빈 픽셀 nan
    """
    height, width = depth_m.shape
    # np.meshgrid: 열 번호 u 와 행 번호 v 를 영상 모양의 두 배열로 만든다
    u, v = np.meshgrid(np.arange(width, dtype=np.float64), np.arange(height, dtype=np.float64))
    z = depth_m.astype(np.float64)
    x = (u - intrinsics.cx) * z / intrinsics.fx
    y = (v - intrinsics.cy) * z / intrinsics.fy
    return np.stack([x, y, z], axis=-1)


def pixel_rays(uv: np.ndarray, intrinsics: Intrinsics) -> np.ndarray:
    """픽셀 (N, 2) → 카메라 좌표의 빛살 방향 (N, 3), z = 1 로 맞춘 값."""
    pixels = np.asarray(uv, dtype=np.float64).reshape(-1, 2)
    return np.column_stack(
        [
            (pixels[:, 0] - intrinsics.cx) / intrinsics.fx,
            (pixels[:, 1] - intrinsics.cy) / intrinsics.fy,
            np.ones(len(pixels)),
        ]
    )


def project_camera_points(
    camera_points: np.ndarray, intrinsics: Intrinsics
) -> tuple[np.ndarray, np.ndarray]:
    """카메라 좌표 점 (N, 3) → 픽셀 (N, 2) 과 '카메라 앞에 있음' (N,) bool."""
    point_array = np.asarray(camera_points, dtype=np.float64).reshape(-1, 3)
    front = point_array[:, 2] > 1e-6
    z = np.where(front, point_array[:, 2], 1.0)
    uv = np.column_stack(
        [
            intrinsics.fx * point_array[:, 0] / z + intrinsics.cx,
            intrinsics.fy * point_array[:, 1] / z + intrinsics.cy,
        ]
    )
    return uv, front


def project_base_points(
    bundle: FrameBundle, points_base: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """base_link 점 (N, 3) → 픽셀 (N, 2) 과 '카메라 앞' (N,) bool."""
    camera_points = bundle.base_from_camera.inverse().apply(np.asarray(points_base).reshape(-1, 3))
    return project_camera_points(camera_points, bundle.intrinsics)


def inside_image(uv: np.ndarray, front: np.ndarray, intrinsics: Intrinsics) -> np.ndarray:
    """픽셀이 영상 안에 있고 카메라 앞인지 (N,) bool."""
    return (
        front
        & (uv[:, 0] >= 0.0)
        & (uv[:, 0] <= intrinsics.width - 1)
        & (uv[:, 1] >= 0.0)
        & (uv[:, 1] <= intrinsics.height - 1)
    )


# ---------------- 바닥 위 사각형 (자리 영역, 구멍 영역) ----------------
def rectangle_corners(
    center_xy: Sequence[float], half_u: float, half_v: float, yaw: float, z: float
) -> np.ndarray:
    """base XY 의 회전 사각형 네 모서리 (4, 3). u 축은 yaw 방향, v 축은 그와 직각."""
    cos_yaw, sin_yaw = math.cos(yaw), math.sin(yaw)
    out = []
    for offset_u, offset_v in (
        (-half_u, -half_v),
        (half_u, -half_v),
        (half_u, half_v),
        (-half_u, half_v),
    ):
        out.append(
            [
                center_xy[0] + cos_yaw * offset_u - sin_yaw * offset_v,
                center_xy[1] + sin_yaw * offset_u + cos_yaw * offset_v,
                z,
            ]
        )
    return np.array(out)


def to_local(
    xy: np.ndarray, center_xy: Sequence[float], yaw: float
) -> tuple[np.ndarray, np.ndarray]:
    """base XY 점들 (..., 2) → 사각형 좌표 (u, v). u 는 yaw 방향, v 는 그와 직각."""
    cos_yaw, sin_yaw = math.cos(yaw), math.sin(yaw)
    offset_x = xy[..., 0] - center_xy[0]
    offset_y = xy[..., 1] - center_xy[1]
    return cos_yaw * offset_x + sin_yaw * offset_y, -sin_yaw * offset_x + cos_yaw * offset_y


def from_local(
    u: np.ndarray, v: np.ndarray, center_xy: Sequence[float], yaw: float
) -> tuple[np.ndarray, np.ndarray]:
    """사각형 좌표 (u, v) → base XY. to_local 의 반대."""
    cos_yaw, sin_yaw = math.cos(yaw), math.sin(yaw)
    return center_xy[0] + cos_yaw * u - sin_yaw * v, center_xy[1] + sin_yaw * u + cos_yaw * v


def visible_ratio(
    bundle: FrameBundle,
    center_xy: Sequence[float],
    half_u: float,
    half_v: float,
    yaw: float,
    z: float,
    samples_per_side: int = 15,
) -> float:
    """바닥 높이 z 의 사각형이 영상 안에 든 비율 (0 ~ 1). 한 변에 samples_per_side 개씩 격자 점을
    투영해 센다 (D08 5.3).

    [인자] samples_per_side: 한 변의 표본 점 수 (제안, 15 → 225점)
    """
    u_values = np.linspace(-half_u, half_u, samples_per_side)
    v_values = np.linspace(-half_v, half_v, samples_per_side)
    u_grid, v_grid = np.meshgrid(u_values, v_values)
    x, y = from_local(u_grid.ravel(), v_grid.ravel(), center_xy, yaw)
    points = np.column_stack([x, y, np.full(x.shape, z)])
    uv, front = project_base_points(bundle, points)
    return float(np.mean(inside_image(uv, front, bundle.intrinsics)))


def rectangle_pixel_mask(
    bundle: FrameBundle,
    center_xy: Sequence[float],
    half_u: float,
    half_v: float,
    yaw: float,
    z: float,
) -> np.ndarray:
    """바닥 높이 z 의 사각형을 영상에 투영한 영역 (H, W) bool.

    깊이가 빈 픽셀은 base 좌표를 모르므로, 빈 픽셀 비율(D08 5.2의 1)은 이 영역으로 센다.
    [주의] 사각형의 일부가 카메라 뒤에 있으면 빈 영역을 돌려준다 (관찰 자세에서는 생기지 않음).
    """
    height, width = bundle.shape
    mask = np.zeros((height, width), dtype=np.uint8)
    uv, front = project_base_points(bundle, rectangle_corners(center_xy, half_u, half_v, yaw, z))
    if not np.all(front):
        return mask.astype(bool)
    # fillConvexPoly: 볼록 다각형 안을 1 로 칠한다. 픽셀 좌표는 정수여야 한다
    cv2.fillConvexPoly(mask, np.round(uv).astype(np.int32), 1)
    return mask.astype(bool)


# ---------------- 평면 맞춤 ----------------
@dataclass(frozen=True)
class Plane:
    """평면 n·p = d. n 은 법선(normal, 크기 1), p 는 평면 위의 아무 점, d 는 상수항."""

    #: 법선 (3,)
    normal: np.ndarray
    #: 평면 위 한 점 (점들의 중심) (3,)
    point: np.ndarray
    #: 점과 평면 사이 거리의 RMS (m)
    rms: float

    @property
    def d(self) -> float:
        """n·p = d 의 d (원점에서 평면까지의 부호 있는 거리). 수식 기호라 한 글자로 둔다."""
        return float(self.normal @ self.point)


def fit_plane(points: np.ndarray, up: Sequence[float] = (0.0, 0.0, 1.0)) -> Plane | None:
    """점들 (N, 3) 에 평면을 맞춘다 (최소제곱, SVD). 법선은 up 쪽으로 돌린다.

    [반환] 점이 MIN_PLANE_POINTS 보다 적으면 None
    [주의] 점이 많으면 고르게 솎아 MAX_PLANE_POINTS 개만 쓴다 (시간 목표 1초, D08 2.3)
    """
    point_array = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    point_array = point_array[np.all(np.isfinite(point_array), axis=1)]
    if len(point_array) < MIN_PLANE_POINTS:
        return None
    if len(point_array) > MAX_PLANE_POINTS:
        point_array = point_array[:: int(math.ceil(len(point_array) / MAX_PLANE_POINTS))]
    center = point_array.mean(axis=0)
    # SVD: 점 흩어짐이 가장 작은 방향(마지막 특이벡터)이 평면의 법선이다
    _, _, right_singular_vectors = np.linalg.svd(point_array - center, full_matrices=False)
    normal = right_singular_vectors[-1]
    if float(normal @ np.asarray(up, dtype=np.float64)) < 0.0:
        normal = -normal
    rms = float(np.sqrt(np.mean(((point_array - center) @ normal) ** 2)))
    return Plane(normal, center, rms)


def tilt_from_vertical(normal: np.ndarray) -> float:
    """법선이 base +z 에서 기운 각 (rad, D08 4.3 기울기)."""
    return angle_between(normal, np.array([0.0, 0.0, 1.0]))


def intersect_rays_plane(rays: np.ndarray, plane: Plane) -> np.ndarray:
    """카메라 원점에서 나가는 빛살 (N, 3) 이 평면(카메라 좌표)과 만나는 점 (N, 3).

    [주의] 빛살이 평면과 나란하면 그 점은 nan 이다.
    """
    ray_array = np.asarray(rays, dtype=np.float64).reshape(-1, 3)
    denominator = ray_array @ plane.normal
    with np.errstate(divide="ignore", invalid="ignore"):
        scale = np.where(np.abs(denominator) > 1e-9, plane.d / denominator, np.nan)
    return ray_array * scale[:, None]


# ---------------- 사각형 맞춤 ----------------
@dataclass(frozen=True)
class RectangleFit:
    """XY 점들에 맞춘 최소 면적 사각형 (D08 4.2의 4)."""

    #: 중심 [x, y] (m)
    center: tuple[float, float]
    #: 긴 변, 짧은 변 (m)
    long_m: float
    short_m: float
    #: 짧은 변 방향(짧은 축)의 각 (rad, −π/2 ~ π/2). 그리퍼가 닫히는 방향 (D08 4.3)
    short_axis: float
    #: 사각형 면적 (m²)
    area_m2: float


def fit_rectangle(xy: np.ndarray, pad: float = 0.0) -> RectangleFit | None:
    """XY 점들 (N, 2) 에 최소 면적 사각형을 맞춘다.

    [인자] pad: 변 길이에 더할 값 (m). 높이 지도 칸 중심으로 맞추면 칸 하나만큼 작게 나와서
           칸 크기를 넘겨 보탠다.
    [반환] 점이 3개보다 적으면 None
    [!] cv2.minAreaRect 의 각도 규칙은 OpenCV 4.5 와 4.7 이상이 다르다. 그래서 각도 값을 쓰지 않고
        cv2.boxPoints 의 네 모서리에서 변 방향을 직접 구한다.
    """
    point_array = np.asarray(xy, dtype=np.float64).reshape(-1, 2)
    if len(point_array) < 3:
        return None
    # float32 로 바꾸기 전에 mm 로 키운다 (m 그대로면 float32 자릿수 손실이 커진다)
    rectangle = cv2.minAreaRect((point_array * 1000.0).astype(np.float32))
    box = cv2.boxPoints(rectangle).astype(np.float64) / 1000.0
    edge_1 = box[1] - box[0]
    edge_2 = box[2] - box[1]
    edge_length_1, edge_length_2 = float(np.linalg.norm(edge_1)), float(np.linalg.norm(edge_2))
    # 짧은 변의 방향 = 짧은 축 (손가락이 닫히는 방향)
    short_vector = edge_1 if edge_length_1 <= edge_length_2 else edge_2
    long_m, short_m = (
        max(edge_length_1, edge_length_2) + pad,
        min(edge_length_1, edge_length_2) + pad,
    )
    center = (float(rectangle[0][0]) / 1000.0, float(rectangle[0][1]) / 1000.0)
    return RectangleFit(
        center=center,
        long_m=long_m,
        short_m=short_m,
        short_axis=wrap_half_pi(math.atan2(short_vector[1], short_vector[0])),
        area_m2=long_m * short_m,
    )


# ---------------- 높이 지도 (위에서 본 2.5D 격자) ----------------
@dataclass
class HeightMap:
    """base XY 의 회전 사각형을 칸으로 나누고, 칸마다 점 높이의 중앙값을 둔 지도.

    블록 윗면 찾기(D08 4.2), 상자 구멍 높이(D08 5.4, 5.5)가 모두 이 지도를 쓴다.
    칸 좌표 (u, v): u 는 yaw 방향, v 는 그와 직각. 원점은 center_xy.
    [!] 칸 [cell_index_v, cell_index_u] 의 중심은
        u = −half_u + (cell_index_u + 0.5)·resolution, v = −half_v + (cell_index_v + 0.5)·resolution
    """

    #: 지도 중심 [x, y] (m, base)
    center_xy: tuple[float, float]
    #: 지도 u 축 방향 (rad, base)
    yaw: float
    #: 칸 한 변 (m)
    resolution: float
    #: 지도 반폭 u, v (m)
    half_u: float
    half_v: float
    #: 칸별 높이 중앙값 (cell_count_v, cell_count_u). 점이 없는 칸은 nan
    z: np.ndarray
    #: 지도 안의 점 (N, 3), base
    points: np.ndarray
    #: 점마다 칸 번호 (N,), cell_index_v·cell_count_u + cell_index_u
    cell: np.ndarray
    #: 점마다 픽셀 번호 (N,), 행·너비 + 열 (색을 볼 때 영상으로 돌아가려고)
    pixel: np.ndarray

    @property
    def cell_count_u(self) -> int:
        return int(self.z.shape[1])

    @property
    def cell_count_v(self) -> int:
        return int(self.z.shape[0])

    def local_centers(self) -> tuple[np.ndarray, np.ndarray]:
        """칸 중심의 (u, v) 두 배열 (cell_count_v, cell_count_u)."""
        u_values = -self.half_u + (np.arange(self.cell_count_u) + 0.5) * self.resolution
        v_values = -self.half_v + (np.arange(self.cell_count_v) + 0.5) * self.resolution
        return np.meshgrid(u_values, v_values)

    def xy_centers(self) -> tuple[np.ndarray, np.ndarray]:
        """칸 중심의 base (x, y) 두 배열 (cell_count_v, cell_count_u)."""
        u, v = self.local_centers()
        return from_local(u, v, self.center_xy, self.yaw)

    def rectangle_mask(
        self, center_xy: Sequence[float], half_u: float, half_v: float, yaw: float
    ) -> np.ndarray:
        """base 의 회전 사각형 안에 중심이 든 칸 (cell_count_v, cell_count_u) bool."""
        x, y = self.xy_centers()
        u, v = to_local(np.stack([x, y], axis=-1), center_xy, yaw)
        return (np.abs(u) <= half_u) & (np.abs(v) <= half_v)

    def cell_points(
        self, mask: np.ndarray, z_min: float | None = None, z_max: float | None = None
    ) -> np.ndarray:
        """mask 칸에 든 점의 번호 (M,). z_min ~ z_max 높이만 고를 수 있다."""
        flat = mask.ravel()
        keep = flat[self.cell]
        if z_min is not None:
            keep &= self.points[:, 2] >= z_min
        if z_max is not None:
            keep &= self.points[:, 2] <= z_max
        return np.nonzero(keep)[0]

    def pixel_mask(self, point_index: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
        """점 번호들 → 영상 (H, W) bool 마스크 (그 점들이 나온 픽셀)."""
        mask_image = np.zeros(shape[0] * shape[1], dtype=bool)
        mask_image[self.pixel[point_index]] = True
        return mask_image.reshape(shape)


def build_height_map(
    bundle: FrameBundle,
    center_xy: Sequence[float],
    yaw: float,
    half_u: float,
    half_v: float,
    resolution: float,
    exclude=None,
) -> HeightMap:
    """영상 묶음의 점들로 높이 지도를 만든다.

    [인자] center_xy, yaw, half_u, half_v: 지도 영역 (base). resolution: 칸 한 변 (m)
           exclude: 뺄 점을 고르는 함수 (u, v, z) → bool 배열 (지도 좌표). 없으면 None.
                    자리 가이드처럼 판정에서 뺄 물체를 칸이 아니라 점 단위로 뺀다 (stock.py)
    [!] 칸의 높이는 중앙값이다. 블록 가장자리에서 앞뒤 깊이가 섞여 생기는 튀는 점
        (flying pixel)에 덜 흔들린다.
    """
    all_points = bundle.points_base().reshape(-1, 3)
    valid = np.isfinite(all_points[:, 2])
    indices = np.nonzero(valid)[0]
    points = all_points[indices]
    u, v = to_local(points[:, :2], center_xy, yaw)
    inside = (np.abs(u) < half_u) & (np.abs(v) < half_v)
    indices, points, u, v = indices[inside], points[inside], u[inside], v[inside]
    if exclude is not None:
        keep = ~exclude(u, v, points[:, 2])
        indices, points, u, v = indices[keep], points[keep], u[keep], v[keep]
    cell_count_u = max(1, int(math.ceil(2.0 * half_u / resolution)))
    cell_count_v = max(1, int(math.ceil(2.0 * half_v / resolution)))
    cell_index_u = np.clip(((u + half_u) / resolution).astype(np.int64), 0, cell_count_u - 1)
    cell_index_v = np.clip(((v + half_v) / resolution).astype(np.int64), 0, cell_count_v - 1)
    cell = cell_index_v * cell_count_u + cell_index_u
    z = np.full(cell_count_u * cell_count_v, np.nan)
    if len(cell):
        # 칸별 중앙값: 칸 번호, 높이 순으로 정렬한 뒤 칸마다 가운데 원소를 고른다
        order = np.lexsort((points[:, 2], cell))
        sorted_cell = cell[order]
        cells, start, count = np.unique(sorted_cell, return_index=True, return_counts=True)
        z[cells] = points[order[start + count // 2], 2]
    return HeightMap(
        center_xy=(float(center_xy[0]), float(center_xy[1])),
        yaw=float(yaw),
        resolution=float(resolution),
        half_u=float(half_u),
        half_v=float(half_v),
        z=z.reshape(cell_count_v, cell_count_u),
        points=points,
        cell=cell,
        pixel=indices,
    )
