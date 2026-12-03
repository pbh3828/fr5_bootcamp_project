"""
==============================================================================
frame_source.py (kitting_vision)
컬러·깊이·camera_info 를 시각으로 맞춰 한 묶음(FrameBundle)으로 받고, 그 시각의 TF 를 함께 담는다.

[단계] 1단계 (공통 기반). 모든 서비스가 요청마다 grab() 을 한 번 부른다.
[하는 일] (D08 2.3 요청 하나의 처리 순서 1 ~ 3)
  1) 컬러와 깊이를 message_filters 로 시각을 맞춰 받아 최근 몇 장을 버퍼에 둔다.
     camera_info 는 바뀌지 않으므로 마지막 것 하나만 둔다.
  2) 요청 시각 + settle_time_s 뒤에 찍힌 묶음 n_frames 장을 기다린다 (frame_timeout_s 까지).
  3) 깊이는 픽셀마다 중앙값을 쓴다. 0(측정 실패)은 빼고, 모두 0 이면 nan 으로 둔다.
     depth_offset_m 을 뺀다 (vision.yaml camera.depth_offset_mm, D13 6.4).
  4) 마지막 프레임 시각의 TF(base_link ← 광학 좌표계)를 찾는다 (tf_timeout_s 까지).
[연결] 구독 (토픽 이름은 vision.yaml camera.*_topic)
  /camera/camera/color/image_raw                    sensor_msgs/Image (rgb8)
  /camera/camera/aligned_depth_to_color/image_raw   sensor_msgs/Image (16UC1)
  /camera/camera/color/camera_info                  sensor_msgs/CameraInfo
  TF base_link → … → wrist3_link → flange → camera_link → camera_color_optical_frame
[사용] (node.py)
  frame_source = FrameSource(node, config, callback_group)
  try:
      bundle = frame_source.grab(request_stamp_s)
  except FrameError as error:
      ... 206 NODE_TIMEOUT
[근거] D08 2.3, D08 3.1, D06 2.2 (TF 사슬), vision.yaml camera·processing
[!] rclpy 를 쓰는 두 파일 중 하나다 (다른 하나는 node.py). 판정은 여기서 하지 않는다.
[!] 영상은 RELIABLE 로 받는다. best effort 로 받으면 VM 에서 영상이 한 장도 안 온다
    (vision.yaml camera 주석, 11-26).
[주의] grab() 은 서비스 콜백 안에서 기다린다. 그동안 영상·TF 콜백이 돌아야 하므로 node.py 는
       MultiThreadedExecutor 를 쓰고, 영상 구독은 서비스와 다른 콜백 그룹에 둔다.
[설계서와의 차이]
  - cv_bridge 를 쓰지 않고 영상 메시지를 numpy 로 직접 바꾼다 (image_to_array).
    Humble 의 cv_bridge 는 배포판 numpy 와 묶여 있어 VM 에 다른 numpy 를 깔면 깨지기 쉽기
    때문이다 (제안).
  - camera_info 는 시각을 맞추지 않고 마지막 것을 쓴다 (내부 파라미터는 바뀌지 않음).
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  np.ndarray: NumPy 의 n차원 배열(n-dimensional array). 같은 자료형 숫자를 표처럼 칸마다 담는다
  np: 배열 계산 패키지 NumPy 를 부르는 관례 별명 (import numpy as np)
  (H, W), (N, 3): 배열 모양. H 세로 픽셀 수, W 가로 픽셀 수, N·M 개수, 3 은 x·y·z 세 성분
  dtype: 배열 칸의 자료형(data type). 이름 끝 숫자는 비트 수 (uint8 은 8비트)
  uint, int, float: dtype 이름. 부호 없는 정수(uint8 은 0~255), 정수, 실수
  nan: 값 없음 표시(not a number). 깊이가 빈 픽셀처럼 잴 수 없는 칸. nanmedian 은 nan 을 뺀 중앙값
  isfinite: nan 이나 무한대가 아닌 보통 숫자인지 (is finite)
  frombuffer: 바이트 열을 복사하지 않고 배열로 읽는다
  x, y, z: 3차원 좌표 성분 (m). 어느 좌표계인지는 변수 이름이나 주석에 적었다
  qx, qy, qz, qw (xyzw): 쿼터니언(quaternion, 사원수) 성분. 회전을 숫자 4개로, w 가 실수부
  K: 카메라 행렬(camera matrix). fx, fy, cx, cy 를 담은 3×3 (camera_info 의 k 필드)
  BGR, RGB: 픽셀 색을 담는 순서. BGR 파랑·초록·빨강(OpenCV 기본), RGB 빨강·초록·파랑
  rclpy: ROS 2 의 Python 클라이언트 라이브러리 (ROS Client Library for Python)
  msg: ROS 메시지 (kitting_interfaces/msg 폴더 이름에 맞춤). .msg 는 메시지 정의 파일
  TF: ROS 2 의 좌표 변환(transform) 체계. 좌표계 사이 자세를 /tf, /tf_static 으로 나눈다
  QoS: ROS 2 통신 품질 설정(Quality of Service). 쌓아 둘 메시지 수, 전달 보장 등
  sec, nanosec: ROS 시각 메시지(builtin_interfaces/Time)의 초, 나노초 필드
  is_bigendian: 여러 바이트 숫자를 큰 자리 바이트부터 적었는지 (big-endian). 0 이면 작은 자리부터
  16UC1, 32FC1, bgr8: ROS 영상 인코딩. 16비트 부호 없는 정수 1채널, 32비트 실수 1채널, 8비트 BGR
  ApproximateTimeSynchronizer: 시각이 slop 안으로 가까운 메시지끼리 짝지어 준다 (message_filters)
  ID, _id: 식별 번호(identifier). 예: frame_id 좌표계 이름
  이름 끝 단위: _m 미터, _s 초
  단위 바꾸기 함수: depth_to_m 깊이 값 → 미터
  공유 yaml 키를 따른 짧은 이름: n 개수(number), sync 동기화, slop 허용 시각 차
  _: 받기만 하고 쓰지 않는 값 자리 (Python 관례)
==============================================================================
"""

