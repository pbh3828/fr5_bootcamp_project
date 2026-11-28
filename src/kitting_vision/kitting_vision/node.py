"""
==============================================================================
node.py (kitting_vision)
A 파트 비전 노드 kitting_vision 이다. 손목 카메라(D435) 영상으로 /vision/* 서비스 5개에 답한다.

[단계] 11-28 1단계 (바탕). 11-27 빈 틀에 영상 받기(frame_source)를 붙였다.
       판정은 아직 없어서 서비스 5개 모두 영상 묶음만 받아 보고 206 NODE_TIMEOUT 으로 답한다.
       단계 번호는 11-27 안내(MakingRobot_vision_package_안내_1127.md) 3절 표의 순서다.
[하는 일]
  1) config_dir 의 설정 다섯 파일을 읽는다. 값이 틀리면 시작하지 않는다.
  2) codes.py 의 숫자가 kitting_interfaces 메시지 상수와 같은지 맞춰 본다. 다르면 시작하지 않는다.
  3) 실측 전 값(Hand-Eye, 색 범위, cell.yaml)을 시작 로그에 경고로 알린다.
  4) hand_eye.yaml 값이 있으면 parent_frame → child_frame 정적 TF 를 발행한다 (D06 2.2).
  5) 컬러·깊이·camera_info 를 구독한다 (frame_source.FrameSource).
  6) /vision/* 서비스 5개를 연다. 지금은 요청마다 영상 묶음만 받아 보고(grab)
     206 으로 답한다 (_not_ready). 2단계부터 서비스마다 판정을 넣는다.
[연결] 제공 (모두 A → C, D07 6.1. fake_vision 과 같은 이름과 타입)
  srv /vision/check_calibration  kitting_interfaces/srv/CheckCalibration   (2단계)
  srv /vision/detect_block       kitting_interfaces/srv/DetectBlock        (3단계)
  srv /vision/estimate_stock     kitting_interfaces/srv/EstimateStock      (3단계)
  srv /vision/locate_box         kitting_interfaces/srv/LocateBox          (4단계)
  srv /vision/inspect_box        kitting_interfaces/srv/InspectBox         (5단계)
  tf_static  <parent_frame> → <child_frame>   hand_eye.yaml 값이 있을 때만 (flange → camera_link)
  구독 (vision.yaml camera.*_topic) 컬러, 정렬된 깊이, camera_info, /tf, /tf_static
[설정] 파라미터 config_dir: kitting_bringup/config 폴더
       (default: "" → 설치된 kitting_bringup 의 config)
[사용] ros2 run kitting_vision vision
       (보통은 ros2 launch kitting_bringup kitting.launch.py mode:=real)
       하나씩 확인:  ros2 service call /vision/check_calibration \
                         kitting_interfaces/srv/CheckCalibration
[근거] D08 2절, D08 5절, D07 6.1, D06 2.2·9.3, hand_eye.yaml [실측 필요]
[!] fake_vision 과 함께 띄우지 않는다. 서비스 이름이 같다 (D06 9.3).
    launch 는 mode:=real 에서만 이 노드를 띄운다.
[!] 서비스 콜백은 영상을 기다리는 동안 멈춰 있다(grab). 그동안 영상·TF 콜백이 돌아야 하므로
    MultiThreadedExecutor 를 쓰고, 콜백 그룹을 셋으로 나눈다.
      서비스 그룹 (MutuallyExclusive): 서비스는 한 번에 하나만 (카메라가 하나라서)
      영상 그룹   (Reentrant):         컬러·깊이·camera_info 구독
      노드 기본 그룹:                  /tf, /tf_static 구독 (TransformListener)
[주의] 판정 모듈(marker·stock·inspector)이 rclpy 를 모르므로, 결과 코드 숫자는 codes.py 에 있다.
       이 파일이 시작할 때 메시지 상수와 맞춰 본다 (2번).
[단계별 콜백]
  1단계  _grab (frame_source 로 영상 묶음 받기), 영상·TF 실패는 206
  2단계  _on_check_calibration  (marker.check_calibration)
  3단계  _on_detect_block, _on_estimate_stock  (color_segmentation, block_analyzer, stock)
  4단계  _on_locate_box  (marker.locate_box)
  5단계  _on_inspect_box  (inspector.inspect_box). 지그 LocateBox 결과를 _box_reference 에
         기억해 두고 상자 움직임을 비교한다
  지금은 1단계만 들어 있다. 서비스 다섯 개 모두 _not_ready 로 206 을 돌려준다.
[설계서와의 차이]
  - 영상이나 TF 를 제때 못 받으면 206 NODE_TIMEOUT 으로 답한다
    (D07 3절 X1 과 같은 뜻, 새 코드 없음).
  - 판정을 아직 넣지 않은 서비스는 206 으로 답한다. C 는 2xx 라 즉시 정지하고 관리자를
    기다린다 (11-27 빈 틀과 같음, 새 코드 없음). 5단계에서는 이런 서비스가 없다.
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  x, y, z: 3차원 좌표 성분 (m). 어느 좌표계인지는 변수 이름이나 주석에 적었다
  qx, qy, qz, qw (xyzw): 쿼터니언(quaternion, 사원수) 성분. 회전을 숫자 4개로, w 가 실수부
  tx, ty, tz: 이동(translation) 성분 (m)
  rclpy: ROS 2 의 Python 클라이언트 라이브러리 (ROS Client Library for Python)
  msg: ROS 메시지 (kitting_interfaces/msg 폴더 이름에 맞춤). .msg 는 메시지 정의 파일
  srv: ROS 서비스 정의 (요청·응답 한 쌍). 콜백은 관례대로 request, response 로 받는다
  TF: ROS 2 의 좌표 변환(transform) 체계. 좌표계 사이 자세를 /tf, /tf_static 으로 나눈다
  sec, nanosec: ROS 시각 메시지(builtin_interfaces/Time)의 초, 나노초 필드
  ID, _id: 식별 번호(identifier). 예: slot_id 자리 이름(S1 등), frame_id 좌표계 이름
  이름 끝 단위: _m 미터, _mm 밀리미터, _deg 도, _s 초
  공유 yaml 키를 따른 짧은 이름: quat 쿼터니언
  args: 명령줄 인자(arguments) 목록. ROS 2 노드 main 의 관례 이름으로, rclpy.init 에 넘긴다
==============================================================================
"""

