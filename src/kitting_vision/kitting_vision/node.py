"""
==============================================================================
node.py
비전 노드 kitting_vision 의 ROS 부분이다 (파트 A).

손목 RealSense D435 영상으로 블록, 재고, 상자를 인식해 서비스 5개로 돌려준다.
서비스 요청이 왔을 때만 영상을 처리한다. 위치는 로봇이 멈춘 뒤의 영상으로만 재므로
영상을 계속 분석할 필요가 없다 (D08 2절). 판단 자체는 순수 모듈(block_analyzer,
stock, inspector, marker, color_seg, geometry)에 있고, 이 파일은 그 판단을 ROS
서비스와 토픽에 잇는 일만 한다.

[연결]
  서비스 서버 (A 제공 → C kitting_task_manager 사용, D07 6.1, 11/18 확정)
    /vision/check_calibration  CheckCalibration  00 자가 점검 (Hand-Eye 오차)
    /vision/detect_block       DetectBlock       05 자리 관찰과 근접 보정
    /vision/estimate_stock     EstimateStock     SC-03 재고파악
    /vision/locate_box         LocateBox         04 상자 종류·위치 확인
    /vision/inspect_box        InspectBox        05 끼운 직후 확인, 06 품질검사
  발행
    /tf_static           hand_eye.yaml 의 손목 끝 링크 → camera_link (정적 TF, 11/18 확정)
    /vision/debug_image  sensor_msgs/Image  reliable, depth 1. 판정 결과를 그린 영상
                         (개발용, 제안. C와 D는 이 토픽에 의존하지 않는다)
  구독 (frame_source.py 가 맡는다)
    컬러·깊이·camera_info (RealSense 드라이버), /tf
[순서] 요청 하나 (D08 2.3)
         1) 요청 시각 + settle_time_s 뒤의 프레임을 n_frames 장 모은다 (깊이는 중앙값)
         2) 마지막 프레임 시각의 TF로 base_link 좌표로 바꾼다. 못 얻으면 206
         3) 판정해 응답하고 /vision/debug_image 를 발행한다
[설정] 파라미터 config_dir: kitting_bringup/config 폴더 (비우면 설치된 패키지에서 찾음)
       그 안의 vision.yaml, hand_eye.yaml, products.yaml, boxes.yaml, cell.yaml
[사용] ros2 run kitting_vision vision
       보통은 ros2 launch kitting_bringup kitting.launch.py mode:=real
[근거] D08 2절·5절, D07 6.1, D06 2.2·2.4, FR-201~206·301·308·401~404·701, NFR-01,
       사례 P1~P4·T6·Q1~Q6·S1, 결과 코드 0·101·102·201·204·206·301, 시험 VT-1~VT-7
[!] 다중 스레드 실행기로 돌린다. 서비스 콜백이 프레임과 TF를 기다리는 동안 영상 콜백과
    /tf 콜백이 다른 스레드에서 돌아야 하기 때문이다. 서비스 다섯 개는 한 묶음
    (MutuallyExclusive)에 두어 한 번에 하나씩만 처리한다.
[설계서와의 차이]
    1) CheckCalibration 실패 코드: D07 3절에 코드가 없다 (미정, D08 10절 2번). D08의
       제안 211을 vision.yaml calibration.fail_code 로 두고 그 값을 돌려준다.
    2) LocateBox 는 '주문할 구멍이 이미 차 있음'으로 204를 내지 않는다 (D08 5.4의 4).
       요청에 주문 구멍 목록이 없기 때문이다. holes[].occupied 만 채우고, 그 구멍이
       주문에 드는지는 C가 본다 (D07 5.1 HoleTarget 주석).
    3) InspectBox 를 LocateBox 보다 먼저 부르면 204로 응답한다. 비교할 상자 위치가 없다.
    4) 설정값이 비어 있어(실측 전) 처리할 수 없는 요청은 206으로 응답한다.
       D08에는 이 경우가 없다. '모르면 멈춤' 원칙으로 2xx를 골랐다 (제안).
    5) camera.exposure, white_balance 는 드라이버에 넣지 않는다. 드라이버 매개변수
       이름이 미정이다 (D13 6.2). TODO(A)로 남겼다.
==============================================================================
"""

