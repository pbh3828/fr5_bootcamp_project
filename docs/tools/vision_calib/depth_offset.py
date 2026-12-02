#!/usr/bin/env python3
"""
==============================================================================
depth_offset.py  -  깊이 치우침 재기(매뉴얼 3.4)와 CT-6 확인(매뉴얼 4.8)
==============================================================================
D435 깊이 값이 실제 거리보다 얼마나 길게(또는 짧게) 나오는지 재서 vision.yaml
camera.depth_offset_mm 에 넣을 값을 알려 주고, 넣은 뒤 CT-6 으로 다시 확인한다.
사진은 frame_capture.py grab 으로 찍은 폴더(frames.yaml + 컬러·깊이 PNG)를 그대로 읽는다.

[하위 명령]
  report    ChArUco 보드를 0.3, 0.4, 0.5 m 에서 정면으로 찍은 폴더를 읽어, 장마다
            '깊이 − 보드 평면까지의 실제 거리' 중앙값을 구하고 depth_offset_mm 값을 제안한다 (3.4)
  ct6       기준 마커(ID 0)를 찍은 폴더를 읽어, 깊이로 잰 마커 면의 높이(base_link z)를
            TCP 로 잰 높이(cell.yaml ref_marker.xyz_m 의 z)와 비교한다. 2 mm 안이면 합격 (CT-6)
  selftest  합성 사진과 합성 깊이(치우침 3 mm)로 두 계산을 점검한다 (ROS·카메라 없이)

[순서] report (매뉴얼 3.4)
  1) 보드를 작업대에 평평하게 놓고, 카메라가 보드를 정면으로 보게 로봇을 세운다.
  2) 0.3, 0.4, 0.5 m 세 높이에서 frame_capture.py grab --label DEPTH 로 한 장씩(또는 두 장씩) 찍는다.
  3) python3 depth_offset.py report <폴더> --session <Hand-Eye 촬영 폴더>/session.yaml
  4) 보고서의 '제안 값'을 vision.yaml camera.depth_offset_mm 에 넣는다.
     거리마다 2 mm 넘게 다르면 넣지 말고 RealSense Viewer 의 On-Chip 보정을 한 뒤 다시 잰다.
[순서] ct6 (매뉴얼 4.8, CT-6)
  1) depth_offset_mm 을 넣은 vision.yaml 로 kitting_vision 을 켠다 (flange → camera_link TF).
  2) 기준 마커가 보이는 자세 두세 곳에서 frame_capture.py grab --label CT6 --vision-yaml ... 로 찍는다.
  3) python3 depth_offset.py ct6 <폴더> --cell-yaml .../cell.yaml --session .../session.yaml

[계산] report
  - 보드 자세(solvePnP, 왜곡 계수 포함)로 카메라에서 본 보드 평면을 구한다.
  - 보드 영역 픽셀마다 '그 픽셀 광선이 보드 평면과 만나는 깊이'(실제 거리)를 계산하고,
    깊이 영상 값과의 차이를 모아 중앙값을 낸다. 보드가 조금 기울어도 맞게 비교하려는 것이다.
  - [!] 광선은 왜곡 없는 핀홀로 계산한다. 컬러에 맞춘 깊이 영상(aligned_depth_to_color)은
    드라이버가 camera_info 의 왜곡 0 값으로 만들기 때문이다 (vision.yaml distortion_coefficients 주석).
  - 제안 값 = 장별 중앙값의 평균. frame_source.py 는 '읽은 깊이 − depth_offset_mm = 실제 거리'로 쓴다.
[계산] ct6
  - 컬러에서 마커 네 모서리를 찾고, 마커 안쪽(가운데 60 %) 깊이 픽셀을 핀홀로 3차원 점으로 바꾼다.
  - 기록된 depth_offset_mm(또는 --offset)을 빼고, base_link ← 광학 좌표계 TF 로 옮긴 뒤 z 중앙값을 낸다.

[주의]
  - 실제 거리는 보드 인쇄 크기에 비례한다. 사각형 한 변이 1 % 크게 인쇄되었으면 0.4 m 에서
    4 mm 틀린다. Hand-Eye 때 캘리퍼스로 잰 값(session.yaml board.square_mm)을 쓴다.
  - 보드의 검은 칸은 깊이가 비기 쉽다. 장마다 '깊이 있는 픽셀 비율'이 50 % 아래면 경고한다.
    조명을 바꾸거나 거리를 조금 바꿔 다시 찍는다.
  - 이 스크립트는 vision.yaml 과 cell.yaml 을 고치지 않는다. 읽기만 한다.
  - ct6 은 frames.yaml 의 base_from_camera TF 가 있어야 한다 (kitting_vision 을 켜고 찍은 묶음).
    없으면 --hand-eye 로 hand_eye.yaml 을 주고, grab 을 --wrist-frame flange 로 찍었어야 한다.

[설계서와의 차이]
  - 매뉴얼 3.4 는 '보드 자세로 구한 거리와 보드 영역 깊이 중앙값 비교'만 적었다. 이 스크립트는
    픽셀마다 평면까지 거리를 계산해 비교한다 (보드가 기울어도 맞음). 결과의 뜻은 같다 (제안).
  - 거리에 따라 차이가 커지는지(기울기, mm/m)를 함께 보여 준다. 크면 On-Chip 보정이 필요하다는 신호다.

의존성: numpy, OpenCV(aruco 포함), PyYAML. ROS 는 쓰지 않는다 (찍기는 frame_capture.py).
        같은 폴더의 hand_eye_solve.py(ChArUco 보드)와 frame_capture.py(폴더 읽기)를 import 한다.
작성: 11-29 (A 파트 도구, 제안). 저장소에 넣을 때는 kitting_bringup/scripts/ 를 제안한다.

[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  np, cv2, yaml: NumPy, OpenCV, PyYAML 패키지 (관례 이름)
  K: 카메라 내부 행렬 3×3 (fx, fy, cx, cy). dist: 렌즈 왜곡 계수 [k1, k2, p1, p2, k3]
  solvePnP: 3차원 점과 영상 점으로 카메라 → 물체 자세를 구하는 OpenCV 함수 (Perspective-n-Point)
  R, t: 회전 행렬 3×3, 이동 벡터 3개 (m). 카메라에서 본 보드(또는 마커) 자세
  reproj_px: 재투영 오차 (px). 찾은 모서리와 자세로 다시 그린 모서리의 거리
  ArUco, ChArUco: 사각 마커, 체스판 + 마커 보정 보드 (cv2.aruco)
  DICT_4X4_50: 셀 마커 사전 이름 (D08). 보드는 DICT_5X5_100
  TF: ROS 좌표계 변환. base_from_camera 는 base_link ← 광학 좌표계 변환
  quat, xyzw: 쿼터니언(회전) 네 성분과 그 순서
  median, IQR: 중앙값, 사분위 범위(가운데 50 % 값의 폭). 퍼짐을 보는 값
  polyfit: 최소 제곱 직선 맞춤 (기울기, 절편)
  On-Chip 보정: RealSense Viewer 의 깊이 자체 보정 기능 (On-Chip Calibration)
"""

