#!/usr/bin/env python3
"""
==============================================================================
frame_capture.py  -  실물 프레임 저장 (컬러, 깊이, camera_info, TF 를 한 묶음으로)
==============================================================================
로봇이 관찰 자세에 멈춰 있을 때 D435 의 컬러·깊이·camera_info 와 그 순간의 TF 를
한 묶음으로 저장한다 (D08 9.1). 저장한 묶음은 두 곳에 쓴다.
  - pytest 시험 자료: kitting_vision 의 판정(color_segmentation, block_analyzer, stock,
    inspector)을 실물 영상으로 다시 돌린다. load_capture() 와 to_frame_bundle() 이 읽는다.
  - YOLO 학습 자료: <이름>_color.png 를 그대로 라벨링 도구에 넣는다 (D08 4.5).

[하위 명령]
  grab      ROS 2 로 영상을 받아 Space(화면 없으면 Enter)를 누를 때마다 한 묶음을 저장한다
  check     저장한 폴더를 ROS 없이 검사하고, 이름표별 묶음 수와 깊이 유효 비율을 보여 준다
  selftest  합성 묶음을 저장했다가 다시 읽어 같은지 확인한다 (ROS·카메라 없이)

[순서] grab
  1) RealSense 드라이버와 로봇 상태(robot_state_publisher)를 켠다. Hand-Eye 값이 있으면
     kitting_vision 도 켠다 (flange → camera_link 정적 TF 를 그 노드가 낸다).
  2) --label 로 그 자세 이름(예: SLOT_VIEW_S1, BOX_VIEW)을 주고 이 스크립트를 켠다.
  3) 로봇이 관찰 자세에 멈추면 Space 를 누른다. 누른 시각 + settle_time_s 뒤에 찍힌
     컬러·깊이 쌍 n_frames 개를 모아, 컬러는 마지막 장, 깊이는 픽셀별 중앙값으로 저장한다
     (kitting_vision frame_source.py 의 grab() 과 같은 규칙).
  4) 블록 배치나 조명을 바꿔 가며 되풀이하고, Q 로 끝낸다.

[저장] <폴더>/
  <이름>_color.png   컬러, BGR 8비트 (화면 글자 없는 원본)
  <이름>_depth.png   깊이, 16비트 부호 없는 정수, 원래 깊이 단위(vision.yaml camera.depth_unit_mm).
                     0 = 빈 픽셀(측정 실패)
  frames.yaml        묶음마다 시각, 이름표, camera_info, 깊이 단위와 치우침, TF, 관절값, 메모
  deleted/           U 로 지운 묶음. 지우지 않고 이 폴더로 옮겨 둔다
  <이름> = <이름표>_<번호 3자리>. 이름표가 없으면 frame_000, frame_001, ...

[사용]
  source /opt/ros/humble/setup.bash   (그리고 작업 공간 install/setup.bash)
  python3 frame_capture.py grab --out frames/2026-11-29 --label SLOT_VIEW_S1 \
      --vision-yaml ~/makingrobot_main_project_03/src/kitting_bringup/config/vision.yaml
  python3 frame_capture.py grab --no-gui ...    # 화면 없이: 메모를 적고 Enter, u 지우기, q 끝
  python3 frame_capture.py check frames/2026-11-29
  python3 frame_capture.py selftest

[설정] 토픽 이름, base_frame, n_frames, settle_time_s, frame_timeout_s, sync_slop_s,
       깊이 단위와 치우침은 --vision-yaml 파일에서 읽는다. 파일을 주지 않으면 vision.yaml 의
       11-28 값과 같은 기본값을 쓴다 (DEFAULT_SETTINGS). 읽은 값은 frames.yaml 머리에 남는다.

[주의]
  - 이 스크립트는 로봇을 움직이지 않는다. 로봇이 멈춘 뒤에 누른다.
    settle_time_s 는 멈춘 뒤의 여유일 뿐, 움직이는 중인지는 보지 않는다.
  - Hand-Eye 정적 TF 가 없으면(실측 전) base_link ← 광학 좌표계 TF 는 비어(null) 있다.
    대신 base_link ← 손목 끝(--wrist-frame)과 camera_link ← 광학 좌표계를 따로 남기므로,
    Hand-Eye 를 구한 뒤 이어 붙여 쓸 수 있다.
  - 깊이 치우침(depth_offset_mm)은 빼지 않고 원래 값으로 저장하고, 그 값을 frames.yaml 에 적는다.
    load_capture() 가 읽을 때 뺀다 (frame_source.py 와 같은 결과).
  - 깊이 중앙값은 정수 단위로 반올림해 저장한다. 유효한 장이 짝수이면 두 값의 평균이 되므로
    frame_source.py 의 값과 최대 0.5 단위(0.5 mm) 다를 수 있다.
[!] 영상은 RELIABLE 로 받는다. best effort 로 받으면 VM 에서 영상이 한 장도 안 온다
    (frame_source.py, vision.yaml camera 주석 11-26).
[!] OpenCV putText 는 한글을 못 그린다. 화면 글자는 영어로 쓰고, 같은 내용을 터미널에 한글로 찍는다.

[설계서와의 차이]
  - D08 9.1 은 저장 방법을 정하지 않았다. 노드와 따로 도는 도구로 만들어 kitting_vision 과
    vision.yaml 을 바꾸지 않았다 (제안).
  - 깊이를 실수 배열(.npy) 대신 16비트 PNG 로 저장한다. 손실이 없고 크기가 절반 이하다 (제안).
  - 영상 변환은 frame_source.py 의 image_to_array 와 같은 규칙을 이 파일 안에 따로 두었다.
    kitting_vision 을 빌드하기 전에도 이 도구를 쓸 수 있게 하려는 것이다.

의존성: numpy, OpenCV, PyYAML. grab 만 ROS 2 Humble(rclpy, sensor_msgs, message_filters, tf2_ros).
        to_frame_bundle() 만 kitting_vision(geometry.py, ROS 없이 import 됨).
작성: 11-29 (A 파트 도구, 제안). 저장소에 넣을 때는 kitting_bringup/scripts/ 를 제안한다.

[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  np.ndarray: NumPy 의 n차원 배열(n-dimensional array). 같은 자료형 숫자를 표처럼 칸마다 담는다
  np: 배열 계산 패키지 NumPy 를 부르는 관례 별명 (import numpy as np)
  (H, W), (H, W, 3): 배열 모양. H 세로 픽셀 수, W 가로 픽셀 수, 3 은 B·G·R 세 채널
  dtype: 배열 칸의 자료형(data type). 이름 끝 숫자는 비트 수 (uint8 은 8비트)
  uint, int, float: dtype 이름. 부호 없는 정수(uint16 은 0~65535), 정수, 실수
  nan: 값 없음 표시(not a number). nanmedian 은 nan 을 뺀 중앙값
  cv2: 영상 처리 패키지 OpenCV 의 Python 모듈 이름 (판 번호와 상관없이 cv2)
  imwrite, imread: 영상 파일 쓰기, 읽기. IMREAD_UNCHANGED 는 16비트를 그대로 읽으라는 뜻
  imshow, waitKey, putText: 창에 영상 보이기, 키 기다리기(ms), 영상 위에 글자 쓰기
  BGR: 픽셀 색을 담는 순서. 파랑·초록·빨강 (OpenCV 기본). RGB 는 그 반대 순서
  PNG: 손실 없이 압축하는 영상 파일 형식. 16비트 한 채널도 담을 수 있다
  rgb8, bgr8, mono8, 16UC1, mono16, 32FC1: ROS 영상 인코딩. 8비트 색 3채널, 8비트 회색,
    16비트 부호 없는 정수 1채널, 32비트 실수 1채널
  is_bigendian: 여러 바이트 숫자를 큰 자리 바이트부터 적었는지 (big-endian). 0 이면 작은 자리부터
  step: 영상 한 줄의 바이트 수. 줄 끝에 채움 바이트가 있으면 너비 × 픽셀 크기보다 크다
  frombuffer: 바이트 열을 복사하지 않고 배열로 읽는다
  camera_info k, d: 카메라 내부 행렬 K(3×3, 행 우선 9개)와 왜곡 계수 D (ROS 메시지 필드 이름)
  TF: ROS 2 의 좌표계 변환 트리 (transform). lookup_transform 은 두 좌표계 사이 변환을 찾는다
  frame_id, stamp: 메시지가 속한 좌표계 이름, 찍힌 시각 (ROS 메시지 header 필드)
  x, y, z, w: 쿼터니언(회전) 네 성분. rotation_xyzw 는 이 순서로 적은 목록
  QoS: ROS 2 메시지 전달 품질 설정 (Quality of Service). RELIABLE 은 빠짐없이 받기
  rclpy: ROS 2 의 Python 클라이언트 라이브러리 (ROS Client Library for Python)
  msg: ROS 메시지 객체를 담는 변수 (ROS 관례). depth_msg 는 깊이 영상 메시지
  message_filters: 여러 토픽을 시각으로 맞춰 받는 ROS 패키지
  ApproximateTimeSynchronizer: 시각 차가 slop(허용 차, s) 안인 메시지끼리 짝짓는다
  executor, spin: 콜백을 실제로 돌리는 실행기, 그 실행기를 계속 돌리기
  threading.Condition: 잠금과 '새 값이 왔다' 알림을 함께 쓰는 도구
  deque: 양쪽 끝에 넣고 빼기 빠른 목록. maxlen 을 넘으면 오래된 것부터 버린다
  SimpleNamespace: 필드만 담는 간단한 객체. selftest 의 가짜 메시지에 쓴다
  dataclass asdict, replace: 설정 객체를 사전으로 바꾸기, 몇 필드만 바꾼 사본 만들기
  os.replace: 파일을 한 번에 바꿔 끼운다 (쓰다 꺼져도 반쪽 파일이 남지 않음)
  isoformat: 날짜·시각을 '2026-11-29T10:12:03' 꼴 글자로 바꾼다
  view: 같은 바이트를 다른 자료형으로 다시 읽는다
  newbyteorder, itemsize: 바이트 순서를 바꾼 자료형, 한 칸의 바이트 수
  hstack: 배열을 옆으로 이어 붙인다. array_equal, allclose: 똑같은지, 허용 차 안에서 같은지
  default_rng: NumPy 난수 생성기. 7 을 주면 늘 같은 난수가 나온다 (selftest 를 되풀이할 수 있게)
  addWeighted: 두 영상을 비율로 섞는다 (글자 뒤 반투명 띠)
  plumb_bob: ROS camera_info 의 기본 왜곡 모델 이름 (OpenCV 5계수 모델)
  argparse: 명령줄 인자를 읽는 Python 표준 모듈. args 는 읽은 결과 (관례 이름)
  yaml: 설정 파일 형식 YAML 을 읽고 쓰는 모듈 (PyYAML)
  이름 끝 단위: _m 미터, _mm 밀리미터, _s 초, _rad 라디안
  공유 yaml 키를 따른 짧은 이름: n_frames 장 수(number of frames), sync_slop_s 시각 맞춤 허용 차,
    info_topic camera_info 토픽
==============================================================================
"""