from __future__ import annotations

import threading
import time
import warnings
from collections import deque

import message_filters
import numpy as np
from rclpy.callback_groups import CallbackGroup
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
from rclpy.time import Time
from sensor_msgs.msg import CameraInfo, Image
from tf2_ros import Buffer, TransformException, TransformListener

from kitting_vision.config import VisionConfig
from kitting_vision.geometry import FrameBundle, Intrinsics, RigidTransform

#: 버퍼에 둘 묶음 수 = n_frames + 이 값 (제안, 코드 상수). 15 fps 에서 약 1초 분량
EXTRA_BUFFER_FRAMES = 15
#: 영상 구독 QoS 의 큐 길이 (제안)
QOS_DEPTH = 5
#: ApproximateTimeSynchronizer 의 큐 길이 (제안)
SYNCHRONIZER_QUEUE_SIZE = 10
#: 실시간 검출 그림(latest)이 TF 를 기다리는 최대 시간 (s, 12-02 추가).
#: 짧게 두고, 못 찾으면 TF 없이 그린다
LIVE_TF_TIMEOUT_S = 0.05


class FrameError(Exception):
    """영상이나 TF 를 제때 얻지 못했을 때. node.py 는 206 NODE_TIMEOUT 으로 답한다 (S1)."""


def stamp_to_seconds(stamp) -> float:
    """builtin_interfaces/Time → 초 (float)."""
    return float(stamp.sec) + float(stamp.nanosec) * 1e-9


def image_to_array(msg: Image) -> np.ndarray:
    """sensor_msgs/Image → numpy 배열. 컬러는 BGR (H, W, 3) uint8, 깊이는 (H, W) 원래 타입.

    [지원] rgb8, bgr8, rgba8, bgra8, mono8, 16UC1(mono16), 32FC1
    [예외] 다른 인코딩이면 FrameError
    [!] msg.step(한 줄 바이트 수)이 너비 × 픽셀 크기보다 클 수 있어(줄 끝 채움) 줄마다 잘라 쓴다.
    """
    encoding = msg.encoding.lower()
    height, width = int(msg.height), int(msg.width)
    # 인코딩 → (numpy 타입, 채널 수)
    table = {
        "rgb8": (np.uint8, 3),
        "bgr8": (np.uint8, 3),
        "rgba8": (np.uint8, 4),
        "bgra8": (np.uint8, 4),
        "mono8": (np.uint8, 1),
        "16uc1": (np.uint16, 1),
        "mono16": (np.uint16, 1),
        "32fc1": (np.float32, 1),
    }
    if encoding not in table:
        raise FrameError(f"지원하지 않는 영상 인코딩 {msg.encoding}")
    dtype, channels = table[encoding]
    byte_order_dtype = np.dtype(dtype).newbyteorder(">" if msg.is_bigendian else "<")
    row = np.frombuffer(bytes(msg.data), dtype=np.uint8).reshape(height, int(msg.step))
    row = row[:, : width * channels * byte_order_dtype.itemsize]
    pixel_array = (
        row.copy().view(byte_order_dtype).reshape(height, width, channels)
        if channels > 1
        else row.copy().view(byte_order_dtype).reshape(height, width)
    )
    if encoding == "rgb8":
        return pixel_array[:, :, ::-1].copy()
    if encoding == "rgba8":
        return pixel_array[:, :, 2::-1].copy()
    if encoding == "bgra8":
        return pixel_array[:, :, :3].copy()
    if encoding == "mono8":
        return np.repeat(pixel_array[:, :, None], 3, axis=2)
    return pixel_array.astype(pixel_array.dtype.newbyteorder("="))


