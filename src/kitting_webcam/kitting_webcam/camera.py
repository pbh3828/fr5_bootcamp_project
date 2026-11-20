"""
==============================================================================
camera.py
USB 웹캠(C920)을 열고, 설정을 넣고, 영상을 HSV 로 바꾼다. cv2(OpenCV)를 쓰는 코드는
이 파일에만 둔다.

판정(held_block.py)과 설정(config.py)은 cv2 없이 시험해야 하므로, cv2 가 필요한 일은
여기로 모았다. 이 파일은 rclpy 를 쓰지 않는다.

[사용] capture = open_camera(cfg.camera)
       ok, frame = capture.read()                  # frame: BGR (높이, 너비, 3) uint8
       hsv_roi = to_hsv_roi(frame, cfg.check.roi)  # 판단 영역만 HSV 로
[근거] D12 7.4 (C920, 자동 초점·노출·화이트밸런스를 끄고 고정), D07 4절 (/webcam/image_raw)
[주의] 카메라 설정 값(초점, 노출, 색온도)은 리눅스 V4L2 드라이버 기준이다. 드라이버가
       받지 않는 설정은 조용히 무시되므로, apply_settings() 가 돌려주는 '실패한 설정'
       목록을 노드가 경고로 남긴다.
[설계서와의 차이] 없음
==============================================================================
"""

from __future__ import annotations

import cv2
import numpy as np

from kitting_webcam.config import CameraConfig
from kitting_webcam.held_block import Roi, crop

#: V4L2 의 자동 노출 값 (cv2.CAP_PROP_AUTO_EXPOSURE). 1 = 수동, 3 = 자동(조리개 우선)
_V4L2_EXPOSURE_MANUAL = 1
_V4L2_EXPOSURE_AUTO = 3


def open_camera(cfg: CameraConfig) -> cv2.VideoCapture:
    """웹캠을 열고 설정을 넣는다.

    [호출] node.py 가 시작할 때와, 영상이 끊겨 다시 열 때
    [반환] cv2.VideoCapture. 열지 못했으면 isOpened() 가 False 다 (예외를 내지 않는다)
    """
    # CAP_V4L2: 리눅스의 카메라 드라이버를 직접 쓴다. 아래 설정 값들이 이 드라이버 기준이다.
    capture = cv2.VideoCapture(cfg.device, cv2.CAP_V4L2)
    if not capture.isOpened():
        # 리눅스가 아니거나 V4L2 로 열리지 않으면 OpenCV 가 고르는 방식으로 한 번 더 연다.
        capture = cv2.VideoCapture(cfg.device)
    return capture


def apply_settings(capture: cv2.VideoCapture, cfg: CameraConfig) -> list[str]:
    """영상 크기, fps, 초점·노출·화이트밸런스를 카메라에 넣는다.

    [반환] 카메라가 받지 않은 설정 이름들 (모두 받았으면 빈 목록). 노드가 경고로 남긴다
    [주의] 순서가 중요하다. 압축 형식(fourcc)을 먼저 넣어야 큰 화면에서 fps 가 나오고,
           자동 기능을 먼저 꺼야 고정값이 먹는다.
    """
    failed: list[str] = []

    def put(name: str, prop: int, value: float) -> None:
        """설정 하나를 넣고, 받지 않으면 이름을 적어 둔다."""
        if not capture.set(prop, value):
            failed.append(name)

    # 1) 형식과 크기
    put(
        "fourcc", cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*cfg.fourcc)
    )  # * : 네 글자를 풀어 넘김
    put("width_px", cv2.CAP_PROP_FRAME_WIDTH, cfg.width_px)
    put("height_px", cv2.CAP_PROP_FRAME_HEIGHT, cfg.height_px)
    put("fps", cv2.CAP_PROP_FPS, cfg.fps)
    # 버퍼를 1장으로: 오래된 영상이 쌓이지 않고 늘 가장 최근 장면을 읽는다.
    capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)

    # 2) 자동 기능 (D12 7.4: 끄고 고정하는 것을 제안)
    put("autofocus", cv2.CAP_PROP_AUTOFOCUS, 1 if cfg.autofocus else 0)
    put(
        "auto_exposure",
        cv2.CAP_PROP_AUTO_EXPOSURE,
        _V4L2_EXPOSURE_AUTO if cfg.auto_exposure else _V4L2_EXPOSURE_MANUAL,
    )
    put("auto_white_balance", cv2.CAP_PROP_AUTO_WB, 1 if cfg.auto_white_balance else 0)

    # 3) 고정값 (실측 전 null 이면 건드리지 않는다)
    if not cfg.autofocus and cfg.focus is not None:
        put("focus", cv2.CAP_PROP_FOCUS, cfg.focus)
    if not cfg.auto_exposure and cfg.exposure is not None:
        put("exposure", cv2.CAP_PROP_EXPOSURE, cfg.exposure)
    if not cfg.auto_white_balance and cfg.white_balance_k is not None:
        put("white_balance_k", cv2.CAP_PROP_WB_TEMPERATURE, cfg.white_balance_k)
    return failed


def actual_size(capture: cv2.VideoCapture) -> tuple[int, int]:
    """카메라가 실제로 주는 영상 크기 (너비, 높이). 요청한 크기와 다를 수 있다."""
    return (
        int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
        int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
    )


def to_hsv_roi(frame_bgr: np.ndarray, roi: Roi) -> np.ndarray:
    """BGR 영상에서 판단 영역만 잘라 HSV 로 바꾼다.

    [인자] frame_bgr: (높이, 너비, 3) uint8, OpenCV 의 BGR 순서
    [반환] 판단 영역 크기의 HSV 배열 (H 0~179, S·V 0~255). held_block.observe() 에 넘긴다
    [예외] 판단 영역이 영상 밖이면 ValueError (held_block.crop)
    [주의] 먼저 자르고 바꾼다. 영상 전체를 바꾸는 것보다 빠르다.
    """
    return cv2.cvtColor(crop(frame_bgr, roi), cv2.COLOR_BGR2HSV)


def draw_roi(frame_bgr: np.ndarray, roi: Roi) -> np.ndarray:
    """영상에 판단 영역 네모를 그린 사본을 만든다 (ROI 를 잡을 때 보는 용도).

    [주의] 원본은 그대로 둔다. 판정에 쓰는 영상에 선이 섞이면 안 되기 때문이다.
    """
    marked = frame_bgr.copy()
    top_left = (roi.x, roi.y)
    bottom_right = (roi.x + roi.width, roi.y + roi.height)
    cv2.rectangle(marked, top_left, bottom_right, (0, 255, 0), 2)  # 초록, 두께 2픽셀
    return marked