from __future__ import annotations

import argparse
import datetime
import os
import shutil
import sys
import tempfile
import threading
import time
import warnings
from collections import deque
from dataclasses import asdict, dataclass, replace
from types import SimpleNamespace

import cv2
import numpy as np
import yaml

# ==============================================================================
# 기본값 (vision.yaml 11-28 값과 같음)
# ==============================================================================


@dataclass(frozen=True)
class CaptureSettings:
    """grab 에 쓰는 설정. vision.yaml 에서 읽고, 없으면 아래 기본값."""

    #: 컬러 영상 토픽 (vision.yaml camera.color_topic)
    color_topic: str = "/camera/camera/color/image_raw"
    #: 컬러에 맞춘 깊이 영상 토픽 (camera.depth_topic)
    depth_topic: str = "/camera/camera/aligned_depth_to_color/image_raw"
    #: 컬러 camera_info 토픽 (camera.info_topic)
    info_topic: str = "/camera/camera/color/camera_info"
    #: 로봇 기준 좌표계 (frames.base_frame)
    base_frame: str = "base_link"
    #: 깊이 중앙값에 쓰는 장 수 (processing.n_frames)
    n_frames: int = 3
    #: 누른 뒤 이만큼 지나서 찍힌 영상만 쓴다 (s, processing.settle_time_s)
    settle_time_s: float = 0.3
    #: 영상을 기다리는 최대 시간 (s, processing.frame_timeout_s)
    frame_timeout_s: float = 2.0
    #: 컬러·깊이 시각 맞춤 허용 차 (s, processing.sync_slop_s)
    sync_slop_s: float = 0.05
    #: 16UC1 깊이 값 1 의 길이 (mm, camera.depth_unit_mm)
    depth_unit_mm: float = 1.0
    #: 깊이 치우침. 읽은 깊이 − 이 값 = 실제 거리 (mm, camera.depth_offset_mm)
    depth_offset_mm: float = 0.0
    #: 읽은 vision.yaml 경로 (기록용). 기본값을 썼으면 ""
    vision_yaml: str = ""


DEFAULT_SETTINGS = CaptureSettings()