from __future__ import annotations

import argparse
import math
import os
import sys
import tempfile

import cv2
import numpy as np
import yaml

# 같은 폴더의 도구를 import 한다 (hand_eye_solve.py, frame_capture.py)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import frame_capture
import hand_eye_solve

# ==============================================================================
# 기준값                                                     (매뉴얼 3.4, 4.8)
# ==============================================================================

#: 거리마다 치우침이 이보다 더 다르면 On-Chip 보정을 권한다 (mm, 매뉴얼 3.4 의 3번)
MAX_SPREAD_MM = 2.0
#: CT-6 합격 기준. 깊이로 잰 마커 높이와 TCP 로 잰 높이 차이 (mm, D13 CT-6)
CT6_MAX_MM = 2.0
#: 보드 영역 안에서 깊이 있는 픽셀 비율이 이보다 낮으면 경고 (0~1)
MIN_VALID_RATIO = 0.5
#: 보드 영역을 안쪽으로 줄이는 폭 (px). 보드 테두리의 깊이 번짐을 피한다
BOARD_ERODE_PX = 8
#: 마커 안쪽 몇 %를 쓰는지 (0~1). 가장자리 흰 테두리와 번짐을 피한다
MARKER_INNER_SCALE = 0.6
#: 셀 마커 사전 (D08, cell.yaml ref_marker 와 같음)
CELL_MARKER_DICT = "DICT_4X4_50"
#: 셀 기준 마커 ID (cell.yaml ref_marker.id)
REF_MARKER_ID = 0
#: 매뉴얼 3.4 의 세 거리 (m). 보고서에서 빠진 거리를 알려 줄 때만 쓴다
PLANNED_DISTANCES_M = (0.3, 0.4, 0.5)


# ==============================================================================
# 입력 읽기 (보드 규격, 카메라 왜곡, 기준 높이)
# ==============================================================================


def read_yaml(path: str) -> dict:
    """YAML 파일 하나를 읽는다. [예외] 없으면 SystemExit (경로를 잘못 준 것)"""
    full = os.path.expanduser(path)
    if not os.path.isfile(full):
        sys.exit(f"[Depth] 파일을 찾지 못했습니다: {full}")
    with open(full, encoding="utf-8") as file:
        return yaml.safe_load(file) or {}


def parse_numbers(text: str) -> list[float]:
    """'0.112,-0.237,0,0,0' → [0.112, -0.237, 0.0, 0.0, 0.0]"""
    return [float(part) for part in text.split(",") if part.strip()]


def choose_distortion(args: argparse.Namespace, camera_info: dict) -> tuple[np.ndarray, str]:
    """보드·마커 자세 계산에 쓸 왜곡 계수와 그 출처를 고른다.

    [순서] --dist > --vision-yaml camera.distortion_coefficients > --session camera.dist
           > frames.yaml 의 camera_info d (드라이버 값, D435 는 0)
    [!] 왜곡은 자세(solvePnP)에만 쓴다. 깊이 픽셀 광선은 핀홀로 계산한다 (머리말 [계산])
    """
    if args.dist:
        return np.asarray(parse_numbers(args.dist), dtype=float), "--dist"
    if args.vision_yaml:
        camera = read_yaml(args.vision_yaml).get("camera") or {}
        if camera.get("distortion_coefficients") is not None:
            values = np.asarray(camera["distortion_coefficients"], dtype=float)
            return values, "vision.yaml"
    if args.session:
        camera = read_yaml(args.session).get("camera") or {}
        if camera.get("dist") is not None:
            return np.asarray(camera["dist"], dtype=float), "session.yaml"
    return np.asarray(camera_info.get("d") or [0.0] * 5, dtype=float), "camera_info"


