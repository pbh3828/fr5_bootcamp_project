"""
==============================================================================
node.py (kitting_vision)
A 파트 비전 노드 kitting_vision 이다.

[단계] 11-27 빈 틀. 서비스 5개를 열고, 설정을 읽고, Hand-Eye 정적 TF 를 발행한다.
       판정은 아직 없어서 모든 요청에 206 NODE_TIMEOUT 으로 답한다.
[하는 일]
  1) config_dir 의 vision.yaml·hand_eye.yaml 을 읽는다. 값이 틀리면 시작하지 않는다.
  2) 실측 전 값(Hand-Eye, 색 범위)을 시작 로그에 경고로 알린다.
  3) hand_eye.yaml 값이 있으면 parent_frame → child_frame 정적 TF 를 발행한다 (D06 2.2).
  4) /vision/* 서비스 5개를 연다.
[연결] 제공 (모두 A → C, D07 6.1. fake_vision 과 같은 이름과 타입)
  srv /vision/check_calibration  kitting_interfaces/srv/CheckCalibration
  srv /vision/detect_block       kitting_interfaces/srv/DetectBlock
  srv /vision/estimate_stock     kitting_interfaces/srv/EstimateStock
  srv /vision/locate_box         kitting_interfaces/srv/LocateBox
  srv /vision/inspect_box        kitting_interfaces/srv/InspectBox
  tf_static  <parent_frame> → <child_frame>   hand_eye.yaml 값이 있을 때만 (flange → camera_link)
[설정] 파라미터 config_dir: kitting_bringup/config 폴더
       (default: "" → 설치된 kitting_bringup 의 config)
[사용] ros2 run kitting_vision vision
       (보통은 ros2 launch kitting_bringup kitting.launch.py mode:=real)
[근거] D08 2절, D07 6.1, D06 2.2·9.3, hand_eye.yaml [실측 필요]
[!] fake_vision 과 함께 띄우지 않는다. 서비스 이름이 같다 (D06 9.3).
    launch 는 mode:=real 에서만 이 노드를 띄운다.
[설계서와의 차이]
  - 빈 틀 단계 (11-27): 영상 받기(frame_source.py), 판정 모듈(color_seg·block_analyzer·
    marker·stock·inspector), /vision/debug_image 는 아직 없다. D08 2.2 순서로 PR마다 더한다.
  - 판정이 없는 동안 모든 서비스가 206 으로 답한다. C 는 2xx 라 즉시 정지하고 관리자를
    기다린다. 새 결과 코드를 만들지 않으려고 기존 코드를 쓴다 (D07 3절을 바꾸지 않음, 제안).
==============================================================================
"""

from __future__ import annotations

import os

import rclpy
from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import TransformStamped
from rclpy.node import Node
from tf2_ros import StaticTransformBroadcaster

from kitting_interfaces.msg import ResultCode
from kitting_interfaces.srv import (
    CheckCalibration,
    DetectBlock,
    EstimateStock,
    InspectBox,
    LocateBox,
)
from kitting_vision.config import VisionConfig, VisionConfigError, load_vision_config

#: 노드 이름 (README 6절 이름 규칙, D06 9.1)
NODE_NAME = "kitting_vision"
#: config_dir 파라미터가 비었을 때 설정을 찾는 패키지
BRINGUP_PACKAGE = "kitting_bringup"
#: 판정을 아직 만들지 않은 서비스가 돌려주는 결과 코드.
#: 206 NODE_TIMEOUT (X1: 노드 무응답·카메라 통신 오류)은 2xx 라 C 가 즉시 정지한다.
#: TODO(A): 서비스마다 판정을 만들면 그 서비스에서는 이 값을 쓰지 않는다.
NOT_READY_CODE = ResultCode.NODE_TIMEOUT