#: (vision.yaml 절, 키, CaptureSettings 필드) 대응표
VISION_YAML_KEYS = (
    ("camera", "color_topic", "color_topic"),
    ("camera", "depth_topic", "depth_topic"),
    ("camera", "info_topic", "info_topic"),
    ("frames", "base_frame", "base_frame"),
    ("processing", "n_frames", "n_frames"),
    ("processing", "settle_time_s", "settle_time_s"),
    ("processing", "frame_timeout_s", "frame_timeout_s"),
    ("processing", "sync_slop_s", "sync_slop_s"),
    ("camera", "depth_unit_mm", "depth_unit_mm"),
    ("camera", "depth_offset_mm", "depth_offset_mm"),
)

#: 깊이 PNG 에 담을 수 있는 가장 큰 값 (uint16)
DEPTH_PNG_MAX = 65535
#: 버퍼에 n_frames 보다 더 두는 쌍 수 (frame_source.py EXTRA_BUFFER_FRAMES 와 같은 뜻)
EXTRA_BUFFER_PAIRS = 10
#: ApproximateTimeSynchronizer 가 짝을 찾으려고 들고 있는 메시지 수
SYNCHRONIZER_QUEUE_SIZE = 10
#: TF 를 기다리는 최대 시간 (s, vision.yaml processing.tf_timeout_s 와 같은 값)
TF_TIMEOUT_S = 0.5
#: frames.yaml 파일 이름
RECORD_FILE = "frames.yaml"


class CaptureError(RuntimeError):
    """한 묶음을 만들지 못했을 때 (영상이 안 옴, 크기가 다름, 모르는 인코딩)."""


def read_settings(vision_yaml_path: str) -> CaptureSettings:
    """vision.yaml 에서 grab 설정을 읽는다. 경로가 비었으면 기본값.

    [예외] 파일이 없으면 SystemExit (경로를 잘못 준 것이므로 기본값으로 몰래 돌지 않는다)
    [!] 이 도구는 vision.yaml 을 고치지 않는다. 읽기만 한다.
    """
    if not vision_yaml_path:
        return DEFAULT_SETTINGS
    path = os.path.expanduser(vision_yaml_path)
    if not os.path.isfile(path):
        sys.exit(f"[Frame] vision.yaml 을 찾지 못했습니다: {path}")
    with open(path, encoding="utf-8") as file:
        document = yaml.safe_load(file) or {}
    values = {}
    for section, key, field_name in VISION_YAML_KEYS:
        section_values = document.get(section) or {}
        if key in section_values and section_values[key] is not None:
            default_value = getattr(DEFAULT_SETTINGS, field_name)
            values[field_name] = type(default_value)(section_values[key])
    return replace(DEFAULT_SETTINGS, vision_yaml=path, **values)


# ==============================================================================
# 영상 메시지 → 배열 (frame_source.py image_to_array 와 같은 규칙)
# ==============================================================================

#: 인코딩 → (numpy 자료형, 채널 수)
ENCODINGS = {
    "rgb8": (np.uint8, 3),
    "bgr8": (np.uint8, 3),
    "mono8": (np.uint8, 1),
    "16uc1": (np.uint16, 1),
    "mono16": (np.uint16, 1),
    "32fc1": (np.float32, 1),
}


def image_message_to_array(msg) -> np.ndarray:
    """sensor_msgs/Image → numpy 배열. 컬러는 BGR (H, W, 3) uint8, 깊이는 (H, W) 원래 자료형.

    [인자] msg: sensor_msgs/Image (또는 같은 필드를 가진 객체. selftest 는 SimpleNamespace 를 쓴다)
    [예외] 모르는 인코딩이면 CaptureError
    [!] msg.step(한 줄 바이트 수)이 너비 × 픽셀 크기보다 클 수 있어(줄 끝 채움) 줄마다 잘라 쓴다.
    """
    encoding = msg.encoding.lower()
    if encoding not in ENCODINGS:
        raise CaptureError(f"지원하지 않는 영상 인코딩 {msg.encoding}")
    element_type, channels = ENCODINGS[encoding]
    height, width = int(msg.height), int(msg.width)
    byte_order_type = np.dtype(element_type).newbyteorder(">" if msg.is_bigendian else "<")
    rows = np.frombuffer(bytes(msg.data), dtype=np.uint8).reshape(height, int(msg.step))
    rows = rows[:, : width * channels * byte_order_type.itemsize]
    shape = (height, width, channels) if channels > 1 else (height, width)
    pixels = rows.copy().view(byte_order_type).reshape(shape)
    if encoding == "rgb8":
        return pixels[:, :, ::-1].copy()
    if encoding == "mono8":
        return np.repeat(pixels[:, :, None], 3, axis=2)
    return pixels.astype(pixels.dtype.newbyteorder("="))


def depth_to_units(depth_array: np.ndarray, encoding: str, depth_unit_mm: float) -> np.ndarray:
    """깊이 배열 → 깊이 단위의 실수 배열 (float64). 0·nan·음수는 nan (빈 픽셀).

    [인자] encoding: 원래 인코딩. 32FC1 은 m 이므로 깊이 단위로 바꾼다
    """
    if encoding.lower() == "32fc1":
        units = depth_array.astype(np.float64) * 1000.0 / depth_unit_mm
    else:
        units = depth_array.astype(np.float64)
    units[~np.isfinite(units) | (units <= 0.0)] = np.nan
    return units


def median_depth_png(depth_stack: list[np.ndarray]) -> np.ndarray:
    """여러 장의 깊이 (깊이 단위, nan = 빈 픽셀) → 픽셀별 중앙값 uint16 (0 = 빈 픽셀).

    [!] 65535 를 넘는 값은 65535 로 자른다 (D435 1 mm 단위면 65 m, 생기지 않음).
    """
    cube = np.stack(depth_stack, axis=0)
    # 모든 장에서 빈 픽셀은 nanmedian 이 경고를 낸다. 그 픽셀은 빈 것이 맞으므로 경고만 끈다
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        median = np.nanmedian(cube, axis=0)
    median = np.where(np.isfinite(median), np.round(median), 0.0)
    return np.clip(median, 0, DEPTH_PNG_MAX).astype(np.uint16)


def stamp_to_seconds(stamp) -> float:
    """builtin_interfaces/Time → s (float)."""
    return float(stamp.sec) + float(stamp.nanosec) * 1e-9


def camera_info_record(camera_info) -> dict:
    """sensor_msgs/CameraInfo → frames.yaml 에 적을 사전."""
    return {
        "width": int(camera_info.width),
        "height": int(camera_info.height),
        "k": [float(value) for value in camera_info.k],
        "d": [float(value) for value in camera_info.d],
        "distortion_model": str(camera_info.distortion_model),
        "frame_id": str(camera_info.header.frame_id),
    }