def choose_board(args: argparse.Namespace) -> tuple[hand_eye_solve.Charuco, str]:
    """보드 규격을 고른다. --square-mm/--marker-mm > --session board > 기본값(D13 7.1)."""
    board_values = None
    source = "기본값 (D13 7.1)"
    if args.session:
        board_values = read_yaml(args.session).get("board")
        if board_values:
            source = "session.yaml"
    if board_values is None:
        board_values = hand_eye_solve.Charuco().as_dict()
    board_values = dict(board_values)
    if args.square_mm:
        board_values["square_mm"], source = float(args.square_mm), "--square-mm"
    if args.marker_mm:
        board_values["marker_mm"] = float(args.marker_mm)
    return hand_eye_solve.Charuco.from_dict(board_values), source


def reference_height_mm(args: argparse.Namespace) -> tuple[float, str]:
    """CT-6 기준 높이(base_link z, mm)와 그 출처. --ref-z-mm > --cell-yaml ref_marker.xyz_m."""
    if args.ref_z_mm is not None:
        return float(args.ref_z_mm), "--ref-z-mm"
    if args.cell_yaml:
        marker = read_yaml(args.cell_yaml).get("ref_marker") or {}
        xyz = marker.get("xyz_m")
        if xyz is None or xyz[2] is None:
            sys.exit("[Depth] cell.yaml ref_marker.xyz_m 이 비었습니다. 매뉴얼 4.5 를 먼저 합니다.")
        return float(xyz[2]) * 1000.0, "cell.yaml"
    sys.exit("[Depth] 기준 높이가 없습니다. --cell-yaml 또는 --ref-z-mm 을 줍니다.")


def frames_of(folder: str, label: str) -> list[dict]:
    """frames.yaml 의 묶음 기록 목록. label 을 주면 그 이름표만."""
    record = frame_capture.load_record(folder)
    frames = record.get("frames") or []
    if label:
        frames = [frame for frame in frames if frame.get("label") == label]
    if not frames:
        sys.exit(f"[Depth] {folder} 에 읽을 묶음이 없습니다 (이름표 {label or '전체'}).")
    return frames


def load_raw(folder: str, entry: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """묶음 하나 → (컬러 BGR, 원래 깊이 mm (빈 칸 nan, 치우침 빼지 않음), K 3×3).

    [!] frame_capture.load_capture() 는 치우침을 뺀 값을 준다. 여기서는 원래 값이 필요해 따로 읽는다.
    """
    color = cv2.imread(os.path.join(folder, entry["color_image"]), cv2.IMREAD_COLOR)
    depth_png = cv2.imread(os.path.join(folder, entry["depth_image"]), cv2.IMREAD_UNCHANGED)
    if color is None or depth_png is None:
        sys.exit(f"[Depth] {entry['name']} 의 PNG 를 읽지 못했습니다.")
    depth_mm = depth_png.astype(np.float64) * float(entry["depth"]["unit_mm"])
    depth_mm[depth_png == 0] = np.nan
    camera_matrix = np.asarray(entry["camera_info"]["k"], dtype=float).reshape(3, 3)
    return color, depth_mm, camera_matrix


# ==============================================================================
# 계산 도우미
# ==============================================================================


def pixel_rays(camera_matrix: np.ndarray, us: np.ndarray, vs: np.ndarray) -> np.ndarray:
    """픽셀 (u, v) → 핀홀 광선 방향 (N, 3), z 성분 = 1. 깊이 z 를 곱하면 3차원 점이 된다."""
    fx, fy = camera_matrix[0, 0], camera_matrix[1, 1]
    cx, cy = camera_matrix[0, 2], camera_matrix[1, 2]
    return np.column_stack([(us - cx) / fx, (vs - cy) / fy, np.ones_like(us, dtype=float)])


def plane_depth_mm(rays: np.ndarray, rotation: np.ndarray, translation_m: np.ndarray) -> np.ndarray:
    """광선마다 보드 평면(보드 z = 0)과 만나는 곳의 깊이 z (mm).

    평면: 법선 n = R 의 셋째 열, 평면 위 한 점 = t.  광선 s·r 이 평면에 닿는 s = (n·t)/(n·r).
    r 의 z 가 1 이므로 s 가 곧 깊이 z 이다.
    """
    normal = rotation[:, 2]
    return (normal @ translation_m) / (rays @ normal) * 1000.0


def region_mask(shape: tuple, polygon_px: np.ndarray, erode_px: int) -> np.ndarray:
    """다각형 안쪽 픽셀 마스크 (bool). erode_px 만큼 안쪽으로 줄인다."""
    mask = np.zeros(shape[:2], dtype=np.uint8)
    hull = cv2.convexHull(polygon_px.astype(np.float32)).astype(np.int32)
    cv2.fillConvexPoly(mask, hull, 255)
    if erode_px > 0:
        kernel = np.ones((2 * erode_px + 1, 2 * erode_px + 1), np.uint8)
        mask = cv2.erode(mask, kernel)
    return mask > 0


def interquartile_mm(values: np.ndarray) -> float:
    """사분위 범위 (mm)."""
    q1, q3 = np.percentile(values, [25, 75])
    return float(q3 - q1)


def tilt_deg(rotation: np.ndarray) -> float:
    """보드 법선과 카메라 광축 사이 각 (도). 0 이면 정면."""
    return math.degrees(math.acos(min(1.0, abs(float(rotation[2, 2])))))


def detect_markers(gray: np.ndarray, dictionary_name: str) -> tuple[list, np.ndarray | None]:
    """ArUco 마커 찾기. OpenCV 4.7 이상(ArucoDetector)과 그 전 API 를 둘 다 지원한다.

    [반환] (모서리 목록 [각 (1, 4, 2)], ID 배열) — 못 찾으면 ([], None)
    """
    dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, dictionary_name))
    if hasattr(cv2.aruco, "ArucoDetector"):
        parameters = cv2.aruco.DetectorParameters()
        parameters.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
        corners, ids, _ = cv2.aruco.ArucoDetector(dictionary, parameters).detectMarkers(gray)
    else:
        parameters = cv2.aruco.DetectorParameters_create()
        parameters.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
        corners, ids, _ = cv2.aruco.detectMarkers(gray, dictionary, parameters=parameters)
    return list(corners), ids