class KittingVision(Node):
    """비전 서비스 5개를 제공하는 노드. 지금은 빈 틀이다."""

    def __init__(self) -> None:
        """
        [예외] VisionConfigError: 설정 파일이 없거나 값이 틀리면 노드를 시작하지 않는다.
               이유는 fatal 로그에 남긴다.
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
            self.cfg: VisionConfig = load_vision_config(config_dir)
        except VisionConfigError as e:
            self.get_logger().fatal(f"[A] 설정 오류로 시작하지 않습니다: {e}")
            raise

        # ---------------- 2) 실측 전 값 알림 ----------------
        for reason in self.cfg.not_ready():
            self.get_logger().warn(f"[A] 실측 전: {reason}")

        # ---------------- 3) Hand-Eye 정적 TF (D06 2.2) ----------------
        #: 정적 TF 발행기. /tf_static 은 한 번 보내면 나중에 붙는 노드도 받는다
        self._static_tf = StaticTransformBroadcaster(self)
        self._publish_hand_eye()

        # ---------------- 4) 서비스 서버 (D07 6.1) ----------------
        self.create_service(
            CheckCalibration, "/vision/check_calibration", self._on_check_calibration
        )
        self.create_service(DetectBlock, "/vision/detect_block", self._on_detect_block)
        self.create_service(EstimateStock, "/vision/estimate_stock", self._on_estimate_stock)
        self.create_service(LocateBox, "/vision/locate_box", self._on_locate_box)
        self.create_service(InspectBox, "/vision/inspect_box", self._on_inspect_box)

        self.get_logger().info(
            f"[A] kitting_vision 시작 (설정: {config_dir}). 빈 틀 단계라 서비스 5개가 모두 "
            f"{NOT_READY_CODE}(NODE_TIMEOUT)으로 답합니다."
        )

    # ---------------- 정적 TF ----------------

    def _publish_hand_eye(self) -> None:
        """hand_eye.yaml 값으로 parent_frame → child_frame 정적 TF 를 한 번 발행한다.

        [호출] __init__ 에서 한 번
        [주의] 값이 null(보정 전)이면 발행하지 않는다. 틀린 위치로 로봇이 움직이지 않게
               하려는 것이다 (hand_eye.yaml [실측 필요]). 경고는 not_ready() 가 이미 냈다.
        """
        he = self.cfg.hand_eye
        if not he.ready:
            return
        t = TransformStamped()
        t.header.stamp = self.get_clock().now().to_msg()
        t.header.frame_id = he.parent_frame
        t.child_frame_id = he.child_frame
        # 목록을 한 번에 풀어 넣는다: a, b, c = [1, 2, 3]
        tx, ty, tz = he.translation_m  # type: ignore[misc]
        t.transform.translation.x = tx
        t.transform.translation.y = ty
        t.transform.translation.z = tz
        qx, qy, qz, qw = he.rotation_quat_xyzw  # type: ignore[misc]
        t.transform.rotation.x = qx
        t.transform.rotation.y = qy
        t.transform.rotation.z = qz
        t.transform.rotation.w = qw
        self._static_tf.sendTransform(t)
        self.get_logger().info(
            f"[A] Hand-Eye 정적 TF 발행: {he.parent_frame} → {he.child_frame} "
            f"(보정 {he.measured_on or '날짜 없음'})"
        )

    # ---------------- 공통 ----------------

    def _not_ready(self, service: str, detail: str) -> int:
        """판정이 아직 없는 서비스의 응답 코드를 정하고 로그를 남긴다.

        [호출] 서비스 콜백 다섯 개
        [인자] service: 서비스 이름, detail: 요청 내용 요약 (로그용)
        [반환] NOT_READY_CODE (206)
        """
        self.get_logger().warn(
            f"[A] {service}: 아직 판정을 만들지 않아 {NOT_READY_CODE}으로 답합니다 ({detail})"
        )
        return NOT_READY_CODE

    # ---------------- 00 자가 점검 (D08 5.1) ----------------

    def _on_check_calibration(
        self, request: CheckCalibration.Request, response: CheckCalibration.Response
    ) -> CheckCalibration.Response:
        """기준 마커로 Hand-Eye 오차를 잰다.

        [호출] C 가 00 자가 점검에서 BOX_VIEW 로 보낸 뒤 한 번 (CheckCalibration.srv [순서])
        [반환] 지금은 206. TODO(A): marker.py 로 기준 마커를 재고, 기준을 넘거나 못 찾으면
               cfg.calibration.fail_code(211), 통과면 OK
        """
        response.code = self._not_ready("check_calibration", "기준 마커 측정 전")
        response.position_error_mm = 0.0
        response.angle_error_deg = 0.0
        return response

    # ---------------- 05 자리 관찰 (D08 5.2) ----------------

    def _on_detect_block(
        self, request: DetectBlock.Request, response: DetectBlock.Response
    ) -> DetectBlock.Response:
        """자리 위 0.3 m 에서 다시 보고 집을 블록 하나를 고른다.

        [호출] C 가 GoPose(SLOT_VIEW_Sn) 뒤 (DetectBlock.srv [순서])
        [반환] 지금은 206. TODO(A): D08 5.2 판정 순서 (101 → 301 → 101 → 201 → 102 → OK)
        """
        det = response.detection
        # 요청 값은 응답에 그대로 돌려준다 (BlockDetection.msg)
        det.slot_id = request.slot_id
        det.expected_item = request.expected_item
        det.found = False
        response.code = self._not_ready(
            "detect_block", f"slot_id {request.slot_id}, expected_item {request.expected_item}"
        )
        return response

    # ---------------- 재고 측정 (D08 5.3) ----------------

    def _on_estimate_stock(
        self, request: EstimateStock.Request, response: EstimateStock.Response
    ) -> EstimateStock.Response:
        """관찰 자세 하나에서 보이는 자리들의 재고를 잰다.

        [호출] C 가 GoPose(SHELF_VIEW_ALL 또는 SLOT_VIEW_Sn) 뒤 (EstimateStock.srv [순서])
        [반환] 지금은 206, slots 는 빈 목록. TODO(A): D08 5.3
        """
        slots = ", ".join(request.slot_ids) or "보이는 자리 전부"
        response.code = self._not_ready(
            "estimate_stock", f"view_name {request.view_name}, slot_ids {slots}"
        )
        return response

    # ---------------- 상자 찾기 (D08 5.4) ----------------

    def _on_locate_box(
        self, request: LocateBox.Request, response: LocateBox.Response
    ) -> LocateBox.Response:
        """상자 안 마커로 상자 종류·위치·구멍을 확인한다.

        [호출] C 가 05 상자 꺼내기에서 두 번 (BOX_STAGE_VIEW, BOX_VIEW. LocateBox.srv [순서])
        [반환] 지금은 206. TODO(A): D08 5.4 (마커 id 10/11, 2x2 구멍 수, 구멍별 점유)
        """
        response.code = self._not_ready(
            "locate_box", f"expected_box_type {request.expected_box_type}"
        )
        return response

    # ---------------- 상자 검사 (D08 5.5) ----------------

    def _on_inspect_box(
        self, request: InspectBox.Request, response: InspectBox.Response
    ) -> InspectBox.Response:
        """상자 구멍을 검사한다 (끼운 직후 확인, 06 품질검사).

        [호출] C 가 GoPose(BOX_VIEW) 뒤. LocateBox 를 먼저 부른다 (InspectBox.srv [순서])
        [반환] 지금은 206. TODO(A): D08 5.5 구멍별 verdict
        """
        holes = ", ".join(str(item.hole_index) for item in request.expected) or "없음"
        response.code = self._not_ready("inspect_box", f"구멍 {holes}")
        return response


def main(args: list[str] | None = None) -> None:
    """노드를 띄운다. 설정이 틀리면 종료 코드 1 로 끝난다.

    [호출] ros2 run kitting_vision vision, launch (setup.py console_scripts)
    """
    rclpy.init(args=args)
    try:
        node = KittingVision()
    except VisionConfigError:
        # 이유는 __init__ 이 fatal 로그로 남겼다.
        rclpy.try_shutdown()
        raise SystemExit(1) from None
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass  # Ctrl+C 는 정상 종료로 본다
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


# 이 파일을 직접 실행했을 때만 main() 을 부른다 (import 할 때는 부르지 않는다).
if __name__ == "__main__":
    main()
