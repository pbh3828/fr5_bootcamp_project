#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
==============================================================================
hand_eye_capture.py  -  Hand-Eye 보정 사진과 로봇 자세 함께 찍기
==============================================================================
D435 컬러 영상과 그 순간의 손목 끝 링크 자세를 한 쌍으로 저장한다(D13 7.2).
- 화면에 ChArUco 보드 검출 결과(모서리 수, 재투영 오차, 거리, 기울기)를 바로 보여 준다.
- 로봇이 0.3 s 이상 멈췄고 보드가 잘 보일 때만 찍히게 막는다.
- 찍을 때마다 사진(PNG), poses.yaml, session.yaml, handeye_poses.yaml을 바로 저장한다.
  중간에 꺼져도 찍은 것까지는 남는다.
- 끝나면 hand_eye_solve.py solve <폴더>로 계산한다.

[연결]
  구독: 컬러 영상, camera_info (vision.yaml camera.color_topic, info_topic과 같은 이름)
        /tf (base_link → 손목 끝 링크, camera_link → camera_color_optical_frame)
        또는 /nonrt_state_data (FR5 Command Server의 상태, --pose-source nonrt일 때)
        /joint_states (관절값 기록용, 있으면)
  출력: <폴더>/img_000.png ..., poses.yaml, session.yaml, handeye_poses.yaml

[순서]
  1) RealSense 드라이버와 로봇 상태(robot_state_publisher 또는 Command Server)를 먼저 켠다.
  2) 보드를 작업대에 고정하고(D13 7.1), 이 스크립트를 켠다.
  3) B가 로봇을 다음 자세로 옮기고 멈추면, A가 화면을 보고 Space로 찍는다.
     테두리가 초록이면 찍을 수 있고, 빨강이면 화면 아래 이유를 본다.
  4) 15개 이상, 목표 20개를 찍고 Q로 끝낸다(D13 7.2).

[혼자 찍을 때: --auto]                                              (11-29 추가)
  로봇을 손으로 끌어(드래그 모드) 또는 WebApp 조그로 옮기고 손을 떼면, READY가 --auto초(기본 1.5 s)
  이어질 때 저절로 찍는다. PC 앞으로 오가며 Space를 누르지 않아도 된다.
  - 이미 찍은 자세와 너무 가까우면(위치 30 mm 미만이면서 회전 5° 미만) 찍지 않는다.
    같은 자리에서 여러 장이 찍히는 것을 막기 위해서다. 화면에 'AUTO: move to a new pose'가 뜬다.
  - 찍히면 터미널 종소리(\a)를 내고 화면 테두리가 1초 동안 흰색으로 바뀌며, 큰 글씨 장수가 하나 오른다.
  - 잘못 찍힌 것은 나중에 PC에서 U로 지운다. Space 수동 찍기도 그대로 된다.
  - --no-gui와 함께 쓸 수 없다(터미널 입력을 기다리느라 화면 루프가 멈추므로).

[영상·자세 신선도 검사]                                              (11-29 추가)
  11-29 첫 촬영 18장 중 2장(13, 17번)이 사진과 자세가 서로 다른 순간의 것이어서 CT-3가 94 mm로 떨어졌다.
  같은 시각 카메라 드라이버가 'Frames didn't arrive within 5 seconds'를 내고 있었다(영상이 몇 초씩 멈춤).
  그래서 아래 세 가지가 모두 맞을 때만 찍는다.
  - 영상이 최근 IMAGE_MAX_AGE_S(0.5 s) 안에 들어왔다 (멈춘 영상이 아님).
  - 그 영상의 촬영 시각(header.stamp)이 로봇이 마지막으로 움직인 때보다 IMAGE_AFTER_STOP_S(0.1 s) 뒤다.
  - 자세 메시지(/nonrt_state_data 또는 /tf)가 최근 POSE_MAX_AGE_S(0.5 s) 안에 들어왔다.
  화면에는 'image stale', 'image before stop', 'pose stale'로 뜬다.

[사용]
  source /opt/ros/humble/setup.bash  (그리고 작업 공간 install/setup.bash)
  python3 hand_eye_capture.py --out calib/2026-11-23 --wrist-frame wrist3_link
  python3 hand_eye_capture.py --pose-source nonrt --euler xyz      # /tf가 없을 때
  python3 hand_eye_capture.py --no-gui                              # 화면 없이 터미널에서 Enter로 찍기
  python3 hand_eye_capture.py --pose-source nonrt --euler xyz --auto  # 혼자: 멈추면 1.5 s 뒤 자동 찍기

[설정]
  --wrist-frame 기본값은 wrist3_link다(가이드 RT-13의 tf2_echo와 같은 이름).
  설계서(D06 11절 2번)의 초기값은 tool0이므로, 실물 URDF에서 정한 이름을 넣는다.
  이름이 틀리면 화면에 'TF ...'가 뜨고 터미널에 있는 프레임 목록을 찍는다.

[주의]
  - 로봇 속도는 10%로 둔다(D13 7.2). 이 스크립트는 로봇을 움직이지 않는다. 비상 정지는 다른 한 사람이 맡는다.
    --auto로 혼자 찍을 때는 비상 정지 버튼을 손 닿는 곳에 둔다. --auto도 로봇을 움직이지 않고 찍기만 한다.
  - --pose-source nonrt일 때는 컨트롤러에서 Tool 0을 고른 상태여야 한다. Tool 1(TCP)이면
    손목 끝이 아니라 TCP 자세가 되어 결과가 틀린다. tool_num이 0이 아니면 찍지 않는다.
  - --euler는 M0 RT-13에서 /tf 값과 비교해 정한 순서를 넣는다(D06 11절 1번). 정하기 전에는 /tf를 쓴다.
  - 보드 규격을 인쇄물에서 재서 바꿨으면 --square-mm, --marker-mm로 넣는다. 이 값은 session.yaml에 남는다.