def transform_matrix(saved: dict) -> np.ndarray:
    """frames.yaml / hand_eye.yaml 의 {translation_m, rotation_xyzw 또는 rotation_quat_xyzw} → 4×4."""
    quaternion = saved.get("rotation_xyzw") or saved.get("rotation_quat_xyzw")
    return hand_eye_solve.make_T(hand_eye_solve.quat_to_R(quaternion), saved["translation_m"])


def base_from_optical(entry: dict, hand_eye_path: str) -> tuple[np.ndarray | None, str]:
    """묶음 하나의 base_link ← 광학 좌표계 4×4 와 그 출처.

    [순서] 기록의 base_from_camera > (base_from_wrist · hand_eye.yaml · camera_link_from_optical)
    [!] 뒤의 방법은 grab 의 --wrist-frame 이 hand_eye.yaml parent_frame(flange)과 같아야 맞다.
    """
    transforms = entry.get("transforms") or {}
    if transforms.get("base_from_camera"):
        return transform_matrix(transforms["base_from_camera"]), "TF base_from_camera"
    if not hand_eye_path:
        return None, "base_from_camera TF 없음 (--hand-eye 로 hand_eye.yaml 을 주면 이어 붙임)"
    wrist = transforms.get("base_from_wrist")
    link_optical = transforms.get("camera_link_from_optical")
    if not wrist or not link_optical:
        return None, "base_from_wrist 또는 camera_link_from_optical TF 도 없음"
    hand_eye = read_yaml(hand_eye_path)
    if hand_eye.get("translation_m") is None:
        return None, "hand_eye.yaml 값이 비었음"
    if wrist.get("child") != hand_eye.get("parent_frame"):
        return None, (
            f"grab 의 손목 좌표계({wrist.get('child')})가 hand_eye.yaml parent_frame"
            f"({hand_eye.get('parent_frame')})과 다름. --wrist-frame 을 맞춰 다시 찍기"
        )
    matrix = transform_matrix(wrist) @ transform_matrix(hand_eye) @ transform_matrix(link_optical)
    return matrix, "base_from_wrist · hand_eye.yaml"


# ==============================================================================
# report (매뉴얼 3.4)
# ==============================================================================


def measure_board(color, depth_mm, camera_matrix, distortion, board, args) -> dict:
    """사진 한 장에서 보드 평면 대비 깊이 차이를 잰다.

    [반환] dict: ok, reason, distance_m, tilt_deg, corners, reproj_px, pixels, valid_ratio,
                 median_mm (깊이 − 실제), iqr_mm
    """
    gray = cv2.cvtColor(color, cv2.COLOR_BGR2GRAY)
    pose = hand_eye_solve.board_pose(board, gray, camera_matrix, distortion, args.min_corners)
    result = {"ok": False, "reason": pose["reason"], "corners": pose["n"]}
    if not pose["ok"]:
        return result
    result["reproj_px"] = pose["reproj_px"]
    if pose["reproj_px"] > args.max_reproj:
        result["reason"] = f"재투영 {pose['reproj_px']:.2f} px (기준 {args.max_reproj} px)"
        return result
    rotation, translation = pose["R"], np.asarray(pose["t"], dtype=float)
    centre_board = np.array(
        [board.squares_x * board.square_m / 2, board.squares_y * board.square_m / 2, 0.0]
    )
    centre_camera = rotation @ centre_board + translation
    result.update(distance_m=float(centre_camera[2]), tilt_deg=tilt_deg(rotation))
    mask = region_mask(depth_mm.shape, pose["corners"], BOARD_ERODE_PX)
    vs, us = np.nonzero(mask)
    measured = depth_mm[vs, us]
    valid = np.isfinite(measured)
    result.update(pixels=len(us), valid_ratio=float(valid.mean()) if len(us) else 0.0)
    if valid.sum() < 100:
        result["reason"] = f"보드 영역 깊이 픽셀 {int(valid.sum())}개 (100개 미만)"
        return result
    rays = pixel_rays(camera_matrix, us[valid].astype(float), vs[valid].astype(float))
    difference = measured[valid] - plane_depth_mm(rays, rotation, translation)
    result.update(
        ok=True, reason="", median_mm=float(np.median(difference)),
        iqr_mm=interquartile_mm(difference),
    )
    return result


