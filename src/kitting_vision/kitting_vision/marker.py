"""
==============================================================================
marker.py
ArUco 마커 검출과 자세 추정, 그리고 마커 자세로 하는 계산이다 (D08 6절).

마커는 세 가지다 (종류·번호·크기는 제안, D08 10절 5번 미정).
    기준 마커   ID 0,  40 mm  작업대에 고정. CheckCalibration 이 쓴다
    상자 마커   ID 10, 30 mm  BASIC 상자 윗판. LocateBox·InspectBox 가 쓴다
    상자 마커   ID 11, 30 mm  PREMIUM 상자 윗판
마커 좌표계는 중심이 원점, z는 마커 면에서 나오는 방향(놓인 마커는 위), x는 인쇄한
마커의 오른쪽이다. 상자 마커의 x축은 상자 긴 변과 나란히 붙인다 (D12 6.2).

[순서] measure_markers (서비스마다 한 번)
         1) detect_markers    : 영상에서 마커 모서리 4개와 번호를 찾는다 (OpenCV)
         2) solve_marker_pose : solvePnP(IPPE_SQUARE)로 방향과 xy를 얻는다 (OpenCV)
         3) refine_with_depth : 마커 안쪽 깊이에 평면을 맞춰 거리(z)를 보정한다
            (PnP만 쓰면 거리 방향 오차가 크다, D08 6절)
         4) T_base_marker = T_base_cam · T_cam_marker
[사용] found = measure_markers(bgr, depth_m, intr, dist, t_base_cam, sizes, "DICT_4X4_50")
       pos_err, ang_err = calibration_error(found[0], cfg.ref_marker)
[설정] vision.yaml markers, calibration / boxes.yaml marker_id / cell.yaml ref_marker
[근거] D08 5.1, 5.4, 6절, D06 2.1 (상자 좌표계), D12 6.2·6.3·7.3, NFR-01, 시험 VT-4·VT-5
[!] OpenCV(cv2)는 함수 안에서 import 한다. 검출과 PnP만 OpenCV 가 필요하고, 나머지
    (깊이 보정, 오차 계산, 구멍 자세)는 numpy 만으로 돌아 OpenCV 없이 시험한다.
[설계서와의 차이] (모두 제안)
    1) CheckCalibration 의 각도 오차: cell.yaml ref_marker 에는 위치(xyz_m)만 있고 기준
       방향이 없다 (D09 9.1). 그래서 '마커 법선이 base z에서 기운 각도'를 각도 오차로
       본다 (작업대가 base 와 수평이라고 가정). ref_marker 에 yaw_deg 를 더하면 그 차이도
       함께 보고 큰 쪽을 돌려준다.
    2) HoleTarget.yaw: D07은 '구멍의 긴 축 방향, 1x1은 0'이라 하고, boxes.yaml 의 yaw_deg 는
       '손가락이 닫히는 방향'이며 모든 구멍이 0이다 (D12 6.3). B는 yaw + 90도 방향으로
       닫으므로 (D09 4.4), 여기서는 모든 크기에 '손가락 방향 + 90도'를 돌려준다.
       1x1도 0이 아니다. 그래야 모든 구멍에서 손가락이 상자 x축으로 닫힌다 (D12 6.1 간격).
==============================================================================
"""

from __future__ import annotations

import math
from typing import Any, Mapping

import numpy as np

from kitting_vision import geometry
from kitting_vision.config import HoleSpec, RefMarker
from kitting_vision.geometry import Intrinsics


def _require_cv2() -> Any:
    """OpenCV 모듈을 돌려준다. 없으면 무엇을 설치해야 하는지 알려 준다.

    [예외] RuntimeError — OpenCV 나 aruco 모듈이 없을 때 (package.xml 의 python3-opencv)
    """
    try:
        import cv2
    except ImportError as e:
        raise RuntimeError("OpenCV(cv2)가 없습니다: sudo apt install python3-opencv") from e
    if not hasattr(cv2, "aruco"):
        raise RuntimeError("cv2.aruco 가 없습니다. contrib 모듈이 든 OpenCV 가 필요합니다")
    return cv2


