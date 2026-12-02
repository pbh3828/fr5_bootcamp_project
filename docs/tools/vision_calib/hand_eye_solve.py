#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
==============================================================================
hand_eye_solve.py  -  Hand-Eye 보정 계산과 바로 확인(CT-3)
==============================================================================
손목 끝 링크에서 본 카메라 위치를 계산하고, 결과가 믿을 만한지 CT-3으로 바로 확인한다.
- hand_eye_capture.py가 만든 촬영 폴더(calib/날짜/)를 읽는다.
- 사진마다 ChArUco 보드를 찾아 카메라 → 보드 자세를 구하고, 나쁜 사진은 뺀다.
- cv2.calibrateHandEye를 TSAI, PARK 두 방법으로 돌려 두 결과의 차이를 본다.
- 자세마다 base → 보드 변환을 다시 계산해 보드 원점 퍼짐(CT-3)을 잰다.
- 결과를 hand_eye.yaml 형식(D06 2.4)으로 촬영 폴더에 저장하고, 보고서를 남긴다.

[연결]
  입력: 촬영 폴더의 session.yaml, poses.yaml, img_000.png ... (hand_eye_capture.py)
        또는 손으로 적은 poses.csv (컨트롤러 값, 4절 '손으로 적은 자세' 참고)
  출력: 같은 폴더의 hand_eye_result.yaml, hand_eye_report.txt
  쓰는 곳: 결과 값을 kitting_bringup/config/hand_eye.yaml에 옮기면,
          A가 그 파일로 손목 끝 링크 → camera_link 정적 TF를 발행한다(D06 2.4).

[순서]  (D13 7.3, 7.4와 같은 번호)
  1) 사진마다 보드 모서리를 찾는다. 12개 미만이거나 재투영 오차가 1 px를 넘으면 뺀다.
  2) 남은 자세가 15개 이상인지 본다. 적으면 경고하고 계산은 계속한다(3개 미만이면 멈춤).
  3) TSAI, PARK로 계산하고 두 결과의 위치 차이가 2 mm 이하인지 본다.
  4) CT-3: 자세마다 base → 보드 원점을 계산해 평균에서 가장 먼 거리 2 mm 이하,
     회전 차이 1° 이하인지 본다.
  5) 광학 프레임 기준 결과를 camera_link 기준으로 바꿔 저장한다.

[사용]
  python3 hand_eye_solve.py board --out charuco_a4.pdf      # 보정 보드 인쇄 파일 만들기
  python3 hand_eye_solve.py solve calib/2026-11-23          # 촬영 폴더로 계산
  python3 hand_eye_solve.py solve calib/2026-11-23 --exclude 3,7   # 특정 사진 빼고 다시 계산
  python3 hand_eye_solve.py selftest                        # 합성 사진으로 이 스크립트 점검

[설정]
  보드 규격 기본값은 D13 7.1(7 × 5, 한 변 30 mm, 마커 22 mm, DICT_5X5_100)이다.
  인쇄한 보드를 캘리퍼스로 재서 값이 다르면 촬영 때 --square-mm, --marker-mm로 넣는다.
  촬영 폴더의 session.yaml에 적힌 보드 값이 이 기본값보다 우선한다.

[주의]
  - 로봇 자세는 손목 끝 링크 기준이어야 한다. 컨트롤러 값을 손으로 적을 때는
    Tool 0을 고른 상태에서 읽는다. Tool 1(TCP)로 읽으면 결과가 TCP 기준이 되어 틀린다(D13 7.2).
  - OpenCV 4.7 이상과 그 전 버전은 ChArUco API가 다르다. 이 파일은 둘 다 지원하지만,
    보드 인쇄와 검출에 같은 버전을 쓰고 보고서에 적힌 버전을 보정 기록에 옮긴다(D13 7.1).
  - 결과 파일은 촬영 폴더에만 쓴다. config/hand_eye.yaml은 사람이 확인한 뒤 직접 고친다.

[!] 7 × 5 보드는 행 수(5)가 홀수라서 OpenCV 4.6 전후의 ChArUco 무늬 차이(legacy pattern)가
    생기지 않는다. 행 수를 짝수로 바꾸면 보드 인쇄와 검출의 OpenCV 버전을 꼭 맞춘다.

[설계서와의 차이]
  * D13 7.3은 계산 결과를 하나만 적는다. 이 스크립트는 PARK 결과를 저장하고,
    TSAI와 그 밖의 방법(HORAUD, ANDREFF, DANIILIDIS)은 비교용으로 보고서에만 적는다.
  * D13에 없는 '자세 다양성' 경고를 더했다. 손목 회전이 한쪽으로 몰리면 해가 흔들리기 때문이다.
  * scipy 없이 numpy와 OpenCV만 쓴다. 로봇 PC에 scipy가 없어도 돌게 하려는 것이다.

의존성: Python 3.8 이상, numpy, opencv-contrib-python(또는 aruco가 들어 있는 OpenCV), PyYAML.
        board의 PDF 출력에만 Pillow가 필요하다(없으면 PNG만 만든다).