def depth_to_m(depth_array: np.ndarray, encoding: str, depth_unit_m: float) -> np.ndarray:
    """깊이 배열 → m (float32). 0 과 nan 은 nan.

    [인자] depth_unit_m: 16UC1 값 1 의 길이 (vision.yaml camera.depth_unit_mm, D435 기본 1 mm).
           32FC1 은 이미 m 라 쓰지 않는다.
    """
    if encoding.lower() == "32fc1":
        out = depth_array.astype(np.float32)
    else:
        out = depth_array.astype(np.float32) * np.float32(depth_unit_m)
    out[~np.isfinite(out) | (out <= 0.0)] = np.nan
    return out


def median_depth(stack: list[np.ndarray]) -> np.ndarray:
    """여러 장의 깊이 (각 (H, W), nan = 빈 픽셀) → 픽셀별 중앙값 (D08 2.3의 2).

    모든 장에서 빈 픽셀은 nan 으로 남는다.
    """
    if len(stack) == 1:
        return stack[0]
    cube = np.stack(stack, axis=0)
    # nanmedian 은 모든 값이 nan 인 픽셀에서 경고를 낸다. 그 픽셀은 nan 이 맞으므로 경고만 끈다
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        return np.nanmedian(cube, axis=0).astype(np.float32)


