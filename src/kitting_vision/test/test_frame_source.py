"""
==============================================================================
test_frame_source.py (kitting_vision)
frame_source.py 의 영상 변환 함수(image_to_array, depth_to_m, median_depth)를 확인한다.

[단계] 1단계 (공통 기반)
[사용] ROS 환경(VM)에서:  source /opt/ros/humble/setup.bash
                          cd src/kitting_vision && python3 -m pytest -q test/test_frame_source.py
[주의] frame_source.py 는 rclpy·sensor_msgs·message_filters·tf2_ros 를 import 한다.
       ROS 가 없는 PC 에서는 이 파일 전체를 건너뛴다(skip). 실패가 아니다.
       FrameSource 클래스(구독·TF)는 카메라가 있어야 해서 여기서 시험하지 않는다.
       매뉴얼의 영상 확인 단계(ros2 service call)로 확인한다.
[근거] D08 2.3 (깊이 n_frames 장 중앙값, 0 은 빈 픽셀), vision.yaml camera.depth_unit_mm
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  np.ndarray: NumPy 의 n차원 배열(n-dimensional array). 같은 자료형 숫자를 표처럼 칸마다 담는다
  np: 배열 계산 패키지 NumPy 를 부르는 관례 별명 (import numpy as np)
  dtype: 배열 칸의 자료형(data type). 이름 끝 숫자는 비트 수 (uint8 은 8비트)
  uint, int, float: dtype 이름. 부호 없는 정수(uint8 은 0~255), 정수, 실수
  nan: 값 없음 표시(not a number). 깊이가 빈 픽셀처럼 잴 수 없는 칸
  ascontiguousarray: 칸이 메모리에 빈틈없이 이어진(contiguous) 배열로 만든다
  BGR, RGB: 픽셀 색을 담는 순서. BGR 파랑·초록·빨강(OpenCV 기본), RGB 빨강·초록·파랑
  rclpy: ROS 2 의 Python 클라이언트 라이브러리 (ROS Client Library for Python)
  msg: ROS 메시지 (kitting_interfaces/msg 폴더 이름에 맞춤). .msg 는 메시지 정의 파일
  TF: ROS 2 의 좌표 변환(transform) 체계. 좌표계 사이 자세를 /tf, /tf_static 으로 나눈다
  is_bigendian: 여러 바이트 숫자를 큰 자리 바이트부터 적었는지 (big-endian). 0 이면 작은 자리부터
  16UC1, 32FC1, bgr8: ROS 영상 인코딩. 16비트 부호 없는 정수 1채널, 32비트 실수 1채널, 8비트 BGR
  이름 끝 단위: _m 미터
  단위 바꾸기 함수: depth_to_m 깊이 값 → 미터
  pytest.approx: 작은 오차를 허용하는 같음 비교 (approximately). abs 는 허용 오차
  pytest.raises: 블록 안에서 그 예외가 나야 통과한다
==============================================================================
"""

import numpy as np
import pytest

# importorskip: 모듈이 없으면 이 파일의 시험을 모두 skip 으로 둔다
pytest.importorskip("rclpy")
sensor_msgs = pytest.importorskip("sensor_msgs.msg")

from kitting_vision.frame_source import (  # noqa: E402  (importorskip 뒤에 import 해야 한다)
    FrameError,
    depth_to_m,
    image_to_array,
    median_depth,
)


def _image(pixel_array: np.ndarray, encoding: str, pad: int = 0) -> "sensor_msgs.Image":
    """numpy 배열 → sensor_msgs/Image. pad: 줄 끝에 붙일 바이트 수 (step 이 더 큰 경우 시험)."""
    msg = sensor_msgs.Image()
    msg.height, msg.width = pixel_array.shape[0], pixel_array.shape[1]
    msg.encoding = encoding
    msg.is_bigendian = 0
    raw = np.ascontiguousarray(pixel_array).view(np.uint8).reshape(pixel_array.shape[0], -1)
    if pad:
        raw = np.hstack([raw, np.zeros((pixel_array.shape[0], pad), dtype=np.uint8)])
    msg.step = raw.shape[1]
    msg.data = raw.tobytes()
    return msg


def test_rgb8_becomes_bgr():
    """rgb8(드라이버 기본) → BGR. 빨강(255, 0, 0) 은 BGR 에서 (0, 0, 255)."""
    rgb = np.zeros((4, 5, 3), dtype=np.uint8)
    rgb[..., 0] = 255
    out = image_to_array(_image(rgb, "rgb8", pad=3))
    assert out.shape == (4, 5, 3)
    assert out[0, 0].tolist() == [0, 0, 255]


def test_depth_16uc1_to_m():
    """16UC1 mm → m, 0 은 nan (측정 실패)."""
    depth_raw = np.array([[0, 300], [450, 1000]], dtype=np.uint16)
    depth_array = image_to_array(_image(depth_raw, "16UC1"))
    depth_m = depth_to_m(depth_array, "16UC1", 0.001)
    assert np.isnan(depth_m[0, 0])
    assert depth_m[0, 1] == pytest.approx(0.300)
    assert depth_m[1, 1] == pytest.approx(1.000)


def test_median_depth_ignores_holes():
    """세 장 중 한 장만 빈 픽셀이면 나머지 두 장의 중앙값, 모두 빈 픽셀이면 nan."""
    first_depth = np.array([[0.30, np.nan]], dtype=np.float32)
    second_depth = np.array([[0.32, np.nan]], dtype=np.float32)
    empty_depth = np.array([[np.nan, np.nan]], dtype=np.float32)
    median_m = median_depth([first_depth, second_depth, empty_depth])
    assert median_m[0, 0] == pytest.approx(0.31)
    assert np.isnan(median_m[0, 1])


def test_unknown_encoding():
    """지원하지 않는 인코딩이면 FrameError (node.py 가 206 으로 답한다)."""
    with pytest.raises(FrameError):
        image_to_array(_image(np.zeros((2, 2), dtype=np.uint8), "bayer_rggb8"))
