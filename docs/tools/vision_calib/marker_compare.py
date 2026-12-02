#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
==============================================================================
marker_compare.py  -  상자 마커 크기 비교 시험 (30 mm · 20 mm · 15 mm)
==============================================================================
한 장의 카드에 30, 20, 15 mm 마커를 나란히 인쇄해 D435로 같은 자세에서 여러 장 찍고,
크기별로 위치와 방향이 얼마나 흔들리는지, 서로 방향이 얼마나 어긋나는지 비교한다.
상자 마커를 15 mm로 줄여도 되는지(2-A, 11/24) 정하기 전에 실물로 확인하는 도구다.
- sheet:    비교 카드 PDF를 만든다 (aruco_print.py의 함수를 쓴다).
- grab:     D435 영상을 보며 Space를 누르면 연속 N장(기본 20장)과 camera_info를 저장한다 (ROS 2 필요).
- report:   높이별 폴더를 읽어 크기마다 흔들림, 구멍 위치 오차 어림, 방향 차이를 표로 낸다.
- selftest: 답을 아는 합성 사진으로 report가 맞게 계산하는지 본다 (ROS 2, 카메라 없이).

[연결]
  가져옴: 같은 폴더의 aruco_print.py (마커 그리기, 검출, 눈금자). 두 파일을 같은 폴더에 둔다.
  구독:   컬러 영상, camera_info (grab만. hsv_check.py, hand_eye_capture.py와 같은 토픽 이름)
  씀:     <out>/<label>/frame_NNN.png, camera_info.json, meta.json
          <out>/marker_compare_report.txt, marker_compare_frames.csv (report)
[순서]  (매뉴얼 1.2 뒤, 2-A 시험)
  1) sheet로 카드를 인쇄한다(100%). 눈금자를 재고, 세 마커 한 변을 캘리퍼스로 잰다.
  2) 카드를 휘지 않는 판(폼보드, 상자 윗판)에 평평하게 붙여 상자 자리에 놓는다.
  3) B가 로봇을 BOX_VIEW 높이(카드 위 0.30, 0.35, 0.40 m, 수직으로 내려다봄)로 옮길 때마다
     grab --label h300 / h350 / h400 으로 20장씩 찍는다. 찍는 동안 로봇과 카드를 건드리지 않는다.
  4) 카드를 30° 쯤 돌려 놓고 한 번 더 찍으면(--label h350_r30) 방향에 따른 차이도 본다 (선택).
  5) report에 1)에서 잰 크기를 --sizes로 주고 돌린다. 크기별 판정과 맨 아래 '정리'를 본다.
[사용]
  python3 marker_compare.py sheet                                  # markers/compare_card.pdf
  python3 marker_compare.py grab --out cmp/2026-11-25 --label h350 # ROS 2 터미널에서
  python3 marker_compare.py report cmp/2026-11-25 --sizes 30=29.92,20=19.95,15=14.96
  python3 marker_compare.py selftest

[근거]
  자세 추정은 D08 6절과 같다: 모서리 4개로 solvePnP(IPPE_SQUARE)를 풀어 방향과 xy를 얻고, z는 평면에서 얻는다.
  여기서는 깊이 대신 가장 큰 마커(30 mm)의 평균 자세로 카드 평면을 정하고, 각 마커 모서리 4점의 빛살을
  그 평면과 만나게 해 평면 위 사각형을 얻은 뒤, 그 중심과 변 방향으로 위치와 방향을 구한다 (--method plane, 기본).
  카드가 한 평면이라 실제 깊이 평면 맞춤과 같은 효과다. D08 문장 그대로(마커 자신의 solvePnP 방향)는 --method pnp.
  구멍 오차 어림: 마커에서 L mm 떨어진 구멍의 위치 오차 95% ≈ 2.45 × √((σx² + σy² + (L·σθ)²) / 2).
  σ는 같은 자세에서 찍은 사진 사이의 흔들림(표준편차)이다. 'n장 평균'은 σ/√n으로 어림한다 (D08 n_frames 3장).
[판정]  (제안, 11/24. 판정 지렛대 L 기본 94 mm = 2-A 상자 가운데 → 가장 먼 구멍)
  좋음:       모든 사진에서 검출, 3장 평균 95% 오차 ≤ 0.5 mm, 30 mm와 방향 차이 평균 ≤ 0.3°, 거리 차이 ≤ 0.5 mm
  쓸 수 있음: 모든 사진에서 검출, 3장 평균 95% 오차 ≤ 1.0 mm (방향·거리 차이 조건은 같음)
  부족:       그 밖
  끼우기 목표는 구멍 중심 ±1.5 mm이고 Hand-Eye가 그중 대부분을 쓰므로 마커 몫은 0.5 mm 안팎이어야 한다 (D08 7절).

[주의]
  - 같은 자세의 흔들림만 잰다. 인쇄 크기 오차, Hand-Eye 오차 같은 치우침은 이 시험으로 안 보인다.
    인쇄 크기는 1)에서 잰 값을 --sizes로 넣어 없앤다.
  - 30 mm와의 방향 차이·거리 차이는 카드가 평평하고 인쇄 배율이 맞다는 가정에서만 뜻이 있다.
  - 카드 위 ID는 크기와 같은 번호(30, 20, 15)라서 상자 마커(10, 11)·기준 마커(0)와 섞이지 않는다.
[!] OpenCV putText는 한글을 못 그려서 grab 화면 글자는 영어로 쓴다.
[!] 노트북에서는 터미널마다 'export PYTHONPATH=/usr/lib/python3/dist-packages:$PYTHONPATH'를 먼저 친다 (매뉴얼 0.2).