def build_capture(pairs: list, camera_info, settings: CaptureSettings) -> tuple:
    """컬러·깊이 쌍 몇 개와 camera_info → (컬러 BGR, 깊이 PNG 배열, 기록 사전).

    [호출] capture_once() (ROS), selftest() (합성 메시지)
    [인자] pairs: [(시각 s, 컬러 msg, 깊이 msg), ...] 오래된 것부터. 컬러는 마지막 장을 쓴다
    [예외] CaptureError: 크기가 서로 다르거나 모르는 인코딩
    """
    last_stamp_s, last_color_msg, _ = pairs[-1]
    color_bgr = image_message_to_array(last_color_msg)
    depth_stack = []
    depth_encoding = ""
    for _, _, depth_msg in pairs:
        depth_encoding = depth_msg.encoding
        depth_array = image_message_to_array(depth_msg)
        depth_stack.append(depth_to_units(depth_array, depth_encoding, settings.depth_unit_mm))
    depth_png = median_depth_png(depth_stack)
    if color_bgr.shape[:2] != depth_png.shape:
        raise CaptureError(
            f"컬러 {color_bgr.shape[1]}×{color_bgr.shape[0]} 와 깊이 "
            f"{depth_png.shape[1]}×{depth_png.shape[0]} 크기가 다름 (align_depth 가 켜졌는지 확인)"
        )
    camera_values = camera_info_record(camera_info)
    if (camera_values["width"], camera_values["height"]) != (
        color_bgr.shape[1],
        color_bgr.shape[0],
    ):
        raise CaptureError("camera_info 크기가 컬러 영상과 다름 (info_topic 이 컬러 것인지 확인)")
    record = {
        "stamp_s": round(last_stamp_s, 6),
        "camera_frame": str(last_color_msg.header.frame_id),
        "width": int(color_bgr.shape[1]),
        "height": int(color_bgr.shape[0]),
        "color_encoding": str(last_color_msg.encoding),
        "camera_info": camera_values,
        "depth": {
            "encoding": str(depth_encoding),
            "unit_mm": float(settings.depth_unit_mm),
            "offset_mm": float(settings.depth_offset_mm),
            "frames_used": len(pairs),
            "valid_ratio": round(float(np.count_nonzero(depth_png)) / depth_png.size, 4),
        },
    }
    return color_bgr, depth_png, record


# ==============================================================================
# 저장 폴더 (ROS 와 상관없는 부분)
# ==============================================================================


class CaptureFolder:
    """저장 폴더 하나를 맡는다. 묶음 저장, 마지막 묶음 지우기, frames.yaml 쓰기.

    [호출] grab (ROS) 과 selftest 가 같은 함수를 쓴다.
    [!] 묶음을 저장할 때마다 frames.yaml 을 다시 쓴다. 중간에 꺼져도 찍은 것까지는 남는다.
    """

    def __init__(self, folder: str, session_record: dict) -> None:
        self.folder = folder
        os.makedirs(folder, exist_ok=True)
        self.session = dict(session_record)
        #: 저장한 묶음 기록 (frames.yaml 의 frames)
        self.frames: list[dict] = []
        record_path = os.path.join(folder, RECORD_FILE)
        if os.path.exists(record_path):
            with open(record_path, encoding="utf-8") as file:
                document = yaml.safe_load(file) or {}
            self.frames = list(document.get("frames") or [])
            # 처음 만든 때의 세션 기록은 남기고, 이번에 이어 찍은 기록을 더한다
            previous = document.get("session") or {}
            resumed = list(previous.get("resumed") or [])
            resumed.append(session_record.get("created", ""))
            self.session = {**previous, "resumed": resumed}
            print(f"[Frame] 이전 묶음 {len(self.frames)}개에 이어서 저장합니다: {record_path}")

    def next_name(self, label: str) -> str:
        """다음 묶음 이름. 지운 번호를 다시 쓰지 않도록 같은 이름표의 가장 큰 번호 + 1."""
        prefix = (label or "frame") + "_"
        names = [frame["name"] for frame in self.frames]
        deleted_folder = os.path.join(self.folder, "deleted")
        if os.path.isdir(deleted_folder):
            names += [
                name[: -len("_color.png")]
                for name in os.listdir(deleted_folder)
                if name.endswith("_color.png")
            ]
        numbers = [
            int(name[len(prefix) :])
            for name in names
            if name.startswith(prefix) and name[len(prefix) :].isdigit()
        ]
        return f"{prefix}{(max(numbers) + 1) if numbers else 0:03d}"

    def add(self, color_bgr: np.ndarray, depth_png: np.ndarray, record: dict, label: str) -> str:
        """한 묶음을 저장하고 이름을 돌려준다.

        [인자] record: build_capture() 의 기록에 TF·관절값·메모를 더한 사전
        [예외] 파일을 못 쓰면 CaptureError
        """
        name = self.next_name(label)
        color_file, depth_file = f"{name}_color.png", f"{name}_depth.png"
        if not cv2.imwrite(os.path.join(self.folder, color_file), color_bgr):
            raise CaptureError(f"컬러 PNG 를 쓰지 못함: {color_file}")
        if not cv2.imwrite(os.path.join(self.folder, depth_file), depth_png):
            raise CaptureError(f"깊이 PNG 를 쓰지 못함: {depth_file}")
        entry = {
            "name": name,
            "label": label,
            "created": datetime.datetime.now().isoformat(timespec="seconds"),
            "color_image": color_file,
            "depth_image": depth_file,
            **record,
        }
        self.frames.append(entry)
        self.write_record()
        return name

    def undo_last(self) -> str | None:
        """마지막 묶음을 deleted/ 로 옮긴다. 묶음이 없으면 None."""
        if not self.frames:
            return None
        entry = self.frames.pop()
        deleted_folder = os.path.join(self.folder, "deleted")
        os.makedirs(deleted_folder, exist_ok=True)
        for key in ("color_image", "depth_image"):
            source = os.path.join(self.folder, entry[key])
            if os.path.exists(source):
                shutil.move(source, os.path.join(deleted_folder, entry[key]))
        self.write_record()
        return entry["name"]

    def write_record(self) -> None:
        """frames.yaml 을 다시 쓴다. 임시 파일에 쓴 뒤 바꿔 끼워, 쓰다 꺼져도 깨지지 않게 한다."""
        document = {"session": self.session, "frames": self.frames}
        record_path = os.path.join(self.folder, RECORD_FILE)
        temporary_path = record_path + ".tmp"
        with open(temporary_path, "w", encoding="utf-8") as file:
            yaml.safe_dump(
                document, file, allow_unicode=True, sort_keys=False, default_flow_style=None
            )
        os.replace(temporary_path, record_path)

    def label_counts(self) -> dict[str, int]:
        """이름표 → 묶음 수."""
        counts: dict[str, int] = {}
        for frame in self.frames:
            label = frame["label"] or "(없음)"
            counts[label] = counts.get(label, 0) + 1
        return counts


