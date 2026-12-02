"""
==============================================================================
node.py (kitting_vision)
A 파트 비전 노드 kitting_vision 이다. 손목 카메라(D435) 영상으로 /vision/* 서비스 5개에 답한다.

[단계] 11-27 빈 틀 → 11-28 비전 다음 단계 (1 ~ 5단계를 모두 반영한 최종 모습)
       단계 번호는 11-27 안내(MakingRobot_vision_package_안내_1127.md) 3절 표의 순서다.
[하는 일]
  1) config_dir 의 설정 다섯 파일을 읽는다. 값이 틀리면 시작하지 않는다.
  2) codes.py 의 숫자가 kitting_interfaces 메시지 상수와 같은지 맞춰 본다. 다르면 시작하지 않는다.
  3) 실측 전 값(Hand-Eye, 색 범위, cell.yaml)을 시작 로그에 경고로 알린다.
  4) hand_eye.yaml 값이 있으면 parent_frame → child_frame 정적 TF 를 발행한다 (D06 2.2).
  5) 컬러·깊이·camera_info 를 구독한다 (frame_source.FrameSource).
  6) /vision/* 서비스 5개를 연다. 요청마다 (D08 2.3)
       영상 묶음 받기(grab) → 색 나누기(label_image) → 판정 모듈 → 응답 채우기 → debug_image
[연결] 제공 (모두 A → C, D07 6.1. fake_vision 과 같은 이름과 타입)
  srv /vision/check_calibration  kitting_interfaces/srv/CheckCalibration   (2단계)
  srv /vision/detect_block       kitting_interfaces/srv/DetectBlock        (3단계)
  srv /vision/estimate_stock     kitting_interfaces/srv/EstimateStock      (3단계)
  srv /vision/locate_box         kitting_interfaces/srv/LocateBox          (4단계)
  srv /vision/inspect_box        kitting_interfaces/srv/InspectBox         (5단계)
  pub /vision/debug_image        sensor_msgs/Image (bgr8, 개발용. C·D 는 쓰지 않음)
  pub /vision/live_image         sensor_msgs/Image (bgr8, 대시보드 [실시간 검출] 보기용, 12-02 추가.
                                 영상 live_view_fps 장/s, 검출 live_view_hz. live_view.py)
  tf_static  <parent_frame> → <child_frame>   hand_eye.yaml 값이 있을 때만 (flange → camera_link)
  구독 (vision.yaml camera.*_topic) 컬러, 정렬된 깊이, camera_info, /tf, /tf_static
[설정] 파라미터 config_dir: kitting_bringup/config 폴더
       (default: "" → 설치된 kitting_bringup 의 config)
[사용] ros2 run kitting_vision vision
       (보통은 ros2 launch kitting_bringup kitting.launch.py mode:=real)
       하나씩 확인:  ros2 service call /vision/check_calibration \
                         kitting_interfaces/srv/CheckCalibration
       결과 그림:    ros2 run rqt_image_view rqt_image_view /vision/debug_image
       실시간 검출:  ros2 run rqt_image_view rqt_image_view /vision/live_image
[근거] D08 2절, D08 5절, D07 6.1, D06 2.2·9.3, hand_eye.yaml [실측 필요]
[!] fake_vision 과 함께 띄우지 않는다. 서비스 이름이 같다 (D06 9.3).
    launch 는 mode:=real 에서만 이 노드를 띄운다.
[!] 서비스 콜백은 영상을 기다리는 동안 멈춰 있다(grab). 그동안 영상·TF 콜백이 돌아야 하므로
    MultiThreadedExecutor 를 쓰고, 콜백 그룹을 셋으로 나눈다.
      서비스 그룹 (MutuallyExclusive): 서비스는 한 번에 하나만 (카메라가 하나라서)
      영상 그룹   (Reentrant):         컬러·깊이·camera_info 구독
      노드 기본 그룹:                  /tf, /tf_static 구독 (TransformListener)
      실시간 검출 그룹 (MutuallyExclusive, 12-02 추가): live_image 검출 타이머
      실시간 영상 그룹 (MutuallyExclusive, 12-02 추가): live_image 영상 타이머
[주의] 판정 모듈(marker·stock·inspector)이 rclpy 를 모르므로, 결과 코드 숫자는 codes.py 에 있다.
       이 파일이 시작할 때 메시지 상수와 맞춰 본다 (2번).
[단계별 콜백]
  1단계  _grab (frame_source 로 영상 묶음 받기), 영상·TF 실패는 206
  2단계  _on_check_calibration  (marker.check_calibration)
  3단계  _on_detect_block, _on_estimate_stock  (color_segmentation, block_analyzer, stock)
  4단계  _on_locate_box  (marker.locate_box)
  5단계  _on_inspect_box  (inspector.inspect_box). 지그 LocateBox 결과를 _box_reference 에
         기억해 두고 상자 움직임을 비교한다
[설계서와의 차이]
  - 영상이나 TF 를 제때 못 받으면 206 NODE_TIMEOUT 으로 답한다
    (D07 3절 X1 과 같은 뜻, 새 코드 없음).
  - cell.yaml 에 그 서비스가 쓸 실측 값(자리, 기준 마커)이 없으면 206 으로 답한다
    (11-27 빈 틀과 같음).
  - LocateBox 는 구멍마다 occupied 만 알려 주고 OK 로 답한다. LocateBox 요청에 주문 구멍이 없어
    '주문할 구멍이 차 있음(T6)'은 C 가 holes 의 occupied 로 정한다
    (D08 5.4의 4, HoleTarget.msg 주석).
  - InspectBox 를 LocateBox(지그) 없이 부르면 상자 움직임 비교 없이 검사하고 경고 로그를 남긴다.
  - vision.yaml calibration.check_enabled 가 false 면 CheckCalibration 에 영상을 받지 않고 바로
    OK 로 답한다 ("건너뜀" 로그). [이력] 12-02 문강호 기준 마커가 떨어져 다시 재기 전까지
  - /vision/live_image (12-02 문강호 추가, D08 에 없음): 서비스 요청과 따로 도는 보기용 영상.
    검출 타이머(live_view_hz)가 최신 한 장에서 색 블록 상자·상자 구멍 경계·기준 마커를 찾아
    표시판을 만들고, 영상 타이머(live_view_fps)가 새 컬러 장마다 그 표시판을 얹어 발행한다.
    그래서 대시보드에는 끊김 없는 영상 위에 표시가 live_view_hz 로 새로 고쳐진다.
    보는 화면이 없으면(구독자 0) 둘 다 쉬고, 서비스를 처리하는 동안은 검출만 쉰다.
    서비스가 끝나면 그 판정 그림을 LIVE_HOLD_S 동안 같은 토픽으로 보여 준다
    (대시보드 한 화면에서 실시간 검출과 판정 그림을 모두 본다).
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  np: 배열 계산 패키지 NumPy 를 부르는 관례 별명 (import numpy as np)
  (H, W), (N, 3): 배열 모양. H 세로 픽셀 수, W 가로 픽셀 수, N·M 개수, 3 은 x·y·z 세 성분
  ascontiguousarray: 칸이 메모리에 빈틈없이 이어진(contiguous) 배열로 만든다
  x, y, z: 3차원 좌표 성분 (m). 어느 좌표계인지는 변수 이름이나 주석에 적었다
  qx, qy, qz, qw (xyzw): 쿼터니언(quaternion, 사원수) 성분. 회전을 숫자 4개로, w 가 실수부
  tx, ty, tz: 이동(translation) 성분 (m)
  yaw: z 축(위쪽) 둘레 회전각 (rad). 위에서 내려다볼 때 반시계 방향이 +
  BGR, RGB: 픽셀 색을 담는 순서. BGR 파랑·초록·빨강(OpenCV 기본), RGB 빨강·초록·파랑
  rclpy: ROS 2 의 Python 클라이언트 라이브러리 (ROS Client Library for Python)
  msg: ROS 메시지 (kitting_interfaces/msg 폴더 이름에 맞춤). .msg 는 메시지 정의 파일
  srv: ROS 서비스 정의 (요청·응답 한 쌍). 콜백은 관례대로 request, response 로 받는다
  TF: ROS 2 의 좌표 변환(transform) 체계. 좌표계 사이 자세를 /tf, /tf_static 으로 나눈다
  sec, nanosec: ROS 시각 메시지(builtin_interfaces/Time)의 초, 나노초 필드
  is_bigendian: 여러 바이트 숫자를 큰 자리 바이트부터 적었는지 (big-endian). 0 이면 작은 자리부터
  ID, _id: 식별 번호(identifier). 예: slot_id 자리 이름(S1 등), frame_id 좌표계 이름
  이름 끝 단위: _m 미터, _mm 밀리미터, _rad 라디안, _deg 도, _s 초
  공유 yaml 키를 따른 짧은 이름: quat 쿼터니언
  _: 받기만 하고 쓰지 않는 값 자리 (Python 관례)
  args: 명령줄 인자(arguments) 목록. ROS 2 노드 main 의 관례 이름으로, rclpy.init 에 넘긴다
==============================================================================
"""