# ---------------- 검출과 PnP (OpenCV) ----------------
def detect_markers(gray: np.ndarray, dictionary: str) -> dict[int, np.ndarray]:
    """영상에서 ArUco 마커를 찾는다.

    [인자] gray: (H, W) uint8 흑백 영상. dictionary: cv2.aruco 사전 이름 ("DICT_4X4_50")
    [반환] 마커 번호 → 모서리 (4, 2) float32, 픽셀. 순서는 왼쪽 위부터 시계 방향
    [주의] OpenCV 4.7에서 aruco API가 바뀌었다. Humble 기본(4.5)과 새 버전을 모두 받는다.
           모서리는 부화소로 다듬는다 (D08 7.2 '픽셀 크기').
    """
    cv2 = _require_cv2()
    aruco = cv2.aruco
    dict_id = getattr(aruco, dictionary)
    if hasattr(aruco, "ArucoDetector"):  # OpenCV 4.7 이상
        params = aruco.DetectorParameters()
        params.cornerRefinementMethod = aruco.CORNER_REFINE_SUBPIX
        detector = aruco.ArucoDetector(aruco.getPredefinedDictionary(dict_id), params)
        corners, ids, _ = detector.detectMarkers(gray)
    else:  # OpenCV 4.6 이하
        params = aruco.DetectorParameters_create()
        params.cornerRefinementMethod = aruco.CORNER_REFINE_SUBPIX
        corners, ids, _ = aruco.detectMarkers(
            gray, aruco.Dictionary_get(dict_id), parameters=params
        )
    if ids is None:
        return {}
    return {
        int(i): np.asarray(c, dtype=np.float32).reshape(4, 2)
        for i, c in zip(ids.ravel(), corners, strict=True)
    }


def marker_object_points(size_m: float) -> np.ndarray:
    """마커 좌표계에서 본 모서리 4개 (4, 3). IPPE_SQUARE 가 요구하는 순서다."""
    h = size_m / 2.0
    return np.array([[-h, h, 0.0], [h, h, 0.0], [h, -h, 0.0], [-h, -h, 0.0]], dtype=np.float64)


def solve_marker_pose(
    corners: np.ndarray, size_m: float, intr: Intrinsics, dist: np.ndarray | None
) -> np.ndarray | None:
    """모서리 4개로 solvePnP(IPPE_SQUARE)를 풀어 T_cam_marker 를 구한다 (D08 6절).

    [인자] corners: (4, 2) 픽셀. size_m: 인쇄한 마커의 한 변 (m). dist: 왜곡 계수 (없으면 0)
    [반환] 4×4 변환. 풀지 못하면 None
    """
    cv2 = _require_cv2()
    camera = np.array([[intr.fx, 0, intr.cx], [0, intr.fy, intr.cy], [0, 0, 1]], dtype=np.float64)
    coeffs = np.zeros(5) if dist is None or len(dist) == 0 else np.asarray(dist, dtype=np.float64)
    ok, rvec, tvec = cv2.solvePnP(
        marker_object_points(size_m),
        np.asarray(corners, dtype=np.float64).reshape(4, 1, 2),
        camera,
        coeffs,
        flags=cv2.SOLVEPNP_IPPE_SQUARE,
    )
    if not ok:
        return None
    rotation, _ = cv2.Rodrigues(rvec)
    return geometry.make_transform(rotation, tvec.reshape(3))


# ---------------- 깊이로 거리 보정 (numpy) ----------------
def polygon_mask(shape_hw: tuple[int, int], corners: np.ndarray) -> np.ndarray:
    """볼록 사각형(마커 모서리) 안쪽 픽셀을 True 로 한 마스크를 만든다.

    [인자] shape_hw: (H, W). corners: (4, 2) 픽셀, 한 방향으로 도는 순서
    """
    height, width = shape_hw
    pts = np.asarray(corners, dtype=float).reshape(-1, 2)
    u0, v0 = np.floor(pts.min(axis=0)).astype(int)
    u1, v1 = np.ceil(pts.max(axis=0)).astype(int) + 1
    u0, v0, u1, v1 = max(0, u0), max(0, v0), min(width, u1), min(height, v1)
    mask = np.zeros((height, width), dtype=bool)
    if u1 <= u0 or v1 <= v0:
        return mask
    uu, vv = np.meshgrid(np.arange(u0, u1), np.arange(v0, v1))
    # 모든 변에 대해 같은 쪽에 있으면 안쪽이다 (외적의 부호가 모두 같다)
    signs = []
    for i in range(len(pts)):
        a, b = pts[i], pts[(i + 1) % len(pts)]
        signs.append((b[0] - a[0]) * (vv - a[1]) - (b[1] - a[1]) * (uu - a[0]))
    stacked = np.stack(signs)
    mask[v0:v1, u0:u1] = np.all(stacked >= 0, axis=0) | np.all(stacked <= 0, axis=0)
    return mask