from __future__ import annotations

import math
import os
import time
import traceback
from typing import Any, Callable

import cv2
import numpy as np
import rclpy
from ament_index_python.packages import get_package_share_directory
from cv_bridge import CvBridge
from geometry_msgs.msg import Pose, TransformStamped
from rclpy.callback_groups import MutuallyExclusiveCallbackGroup, ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from sensor_msgs.msg import Image
from tf2_ros import StaticTransformBroadcaster

from kitting_interfaces.msg import HoleInspection, HoleTarget, SlotStock
from kitting_interfaces.srv import (
    CheckCalibration,
    DetectBlock,
    EstimateStock,
    InspectBox,
    LocateBox,
)
from kitting_vision import block_analyzer, geometry, inspector, marker, stock
from kitting_vision.codes import SOURCE_SCAN, ResultCode, Verdict
from kitting_vision.config import BoxSpec, ConfigError, load_config
from kitting_vision.frame_source import Capture, CaptureError, FrameSource
from kitting_vision.geometry import Pose3, Roi, Scene

#: 다중 스레드 실행기의 스레드 수. 서비스 1 + 영상 콜백 1 + /tf 콜백 2
_EXECUTOR_THREADS = 4
#: 디버그 영상에 그리는 색 (BGR)
_DEBUG_COLOR = (0, 255, 0)


def _pose_msg(pose: Pose3) -> Pose:
    """순수 모듈의 Pose3 를 geometry_msgs/Pose 로 바꾼다 (메시지로 내보내기 직전)."""
    msg = Pose()
    msg.position.x, msg.position.y, msg.position.z = pose.position
    (msg.orientation.x, msg.orientation.y, msg.orientation.z, msg.orientation.w) = pose.quat_xyzw
    return msg