from __future__ import annotations

import os

import rclpy
from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import TransformStamped
from rclpy.callback_groups import MutuallyExclusiveCallbackGroup, ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from tf2_ros import StaticTransformBroadcaster

from kitting_interfaces.msg import HoleInspection, ResultCode, SlotStock
from kitting_interfaces.srv import (
    CheckCalibration,
    DetectBlock,
    EstimateStock,
    InspectBox,
    LocateBox,
)
from kitting_vision import codes
from kitting_vision.config import VisionConfig, VisionConfigError, load_vision_config
from kitting_vision.frame_source import FrameError, FrameSource
from kitting_vision.geometry import FrameBundle

#: 노드 이름 (README 6절 이름 규칙, D06 9.1)
NODE_NAME = "kitting_vision"
#: config_dir 파라미터가 비었을 때 설정을 찾는 패키지
BRINGUP_PACKAGE = "kitting_bringup"
#: 영상·TF 를 못 받았을 때의 결과 코드 (X1: 노드 무응답·카메라 통신 오류)
FRAME_FAIL_CODE = ResultCode.NODE_TIMEOUT
#: 판정을 아직 넣지 않은 서비스가 돌려주는 결과 코드 (11-27 빈 틀과 같음).
#: 206 NODE_TIMEOUT 은 2xx 라 C 가 즉시 정지한다. TODO(A): 5단계에서 이 값과 _not_ready 를 지운다
NOT_READY_CODE = ResultCode.NODE_TIMEOUT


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
            self.get_logger().fatal(f"[A] 설정 오류로 시작하지 않습니다: {error}")
            raise

        # ---------------- 2) 결과 코드 숫자 맞춰 보기 ----------------
        wrong = codes.check_against_interfaces(
            {"ResultCode": ResultCode, "SlotStock": SlotStock, "HoleInspection": HoleInspection}
        )
        if wrong:
            error_message = "codes.py 와 kitting_interfaces 상수가 다릅니다: " + "; ".join(wrong)
            self.get_logger().fatal(f"[A] {error_message}")
            raise VisionConfigError(error_message)

        # ---------------- 3) 실측 전 값 알림 ----------------
        for reason in self.config.not_ready():
            self.get_logger().warn(f"[A] 실측 전: {reason}")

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
            f"[A] kitting_vision 시작 (설정: {config_dir}, 영상: {self.config.topics.color}). "
            f"1단계라 서비스 5개가 모두 {NOT_READY_CODE}(NODE_TIMEOUT)으로 답합니다."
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
            f"[A] Hand-Eye 정적 TF 발행: {hand_eye.parent_frame} → {hand_eye.child_frame} "
            f"(보정 {hand_eye.measured_on or '날짜 없음'})"
        )

    # ---------------- 공통 ----------------

    def _grab(self, service: str) -> FrameBundle | None:
        """요청 하나에 쓸 영상 묶음을 받는다 (D08 2.3의 1 ~ 3).

        [호출] 서비스 콜백 다섯 개의 처음 (판정을 아직 넣지 않은 서비스는 _not_ready 안에서)
        [반환] FrameBundle. 영상·camera_info·TF 를 제때 못 받으면 None (호출한 쪽이 206 으로 답함)
        """
        now_s = self.get_clock().now().nanoseconds * 1e-9
        try:
            return self._frames.grab(now_s)
        except FrameError as error:
            last = self._frames.last_stamp()
            age = f"{now_s - last:.1f}초 전" if last is not None else "한 장도 없음"
            self.get_logger().error(
                f"[A] {service}: 영상 묶음 실패로 {FRAME_FAIL_CODE} 응답. {error} "
                f"(마지막 영상 {age})"
            )
            return None

    def _not_ready(self, service: str, detail: str) -> int:
        """판정을 아직 넣지 않은 서비스의 응답 코드를 정하고 로그를 남긴다.

        [호출] 판정을 아직 넣지 않은 서비스 콜백 (단계마다 줄어든다. 5단계에서 이 함수를 지운다)
        [인자] service: 서비스 이름, detail: 요청 내용 요약 (로그용)
        [반환] NOT_READY_CODE (206)
        [주의] 판정은 없지만 영상 묶음은 받아 본다. 영상·깊이·TF 가 들어오는지를 이 로그로
               확인한다 (못 받으면 _grab 이 이유를 error 로그로 남긴다).
        """
        bundle = self._grab(service)
        if bundle is not None:
            height, width = bundle.shape
            valid_percent = float(bundle.valid_mask().mean()) * 100.0
            camera_z = float(bundle.base_from_camera.translation[2])
            self.get_logger().info(
                f"[A] {service}: 영상 묶음 받음 ({width}x{height}, "
                f"깊이 있는 픽셀 {valid_percent:.0f}%, 카메라 높이 base z {camera_z:.3f} m)"
            )
        self.get_logger().warn(
            f"[A] {service}: 아직 판정을 넣지 않아 {NOT_READY_CODE}으로 답합니다 ({detail})"
        )
        return NOT_READY_CODE

    # ---------------- 00 자가 점검 (D08 5.1, 2단계) ----------------

    def _on_check_calibration(
        self, request: CheckCalibration.Request, response: CheckCalibration.Response
    ) -> CheckCalibration.Response:
        """기준 마커로 Hand-Eye 오차를 잰다.

        [호출] C 가 00 자가 점검에서 BOX_VIEW 로 보낸 뒤 한 번 (CheckCalibration.srv [순서])
        [반환] 지금은 206. TODO(A): 2단계에서 marker.check_calibration 으로 판정한다
        """
        response.code = self._not_ready("check_calibration", "기준 마커 측정 전")
        response.position_error_mm = 0.0
        response.angle_error_deg = 0.0
        return response

    # ---------------- 05 자리 관찰 (D08 5.2, 3단계) ----------------

    def _on_detect_block(
        self, request: DetectBlock.Request, response: DetectBlock.Response
    ) -> DetectBlock.Response:
        """자리 위 0.3 m 에서 다시 보고 집을 블록 하나를 고른다.

        [호출] C 가 GoPose(SLOT_VIEW_Sn) 뒤, 그리고 집은 뒤 재관찰 (DetectBlock.srv [순서])
        [반환] 지금은 206. TODO(A): 3단계에서 D08 5.2 판정 순서로 판정한다
        """
        detection = response.detection
        # 요청 값은 응답에 그대로 돌려준다 (BlockDetection.msg)
        detection.slot_id = request.slot_id
        detection.expected_item = request.expected_item
        detection.found = False
        response.code = self._not_ready(
            "detect_block", f"slot_id {request.slot_id}, expected_item {request.expected_item}"
        )
        return response

    # ---------------- 재고 측정 (D08 5.3, 3단계) ----------------

    def _on_estimate_stock(
        self, request: EstimateStock.Request, response: EstimateStock.Response
    ) -> EstimateStock.Response:
        """관찰 자세 하나에서 보이는 자리들의 재고를 잰다.

        [호출] C 가 GoPose(SHELF_VIEW_ALL 또는 SLOT_VIEW_Sn) 뒤 (EstimateStock.srv [순서])
        [반환] 지금은 206, slots 는 빈 목록. TODO(A): 3단계에서 D08 5.3 으로 판정한다
        """
        slots = ", ".join(request.slot_ids) or "보이는 자리 전부"
        response.code = self._not_ready(
            "estimate_stock", f"view_name {request.view_name}, slot_ids {slots}"
        )
        return response

    # ---------------- 상자 찾기 (D08 5.4, 4단계) ----------------

    def _on_locate_box(
        self, request: LocateBox.Request, response: LocateBox.Response
    ) -> LocateBox.Response:
        """상자 안 마커로 상자 종류·위치·구멍을 확인한다.

        [호출] C 가 05 상자 꺼내기에서 두 번 (BOX_STAGE_VIEW, BOX_VIEW. LocateBox.srv [순서])
        [반환] 지금은 206. TODO(A): 4단계에서 marker.locate_box 로 판정한다
        """
        response.code = self._not_ready(
            "locate_box", f"expected_box_type {request.expected_box_type}"
        )
        return response

    # ---------------- 상자 검사 (D08 5.5, 5단계) ----------------

    def _on_inspect_box(
        self, request: InspectBox.Request, response: InspectBox.Response
    ) -> InspectBox.Response:
        """상자 구멍을 검사한다 (끼운 직후 확인, 06 품질검사).

        [호출] C 가 GoPose(BOX_VIEW) 뒤. LocateBox(지그)를 먼저 부른다 (InspectBox.srv [순서])
        [반환] 지금은 206. TODO(A): 5단계에서 inspector.inspect_box 로 판정한다
        """
        holes = ", ".join(str(item.hole_index) for item in request.expected) or "없음"
        response.code = self._not_ready("inspect_box", f"구멍 {holes}")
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