def make_session_record(settings: CaptureSettings, args: argparse.Namespace | None) -> dict:
    """frames.yaml 머리에 적을 세션 기록."""
    record = {
        "created": datetime.datetime.now().isoformat(timespec="seconds"),
        "tool": "frame_capture.py (11-29)",
        "opencv": cv2.__version__,
        "numpy": np.__version__,
        "settings": asdict(settings),
    }
    if args is not None:
        record["tf_frames"] = {
            "wrist_frame": args.wrist_frame,
            "link_frame": args.link_frame,
            "joint_topic": args.joint_topic,
        }
    return record


# ==============================================================================
# 읽기 (pytest 시험에서 쓴다)
# ==============================================================================


def load_record(folder: str) -> dict:
    """frames.yaml 을 읽는다. [예외] 없으면 FileNotFoundError"""
    with open(os.path.join(folder, RECORD_FILE), encoding="utf-8") as file:
        return yaml.safe_load(file) or {}


def load_capture(folder: str, name: str) -> dict:
    """저장한 묶음 하나를 frame_source.py 가 만드는 값과 같은 꼴로 읽는다.

    [반환] 사전
      color_bgr: (H, W, 3) uint8
      depth_m: (H, W) float32, 빈 픽셀 nan, depth_offset_mm 을 뺀 값 (frame_source.py 와 같음)
      record: frames.yaml 의 그 묶음 기록 (camera_info, transforms 등)
    [예외] 이름이 없으면 KeyError, 파일이 없으면 CaptureError
    """
    frames = {frame["name"]: frame for frame in load_record(folder).get("frames") or []}
    entry = frames[name]
    color_bgr = cv2.imread(os.path.join(folder, entry["color_image"]), cv2.IMREAD_COLOR)
    depth_png = cv2.imread(os.path.join(folder, entry["depth_image"]), cv2.IMREAD_UNCHANGED)
    if color_bgr is None or depth_png is None:
        raise CaptureError(f"{name} 의 PNG 를 읽지 못함 ({folder})")
    depth = entry["depth"]
    depth_m = depth_png.astype(np.float32) * np.float32(depth["unit_mm"] / 1000.0)
    depth_m[depth_png == 0] = np.nan
    if depth["offset_mm"]:
        depth_m = depth_m - np.float32(depth["offset_mm"] / 1000.0)
    return {"color_bgr": color_bgr, "depth_m": depth_m, "record": entry}


def to_frame_bundle(capture: dict, base_from_camera=None):
    """load_capture() 결과 → kitting_vision 의 FrameBundle (판정 함수에 그대로 넣는다).

    [인자] base_from_camera: geometry.RigidTransform. 없으면 기록의
           transforms.base_from_camera 를 쓴다
    [예외] 둘 다 없으면 ValueError. Hand-Eye 전에 찍은 묶음이다.
           손목 TF 와 Hand-Eye 값을 이어 붙여 base_from_camera 로 넘긴다
    [!] kitting_vision 을 빌드하고 source 한 창, 또는 저장소 src/kitting_vision 에서
        pytest 로 부른다.
    """
    from kitting_vision.geometry import FrameBundle, Intrinsics, RigidTransform

    record = capture["record"]
    camera_values = record["camera_info"]
    if base_from_camera is None:
        saved = (record.get("transforms") or {}).get("base_from_camera")
        if saved is None:
            raise ValueError(f"{record['name']}: base_from_camera TF 가 없음 (Hand-Eye 전 묶음)")
        base_from_camera = RigidTransform.from_quaternion(
            saved["translation_m"], saved["rotation_xyzw"]
        )
    return FrameBundle(
        color_bgr=capture["color_bgr"],
        depth_m=capture["depth_m"],
        intrinsics=Intrinsics.from_camera_matrix(
            camera_values["k"], camera_values["width"], camera_values["height"], camera_values["d"]
        ),
        base_from_camera=base_from_camera,
        stamp_s=float(record["stamp_s"]),
        camera_frame=record["camera_frame"],
    )


# ==============================================================================
# ROS 2 노드 (grab 에서만 만든다)
# ==============================================================================