from __future__ import annotations

import array
import math
import os
import time

import numpy as np
import rclpy
from ament_index_python.packages import get_package_share_directory
from builtin_interfaces.msg import Time as TimeMsg
from geometry_msgs.msg import Pose, TransformStamped
from rclpy.callback_groups import MutuallyExclusiveCallbackGroup, ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from sensor_msgs.msg import Image
from tf2_ros import StaticTransformBroadcaster

from kitting_interfaces.msg import HoleInspection, HoleTarget, ResultCode, SlotStock
from kitting_interfaces.srv import (
    CheckCalibration,
    DetectBlock,
    EstimateStock,
    InspectBox,
    LocateBox,
)
from kitting_vision import (
    codes,
    color_segmentation,
    debug_view,
    inspector,
    live_view,
    marker,
    stock,
)
from kitting_vision.config import VisionConfig, VisionConfigError, load_vision_config
from kitting_vision.frame_source import FrameError, FrameSource
from kitting_vision.geometry import FrameBundle, PlanarPose, wrap_half_pi

#: 노드 이름 (README 6절 이름 규칙, D06 9.1)
NODE_NAME = "kitting_vision"
#: config_dir 파라미터가 비었을 때 설정을 찾는 패키지
BRINGUP_PACKAGE = "kitting_bringup"
#: 영상·TF 를 못 받았을 때의 결과 코드 (X1: 노드 무응답·카메라 통신 오류)
FRAME_FAIL_CODE = ResultCode.NODE_TIMEOUT
#: SlotStock.source 값 (EstimateStock 은 늘 scan, SlotStock.msg)
STOCK_SOURCE = "scan"
#: debug_image 발행 큐 길이 (마지막 한 장만 의미 있음)
DEBUG_QUEUE = 1
#: 응답 시간이 이보다 길면 경고 로그 (s). C 의 시간 제한 5초보다 넉넉히 작게 (제안)
SLOW_RESPONSE_WARNING_S = 3.0
#: 실시간 검출 그림 토픽 (12-02 추가, 대시보드 dashboard.yaml realsense_live_topic 과 같게)
LIVE_TOPIC = "/vision/live_image"
#: 서비스 판정 그림을 실시간 토픽에 붙잡아 두는 시간 (s, 제안)
LIVE_HOLD_S = 2.0
#: 서비스 처리 중 표시가 이 시간 넘게 남아 있으면 무시한다 (s). 예외로 표시가 안 지워져도
#: 실시간 그림이 멈춰 있지 않게 한다 (제안)
LIVE_BUSY_STALE_S = 10.0
#: 실시간 그림 실패 경고를 다시 남기는 간격 (s). 매 주기 같은 경고로 로그가 덮이지 않게 한다
LIVE_WARN_INTERVAL_S = 10.0


