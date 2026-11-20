"""
==============================================================================
frame_source.py
컬러·깊이·camera_info 를 시각으로 맞춰 한 묶음으로 받고, 그 시각의 TF를 함께 구한다
(D08 2.2). node.py 와 함께 ROS 에 의존하는 두 파일 가운데 하나다.

위치는 로봇이 멈춘 뒤의 영상으로만 잰다 (D06 2.2). 그래서 영상을 계속 분석하지 않고,
서비스 요청이 왔을 때만 프레임을 모은다. 평소에는 콜백이 받은 메시지를 바로 버린다.

[연결]
  구독 (RealSense 드라이버 realsense2_camera → A)
    vision.yaml camera.color_topic  sensor_msgs/Image       best effort, depth 5
    vision.yaml camera.depth_topic  sensor_msgs/Image       best effort, depth 5
    vision.yaml camera.info_topic   sensor_msgs/CameraInfo  best effort, depth 5
    (토픽 이름은 미정이다. 실물에서 확인해 vision.yaml 에 적는다, D07 9절 5번)
    best effort 구독은 드라이버가 reliable 로 내든 best effort 로 내든 받을 수 있다.
  TF 조회
    base_link → (영상 header.frame_id = camera_color_optical_frame), 영상 시각 기준.
    base_link → 손목 끝 링크는 robot_state_publisher(B의 /joint_states)가,
    손목 끝 링크 → camera_link 는 node.py 의 정적 TF가, 그 아래는 드라이버가 낸다.
[순서] capture (요청 하나, D08 2.3)
         1) 요청 시각 + settle_time_s 뒤에 찍힌 프레임만 n_frames 장 모은다
         2) 깊이는 픽셀마다 중앙값을 쓴다 (0은 제외). 컬러는 마지막 장을 쓴다
         3) 마지막 프레임 시각의 TF를 조회한다
[설정] vision.yaml camera, processing(settle_time_s, n_frames, frame_timeout_s,
       tf_timeout_s, sync_slop_s), frames.base_frame
[근거] D08 2.2, 2.3, 3.1, D06 2.2, 결과 코드 206 (S1: 카메라·TF를 얻지 못함)
[!] capture 는 프레임과 TF를 기다리며 서비스 콜백을 막는다. 그동안 영상 콜백과 /tf
    콜백이 돌아야 하므로 node.py 는 다중 스레드 실행기를 쓰고, 영상 구독을 서비스와
    다른 콜백 묶음에 둔다. 단일 스레드 실행기로 돌리면 모든 요청이 206이 된다.
[설계서와의 차이] 없음 (frame_timeout_s, tf_timeout_s, sync_slop_s 는 vision.yaml 에 더한 키)
==============================================================================
"""

from __future__ import annotations

import threading
import time

# dataclass: 필드 선언만으로 __init__ 등을 만들어 주는 데코레이터.
from dataclasses import dataclass
from typing import Any

import message_filters
import numpy as np
from cv_bridge import CvBridge
from rclpy.callback_groups import CallbackGroup
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import CameraInfo, Image
from tf2_ros import Buffer, TransformException, TransformListener

from kitting_vision import geometry
from kitting_vision.config import VisionConfig
from kitting_vision.geometry import Intrinsics

#: 동기화기가 묶음을 맞추려고 토픽마다 쌓아 두는 메시지 수
_SYNC_QUEUE = 10


class CaptureError(Exception):
    """영상이나 TF를 얻지 못했을 때 낸다. node.py 는 206 NODE_TIMEOUT 으로 응답한다 (S1)."""


@dataclass
class Capture:
    """요청 하나에 쓸 영상 한 묶음."""

    #: 컬러 영상 (H, W, 3) uint8, BGR. 마지막 프레임
    bgr: np.ndarray
    #: 깊이 영상 (H, W) float32, m. n_frames 장의 픽셀별 중앙값. 0은 측정 실패
    depth_m: np.ndarray
    #: 카메라 내부 값 (컬러 camera_info)
    intr: Intrinsics
    #: 왜곡 계수 (camera_info 의 D). 마커 PnP에 쓴다
    dist: np.ndarray
    #: base_link 에서 본 광학 좌표계 (4×4). 마지막 프레임 시각의 TF
    t_base_cam: np.ndarray
    #: 마지막 프레임의 시각 (builtin_interfaces/Time). SlotStock.measured_at 에 쓴다
    stamp: Any
    #: 영상의 좌표계 이름. 디버그 영상의 header 에 쓴다
    frame_id: str