def report(args: argparse.Namespace) -> int:
    """폴더의 묶음마다 치우침을 재고 depth_offset_mm 값을 제안한다.

    [반환] 0 = 제안 값 있음 (거리별 차이 2 mm 이하), 2 = 차이가 커서 On-Chip 보정 권함, 1 = 쓸 장 없음
    """
    frames = frames_of(args.folder, args.label)
    board, board_source = choose_board(args)
    distortion, distortion_source = choose_distortion(args, frames[0]["camera_info"])
    print(f"[Depth] 폴더 {args.folder}, 묶음 {len(frames)}개")
    print(
        f"[Depth] 보드 {board.squares_x}×{board.squares_y}, 한 변 {board.square_m * 1000:.2f} mm"
        f" ({board_source}), 왜곡 {np.round(distortion, 5).tolist()} ({distortion_source})"
    )
    print(
        f"  {'묶음':<22}{'거리 m':>8}{'기울기°':>9}{'모서리':>7}{'재투영':>8}"
        f"{'깊이 비율':>10}{'깊이−실제 mm':>14}{'IQR mm':>9}"
    )
    used = []
    for entry in frames:
        color, depth_mm, camera_matrix = load_raw(args.folder, entry)
        result = measure_board(color, depth_mm, camera_matrix, distortion, board, args)
        if not result["ok"]:
            print(f"  {entry['name']:<22}  뺌: {result['reason']}")
            continue
        warn = "  ← 깊이 빈 곳 많음" if result["valid_ratio"] < MIN_VALID_RATIO else ""
        print(
            f"  {entry['name']:<22}{result['distance_m']:>8.3f}{result['tilt_deg']:>9.1f}"
            f"{result['corners']:>7d}{result['reproj_px']:>8.2f}{result['valid_ratio']:>10.0%}"
            f"{result['median_mm']:>+14.2f}{result['iqr_mm']:>9.2f}{warn}"
        )
        used.append((entry, result))
    if not used:
        print("[Depth] 쓸 수 있는 장이 없습니다. 보드 전체가 보이게 다시 찍습니다.")
        return 1
    distances = np.array([result["distance_m"] for _, result in used])
    offsets = np.array([result["median_mm"] for _, result in used])
    recorded = {float(entry["depth"].get("offset_mm") or 0.0) for entry, _ in used}
    suggestion = float(np.mean(offsets))
    spread = float(offsets.max() - offsets.min())
    print()
    print(f"[Depth] 쓴 장 {len(used)}개, 거리 {distances.min():.2f}~{distances.max():.2f} m")
    missing = [d for d in PLANNED_DISTANCES_M if np.min(np.abs(distances - d)) > 0.04]
    if missing:
        print(f"[Depth] [주의] 매뉴얼 3.4 의 거리 중 빠진 것: {missing} m")
    if len(set(np.round(distances, 2))) >= 2:
        slope, _ = np.polyfit(distances, offsets, 1)
        print(f"[Depth] 거리에 따른 변화: {slope:+.1f} mm/m (0.1 m 당 {slope / 10:+.2f} mm)")
    print(f"[Depth] 장별 차이 범위(최대 − 최소): {spread:.2f} mm (기준 {MAX_SPREAD_MM} mm 이하)")
    if recorded != {0.0}:
        print(
            f"[Depth] [주의] 찍을 때 vision.yaml depth_offset_mm 이 {sorted(recorded)} 였습니다."
            " 위 값은 빼기 전 원래 깊이 기준이므로 그대로 새 값으로 씁니다."
        )
    if spread > MAX_SPREAD_MM:
        print("[Depth] 불합격: 거리마다 2 mm 넘게 다릅니다. depth_offset_mm 은 넣지 않습니다.")
        print("        RealSense Viewer 에서 On-Chip 보정을 한 번 하고 다시 찍습니다 (매뉴얼 3.4 의 3번).")
        return 2
    print(f"[Depth] 제안 값: camera.depth_offset_mm: {suggestion:.1f}")
    print(
        f"        #! [이력] MM-DD 이름 0.0 -> {suggestion:.1f}"
        f" (3.4 깊이 치우침, {len(used)}장, 거리별 차이 {spread:.1f} mm)"
    )
    return 0


# ==============================================================================
# ct6 (매뉴얼 4.8, CT-6)
# ==============================================================================