[!] OpenCV putText는 한글을 못 그린다. 화면 글자는 영어로 쓰고, 같은 내용을 터미널에 한글로 찍는다.

[설계서와의 차이]
  * D13 7.2는 관절값을 calib/handeye_poses.yaml에 둔다고 한다. 이 스크립트는 촬영 폴더 안에 쓰고,
    다음 보정에 다시 쓸 자세 목록으로 calib/에 복사하라고 끝에 안내한다.
  * D13에 없는 '찍기 전 검사'(로봇 멈춤, 모서리 수, 재투영 오차)를 더했다. 나쁜 사진을 처음부터 줄이기 위해서다.
  * D13은 두 사람(B 조작, A 찍기)을 전제로 한다. --auto(11-29)는 한 사람이 찍을 때를 위한 것이다.

의존성: ROS 2 Humble(rclpy, tf2_ros, sensor_msgs), numpy, OpenCV(aruco 포함), PyYAML.
        --pose-source nonrt일 때 fairino_msgs. 같은 폴더의 hand_eye_solve.py를 import한다.
작성: 11-23 (A 파트 도구, 제안). 저장소에 넣을 때는 kitting_bringup/scripts/를 제안한다(D13 7.3).
"""

import argparse
import collections
import datetime as dt
import os
import shutil
import sys
import threading
import time

import numpy as np
import cv2
import yaml

# 같은 폴더의 계산 스크립트에서 보드 검출과 변환 도우미를 가져온다 (한 곳에서만 고치기 위해)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hand_eye_solve import (Charuco, board_pose, make_T, R_to_quat, quat_to_R,  # noqa: E402 (경로를 먼저 더해야 import됨)
                            controller_R, rot_angle_deg, MIN_CORNERS, MAX_REPROJ_PX, MIN_POSES)


# ---------------------------------------------------------------------------
# 기본값                                                               (D13 7.2)
# ---------------------------------------------------------------------------
#: 로봇이 멈췄다고 보는 시간, s (default: 0.3, D13 7.2 '0.3 s 이상 멈춘 뒤')
SETTLE_S = 0.3
#: 멈춤 판정 위치 흔들림 상한, mm (default: 0.5)
STILL_POS_MM = 0.5
#: 멈춤 판정 회전 흔들림 상한, 도 (default: 0.1)
STILL_ROT_DEG = 0.1
#: 목표 자세 수 (default: 20, D13 7.2)
TARGET_POSES = 20
#: 권장 보드 거리 범위, m (default: 0.3~0.5, D13 7.2)
DIST_RANGE_M = (0.3, 0.5)
#: --auto만 쓰고 값을 안 줬을 때 READY가 이어져야 하는 시간, s (default: 1.5)
AUTO_HOLD_S = 1.5
#: --auto: 이미 찍은 자세와 이만큼 위치가 달라야 새 자세로 본다, mm (default: 30)
AUTO_MIN_MOVE_MM = 30.0
#: --auto: 또는 이만큼 방향이 달라야 새 자세로 본다, 도 (default: 5)
AUTO_MIN_ROT_DEG = 5.0
#: --auto: 찍은 뒤 테두리를 흰색으로 보여 주는 시간, s (default: 1.0)
AUTO_FLASH_S = 1.0
#: 영상이 이보다 오래전에 들어왔으면 멈춘 영상으로 보고 찍지 않는다, s (default: 0.5, 15 fps면 보통 0.07)
IMAGE_MAX_AGE_S = 0.5
#: 영상 촬영 시각이 로봇이 마지막으로 움직인 때보다 이만큼은 뒤여야 한다, s (default: 0.1)
IMAGE_AFTER_STOP_S = 0.1
#: 자세 메시지가 이보다 오래전에 들어왔으면 끊긴 것으로 본다, s (default: 0.5)
POSE_MAX_AGE_S = 0.5
#: 영상 header.stamp가 받은 시각과 이보다 많이 다르면 stamp를 믿지 않고 받은 시각을 쓴다, s (default: 2.0)
STAMP_TRUST_S = 2.0


# ---------------------------------------------------------------------------
# 촬영 기록 (ROS와 상관없는 부분)
# ---------------------------------------------------------------------------
class CaptureSession:
    """촬영 폴더 하나를 맡는다. 사진 저장, 자세 기록, 마지막 것 지우기, 요약.

    [호출] HandEyeCaptureNode(ROS) 또는 시험 코드가 frame과 자세를 넣어 부른다.
    [!] ROS 없이도 돌도록 나눠 두었다. 파일 형식은 hand_eye_solve.load_poses()와 짝이다.
    """

    def __init__(self, folder, cb, session_info):
        self.folder = folder
        self.cb = cb
        self.entries = []          #: 찍은 자세 목록 (poses.yaml의 poses)
        self.session = dict(session_info)
        self.session["board"] = cb.as_dict()
        self.session["opencv"] = cv2.__version__
        self.session.setdefault("created", dt.datetime.now().isoformat(timespec="seconds"))
        os.makedirs(folder, exist_ok=True)
        self._load_existing()

    def _load_existing(self):
        """같은 폴더에 이어서 찍을 때 이전 기록을 읽는다."""
        p = os.path.join(self.folder, "poses.yaml")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                self.entries = (yaml.safe_load(f) or {}).get("poses", [])
            print("[Capture] 이전 기록 %d개에 이어서 찍습니다: %s" % (len(self.entries), p))

    def next_name(self):
        """다음 사진 이름. 지운 번호를 다시 쓰지 않도록 가장 큰 번호 + 1로 정한다."""
        names = [e["image"] for e in self.entries]
        for sub in ("", "deleted"):               # 지워서 옮긴 사진 번호도 피한다
            d = os.path.join(self.folder, sub)
            if os.path.isdir(d):
                names += [n for n in os.listdir(d) if n.startswith("img_") and n.endswith(".png")]
        nums = [int(n[4:7]) for n in names if n[4:7].isdigit()]
        return "img_%03d.png" % ((max(nums) + 1) if nums else 0)

    def add(self, bgr, T_base_wrist, bp, extra):
        """사진과 자세 한 쌍을 저장한다.

        [인자] bgr: 원본 컬러 영상(표시용 글자 없는 것). T_base_wrist: 4x4(m).
               bp: board_pose() 결과. extra: 관절값, 컨트롤러 값 등 기록용 dict.
        [반환] 저장한 사진 이름
        """
        name = self.next_name()
        cv2.imwrite(os.path.join(self.folder, name), bgr)
        entry = {
            "image": name,
            "stamp": dt.datetime.now().isoformat(timespec="milliseconds"),
            "wrist_pose": {"translation_m": [round(float(v), 6) for v in T_base_wrist[:3, 3]],
                           "quat_xyzw": [round(float(v), 8) for v in R_to_quat(T_base_wrist[:3, :3])]},
            "board": {"corners": int(bp["n"]), "reproj_px": round(float(bp["reproj_px"]), 3),
                      "distance_m": round(float(np.linalg.norm(bp["t"])), 3),
                      "tilt_deg": round(float(np.degrees(np.arccos(abs(bp["R"][2, 2])))), 1)},
        }
        entry.update(extra)
        self.entries.append(entry)
        self.save()
        return name

    def undo(self):
        """마지막 자세를 기록에서 빼고 사진은 deleted/로 옮긴다(지우지 않음)."""
        if not self.entries:
            return None
        e = self.entries.pop()
        src = os.path.join(self.folder, e["image"])
        if os.path.exists(src):
            os.makedirs(os.path.join(self.folder, "deleted"), exist_ok=True)
            shutil.move(src, os.path.join(self.folder, "deleted", e["image"]))
        self.save()
        return e["image"]

    def save(self):
        """poses.yaml, session.yaml, handeye_poses.yaml을 다시 쓴다(찍을 때마다)."""
        self.session["n_poses"] = len(self.entries)
        with open(os.path.join(self.folder, "session.yaml"), "w", encoding="utf-8") as f:
            f.write("# hand_eye_capture.py 촬영 정보. hand_eye_solve.py가 읽는다.\n")
            yaml.safe_dump(self.session, f, allow_unicode=True, sort_keys=False)
        with open(os.path.join(self.folder, "poses.yaml"), "w", encoding="utf-8") as f:
            f.write("# 사진마다 base_frame → wrist_frame 자세 (m, 쿼터니언 xyzw)\n")
            yaml.safe_dump({"poses": self.entries}, f, allow_unicode=True, sort_keys=False)
        joints = [{"image": e["image"], "joints_deg": e.get("joints_deg")} for e in self.entries]
        with open(os.path.join(self.folder, "handeye_poses.yaml"), "w", encoding="utf-8") as f:
            f.write("# 다음 보정에 같은 자세를 쓰기 위한 관절값 목록 (D13 7.2). calib/handeye_poses.yaml로 복사해 둔다.\n")
            yaml.safe_dump({"poses": joints}, f, allow_unicode=True, sort_keys=False)

    def is_new_pose(self, T, min_move_mm=AUTO_MIN_MOVE_MM, min_rot_deg=AUTO_MIN_ROT_DEG):
        """T(base → 손목 끝, 4x4 m)가 이미 찍은 모든 자세와 충분히 다른지 본다(--auto용).

        [반환] True = 새 자세. 찍은 자세 중 하나라도 위치 차이 < min_move_mm 이면서
               회전 차이 < min_rot_deg 이면 False(같은 자리로 본다).
        [!] 위치나 회전 중 하나만 크게 달라도 새 자세다. 제자리에서 기울기만 바꾼 자세도 쓸모가 있기 때문이다.
        """
        for e in self.entries:
            wp = e.get("wrist_pose") or {}
            if "translation_m" not in wp or "quat_xyzw" not in wp:
                continue
            d_mm = float(np.linalg.norm(np.asarray(wp["translation_m"], float) - T[:3, 3])) * 1000.0
            d_deg = rot_angle_deg(quat_to_R(wp["quat_xyzw"]), T[:3, :3])
            if d_mm < min_move_mm and d_deg < min_rot_deg:
                return False
        return True

    def diversity(self):
        """찍은 자세의 다양성 요약: 보드 기울기 범위(도), 손목 자세끼리 최대 회전 차이(도)."""
        if len(self.entries) < 2:
            return None
        tilts = [e["board"]["tilt_deg"] for e in self.entries]
        Rs = [quat_to_R(e["wrist_pose"]["quat_xyzw"]) for e in self.entries]
        spread = max(rot_angle_deg(a, b) for a in Rs for b in Rs)
        return min(tilts), max(tilts), spread


def check_ready(bp, still, pose_ok, min_corners, max_reproj, image_ok=(True, "", "")):
    """지금 찍어도 되는지 본다.

    [인자] image_ok: (bool, 영어 이유, 한글 이유). 영상 신선도 검사 결과(11-29). 기본값은 '문제없음'.
    [반환] (bool, 화면용 영어 이유, 터미널용 한글 이유)
    """
    if not pose_ok[0]:
        return False, "robot pose: " + pose_ok[1], "로봇 자세를 못 읽음: " + pose_ok[1]
    if not still:
        return False, "robot moving", "로봇이 아직 움직이는 중"
    if not image_ok[0]:
        return False, image_ok[1], image_ok[2]
    if not bp["ok"]:
        return False, "board: %d corners" % bp["n"], "보드 모서리 %d개 (%d개 이상 필요)" % (bp["n"], min_corners)
    if bp["reproj_px"] > max_reproj:
        return False, "reproj %.2f px" % bp["reproj_px"], "재투영 %.2f px (%.1f px 이하 필요)" % (bp["reproj_px"], max_reproj)
    return True, "READY", "찍을 수 있음"


class StillDetector:
    """최근 SETTLE_S 동안 손목 자세가 거의 안 바뀌었으면 '멈춤'으로 본다."""

    def __init__(self, settle_s=SETTLE_S):
        self.settle_s = settle_s
        self.hist = collections.deque()   # 양쪽 끝에서 넣고 빼기 빠른 목록. (시각, 자세)를 시간 순으로 쌓는다
        self.moving_at = time.monotonic()  #: 마지막으로 '멈춤 아님'이었던 시각 (monotonic s). 영상 시각과 비교한다

    def update(self, T, now=None):
        """새 자세를 넣고 멈춤 여부를 돌려준다. T가 None이면 기록을 비운다."""
        now = time.monotonic() if now is None else now
        if T is None:
            self.hist.clear()
            self.moving_at = now
            return False
        if self.hist:                     # 바로 앞 자세와 달라졌으면 지금 움직이는 중
            T0 = self.hist[-1][1]
            if (np.linalg.norm(T0[:3, 3] - T[:3, 3]) * 1000 > STILL_POS_MM
                    or rot_angle_deg(T0[:3, :3], T[:3, :3]) > STILL_ROT_DEG):
                self.moving_at = now
        self.hist.append((now, T))
        while self.hist and now - self.hist[0][0] > self.settle_s + 0.5:
            self.hist.popleft()
        window = [h for h in self.hist if now - h[0] <= self.settle_s]
        if not window or now - self.hist[0][0] < self.settle_s:
            return False                  # 아직 SETTLE_S만큼 쌓이지 않음
        for _, Tk in window:
            if np.linalg.norm(Tk[:3, 3] - T[:3, 3]) * 1000 > STILL_POS_MM:
                return False
            if rot_angle_deg(Tk[:3, :3], T[:3, :3]) > STILL_ROT_DEG:
                return False
        return True


def image_freshness(frame_rx, frame_stamp, moving_at, now=None):
    """영상이 지금 찍어도 될 만큼 새것인지 본다(11-29).

    [인자] frame_rx: 영상을 받은 시각(monotonic s). frame_stamp: 영상 촬영 시각(monotonic s로 바꾼 값, 모르면 None).
           moving_at: 로봇이 마지막으로 움직인 시각(monotonic s, StillDetector.moving_at).
    [반환] (bool, 영어 이유, 한글 이유)
    [!] 촬영 시각을 모르면 받은 시각으로 대신한다. 받은 시각은 촬영보다 늦으므로 조금 너그러운 쪽이다.
    """
    now = time.monotonic() if now is None else now
    if frame_rx is None:
        return False, "no image", "영상이 아직 없음"
    age = now - frame_rx
    if age > IMAGE_MAX_AGE_S:
        # 한글 이유는 숫자 없이 둔다. 터미널은 이유가 바뀔 때만 찍으므로, 숫자가 있으면 줄이 계속 쌓인다
        return False, "image stale %.1f s" % age, "영상이 멈춤 (%.1f초 넘게 안 들어옴, 카메라 드라이버 확인)" % IMAGE_MAX_AGE_S
    shot = frame_stamp if frame_stamp is not None else frame_rx
    if shot < moving_at + IMAGE_AFTER_STOP_S:
        return False, "image before stop", "로봇이 멈춘 뒤의 영상을 기다리는 중"
    return True, "", ""


def image_to_bgr(msg):
    """sensor_msgs/Image를 OpenCV BGR 배열로 바꾼다. cv_bridge 없이 쓰려고 직접 만든다.

    [주의] RealSense 컬러는 보통 rgb8이다. 다른 형식이면 None을 돌려주고 터미널에 형식을 찍는다.
    """
    enc = msg.encoding.lower()
    buf = np.frombuffer(bytes(msg.data), dtype=np.uint8)
    if enc in ("rgb8", "bgr8"):
        img = buf.reshape(msg.height, msg.step)[:, :msg.width * 3].reshape(msg.height, msg.width, 3)
        return cv2.cvtColor(img, cv2.COLOR_RGB2BGR) if enc == "rgb8" else img.copy()
    if enc in ("mono8", "8uc1"):
        img = buf.reshape(msg.height, msg.step)[:, :msg.width]
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if enc in ("yuv422_yuy2", "yuyv", "yuv422"):
        img = buf.reshape(msg.height, msg.step)[:, :msg.width * 2].reshape(msg.height, msg.width, 2)
        return cv2.cvtColor(img, cv2.COLOR_YUV2BGR_YUY2)
    return None


# ---------------------------------------------------------------------------
# ROS 2 노드
# ---------------------------------------------------------------------------
def build_node_class():
    """rclpy가 있을 때만 노드 클래스를 만든다. ROS 없이 import해도 CaptureSession은 쓸 수 있게 하려는 것이다."""
    import rclpy  # noqa: F401  (아래 클래스가 쓰는 모듈을 먼저 불러 오류를 일찍 낸다)
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data, QoSProfile, ReliabilityPolicy
    from rclpy.time import Time
    from sensor_msgs.msg import Image, CameraInfo, JointState
    import tf2_ros

    class HandEyeCaptureNode(Node):
        """영상, 카메라 내부 값, 로봇 자세를 받아 최신 값을 들고 있는 노드.

        [!] 콜백은 백그라운드 스레드에서 돈다. 최신 값은 self._lock으로 지킨다.
        """

        def __init__(self, a):
            super().__init__("hand_eye_capture")
            self.a = a
            self._lock = threading.Lock()
            self.frame = None              #: 최신 컬러 영상(BGR)
            self.frame_rx = None           #: 그 영상을 받은 시각 (monotonic s)
            self.frame_stamp = None        #: 그 영상의 촬영 시각 header.stamp를 monotonic s로 바꾼 값 (믿을 수 없으면 None)
            self.nonrt_rx = None           #: 최신 /nonrt_state_data를 받은 시각 (monotonic s)
            self.K = None                  #: 3x3 카메라 행렬 (camera_info)
            self.dist = None               #: 왜곡 계수
            self.cam_info = {}
            self.nonrt = None              #: 최신 /nonrt_state_data
            self.joints = None             #: 최신 /joint_states (이름 → 도)
            self._warned_enc = False
            self.tf_buffer = tf2_ros.Buffer()
            self.tf_listener = tf2_ros.TransformListener(self.tf_buffer, self)
            # [!] 영상은 RELIABLE로 받는다 (11/26). D435 드라이버가 영상을 RELIABLE로 보내는데, best effort(sensor_data)로
            #     받으면 VirtualBox VM에서 한 장 약 2.7 MB인 영상이 조각 하나만 빠져도 버려져 한 장도 안 들어왔다.
            #     드라이버 QoS를 SENSOR_DATA(best effort)로 바꿔 켰다면 여기도 qos_profile_sensor_data로 되돌린다.
            self.create_subscription(Image, a.color_topic, self._on_image,
                                     QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
            self.create_subscription(CameraInfo, a.info_topic, self._on_info, qos_profile_sensor_data)
            self.create_subscription(JointState, a.joint_topic, self._on_joints, 10)
            if a.pose_source == "nonrt":
                try:
                    from fairino_msgs.msg import RobotNonrtState
                except ImportError:
                    sys.exit("[Capture] fairino_msgs를 못 찾았습니다. 작업 공간 install/setup.bash를 source 하세요.")
                self.create_subscription(RobotNonrtState, a.state_topic, self._on_nonrt, 10)
            self.Time = Time

        # --- 콜백 -----------------------------------------------------------
        def _on_image(self, msg):
            bgr = image_to_bgr(msg)
            if bgr is None:
                if not self._warned_enc:
                    self.get_logger().error("[Capture] 지원하지 않는 영상 형식: %s" % msg.encoding)
                    self._warned_enc = True
                return
            rx_mono, rx_wall = time.monotonic(), time.time()
            st = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
            # header.stamp는 벽시계(time.time()) 기준이다. 받은 시각과 너무 다르면(시계 영역이 다름) 믿지 않는다
            stamp_mono = rx_mono - (rx_wall - st) if abs(rx_wall - st) <= STAMP_TRUST_S else None
            with self._lock:
                self.frame = bgr
                self.frame_rx = rx_mono
                self.frame_stamp = stamp_mono

        def _on_info(self, msg):
            with self._lock:
                self.K = np.array(msg.k, dtype=float).reshape(3, 3)
                self.dist = np.array(msg.d, dtype=float).ravel() if len(msg.d) else np.zeros(5)
                self.cam_info = {"K": [float(v) for v in msg.k], "dist": [float(v) for v in self.dist],
                                 "width": int(msg.width), "height": int(msg.height),
                                 "frame_id": msg.header.frame_id, "distortion_model": msg.distortion_model}

        def _on_joints(self, msg):
            with self._lock:
                self.joints = {n: float(np.degrees(p)) for n, p in zip(msg.name, msg.position)}

        def _on_nonrt(self, msg):
            with self._lock:
                self.nonrt = msg
                self.nonrt_rx = time.monotonic()

        # --- 읽기 -----------------------------------------------------------
        def latest(self):
            """(영상, K, dist) 최신 값. 아직 없으면 None이 섞여 있다."""
            with self._lock:
                return (None if self.frame is None else self.frame.copy()), self.K, self.dist

        def frame_times(self):
            """(받은 시각, 촬영 시각) monotonic s. 영상 신선도 검사용(11-29)."""
            with self._lock:
                return self.frame_rx, self.frame_stamp

        def wrist_pose(self):
            """base → 손목 끝 4x4(m)와 기록용 정보.

            [반환] (T 또는 None, 이유 또는 '', extra dict)
            """
            a = self.a
            if a.pose_source == "tf":
                try:
                    tf = self.tf_buffer.lookup_transform(a.base_frame, a.wrist_frame, self.Time())
                except Exception as e:     # 프레임 이름이 틀리거나 아직 TF가 안 들어옴
                    return None, "TF %s->%s" % (a.base_frame, a.wrist_frame), {"error": str(e)}
                st = tf.header.stamp.sec + tf.header.stamp.nanosec * 1e-9
                if st > 0 and abs(time.time() - st) > POSE_MAX_AGE_S:     # /tf가 끊겨 옛 값만 남음 (11-29)
                    return None, "pose stale %.1f s" % (time.time() - st), {}
                tr, q = tf.transform.translation, tf.transform.rotation
                return make_T(quat_to_R([q.x, q.y, q.z, q.w]), [tr.x, tr.y, tr.z]), "", {}
            with self._lock:
                m, m_rx = self.nonrt, self.nonrt_rx
            if m is None:
                return None, "no " + a.state_topic, {}
            if time.monotonic() - m_rx > POSE_MAX_AGE_S:                   # 상태 토픽이 끊김 (11-29)
                return None, "pose stale %.1f s" % (time.monotonic() - m_rx), {}
            if int(getattr(m, "tool_num", 0)) != 0:
                return None, "tool_num=%d (need Tool 0)" % m.tool_num, {}
            if hasattr(m, "robot_motion_done") and not bool(m.robot_motion_done):
                return None, "motion not done", {}
            xyz = [m.cart_x_cur_pos, m.cart_y_cur_pos, m.cart_z_cur_pos]
            rxyz = [m.cart_a_cur_pos, m.cart_b_cur_pos, m.cart_c_cur_pos]
            T = make_T(controller_R(a.euler, rxyz), np.array(xyz) / 1000.0)
            return T, "", {"controller_pose": {"xyz_mm": [round(float(v), 3) for v in xyz],
                                               "rxyz_deg": [round(float(v), 4) for v in rxyz],
                                               "euler": a.euler, "tool_num": int(m.tool_num)}}

        def joints_deg(self):
            """관절값(도). nonrt가 있으면 j1~j6, 아니면 /joint_states. 없으면 None."""
            with self._lock:
                m, js = self.nonrt, self.joints
            if m is not None:
                return [round(float(getattr(m, "j%d_cur_pos" % i)), 4) for i in range(1, 7)], None
            if js:
                names = sorted(js)
                return [round(js[n], 4) for n in names], names
            return None, None

        def link_to_optical(self):
            """camera_link → 광학 프레임 변환(드라이버가 발행). 못 읽으면 None."""
            try:
                tf = self.tf_buffer.lookup_transform(self.a.link_frame, self.a.optical_frame, self.Time())
            except Exception:
                return None
            tr, q = tf.transform.translation, tf.transform.rotation
            return {"parent": self.a.link_frame, "child": self.a.optical_frame,
                    "translation_m": [float(tr.x), float(tr.y), float(tr.z)],
                    "quat_xyzw": [float(q.x), float(q.y), float(q.z), float(q.w)]}

        def frames_text(self):
            """TF에 있는 프레임 목록(이름이 틀렸을 때 터미널에 보여 줌)."""
            try:
                return self.tf_buffer.all_frames_as_string()
            except Exception:
                return "(읽지 못함)"

    return HandEyeCaptureNode


# ---------------------------------------------------------------------------
# 화면 그리기 (글자는 영어, [!] 참고)
# ---------------------------------------------------------------------------
def draw_overlay(bgr, bp, K, dist, cb, ready, why_en, n, div, auto_line=None, flash=False):
    """보드 검출 결과와 상태를 영상 위에 그린 표시용 사본을 돌려준다.

    [인자] auto_line: --auto일 때 한 줄 상태(없으면 None). flash: True면 방금 자동으로 찍었다는 뜻으로
           테두리를 흰색으로 굵게 그린다. --auto일 때는 멀리서도 보이게 오른쪽 아래에 큰 글씨로 장수를 쓴다.
    """
    view = bgr.copy()
    if bp["corners"] is not None:
        for c in bp["corners"]:
            cv2.circle(view, (int(c[0]), int(c[1])), 4, (0, 255, 255), -1)
    if bp["ok"] and hasattr(cv2, "drawFrameAxes"):
        cv2.drawFrameAxes(view, K, dist, cv2.Rodrigues(bp["R"])[0], bp["t"], cb.square_m * 2)
    color = (0, 200, 0) if ready else (0, 0, 255)
    if flash:
        cv2.rectangle(view, (2, 2), (view.shape[1] - 3, view.shape[0] - 3), (255, 255, 255), 24)
    else:
        cv2.rectangle(view, (2, 2), (view.shape[1] - 3, view.shape[0] - 3), color, 6)
    lines = ["poses %d (min %d, target %d)" % (n, MIN_POSES, TARGET_POSES)]
    if bp["ok"]:
        d = float(np.linalg.norm(bp["t"]))
        tilt = float(np.degrees(np.arccos(abs(bp["R"][2, 2]))))
        lines.append("corners %d  reproj %.2f px  dist %.2f m%s  tilt %.0f deg"
                     % (bp["n"], bp["reproj_px"], d, "" if DIST_RANGE_M[0] <= d <= DIST_RANGE_M[1] else " (0.3-0.5!)", tilt))
    else:
        lines.append("corners %d" % bp["n"])
    if div:
        lines.append("tilt range %.0f-%.0f deg, wrist spread %.0f deg" % div)
    lines.append(("READY  " if ready else "WAIT: ") + ("" if ready else why_en))
    if auto_line:
        lines.append(auto_line)
    lines.append("[Space] capture  [U] undo last  [Q] quit")
    panel = view.copy()                                   # 글자 뒤에 반투명 검은 띠를 깔아 읽기 쉽게 한다
    cv2.rectangle(panel, (8, 8), (720, 16 + 28 * len(lines)), (0, 0, 0), -1)
    view = cv2.addWeighted(panel, 0.55, view, 0.45, 0)
    y = 32
    for s in lines:
        cv2.putText(view, s, (16, y), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 1, cv2.LINE_AA)
        y += 28
    if auto_line is not None:                              # 멀리서 보는 큰 장수 표시 (--auto)
        big = "%d/%d" % (n, TARGET_POSES)
        (tw, th), _ = cv2.getTextSize(big, cv2.FONT_HERSHEY_SIMPLEX, 3.0, 8)
        org = (view.shape[1] - tw - 30, view.shape[0] - 30)
        cv2.putText(view, big, org, cv2.FONT_HERSHEY_SIMPLEX, 3.0, (0, 0, 0), 14, cv2.LINE_AA)
        cv2.putText(view, big, org, cv2.FONT_HERSHEY_SIMPLEX, 3.0, color if not flash else (255, 255, 255),
                    8, cv2.LINE_AA)
    return view


# ---------------------------------------------------------------------------
# 실행
# ---------------------------------------------------------------------------
def parse_args(argv):
    ap = argparse.ArgumentParser(description="Hand-Eye 보정 사진과 로봇 자세 함께 찍기 (D13 7.2)")
    ap.add_argument("--out", default=os.path.join("calib", dt.date.today().isoformat()),
                    help="저장 폴더 (default: calib/오늘날짜). 같은 폴더면 이어서 찍는다")
    ap.add_argument("--color-topic", default="/camera/camera/color/image_raw")
    ap.add_argument("--info-topic", default="/camera/camera/color/camera_info")
    ap.add_argument("--joint-topic", default="/joint_states")
    ap.add_argument("--pose-source", choices=["tf", "nonrt"], default="tf",
                    help="tf: /tf의 base→손목 끝(권장, D13 7.2). nonrt: 컨트롤러 값(Tool 0)")
    ap.add_argument("--state-topic", default="/nonrt_state_data")
    ap.add_argument("--euler", default="xyz", help="nonrt일 때 rx, ry, rz 순서 (RT-13에서 정한 값)")
    ap.add_argument("--base-frame", default="base_link")
    ap.add_argument("--wrist-frame", default="wrist3_link", help="손목 끝 링크 (D06 11절 2번)")
    ap.add_argument("--link-frame", default="camera_link")
    ap.add_argument("--optical-frame", default="camera_color_optical_frame")
    ap.add_argument("--squares", default="7x5", help="보드 사각형 수 가로x세로 (default: 7x5)")
    ap.add_argument("--square-mm", type=float, default=30.0, help="인쇄물에서 잰 사각형 한 변")
    ap.add_argument("--marker-mm", type=float, default=22.0, help="인쇄물에서 잰 마커 한 변")
    ap.add_argument("--dict", default="DICT_5X5_100")
    ap.add_argument("--min-corners", type=int, default=MIN_CORNERS)
    ap.add_argument("--max-reproj", type=float, default=MAX_REPROJ_PX)
    ap.add_argument("--no-gui", action="store_true", help="화면 없이 터미널에서 Enter로 찍기")
    ap.add_argument("--auto", type=float, nargs="?", const=AUTO_HOLD_S, default=None, metavar="SEC",
                    help="혼자 찍기: READY가 SEC초 이어지면 자동으로 찍음 (값 없이 쓰면 %.1f)" % AUTO_HOLD_S)
    ap.add_argument("--auto-move-mm", type=float, default=AUTO_MIN_MOVE_MM,
                    help="--auto: 찍은 자세와 이만큼 떨어져야 새 자세 (default: %.0f)" % AUTO_MIN_MOVE_MM)
    ap.add_argument("--auto-rot-deg", type=float, default=AUTO_MIN_ROT_DEG,
                    help="--auto: 또는 이만큼 돌아야 새 자세 (default: %.0f)" % AUTO_MIN_ROT_DEG)
    return ap.parse_known_args(argv)     # 남는 인자(--ros-args ...)는 rclpy에 넘긴다


def main(argv=None):
    a, ros_args = parse_args(sys.argv[1:] if argv is None else argv)
    if a.auto is not None and a.no_gui:
        sys.exit("[Capture] --auto는 --no-gui와 함께 쓸 수 없습니다(화면 루프가 있어야 자동으로 찍힘).")
    if a.auto is not None and a.auto < SETTLE_S:
        sys.exit("[Capture] --auto 값은 %.1f s 이상이어야 합니다." % SETTLE_S)
    try:
        import rclpy
        from rclpy.executors import SingleThreadedExecutor
    except ImportError:
        sys.exit("[Capture] rclpy가 없습니다. source /opt/ros/humble/setup.bash 후 다시 실행하세요.")
    try:   # 보드 축이 화면 밖으로 나갈 때마다 찍히는 OpenCV 경고를 끈다 (터미널이 넘치지 않게)
        cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
    except AttributeError:
        pass
    sx, sy = (int(v) for v in a.squares.lower().split("x"))
    cb = Charuco(sx, sy, a.square_mm / 1000.0, a.marker_mm / 1000.0, a.dict)

    rclpy.init(args=ros_args)
    node = build_node_class()(a)
    ex = SingleThreadedExecutor()
    ex.add_node(node)
    threading.Thread(target=ex.spin, daemon=True).start()   # 콜백은 뒤에서, 화면은 앞(main 스레드)에서

    info = {"pose_source": a.pose_source, "base_frame": a.base_frame, "wrist_frame": a.wrist_frame,
            "color_topic": a.color_topic, "camera": None, "link_to_optical": None}
    if a.pose_source == "nonrt":
        info["euler_seq"] = a.euler
    sess = CaptureSession(a.out, cb, info)
    still = StillDetector()
    print("[Capture] 저장 폴더: %s" % os.path.abspath(a.out))
    print("[Capture] 영상과 camera_info를 기다립니다 ... (%s)" % a.color_topic)

    gui = not a.no_gui
    last_why = None
    frames_printed = False
    ready_since = None          # --auto: READY(새 자세)가 시작된 시각. 끊기면 None
    flash_until = 0.0           # --auto: 이 시각까지 테두리를 흰색으로
    last_auto_state = None      # --auto: 터미널에 같은 안내를 되풀이하지 않으려고
    if a.auto is not None:
        print("[Capture] 자동 찍기: 멈춘 뒤 READY가 %.1f s 이어지면 찍습니다. 새 자세 기준 %.0f mm 또는 %.0f°."
              % (a.auto, a.auto_move_mm, a.auto_rot_deg))
    try:
        while rclpy.ok():
            # [!] 시각을 영상보다 먼저 읽는다. 그 사이 새 영상이 와도 검사는 더 옛 시각으로 하게 되어 안전한 쪽이다
            f_rx, f_stamp = node.frame_times() if hasattr(node, "frame_times") else (time.monotonic(), None)
            bgr, K, dist = node.latest()
            if bgr is None or K is None:
                time.sleep(0.1)
                continue
            if sess.session.get("camera") is None:            # 처음 한 번: 카메라 내부 값과 link→광학 기록
                sess.session["camera"] = node.cam_info
                sess.save()
            if sess.session.get("link_to_optical") is None:
                l2o = node.link_to_optical()
                if l2o:
                    sess.session["link_to_optical"] = l2o
                    sess.save()
            T, why_pose, extra = node.wrist_pose()
            if T is None and not frames_printed and a.pose_source == "tf":
                print("[Capture] %s → %s TF를 못 읽습니다. 지금 있는 프레임:\n%s"
                      % (a.base_frame, a.wrist_frame, node.frames_text()))
                frames_printed = True
            is_still = still.update(T)
            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            bp = board_pose(cb, gray, K, dist, a.min_corners)
            img_ok = image_freshness(f_rx, f_stamp, still.moving_at)
            ready, why_en, why_ko = check_ready(bp, is_still, (T is not None, why_pose), a.min_corners, a.max_reproj,
                                                img_ok)
            if why_ko != last_why:
                print("[Capture] 상태: %s" % why_ko)
                last_why = why_ko

            auto_fire, auto_line, auto_shot = False, None, False
            if a.auto is not None:                           # --auto: 새 자세에서 READY가 이어지면 찍는다
                now = time.monotonic()
                new_pose = T is not None and sess.is_new_pose(T, a.auto_move_mm, a.auto_rot_deg)
                if ready and new_pose:
                    if ready_since is None:
                        ready_since = now
                    left = a.auto - (now - ready_since)
                    auto_line, auto_state = "AUTO: capture in %.1f s" % max(left, 0.0), "count"
                    auto_fire = left <= 0
                else:
                    ready_since = None
                    if ready and not new_pose:
                        auto_line, auto_state = "AUTO: move to a new pose", "same"
                    else:
                        auto_line, auto_state = "AUTO: waiting for READY", "wait"
                if auto_state != last_auto_state:
                    if auto_state == "same":
                        print("[Capture] 자동: 이미 찍은 자세와 가깝습니다. 다른 자세로 옮기세요.")
                    last_auto_state = auto_state

            if gui:
                view = draw_overlay(bgr, bp, K, dist, cb, ready, why_en, len(sess.entries), sess.diversity(),
                                    auto_line=auto_line, flash=time.monotonic() < flash_until)
                cv2.imshow("hand_eye_capture", view)
                key = cv2.waitKey(30) & 0xFF
                if key == 255 and auto_fire:                    # 누른 키가 없을 때만 자동 찍기
                    key, auto_shot = 32, True
            else:
                cmd = input("[Capture] Enter=찍기, u=마지막 지우기, q=끝 (%d개) > " % len(sess.entries)).strip().lower()
                key = {"": 32, "u": ord("u"), "q": ord("q")}.get(cmd, 255)
                if key == 32:                                   # 터미널 모드: Enter 순간의 값을 다시 읽는다
                    f_rx, f_stamp = node.frame_times() if hasattr(node, "frame_times") else (time.monotonic(), None)
                    bgr, K, dist = node.latest()
                    T, why_pose, extra = node.wrist_pose()
                    bp = board_pose(cb, cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), K, dist, a.min_corners)
                    # 터미널 모드는 멈춤 판정을 사람이 한다. 영상이 멈춰 있지 않은지만 본다 (11-29)
                    img_ok = image_freshness(f_rx, f_stamp, float("-inf"))
                    ready, why_en, why_ko = check_ready(bp, True, (T is not None, why_pose),
                                                        a.min_corners, a.max_reproj, img_ok)

            if key in (32, ord("c")):
                if not ready:
                    print("[Capture] 찍지 않음: %s" % why_ko)
                    continue
                joints, jnames = node.joints_deg()
                rec = {"pose_source": a.pose_source, "joints_deg": joints}
                if jnames:
                    rec["joint_names"] = jnames
                rec.update(extra)
                name = sess.add(bgr, T, bp, rec)
                d = sess.diversity()
                print("[Capture] %s%s 저장 (%d개). 모서리 %d, 재투영 %.2f px%s"
                      % ("자동 " if auto_shot else "", name, len(sess.entries), bp["n"], bp["reproj_px"],
                         "" if not d else ", 기울기 %.0f~%.0f°, 손목 회전 폭 %.0f°" % d))
                ready_since = None
                if a.auto is not None:
                    flash_until = time.monotonic() + AUTO_FLASH_S
                    sys.stdout.write("\a")                   # 터미널 종소리 (켜져 있으면)
                    sys.stdout.flush()
            elif key == ord("u"):
                gone = sess.undo()
                print("[Capture] %s" % ("%s 지움 (deleted/로 옮김), %d개 남음" % (gone, len(sess.entries))
                                        if gone else "지울 것이 없습니다"))
            elif key in (ord("q"), 27):
                break
    except KeyboardInterrupt:
        pass
    finally:
        if gui:
            cv2.destroyAllWindows()
        n = len(sess.entries)
        print("[Capture] 끝. %d개 저장 (%s)" % (n, os.path.abspath(a.out)))
        if n < MIN_POSES:
            print("[Capture] 권장 %d개보다 적습니다. 같은 --out으로 다시 켜면 이어서 찍습니다." % MIN_POSES)
        if sess.session.get("link_to_optical") is None:
            print("[Capture] camera_link → 광학 프레임 TF를 못 읽었습니다. 계산 결과는 광학 프레임 기준이 됩니다.")
        print("[Capture] 다음: python3 hand_eye_solve.py solve %s --who 이름" % a.out)
        print("[Capture] 같은 자세를 다음에 다시 쓰려면 handeye_poses.yaml을 calib/handeye_poses.yaml로 복사하세요.")
        node.destroy_node()
        rclpy.try_shutdown() if hasattr(rclpy, "try_shutdown") else rclpy.shutdown()


if __name__ == "__main__":      # 직접 실행할 때만 main()을 부른다
    main()