def refine_with_depth(t_cam_marker: np.ndarray, cam_points: np.ndarray) -> np.ndarray:
    """마커 안쪽 깊이 점에 평면을 맞춰 PnP 결과의 거리를 보정한다 (D08 6절).

    마커 중심을 지나는 시선(카메라 원점 → PnP 중심)이 그 평면과 만나는 점을 새 중심으로
    삼는다. 방향과 영상에서의 위치(xy)는 PnP 값을 그대로 둔다.

    [인자] t_cam_marker: PnP로 구한 4×4. cam_points: 마커 안쪽 점 (N, 3), 광학 좌표계
    [반환] 보정한 4×4. 점이 모자라거나 시선이 평면과 나란하면 입력을 그대로 돌려준다
    """
    pts = np.asarray(cam_points, dtype=float).reshape(-1, 3)
    pts = pts[np.all(np.isfinite(pts), axis=1)]
    plane = geometry.fit_plane(pts)
    if plane is None:
        return t_cam_marker
    centroid, normal = plane
    center = t_cam_marker[:3, 3]
    distance = float(np.linalg.norm(center))
    if distance <= 0:
        return t_cam_marker
    ray = center / distance
    denom = float(normal @ ray)
    if abs(denom) < 1e-6:
        return t_cam_marker
    scale = float(normal @ centroid) / denom
    if not math.isfinite(scale) or scale <= 0:
        return t_cam_marker
    refined = t_cam_marker.copy()
    refined[:3, 3] = ray * scale
    return refined


def measure_markers(
    bgr: np.ndarray,
    depth_m: np.ndarray,
    intr: Intrinsics,
    dist: np.ndarray | None,
    t_base_cam: np.ndarray,
    sizes_m: Mapping[int, float],
    dictionary: str,
) -> dict[int, np.ndarray]:
    """영상에서 마커를 찾아 base_link 기준 자세를 구한다.

    [호출] node.py 의 CheckCalibration, LocateBox, InspectBox 콜백
    [인자] bgr: (H, W, 3) 컬러 영상. depth_m: (H, W) 깊이 (m, 0은 측정 실패)
           sizes_m: 마커 번호 → 한 변 (m). 여기에 없는 번호는 무시한다
    [반환] 마커 번호 → T_base_marker (4×4). 못 찾은 마커는 빠진다
    [예외] RuntimeError — OpenCV 가 없을 때
    """
    cv2 = _require_cv2()
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    cam_points = geometry.depth_to_points(depth_m, intr, np.eye(4))  # 광학 좌표계 그대로
    found: dict[int, np.ndarray] = {}
    for marker_id, corners in detect_markers(gray, dictionary).items():
        if marker_id not in sizes_m:
            continue
        t_cam_marker = solve_marker_pose(corners, sizes_m[marker_id], intr, dist)
        if t_cam_marker is None:
            continue
        inside = polygon_mask(depth_m.shape, corners)
        t_cam_marker = refine_with_depth(t_cam_marker, cam_points[inside])
        found[marker_id] = t_base_cam @ t_cam_marker
    return found


# ---------------- 마커 자세로 하는 계산 (numpy) ----------------
def calibration_error(t_base_marker: np.ndarray, ref: RefMarker) -> tuple[float, float]:
    """기준 마커를 잰 자세와 cell.yaml 기록값의 차이를 구한다 (D08 5.1의 2).

    [인자] ref: cell.yaml ref_marker. xyz_m 이 채워져 있어야 한다
    [반환] (위치 오차 m, 각도 오차 rad)
    [주의] 각도 오차의 뜻은 머리말 [설계서와의 차이] 1을 본다.
    """
    assert ref.xyz_m is not None
    position_error = float(np.linalg.norm(t_base_marker[:3, 3] - np.asarray(ref.xyz_m)))
    angle_error = geometry.tilt_from_normal(t_base_marker[:3, 2])
    if ref.yaw_rad is not None:
        diff = geometry.yaw_of(t_base_marker[:3, :3]) - ref.yaw_rad
        diff = abs((diff + math.pi) % (2.0 * math.pi) - math.pi)
        angle_error = max(angle_error, diff)
    return position_error, angle_error


def hole_transform(t_base_box: np.ndarray, hole: HoleSpec) -> np.ndarray:
    """상자 자세와 boxes.yaml 의 구멍 위치로 구멍 윗면 중심의 자세를 구한다 (D08 5.4의 2).

    [반환] T_base_hole (4×4). 원점은 윗판 높이의 구멍 중심, x는 손가락이 닫히는 방향
    """
    local = geometry.make_transform(
        geometry.rot_z(hole.yaw_rad), np.array([hole.xy_m[0], hole.xy_m[1], 0.0])
    )
    return t_base_box @ local


def hole_long_axis_yaw(t_base_hole: np.ndarray) -> float:
    """HoleTarget.yaw 로 내보낼 '구멍의 긴 축 방향'을 구한다 (rad, base_link).

    [반환] 손가락이 닫히는 방향 + 90도. 범위 -π/2 초과 ~ +π/2 이하
    [주의] 1x1과 2x2도 같은 규칙으로 돌려준다. 머리말 [설계서와의 차이] 2를 본다.
           팀이 D07의 뜻을 다르게 정하면 이 함수 한 곳만 고친다.
    """
    return geometry.wrap_half_pi(geometry.yaw_of(t_base_hole[:3, :3]) + math.pi / 2.0)