def build_node_class():
    """rclpy 가 있을 때만 노드 클래스를 만든다. ROS 없이도 check·selftest 가 돌게 하려는 것이다."""
    import message_filters
    import tf2_ros
    from rclpy.duration import Duration
    from rclpy.node import Node
    from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
    from rclpy.time import Time
    from sensor_msgs.msg import CameraInfo, Image, JointState

    class FrameCaptureNode(Node):
        """컬러·깊이 쌍, camera_info, 관절값, TF 를 받아 들고 있는 노드.

        [!] 콜백은 실행기 스레드에서 돈다. 버퍼는 self._condition 으로 지킨다.
        """

        def __init__(self, settings: CaptureSettings, args: argparse.Namespace) -> None:
            super().__init__("frame_capture")
            self._settings = settings
            self._condition = threading.Condition()
            #: (시각 s, 컬러 msg, 깊이 msg). 오래된 것부터 버려진다
            self._pairs: deque = deque(maxlen=settings.n_frames + EXTRA_BUFFER_PAIRS)
            self._camera_info = None
            #: 마지막 /joint_states (이름 목록, 위치 목록 rad)
            self._joints: tuple[list[str], list[float]] | None = None
            qos_profile = QoSProfile(
                depth=5, reliability=ReliabilityPolicy.RELIABLE, history=HistoryPolicy.KEEP_LAST
            )
            color_subscription = message_filters.Subscriber(
                self, Image, settings.color_topic, qos_profile=qos_profile
            )
            depth_subscription = message_filters.Subscriber(
                self, Image, settings.depth_topic, qos_profile=qos_profile
            )
            self._synchronizer = message_filters.ApproximateTimeSynchronizer(
                [color_subscription, depth_subscription],
                queue_size=SYNCHRONIZER_QUEUE_SIZE,
                slop=settings.sync_slop_s,
            )
            self._synchronizer.registerCallback(self._on_pair)
            self.create_subscription(
                CameraInfo, settings.info_topic, self._on_camera_info, qos_profile
            )
            self.create_subscription(JointState, args.joint_topic, self._on_joints, 10)
            self.tf_buffer = tf2_ros.Buffer()
            self._tf_listener = tf2_ros.TransformListener(self.tf_buffer, self)

        # ---------------- 콜백 ----------------
        def _on_pair(self, color_msg, depth_msg) -> None:
            stamp_s = stamp_to_seconds(color_msg.header.stamp)
            with self._condition:
                self._pairs.append((stamp_s, color_msg, depth_msg))
                self._condition.notify_all()

        def _on_camera_info(self, msg) -> None:
            with self._condition:
                self._camera_info = msg

        def _on_joints(self, msg) -> None:
            with self._condition:
                self._joints = (list(msg.name), [float(value) for value in msg.position])

        # ---------------- 읽기 ----------------
        def now_s(self) -> float:
            """노드 시계의 지금 시각 (s). 영상 시각과 같은 시계다 (frame_source.py 와 같음)."""
            return self.get_clock().now().nanoseconds * 1e-9

        def latest_color(self) -> np.ndarray | None:
            """미리보기용 마지막 컬러 (BGR). 아직 없으면 None."""
            with self._condition:
                last = self._pairs[-1] if self._pairs else None
            if last is None:
                return None
            try:
                return image_message_to_array(last[1])
            except CaptureError:
                return None

        def status(self) -> str:
            """화면 아래 줄 (영어). 받은 쌍 수, camera_info, 관절값."""
            with self._condition:
                pair_count = len(self._pairs)
                has_camera_info = self._camera_info is not None
                has_joints = self._joints is not None
            return (
                f"pairs {pair_count}  camera_info {'ok' if has_camera_info else 'missing'}  "
                f"joint_states {'ok' if has_joints else 'missing'}"
            )

        def wait_frames(self, earliest_stamp_s: float) -> tuple[list, object]:
            """earliest_stamp_s 뒤에 찍힌 쌍 n_frames 개와 camera_info 를 기다린다.

            [예외] frame_timeout_s 안에 못 받으면 CaptureError
            """
            settings = self._settings
            deadline = time.monotonic() + settings.frame_timeout_s
            with self._condition:
                while True:
                    fresh = [pair for pair in self._pairs if pair[0] >= earliest_stamp_s]
                    if len(fresh) >= settings.n_frames and self._camera_info is not None:
                        return fresh[: settings.n_frames], self._camera_info
                    left = deadline - time.monotonic()
                    if left <= 0.0:
                        raise CaptureError(
                            f"{settings.frame_timeout_s:.1f}초 안에 영상 {settings.n_frames}쌍을 "
                            f"못 받음 (받은 쌍 {len(fresh)}, camera_info "
                            f"{'있음' if self._camera_info is not None else '없음'}). "
                            "드라이버와 토픽 이름(vision.yaml camera.*_topic)을 확인"
                        )
                    self._condition.wait(timeout=left)

        def lookup(self, parent: str, child: str, stamp_s: float) -> dict | None:
            """parent ← child 변환을 영상 시각으로 찾는다.

            영상 시각으로 못 찾으면 가장 최근 값을 쓰고, 그것도 없으면 None.

            [반환] {"parent", "child", "translation_m", "rotation_xyzw", "time_used"}
                   time_used: "stamp"(영상 시각) 또는 "latest"(가장 최근 값)
            """
            attempts = (
                ("stamp", Time(nanoseconds=int(round(stamp_s * 1e9)))),
                ("latest", Time()),
            )
            for time_used, lookup_time in attempts:
                try:
                    transform_stamped = self.tf_buffer.lookup_transform(
                        parent, child, lookup_time, timeout=Duration(seconds=TF_TIMEOUT_S)
                    )
                except Exception:  # TF 예외 종류가 여러 가지라 모두 '못 찾음'으로 본다
                    continue
                translation = transform_stamped.transform.translation
                rotation = transform_stamped.transform.rotation
                return {
                    "parent": parent,
                    "child": child,
                    "translation_m": [
                        float(translation.x),
                        float(translation.y),
                        float(translation.z),
                    ],
                    "rotation_xyzw": [
                        float(rotation.x),
                        float(rotation.y),
                        float(rotation.z),
                        float(rotation.w),
                    ],
                    "time_used": time_used,
                }
            return None

        def joints(self) -> dict | None:
            """마지막 관절값 {"names", "positions_rad"}. 없으면 None."""
            with self._condition:
                joints = self._joints
            if joints is None:
                return None
            return {"names": joints[0], "positions_rad": [round(value, 6) for value in joints[1]]}

        def frames_text(self) -> str:
            """TF 에 있는 좌표계 목록 (이름이 틀렸을 때 터미널에 보여 준다)."""
            try:
                return self.tf_buffer.all_frames_as_string()
            except Exception:  # 버퍼가 아직 비었을 때 등
                return "(읽지 못함)"

    return FrameCaptureNode


def capture_once(node, settings: CaptureSettings, folder: CaptureFolder, args, note: str) -> str:
    """지금 한 묶음을 찍어 저장하고 이름을 돌려준다.

    [호출] grab() 에서 Space(또는 Enter)마다
    [예외] CaptureError (영상이 안 옴, 크기가 다름)
    """
    request_stamp_s = node.now_s()
    pairs, camera_info = node.wait_frames(request_stamp_s + settings.settle_time_s)
    color_bgr, depth_png, record = build_capture(pairs, camera_info, settings)
    stamp_s, camera_frame = record["stamp_s"], record["camera_frame"]
    record["transforms"] = {
        # 판정에 쓰는 TF. Hand-Eye 정적 TF 가 있어야 이어진다
        "base_from_camera": node.lookup(settings.base_frame, camera_frame, stamp_s),
        # Hand-Eye 전에도 남는 두 조각. 나중에 Hand-Eye 값과 이어 붙인다
        "base_from_wrist": node.lookup(settings.base_frame, args.wrist_frame, stamp_s),
        "camera_link_from_optical": node.lookup(args.link_frame, camera_frame, stamp_s),
    }
    record["joints"] = node.joints()
    record["note"] = note
    return folder.add(color_bgr, depth_png, record, args.label)


def draw_overlay(color_bgr: np.ndarray, lines: list[str]) -> np.ndarray:
    """영상 위에 반투명 띠와 영어 글자를 그린 표시용 사본 ([!] 한글은 터미널에)."""
    view = color_bgr.copy()
    panel = view.copy()
    cv2.rectangle(panel, (8, 8), (760, 16 + 28 * len(lines)), (0, 0, 0), -1)
    view = cv2.addWeighted(panel, 0.55, view, 0.45, 0)
    line_y = 32
    for line in lines:
        cv2.putText(
            view, line, (16, line_y), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 1, cv2.LINE_AA
        )
        line_y += 28
    return view


def report_saved(folder: CaptureFolder, name: str) -> str:
    """저장한 묶음 한 줄 요약 (터미널, 한글). 화면용 영어 요약을 돌려준다."""
    entry = folder.frames[-1]
    transforms = entry["transforms"]
    missing = [key for key, value in transforms.items() if value is None]
    print(
        f"[Frame] 저장 {name}: 깊이 유효 {entry['depth']['valid_ratio']:.0%}, "
        f"TF 없음 {missing or '없음'}, 관절값 {'있음' if entry['joints'] else '없음'}"
    )
    if transforms["base_from_camera"] is None:
        print(
            "        base_link ← 광학 좌표계 TF 가 없습니다. Hand-Eye 전이면 정상이고,"
            " 뒤에 손목 TF 와 Hand-Eye 값으로 이어 붙입니다."
        )
    return f"saved {name}  depth valid {entry['depth']['valid_ratio']:.0%}"