def measure_marker(color, depth_mm, camera_matrix, offset_mm, base_matrix) -> dict:
    """사진 한 장에서 기준 마커 면의 base_link 높이를 깊이로 잰다.

    [반환] dict: ok, reason, pixels, valid_ratio, z_mm(중앙값), iqr_mm, distance_m
    """
    gray = cv2.cvtColor(color, cv2.COLOR_BGR2GRAY)
    corners, ids = detect_markers(gray, CELL_MARKER_DICT)
    if ids is None or REF_MARKER_ID not in ids.ravel():
        return {"ok": False, "reason": f"마커 ID {REF_MARKER_ID} 를 못 찾음"}
    marker = corners[list(ids.ravel()).index(REF_MARKER_ID)].reshape(4, 2)
    centre = marker.mean(axis=0)
    inner = centre + (marker - centre) * MARKER_INNER_SCALE
    mask = region_mask(depth_mm.shape, inner, 0)
    vs, us = np.nonzero(mask)
    measured = depth_mm[vs, us]
    valid = np.isfinite(measured)
    result = {"pixels": len(us), "valid_ratio": float(valid.mean()) if len(us) else 0.0}
    if valid.sum() < 30:
        result.update(ok=False, reason=f"마커 안 깊이 픽셀 {int(valid.sum())}개 (30개 미만)")
        return result
    depth_m = (measured[valid] - offset_mm) / 1000.0
    points = pixel_rays(camera_matrix, us[valid].astype(float), vs[valid].astype(float))
    points = points * depth_m[:, None]
    points_base = points @ base_matrix[:3, :3].T + base_matrix[:3, 3]
    heights = points_base[:, 2] * 1000.0
    result.update(
        ok=True, reason="", z_mm=float(np.median(heights)), iqr_mm=interquartile_mm(heights),
        distance_m=float(np.median(depth_m)),
    )
    return result


def ct6(args: argparse.Namespace) -> int:
    """깊이로 잰 기준 마커 높이를 TCP 로 잰 높이와 비교한다 (CT-6).

    [반환] 0 = 합격 (모든 장 2 mm 안), 2 = 불합격, 1 = 쓸 장 없음
    """
    frames = frames_of(args.folder, args.label)
    reference_mm, reference_source = reference_height_mm(args)
    print(f"[CT-6] 폴더 {args.folder}, 묶음 {len(frames)}개")
    print(f"[CT-6] 기준 높이(TCP, base_link z) {reference_mm:.1f} mm ({reference_source})")
    print(f"  {'묶음':<22}{'거리 m':>8}{'치우침 mm':>10}{'깊이 비율':>10}{'깊이 z mm':>11}"
          f"{'차이 mm':>9}{'IQR mm':>8}  TF")
    differences = []
    for entry in frames:
        color, depth_mm, camera_matrix = load_raw(args.folder, entry)
        offset_mm = (
            float(args.offset) if args.offset is not None
            else float(entry["depth"].get("offset_mm") or 0.0)
        )
        base_matrix, tf_source = base_from_optical(entry, args.hand_eye)
        if base_matrix is None:
            print(f"  {entry['name']:<22}  뺌: {tf_source}")
            continue
        result = measure_marker(color, depth_mm, camera_matrix, offset_mm, base_matrix)
        if not result["ok"]:
            print(f"  {entry['name']:<22}  뺌: {result['reason']}")
            continue
        difference = result["z_mm"] - reference_mm
        differences.append(difference)
        print(
            f"  {entry['name']:<22}{result['distance_m']:>8.3f}{offset_mm:>10.1f}"
            f"{result['valid_ratio']:>10.0%}{result['z_mm']:>11.1f}{difference:>+9.2f}"
            f"{result['iqr_mm']:>8.2f}  {tf_source}"
        )
    if not differences:
        print("[CT-6] 쓸 수 있는 장이 없습니다.")
        return 1
    worst = float(np.max(np.abs(differences)))
    passed = worst <= CT6_MAX_MM
    print()
    print(
        f"[CT-6] {len(differences)}장, 평균 차이 {np.mean(differences):+.2f} mm,"
        f" 가장 큰 차이 {worst:.2f} mm (기준 {CT6_MAX_MM} mm) → {'합격' if passed else '불합격'}"
    )
    if not passed:
        print("       모든 장이 같은 쪽으로 어긋났으면 depth_offset_mm 을 다시 재고(3.4),")
        print("       장마다 다르면 Hand-Eye 방향(CT-3)이나 마커 높이(4.5)를 먼저 의심합니다.")
    return 0 if passed else 2


# ==============================================================================
# selftest (합성 자료, ROS·카메라 없이)
# ==============================================================================

#: selftest 에 넣는 깊이 치우침 (mm)
SELFTEST_OFFSET_MM = 3.0
#: selftest 깊이 잡음 표준편차 (mm)
SELFTEST_NOISE_MM = 1.0


def synthetic_view(texture: np.ndarray, texture_m_per_px: float, base_from_plane: np.ndarray,
                   base_from_camera: np.ndarray, camera_matrix: np.ndarray, rng) -> tuple:
    """평면 위 그림(texture)을 카메라로 본 컬러와 깊이(mm, 치우침·잡음 더함)를 만든다.

    [!] 그림 픽셀 (u, v) 를 평면 (u, -v)·크기로 놓는다 (hand_eye_solve make_synthetic_session 과 같음).
    """
    width, height = 1280, 720
    camera_from_plane = hand_eye_solve.inv_T(base_from_camera) @ base_from_plane
    scale = np.diag([texture_m_per_px, -texture_m_per_px, 1.0])
    homography = camera_matrix @ np.column_stack(
        [camera_from_plane[:3, 0], camera_from_plane[:3, 1], camera_from_plane[:3, 3]]
    ) @ scale
    color = cv2.warpPerspective(texture, homography, (width, height), borderValue=255)
    color = cv2.cvtColor(color, cv2.COLOR_GRAY2BGR)
    us, vs = np.meshgrid(np.arange(width, dtype=float), np.arange(height, dtype=float))
    rays = pixel_rays(camera_matrix, us.ravel(), vs.ravel())
    depth = plane_depth_mm(rays, camera_from_plane[:3, :3], camera_from_plane[:3, 3])
    depth = depth + SELFTEST_OFFSET_MM + rng.normal(0, SELFTEST_NOISE_MM, depth.shape)
    depth_png = np.clip(np.round(depth), 0, frame_capture.DEPTH_PNG_MAX).astype(np.uint16)
    return color, depth_png.reshape(height, width)