class FrameSource:
    """영상 묶음과 TF 를 모아 두었다가 요청이 오면 한 묶음을 만든다."""

    def __init__(self, node: Node, config: VisionConfig, callback_group: CallbackGroup) -> None:
        """
        [인자] node: 구독을 만들 노드 (kitting_vision)
               config: 설정. topics, processing, depth_* 를 쓴다
               callback_group: 영상 콜백 그룹. 서비스 콜백과 다른 그룹이어야 한다 ([주의])
        """
        self._node = node
        self._config = config
        processing = config.processing
        #: (시각 s, 컬러 메시지, 깊이 메시지). 오래된 것부터 버려진다 (deque maxlen)
        self._pairs: deque[tuple[float, Image, Image]] = deque(
            maxlen=processing.n_frames + EXTRA_BUFFER_FRAMES
        )
        #: 마지막 camera_info. 아직 안 왔으면 None
        self._camera_info: CameraInfo | None = None
        #: 버퍼를 지키고, 새 묶음이 오면 기다리는 쪽을 깨운다 (Condition = 잠금 + 알림)
        self._condition = threading.Condition()

        # ---------------- 구독 (D08 2.1) ----------------
        qos_profile = QoSProfile(
            depth=QOS_DEPTH,
            reliability=ReliabilityPolicy.RELIABLE,
            history=HistoryPolicy.KEEP_LAST,
        )
        topics = config.topics
        self._color_subscription = message_filters.Subscriber(
            node, Image, topics.color, qos_profile=qos_profile, callback_group=callback_group
        )
        self._depth_subscription = message_filters.Subscriber(
            node, Image, topics.depth, qos_profile=qos_profile, callback_group=callback_group
        )
        # ApproximateTimeSynchronizer: 시각 차가 slop 안인 두 메시지를 짝지어 콜백 하나로 넘긴다
        self._synchronizer = message_filters.ApproximateTimeSynchronizer(
            [self._color_subscription, self._depth_subscription],
            queue_size=SYNCHRONIZER_QUEUE_SIZE,
            slop=processing.sync_slop_s,
        )
        self._synchronizer.registerCallback(self._on_pair)
        node.create_subscription(
            CameraInfo,
            topics.camera_info,
            self._on_camera_info,
            qos_profile,
            callback_group=callback_group,
        )

        # ---------------- TF (D06 2.2) ----------------
        #: TF 저장소. 10초 분량을 둔다 (기본값)
        self.tf_buffer = Buffer()
        # spin_thread=False: 노드의 실행기(executor)가 TF 구독도 돌린다
        self._tf_listener = TransformListener(self.tf_buffer, node, spin_thread=False)
        #: 마지막 latest() 가 TF 를 찾았는지 (실시간 검출 그림 머리글용)
        self._live_tf_ok = False

    # ---------------- 콜백 ----------------

    def _on_pair(self, color: Image, depth: Image) -> None:
        """시각을 맞춘 컬러·깊이 한 쌍을 버퍼에 넣는다. [호출] message_filters"""
        stamp = stamp_to_seconds(color.header.stamp)
        with self._condition:
            self._pairs.append((stamp, color, depth))
            self._condition.notify_all()

    def _on_camera_info(self, msg: CameraInfo) -> None:
        """camera_info 를 저장한다. [호출] 구독 (보통 영상과 같은 주기)"""
        with self._condition:
            self._camera_info = msg

    # ---------------- 상태 ----------------

    def last_stamp(self) -> float | None:
        """버퍼의 가장 새 묶음 시각 (s). 한 장도 없으면 None (진단 로그용)."""
        with self._condition:
            return self._pairs[-1][0] if self._pairs else None

    # ---------------- 묶음 만들기 ----------------

    def grab(self, request_stamp_s: float) -> FrameBundle:
        """요청 하나에 쓸 영상 묶음을 만든다 (D08 2.3의 1 ~ 3).

        [호출] node.py 의 서비스 콜백마다 한 번
        [인자] request_stamp_s: 요청을 받은 시각 (노드 시계, s)
        [반환] FrameBundle (컬러는 마지막 장, 깊이는 n_frames 장 중앙값, TF 는 마지막 장 시각)
        [예외] FrameError: frame_timeout_s 안에 n_frames 장이 안 오거나, camera_info 가 없거나,
               크기가 안 맞거나, TF 를 tf_timeout_s 안에 못 찾으면. node.py 는 206 으로 답한다
        """
        processing = self._config.processing
        earliest_stamp_s = request_stamp_s + processing.settle_time_s
        deadline = time.monotonic() + processing.frame_timeout_s
        with self._condition:
            while True:
                fresh = [pair for pair in self._pairs if pair[0] >= earliest_stamp_s]
                if len(fresh) >= processing.n_frames and self._camera_info is not None:
                    break
                left = deadline - time.monotonic()
                if left <= 0.0:
                    have = len(fresh)
                    camera_info = "있음" if self._camera_info is not None else "없음"
                    raise FrameError(
                        f"{processing.frame_timeout_s:.1f}초 안에 영상 "
                        f"{processing.n_frames}장을 못 받음 (받은 장 {have}, "
                        f"camera_info {camera_info}). 카메라 드라이버와 토픽 이름을 확인"
                    )
                self._condition.wait(timeout=left)
            # 설정 뒤 첫 n_frames 장을 쓴다 (가장 빨리 답하려고).
            # 로봇은 서 있으므로 어느 장이든 같다
            chosen = fresh[: processing.n_frames]
            camera_info = self._camera_info
        return self._build(chosen, camera_info)

    def latest(self) -> tuple[FrameBundle, bool] | None:
        """가장 새 컬러·깊이 한 장으로 묶음을 바로 만든다 (기다리지 않음, 12-02 추가).

        [호출] node.py 의 실시간 검출 타이머 (/vision/live_image)
        [반환] (FrameBundle, TF 를 찾았는지). 영상이나 camera_info 가 아직 없으면 None
        [주의] 깊이는 한 장이라 서비스(grab, n_frames 장 중앙값)보다 거칠다. 보기용이다.
               TF 는 가장 최근 값을 LIVE_TF_TIMEOUT_S 까지만 기다리고, 못 찾으면 base = 카메라
               좌표(단위 변환)로 둔다. 마커와 구멍은 같은 좌표에서 재고 다시 투영하므로 그림은 맞다.
        [예외] FrameError: 크기나 camera_info 가 틀릴 때 (grab 과 같은 검사)
        """
        with self._condition:
            if not self._pairs or self._camera_info is None:
                return None
            chosen = [self._pairs[-1]]
            camera_info = self._camera_info
        bundle = self._build(chosen, camera_info, live=True)
        return bundle, self._live_tf_ok

    def latest_color(self) -> tuple[float, np.ndarray, str] | None:
        """가장 새 컬러 한 장만 바로 돌려준다 (깊이·TF 없이, 12-02 추가).

        [호출] node.py 의 실시간 영상 타이머 (/vision/live_image, live_view_fps)
        [반환] (시각 s, BGR (H, W, 3) uint8, 카메라 좌표계 이름). 아직 한 장도 없으면 None
        [예외] FrameError: 지원하지 않는 인코딩 (image_to_array)
        """
        with self._condition:
            if not self._pairs:
                return None
            stamp, color_msg, _ = self._pairs[-1]
        return stamp, image_to_array(color_msg), color_msg.header.frame_id

    def _build(
        self,
        chosen: list[tuple[float, Image, Image]],
        camera_info: CameraInfo,
        live: bool = False,
    ) -> FrameBundle:
        """고른 묶음들을 FrameBundle 하나로 합친다. [호출] grab(), latest() (live=True)

        [인자] live: True 면 TF 를 짧게 기다리고, 못 찾으면 예외 대신 단위 변환을 쓴다
                     (결과는 self._live_tf_ok)
        """
        config = self._config
        last_stamp, last_color, _ = chosen[-1]
        color = image_to_array(last_color)
        depths = []
        for _, _, depth_msg in chosen:
            depth_array = image_to_array(depth_msg)
            depths.append(depth_to_m(depth_array, depth_msg.encoding, config.depth_unit_m))
        depth = median_depth(depths)
        if config.depth_offset_m != 0.0:
            # 읽은 깊이 − 치우침 = 실제 거리 (vision.yaml camera.depth_offset_mm)
            depth = depth - np.float32(config.depth_offset_m)
        if color.shape[:2] != depth.shape:
            raise FrameError(
                f"컬러 {color.shape[1]}×{color.shape[0]} 와 깊이 {depth.shape[1]}×{depth.shape[0]} "
                "크기가 다름 (align_depth 가 켜졌는지 확인)"
            )
        if (int(camera_info.width), int(camera_info.height)) != (color.shape[1], color.shape[0]):
            raise FrameError("camera_info 크기가 컬러 영상과 다름 (info_topic 이 컬러 것인지 확인)")
        try:
            intrinsics = Intrinsics.from_camera_matrix(
                list(camera_info.k), camera_info.width, camera_info.height, list(camera_info.d)
            )
        except ValueError as error:
            raise FrameError(f"camera_info 오류: {error}") from None

        frame_id = last_color.header.frame_id
        if live:
            return self._live_bundle(color, depth, intrinsics, last_stamp, frame_id)
        try:
            transform_stamped = self.tf_buffer.lookup_transform(
                config.base_frame,
                frame_id,
                Time(nanoseconds=int(round(last_stamp * 1e9))),
                timeout=Duration(seconds=config.processing.tf_timeout_s),
            )
        except TransformException as error:
            raise FrameError(
                f"TF {config.base_frame} ← {frame_id} 를 못 찾음 ({error}). "
                "Hand-Eye 정적 TF, flange TF, 로봇 상태(/joint_states) 발행을 확인"
            ) from None
        translation = transform_stamped.transform.translation
        rotation = transform_stamped.transform.rotation
        base_from_camera = RigidTransform.from_quaternion(
            (translation.x, translation.y, translation.z),
            (rotation.x, rotation.y, rotation.z, rotation.w),
        )
        return FrameBundle(
            color_bgr=color,
            depth_m=depth,
            intrinsics=intrinsics,
            base_from_camera=base_from_camera,
            stamp_s=last_stamp,
            camera_frame=frame_id,
        )

    def _live_bundle(
        self,
        color: np.ndarray,
        depth: np.ndarray,
        intrinsics: Intrinsics,
        stamp_s: float,
        frame_id: str,
    ) -> FrameBundle:
        """latest() 의 묶음: 가장 최근 TF, 못 찾으면 단위 변환 (self._live_tf_ok 에 적음)."""
        try:
            transform_stamped = self.tf_buffer.lookup_transform(
                self._config.base_frame,
                frame_id,
                Time(),  # 0 = 가장 최근 값
                timeout=Duration(seconds=LIVE_TF_TIMEOUT_S),
            )
            translation = transform_stamped.transform.translation
            rotation = transform_stamped.transform.rotation
            base_from_camera = RigidTransform.from_quaternion(
                (translation.x, translation.y, translation.z),
                (rotation.x, rotation.y, rotation.z, rotation.w),
            )
            self._live_tf_ok = True
        except TransformException:
            base_from_camera = RigidTransform.identity()
            self._live_tf_ok = False
        return FrameBundle(
            color_bgr=color,
            depth_m=depth,
            intrinsics=intrinsics,
            base_from_camera=base_from_camera,
            stamp_s=stamp_s,
            camera_frame=frame_id,
        )