def grab(args: argparse.Namespace) -> int:
    """grab 하위 명령. [반환] 종료 코드"""
    try:
        import rclpy
        from rclpy.executors import SingleThreadedExecutor
    except ImportError:
        sys.exit("[Frame] rclpy 가 없습니다. source /opt/ros/humble/setup.bash 뒤 다시 실행하세요.")
    settings = read_settings(args.vision_yaml)
    folder = CaptureFolder(args.out, make_session_record(settings, args))
    print(f"[Frame] 저장 폴더 {os.path.abspath(args.out)}, 이름표 '{args.label or 'frame'}'")
    print(
        f"[Frame] 설정: {settings.vision_yaml or '기본값 (vision.yaml 11-28 값)'}, "
        f"n_frames {settings.n_frames}, settle_time_s {settings.settle_time_s}"
    )

    rclpy.init(args=args.ros_args)
    node = build_node_class()(settings, args)
    executor = SingleThreadedExecutor()
    executor.add_node(node)
    spin_thread = threading.Thread(target=executor.spin, daemon=True)
    spin_thread.start()
    message = "press Space to capture"
    try:
        if args.no_gui:
            print("[Frame] 메모를 적고 Enter(빈 줄도 됨) = 찍기, u = 마지막 지우기, q = 끝")
            while True:
                command = input("> ").strip()
                if command.lower() == "q":
                    break
                if command.lower() == "u":
                    removed = folder.undo_last()
                    print(f"[Frame] 지움: {removed}" if removed else "[Frame] 지울 묶음이 없습니다")
                    continue
                try:
                    report_saved(folder, capture_once(node, settings, folder, args, command))
                except CaptureError as error:
                    print(f"[Frame] 못 찍음: {error}")
        else:
            window = "frame_capture"
            cv2.namedWindow(window, cv2.WINDOW_NORMAL)
            while True:
                color_bgr = node.latest_color()
                if color_bgr is None:
                    color_bgr = np.zeros((480, 640, 3), np.uint8)
                lines = [
                    f"label {args.label or 'frame'}  saved {len(folder.frames)}",
                    node.status(),
                    message,
                    "[Space] capture  [U] undo last  [Q] quit",
                ]
                cv2.imshow(window, draw_overlay(color_bgr, lines))
                key = cv2.waitKey(30) & 0xFF
                if key in (ord("q"), ord("Q"), 27):
                    break
                if key in (ord("u"), ord("U")):
                    removed = folder.undo_last()
                    message = f"undo {removed}" if removed else "nothing to undo"
                    print(f"[Frame] 지움: {removed}" if removed else "[Frame] 지울 묶음이 없습니다")
                elif key == ord(" "):
                    try:
                        message = report_saved(
                            folder, capture_once(node, settings, folder, args, args.note)
                        )
                    except CaptureError as error:
                        message = "capture failed (see terminal)"
                        print(f"[Frame] 못 찍음: {error}")
            cv2.destroyAllWindows()
    except KeyboardInterrupt:
        pass
    finally:
        if folder.frames and folder.frames[-1]["transforms"]["base_from_wrist"] is None:
            print(
                f"[Frame] 손목 TF({args.wrist_frame})를 못 찾았습니다. 좌표계 목록:\n"
                f"{node.frames_text()}"
            )
        executor.shutdown()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    print(f"[Frame] 끝. 묶음 {len(folder.frames)}개: {folder.label_counts()}")
    return 0


# ==============================================================================
# check, selftest (ROS 없이)
# ==============================================================================


def check(args: argparse.Namespace) -> int:
    """check 하위 명령: 파일이 다 있는지, 크기가 맞는지 보고 이름표별로 센다.

    [반환] 문제가 있으면 1, 없으면 0
    """
    document = load_record(args.folder)
    frames = document.get("frames") or []
    problems = 0
    counts: dict[str, list[float]] = {}
    without_camera_transform = 0
    for entry in frames:
        try:
            capture = load_capture(args.folder, entry["name"])
        except CaptureError as error:
            print(f"  [문제] {error}")
            problems += 1
            continue
        height, width = capture["color_bgr"].shape[:2]
        if (width, height) != (entry["width"], entry["height"]):
            print(f"  [문제] {entry['name']}: 컬러 크기 {width}×{height} 가 기록과 다름")
            problems += 1
        if capture["depth_m"].shape != (height, width):
            print(f"  [문제] {entry['name']}: 깊이 크기가 컬러와 다름")
            problems += 1
        valid_ratio = float(np.mean(np.isfinite(capture["depth_m"])))
        counts.setdefault(entry["label"] or "(없음)", []).append(valid_ratio)
        if (entry.get("transforms") or {}).get("base_from_camera") is None:
            without_camera_transform += 1
    print(f"폴더 {args.folder}: 묶음 {len(frames)}개, 문제 {problems}개")
    print("  이름표 | 묶음 수 | 깊이 유효 비율 (가장 낮음 ~ 평균)")
    for label, ratios in sorted(counts.items()):
        print(f"  {label} | {len(ratios)} | {min(ratios):.0%} ~ {np.mean(ratios):.0%}")
    if without_camera_transform:
        print(
            f"  base_link ← 광학 좌표계 TF 가 없는 묶음 {without_camera_transform}개"
            " (Hand-Eye 전에 찍은 것. pytest 에 쓰려면 이어 붙여야 함)"
        )
    return 1 if problems else 0


def synthetic_message(array: np.ndarray, encoding: str, stamp_s: float, padding: int = 0):
    """selftest 용 가짜 sensor_msgs/Image. padding: 줄 끝 채움 바이트 수 (step 확인용)."""
    rows = array.reshape(array.shape[0], -1).view(np.uint8)
    if padding:
        rows = np.hstack([rows, np.zeros((rows.shape[0], padding), np.uint8)])
    seconds = int(stamp_s)
    return SimpleNamespace(
        encoding=encoding,
        height=array.shape[0],
        width=array.shape[1],
        step=rows.shape[1],
        is_bigendian=0,
        data=rows.tobytes(),
        header=SimpleNamespace(
            frame_id="camera_color_optical_frame",
            stamp=SimpleNamespace(sec=seconds, nanosec=int(round((stamp_s - seconds) * 1e9))),
        ),
    )