작성: 11-23 (A 파트 도구, 제안). 저장소에 넣을 때는 kitting_bringup/scripts/를 제안한다(D13 7.3).
"""

import argparse
import csv
import datetime as dt
import math
import os
import sys
import tempfile

import numpy as np
import cv2

try:
    import yaml          # PyYAML. ROS 2 Humble에는 python3-yaml로 들어 있다.
except ImportError:      # 없으면 설치 안내만 하고 끝낸다.
    yaml = None


# ---------------------------------------------------------------------------
# 기본값                                                         (D13 7.1, 7.3)
# ---------------------------------------------------------------------------
#: 보드 가로 사각형 수 (default: 7)
BOARD_SQUARES_X = 7
#: 보드 세로 사각형 수 (default: 5)
BOARD_SQUARES_Y = 5
#: 사각형 한 변, m. 인쇄물을 재서 고친다 (default: 0.030)
BOARD_SQUARE_M = 0.030
#: 사각형 안 ArUco 마커 한 변, m (default: 0.022)
BOARD_MARKER_M = 0.022
#: ArUco 사전 이름. 셀의 마커(DICT_4X4_50, D08)와 섞이지 않게 다른 사전을 쓴다 (default: DICT_5X5_100)
BOARD_DICT = "DICT_5X5_100"

#: 한 장에서 찾아야 하는 최소 모서리 수. 미만이면 그 사진을 뺀다 (default: 12, D13 7.3 1번)
MIN_CORNERS = 12
#: 재투영 오차 상한, px. 넘으면 그 사진을 뺀다 (default: 1.0, D13 7.3 1번)
MAX_REPROJ_PX = 1.0
#: 권장 최소 자세 수 (default: 15, D13 7.2)
MIN_POSES = 15
#: TSAI와 PARK 위치 차이 상한, mm (default: 2.0, D13 7.3 3번)
MAX_METHOD_DIFF_MM = 2.0
#: CT-3 보드 원점 퍼짐 상한, mm (default: 2.0, D13 7.4)
CT3_MAX_SPREAD_MM = 2.0
#: CT-3 보드 회전 퍼짐 상한, 도 (default: 1.0, D13 7.4)
CT3_MAX_ROT_DEG = 1.0
#: 자세 다양성 경고 기준: 손목 자세끼리 가장 큰 회전 차이가 이보다 작으면 경고, 도 (default: 30)
MIN_ROT_SPREAD_DEG = 30.0

#: calibrateHandEye 방법. 첫 번째(PARK)를 결과로 저장하고 나머지는 비교용이다.
METHODS = [("PARK", cv2.CALIB_HAND_EYE_PARK),
           ("TSAI", cv2.CALIB_HAND_EYE_TSAI),
           ("HORAUD", cv2.CALIB_HAND_EYE_HORAUD),
           ("ANDREFF", cv2.CALIB_HAND_EYE_ANDREFF),
           ("DANIILIDIS", cv2.CALIB_HAND_EYE_DANIILIDIS)]

#: RealSense 드라이버의 camera_link → camera_color_optical_frame 회전(대표값).
#: 실제 값은 촬영 때 /tf에서 읽어 session.yaml에 적는다. 이 값은 selftest에서만 쓴다.
#: 광학 좌표계는 z 앞, x 오른쪽, y 아래이고 camera_link는 x 앞, y 왼쪽, z 위다(D06 2.1).
REALSENSE_LINK_TO_OPTICAL_QUAT = [-0.5, 0.5, -0.5, 0.5]


# ---------------------------------------------------------------------------
# 회전과 변환 도우미 (numpy만 사용)
# ---------------------------------------------------------------------------
def make_T(R, t):
    """회전 3x3과 위치 3개로 4x4 변환 행렬을 만든다.

    [반환] 4x4 numpy 배열. 위치 단위는 넣은 그대로(이 파일은 m를 쓴다).
    """
    T = np.eye(4)
    T[:3, :3] = np.asarray(R, dtype=float)
    T[:3, 3] = np.asarray(t, dtype=float).ravel()
    return T


def inv_T(T):
    """4x4 강체 변환의 역변환. np.linalg.inv보다 수치가 안정적이다."""
    R = T[:3, :3]
    t = T[:3, 3]
    return make_T(R.T, -R.T @ t)


def _axis_R(axis, a):
    """한 축(x, y, z) 둘레로 a 라디안 돌리는 회전 행렬."""
    c, s = math.cos(a), math.sin(a)
    if axis == "x":
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    if axis == "y":
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def euler_to_R(seq, angles_deg):
    """오일러 각(도)을 회전 행렬로 바꾼다. scipy Rotation.from_euler와 같은 규칙이다.

    [인자] seq: 'xyz'처럼 소문자면 고정축(extrinsic) 순서, 'XYZ'처럼 대문자면 회전축(intrinsic) 순서.
           예) 'xyz' = 고정 x → 고정 y → 고정 z 순서로 돌림 = R = Rz·Ry·Rx (ROS의 roll, pitch, yaw와 같음).
    [주의] FR5 컨트롤러의 rx, ry, rz 순서는 M0의 RT-13에서 /tf 값과 비교해 정한다(D06 11절 1번).
           정해지기 전에는 'xyz'를 쓰고, 정해지면 --euler로 넘긴다.
    """
    if len(seq) != 3 or not (seq.islower() or seq.isupper()):
        raise ValueError("오일러 순서는 'xyz' 또는 'ZYX'처럼 세 글자, 모두 소문자 또는 모두 대문자여야 합니다: %r" % seq)
    a = [math.radians(v) for v in angles_deg]
    mats = [_axis_R(ax.lower(), ang) for ax, ang in zip(seq, a)]
    if seq.islower():              # 고정축: 나중 회전이 왼쪽에 곱해진다
        return mats[2] @ mats[1] @ mats[0]
    return mats[0] @ mats[1] @ mats[2]   # 회전축: 앞 회전이 왼쪽


def controller_R(seq, rxyz_deg):
    """컨트롤러가 보여 주는 rx, ry, rz(도)를 회전 행렬로 바꾼다.

    [인자] seq: 회전 순서(RT-13에서 정함). rxyz_deg: [rx, ry, rz] (x축, y축, z축 둘레 각도)
    [!] 각도는 자리 순서가 아니라 축 이름으로 짝짓는다. 그래서 'xyz'(고정축)와 'ZYX'(회전축)는
        같은 행렬(Rz·Ry·Rx)이 되고, 'XYZ'와 'zyx'는 Rx·Ry·Rz가 된다. 실제 후보는 이 두 가지다.
    """
    by_axis = {"x": rxyz_deg[0], "y": rxyz_deg[1], "z": rxyz_deg[2]}
    return euler_to_R(seq, [by_axis[c.lower()] for c in seq])


def R_to_rpy_deg(R):
    """회전 행렬을 ROS 표기 roll, pitch, yaw(도, 고정축 xyz)로 바꾼다. 사람이 읽는 참고값이다."""
    pitch = math.asin(max(-1.0, min(1.0, -R[2, 0])))
    roll = math.atan2(R[2, 1], R[2, 2])
    yaw = math.atan2(R[1, 0], R[0, 0])
    return [math.degrees(roll), math.degrees(pitch), math.degrees(yaw)]


def R_to_quat(R):
    """회전 행렬을 쿼터니언 [x, y, z, w]로 바꾼다(w ≥ 0으로 맞춤)."""
    m = np.asarray(R, dtype=float)
    tr = np.trace(m)
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        w, x, y, z = 0.25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        w, x, y, z = (m[2, 1] - m[1, 2]) / s, 0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s
    elif m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        w, x, y, z = (m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s
    else:
        s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
        w, x, y, z = (m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s
    q = np.array([x, y, z, w])
    q /= np.linalg.norm(q)
    return (q if q[3] >= 0 else -q).tolist()


def quat_to_R(q_xyzw):
    """쿼터니언 [x, y, z, w]를 회전 행렬로 바꾼다."""
    x, y, z, w = np.asarray(q_xyzw, dtype=float) / np.linalg.norm(q_xyzw)
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def rot_angle_deg(Ra, Rb):
    """두 회전의 차이 각도(도). 0이면 같은 방향이다."""
    c = (np.trace(Ra.T @ Rb) - 1.0) / 2.0
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def mean_rotation(Rs):
    """회전 여러 개의 평균. 쿼터니언 부호를 첫 값에 맞춘 뒤 더해 정규화한다.

    [주의] 회전끼리 차이가 작을 때(수 도 이내) 맞는 근사다. CT-3처럼 거의 같은 값을 평균할 때 쓴다.
    """
    qs = [np.array(R_to_quat(R)) for R in Rs]
    ref = qs[0]
    acc = np.zeros(4)
    for q in qs:
        acc += q if np.dot(q, ref) >= 0 else -q
    return quat_to_R(acc / np.linalg.norm(acc))


# ---------------------------------------------------------------------------
# ChArUco 보드: OpenCV 4.7 이상과 그 전 버전 모두 지원                   (D13 7.1)
# ---------------------------------------------------------------------------
def _new_aruco_api():
    """OpenCV 4.7 이상의 새 API(CharucoDetector)가 있으면 True."""
    return hasattr(cv2, "aruco") and hasattr(cv2.aruco, "CharucoDetector")


class Charuco:
    """ChArUco 보드 하나와 그 검출기를 묶은 객체.

    [사용] cb = Charuco(); corners, ids = cb.detect(gray); obj = cb.object_points(ids)
    [주의] cv2.aruco가 없으면(opencv-python만 설치) 만들 때 안내 문구와 함께 멈춘다.
    """

    def __init__(self, squares_x=BOARD_SQUARES_X, squares_y=BOARD_SQUARES_Y,
                 square_m=BOARD_SQUARE_M, marker_m=BOARD_MARKER_M, dict_name=BOARD_DICT):
        if not hasattr(cv2, "aruco"):
            sys.exit("[HandEye] cv2.aruco가 없습니다. pip install opencv-contrib-python 으로 설치하세요.")
        self.squares_x, self.squares_y = int(squares_x), int(squares_y)
        self.square_m, self.marker_m = float(square_m), float(marker_m)
        self.dict_name = dict_name
        self.dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, dict_name))
        if _new_aruco_api():
            self.board = cv2.aruco.CharucoBoard((self.squares_x, self.squares_y),
                                                self.square_m, self.marker_m, self.dictionary)
            self._detector = cv2.aruco.CharucoDetector(self.board)
            self._corners3d = np.asarray(self.board.getChessboardCorners(), dtype=np.float64)
        else:
            self.board = cv2.aruco.CharucoBoard_create(self.squares_x, self.squares_y,
                                                       self.square_m, self.marker_m, self.dictionary)
            self._detector = None
            self._params = cv2.aruco.DetectorParameters_create()
            self._corners3d = np.asarray(self.board.chessboardCorners, dtype=np.float64)

    def as_dict(self):
        """session.yaml에 적는 보드 규격(사람이 읽을 수 있게 mm로)."""
        return {"squares_x": self.squares_x, "squares_y": self.squares_y,
                "square_mm": round(self.square_m * 1000, 3), "marker_mm": round(self.marker_m * 1000, 3),
                "dictionary": self.dict_name}

    @classmethod      # 객체 없이 클래스 이름으로 부르는 함수(Charuco.from_dict(...)). cls는 Charuco 자신이다
    def from_dict(cls, d):
        """session.yaml의 board 항목으로 보드를 다시 만든다."""
        return cls(d["squares_x"], d["squares_y"], d["square_mm"] / 1000.0,
                   d["marker_mm"] / 1000.0, d.get("dictionary", BOARD_DICT))

    def detect(self, gray):
        """흑백 영상에서 보드 안쪽 모서리를 찾는다.

        [반환] (corners Nx2 float32, ids N int) 또는 못 찾으면 (None, None).
        """
        if self._detector is not None:
            cc, ci, _, _ = self._detector.detectBoard(gray)
        else:
            mc, mi, _ = cv2.aruco.detectMarkers(gray, self.dictionary, parameters=self._params)
            if mi is None or len(mi) == 0:
                return None, None
            _, cc, ci = cv2.aruco.interpolateCornersCharuco(mc, mi, gray, self.board)
        if ci is None or len(ci) == 0:
            return None, None
        return np.asarray(cc, dtype=np.float32).reshape(-1, 2), np.asarray(ci).ravel().astype(int)

    def object_points(self, ids):
        """모서리 ID에 해당하는 보드 좌표(m, 보드 원점 기준, z = 0)."""
        return self._corners3d[ids].reshape(-1, 3)

    def board_image(self, width_px, height_px, margin_px=0):
        """인쇄용 보드 그림(흑백)을 만든다."""
        if hasattr(self.board, "generateImage"):
            return self.board.generateImage((width_px, height_px), marginSize=margin_px)
        return self.board.draw((width_px, height_px), marginSize=margin_px)


def board_pose(cb, gray, K, dist, min_corners=MIN_CORNERS):
    """사진 한 장에서 카메라 → 보드 자세와 품질 값을 구한다.                (D13 7.3 1번)

    [호출] solve(), hand_eye_capture.py의 화면 표시
    [반환] dict: ok(bool), n(모서리 수), reproj_px, R(3x3), t(m, 3), corners, ids, reason(뺀 이유).
           ok가 False여도 n과 reason은 채운다.
    [주의] 재투영 오차 기준(1 px)은 부르는 쪽에서 본다. 여기서는 값만 계산한다.
    """
    out = {"ok": False, "n": 0, "reproj_px": None, "R": None, "t": None,
           "corners": None, "ids": None, "reason": ""}
    corners, ids = cb.detect(gray)
    if ids is None:
        out["reason"] = "보드를 못 찾음"
        return out
    out.update(n=len(ids), corners=corners, ids=ids)
    if len(ids) < max(4, min_corners):
        out["reason"] = "모서리 %d개 (기준 %d개 이상)" % (len(ids), min_corners)
        return out
    obj = cb.object_points(ids)
    ok, rvec, tvec = cv2.solvePnP(obj, corners, K, dist, flags=cv2.SOLVEPNP_ITERATIVE)
    if not ok:
        out["reason"] = "solvePnP 실패"
        return out
    proj, _ = cv2.projectPoints(obj, rvec, tvec, K, dist)
    err = np.sqrt(np.mean(np.sum((proj.reshape(-1, 2) - corners) ** 2, axis=1)))
    out.update(ok=True, reproj_px=float(err), R=cv2.Rodrigues(rvec)[0], t=tvec.ravel())
    return out


# ---------------------------------------------------------------------------
# 파일 읽기                                                       (D13 7.2, 7.5)
# ---------------------------------------------------------------------------
def _need_yaml():
    if yaml is None:
        sys.exit("[HandEye] PyYAML이 없습니다. sudo apt install python3-yaml 또는 pip install pyyaml")


def load_session(folder):
    """촬영 폴더의 session.yaml을 읽는다. 없으면 빈 dict."""
    _need_yaml()
    path = os.path.join(folder, "session.yaml")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_poses(folder, euler_seq):
    """촬영 폴더의 자세 목록을 읽는다. poses.yaml이 우선이고, 없으면 poses.csv를 읽는다.

    [반환] list of dict: image(파일 이름), T_base_wrist(4x4, m), raw(원래 줄, 보고서용)
    [주의] poses.csv는 컨트롤러에서 Tool 0을 고르고 읽은 값이어야 한다.
           열: image, x_mm, y_mm, z_mm, rx_deg, ry_deg, rz_deg (euler_seq 순서로 해석)
    """
    _need_yaml()
    y_path = os.path.join(folder, "poses.yaml")
    c_path = os.path.join(folder, "poses.csv")
    poses = []
    if os.path.exists(y_path):
        with open(y_path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        for p in data.get("poses", []):
            wp = p["wrist_pose"]
            T = make_T(quat_to_R(wp["quat_xyzw"]), wp["translation_m"])
            poses.append({"image": p["image"], "T_base_wrist": T, "raw": p})
    elif os.path.exists(c_path):
        with open(c_path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                xyz = [float(row[k]) / 1000.0 for k in ("x_mm", "y_mm", "z_mm")]
                rxyz = [float(row[k]) for k in ("rx_deg", "ry_deg", "rz_deg")]
                T = make_T(controller_R(euler_seq, rxyz), xyz)
                poses.append({"image": row["image"].strip(), "T_base_wrist": T, "raw": dict(row)})
    else:
        sys.exit("[HandEye] %s에 poses.yaml도 poses.csv도 없습니다." % folder)
    return poses


def camera_from_session(session, image_shape=None):
    """session.yaml의 카메라 내부 값(K, dist)을 읽는다.

    [주의] 촬영 때 /camera_info에서 받은 값이다. 없으면 멈춘다. 손으로 적을 때는
           session.yaml에 camera: {K: [9개], dist: [5개]}를 넣는다.
    """
    cam = session.get("camera") or {}
    if "K" not in cam:
        sys.exit("[HandEye] session.yaml에 camera.K가 없습니다. 카메라 내부 값이 필요합니다.")
    K = np.asarray(cam["K"], dtype=float).reshape(3, 3)
    dist = np.asarray(cam.get("dist", [0, 0, 0, 0, 0]), dtype=float).ravel()
    return K, dist


# ---------------------------------------------------------------------------
# 계산                                                     (D13 7.3, 7.4 / CT-3)
# ---------------------------------------------------------------------------
def solve(folder, euler_seq="xyz", exclude=(), min_corners=MIN_CORNERS,
          max_reproj=MAX_REPROJ_PX, who="", quiet=False):
    """촬영 폴더 하나로 Hand-Eye를 계산하고 CT-3을 확인한 뒤 결과 파일을 쓴다.

    [호출] main()의 solve, selftest
    [인자] folder: 촬영 폴더. euler_seq: poses.csv를 쓸 때 컨트롤러 오일러 순서.
           exclude: 뺄 사진 번호(0부터, 파일 이름의 숫자). who: [이력] 줄에 넣을 이름.
    [반환] dict: X_wrist_optical(4x4), X_wrist_link(4x4 또는 None), ct3(dict), methods(dict), used(int), passed(bool)
    """
    log_lines = []

    def log(msg=""):
        log_lines.append(msg)
        if not quiet:
            print(msg)

    session = load_session(folder)
    cb = Charuco.from_dict(session["board"]) if "board" in session else Charuco()
    K, dist = camera_from_session(session)
    poses = load_poses(folder, session.get("euler_seq", euler_seq))
    parent = session.get("wrist_frame", "tool0")
    base = session.get("base_frame", "base_link")

    log("=" * 70)
    log("Hand-Eye 계산  %s" % dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
    log("폴더: %s" % os.path.abspath(folder))
    log("OpenCV %s (%s API), 보드 %s" % (cv2.__version__, "4.7+" if _new_aruco_api() else "4.6 이하",
                                          cb.as_dict()))
    log("자세 출처: %s, 기준: %s → %s" % (session.get("pose_source", "csv"), base, parent))
    log("-" * 70)

    # 1) 사진마다 보드 자세 구하기 -------------------------------------------
    used = []
    for i, p in enumerate(poses):
        num = _image_number(p["image"], i)
        img_path = os.path.join(folder, p["image"])
        if num in exclude:
            log("  [%02d] %-14s 뺌 (--exclude)" % (num, p["image"]))
            continue
        img = cv2.imread(img_path, cv2.IMREAD_GRAYSCALE)
        if img is None:
            log("  [%02d] %-14s 뺌 (사진을 못 읽음)" % (num, p["image"]))
            continue
        bp = board_pose(cb, img, K, dist, min_corners)
        if not bp["ok"]:
            log("  [%02d] %-14s 뺌 (%s)" % (num, p["image"], bp["reason"]))
            continue
        if bp["reproj_px"] > max_reproj:
            log("  [%02d] %-14s 뺌 (재투영 %.2f px > %.1f px)" % (num, p["image"], bp["reproj_px"], max_reproj))
            continue
        dist_m = float(np.linalg.norm(bp["t"]))
        tilt = math.degrees(math.acos(abs(bp["R"][2, 2])))
        log("  [%02d] %-14s 사용  모서리 %2d, 재투영 %.2f px, 거리 %.2f m, 기울기 %4.1f°"
            % (num, p["image"], bp["n"], bp["reproj_px"], dist_m, tilt))
        used.append({"num": num, "image": p["image"], "T_bw": p["T_base_wrist"],
                     "T_cb": make_T(bp["R"], bp["t"]), "reproj": bp["reproj_px"]})

    # 2) 자세 수와 다양성 ------------------------------------------------------
    log("-" * 70)
    log("사용한 자세: %d / %d" % (len(used), len(poses)))
    if len(used) < 3:
        log("[멈춤] 3개 미만이라 계산할 수 없습니다. 자세를 더 찍으세요.")
        _write_report(folder, log_lines)
        return {"passed": False, "used": len(used)}
    if len(used) < MIN_POSES:
        log("[경고] 권장 %d개보다 적습니다(D13 7.2). 결과가 흔들릴 수 있습니다." % MIN_POSES)
    rot_spread = max(rot_angle_deg(a["T_bw"][:3, :3], b["T_bw"][:3, :3])
                     for a in used for b in used)
    log("손목 자세끼리 가장 큰 회전 차이: %.1f°" % rot_spread)
    if rot_spread < MIN_ROT_SPREAD_DEG:
        log("[경고] %.0f°보다 작습니다. 앞뒤·좌우 기울기(15~30°)와 손목 회전(±45°)을 더 섞으세요." % MIN_ROT_SPREAD_DEG)

    # 3) 여러 방법으로 계산 -----------------------------------------------------
    R_g2b = [u["T_bw"][:3, :3] for u in used]
    t_g2b = [u["T_bw"][:3, 3].reshape(3, 1) for u in used]
    R_t2c = [u["T_cb"][:3, :3] for u in used]
    t_t2c = [u["T_cb"][:3, 3].reshape(3, 1) for u in used]
    methods = {}
    for name, flag in METHODS:
        try:
            Rx, tx = cv2.calibrateHandEye(R_g2b, t_g2b, R_t2c, t_t2c, method=flag)
            methods[name] = make_T(Rx, tx)
        except cv2.error as e:   # 자세가 나쁘면 일부 방법은 실패한다. 비교용이라 계속한다.
            log("  %s 실패: %s" % (name, str(e).splitlines()[-1]))
    if "PARK" not in methods:
        log("[멈춤] PARK 계산이 실패했습니다.")
        _write_report(folder, log_lines)
        return {"passed": False, "used": len(used)}
    X = methods["PARK"]
    log("-" * 70)
    log("방법별 결과 (손목 끝 → 컬러 광학 프레임), PARK 기준 차이")
    for name, T in methods.items():
        d_mm = np.linalg.norm(T[:3, 3] - X[:3, 3]) * 1000
        d_deg = rot_angle_deg(T[:3, :3], X[:3, :3])
        log("  %-10s xyz_mm [%7.2f %7.2f %7.2f]  차이 %5.2f mm, %4.2f°"
            % (name, *(T[:3, 3] * 1000), d_mm, d_deg))
    diff_tp = (np.linalg.norm(methods["TSAI"][:3, 3] - X[:3, 3]) * 1000) if "TSAI" in methods else float("nan")
    method_ok = diff_tp <= MAX_METHOD_DIFF_MM
    log("TSAI-PARK 위치 차이 %.2f mm (기준 %.1f mm 이하): %s"
        % (diff_tp, MAX_METHOD_DIFF_MM, "합격" if method_ok else "불합격, 자세를 더 섞어 찍으세요"))

    # 4) CT-3: 자세마다 base → 보드가 같아야 한다 ------------------------------
    T_bt = [u["T_bw"] @ X @ u["T_cb"] for u in used]
    origins = np.array([T[:3, 3] for T in T_bt])
    center = origins.mean(axis=0)
    dists = np.linalg.norm(origins - center, axis=1) * 1000
    R_mean = mean_rotation([T[:3, :3] for T in T_bt])
    rots = np.array([rot_angle_deg(R_mean, T[:3, :3]) for T in T_bt])
    ct3_ok = dists.max() <= CT3_MAX_SPREAD_MM and rots.max() <= CT3_MAX_ROT_DEG
    log("-" * 70)
    log("CT-3 보드 원점 퍼짐: 최대 %.2f mm, 평균 %.2f mm (기준 %.1f mm 이하)"
        % (dists.max(), dists.mean(), CT3_MAX_SPREAD_MM))
    log("CT-3 보드 회전 퍼짐: 최대 %.2f°, 평균 %.2f° (기준 %.1f° 이하)" % (rots.max(), rots.mean(), CT3_MAX_ROT_DEG))
    log("CT-3: %s" % ("합격" if ct3_ok else "불합격"))
    order = np.argsort(-dists)
    log("벗어남이 큰 자세 (위에서 3개, 빼 보려면 --exclude 번호):")
    for k in order[:3]:
        log("  [%02d] %.2f mm, %.2f°" % (used[k]["num"], dists[k], rots[k]))
    log("보드 원점(base_link 기준, 참고): xyz_mm [%.1f %.1f %.1f]" % tuple(center * 1000))

    # 5) camera_link 기준으로 바꾸기 ------------------------------------------
    X_link = None
    l2o = session.get("link_to_optical")
    if l2o:
        T_lo = make_T(quat_to_R(l2o["quat_xyzw"]), l2o["translation_m"])
        X_link = X @ inv_T(T_lo)          # 손목→link = (손목→광학) × (link→광학)^-1 (D13 7.3 4번)
    else:
        log("[경고] session.yaml에 link_to_optical이 없어 camera_link 기준으로 바꾸지 못했습니다.")
        log("       결과는 camera_color_optical_frame 기준으로 저장합니다(child_frame에 적힘).")

    passed = method_ok and ct3_ok and len(used) >= MIN_POSES
    result = {"X_wrist_optical": X, "X_wrist_link": X_link, "methods": methods, "used": len(used),
              "ct3": {"spread_mm": float(dists.max()), "rot_deg": float(rots.max()), "ok": bool(ct3_ok)},
              "tsai_park_mm": float(diff_tp), "passed": bool(passed), "board_origin_base_m": center}
    _write_result_yaml(folder, result, parent, session, who)
    log("-" * 70)
    log("종합: %s  (자세 %d개, TSAI-PARK %.2f mm, CT-3 %.2f mm / %.2f°)"
        % ("합격" if passed else "불합격", len(used), diff_tp, dists.max(), rots.max()))
    log("결과 파일: %s" % os.path.join(folder, "hand_eye_result.yaml"))
    if passed:
        log("다음: 결과를 config/hand_eye.yaml에 옮기고 [이력] 줄을 남긴 뒤, 8절 기준 마커를 재고 CT-4로 확인합니다.")
    _write_report(folder, log_lines)
    return result


def _image_number(name, default):
    """'img_007.png' → 7. 숫자가 없으면 목록 순서를 쓴다."""
    digits = "".join(ch for ch in os.path.splitext(os.path.basename(name))[0] if ch.isdigit())
    return int(digits) if digits else default


def _write_report(folder, lines):
    with open(os.path.join(folder, "hand_eye_report.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def _write_result_yaml(folder, res, parent, session, who):
    """hand_eye.yaml 형식(D06 2.4)으로 결과를 쓴다. 주석까지 손으로 만들어 순서를 지킨다."""
    X = res["X_wrist_link"] if res["X_wrist_link"] is not None else res["X_wrist_optical"]
    child = "camera_link" if res["X_wrist_link"] is not None else "camera_color_optical_frame"
    t = X[:3, 3]
    q = R_to_quat(X[:3, :3])
    rpy = R_to_rpy_deg(X[:3, :3])
    today = dt.date.today().isoformat()
    mmdd = dt.date.today().strftime("%m-%d")
    lines = [
        "# hand_eye_solve.py 결과 (%s). config/hand_eye.yaml에 옮기기 전에 확인한다." % today,
        "# 주로 고치는 파트(문의처): A (문강호). 이전 값은 calib/날짜/ 폴더에 남긴다",
        "# 값만 바꾸면 그 키 바로 위에 남긴다: # [이력] 월-일 이름 이전값 → 새값 (이유)",
        "# 이력 줄 예: # [이력] %s %s [이전] → [%.4f, %.4f, %.4f] (④ Hand-Eye, 자세 %d개, CT-3 %.1f mm)"
        % (mmdd, who or "이름", t[0], t[1], t[2], res["used"], res["ct3"]["spread_mm"]),
        "parent_frame: %s" % parent,
        "child_frame: %s" % child,
        "translation_m: [%.5f, %.5f, %.5f]" % tuple(t),
        "rotation_quat_xyzw: [%.6f, %.6f, %.6f, %.6f]" % tuple(q),
        "rpy_deg: [%.3f, %.3f, %.3f]       # 사람이 읽는 참고값 (ROS roll, pitch, yaw)" % tuple(rpy),
        'measured_on: "%s"' % today,
        "n_poses: %d" % res["used"],
        "verify_error_mm: 0.0           # CT-4(VT-4)에서 잰 기준 마커 오차를 나중에 적는다",
        "# --- 아래는 기록용 (hand_eye.yaml에는 옮기지 않아도 된다) ---",
        "# ct3_spread_mm: %.3f, ct3_rot_deg: %.3f, tsai_park_mm: %.3f"
        % (res["ct3"]["spread_mm"], res["ct3"]["rot_deg"], res["tsai_park_mm"]),
        "# optical 기준 translation_m: [%.5f, %.5f, %.5f]" % tuple(res["X_wrist_optical"][:3, 3]),
        "# OpenCV %s" % cv2.__version__,
    ]
    with open(os.path.join(folder, "hand_eye_result.yaml"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# ---------------------------------------------------------------------------
# 보드 인쇄 파일                                                       (D13 7.1)
# ---------------------------------------------------------------------------
def make_board_file(out_path, cb, dpi=600):
    """A4 가로 용지 가운데에 실제 크기로 보드를 그린 파일을 만든다.

    [인자] out_path: .pdf 또는 .png. dpi: 해상도 (default: 600)
    [주의] 인쇄 대화상자에서 '실제 크기(100%)'를 고르고, 인쇄 뒤 사각형 한 변을 캘리퍼스로 잰다.
           30.0 mm가 아니면 잰 값을 촬영 때 --square-mm로 넣는다(마커도 같은 비율로 바뀜).
    """
    px_per_m = dpi / 0.0254
    w_px = int(round(cb.squares_x * cb.square_m * px_per_m))
    h_px = int(round(cb.squares_y * cb.square_m * px_per_m))
    bimg = cb.board_image(w_px, h_px, 0)
    a4_w, a4_h = int(round(0.297 * px_per_m)), int(round(0.210 * px_per_m))
    page = np.full((a4_h, a4_w), 255, np.uint8)
    y0, x0 = (a4_h - h_px) // 2, (a4_w - w_px) // 2
    page[y0:y0 + h_px, x0:x0 + w_px] = bimg
    label = "ChArUco %dx%d, square %.1f mm, marker %.1f mm, %s  (print at 100%%)" % (
        cb.squares_x, cb.squares_y, cb.square_m * 1000, cb.marker_m * 1000, cb.dict_name)
    cv2.putText(page, label, (x0, y0 + h_px + int(0.008 * px_per_m)), cv2.FONT_HERSHEY_SIMPLEX,
                dpi / 300.0, 0, max(1, dpi // 300), cv2.LINE_AA)
    if out_path.lower().endswith(".pdf"):
        try:
            from PIL import Image
            Image.fromarray(page).save(out_path, "PDF", resolution=float(dpi))
            return out_path
        except ImportError:
            out_path = os.path.splitext(out_path)[0] + ".png"
            print("[HandEye] Pillow가 없어 PNG로 저장합니다. %d dpi로 인쇄하세요." % dpi)
    try:
        from PIL import Image
        Image.fromarray(page).save(out_path, dpi=(dpi, dpi))
    except ImportError:
        cv2.imwrite(out_path, page)
    return out_path


# ---------------------------------------------------------------------------
# 합성 자료로 점검 (selftest)
# ---------------------------------------------------------------------------
def make_synthetic_session(folder, n=20, seed=1, noise_px=0.3):
    """정답을 아는 가짜 촬영 폴더를 만든다. 실물 없이 이 스크립트를 점검할 때 쓴다.

    [반환] (정답 손목→광학 4x4, 정답 손목→link 4x4)
    [!] 보드 그림 픽셀 (u, v)를 보드 평면 (u/ppm, -v/ppm)으로 놓아야 거울상이 되지 않는다.
        OpenCV ChArUco 보드 좌표는 y가 그림 위쪽 방향이기 때문이다.
    """
    _need_yaml()
    rng = np.random.default_rng(seed)
    cb = Charuco()
    W, H = 1280, 720
    K = np.array([[910.0, 0, 640], [0, 910.0, 360], [0, 0, 1]])
    ppm = 4000.0
    bimg = cb.board_image(int(cb.squares_x * cb.square_m * ppm), int(cb.squares_y * cb.square_m * ppm), 0)
    T_lo = make_T(quat_to_R(REALSENSE_LINK_TO_OPTICAL_QUAT), [0.0, 0.015, 0.0])
    X_link_true = make_T(euler_to_R("xyz", [1.0, -2.0, 90.5]), [0.062, -0.011, 0.033])
    X_true = X_link_true @ T_lo                                   # 손목 → 광학
    T_bt = make_T(euler_to_R("xyz", [0, 0, 20]), [0.45, 0.10, 0.02])   # base → 보드(고정)
    poses = []
    # 그림 좌표 (u, v) → 보드 평면 (u/ppm, -v/ppm)이므로 보드 가운데는 y가 음수 쪽이다
    center = np.array([cb.squares_x * cb.square_m / 2, -cb.squares_y * cb.square_m / 2, 0])
    k = 0
    while len(poses) < n and k < n * 5:
        k += 1
        tilt = euler_to_R("xyz", [rng.uniform(-25, 25), rng.uniform(-25, 25), rng.uniform(-45, 45)])
        R_tc = _axis_R("x", math.pi) @ tilt                       # 보드 → 카메라 회전(아래를 봄)
        t_tc = center + rng.uniform(-0.03, 0.03, 3) * [1, 1, 0] + R_tc @ np.array([0, 0, -rng.uniform(0.3, 0.5)])
        T_tc = make_T(R_tc, t_tc)
        T_ct = inv_T(T_tc)
        A = np.diag([1 / ppm, -1 / ppm, 1.0])
        Hm = K @ np.column_stack([T_ct[:3, 0], T_ct[:3, 1], T_ct[:3, 3]]) @ A
        img = cv2.warpPerspective(bimg, Hm, (W, H), borderValue=255)
        img = np.clip(img.astype(float) + rng.normal(0, 2.0, img.shape), 0, 255).astype(np.uint8)
        if noise_px > 0:
            img = cv2.GaussianBlur(img, (3, 3), noise_px)
        name = "img_%03d.png" % len(poses)
        cv2.imwrite(os.path.join(folder, name), img)
        T_bw = T_bt @ T_tc @ inv_T(X_true)                        # base → 손목
        poses.append({"image": name, "wrist_pose": {
            "translation_m": [float(v) for v in T_bw[:3, 3]],
            "quat_xyzw": [float(v) for v in R_to_quat(T_bw[:3, :3])]}})
    session = {"board": cb.as_dict(), "camera": {"K": K.ravel().tolist(), "dist": [0, 0, 0, 0, 0],
                                                 "width": W, "height": H},
               "pose_source": "selftest", "base_frame": "base_link", "wrist_frame": "wrist3_link",
               "link_to_optical": {"translation_m": T_lo[:3, 3].tolist(),
                                   "quat_xyzw": REALSENSE_LINK_TO_OPTICAL_QUAT}}
    with open(os.path.join(folder, "session.yaml"), "w", encoding="utf-8") as f:
        yaml.safe_dump(session, f, allow_unicode=True, sort_keys=False)
    with open(os.path.join(folder, "poses.yaml"), "w", encoding="utf-8") as f:
        yaml.safe_dump({"poses": poses}, f, allow_unicode=True, sort_keys=False)
    return X_true, X_link_true


def selftest(keep=None):
    """합성 사진 20장으로 계산 전체를 돌려 정답과 비교한다. 0.5 mm, 0.2° 안이면 통과.

    [반환] 통과하면 0, 아니면 1 (프로세스 종료 코드로 씀)
    """
    folder = keep or tempfile.mkdtemp(prefix="handeye_selftest_")
    os.makedirs(folder, exist_ok=True)
    X_true, X_link_true = make_synthetic_session(folder)
    res = solve(folder, quiet=True, who="selftest")
    if "X_wrist_optical" not in res:
        print("[selftest] 계산 실패. 보고서: %s" % os.path.join(folder, "hand_eye_report.txt"))
        return 1
    e_opt = np.linalg.norm(res["X_wrist_optical"][:3, 3] - X_true[:3, 3]) * 1000
    r_opt = rot_angle_deg(res["X_wrist_optical"][:3, :3], X_true[:3, :3])
    e_lnk = np.linalg.norm(res["X_wrist_link"][:3, 3] - X_link_true[:3, 3]) * 1000
    r_lnk = rot_angle_deg(res["X_wrist_link"][:3, :3], X_link_true[:3, :3])
    ok = e_opt < 0.5 and r_opt < 0.2 and e_lnk < 0.5 and r_lnk < 0.2 and res["passed"]
    print("[selftest] OpenCV %s, 자세 %d개" % (cv2.__version__, res["used"]))
    print("[selftest] 광학 프레임 오차 %.3f mm, %.3f°  /  camera_link 오차 %.3f mm, %.3f°"
          % (e_opt, r_opt, e_lnk, r_lnk))
    print("[selftest] CT-3 %.2f mm / %.2f°, TSAI-PARK %.2f mm"
          % (res["ct3"]["spread_mm"], res["ct3"]["rot_deg"], res["tsai_park_mm"]))
    print("[selftest] %s  (폴더: %s)" % ("통과" if ok else "실패", folder))
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# 명령줄
# ---------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description="Hand-Eye 보정 계산과 CT-3 확인 (D13 7절)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("board", help="보정 보드 인쇄 파일(A4 가로, 실제 크기)을 만든다")
    b.add_argument("--out", default="charuco_7x5_30mm_a4.pdf")
    b.add_argument("--dpi", type=int, default=600)

    s = sub.add_parser("solve", help="촬영 폴더로 Hand-Eye를 계산한다")
    s.add_argument("folder", help="hand_eye_capture.py가 만든 폴더 (calib/날짜/)")
    s.add_argument("--euler", default="xyz",
                   help="poses.csv의 rx, ry, rz 순서 (RT-13에서 정한 값, default: xyz)")
    s.add_argument("--exclude", default="", help="뺄 사진 번호, 쉼표로 구분 (예: 3,7)")
    s.add_argument("--min-corners", type=int, default=MIN_CORNERS)
    s.add_argument("--max-reproj", type=float, default=MAX_REPROJ_PX)
    s.add_argument("--who", default="", help="[이력] 줄에 넣을 이름 (예: 문강호)")

    t = sub.add_parser("selftest", help="합성 사진으로 이 스크립트를 점검한다")
    t.add_argument("--keep", default=None, help="합성 폴더를 남길 경로")

    a = ap.parse_args(argv)
    if a.cmd == "board":
        out = make_board_file(a.out, Charuco(), a.dpi)
        print("[HandEye] 보드 파일: %s (100%%로 인쇄 후 사각형 한 변을 재세요)" % out)
        return 0
    if a.cmd == "solve":
        excl = {int(x) for x in a.exclude.split(",") if x.strip()}
        res = solve(a.folder, a.euler, excl, a.min_corners, a.max_reproj, a.who)
        return 0 if res.get("passed") else 2
    return selftest(a.keep)


if __name__ == "__main__":      # 다른 파일이 import할 때는 실행되지 않고, 직접 실행할 때만 main()을 부른다
    sys.exit(main())