class FrameSource:
    """카메라 토픽을 구독하고, 요청이 오면 프레임 묶음과 TF를 모아 준다."""

    def __init__(self, node: Node, cfg: VisionConfig, callback_group: CallbackGroup) -> None:
        """구독과 TF 수신을 시작한다.

        [호출] node.py 가 시작할 때 한 번
        [인자] callback_group: 영상 콜백을 둘 묶음. 서비스 콜백과 달라야 한다 (머리말 [!])
        """
        self._node = node
        self._cfg = cfg
        #: sensor_msgs/Image ↔ numpy 변환기
        self._bridge = CvBridge()
        #: 영상 콜백과 capture 사이의 잠금과 알림.
        #: Condition: 다른 스레드가 notify 할 때까지 기다릴 수 있는 잠금이다
        self._cond = threading.Condition()
        #: 모으는 중인 (컬러, 깊이, camera_info) 묶음
        self._bundles: list[tuple[Image, Image, CameraInfo]] = []
        #: 이 시각(ns) 뒤에 찍힌 프레임만 모은다. None 이면 모으지 않고 버린다
        self._after_ns: int | None = None
        #: 마지막으로 묶음을 받은 시각 (time.monotonic, s). 한 번도 못 받았으면 None
        self._last_seen: float | None = None

        #: TF 버퍼와 수신기. 수신기는 이 노드에 /tf 구독을 자기 콜백 묶음으로 만든다.
        #: [주의] spin_thread=True 는 쓰지 않는다. 같은 노드를 실행기 두 곳에 넣게 되어
        #:        한쪽 실행기가 노드를 잃는다
        self._tf_buffer = Buffer()
        self._tf_listener = TransformListener(self._tf_buffer, node, spin_thread=False)

        # TODO(A): [실측 필요] 토픽 이름은 드라이버 버전마다 다르다. 실물에서 ros2 topic list 로
        #          확인해 vision.yaml camera 를 고친다 (미정, D08 10절 3번)
        cam = cfg.camera
        subs = [
            message_filters.Subscriber(
                node,
                msg_type,
                topic,
                qos_profile=qos_profile_sensor_data,
                callback_group=callback_group,
            )
            for msg_type, topic in (
                (Image, cam.color_topic),
                (Image, cam.depth_topic),
                (CameraInfo, cam.info_topic),
            )
        ]
        #: 세 토픽의 시각이 sync_slop_s 안에서 맞는 것끼리 묶어 콜백을 부른다
        self._sync = message_filters.ApproximateTimeSynchronizer(
            subs, queue_size=_SYNC_QUEUE, slop=cfg.processing.sync_slop_s
        )
        self._sync.registerCallback(self._on_bundle)

    # ---------------- 영상 콜백 ----------------
    def _on_bundle(self, color: Image, depth: Image, info: CameraInfo) -> None:
        """시각이 맞는 세 메시지를 받는다.

        [호출] 동기화기가 묶음을 맞출 때마다 (카메라 프레임 속도, 제안 15 Hz)
        [주의] 요청이 없을 때는 받은 시각만 적고 버린다. 영상은 변환하지 않는다.
        """
        # with: 블록 동안 잠금을 잡고, 끝나면 자동으로 푼다.
        with self._cond:
            self._last_seen = time.monotonic()
            if self._after_ns is None:
                return
            if Time.from_msg(color.header.stamp).nanoseconds < self._after_ns:
                return  # settle_time 전에 찍힌 프레임 (로봇이 아직 흔들릴 수 있다)
            self._bundles.append((color, depth, info))
            self._cond.notify_all()

    # ---------------- 요청 하나의 영상 모으기 (D08 2.3) ----------------
    def capture(self, request_time: Time) -> Capture:
        """요청 시각 + settle_time_s 뒤의 프레임 n_frames 장과 그 시각의 TF를 모은다.

        [호출] node.py 의 서비스 콜백 (요청마다 한 번)
        [인자] request_time: 요청을 받은 시각 (노드 시계)
        [반환] Capture
        [예외] CaptureError — 프레임이나 TF를 제때 얻지 못함. node.py 가 206으로 응답한다
        """
        proc = self._cfg.processing
        after = request_time + Duration(seconds=proc.settle_time_s)
        deadline = time.monotonic() + proc.settle_time_s + proc.frame_timeout_s
        # 1) 프레임 모으기
        with self._cond:
            self._bundles = []
            self._after_ns = after.nanoseconds
            while len(self._bundles) < proc.n_frames:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._cond.wait(remaining)
            bundles = self._bundles[: proc.n_frames]
            self._bundles = []
            self._after_ns = None
            seen = self._last_seen
        if len(bundles) < proc.n_frames:
            hint = "카메라 토픽이 한 번도 오지 않았다" if seen is None else "프레임이 늦다"
            raise CaptureError(
                f"프레임 {proc.n_frames}장 중 {len(bundles)}장만 받음 ({hint}). "
                f"토픽: {self._cfg.camera.color_topic}, {self._cfg.camera.depth_topic}"
            )

        # 2) 깊이 중앙값, 마지막 컬러
        color_msg, _, info = bundles[-1]
        depth = geometry.median_depth([self._depth_to_m(d) for _, d, _ in bundles])
        bgr = self._bridge.imgmsg_to_cv2(color_msg, desired_encoding="bgr8")
        if depth.shape != bgr.shape[:2]:
            raise CaptureError(
                f"깊이 {depth.shape} 와 컬러 {bgr.shape[:2]} 의 크기가 다르다. "
                "드라이버의 align_depth 를 켰는지 확인한다 (D08 3.1)"
            )
        intr = Intrinsics(
            fx=float(info.k[0]),
            fy=float(info.k[4]),
            cx=float(info.k[2]),
            cy=float(info.k[5]),
            width=int(info.width),
            height=int(info.height),
        )
        if intr.fx <= 0 or intr.fy <= 0:
            raise CaptureError("camera_info 의 K가 비어 있다")

        # 3) 마지막 프레임 시각의 TF
        t_base_cam = self._lookup(color_msg.header.frame_id, color_msg.header.stamp)
        return Capture(
            bgr=bgr,
            depth_m=depth,
            intr=intr,
            dist=np.asarray(info.d, dtype=float),
            t_base_cam=t_base_cam,
            stamp=color_msg.header.stamp,
            frame_id=color_msg.header.frame_id,
        )

    def _depth_to_m(self, msg: Image) -> np.ndarray:
        """깊이 메시지를 m 단위 float32 로 바꾸고 깊이 치우침을 뺀다 (D13 6.4).

        [주의] 16UC1 은 값 1이 depth_unit_mm (기본 1 mm), 32FC1 은 m 로 본다.
               0(측정 실패)은 0으로 둔다. 치우침을 빼서 0 이하가 된 값도 실패로 본다.
        """
        raw = self._bridge.imgmsg_to_cv2(msg, desired_encoding="passthrough")
        if raw.dtype == np.uint16:
            depth = raw.astype(np.float32) * self._cfg.camera.depth_unit_m
        else:
            depth = np.nan_to_num(raw.astype(np.float32), nan=0.0, posinf=0.0, neginf=0.0)
        measured = depth > 0
        depth[measured] -= self._cfg.camera.depth_offset_m
        depth[depth < 0] = 0.0
        return depth

    def _lookup(self, camera_frame: str, stamp: Any) -> np.ndarray:
        """영상 시각의 base_link → 카메라 광학 좌표계 변환을 구한다 (D08 2.3의 3).

        [예외] CaptureError — tf_timeout_s 안에 TF를 얻지 못함 (206)
        """
        base = self._cfg.frames.base_frame
        try:
            tf = self._tf_buffer.lookup_transform(
                base,
                camera_frame,
                Time.from_msg(stamp),
                timeout=Duration(seconds=self._cfg.processing.tf_timeout_s),
            )
        except TransformException as e:
            raise CaptureError(f"TF {base} → {camera_frame} 를 얻지 못함: {e}") from e
        t, q = tf.transform.translation, tf.transform.rotation
        return geometry.transform_from_quat((t.x, t.y, t.z), (q.x, q.y, q.z, q.w))