def selftest(_args: argparse.Namespace | None = None) -> int:
    """합성 묶음으로 변환·중앙값·저장·지우기·다시 읽기를 확인한다. [반환] 통과 0, 실패 1"""
    failures = []
    generator = np.random.default_rng(7)
    height, width = 48, 64
    color_rgb = generator.integers(0, 256, (height, width, 3), dtype=np.uint8)
    depths = [generator.integers(400, 600, (height, width)).astype(np.uint16) for _ in range(3)]
    depths[0][0, 0] = 0  # 한 장만 빈 픽셀 → 나머지 두 장의 평균
    for depth in depths:
        depth[1, 1] = 0  # 모든 장에서 빈 픽셀 → 0
    pairs = [
        (
            100.0 + index * 0.033,
            synthetic_message(color_rgb, "rgb8", 100.0 + index * 0.033, padding=4),
            synthetic_message(depths[index], "16UC1", 100.0 + index * 0.033),
        )
        for index in range(3)
    ]
    camera_info = SimpleNamespace(
        width=width,
        height=height,
        k=[50.0, 0, 32.0, 0, 50.0, 24.0, 0, 0, 1.0],
        d=[0.0] * 5,
        distortion_model="plumb_bob",
        header=SimpleNamespace(frame_id="camera_color_optical_frame"),
    )
    settings = replace(DEFAULT_SETTINGS, depth_offset_mm=2.0)
    color_bgr, depth_png, record = build_capture(pairs, camera_info, settings)
    if not np.array_equal(color_bgr, color_rgb[:, :, ::-1]):
        failures.append("rgb8 → BGR 변환 (줄 끝 채움 포함)")
    expected = np.median(np.stack(depths).astype(float), axis=0)
    expected[0, 0] = np.round((float(depths[1][0, 0]) + float(depths[2][0, 0])) / 2.0)
    expected[1, 1] = 0
    if not np.array_equal(depth_png, np.round(expected).astype(np.uint16)):
        failures.append("깊이 중앙값 (빈 픽셀 빼기)")

    # 32FC1 (m) 깊이도 같은 단위로 바뀌는지
    meters = depths[0].astype(np.float32) / 1000.0
    units = depth_to_units(
        image_message_to_array(synthetic_message(meters, "32FC1", 0.0)), "32FC1", 1.0
    )
    if not np.allclose(np.nan_to_num(units), depths[0], atol=1e-3):
        failures.append("32FC1 → 깊이 단위")

    with tempfile.TemporaryDirectory() as temporary_folder:
        folder = CaptureFolder(temporary_folder, make_session_record(settings, None))
        record["transforms"] = {
            "base_from_camera": {
                "parent": "base_link",
                "child": "camera_color_optical_frame",
                "translation_m": [0.1, 0.2, 0.5],
                "rotation_xyzw": [1.0, 0.0, 0.0, 0.0],
                "time_used": "stamp",
            },
            "base_from_wrist": None,
            "camera_link_from_optical": None,
        }
        record["joints"] = None
        record["note"] = "selftest"
        first = folder.add(color_bgr, depth_png, record, "SLOT_VIEW_S1")
        second = folder.add(color_bgr, depth_png, record, "SLOT_VIEW_S1")
        if (first, second) != ("SLOT_VIEW_S1_000", "SLOT_VIEW_S1_001"):
            failures.append(f"이름 매기기 ({first}, {second})")
        if folder.undo_last() != second or folder.next_name("SLOT_VIEW_S1") != "SLOT_VIEW_S1_002":
            failures.append("지우기 뒤 번호를 다시 쓰지 않기")
        reopened = CaptureFolder(temporary_folder, make_session_record(settings, None))
        if [frame["name"] for frame in reopened.frames] != [first]:
            failures.append("frames.yaml 이어 읽기")
        capture = load_capture(temporary_folder, first)
        expected_m = np.where(depth_png > 0, depth_png * 0.001 - 0.002, np.nan).astype(np.float32)
        if not np.array_equal(capture["color_bgr"], color_bgr):
            failures.append("컬러 PNG 다시 읽기")
        if not np.allclose(capture["depth_m"], expected_m, equal_nan=True, atol=1e-6):
            failures.append("깊이 PNG 다시 읽기 (단위, 치우침, 빈 픽셀)")
        if check(argparse.Namespace(folder=temporary_folder)) != 0:
            failures.append("check")

    for failure in failures:
        print(f"  [실패] {failure}")
    print("selftest 통과" if not failures else f"selftest 실패 {len(failures)}개")
    return 1 if failures else 0


# ==============================================================================
# 실행
# ==============================================================================


def parse_args(argv: list[str]) -> argparse.Namespace:
    """명령줄 인자. grab 의 남는 인자(--ros-args ...)는 args.ros_args 로 rclpy 에 넘긴다."""
    parser = argparse.ArgumentParser(
        description="실물 프레임 저장 (컬러, 깊이, camera_info, TF 한 묶음, D08 9.1)"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    grab_parser = commands.add_parser("grab", help="ROS 2 로 받아 Space 마다 한 묶음 저장")
    grab_parser.add_argument(
        "--out",
        default=os.path.join("frames", datetime.date.today().isoformat()),
        help="저장 폴더 (default: frames/오늘날짜). 같은 폴더면 이어서 저장",
    )
    grab_parser.add_argument(
        "--label",
        default="",
        help="이 자세의 이름표 (예: SLOT_VIEW_S1, BOX_VIEW). 파일 이름 앞에 붙는다",
    )
    grab_parser.add_argument(
        "--note", default="", help="화면 모드에서 모든 묶음에 붙일 메모 (예: '형광등, 블록 펼침')"
    )
    grab_parser.add_argument(
        "--vision-yaml", default="", help="토픽·장 수·깊이 단위를 읽을 vision.yaml (없으면 기본값)"
    )
    grab_parser.add_argument(
        "--wrist-frame",
        default="wrist3_link",
        help="손목 끝 링크 (default: wrist3_link, hand_eye_capture.py 와 같음)",
    )
    grab_parser.add_argument("--link-frame", default="camera_link")
    grab_parser.add_argument("--joint-topic", default="/joint_states")
    grab_parser.add_argument(
        "--no-gui",
        action="store_true",
        help="화면 없이 터미널에서 Enter 로 찍기 (메모를 함께 적을 수 있음)",
    )
    check_parser = commands.add_parser("check", help="저장한 폴더 검사 (ROS 없이)")
    check_parser.add_argument("folder")
    commands.add_parser("selftest", help="합성 묶음으로 자체 점검 (ROS 없이)")
    args, ros_args = parser.parse_known_args(argv)
    if ros_args and args.command != "grab":
        parser.error(f"알 수 없는 인자: {' '.join(ros_args)}")
    args.ros_args = ros_args
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    handlers = {"grab": grab, "check": check, "selftest": selftest}
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