class KittingVision(Node):
    """비전 노드. 노드 이름은 kitting_vision (11/18 확정, D07 2절)."""

    def __init__(self) -> None:
        super().__init__("kitting_vision")

        # ---------------- 1) 설정 읽기 (D06 6절) ----------------
        #: 설정 폴더. 비우면 설치된 kitting_bringup 의 config 를 쓴다 (default: "")
        self.declare_parameter("config_dir", "")
        config_dir = self.get_parameter("config_dir").get_parameter_value().string_value
        if not config_dir:
            config_dir = os.path.join(get_package_share_directory("kitting_bringup"), "config")
        try:
            self.cfg = load_config(config_dir)
        except ConfigError as e:
            # 설정이 틀리면 시작하지 않는다. 이유는 fatal 로그로 남긴다.
            self.get_logger().fatal(str(e))
            raise
        for note in self.cfg.warnings:
            self.get_logger().warn(note)
        # TODO(A): [실측 필요] exposure, white_balance 를 드라이버에 넣는다. 드라이버
        #          매개변수 이름을 실물에서 ros2 param list 로 확인한 뒤 구현한다 (D13 6.2)

        # ---------------- 2) 실행 상태 ----------------
        #: LocateBox 때의 (box_type, T_base_box). InspectBox 가 상자가 움직였는지 비교한다
        #: (D08 5.4의 5). LocateBox 를 아직 안 불렀거나 상자를 못 찾았으면 None
        self._box_ref: tuple[str, np.ndarray] | None = None
        #: 디버그 영상 변환기
        self._bridge = CvBridge()
        #: 지금 요청에서 본 관심 영역. 디버그 영상에 사각형으로 그린 뒤 비운다
        self._last_rois: list[Roi] = []

        # ---------------- 3) 콜백 묶음 ----------------
        #: 서비스 다섯 개. 한 번에 하나씩만 돈다 (영상 묶음과 _box_ref 를 함께 쓰므로)
        self._service_group = MutuallyExclusiveCallbackGroup()
        #: 영상 구독. 서비스 콜백이 기다리는 동안에도 돌아야 한다
        self._sensor_group = ReentrantCallbackGroup()

        # ---------------- 4) 카메라와 TF ----------------
        #: 프레임 묶음과 TF를 모아 주는 객체 (frame_source.py)
        self._frames = FrameSource(self, self.cfg.vision, self._sensor_group)
        #: 정적 TF 발행기. 늦게 켠 노드도 받도록 transient local 로 한 번만 낸다
        self._static_tf = StaticTransformBroadcaster(self)
        self._publish_hand_eye()

        # ---------------- 5) 발행 ----------------
        #: 판정 결과를 그린 영상. publish_debug_image 가 false 면 만들지 않는다
        self._debug_pub = (
            self.create_publisher(Image, "/vision/debug_image", 1)
            if self.cfg.vision.processing.publish_debug_image
            else None
        )

        # ---------------- 6) 서비스 (D07 6.1) ----------------
        services: list[tuple[Any, str, Callable[[Any, Any, Capture], str]]] = [
            (CheckCalibration, "/vision/check_calibration", self._check_calibration),
            (DetectBlock, "/vision/detect_block", self._detect_block),
            (EstimateStock, "/vision/estimate_stock", self._estimate_stock),
            (LocateBox, "/vision/locate_box", self._locate_box),
            (InspectBox, "/vision/inspect_box", self._inspect_box),
        ]
        self._services = [
            self.create_service(
                srv_type, name, self._guarded(name, handler), callback_group=self._service_group
            )
            for srv_type, name, handler in services
        ]
        self.get_logger().info(f"kitting_vision 시작: 설정 {config_dir}, 서비스 5개 준비")

    # ---------------- Hand-Eye 정적 TF (D06 2.2, 2.4) ----------------
    def _publish_hand_eye(self) -> None:
        """hand_eye.yaml 의 손목 끝 링크 → camera_link 변환을 정적 TF로 발행한다.

        [호출] 시작할 때 한 번
        [주의] 보정 전(null)이면 발행하지 않는다. 틀린 값으로 좌표를 내보내지 않기
               위해서다. 그동안 모든 서비스는 TF를 얻지 못해 206으로 응답한다.
        """
        he = self.cfg.hand_eye
        if not he.measured:
            self.get_logger().error(
                "Hand-Eye 정적 TF를 발행하지 않는다: hand_eye.yaml 이 비어 있다 (D13 7절)"
            )
            return
        tf = TransformStamped()
        tf.header.stamp = self.get_clock().now().to_msg()
        tf.header.frame_id = he.parent_frame
        tf.child_frame_id = he.child_frame
        tf.transform.translation.x, tf.transform.translation.y, tf.transform.translation.z = (
            he.translation_m
        )
        (
            tf.transform.rotation.x,
            tf.transform.rotation.y,
            tf.transform.rotation.z,
            tf.transform.rotation.w,
        ) = he.rotation_quat_xyzw
        self._static_tf.sendTransform(tf)
        self.get_logger().info(
            f"Hand-Eye 정적 TF 발행: {he.parent_frame} → {he.child_frame} "
            f"(보정 {he.measured_on}, 자세 {he.n_poses}개)"
        )

    # ---------------- 서비스 공통 처리 (D08 2.3) ----------------
    def _guarded(
        self, name: str, handler: Callable[[Any, Any, Capture], str]
    ) -> Callable[[Any, Any], Any]:
        """서비스 콜백에 공통 처리를 씌운다: 영상 모으기, 예외 막기, 걸린 시간 기록.

        [인자] handler(request, response, capture) → 디버그 영상에 적을 한 줄
        [반환] rclpy 가 부를 콜백 (request, response) → response
        [주의] 콜백에서 예외가 새면 노드가 죽는다. 그래서 모든 예외를 잡아 206으로
               응답하고 이유를 로그로 남긴다 (S1 '노드 무응답'과 같은 처리).
        """

        def callback(request: Any, response: Any) -> Any:
            started = time.monotonic()
            try:
                # 1) 2) 프레임과 TF (실패하면 206)
                capture = self._frames.capture(self.get_clock().now())
                # with: 블록 안에서만 numpy 경고 설정을 바꾼다. 깊이를 못 잰 픽셀(NaN)과의
                # 비교는 False 로 처리되면 되므로 경고를 끈다.
                with np.errstate(invalid="ignore"):
                    # 3) 판정
                    text = handler(request, response, capture)
                self._publish_debug(capture, f"{name} {response.code} {text}")
            except CaptureError as e:
                response.code = int(ResultCode.NODE_TIMEOUT)
                self.get_logger().error(f"{name}: 영상·TF 실패 ({response.code}): {e}")
            except Exception as e:  # 어떤 예외든 노드를 죽이지 않는다 (docstring [주의])
                response.code = int(ResultCode.NODE_TIMEOUT)
                self.get_logger().error(
                    f"{name}: 처리 중 오류 ({response.code}): {e}\n{traceback.format_exc()}"
                )
            elapsed = time.monotonic() - started
            # 처리 시간 목표는 1초 또는 3초다 (D08 2.3, VT-7). 여기서는 기록만 한다
            self.get_logger().info(f"{name}: 코드 {response.code}, {elapsed:.2f} s")
            return response

        return callback

    def _scene(self, capture: Capture) -> Scene:
        """영상 묶음을 base_link 점과 HSV 영상으로 바꾼다 (D08 4.2의 2)."""
        points = geometry.depth_to_points(capture.depth_m, capture.intr, capture.t_base_cam)
        hsv = cv2.cvtColor(capture.bgr, cv2.COLOR_BGR2HSV)
        return Scene(points, hsv, capture.intr, capture.t_base_cam)

    def _markers(self, capture: Capture, sizes_m: dict[int, float]) -> dict[int, np.ndarray]:
        """영상에서 마커를 찾아 base_link 기준 자세를 돌려준다 (D08 6절)."""
        return marker.measure_markers(
            capture.bgr,
            capture.depth_m,
            capture.intr,
            capture.dist,
            capture.t_base_cam,
            sizes_m,
            self.cfg.vision.markers.dictionary,
        )

    # ---------------- /vision/check_calibration (D08 5.1) ----------------
    def _check_calibration(self, request: Any, response: Any, capture: Capture) -> str:
        """기준 마커를 재서 cell.yaml 기록값과 비교한다 (00 자가 점검, FR-701, NFR-01).

        [호출] C가 로봇을 BOX_VIEW 로 보낸 뒤 (기준 마커가 그 화면 안에 있다)
        [반환] 응답 code: 0 통과 / fail_code(제안 211) 마커 없음·오차 초과·기록값 없음
        """
        cal = self.cfg.vision.calibration
        ref = self.cfg.ref_marker
        if ref is None or ref.xyz_m is None:
            response.code = cal.fail_code
            self.get_logger().error(
                f"보정 점검 불가 ({response.code}): cell.yaml ref_marker.xyz_m 이 비어 있다"
            )
            return "ref_marker not measured"
        found = self._markers(
            capture, {cal.ref_marker_id: self.cfg.vision.markers.ref_marker_size_m}
        )
        if cal.ref_marker_id not in found:
            response.code = cal.fail_code
            self.get_logger().error(
                f"보정 점검 실패 ({response.code}): 기준 마커 {cal.ref_marker_id}번이 안 보인다"
            )
            return "ref marker not found"
        position_error, angle_error = marker.calibration_error(found[cal.ref_marker_id], ref)
        response.position_error_mm = position_error * 1000.0
        response.angle_error_deg = math.degrees(angle_error)
        passed = (
            position_error <= cal.max_position_error_m and angle_error <= cal.max_angle_error_rad
        )
        response.code = int(ResultCode.OK) if passed else cal.fail_code
        self.get_logger().info(
            f"보정 점검: 위치 오차 {response.position_error_mm:.2f} mm, "
            f"각도 오차 {response.angle_error_deg:.2f} 도 → 코드 {response.code}"
        )
        return f"err {response.position_error_mm:.1f}mm {response.angle_error_deg:.1f}deg"

    # ---------------- /vision/detect_block (D08 5.2) ----------------
    def _detect_block(self, request: Any, response: Any, capture: Capture) -> str:
        """자리 하나의 맨 위 블록을 인식한다 (05 자리 관찰, FR-301, P1~P4).

        [호출] C가 GoPose(SLOT_VIEW_Sn) 뒤, 집은 뒤 재관찰, '보충 완료' 뒤 재관찰에서
        [반환] 응답 code: 0 / 101 / 102 / 201 / 301 (판정 순서는 block_analyzer.judge_detect)
               자리가 실측 전이면 206
        """
        det = response.detection
        det.slot_id = request.slot_id
        det.expected_item = request.expected_item
        slot = self.cfg.slots.get(request.slot_id)
        # 자리의 품목으로 블록 높이와 가이드 폭을 정한다. 자리에 품목이 없으면 요청의 품목
        product = self.cfg.product_for_slot(request.slot_id) or self.cfg.products.get(
            request.expected_item
        )
        if slot is None or not slot.measured or product is None:
            response.code = int(ResultCode.NODE_TIMEOUT)
            self.get_logger().error(
                f"자리 {request.slot_id} 관찰 불가 ({response.code}): "
                "cell.yaml 의 자리 값이 비어 있거나 품목이 없다 [실측 필요]"
            )
            return "slot not measured"

        obs = block_analyzer.observe_slot(
            self._scene(capture), slot, product, self.cfg, request.expected_item
        )
        response.code = block_analyzer.judge_detect(obs, self.cfg.vision)
        top = obs.top
        det.found = top is not None and top.found
        det.matches = obs.matches
        det.detected_item = obs.detected_item
        det.top_height = float(obs.z_top) if obs.z_top is not None else 0.0
        det.count_estimate = min(obs.count, 255)
        det.confidence = float(obs.confidence)
        if top is not None and top.found:
            # top_pose: 윗면 중심, z는 위, x는 짧은 축 (D06 2.1). 2x2는 손잡이 윗면 중심
            det.top_pose = _pose_msg(geometry.pose_xyz_yaw(*top.center, top.grasp_yaw))
            det.grasp_yaw = float(top.grasp_yaw)
            det.graspable = bool(top.graspable and not obs.tilted)
            if obs.offset_m > self.cfg.vision.block.offset_warn_m:
                self.get_logger().warn(
                    f"자리 {request.slot_id}: 맨 위 블록이 중심에서 "
                    f"{obs.offset_m * 1000.0:.1f} mm 어긋남"
                )
        self.get_logger().info(
            f"자리 {request.slot_id} 관찰 ({response.code}): 기대 {obs.expected_item}, "
            f"인식 '{obs.detected_item}', 개수 {obs.count}, 높이 {det.top_height:.3f} m, "
            f"깊이 빈 비율 {obs.invalid_ratio:.2f}"
        )
        self._last_rois = [obs.roi]
        return f"{request.slot_id} '{obs.detected_item}' n={obs.count}"

    # ---------------- /vision/estimate_stock (D08 5.3) ----------------
    def _estimate_stock(self, request: Any, response: Any, capture: Capture) -> str:
        """관찰 자세 하나에서 보이는 자리들의 재고를 잰다 (SC-03, FR-205·206).

        [호출] C가 GoPose(SHELF_VIEW_ALL 또는 SLOT_VIEW_Sn) 뒤
        [반환] 응답 code 는 호출 자체의 결과라 영상과 TF를 얻었으면 0이다.
               잴 수 없는 자리는 level = LEVEL_UNKNOWN 으로 돌려준다
        """
        scene = self._scene(capture)
        slot_ids = stock.slots_for_view(
            request.view_name, list(request.slot_ids), list(self.cfg.slots)
        )
        rois: list[Roi] = []
        for slot_id in slot_ids:
            slot = self.cfg.slots.get(slot_id)
            product = self.cfg.product_for_slot(slot_id)
            if slot is None or not slot.measured or product is None:
                result = stock.unknown_stock(slot_id, product)
                self.get_logger().warn(f"자리 {slot_id}: 설정이 없어 재지 못함 (LEVEL_UNKNOWN)")
            else:
                obs = block_analyzer.observe_slot(scene, slot, product, self.cfg)
                result = stock.stock_from_observation(obs, product, self.cfg.vision)
                rois.append(obs.roi)
            msg = SlotStock()
            msg.slot_id = result.slot_id
            msg.item_code = result.item_code
            msg.count = result.count
            msg.capacity = result.capacity
            msg.level = result.level
            msg.top_height = float(result.top_height_m)
            msg.item_matches = result.item_matches
            msg.detected_item = result.detected_item
            msg.offset_mm = float(result.offset_mm)
            msg.tilted = result.tilted
            msg.measured_at = capture.stamp
            msg.source = SOURCE_SCAN
            response.slots.append(msg)
        strays = stock.find_stray_blocks(scene, list(self.cfg.slots.values()), self.cfg.vision)
        response.stray_blocks = [_pose_msg(p) for p in strays]
        response.code = int(ResultCode.OK)
        summary = ", ".join(f"{s.slot_id}={s.count}(L{s.level})" for s in response.slots)
        self.get_logger().info(
            f"재고파악 {request.view_name}: {summary}, 자리 밖 블록 {len(strays)}개"
        )
        self._last_rois = rois
        return f"{request.view_name} slots={len(response.slots)} stray={len(strays)}"

    # ---------------- /vision/locate_box (D08 5.4) ----------------
    def _find_box(self, capture: Capture, prefer_type: str) -> tuple[BoxSpec, np.ndarray] | None:
        """상자 윗면 마커를 찾아 (키트, T_base_box)를 돌려준다. 없으면 None.

        [주의] 상자 마커가 둘 보이면 prefer_type 의 것을 고른다. 없으면 번호가 작은 것.
        """
        size = self.cfg.vision.markers.box_marker_size_m
        found = self._markers(capture, {box.marker_id: size for box in self.cfg.boxes.values()})
        boxes = [(self.cfg.box_for_marker(marker_id), t) for marker_id, t in sorted(found.items())]
        boxes = [(box, t) for box, t in boxes if box is not None]
        if not boxes:
            return None
        for box, t in boxes:
            if box.box_type == prefer_type:
                return box, t
        return boxes[0]

    def _locate_box(self, request: Any, response: Any, capture: Capture) -> str:
        """상자 마커로 키트 종류, 상자 자세, 구멍별 위치와 점유를 구한다 (04, FR-308, T6).

        [호출] C가 GoPose(BOX_VIEW) 뒤. InspectBox 보다 먼저 불러야 한다
        [반환] 응답 code: 0 / 204 (마커 없음, 종류가 expected_box_type 과 다름)
        """
        located = self._find_box(capture, request.expected_box_type)
        if located is None:
            self._box_ref = None
            response.code = int(ResultCode.BOX_PROBLEM)
            self.get_logger().error(f"상자 확인 실패 ({response.code}): 상자 마커가 안 보인다 (T6)")
            return "box marker not found"
        box, t_base_box = located
        # 1) 종류와 상자 자세
        response.box_type = box.box_type
        response.box_pose = _pose_msg(geometry.pose_from_matrix(t_base_box))
        # 2) 3) 구멍 위치와 점유
        points_box, hsv, roi = inspector.box_view(
            self._scene(capture), t_base_box, box, self.cfg.vision
        )
        for hole in box.holes:
            t_hole = marker.hole_transform(t_base_box, hole)
            meas = inspector.measure_hole(points_box, hsv, hole, self.cfg.vision)
            target = HoleTarget()
            target.hole_index = hole.hole_index
            target.hole_size = hole.hole_size
            target.pose = _pose_msg(geometry.pose_from_matrix(t_hole))
            target.yaw = float(marker.hole_long_axis_yaw(t_hole))
            target.occupied = inspector.hole_occupied(meas, hole, self.cfg.vision)
            response.holes.append(target)
        # 5) InspectBox 가 비교할 상자 위치를 기억한다
        self._box_ref = (box.box_type, t_base_box)
        # 4) 종류가 다르면 204. 비워 보낸 요청은 종류를 따지지 않는다
        wrong_type = bool(request.expected_box_type) and box.box_type != request.expected_box_type
        response.code = int(ResultCode.BOX_PROBLEM if wrong_type else ResultCode.OK)
        occupied = [t.hole_index for t in response.holes if t.occupied]
        self.get_logger().info(
            f"상자 확인 ({response.code}): 종류 {box.box_type} "
            f"(기대 '{request.expected_box_type}'), 차 있는 구멍 {occupied}"
        )
        self._last_rois = [roi]
        return f"{box.box_type} occupied={occupied}"

    # ---------------- /vision/inspect_box (D08 5.5) ----------------
    def _inspect_box(self, request: Any, response: Any, capture: Capture) -> str:
        """구멍을 검사하고 포장 위 남는 블록을 찾는다 (FR-401~404, I1, Q1~Q6).

        [호출] C가 GoPose(BOX_VIEW) 뒤. 끼운 직후 확인(구멍 하나)과 06 품질검사(전체)
        [반환] 응답 code: 0 / 204 (LocateBox 를 안 부름, 마커 없음, 상자가 움직임,
               상자에 없는 구멍 번호). A는 구멍별 verdict 만 주고 결과 코드는 C가 정한다
        """
        if self._box_ref is None:
            response.code = int(ResultCode.BOX_PROBLEM)
            self.get_logger().error(
                f"검사 불가 ({response.code}): LocateBox 로 읽은 상자 위치가 없다 (D08 5.4의 5)"
            )
            return "no LocateBox reference"
        box_type, t_ref = self._box_ref
        box = self.cfg.boxes[box_type]
        found = self._markers(capture, {box.marker_id: self.cfg.vision.markers.box_marker_size_m})
        if box.marker_id not in found:
            response.code = int(ResultCode.BOX_PROBLEM)
            self.get_logger().error(f"검사 실패 ({response.code}): 상자 마커가 안 보인다 (Q6)")
            return "box marker not found"
        t_base_box = found[box.marker_id]
        if inspector.box_moved(t_ref, t_base_box, self.cfg.vision):
            response.code = int(ResultCode.BOX_PROBLEM)
            moved_mm = float(np.linalg.norm(t_base_box[:3, 3] - t_ref[:3, 3])) * 1000.0
            turned = math.degrees(geometry.rotation_angle(t_ref[:3, :3], t_base_box[:3, :3]))
            self.get_logger().error(
                f"검사 실패 ({response.code}): 상자가 움직였다 "
                f"({moved_mm:.1f} mm, {turned:.1f} 도) (Q6)"
            )
            return f"box moved {moved_mm:.1f}mm"
        if any(item.hole_index >= len(box.holes) for item in request.expected):
            response.code = int(ResultCode.BOX_PROBLEM)
            self.get_logger().error(
                f"검사 실패 ({response.code}): {box_type} 상자에 없는 구멍 번호가 요청에 있다"
            )
            return "hole index out of range"

        points_box, hsv, roi = inspector.box_view(
            self._scene(capture), t_base_box, box, self.cfg.vision
        )
        # set(): 겹치지 않는 값의 묶음. '안에 있나'를 빨리 본다.
        skipped = set(request.skipped_holes)
        for item in request.expected:
            result = HoleInspection()
            result.hole_index = item.hole_index
            result.expected_item = item.item_code
            if item.hole_index in skipped:
                result.verdict = int(Verdict.SKIPPED)
                response.holes.append(result)
                continue
            hole = box.holes[item.hole_index]
            meas = inspector.measure_hole(points_box, hsv, hole, self.cfg.vision)
            verdict, detected = inspector.judge_hole(
                meas, hole, self.cfg.products.get(item.item_code), self.cfg
            )
            result.verdict = verdict
            result.detected_item = detected
            if meas.has_points:
                # 상자 좌표의 높이를 base_link z 로 바꾼다 (메시지의 top_height 는 base_link)
                top_base = geometry.transform_points(
                    t_base_box, np.array([hole.xy_m[0], hole.xy_m[1], meas.top_z])
                )
                result.top_height = float(top_base[2])
            response.holes.append(result)

        # 포장 위 남는 블록 (Q5). 상자 좌표의 자세를 base_link 로 바꾼다
        for extra in inspector.find_extra_blocks(points_box, hsv, box, self.cfg.vision):
            local = geometry.make_transform(geometry.rot_z(extra.yaw), np.array(extra.center))
            response.extra_block_poses.append(
                _pose_msg(geometry.pose_from_matrix(t_base_box @ local))
            )
            response.extra_block_graspable.append(extra.graspable)
        response.code = int(ResultCode.OK)
        verdicts = ", ".join(f"{h.hole_index}:{h.verdict}" for h in response.holes)
        self.get_logger().info(
            f"상자 검사 ({response.code}): 구멍 판정 [{verdicts}], "
            f"남는 블록 {len(response.extra_block_poses)}개"
        )
        self._last_rois = [roi]
        return f"verdicts [{verdicts}] extra={len(response.extra_block_poses)}"

    # ---------------- /vision/debug_image (D08 2.3의 4) ----------------
    def _publish_debug(self, capture: Capture, text: str) -> None:
        """판정 결과를 그린 영상을 발행한다. 구독자가 없으면 그리지 않는다.

        [호출] 서비스 응답을 만든 직후 (요청마다 한 번)
        [주의] 영상에는 영문과 숫자만 적는다 (OpenCV 글꼴에 한글이 없다).
        """
        rois, self._last_rois = self._last_rois, []
        if self._debug_pub is None or self._debug_pub.get_subscription_count() == 0:
            return
        image = capture.bgr.copy()
        for roi in rois:
            if not roi.empty:
                cv2.rectangle(image, (roi.u0, roi.v0), (roi.u1, roi.v1), _DEBUG_COLOR, 2)
        cv2.putText(image, text, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, _DEBUG_COLOR, 2)
        msg = self._bridge.cv2_to_imgmsg(image, encoding="bgr8")
        msg.header.stamp = capture.stamp
        msg.header.frame_id = capture.frame_id
        self._debug_pub.publish(msg)


def main(args: list[str] | None = None) -> None:
    """노드를 띄우고 Ctrl+C 를 누를 때까지 다중 스레드 실행기로 돌린다."""
    rclpy.init(args=args)
    node = KittingVision()
    executor = MultiThreadedExecutor(num_threads=_EXECUTOR_THREADS)
    executor.add_node(node)
    try:
        executor.spin()
    except KeyboardInterrupt:
        pass  # Ctrl+C 는 정상 종료로 본다
    finally:
        executor.shutdown()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