def selftest_record(camera_matrix: np.ndarray, base_from_camera: np.ndarray | None) -> dict:
    """frame_capture.build_capture() 가 만드는 꼴의 기록 (합성)."""
    transforms = {"base_from_camera": None, "base_from_wrist": None,
                  "camera_link_from_optical": None}
    if base_from_camera is not None:
        transforms["base_from_camera"] = {
            "translation_m": [float(v) for v in base_from_camera[:3, 3]],
            "rotation_xyzw": [float(v) for v in hand_eye_solve.R_to_quat(base_from_camera[:3, :3])],
        }
    return {
        "stamp_s": 0.0, "camera_frame": "camera_color_optical_frame", "width": 1280, "height": 720,
        "color_encoding": "bgr8",
        "camera_info": {"width": 1280, "height": 720, "k": camera_matrix.ravel().tolist(),
                        "d": [0.0] * 5, "distortion_model": "plumb_bob",
                        "frame_id": "camera_color_optical_frame"},
        "depth": {"encoding": "16UC1", "unit_mm": 1.0, "offset_mm": 0.0, "frames_used": 1,
                  "valid_ratio": 1.0},
        "transforms": transforms, "joints": None, "note": "selftest",
    }


def looking_down(position_m, yaw_deg: float) -> np.ndarray:
    """base 에서 본, 아래(-z)를 보는 광학 좌표계 자세 4×4."""
    rotation = hand_eye_solve.euler_to_R("xyz", [180.0, 0.0, yaw_deg])
    return hand_eye_solve.make_T(rotation, position_m)


def selftest(_args: argparse.Namespace | None = None) -> int:
    """합성 보드 3장(0.3/0.4/0.5 m)과 합성 마커 2장으로 report, ct6 을 점검한다.

    [합격] report 제안 값이 3.0 ± 0.3 mm, ct6 (치우침 3.0 넣음) 차이 0.5 mm 안
    """
    rng = np.random.default_rng(7)
    camera_matrix = np.array([[912.9, 0, 644.4], [0, 910.8, 387.8], [0, 0, 1]])
    failures = []
    folder = tempfile.mkdtemp(prefix="depth_offset_selftest_")
    capture = frame_capture.CaptureFolder(
        folder, frame_capture.make_session_record(frame_capture.DEFAULT_SETTINGS, None)
    )
    # 보드: base 원점 근처에 평평하게 놓고, 세 높이에서 조금 기울여 본다
    board = hand_eye_solve.Charuco()
    pixels_per_m = 4000.0
    texture = board.board_image(
        int(board.squares_x * board.square_m * pixels_per_m),
        int(board.squares_y * board.square_m * pixels_per_m),
    )
    base_from_board = hand_eye_solve.make_T(np.eye(3), [0.0, 0.0, 0.0])
    centre = np.array([board.squares_x * board.square_m / 2, -board.squares_y * board.square_m / 2])
    for index, height in enumerate(PLANNED_DISTANCES_M):
        camera = looking_down([centre[0] + 0.01 * index, centre[1], height], 5.0 * index)
        camera[:3, :3] = camera[:3, :3] @ hand_eye_solve.euler_to_R("xyz", [3.0, -2.0, 0.0])
        color, depth_png = synthetic_view(
            texture, 1 / pixels_per_m, base_from_board, camera, camera_matrix, rng
        )
        capture.add(color, depth_png, selftest_record(camera_matrix, None), "DEPTH")
    # 기준 마커: 30 mm 마커를 흰 여백과 함께 base z = -35.4 mm 평면에 둔다
    marker_px = 300
    dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, CELL_MARKER_DICT))
    if hasattr(cv2.aruco, "generateImageMarker"):
        marker = cv2.aruco.generateImageMarker(dictionary, REF_MARKER_ID, marker_px)
    else:
        marker = cv2.aruco.drawMarker(dictionary, REF_MARKER_ID, marker_px)
    marker_texture = cv2.copyMakeBorder(marker, 150, 150, 150, 150, cv2.BORDER_CONSTANT, value=255)
    marker_m_per_px = 0.030 / marker_px
    reference_z = -0.0354
    base_from_marker = hand_eye_solve.make_T(np.eye(3), [-0.1, 0.65, reference_z])
    half_texture_m = marker_texture.shape[0] / 2 * marker_m_per_px  # 그림 가운데 = 마커 가운데
    marker_centre = [-0.1 + half_texture_m, 0.65 - half_texture_m]
    for index, height in enumerate((0.25, 0.35)):
        camera = looking_down([marker_centre[0], marker_centre[1], reference_z + height], 10.0)
        color, depth_png = synthetic_view(
            marker_texture, marker_m_per_px, base_from_marker, camera, camera_matrix, rng
        )
        capture.add(color, depth_png, selftest_record(camera_matrix, camera), "CT6")

    common = {
        "folder": folder, "session": "", "vision_yaml": "", "dist": "", "square_mm": None,
        "marker_mm": None, "min_corners": hand_eye_solve.MIN_CORNERS,
        "max_reproj": hand_eye_solve.MAX_REPROJ_PX, "hand_eye": "", "cell_yaml": "",
    }
    print("---- report (합성, 치우침 3.0 mm) ----")
    report_args = argparse.Namespace(label="DEPTH", **common)
    if report(report_args) != 0:
        failures.append("report 가 제안 값을 내지 못함")
    used = []
    for entry in frames_of(folder, "DEPTH"):
        color, depth_mm, matrix = load_raw(folder, entry)
        result = measure_board(color, depth_mm, matrix, np.zeros(5), board, report_args)
        if result["ok"]:
            used.append(result["median_mm"])
    if len(used) != 3 or abs(np.mean(used) - SELFTEST_OFFSET_MM) > 0.3:
        failures.append(f"report 제안 값 {np.mean(used) if used else None} (정답 3.0)")
    print("---- ct6 (합성, --offset 3.0) ----")
    ct6_args = argparse.Namespace(label="CT6", offset=SELFTEST_OFFSET_MM,
                                  ref_z_mm=reference_z * 1000, **common)
    if ct6(ct6_args) != 0:
        failures.append("ct6 이 치우침을 뺀 합성 자료에서 불합격")
    for entry in frames_of(folder, "CT6"):
        color, depth_mm, matrix = load_raw(folder, entry)
        base_matrix, _ = base_from_optical(entry, "")
        result = measure_marker(color, depth_mm, matrix, SELFTEST_OFFSET_MM, base_matrix)
        if not result["ok"] or abs(result["z_mm"] - reference_z * 1000) > 0.5:
            failures.append(f"ct6 {entry['name']} 높이 {result.get('z_mm')} (정답 -35.4)")
    print("---- ct6 (합성, 치우침을 안 뺌: 불합격이 나와야 함) ----")
    ct6_args.offset = 0.0
    if ct6(ct6_args) != 2:
        failures.append("치우침 3 mm 를 안 뺐는데 CT-6 이 합격함 (기준이 안 걸림)")
    print()
    print(f"[selftest] OpenCV {cv2.__version__}, 폴더 {folder}")
    for failure in failures:
        print(f"[selftest] 실패: {failure}")
    print(f"[selftest] {'통과' if not failures else '실패'}")
    return 0 if not failures else 1


