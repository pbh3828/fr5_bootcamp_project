"""
==============================================================================
marker.py (kitting_vision)
ArUco 마커를 찾아 자세를 재고, 기준 마커 점검(00 자가 점검)과 상자 찾기(LocateBox)를 한다.

[단계] 2단계와 4단계에 나눠 쓴다.
  2단계 (check_calibration): detect_markers, estimate_marker_pose, measure_markers,
                             check_calibration
  4단계 (locate_box):        choose_box_view, hole_footprint, count_2x2_pockets, hole_occupied,
                             locate_box
[순서] (D08 6절)
  1) 흑백 영상에서 ArUco(DICT_4X4_50)를 찾고 모서리를 다듬는다
     (vision.yaml markers.corner_refine, 기본 SUBPIX).
  2) solvePnP(IPPE_SQUARE)로 자세를 얻는다 (깊이 평면이 없을 때 쓰는 값).
  3) 마커 안쪽 깊이 점에 평면을 맞추고, 모서리 4개의 빛살을 그 평면과 만나게 한다.
     네 점의 가운데가 마커 중심, 위·아래 변이 x 방향, 평면 법선이 z 방향이다.
     PnP 만 쓰면 거리 방향 오차가 크고, 15 mm 마커는 IPPE 두 해 사이에서 yaw 가 흔들려서다
     (11-24 합성 영상 시험, marker_compare.py 'plane').
  4) 카메라 → base_link 로 바꾼다 (FrameBundle.base_from_camera).
[좌표] 마커 좌표: 중심 원점, x 는 마커 위쪽 변의 왼쪽 → 오른쪽, y 는 아래 → 위, z 는 마커 면에서
       카메라 쪽. 상자 좌표 = 상자 안 마커 좌표 (x 는 긴 변을 따라 1x1 쪽, D06 2.1).
[근거] D08 5.1, 5.4, 6절, D06 2.1, boxes.yaml, cell.yaml ref_marker·box_stage·box_jig
[!] rclpy 를 import 하지 않는다 (D08 2.2).
[!] OpenCV 4.5.4(VM, apt)와 4.7 이상은 ArUco 함수가 다르다. detect_markers 가 둘 다 처리한다
    (aruco_print.py 와 같은 방법).
[주의] 상자 마커는 위쪽 변이 상자 +x(1x1 쪽)를 향하게 붙인다고 본다. 다르게 붙였으면
       vision.yaml markers.box_marker_yaw_deg 에 마커 +x 에서 상자 +x 까지의 각을 적는다
       (거꾸로면 180). 틀리면 구멍 위치가 모두 뒤집히므로 붙인 뒤 debug_image 로 한 번 확인한다.
       2x2 구멍이 비어 있을 때 반대 방향이 맞아 보이면 detail 에 알려 준다 (orientation_hint).
[설계서와의 차이]
  - cell.yaml ref_marker 에는 위치만 있고 방향이 없다. 그래서 각도 오차(angle_error_deg)는
    '재어 본 마커 면 법선이 base +z 에서 기운 각'으로 정한다 (마커판은 작업대에 평평히 붙어 있다).
    방향 키를 더하면 yaw 도 비교한다 (제안).
  - LocateBox 요청에 '어디를 보는지'가 없어서, 상자 대기 자리인지 지그인지는 마커 위치와 카메라
    위치로 정한다 (choose_box_view). fake_vision 은 로봇이 마지막으로 간 자세로 정한다.
  - D08 5.4의 4번 '주문할 구멍이 이미 차 있으면 204'는 요청에 주문 구멍이 없어 여기서는 occupied
    표시만 한다. 멈출지는 C 가 정한다 (fake_vision 과 같음).
  - vision.yaml calibration.check_enabled 가 false 면 check_calibration 은 기준 마커를 보지 않고
    OK 로 답한다 (skipped_calibration). D08 5.1에는 끄는 방법이 없다.
    [이력] 12-02 문강호 작업대 기준 마커가 떨어져 다시 재기 전까지 끄려고 더했다
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  np.ndarray: NumPy 의 n차원 배열(n-dimensional array). 같은 자료형 숫자를 표처럼 칸마다 담는다
  np: 배열 계산 패키지 NumPy 를 부르는 관례 별명 (import numpy as np)
  (H, W), (N, 3): 배열 모양. H 세로 픽셀 수, W 가로 픽셀 수, N·M 개수, 3 은 x·y·z 세 성분
  dtype: 배열 칸의 자료형(data type). 이름 끝 숫자는 비트 수 (uint8 은 8비트)
  uint, int, float: dtype 이름. 부호 없는 정수(uint8 은 0~255), 정수, 실수
  isfinite: nan 이나 무한대가 아닌 보통 숫자인지 (is finite)
  np.linalg: 선형대수(linear algebra) 함수 모음. norm 벡터 길이
  ravel: 여러 차원 배열을 한 줄로 편다
  cv2: 영상 처리 패키지 OpenCV 의 Python 모듈 이름 (판 번호와 상관없이 cv2)
  cvtColor: 색 공간 바꾸기(convert color). COLOR_BGR2GRAY 는 BGR → 흑백 (2 는 to)
  connectedComponents: 이어진 픽셀 덩어리마다 번호(label)를 붙인다
  fillConvexPoly: 볼록 다각형(convex polygon) 안을 한 값으로 칠한다
  Rodrigues: 회전 벡터(축 방향 × 각도) ↔ 3×3 회전 행렬 바꾸기 (로드리게스 공식)
  PnP: 점 n 개의 3차원 위치와 영상 위치로 카메라 자세를 구하는 문제 (Perspective-n-Point)
  IPPE_SQUARE: 정사각 마커 네 모서리용 PnP 풀이법 (Infinitesimal Plane-based Pose Estimation)
  undistortPoints: 렌즈 왜곡(distortion)을 걷어 낸 픽셀 좌표로 바꾼다
  ArUco: 흑백 칸 무늬로 번호를 나타내는 정사각 인식 마커 (OpenCV aruco 모듈)
  CORNER_REFINE_*: 마커 모서리 위치를 픽셀보다 잘게 다듬는 방법 (cornerRefinementMethod 인자)
  math.hypot: 원점까지 거리 √(x² + y²) (hypotenuse, 빗변)
  x, y, z: 3차원 좌표 성분 (m). 어느 좌표계인지는 변수 이름이나 주석에 적었다
  K: 카메라 행렬(camera matrix). fx, fy, cx, cy 를 담은 3×3 (camera_info 의 k 필드)
  D: 렌즈 왜곡 계수(distortion coefficients) (camera_info 의 d 필드)
  yaw: z 축(위쪽) 둘레 회전각 (rad). 위에서 내려다볼 때 반시계 방향이 +
  BGR, RGB: 픽셀 색을 담는 순서. BGR 파랑·초록·빨강(OpenCV 기본), RGB 빨강·초록·파랑
  rclpy: ROS 2 의 Python 클라이언트 라이브러리 (ROS Client Library for Python)
  RMS: 제곱 평균 제곱근(root mean square). 여러 오차를 크기 하나로 나타낸다
  ID, _id: 식별 번호(identifier). 예: marker_id 마커 번호
  이름 끝 단위: _m 미터, _rad 라디안, _px 픽셀
  공유 yaml 키를 따른 짧은 이름: n 개수(number), ref 기준(reference)
  _: 받기만 하고 쓰지 않는 값 자리 (Python 관례)
  타입 힌트: Mapping 키 → 값 사전
==============================================================================
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Mapping

import cv2
import numpy as np

from kitting_vision import codes
from kitting_vision.config import BoxSpecification, HoleSpecification, VisionConfig
from kitting_vision.geometry import (
    FrameBundle,
    PlanarPose,
    RigidTransform,
    angle_between,
    build_height_map,
    fit_plane,
    from_local,
    intersect_rays_plane,
    wrap_pi,
)

#: 깊이 평면을 믿는 최대 RMS (m). 넘으면 PnP 자세를 쓴다 (제안, 코드 상수)
PLANE_MAX_RMS_M = 0.002
#: 마커 안쪽 깊이 점을 고를 때 마커를 이 비율로 줄인다 (가장자리 번진 깊이를 뺌, 제안)
PLANE_SHRINK = 0.8
#: 깊이 평면과 PnP 법선이 이보다 더 다르면 깊이 평면을 의심해 PnP 를 쓴다 (rad, 제안 20°)
PLANE_MAX_NORMAL_DIFFERENCE_RAD = math.radians(20.0)
#: 지그 자리에서 이 거리 안에 상자 마커가 있으면 지그를 보고 있다고 본다 (m, 제안)
JIG_MATCH_RADIUS_M = 0.10
#: 2x2 구멍을 세는 범위: 구멍들을 감싼 사각형 + 이 여유 (m, 제안). 크면 상자 밖 책상이 들어온다
POCKET_MARGIN_M = 0.003
#: 2x2 구멍으로 셀 깊은 덩어리의 최소 면적 비율 (2x2 바탕 면적 대비, 제안)
POCKET_MIN_AREA_RATIO = 0.5
#: occupied 로 볼, 구멍 안 '높은 칸' 의 최소 비율 (제안). 튀는 점 한두 개로 정하지 않으려고
OCCUPIED_MIN_SHARE = 0.1
#: 상자 쪽 높이 지도 칸 크기 (m, 제안)
BOX_GRID_RESOLUTION_M = 0.002


# ---------------- 1) 검출 ----------------
@dataclass(frozen=True)
class MarkerDetection:
    """영상에서 찾은 마커 하나."""

    marker_id: int
    #: 모서리 4개 (4, 2) 픽셀. 왼쪽 위부터 시계 방향 (OpenCV ArUco 순서)
    corners_px: np.ndarray


def get_dictionary(name: str):
    """사전 이름(DICT_4X4_50 등) → cv2.aruco 사전 객체.

    [예외] cv2.aruco 에 그 이름이 없으면 ValueError (오타가 가장 흔하다)
    """
    aruco = cv2.aruco
    if not hasattr(aruco, name):
        raise ValueError(f"cv2.aruco 에 사전 {name} 이 없습니다")
    return aruco.getPredefinedDictionary(getattr(aruco, name))


def detect_markers(
    image: np.ndarray, dictionary_name: str, refine: str = "SUBPIX"
) -> list[MarkerDetection]:
    """영상에서 ArUco 마커를 찾는다. 모서리는 refine 방법으로 다듬는다 (D08 6절).

    [인자] image: BGR (H, W, 3) 또는 흑백 (H, W)
           refine: vision.yaml markers.corner_refine (SUBPIX | CONTOUR | APRILTAG | NONE)
    [반환] 찾은 마커 목록 (없으면 빈 목록)
    [!] OpenCV 4.7 이상은 ArucoDetector, 4.5 는 detectMarkers 함수를 쓴다.
    """
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    aruco = cv2.aruco
    dictionary = get_dictionary(dictionary_name)
    if hasattr(aruco, "ArucoDetector"):  # OpenCV 4.7 이상
        detector_parameters = aruco.DetectorParameters()
    else:  # VM 의 4.5.4
        detector_parameters = aruco.DetectorParameters_create()
    detector_parameters.cornerRefinementMethod = getattr(aruco, f"CORNER_REFINE_{refine}")
    if hasattr(aruco, "ArucoDetector"):
        corners, ids, _ = aruco.ArucoDetector(dictionary, detector_parameters).detectMarkers(gray)
    else:
        corners, ids, _ = aruco.detectMarkers(gray, dictionary, parameters=detector_parameters)
    if ids is None:
        return []
    out = []
    # zip(..., strict=True): 두 목록 길이가 다르면 오류 (검출 결과는 늘 같은 길이)
    for marker_corners, marker_id in zip(corners, ids.ravel(), strict=True):
        out.append(
            MarkerDetection(
                int(marker_id), np.asarray(marker_corners, dtype=np.float64).reshape(4, 2)
            )
        )
    return out


# ---------------- 2) ~ 4) 자세 ----------------
@dataclass(frozen=True)
class MarkerPose:
    """마커 하나의 자세 (base_link)."""

    marker_id: int
    corners_px: np.ndarray
    #: 마커 한 변 (m, vision.yaml markers)
    size_m: float
    #: 마커 좌표 → base_link
    base_from_marker: RigidTransform
    #: "depth_plane" (깊이 평면) | "pnp" (깊이 평면을 못 써서 PnP 만)
    method: str
    #: 깊이 평면 RMS (m). PnP 만 썼으면 None
    plane_rms_m: float | None = None

    @property
    def center(self) -> np.ndarray:
        """마커 중심 [x, y, z] (base)."""
        return np.asarray(self.base_from_marker.translation)

    @property
    def normal(self) -> np.ndarray:
        """마커 면 법선 (마커 z 축, base)."""
        return np.asarray(self.base_from_marker.rotation[:, 2])

    @property
    def yaw(self) -> float:
        """마커 x 축을 base XY 에 내린 방향 (rad)."""
        return self.base_from_marker.yaw()

    def planar(self) -> PlanarPose:
        """중심과 yaw 만 남긴 자세 (상자 좌표, 상자는 평평히 놓인다고 본다)."""
        center = self.center
        return PlanarPose(float(center[0]), float(center[1]), float(center[2]), self.yaw)


def _axes_from_corners(corners: np.ndarray, normal: np.ndarray) -> np.ndarray:
    """마커 모서리 4점 (4, 3) 과 법선으로 회전 행렬 [x y z] 을 만든다 (열이 축).

    x = 위쪽 변 + 아래쪽 변 방향 (왼 → 오), 법선과 직각으로 맞춘 뒤 y = z × x.
    """
    x = (corners[1] - corners[0]) + (corners[2] - corners[3])
    z = normal / np.linalg.norm(normal)
    x = x - (x @ z) * z
    x = x / np.linalg.norm(x)
    y = np.cross(z, x)
    return np.column_stack([x, y, z])


def estimate_marker_pose(
    bundle: FrameBundle, detection: MarkerDetection, size_m: float
) -> MarkerPose:
    """마커 하나의 자세를 잰다 (D08 6절 자세 추정).

    [순서] PnP(IPPE_SQUARE) → 마커 안쪽 깊이 평면 → 모서리 빛살과 평면의 교점 → base
    [주의] 깊이 평면이 없거나(점 부족), 울퉁불퉁하거나(RMS 큼), PnP 법선과 크게 다르면
           PnP 자세를 쓴다.
    """
    intrinsics = bundle.intrinsics
    camera_matrix = intrinsics.matrix()
    distortion = intrinsics.distortion_array()
    half_size = size_m / 2.0
    # IPPE_SQUARE 의 물체 점 순서: 왼쪽 위, 오른쪽 위, 오른쪽 아래, 왼쪽 아래 (y 위). ArUco 와 같다
    object_points = np.array(
        [
            [-half_size, half_size, 0.0],
            [half_size, half_size, 0.0],
            [half_size, -half_size, 0.0],
            [-half_size, -half_size, 0.0],
        ],
        dtype=np.float64,
    )
    # 반환값 첫째(성공 여부)는 IPPE_SQUARE 에서 늘 True 라 쓰지 않는다 (_ 는 '버리는 값' 이름)
    _, rotation_vector, translation_vector = cv2.solvePnP(
        object_points,
        detection.corners_px,
        camera_matrix,
        distortion,
        flags=cv2.SOLVEPNP_IPPE_SQUARE,
    )
    rotation_from_pnp, _ = cv2.Rodrigues(rotation_vector)
    camera_from_marker = RigidTransform(rotation_from_pnp, translation_vector.ravel())
    method, rms = "pnp", None

    # 마커 안쪽(PLANE_SHRINK 로 줄인 사각형) 픽셀의 깊이 점
    center_px = detection.corners_px.mean(axis=0)
    inner = center_px + (detection.corners_px - center_px) * PLANE_SHRINK
    mask = np.zeros(bundle.shape, dtype=np.uint8)
    cv2.fillConvexPoly(mask, np.round(inner).astype(np.int32), 1)
    points = bundle.points_camera()[mask.astype(bool)]
    # 카메라 좌표에서 '위' = 카메라 쪽 = −z
    plane = fit_plane(points, up=(0.0, 0.0, -1.0))
    if plane is not None and plane.rms <= PLANE_MAX_RMS_M:
        # PnP 의 마커 z 축도 카메라 쪽을 향한다. 두 법선이 크게 다르면 깊이 평면이 마커 면이 아니다
        if angle_between(plane.normal, rotation_from_pnp[:, 2]) < PLANE_MAX_NORMAL_DIFFERENCE_RAD:
            # 왜곡을 푼 정규 좌표 → 빛살 → 평면과 만나는 점 (marker_compare.py 'plane' 과 같음)
            undistorted = cv2.undistortPoints(
                detection.corners_px.reshape(-1, 1, 2), camera_matrix, distortion
            ).reshape(-1, 2)
            rays = np.column_stack([undistorted, np.ones(4)])
            corners = intersect_rays_plane(rays, plane)
            if np.all(np.isfinite(corners)):
                # 마커 z 는 카메라 쪽 (plane.normal 이 이미 카메라 쪽)
                rotation = _axes_from_corners(corners, plane.normal)
                camera_from_marker = RigidTransform(rotation, corners.mean(axis=0))
                method, rms = "depth_plane", plane.rms
    base_from_marker = bundle.base_from_camera.compose(camera_from_marker)
    return MarkerPose(
        detection.marker_id, detection.corners_px, size_m, base_from_marker, method, rms
    )


def measure_markers(
    bundle: FrameBundle, sizes: Mapping[int, float], dictionary_name: str, refine: str = "SUBPIX"
) -> dict[int, MarkerPose]:
    """영상에서 sizes 에 있는 번호의 마커만 자세를 잰다.

    [인자] sizes: 마커 번호 → 한 변 (m). refine: 모서리 다듬기 (detect_markers)
    [반환] 번호 → 자세. 같은 번호가 둘 보이면 영상에서 더 큰 것(가까운 것)을 쓴다
    """
    found: dict[int, MarkerPose] = {}
    best_side: dict[int, float] = {}
    for detection in detect_markers(bundle.color_bgr, dictionary_name, refine):
        if detection.marker_id not in sizes:
            continue
        # 네 변 길이의 평균 (픽셀). np.roll: 모서리 순서를 한 칸 밀어 이웃 모서리와 빼게 한다
        edges = np.roll(detection.corners_px, 1, axis=0) - detection.corners_px
        side = float(np.mean(np.linalg.norm(edges, axis=1)))
        if side <= best_side.get(detection.marker_id, 0.0):
            continue
        best_side[detection.marker_id] = side
        found[detection.marker_id] = estimate_marker_pose(
            bundle, detection, sizes[detection.marker_id]
        )
    return found


# ---------------- 00 자가 점검 (D08 5.1) ----------------
@dataclass
class CalibrationResult:
    """check_calibration 의 결과."""

    #: 결과 코드: OK / fail_code(211) / NODE_TIMEOUT(206, 기준 위치를 아직 안 잼)
    code: int
    #: 위치 오차 (m). 못 쟀으면 0
    position_error_m: float = 0.0
    #: 각도 오차 (rad). 못 쟀으면 0
    angle_error_rad: float = 0.0
    #: 잰 기준 마커 (debug_image 용). 못 찾았으면 None
    pose: MarkerPose | None = None
    #: 사람이 읽는 설명 (로그)
    detail: str = ""


def skipped_calibration() -> CalibrationResult:
    """기준 마커 점검을 끈 때(vision.yaml calibration.check_enabled: false)의 결과. 늘 OK 다.

    [호출] check_calibration 맨 앞, node.py check_calibration 콜백 (영상을 받기 전에)
    [!] 오차 값은 재지 않았으므로 0 이다. C 는 코드만 보고 자가 점검을 통과시킨다.
    [이력] 12-02 문강호 추가
    """
    return CalibrationResult(
        codes.OK,
        detail="기준 마커 점검 꺼짐 (vision.yaml calibration.check_enabled: false). 건너뜀",
    )


def check_calibration(bundle: FrameBundle, config: VisionConfig) -> CalibrationResult:
    """기준 마커를 재서 cell.yaml 위치와 비교한다 (D08 5.1).

    [호출] node.py check_calibration 콜백 (C 가 00 자가 점검에서 BOX_VIEW 로 보낸 뒤)
    [반환] 위치 ≤ 3 mm, 각도 ≤ 2° 면 OK. 마커를 못 찾거나 기준을 넘으면 211.
           cell.yaml ref_marker.xyz_m 이 null 이면 206 (비교할 기준이 없다)
           vision.yaml calibration.check_enabled 가 false 면 영상을 보지 않고 OK (12-02 추가)
    """
    calibration = config.calibration
    if not calibration.check_enabled:
        return skipped_calibration()
    reference_marker = config.ref_marker
    if reference_marker.xyz_m is None:
        return CalibrationResult(
            codes.NODE_TIMEOUT,
            detail="cell.yaml ref_marker.xyz_m 이 null (기준 마커 위치 측정 전, D13 8.2)",
        )
    sizes = {calibration.ref_marker_id: config.markers.ref_marker_size_m}
    found = measure_markers(bundle, sizes, config.markers.dictionary, config.markers.corner_refine)
    pose = found.get(calibration.ref_marker_id)
    if pose is None:
        return CalibrationResult(
            calibration.fail_code,
            detail=(
                f"기준 마커 {calibration.ref_marker_id} 를 찾지 못함 (BOX_VIEW 화면 안인지 확인)"
            ),
        )
    position_error = float(np.linalg.norm(pose.center - np.asarray(reference_marker.xyz_m)))
    angle_error = angle_between(pose.normal, np.array([0.0, 0.0, 1.0]))
    passed = (
        position_error <= calibration.max_position_error_m
        and angle_error <= calibration.max_angle_error_rad
    )
    detail = (
        f"기준 마커 {calibration.ref_marker_id}: 위치 오차 {position_error * 1000:.2f} mm "
        f"(기준 {calibration.max_position_error_m * 1000:.1f}), "
        f"기울기 {math.degrees(angle_error):.2f}° "
        f"(기준 {math.degrees(calibration.max_angle_error_rad):.1f}), 방법 {pose.method}"
    )
    return CalibrationResult(
        codes.OK if passed else calibration.fail_code, position_error, angle_error, pose, detail
    )


# ---------------- 상자 (D08 5.4) ----------------
def box_marker_sizes(config: VisionConfig) -> dict[int, float]:
    """상자 마커 번호 → 한 변 (m). boxes.yaml marker_id 와 vision.yaml box_marker_size_mm."""
    return {box.marker_id: config.markers.box_marker_size_m for box in config.boxes.values()}


def box_planar_pose(pose: MarkerPose, config: VisionConfig) -> PlanarPose:
    """상자 마커 자세 → 상자 자세 (중심 = 마커 중심, yaw = 마커 yaw + 붙인 방향).

    [호출] locate_box, inspector.inspect_box
    [!] 붙인 방향은 vision.yaml markers.box_marker_yaw_deg (없으면 0). 12-01 실물에서 PREMIUM
        마커가 180° 거꾸로 붙어 구멍이 뒤집혀 그려진 일로 더했다.
    """
    marker_pose = pose.planar()
    turn = config.markers.box_marker_yaw_rad.get(pose.marker_id, 0.0)
    return PlanarPose(marker_pose.x, marker_pose.y, marker_pose.z, wrap_pi(marker_pose.yaw + turn))


def orientation_hint(
    bundle: FrameBundle, config: VisionConfig, box: BoxSpecification, box_pose: PlanarPose
) -> str:
    """2x2 구멍 수로 마커 방향 설정을 한 번 더 확인한다. 의심되면 알림 문장, 아니면 "".

    지금 방향에서 센 2x2 구멍 수가 n_2x2 와 다르고, 180° 돌린 방향에서는 같으면
    마커 방향(box_marker_yaw_deg)이 반대일 가능성이 크다. 판정은 바꾸지 않고 알리기만 한다
    (2x2 구멍에 블록이 차 있으면 두 방향 모두 0 개라 알리지 않는다).
    [호출] locate_box (상자 대기 자리 K2, 지그)
    """
    if count_2x2_pockets(bundle, config, box, box_pose) == box.n_2x2:
        return ""
    turned = PlanarPose(box_pose.x, box_pose.y, box_pose.z, wrap_pi(box_pose.yaw + math.pi))
    if count_2x2_pockets(bundle, config, box, turned) != box.n_2x2:
        return ""
    return (
        f" [!] 마커 방향이 180° 반대로 보임: vision.yaml markers.box_marker_yaw_deg 의 "
        f"{box.marker_id} 값을 확인 (지금 "
        f"{math.degrees(config.markers.box_marker_yaw_rad.get(box.marker_id, 0.0)):.0f}°)"
    )


def choose_box_view(
    config: VisionConfig, camera_xy: np.ndarray, found: Mapping[int, MarkerPose]
) -> str:
    """상자 대기 자리(BOX_STAGE_VIEW)를 보는지 지그(BOX_VIEW)를 보는지 정한다.

    [반환] "stage" | "jig"
    [순서] 1) 지그 자리를 알고, 보이는 상자 마커가 지그에서 JIG_MATCH_RADIUS_M 안이면 jig
           2) 지그와 대기 자리를 모두 알면, 카메라 XY 가 더 가까운 쪽
           3) 모르면 보이는 상자 마커 수: 둘 이상이면 stage
              (대기 자리는 두 상자가 함께 보임, D08 3.2)
    """
    jig = config.box_jig.xyz_m
    stages = [place.xyz_m for place in config.box_stage.values() if place.xyz_m is not None]
    if jig is not None:
        for pose in found.values():
            if math.hypot(pose.center[0] - jig[0], pose.center[1] - jig[1]) <= JIG_MATCH_RADIUS_M:
                return "jig"
        if stages:
            distance_to_jig = math.hypot(camera_xy[0] - jig[0], camera_xy[1] - jig[1])
            distance_to_stage = min(
                math.hypot(camera_xy[0] - stage_xyz[0], camera_xy[1] - stage_xyz[1])
                for stage_xyz in stages
            )
            return "jig" if distance_to_jig <= distance_to_stage else "stage"
    return "stage" if len(found) >= 2 else "jig"


def hole_footprint(hole_size: str, unit_m: float) -> tuple[float, float]:
    """구멍에 드는 블록 윗면의 반폭 (u, v). u 는 구멍 yaw 방향(손가락이 닫히는 방향).

    1x1 = 25 × 25, 1x2 = 25 × 50 (긴 변이 yaw 와 직각), 2x2 바탕 = 50 × 50 (D12 6.1).
    [주의] boxes.yaml 은 yaw_deg 를 손가락 축으로 적었다고 본다
           (cell.yaml place_yaw_offset_deg [!]).
    """
    if hole_size == "1x1":
        return unit_m / 2.0, unit_m / 2.0
    if hole_size == "1x2":
        return unit_m / 2.0, unit_m
    return unit_m, unit_m


def _holes_region(
    box: BoxSpecification, unit_m: float, margin: float
) -> tuple[tuple[float, float], float, float]:
    """상자 좌표에서 모든 구멍을 감싼 사각형 (중심, 반폭 u, 반폭 v) + margin."""
    x_values, y_values = [], []
    for hole in box.holes:
        half_u, half_v = hole_footprint(hole.hole_size, unit_m)
        # 구멍 yaw 가 0 이 아닐 수 있어 넉넉히 큰 쪽 반폭으로 감싼다
        half_extent = max(half_u, half_v) if abs(math.sin(hole.yaw_rad)) > 1e-6 else None
        half_extent_x, half_extent_y = (
            (half_extent, half_extent) if half_extent is not None else (half_u, half_v)
        )
        x_values += [hole.x_m - half_extent_x, hole.x_m + half_extent_x]
        y_values += [hole.y_m - half_extent_y, hole.y_m + half_extent_y]
    center_x, center_y = (
        (min(x_values) + max(x_values)) / 2.0,
        (min(y_values) + max(y_values)) / 2.0,
    )
    return (
        (center_x, center_y),
        (max(x_values) - min(x_values)) / 2.0 + margin,
        (max(y_values) - min(y_values)) / 2.0 + margin,
    )


def box_height_map(
    bundle: FrameBundle,
    config: VisionConfig,
    box: BoxSpecification,
    box_pose: PlanarPose,
    margin: float,
):
    """상자 좌표에 맞춘 높이 지도 (구멍들을 감싼 사각형 + margin)."""
    (center_x, center_y), half_u, half_v = _holes_region(box, config.block.unit_m, margin)
    x, y = from_local(
        np.array(center_x), np.array(center_y), (box_pose.x, box_pose.y), box_pose.yaw
    )
    return build_height_map(
        bundle, (float(x), float(y)), box_pose.yaw, half_u, half_v, BOX_GRID_RESOLUTION_M
    )


def count_2x2_pockets(
    bundle: FrameBundle, config: VisionConfig, box: BoxSpecification, box_pose: PlanarPose
) -> int:
    """상자의 2x2 구멍 수를 깊이로 센다 (D08 5.4의 1, K2 확인).

    2x2 구멍은 받침판을 지나 상자 바닥까지 내려가므로, 마커 면(받침판 윗면)보다
    받침판 높이의 절반 넘게 낮은 덩어리를 2x2 구멍으로 센다. 구멍 위치 표(xy)가 조금 틀려도 되게
    구멍 하나하나가 아니라 구멍들을 감싼 범위 안의 깊은 덩어리 수를 센다.
    """
    height_map = box_height_map(bundle, config, box, box_pose, POCKET_MARGIN_M)
    deep_z = box_pose.z - config.box_structure.plate_above_floor_m / 2.0
    deep = np.isfinite(height_map.z) & (height_map.z < deep_z)
    label_count, labels = cv2.connectedComponents(deep.astype(np.uint8), connectivity=8)
    min_cells = POCKET_MIN_AREA_RATIO * (2.0 * config.block.unit_m) ** 2 / height_map.resolution**2
    return sum(
        1 for label in range(1, label_count) if np.count_nonzero(labels == label) >= min_cells
    )


def hole_interior(
    height_map, config: VisionConfig, box_pose: PlanarPose, hole: HoleSpecification
) -> np.ndarray:
    """높이 지도에서 구멍 안쪽 칸 (cell_count_v, cell_count_u) bool.

    구멍 = 블록 윗면 + 여유(hole_clearance_mm, 양쪽 합)이고, 가장자리 hole_edge_margin_mm 는 뺀다
    (비스듬히 볼 때 보이는 가이드 벽과 번진 깊이 픽셀, vision.yaml inspect).
    """
    inspect_rules = config.inspect
    half_u, half_v = hole_footprint(hole.hole_size, config.block.unit_m)
    grow = inspect_rules.hole_clearance_m / 2.0 - inspect_rules.hole_edge_margin_m
    x, y = from_local(
        np.array(hole.x_m), np.array(hole.y_m), (box_pose.x, box_pose.y), box_pose.yaw
    )
    return height_map.rectangle_mask(
        (float(x), float(y)), half_u + grow, half_v + grow, box_pose.yaw + hole.yaw_rad
    )


def hole_occupied(height_map, mask: np.ndarray, seat_z: float, min_height: float) -> bool:
    """구멍 안에 블록이 놓이는 면보다 min_height 넘게 높은 칸이 OCCUPIED_MIN_SHARE 이상이면 True."""
    z = height_map.z[mask]
    z = z[np.isfinite(z)]
    if len(z) == 0:
        return False
    return float(np.mean(z > seat_z + min_height)) >= OCCUPIED_MIN_SHARE


@dataclass
class HoleResult:
    """LocateBox 의 구멍 하나 (HoleTarget.msg)."""

    hole_index: int
    hole_size: str
    #: 구멍 중심 (base). 높이는 가이드 벽 윗면 (HoleTarget.msg)
    pose: PlanarPose
    #: 상자 yaw + 구멍 yaw (rad). fake_vision 과 같은 정의
    yaw: float
    occupied: bool


@dataclass
class LocateResult:
    """locate_box 의 결과."""

    code: int
    #: 읽은 상자 종류. 못 찾으면 ""
    box_type: str = ""
    #: 상자 좌표 (상자 안 마커 중심). 못 찾으면 None
    box_pose: PlanarPose | None = None
    holes: list[HoleResult] = field(default_factory=list)
    #: "stage" | "jig"
    view: str = ""
    #: 상자 대기 자리에서 센 2x2 구멍 수 (지그에서는 None)
    n_2x2: int | None = None
    #: 사람이 읽는 설명 (로그)
    detail: str = ""
    #: 쓴 마커 (debug_image)
    marker: MarkerPose | None = None


def measure_holes(
    bundle: FrameBundle, config: VisionConfig, box: BoxSpecification, box_pose: PlanarPose
) -> list[HoleResult]:
    """상자 자세로 구멍마다 중심(base)과 찼는지를 잰다.

    [호출] locate_box (지그), live_view.draw_live (대시보드 실시간 검출 표시, 12-02 추가)
    [반환] 상자의 구멍 순서대로 HoleResult. 높이는 가이드 벽 윗면 (HoleTarget.msg)
    [!] 12-02 문강호 locate_box 지그 부분을 함수로 뺐다 (동작은 같다)
    """
    height_map = box_height_map(bundle, config, box, box_pose, config.inspect.hole_clearance_m)
    structure = config.box_structure
    holes = []
    for hole in box.holes:
        x, y = from_local(
            np.array(hole.x_m), np.array(hole.y_m), (box_pose.x, box_pose.y), box_pose.yaw
        )
        mask = hole_interior(height_map, config, box_pose, hole)
        seat_z = box_pose.z + structure.seat_z(hole.hole_size)
        holes.append(
            HoleResult(
                hole_index=hole.hole_index,
                hole_size=hole.hole_size,
                pose=PlanarPose(
                    float(x),
                    float(y),
                    box_pose.z + structure.guide_wall_m,
                    wrap_pi(box_pose.yaw + hole.yaw_rad),
                ),
                yaw=wrap_pi(box_pose.yaw + hole.yaw_rad),
                occupied=hole_occupied(
                    height_map, mask, seat_z, config.inspect.occupied_min_height_m
                ),
            )
        )
    return holes


def locate_box(bundle: FrameBundle, config: VisionConfig, expected_box_type: str) -> LocateResult:
    """상자 안 마커로 상자 종류·위치를 확인한다 (D08 5.4).

    [호출] node.py locate_box 콜백 (C 가 05 상자 꺼내기에서 BOX_STAGE_VIEW 와 BOX_VIEW 에서 한 번씩)
    [반환] 상자 대기 자리: OK(box_type, box_pose, holes 비움) / 204 K1(box_type "") / 204 K2
           지그: OK(holes 채움, occupied 표시) / 204 (마커 없음, 종류 다름)
    """
    found = measure_markers(
        bundle, box_marker_sizes(config), config.markers.dictionary, config.markers.corner_refine
    )
    view = choose_box_view(config, bundle.camera_position(), found)
    expected = config.boxes.get(expected_box_type) if expected_box_type else None
    if expected_box_type and expected is None:
        return LocateResult(
            codes.BOX_PROBLEM, view=view, detail=f"모르는 상자 종류 {expected_box_type}"
        )

    if expected is not None:
        target = expected if expected.marker_id in found else None
    else:
        # 종류를 안 주면 보이는 상자 마커 중 번호가 가장 작은 것 (fake_vision 과 같은 너그러움)
        ids = sorted(found)
        target = config.box_by_marker(ids[0]) if ids else None

    if view == "stage":
        if target is None:
            return LocateResult(
                codes.BOX_PROBLEM, view=view, detail="K1: 상자 대기 자리에 그 종류의 마커가 없음"
            )
        pose = found[target.marker_id]
        box_pose = box_planar_pose(pose, config)
        pocket_count = count_2x2_pockets(bundle, config, target, box_pose)
        if pocket_count != target.n_2x2:
            # K2: 마커와 2x2 구멍 수가 다르다. 구멍 수로 짐작되는 종류를 box_type 에 넣는다
            guess = [box.box_type for box in config.boxes.values() if box.n_2x2 == pocket_count]
            return LocateResult(
                codes.BOX_PROBLEM,
                box_type=guess[0] if len(guess) == 1 else "",
                box_pose=box_pose,
                view=view,
                n_2x2=pocket_count,
                detail=(
                    f"K2: {target.box_type} 마커인데 2x2 구멍이 {pocket_count}개 "
                    f"(기대 {target.n_2x2})" + orientation_hint(bundle, config, target, box_pose)
                ),
                marker=pose,
            )
        return LocateResult(
            codes.OK,
            target.box_type,
            box_pose,
            [],
            view,
            pocket_count,
            f"상자 대기 자리 {target.box_type}, 2x2 구멍 {pocket_count}개",
            pose,
        )

    # ---------------- 지그 (BOX_VIEW) ----------------
    if target is None:
        others = [config.box_by_marker(marker_id) for marker_id in sorted(found)]
        other = others[0].box_type if others and others[0] is not None else ""
        detail = (
            f"지그 상자가 {other} 이다 (주문 {expected_box_type})"
            if other
            else "지그에서 상자 마커를 찾지 못함"
        )
        return LocateResult(codes.BOX_PROBLEM, box_type=other, view=view, detail=detail)
    pose = found[target.marker_id]
    box_pose = box_planar_pose(pose, config)
    holes = measure_holes(bundle, config, target, box_pose)
    busy = [hole.hole_index for hole in holes if hole.occupied]
    detail = f"지그 상자 {target.box_type}, 찬 구멍 {busy if busy else '없음'}, 마커 {pose.method}"
    detail += orientation_hint(bundle, config, target, box_pose)
    return LocateResult(codes.OK, target.box_type, box_pose, holes, view, None, detail, pose)