def to_pose_msg(pose: PlanarPose) -> Pose:
    """PlanarPose → geometry_msgs/Pose (base_link, 위치 m, 방향은 z 축 회전 yaw 하나)."""
    msg = Pose()
    msg.position.x = float(pose.x)
    msg.position.y = float(pose.y)
    msg.position.z = float(pose.z)
    qx, qy, qz, qw = pose.quaternion_xyzw()
    msg.orientation.x = float(qx)
    msg.orientation.y = float(qy)
    msg.orientation.z = float(qz)
    msg.orientation.w = float(qw)
    return msg


def to_time_msg(stamp_s: float) -> TimeMsg:
    """초(float) → builtin_interfaces/Time."""
    # divmod: 몫(초)과 나머지(나노초)를 한 번에 구한다.
    # 반올림으로 나노초가 10억이 되는 경우도 초로 맞게 넘어간다
    sec, nanosec = divmod(int(round(stamp_s * 1e9)), 1_000_000_000)
    return TimeMsg(sec=sec, nanosec=nanosec)


def _to_uint8(value: int) -> int:
    """uint8 필드에 넣을 값 (0 ~ 255 로 자름)."""
    return max(0, min(255, int(value)))


class KittingVision(Node):
    """비전 서비스 5개를 제공하는 노드."""

    def __init__(self) -> None:
        """
        [예외] VisionConfigError: 설정 파일이 없거나 값이 틀리거나, codes.py 와 메시지 상수가
               다르면 노드를 시작하지 않는다. 이유는 fatal 로그에 남긴다.
        """
        super().__init__(NODE_NAME)

        # ---------------- 1) 설정 읽기 (D08 2.1) ----------------
        #: 설정 폴더. 비우면 설치된 kitting_bringup 의 config 를 쓴다 (default: "")
        self.declare_parameter("config_dir", "")
        config_dir = self.get_parameter("config_dir").get_parameter_value().string_value
        if not config_dir:
            # ros2 run 으로 혼자 띄울 때를 위해 kitting_bringup 설치 폴더에서 찾는다.
            config_dir = os.path.join(get_package_share_directory(BRINGUP_PACKAGE), "config")
        try:
            #: 설정 (읽기 전용). 값을 바꾸면 노드를 다시 켠다
            self.config: VisionConfig = load_vision_config(config_dir)
        except VisionConfigError as error:
            self.get_logger().fatal(f"[VISION] 설정 오류로 시작하지 않습니다: {error}")
            raise

        # ---------------- 2) 결과 코드 숫자 맞춰 보기 ----------------
        wrong = codes.check_against_interfaces(
            {"ResultCode": ResultCode, "SlotStock": SlotStock, "HoleInspection": HoleInspection}
        )
        if wrong:
            error_message = "codes.py 와 kitting_interfaces 상수가 다릅니다: " + "; ".join(wrong)
            self.get_logger().fatal(f"[VISION] {error_message}")
            raise VisionConfigError(error_message)

        # ---------------- 3) 실측 전 값 알림 ----------------
        for reason in self.config.not_ready():
            self.get_logger().warn(f"[VISION] 실측 전: {reason}")

        # ---------------- 4) Hand-Eye 정적 TF (D06 2.2) ----------------
        #: 정적 TF 발행기. /tf_static 은 한 번 보내면 나중에 붙는 노드도 받는다
        self._static_tf_broadcaster = StaticTransformBroadcaster(self)
        self._publish_hand_eye()

        # ---------------- 5) 영상 구독 (D08 2.3) ----------------
        #: 서비스 콜백 그룹. 서비스는 한 번에 하나만 처리한다 (카메라 하나, [!] 참고)
        self._service_group = MutuallyExclusiveCallbackGroup()
        #: 영상 콜백 그룹. 서비스가 grab() 으로 기다리는 동안에도 영상이 들어온다
        self._image_group = ReentrantCallbackGroup()
        #: 영상 묶음 공급원
        self._frames = FrameSource(self, self.config, self._image_group)
        #: 지그에서 잰 상자 (LocateBox jig 결과). InspectBox 가 움직임 비교에 쓴다 (D08 5.4의 5)
        self._box_reference: inspector.BoxReference | None = None

        #: 판정 그림 발행기. vision.yaml processing.publish_debug_image 가 false 면 None
        self._debug_publisher = None
        if self.config.processing.publish_debug_image:
            self._debug_publisher = self.create_publisher(Image, "/vision/debug_image", DEBUG_QUEUE)

        # ---------------- 5-1) 실시간 검출 그림 (12-02 추가) ----------------
        #: 서비스를 처리하기 시작한 시각 (time.monotonic). 처리 중이 아니면 None
        self._service_started: float | None = None
        #: 이 시각(time.monotonic)까지는 실시간 그림 대신 판정 그림을 둔다
        self._live_hold_until = 0.0
        #: 마지막으로 실시간 그림 경고를 남긴 시각 (time.monotonic)
        self._live_warned_at = -LIVE_WARN_INTERVAL_S
        #: 마지막 검출 표시판 (live_view.LiveOverlay). 검출 타이머가 바꾸고 영상 타이머가 읽는다.
        #: 통째로 바꿔 끼우므로 잠금이 필요 없다
        self._live_overlay: live_view.LiveOverlay | None = None
        #: 마지막으로 발행한 컬러 장의 시각 (s). 같은 장을 두 번 보내지 않는다
        self._live_sent_stamp: float | None = None
        #: 실시간 그림 발행기. vision.yaml processing.live_view_hz 가 0 이면 None
        self._live_publisher = None
        live_hz = self.config.processing.live_view_hz
        live_fps = self.config.processing.live_view_fps
        if live_hz > 0.0:
            self._live_publisher = self.create_publisher(Image, LIVE_TOPIC, DEBUG_QUEUE)
            # 검출(느림)과 영상(빠름)을 다른 그룹에 두어, 검출 중에도 영상이 나가게 한다
            self.create_timer(
                1.0 / live_hz,
                self._on_live_detect,
                callback_group=MutuallyExclusiveCallbackGroup(),
            )
            self.create_timer(
                1.0 / live_fps,
                self._on_live_frame,
                callback_group=MutuallyExclusiveCallbackGroup(),
            )

        # ---------------- 6) 서비스 서버 (D07 6.1) ----------------
        group = self._service_group
        self.create_service(
            CheckCalibration,
            "/vision/check_calibration",
            self._on_check_calibration,
            callback_group=group,
        )
        self.create_service(
            DetectBlock, "/vision/detect_block", self._on_detect_block, callback_group=group
        )
        self.create_service(
            EstimateStock, "/vision/estimate_stock", self._on_estimate_stock, callback_group=group
        )
        self.create_service(
            LocateBox, "/vision/locate_box", self._on_locate_box, callback_group=group
        )
        self.create_service(
            InspectBox, "/vision/inspect_box", self._on_inspect_box, callback_group=group
        )

        self.get_logger().info(
            f"[VISION] kitting_vision 시작 (설정: {config_dir}, 영상: {self.config.topics.color}, "
            f"debug_image: {'켬' if self._debug_publisher else '끔'}, "
            f"live_image: "
            f"{f'영상 {live_fps:g} 장/s, 검출 {live_hz:g} Hz' if self._live_publisher else '끔'})"
        )

    # ---------------- 정적 TF ----------------

    def _publish_hand_eye(self) -> None:
        """hand_eye.yaml 값으로 parent_frame → child_frame 정적 TF 를 한 번 발행한다.

        [호출] __init__ 에서 한 번
        [주의] 값이 null(보정 전)이면 발행하지 않는다. 틀린 위치로 로봇이 움직이지 않게
               하려는 것이다 (hand_eye.yaml [실측 필요]). 경고는 not_ready() 가 이미 냈다.
               이때는 TF 를 못 찾아 모든 서비스가 206 으로 답한다.
        """
        hand_eye = self.config.hand_eye
        if not hand_eye.ready:
            return
        transform = TransformStamped()
        transform.header.stamp = self.get_clock().now().to_msg()
        transform.header.frame_id = hand_eye.parent_frame
        transform.child_frame_id = hand_eye.child_frame
        tx, ty, tz = hand_eye.translation_m  # type: ignore[misc]
        transform.transform.translation.x = tx
        transform.transform.translation.y = ty
        transform.transform.translation.z = tz
        qx, qy, qz, qw = hand_eye.rotation_quat_xyzw  # type: ignore[misc]
        transform.transform.rotation.x = qx
        transform.transform.rotation.y = qy
        transform.transform.rotation.z = qz
        transform.transform.rotation.w = qw
        self._static_tf_broadcaster.sendTransform(transform)
        self.get_logger().info(
            f"[VISION] Hand-Eye 정적 TF 발행: {hand_eye.parent_frame} → {hand_eye.child_frame} "
            f"(보정 {hand_eye.measured_on or '날짜 없음'})"
        )

    # ---------------- 공통 ----------------

    def _grab(self, service: str) -> FrameBundle | None:
        """요청 하나에 쓸 영상 묶음을 받는다 (D08 2.3의 1 ~ 3).

        [호출] 서비스 콜백 다섯 개의 처음
        [반환] FrameBundle. 영상·camera_info·TF 를 제때 못 받으면 None (호출한 쪽이 206 으로 답함)
        """
        now_s = self.get_clock().now().nanoseconds * 1e-9
        self._service_started = time.monotonic()  # 실시간 검출은 쉰다 (_on_live_detect)
        try:
            return self._frames.grab(now_s)
        except FrameError as error:
            self._service_started = None
            last = self._frames.last_stamp()
            age = f"{now_s - last:.1f}초 전" if last is not None else "한 장도 없음"
            self.get_logger().error(
                f"[VISION] {service}: 영상 묶음 실패로 {FRAME_FAIL_CODE} 응답. {error} "
                f"(마지막 영상 {age})"
            )
            return None

    def _finish(self, service: str, code: int, detail: str, started: float, image=None) -> None:
        """응답 로그를 남기고 debug_image 를 발행한다.

        [호출] 서비스 콜백 다섯 개의 끝
        [인자] code: 응답 코드, detail: 판정 설명 (판정 모듈의 detail), started: time.monotonic()
               image: 그림 (FrameBundle, 그림 함수) 짝. 없으면 발행하지 않음
        """
        self._service_started = None
        took = time.monotonic() - started
        text = f"[VISION] {service}: 코드 {code}, {took:.2f}초. {detail}"
        if code == codes.OK:
            self.get_logger().info(text)
        else:
            self.get_logger().warn(text)
        if took > SLOW_RESPONSE_WARNING_S:
            self.get_logger().warn(
                f"[VISION] {service}: 응답이 {took:.1f}초 걸림 (C 시간 제한 5초)"
            )
        if image is not None:
            self._publish_debug(*image)

    def _publish_debug(self, bundle: FrameBundle, draw) -> None:
        """판정 그림을 /vision/debug_image 로 발행한다.

        [인자] draw: 인자 없이 부르면 BGR 영상 (H, W, 3) 을 돌려주는 함수
        [주의] 그림 오류는 서비스 응답에 영향을 주지 않는다 (경고 로그만).
               실시간 그림을 보는 화면이 있으면 같은 그림을 /vision/live_image 에도
               LIVE_HOLD_S 동안 보여 준다 (12-02 추가)
        """
        live = (
            self._live_publisher is not None
            and self._live_publisher.get_subscription_count() > 0
        )
        if self._debug_publisher is None and not live:
            return
        try:
            image = np.ascontiguousarray(draw())
        except Exception as error:  # 그림 실패로 서비스가 죽지 않게 모든 예외를 잡는다
            self.get_logger().warn(f"[VISION] debug_image 그리기 실패: {error}")
            return
        msg = self._image_msg(image, bundle.stamp_s, bundle.camera_frame)
        if self._debug_publisher is not None:
            self._debug_publisher.publish(msg)
        if live:
            self._live_hold_until = time.monotonic() + LIVE_HOLD_S
            self._live_publisher.publish(msg)

    def _image_msg(self, image: np.ndarray, stamp_s: float, frame_id: str) -> Image:
        """BGR 영상 (H, W, 3) → sensor_msgs/Image (bgr8). 시각과 좌표계는 그 영상의 것."""
        msg = Image()
        msg.header.stamp = to_time_msg(stamp_s)
        msg.header.frame_id = frame_id
        msg.height, msg.width = int(image.shape[0]), int(image.shape[1])
        msg.encoding = "bgr8"
        msg.is_bigendian = 0
        msg.step = int(image.shape[1]) * 3
        # array.array 로 넣는다. bytes 를 그대로 넣으면 rclpy 가 원소 270만 개를
        # 하나씩 검사해 느리다
        msg.data = array.array("B", image.tobytes())
        return msg

    # ---------------- 실시간 검출 그림 (12-02 추가) ----------------

    def _live_watched(self) -> bool:
        """실시간 그림을 보는 화면이 있는지 (구독자 1 이상). 없으면 두 타이머 모두 쉰다."""
        publisher = self._live_publisher
        return publisher is not None and publisher.get_subscription_count() > 0

    def _live_warn(self, now: float, what: str, error: Exception) -> None:
        """실시간 그림 경고. LIVE_WARN_INTERVAL_S 에 한 번만 남긴다 (로그가 덮이지 않게)."""
        if now - self._live_warned_at >= LIVE_WARN_INTERVAL_S:
            self._live_warned_at = now
            self.get_logger().warn(f"[VISION] live_image {what} 실패: {error}")

    def _on_live_detect(self) -> None:
        """최신 한 장에서 검출 표시판을 새로 만든다 (느린 단계).

        [호출] live_view_hz 타이머 (실시간 검출 그룹)
        [순서] 보는 화면이 없거나 서비스 처리 중이면 쉰다
               → frame_source.latest() → live_view.build_overlay → self._live_overlay 교체
        [주의] 실패해도 서비스에는 영향이 없다. 영상은 영상 타이머가 계속 보낸다.
        """
        if not self._live_watched():
            return
        now = time.monotonic()
        busy = self._service_started is not None and now - self._service_started < LIVE_BUSY_STALE_S
        if busy:
            return
        try:
            latest = self._frames.latest()
            if latest is None:
                return
            bundle, tf_ok = latest
            self._live_overlay = live_view.build_overlay(bundle, self.config, tf_ok)
        except Exception as error:  # 보기용 그림이라 어떤 오류도 노드를 멈추지 않게 한다
            self._live_warn(now, "검출", error)

    def _on_live_frame(self) -> None:
        """새 컬러 장에 마지막 검출 표시판을 얹어 /vision/live_image 로 발행한다 (빠른 단계).

        [호출] live_view_fps 타이머 (실시간 영상 그룹)
        [순서] 보는 화면이 없거나 판정 그림을 붙잡아 두는 중이면 쉰다
               → frame_source.latest_color() → 이미 보낸 장이면 건너뜀
               → live_view.compose → 발행
        [주의] 서비스 처리 중에도 영상은 계속 보낸다 (표시판만 그대로).
               표시판이 오래되면 compose 가 얹지 않는다 (live_view.STALE_OVERLAY_S).
        """
        if not self._live_watched():
            return
        now = time.monotonic()
        if now < self._live_hold_until:
            return
        try:
            latest = self._frames.latest_color()
            if latest is None:
                return
            stamp_s, color, frame_id = latest
            if stamp_s == self._live_sent_stamp:
                return
            processing = self.config.processing
            image = live_view.compose(
                color,
                stamp_s,
                self._live_overlay,
                processing.live_view_fps,
                processing.live_view_hz,
            )
            self._live_publisher.publish(
                self._image_msg(np.ascontiguousarray(image), stamp_s, frame_id)
            )
            self._live_sent_stamp = stamp_s
        except Exception as error:  # 보기용 그림이라 어떤 오류도 노드를 멈추지 않게 한다
            self._live_warn(now, "영상", error)

    # ---------------- 00 자가 점검 (D08 5.1, 2단계) ----------------

    def _on_check_calibration(
        self, request: CheckCalibration.Request, response: CheckCalibration.Response
    ) -> CheckCalibration.Response:
        """기준 마커로 Hand-Eye 오차를 잰다.

        [호출] C 가 00 자가 점검에서 BOX_VIEW 로 보낸 뒤 한 번 (CheckCalibration.srv [순서])
        [반환] OK / 211 CALIBRATION_ERROR (기준 넘음, 마커 못 찾음) /
               206 (영상 실패, 기준 위치 null)
               점검을 끈 때(vision.yaml calibration.check_enabled: false)는 영상 없이 OK
               (12-02 추가)
        """
        started = time.monotonic()
        if not self.config.calibration.check_enabled:
            # 영상을 기다리지 않는다. 오차 두 값은 0 으로 남는다 (marker.skipped_calibration)
            skipped = marker.skipped_calibration()
            response.code = skipped.code
            self._finish("check_calibration", skipped.code, skipped.detail, started)
            return response
        bundle = self._grab("check_calibration")
        if bundle is None:
            response.code = FRAME_FAIL_CODE
            return response
        result = marker.check_calibration(bundle, self.config)
        response.code = result.code
        response.position_error_mm = float(result.position_error_m * 1000.0)
        response.angle_error_deg = float(math.degrees(result.angle_error_rad))
        self._finish(
            "check_calibration",
            result.code,
            result.detail,
            started,
            (bundle, lambda: debug_view.draw_calibration(bundle, result)),
        )
        return response

    # ---------------- 05 자리 관찰 (D08 5.2, 3단계) ----------------

    def _on_detect_block(
        self, request: DetectBlock.Request, response: DetectBlock.Response
    ) -> DetectBlock.Response:
        """자리 위 0.3 m 에서 다시 보고 집을 블록 하나를 고른다.

        [호출] C 가 GoPose(SLOT_VIEW_Sn) 뒤, 그리고 집은 뒤 재관찰 (DetectBlock.srv [순서])
        [반환] D08 5.2 판정 순서 101 → 301 → 101 → 201 → 102 → OK. 영상 실패·자리 값 null 은 206
        [주의] OK 가 아니어도 찾은 블록이 있으면 가장 높은 블록의 자세·높이를 채운다 (기록용).
               C 는 OK 일 때만 top_pose 를 Pick 에 넘긴다.
        """
        started = time.monotonic()
        detection = response.detection
        # 요청 값은 응답에 그대로 돌려준다 (BlockDetection.msg)
        detection.slot_id = request.slot_id
        detection.expected_item = request.expected_item
        detection.found = False
        bundle = self._grab("detect_block")
        if bundle is None:
            response.code = FRAME_FAIL_CODE
            return response
        labels = color_segmentation.label_image(bundle.color_bgr, self.config.colors)
        result = stock.detect_block(
            bundle, labels, self.config, request.slot_id, request.expected_item
        )
        response.code = result.code
        detection.found = bool(result.found)
        detection.matches = bool(result.matches)
        detection.detected_item = result.detected_item
        detection.count_estimate = _to_uint8(result.count_estimate)
        shown = result.chosen
        if shown is None and result.view is not None:
            known = [block for block in result.view.blocks if block.item_code]
            shown = max(known, key=lambda block: block.pose.z) if known else None
        if shown is not None:
            detection.top_pose = to_pose_msg(shown.pose)
            detection.grasp_yaw = float(wrap_half_pi(shown.pose.yaw))
            detection.top_height = float(shown.pose.z)
            detection.graspable = bool(shown.graspable and result.chosen is not None)
            detection.confidence = float(min(1.0, max(0.0, shown.confidence)))
        self._finish(
            "detect_block",
            result.code,
            f"{request.slot_id} ({request.expected_item}) {result.detail}",
            started,
            (bundle, lambda: debug_view.draw_detect(bundle, self.config, request.slot_id, result)),
        )
        return response

    # ---------------- 재고 측정 (D08 5.3, 3단계) ----------------

    def _on_estimate_stock(
        self, request: EstimateStock.Request, response: EstimateStock.Response
    ) -> EstimateStock.Response:
        """관찰 자세 하나에서 보이는 자리들의 재고를 잰다.

        [호출] C 가 GoPose(SHELF_VIEW_ALL 또는 SLOT_VIEW_Sn) 뒤 (EstimateStock.srv [순서])
        [반환] OK + 자리별 SlotStock (source "scan"). 영상 실패는 206, slots 빈 목록
        [주의] A 는 level 을 LEVEL_OK·LEVEL_EMPTY·LEVEL_UNKNOWN 중에서만 정한다.
               LEVEL_WARN·LEVEL_CRITICAL 은 C 가 products.yaml 로 계산한다 (SlotStock.msg [주의]).
        """
        started = time.monotonic()
        bundle = self._grab("estimate_stock")
        if bundle is None:
            response.code = FRAME_FAIL_CODE
            return response
        labels = color_segmentation.label_image(bundle.color_bgr, self.config.colors)
        result = stock.estimate_stock(bundle, labels, self.config, list(request.slot_ids))
        response.code = result.code
        measured_at = to_time_msg(bundle.stamp_s)
        for slot in result.slots:
            msg = SlotStock()
            msg.slot_id = slot.slot_id
            msg.item_code = slot.item_code
            msg.count = _to_uint8(slot.count)
            msg.capacity = _to_uint8(slot.capacity)
            msg.level = _to_uint8(slot.level)
            msg.top_height = float(slot.top_height)
            msg.item_matches = bool(slot.item_matches)
            msg.detected_item = slot.detected_item
            msg.offset_mm = float(slot.offset_mm)
            msg.tilted = bool(slot.tilted)
            msg.measured_at = measured_at
            msg.source = STOCK_SOURCE
            response.slots.append(msg)
        response.stray_blocks = [to_pose_msg(pose) for pose in result.strays]
        summary = ", ".join(f"{slot.slot_id}={slot.count}" for slot in result.slots)
        self._finish(
            "estimate_stock",
            result.code,
            f"{request.view_name}: {summary}. {result.detail}",
            started,
            (bundle, lambda: debug_view.draw_stock(bundle, self.config, result)),
        )
        return response

    # ---------------- 상자 찾기 (D08 5.4, 4단계) ----------------

    def _on_locate_box(
        self, request: LocateBox.Request, response: LocateBox.Response
    ) -> LocateBox.Response:
        """상자 안 마커로 상자 종류·위치·구멍을 확인한다.

        [호출] C 가 05 상자 꺼내기에서 두 번 (BOX_STAGE_VIEW, BOX_VIEW. LocateBox.srv [순서])
        [반환] 대기 자리: OK(holes 비움) / 204 K1·K2.  지그: OK(holes, occupied) / 204.
               영상 실패는 206
        [주의] 대기 자리에서 부르면 이전 주문의 지그 기준(_box_reference)을 지운다 (새 상자).
               지그에서 OK 면 그 자세를 _box_reference 에 기억한다 (InspectBox 가 비교).
        """
        started = time.monotonic()
        bundle = self._grab("locate_box")
        if bundle is None:
            response.code = FRAME_FAIL_CODE
            return response
        result = marker.locate_box(bundle, self.config, request.expected_box_type)
        response.code = result.code
        response.box_type = result.box_type
        if result.box_pose is not None:
            response.box_pose = to_pose_msg(result.box_pose)
        for hole in result.holes:
            hole_target = HoleTarget()
            hole_target.hole_index = _to_uint8(hole.hole_index)
            hole_target.hole_size = hole.hole_size
            hole_target.pose = to_pose_msg(hole.pose)
            hole_target.yaw = float(hole.yaw)
            hole_target.occupied = bool(hole.occupied)
            response.holes.append(hole_target)
        if result.view == "stage":
            self._box_reference = None
        elif result.code == codes.OK and result.box_pose is not None:
            self._box_reference = inspector.BoxReference(result.box_type, result.box_pose)
        self._finish(
            "locate_box",
            result.code,
            f"{result.view} (주문 {request.expected_box_type}) {result.detail}",
            started,
            (bundle, lambda: debug_view.draw_locate(bundle, self.config, result)),
        )
        return response

    # ---------------- 상자 검사 (D08 5.5, 5단계) ----------------

    def _on_inspect_box(
        self, request: InspectBox.Request, response: InspectBox.Response
    ) -> InspectBox.Response:
        """상자 구멍을 검사한다 (끼운 직후 확인, 06 품질검사).

        [호출] C 가 GoPose(BOX_VIEW) 뒤. LocateBox(지그)를 먼저 부른다 (InspectBox.srv [순서])
        [반환] OK + 구멍별 verdict, 상자 위 블록 / 204 (상자 마커 없음, 움직임, 구멍 가려짐).
               영상 실패는 206. 코드 107·108·109·203 은 C 가 verdict 로 정한다
        """
        started = time.monotonic()
        bundle = self._grab("inspect_box")
        if bundle is None:
            response.code = FRAME_FAIL_CODE
            return response
        if self._box_reference is None:
            self.get_logger().warn(
                "[VISION] inspect_box: 지그 LocateBox 결과가 없어 상자 움직임을 비교하지 않습니다"
            )
        labels = color_segmentation.label_image(bundle.color_bgr, self.config.colors)
        expected = [(int(item.hole_index), item.item_code) for item in request.expected]
        skipped = {int(hole_index) for hole_index in request.skipped_holes}
        result = inspector.inspect_box(
            bundle, labels, self.config, expected, skipped, self._box_reference
        )
        response.code = result.code
        for verdict in result.holes:
            msg = HoleInspection()
            msg.hole_index = _to_uint8(verdict.hole_index)
            msg.expected_item = verdict.expected_item
            msg.detected_item = verdict.detected_item
            msg.verdict = _to_uint8(verdict.verdict)
            msg.top_height = float(verdict.top_height)
            response.holes.append(msg)
        response.extra_block_poses = [to_pose_msg(pose) for pose, _ in result.extras]
        response.extra_block_graspable = [bool(graspable) for _, graspable in result.extras]
        self._finish(
            "inspect_box",
            result.code,
            result.detail,
            started,
            (bundle, lambda: debug_view.draw_inspect(bundle, self.config, result)),
        )
        return response


def main(args: list[str] | None = None) -> None:
    """노드를 띄운다. 설정이 틀리면 종료 코드 1 로 끝난다.

    [호출] ros2 run kitting_vision vision, launch (setup.py console_scripts)
    [!] MultiThreadedExecutor 로 돌린다. rclpy.spin(node) 는 스레드 하나라서, 서비스가 영상을
        기다리는 동안 영상 콜백이 돌지 못해 모든 요청이 206 으로 끝난다.
    """
    rclpy.init(args=args)
    try:
        node = KittingVision()
    except VisionConfigError:
        # 이유는 __init__ 이 fatal 로그로 남겼다.
        rclpy.try_shutdown()
        raise SystemExit(1) from None
    executor = MultiThreadedExecutor()
    executor.add_node(node)
    try:
        executor.spin()
    except KeyboardInterrupt:
        pass  # Ctrl+C 는 정상 종료로 본다
    finally:
        executor.shutdown()
        node.destroy_node()
        rclpy.try_shutdown()


# 이 파일을 직접 실행했을 때만 main() 을 부른다 (import 할 때는 부르지 않는다).
if __name__ == "__main__":
    main()