# ==============================================================================
# 명령줄
# ==============================================================================


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="깊이 치우침(매뉴얼 3.4)과 CT-6(4.8) 확인")
    commands = parser.add_subparsers(dest="command", required=True)

    def add_common(sub):
        sub.add_argument("folder", help="frame_capture.py grab 이 만든 폴더 (frames.yaml)")
        sub.add_argument("--label", default="", help="이 이름표 묶음만 쓴다 (예: DEPTH, CT6)")
        sub.add_argument("--session", default="",
                         help="Hand-Eye 촬영 폴더의 session.yaml (보드 실측 크기와 왜곡 값)")
        sub.add_argument("--vision-yaml", default="",
                         help="vision.yaml (camera.distortion_coefficients 를 읽음)")
        sub.add_argument("--dist", default="", help="왜곡 계수 직접 주기 (예: 0.11204,-0.23668,0,0,0)")

    report_parser = commands.add_parser("report", help="보드 사진으로 depth_offset_mm 제안 (3.4)")
    add_common(report_parser)
    report_parser.add_argument("--square-mm", type=float, default=None,
                               help="보드 사각형 한 변 실측 (mm). session.yaml 보다 우선")
    report_parser.add_argument("--marker-mm", type=float, default=None)
    report_parser.add_argument("--min-corners", type=int, default=hand_eye_solve.MIN_CORNERS)
    report_parser.add_argument("--max-reproj", type=float, default=hand_eye_solve.MAX_REPROJ_PX)

    ct6_parser = commands.add_parser("ct6", help="기준 마커 높이를 깊이로 확인 (CT-6)")
    add_common(ct6_parser)
    ct6_parser.add_argument("--cell-yaml", default="", help="cell.yaml (ref_marker.xyz_m 의 z)")
    ct6_parser.add_argument("--ref-z-mm", type=float, default=None,
                            help="기준 높이 직접 주기 (mm, base_link). 예: -35.4")
    ct6_parser.add_argument("--offset", type=float, default=None,
                            help="뺄 깊이 치우침 (mm). 없으면 찍을 때 vision.yaml 값(frames.yaml)")
    ct6_parser.add_argument("--hand-eye", default="",
                            help="hand_eye.yaml. 묶음에 base_from_camera TF 가 없을 때만 쓴다")

    commands.add_parser("selftest", help="합성 자료로 자체 점검 (ROS·카메라 없이)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.command == "report":
        return report(args)
    if args.command == "ct6":
        return ct6(args)
    return selftest(args)


if __name__ == "__main__":  # 직접 실행할 때만 main() 을 부른다
    sys.exit(main())