[설계서와의 차이]
  * D08에는 없는 시험 도구다 (11/24 상자 마커 크기 검토에서 나옴). 판정 기준과 카드 배치는 이 파일이 정한 제안 값이다.
  * D08은 z를 깊이 영상에서 얻지만, 이 도구는 깊이를 저장하지 않고 30 mm 마커 평면을 쓴다 (위 [근거]).
  * D08 6절은 방향을 solvePnP(IPPE_SQUARE)에서 얻는다. 이 도구의 기본(plane)은 모서리를 평면에 비춰 얻는다.
    합성 시험(11/24)에서 작은 마커의 IPPE 방향이 튀었기 때문이다 (analyse_set의 [!]). 실물 결과를 보고 marker.py에서 정한다.
  * 모서리 다듬기는 SUBPIX를 기본으로 한다. D08에는 정해져 있지 않고, OpenCV 기본값(none)은 정수 화소라 작은 마커에서 치우쳤다.

의존성: Python 3.8 이상, numpy, OpenCV(apt 4.5.4 또는 4.7 이상), Pillow. grab만 ROS 2 Humble(rclpy, sensor_msgs).
작성: 11-24 (A 파트 도구, 제안). 저장소에 넣을 때는 kitting_bringup/scripts/marker_compare.py (D13).
==============================================================================
"""

import argparse
import datetime as dt
import glob
import json
import math
import os
import sys
import tempfile
import threading
import time

import numpy as np
import cv2
from PIL import Image, ImageDraw

# 같은 폴더의 aruco_print.py에서 함수를 가져온다. 다른 폴더에서 실행해도 찾도록 이 파일의 폴더를 경로에 넣는다
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aruco_print as ap  # noqa: E402  (noqa: 위의 경로 줄 뒤에 import가 와야 해서 검사기 경고를 끈다)


# ---------------- 비교 카드 ----------------    (D08 6절, 11/24 상자 마커 크기 검토)
#: 사전. 우리 셀 마커와 같다
DICT_NAME = ap.DEFAULT_DICT
#: 카드 위 마커: (ID, 한 변 mm, 중심 x mm, 중심 y mm). 30 mm 마커 중심이 원점, x는 오른쪽, y는 위
#: ID를 크기와 같은 번호로 두어 헷갈리지 않게 했다. 줄을 더하면 카드 폭(CARD_RECT_MM)도 같이 늘린다
CARD = [
    (30, 30.0, 0.0, 0.0),     # 설계값 (D08 6절)
    (20, 20.0, 50.0, 0.0),    # 1x2 두 줄을 옆으로 밀었을 때 들어가는 크기 (11/24 검토)
    (15, 15.0, 90.0, 0.0),    # 2-A 시험 크기 (11/24)
]
#: 기준 마커(평면과 방향의 기준). 가장 큰 마커가 가장 덜 흔들린다
REF_ID = 30
#: 자를 카드 사각형 (x0, y0, x1, y1) mm. 30 mm 마커 중심 기준, 각 마커 흰 여백 칸 하나보다 넉넉하다
CARD_RECT_MM = (-25.0, -25.0, 105.0, 25.0)
#: 용지 위에서 30 mm 마커 중심의 자리 (왼쪽 위에서 x, y) mm
CARD_ORIGIN_ON_PAGE_MM = (45.0, 60.0)

# ---------------- 촬영 ----------------
#: 컬러 영상 토픽 (hsv_check.py, hand_eye_capture.py와 같음. 실물 드라이버에서 확인, 매뉴얼 3.0)
COLOR_TOPIC = "/camera/camera/color/image_raw"
#: camera_info 토픽
INFO_TOPIC = "/camera/camera/color/camera_info"
#: Space 한 번에 저장할 연속 사진 수 (default: 20)
BURST_FRAMES = 20

# ---------------- 보고 ----------------    (제안, 11/24)
#: 표에 보일 지렛대(마커 → 구멍 거리) mm. 94 = 2-A 가운데 마커에서 가장 먼 구멍, 200 = 상자 끝 마커에서 먼 구멍
LEVERS_MM = (94.0, 200.0)
#: 판정에 쓰는 지렛대 mm (default: 94, 2-A)
JUDGE_LEVER_MM = 94.0
#: 판정에 쓰는 평균 장수 (D08 n_frames 기본 3장)
JUDGE_AVG = 3
#: 2차원 정규분포에서 95%가 들어가는 반지름 / 축 하나의 σ  (√(−2 ln 0.05) ≈ 2.45)
K95 = 2.45
#: 판정 기준 mm, °
GOOD_MM, OK_MM = 0.5, 1.0
YAW_BIAS_MAX_DEG = 0.3
DIST_BIAS_MAX_MM = 0.5
#: 카드 평면이 카메라 정면에서 이 각도보다 기울면 경고 (BOX_VIEW는 수직으로 내려다봄, D08 3절)
TILT_WARN_DEG = 10.0


# ============================================================
# sheet: 비교 카드 만들기
# ============================================================
def make_sheet(output, dpi=ap.DEFAULT_DPI):
    """A4에 비교 카드 하나를 그리고 저장한 뒤, 세 마커가 읽히는지 확인한다.

    [반환] 확인 통과 True
    [주의] 카드 둘레의 회색 모서리 표시를 이어 자른다. 마커 하나씩 자르지 않는다 (한 평면이어야 비교가 된다).
    """
    W, H = ap.mm_to_px(ap.A4_WIDTH_MM, dpi), ap.mm_to_px(ap.A4_HEIGHT_MM, dpi)
    page = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(page)
    ox, oy = CARD_ORIGIN_ON_PAGE_MM

    # 카드 좌표(y 위) → 용지 화소(y 아래). lambda: 이름 없는 짧은 함수 (x, y를 받아 화소 두 개를 돌려줌)
    to_px = lambda x, y: (ap.mm_to_px(ox + x, dpi), ap.mm_to_px(oy - y, dpi))   # noqa: E731

    for mid, size, cx, cy in CARD:
        m_px = ap.mm_to_px(size, dpi)
        x, y = to_px(cx - size / 2, cy + size / 2)        # 마커 왼쪽 위 모서리
        page.paste(ap.generate_aruco_marker(DICT_NAME, mid, m_px), (x, y))
        # 글자는 카드 아래 가장자리 가까이(카드 끝에서 3.5 mm 위) 둔다. 30 mm 마커의 흰 여백(5 mm) 밖이다
        draw.text((x, to_px(0, CARD_RECT_MM[1] + 3.5)[1]), f"ID {mid}  {size:g} mm",
                  fill="black", font=ap.load_font(ap.mm_to_px(2.5, dpi)))

    x0, y0 = to_px(CARD_RECT_MM[0], CARD_RECT_MM[3])
    x1, y1 = to_px(CARD_RECT_MM[2], CARD_RECT_MM[1])
    ap.draw_cut_ticks(draw, x0, y0, x1, y1, ap.mm_to_px(4, dpi), max(1, ap.mm_to_px(0.2, dpi)))
    font = ap.load_font(ap.mm_to_px(3, dpi))
    draw.text((x0, y0 - ap.mm_to_px(8, dpi)), "MakingRobot marker compare card (DICT_4X4_50). "
              "Cut along the corner marks, keep flat.", fill="black", font=font)
    ap.draw_scale_bar(draw, W, H, ap.mm_to_px(ap.DEFAULT_MARGIN_MM, dpi), dpi, font,
                      "compare card  ID 30/20/15 = 30/20/15 mm")

    os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
    if output.lower().endswith(".pdf"):
        page.save(output, "PDF", resolution=dpi)
    else:
        page.save(output, dpi=(dpi, dpi))
    print(f"[Compare] 저장됨: {output}  (100%로 인쇄, 눈금자 100 ± 0.5 mm 확인)")
    return ap.check_page(page, DICT_NAME, dpi, {mid: size for mid, size, _, _ in CARD})


# ============================================================
# grab: D435에서 연속 사진 저장 (ROS 2)
# ============================================================
def image_to_bgr(msg):
    """sensor_msgs/Image → BGR. hsv_check.py에도 같은 함수가 있다(이 파일만 따로 써도 되게 둠)."""
    enc = msg.encoding.lower()
    buf = np.frombuffer(bytes(msg.data), dtype=np.uint8)
    if enc in ("rgb8", "bgr8"):
        img = buf.reshape(msg.height, msg.step)[:, :msg.width * 3].reshape(msg.height, msg.width, 3)
        return cv2.cvtColor(img, cv2.COLOR_RGB2BGR) if enc == "rgb8" else img.copy()
    if enc in ("yuv422_yuy2", "yuyv", "yuv422"):
        img = buf.reshape(msg.height, msg.step)[:, :msg.width * 2].reshape(msg.height, msg.width, 2)
        return cv2.cvtColor(img, cv2.COLOR_YUV2BGR_YUY2)
    return None


def draw_live(img, label, n_frames, saved):
    """grab 화면: 찾은 카드 마커에 테두리와 'ID, 칸 화소'를 그린다. 칸이 6화소보다 작으면 빨간 글씨."""
    view = img.copy()
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    corners, ids = ap.detect_markers(gray, DICT_NAME)
    if ids is not None:
        cv2.aruco.drawDetectedMarkers(view, corners, ids)
        cells = ap.cells_per_side(DICT_NAME)
        for c, i in zip(corners, ids.ravel()):
            cell = ap.side_px(c) / cells
            p = c.reshape(4, 2).max(axis=0).astype(int)
            cv2.putText(view, "cell %.1fpx" % cell, (int(p[0]) + 4, int(p[1])), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                        (0, 0, 255) if cell < 6 else (0, 160, 0), 1, cv2.LINE_AA)
    text = "%s  [Space] save %d frames  [Q] quit%s" % (label, n_frames, "  (saved)" if saved else "")
    for col, th in (((0, 0, 0), 4), ((255, 255, 255), 1)):          # 검은 테두리 위에 흰 글씨 (어디서나 읽히게)
        cv2.putText(view, text, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, col, th, cv2.LINE_AA)
    return view


def grab(out, label, n_frames, topic, info_topic):
    """영상을 보여 주다가 Space를 누르면 새로 오는 사진 n_frames장과 camera_info를 저장하고 끝낸다.

    [!] 같은 사진을 두 번 저장하지 않도록, 콜백에서 받은 순번(seq)이 바뀐 사진만 저장한다.
    [주의] 저장하는 동안(20장이면 약 1.5초, 15 fps) 로봇과 카드를 건드리지 않는다.
    """
    try:
        import rclpy
        from rclpy.node import Node
        from rclpy.qos import qos_profile_sensor_data, QoSProfile, ReliabilityPolicy
        from sensor_msgs.msg import Image as ImageMsg, CameraInfo
    except ImportError:
        sys.exit("[Compare] rclpy가 없습니다. source /opt/ros/humble/setup.bash 후 다시 실행하세요.")

    folder = os.path.join(out, label)
    if glob.glob(os.path.join(folder, "frame_*.png")):
        sys.exit(f"[Compare] {folder}에 이미 사진이 있습니다. 다른 --label을 쓰거나 폴더를 옮기세요.")
    os.makedirs(folder, exist_ok=True)

    # 콜백(ROS 스레드)과 화면 루프(이 스레드)가 같이 쓰는 값. lock으로 한쪽씩만 만진다
    latest = {"img": None, "seq": 0, "info": None}
    lock = threading.Lock()

    rclpy.init()
    node = Node("marker_compare_grab")

    def on_img(msg):
        bgr = image_to_bgr(msg)
        if bgr is not None:
            with lock:                                     # with: 블록이 끝나면 lock을 자동으로 푼다
                latest["img"] = bgr
                latest["seq"] += 1

    def on_info(msg):
        with lock:
            latest["info"] = {"K": [float(v) for v in msg.k], "D": [float(v) for v in msg.d],
                              "width": int(msg.width), "height": int(msg.height),
                              "distortion_model": msg.distortion_model, "frame_id": msg.header.frame_id}

    # [!] 영상은 RELIABLE로 받는다 (11/26). D435 드라이버가 영상을 RELIABLE로 보내는데, best effort(sensor_data)로
    #     받으면 VirtualBox VM에서 한 장 약 2.7 MB인 영상이 조각 하나만 빠져도 버려져 한 장도 안 들어왔다.
    #     드라이버 QoS를 SENSOR_DATA(best effort)로 바꿔 켰다면 여기도 qos_profile_sensor_data로 되돌린다.
    node.create_subscription(ImageMsg, topic, on_img, QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
    node.create_subscription(CameraInfo, info_topic, on_info, qos_profile_sensor_data)
    # daemon=True: 프로그램이 끝나면 이 스레드도 같이 끝난다
    threading.Thread(target=rclpy.spin, args=(node,), daemon=True).start()
    print(f"[Compare] {topic}, {info_topic}를 기다립니다. Space: {n_frames}장 저장, q: 끝")

    saved = 0
    try:
        while rclpy.ok():
            with lock:
                img = None if latest["img"] is None else latest["img"].copy()
                have_info = latest["info"] is not None
            if img is None or not have_info:
                time.sleep(0.1)
                continue
            cv2.imshow("marker_compare grab", draw_live(img, label, n_frames, False))
            key = cv2.waitKey(30) & 0xFF
            if key in (ord("q"), 27):
                break
            if key != 32:                                  # 32 = Space
                continue
            # 1) 새 사진 n_frames장 모으기
            last_seq = -1
            while saved < n_frames and rclpy.ok():
                with lock:
                    seq, img = latest["seq"], latest["img"].copy()
                if seq == last_seq:
                    time.sleep(0.005)
                    continue
                last_seq = seq
                cv2.imwrite(os.path.join(folder, "frame_%03d.png" % saved), img)
                saved += 1
            # 2) camera_info와 기록 저장
            with lock:
                info = dict(latest["info"])
            with open(os.path.join(folder, "camera_info.json"), "w") as f:
                json.dump(info, f, indent=2)
            with open(os.path.join(folder, "meta.json"), "w") as f:
                json.dump({"label": label, "frames": saved, "topic": topic,
                           "saved_at": dt.datetime.now().isoformat(timespec="seconds")}, f, indent=2)
            print(f"[Compare] {folder}에 {saved}장 저장. 다음 높이로 옮긴 뒤 --label을 바꿔 다시 실행합니다.")
            break
    finally:                                               # 오류가 나도 창과 노드를 닫는다
        cv2.destroyAllWindows()
        node.destroy_node()
        rclpy.shutdown()


# ============================================================
# report: 크기별 흔들림과 오차 어림
# ============================================================
def parse_sizes(text):
    """'30=29.92,15=14.96' → {30: 29.92, 15: 14.96}. 빠진 ID는 CARD의 이름 크기를 쓴다."""
    sizes = {mid: size for mid, size, _, _ in CARD}       # 사전 만들기 한 줄 문법 (dict comprehension)
    for part in (text or "").split(","):
        if part.strip():
            k, v = part.split("=")
            sizes[int(k)] = float(v)
    return sizes


def marker_pose(corner, size_mm, K, D):
    """모서리 4점 → 마커 자세 (R 3x3, t mm). D08 6절과 같은 solvePnP(IPPE_SQUARE).

    [!] IPPE_SQUARE는 물체 점 순서가 정해져 있다: 왼쪽 위, 오른쪽 위, 오른쪽 아래, 왼쪽 아래 (y 위).
        ArUco 모서리 순서와 같다.
    """
    h = size_mm / 2.0
    obj = np.array([[-h, h, 0], [h, h, 0], [h, -h, 0], [-h, -h, 0]], dtype=np.float64)
    ok, rvec, tvec = cv2.solvePnP(obj, corner.reshape(4, 2).astype(np.float64), K, D,
                                  flags=cv2.SOLVEPNP_IPPE_SQUARE)
    R, _ = cv2.Rodrigues(rvec)
    return R, tvec.ravel()


def load_set(folder):
    """한 높이 폴더의 camera_info와 사진 목록. [반환] (K, D, 사진 경로 목록) 또는 None (폴더가 아님)."""
    info_path = os.path.join(folder, "camera_info.json")
    frames = sorted(glob.glob(os.path.join(folder, "frame_*.png")))
    if not (os.path.exists(info_path) and frames):
        return None
    with open(info_path) as f:
        info = json.load(f)
    K = np.array(info["K"], dtype=np.float64).reshape(3, 3)
    D = np.array(info.get("D") or [0.0] * 5, dtype=np.float64)
    return K, D, frames


def analyse_set(folder, sizes, refine, method="plane"):
    """한 높이 폴더를 분석한다.

    [순서]
      1) 사진마다 마커를 찾고 마커마다 모서리 4점과 solvePnP 자세를 얻는다.
      2) 기준 마커(30 mm)의 평균 자세로 카드 평면(법선 n, 거리 d)과 평면 위 축(e1, e2)을 정한다.
      3) 마커마다 평면 위 위치 (x, y)와 방향 θ를 구한다.
         method='plane': 모서리 4점의 빛살을 평면과 만나게 해 평면 위 사각형을 얻고, 그 중심과 변 방향을 쓴다.
         method='pnp':   마커 자신의 solvePnP x축을 평면에 내려 방향을 얻는다 (D08 6절 문장 그대로).
      4) 마커마다 σx, σy, σθ, 칸 화소, 30 mm와의 방향 차이·거리 차이를 낸다.
    [반환] dict: n_frames, height_mm, tilt_deg, markers{ID: 통계}, rows(사진별 값, CSV용). 기준 마커가 없으면 None
    [!] 합성 사진 시험(11/24)에서 작은 마커는 'pnp' 방향이 사진마다 약 0.4° 튀었다. IPPE가 내는 두 해(기울기가
        반대인 두 자세)가 작은 마커에서 비슷해 번갈아 골리기 때문이다. 'plane'은 평면을 큰 마커(실물에서는 깊이)에서
        얻으므로 이 영향이 없다. 그래서 기본은 'plane'이다.
    """
    loaded = load_set(folder)
    if loaded is None:
        return None
    K, D, frames = loaded
    cells = ap.cells_per_side(DICT_NAME)

    # 1) 검출과 자세
    obs = {mid: {} for mid in sizes}                       # obs[ID][사진 번호] = (R, t, 한 변 화소, 모서리 4x2)
    for k, path in enumerate(frames):
        gray = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
        corners, ids = ap.detect_markers(gray, DICT_NAME, refine)
        if ids is None:
            continue
        for c, i in zip(corners, ids.ravel()):
            if int(i) in sizes:
                R, t = marker_pose(c, sizes[int(i)], K, D)
                obs[int(i)][k] = (R, t, ap.side_px(c), c.reshape(4, 2))
    if not obs.get(REF_ID):
        return None

    # 2) 카드 평면: 기준 마커 z축(카메라 쪽을 향함)의 평균이 법선, 위치 중앙값이 평면 위 한 점
    ref = list(obs[REF_ID].values())
    n = np.mean([o[0][:, 2] for o in ref], axis=0)
    n /= np.linalg.norm(n)
    p0 = np.median([o[1] for o in ref], axis=0)
    d = float(n @ p0)                                      # 평면: n·X = d  (@는 행렬·벡터 곱)
    e1 = np.mean([o[0][:, 0] for o in ref], axis=0)
    e1 -= (e1 @ n) * n                                     # 평면에 내린 x축
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(n, e1)                                   # 평면 위 y축 (z × x = y)
    tilt = math.degrees(math.acos(min(1.0, abs(n[2]))))   # 카메라 광축과 카드 법선 사이 각

    def on_plane(rays):
        """빛살 방향(N x 3)들이 평면과 만나는 점의 평면 좌표 (N x 2)."""
        X = rays * (d / (rays @ n))[:, None]               # [:, None]: (N,) 배열을 (N, 1)로 세워 줄마다 곱한다
        return np.column_stack([X @ e1, X @ e2])

    # 3) 평면 위 위치와 방향
    rows, per = [], {}
    for mid, by_frame in obs.items():
        pos, yaw, side = {}, {}, []
        for k, (R, t, s, c4) in by_frame.items():
            if method == "plane":
                # 왜곡을 푼 정규 좌표 (x, y) → 빛살 (x, y, 1)
                u = cv2.undistortPoints(c4.reshape(-1, 1, 2).astype(np.float64), K, D).reshape(-1, 2)
                q = on_plane(np.column_stack([u, np.ones(4)]))     # 평면 위 모서리 4점: 왼쪽 위부터 시계 방향
                pos[k] = q.mean(axis=0)
                vx = (q[1] - q[0]) + (q[2] - q[3])         # 마커 +x 방향 (위·아래 변)
                vy = (q[0] - q[3]) + (q[1] - q[2])         # 마커 +y 방향 (왼·오른 변)
                # 두 방향을 복소수로 더해 평균 각을 낸다 (vy는 90° 돌려 vx와 맞춤)
                yaw[k] = float(np.angle(complex(*vx) / abs(complex(*vx)) + complex(vy[1], -vy[0]) / abs(complex(*vy))))
            else:
                r = t / np.linalg.norm(t)                  # 마커 중심 쪽 빛살 방향
                pos[k] = on_plane(r[None, :])[0]
                xp = R[:, 0] - (R[:, 0] @ n) * n
                yaw[k] = math.atan2(xp @ e2, xp @ e1)
            side.append(s)
            rows.append((k, mid, pos[k][0], pos[k][1], math.degrees(yaw[k]), s))
        per[mid] = {"pos": pos, "yaw": yaw, "side": side}

    # 4) 통계
    card = {mid: (cx, cy) for mid, _, cx, cy in CARD}
    out = {}
    for mid, v in per.items():
        n_ok = len(v["pos"])
        st = {"detected": n_ok, "frames": len(frames), "size_mm": sizes[mid],
              "cell_px": (float(np.mean(v["side"])) / cells) if n_ok else 0.0}
        if n_ok >= 3:
            P = np.array(list(v["pos"].values()))
            Y = np.unwrap(np.array(list(v["yaw"].values())))   # unwrap: ±180° 넘어가는 곳의 점프를 없앤다
            st["sx"], st["sy"] = float(np.std(P[:, 0], ddof=1)), float(np.std(P[:, 1], ddof=1))
            st["syaw"] = float(np.std(Y, ddof=1))              # rad
        if mid != REF_ID and n_ok and per[REF_ID]["pos"]:
            both = [k for k in v["pos"] if k in per[REF_ID]["pos"]]
            if both:
                dyaw = [math.degrees(math.remainder(v["yaw"][k] - per[REF_ID]["yaw"][k], 2 * math.pi)) for k in both]
                dist = [np.linalg.norm(v["pos"][k] - per[REF_ID]["pos"][k]) for k in both]
                printed = math.hypot(card[mid][0] - card[REF_ID][0], card[mid][1] - card[REF_ID][1])
                st["dyaw_mean"], st["dyaw_std"] = float(np.mean(dyaw)), float(np.std(dyaw))
                st["dist_err"] = float(np.mean(dist) - printed)
        out[mid] = st
    return {"n_frames": len(frames), "height_mm": abs(d), "tilt_deg": tilt, "markers": out, "rows": rows}


def e95(st, lever_mm, avg=1):
    """지렛대 lever_mm 떨어진 구멍의 위치 오차 95% 어림 (mm). avg장 평균이면 σ/√avg."""
    if "syaw" not in st:
        return float("nan")
    var = st["sx"] ** 2 + st["sy"] ** 2 + (lever_mm * st["syaw"]) ** 2
    return K95 * math.sqrt(var / 2.0) / math.sqrt(avg)


def judge(st, lever_mm=JUDGE_LEVER_MM, avg=JUDGE_AVG):
    """[판정] 기준으로 '좋음', '쓸 수 있음', '부족' 중 하나를 고른다 (머리말 [판정])."""
    if st["detected"] < st["frames"] or "syaw" not in st:
        return "부족"
    bias_ok = abs(st.get("dyaw_mean", 0.0)) <= YAW_BIAS_MAX_DEG and abs(st.get("dist_err", 0.0)) <= DIST_BIAS_MAX_MM
    e = e95(st, lever_mm, avg)
    if e <= GOOD_MM and bias_ok:
        return "좋음"
    if e <= OK_MM and bias_ok:
        return "쓸 수 있음"
    return "부족"


def report(root, sizes, levers=LEVERS_MM, refines=("subpix",), method="plane", quiet=False):
    """root 아래 높이 폴더(또는 root 자체)를 모두 분석해 표를 찍고 파일로 남긴다.

    [반환] {(폴더 이름, refine): analyse_set 결과}. 분석할 폴더가 없으면 빈 dict
    [주의] refine은 모서리 다듬기 방법이다. 'subpix'(기본)는 화소보다 잘게 다듬고, 'none'은 OpenCV 기본값이다.
           'none'은 모서리가 정수 화소에 붙어서, 합성 시험(11/24)에서 작은 마커 방향이 0.7° 넘게 치우쳤다.
           marker.py(D08 2.2)를 만들 때 이 결과로 정한다. method는 analyse_set() 설명을 본다.
    """
    sets = [root] if load_set(root) else sorted(p for p in glob.glob(os.path.join(root, "*")) if load_set(p))
    lines, results, csv = [], {}, ["set,refine,frame,id,x_mm,y_mm,yaw_deg,side_px"]

    def log(s=""):                                         # 화면과 보고서 파일에 같이 적는다
        lines.append(s)
        if not quiet:
            print(s)

    log(f"[Compare] {dt.datetime.now():%Y-%m-%d %H:%M}  폴더 {root}  크기(mm) {sizes}")
    log(f"[Compare] 판정 기준: L={JUDGE_LEVER_MM:g} mm, {JUDGE_AVG}장 평균 95% 오차 ≤ {GOOD_MM} 좋음 / ≤ {OK_MM} 쓸 수 있음,"
        f" 방향 차이 ≤ {YAW_BIAS_MAX_DEG}°, 거리 차이 ≤ {DIST_BIAS_MAX_MM} mm, 모든 사진 검출 (제안)")
    for folder in sets:
        name = os.path.basename(os.path.normpath(folder))
        for refine in refines:
            res = analyse_set(folder, sizes, refine, method)
            if res is None:
                log(f"\n[{name}] 기준 마커 ID {REF_ID}를 한 장도 못 찾았습니다. 카드가 화면 안에 있는지 보세요.")
                continue
            results[(name, refine)] = res
            log(f"\n[{name}] refine={refine}, method={method}  사진 {res['n_frames']}장, 카드까지 {res['height_mm']:.0f} mm, "
                f"기울기 {res['tilt_deg']:.1f}°" + ("  [경고] 기울기가 큽니다" if res["tilt_deg"] > TILT_WARN_DEG else ""))
            head = "  ID  크기   검출   칸px  σx·σy mm    σθ °  " + "  ".join(
                f"L{L:g} 1장/{JUDGE_AVG}장" for L in levers) + "  방향차 °   거리차 mm  판정"
            log(head)
            for mid in sorted(res["markers"], reverse=True):
                st = res["markers"][mid]
                if "syaw" not in st:
                    log(f"  {mid:>2}  {st['size_mm']:4.1f}  {st['detected']:2d}/{st['frames']:<2d}  검출이 3장 미만이라 계산 안 함  부족")
                    continue
                errs = "  ".join(f"{e95(st, L):5.2f}/{e95(st, L, JUDGE_AVG):4.2f}" for L in levers)
                bias = (f"{st['dyaw_mean']:+5.2f}±{st['dyaw_std']:.2f}  {st['dist_err']:+6.2f}"
                        if "dyaw_mean" in st else "   (기준)          ")
                log(f"  {mid:>2}  {st['size_mm']:4.1f}  {st['detected']:2d}/{st['frames']:<2d}  {st['cell_px']:4.1f}  "
                    f"{st['sx']:.3f}·{st['sy']:.3f}  {math.degrees(st['syaw']):5.3f}  {errs}  {bias}  {judge(st)}")
            for (k, mid, x, y, yaw, s) in res["rows"]:
                csv.append(f"{name},{refine},{k},{mid},{x:.4f},{y:.4f},{yaw:.4f},{s:.3f}")

    # 정리: 크기마다 가장 나쁜 판정 (모든 높이, refine마다)
    order = {"좋음": 0, "쓸 수 있음": 1, "부족": 2}
    log("\n[정리] 크기별로 모든 높이 중 가장 나쁜 판정")
    for refine in refines:
        worst = {}
        for (name, rf), res in results.items():
            if rf != refine:
                continue
            for mid, st in res["markers"].items():
                j = judge(st)
                if order[j] >= order.get(worst.get(mid, ("좋음", ""))[0], 0):
                    worst[mid] = (j, name)
        if worst:
            log(f"  refine={refine}: " + ",  ".join(f"{sizes[m]:g} mm {worst[m][0]} ({worst[m][1]})"
                                                    for m in sorted(worst, reverse=True)))
    log("  [!] 같은 자세의 흔들림만 본 값입니다. 인쇄 크기와 Hand-Eye 치우침은 따로 잽니다 (1.2, 2절).")

    if sets:
        with open(os.path.join(root, "marker_compare_report.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        with open(os.path.join(root, "marker_compare_frames.csv"), "w", encoding="utf-8") as f:
            f.write("\n".join(csv) + "\n")
        if not quiet:
            print(f"\n[Compare] 저장: {os.path.join(root, 'marker_compare_report.txt')}, marker_compare_frames.csv")
    else:
        print(f"[Compare] {root}에 camera_info.json과 frame_*.png가 있는 폴더가 없습니다.")
    return results


# ============================================================
# selftest: 답을 아는 합성 사진으로 report 점검
# ============================================================
def render_card_frames(folder, Z, n, yaw_deg, tilt_deg, noise, rng, K, size=(1280, 720)):
    """카메라가 카드를 Z mm 위에서 내려다본 합성 사진 n장을 만든다 (사진마다 잡음만 다름).

    [!] 계단 현상을 줄이려고 4배 크기로 그린 뒤 INTER_AREA로 줄인다. 카드 그림은 mm당 16화소.
    """
    ppm = 16.0
    x0, y0, x1, y1 = CARD_RECT_MM
    card = Image.new("L", (int((x1 - x0) * ppm), int((y1 - y0) * ppm)), 255)
    for mid, s, cx, cy in CARD:
        mk = ap.generate_aruco_marker(DICT_NAME, mid, int(round(s * ppm))).convert("L")
        card.paste(mk, (int(round((cx - s / 2 - x0) * ppm)), int(round((y1 - (cy + s / 2)) * ppm))))
    card = np.array(card)

    # 카드 좌표(mm, y 위, z는 카메라 쪽) → 카메라: 카메라 z는 장면 쪽이라 y와 z를 뒤집고, 방향·기울기를 준다
    a, b = math.radians(yaw_deg), math.radians(tilt_deg)
    Rz = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
    Rx = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]])
    R = Rx @ np.diag([1.0, -1.0, -1.0]) @ Rz
    t = np.array([-20.0, 10.0, Z])                          # 카드 원점이 화면 가운데서 조금 비켜 있게
    A = np.array([[1 / ppm, 0, x0], [0, -1 / ppm, y1], [0, 0, 1]])   # 카드 그림 화소 → 카드 mm
    S = np.array([[4, 0, 1.5], [0, 4, 1.5], [0, 0, 1]])              # 4배 크기 화면 (화소 중심 맞춤)
    Hm = S @ K @ np.column_stack([R[:, 0], R[:, 1], t]) @ A
    big = cv2.warpPerspective(card, Hm, (size[0] * 4, size[1] * 4), flags=cv2.INTER_LINEAR, borderValue=90)
    base = cv2.resize(big, size, interpolation=cv2.INTER_AREA).astype(np.float32)
    base = cv2.GaussianBlur(base, (0, 0), 0.7)
    os.makedirs(folder, exist_ok=True)
    for k in range(n):
        img = np.clip(base + rng.normal(0, noise, base.shape), 0, 255).astype(np.uint8)
        cv2.imwrite(os.path.join(folder, "frame_%03d.png" % k), cv2.cvtColor(img, cv2.COLOR_GRAY2BGR))
    with open(os.path.join(folder, "camera_info.json"), "w") as f:
        json.dump({"K": K.ravel().tolist(), "D": [0.0] * 5, "width": size[0], "height": size[1],
                   "distortion_model": "plumb_bob", "frame_id": "selftest"}, f)


def selftest(keep=None):
    """0.30/0.35/0.40 m에서 20장씩 합성해 report를 돌리고 답과 비교한다.

    [확인] 모든 사진에서 세 마커 검출 / 30 mm와 거리 차이 ≤ 0.5 mm / 방향 차이 평균 ≤ 0.3° /
           15 mm의 방향 흔들림이 30 mm보다 큼 (작은 마커가 더 흔들려야 정상)
    [반환] 통과 0, 실패 1
    """
    root = keep or tempfile.mkdtemp(prefix="marker_compare_selftest_")
    rng = np.random.default_rng(7)
    K = np.array([[910.0, 0, 640.0], [0, 910.0, 360.0], [0, 0, 1]])   # D435 컬러 1280x720 어림
    for Z in (300, 350, 400):
        render_card_frames(os.path.join(root, f"h{Z}"), Z, 20, yaw_deg=20.0, tilt_deg=3.0, noise=3.0, rng=rng, K=K)
    res = report(root, parse_sizes(""), quiet=True)                   # 기본: subpix, plane
    ok, notes = len(res) == 3, []
    for (name, refine), r in res.items():
        m = r["markers"]
        for mid in (20, 15):
            st = m[mid]
            if st["detected"] < st["frames"]:
                ok = False
                notes.append(f"{name} {refine} ID {mid} 검출 {st['detected']}/{st['frames']}")
            if abs(st.get("dist_err", 9)) > DIST_BIAS_MAX_MM or abs(st.get("dyaw_mean", 9)) > YAW_BIAS_MAX_DEG:
                ok = False
                notes.append(f"{name} {refine} ID {mid} 거리차 {st.get('dist_err')}, 방향차 {st.get('dyaw_mean')}")
        if not m[15]["syaw"] > m[30]["syaw"]:
            ok = False
            notes.append(f"{name} {refine} 15 mm가 30 mm보다 덜 흔들림")
    for (name, refine), r in sorted(res.items()):
        m = r["markers"]
        print(f"[selftest] {name} {refine:6s} 높이 {r['height_mm']:.0f} mm  "
              + "  ".join(f"{mid}mm σθ {math.degrees(m[mid]['syaw']):.3f}° 95%(L94,3장) {e95(m[mid], 94, 3):.2f} mm"
                          for mid in (30, 20, 15)))
    # 참고: 다른 설정은 판정하지 않고 방향 차이만 보여 준다 (marker.py 설정을 고를 때 참고)
    for refine, method in (("none", "plane"), ("subpix", "pnp")):
        r = report(root, parse_sizes(""), refines=(refine,), method=method, quiet=True)
        worst = max(abs(v["markers"][m].get("dyaw_mean", 0)) for v in r.values() for m in (20, 15))
        jump = max(math.degrees(v["markers"][m].get("syaw", 0)) for v in r.values() for m in (20, 15))
        print(f"[selftest] 참고 refine={refine}, method={method}: 20·15 mm 방향 차이 최대 {worst:.2f}°, σθ 최대 {jump:.3f}°")
    for s in notes:
        print("[selftest] 문제: " + s)
    print(f"[selftest] {'통과' if ok else '실패'}  (폴더: {root})")
    return 0 if ok else 1


# ============================================================
# 명령줄
# ============================================================
def main(argv=None):
    ap_ = argparse.ArgumentParser(description="상자 마커 크기 비교 시험 30/20/15 mm (11/24 2-A 검토)")
    sub = ap_.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sheet", help="비교 카드 PDF 만들기")
    s.add_argument("--output", default="markers/compare_card.pdf")
    g = sub.add_parser("grab", help="D435에서 연속 사진 저장 (ROS 2)")
    g.add_argument("--out", default=os.path.join("cmp", dt.date.today().isoformat()), help="높이 폴더들의 상위 폴더")
    g.add_argument("--label", required=True, help="높이 이름, 예: h300, h350, h400, h350_r30")
    g.add_argument("--frames", type=int, default=BURST_FRAMES, help=f"Space 한 번에 저장할 장수 (default: {BURST_FRAMES})")
    g.add_argument("--topic", default=COLOR_TOPIC)
    g.add_argument("--info-topic", default=INFO_TOPIC)
    r = sub.add_parser("report", help="크기별 흔들림과 오차 어림")
    r.add_argument("root", help="grab의 --out 폴더 (또는 높이 폴더 하나)")
    r.add_argument("--sizes", default="", help="캘리퍼스로 잰 크기, 예: 30=29.92,20=19.95,15=14.96 (default: 이름 크기)")
    r.add_argument("--levers", default=",".join(f"{L:g}" for L in LEVERS_MM), help="표에 보일 지렛대 mm")
    r.add_argument("--refine", choices=["subpix", "none", "contour", "all"], default="subpix",
                   help="모서리 다듬기 (default: subpix). all이면 셋 다")
    r.add_argument("--method", choices=["plane", "pnp"], default="plane", help="위치·방향 구하는 법 (default: plane)")
    t = sub.add_parser("selftest", help="합성 사진으로 report 점검")
    t.add_argument("--keep", default=None, help="합성 사진을 남길 폴더")
    a = ap_.parse_args(argv)

    if a.cmd == "sheet":
        return 0 if make_sheet(a.output) else 1
    if a.cmd == "grab":
        grab(a.out, a.label, a.frames, a.topic, a.info_topic)
        return 0
    if a.cmd == "report":
        refines = ("subpix", "none", "contour") if a.refine == "all" else (a.refine,)
        levers = tuple(float(x) for x in a.levers.split(","))
        return 0 if report(a.root, parse_sizes(a.sizes), levers, refines, a.method) else 2
    return selftest(a.keep)


if __name__ == "__main__":      # 직접 실행할 때만 main()을 부른다
    sys.exit(main())
