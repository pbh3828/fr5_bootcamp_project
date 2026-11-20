"""
==============================================================================
node.py
고정 웹캠 노드 kitting_webcam 의 ROS 부분이다 (파트 W, D 담당).

USB 웹캠(Logitech C920) 영상을 /webcam/image_raw 로 발행하고, C가 부르면 로봇이 들고
있는 블록의 색·크기를 판정한다. 판정 자체는 순수 모듈(held_block.py)에 있고, 카메라를
다루는 코드는 camera.py 에 있다. 이 파일은 그 둘을 토픽과 서비스에 잇는 일만 한다.

[연결]
  발행 (W → D)
    /webcam/image_raw        sensor_msgs/Image (bgr8)  reliable, depth 1, webcam.yaml 의 fps
                             화면은 web_video_server 를 거쳐 본다 (셀 감시 영상)
  서비스 서버 (C가 호출)
    /webcam/check_held_block CheckHeldBlock  이송 중간 검사 (검사 지점 2)
                             code: 0 OK / 106 HELD_BLOCK_MISMATCH / 103 EMPTY_GRASP /
                                   206 NODE_TIMEOUT
  구독·액션: 없음
[순서] 촬영 스레드: 카메라에서 영상을 계속 읽어 마지막 한 장을 들고 있는다
       발행 타이머: 새 영상이 있으면 /webcam/image_raw 로 낸다
       서비스: 마지막 영상의 판단 영역을 HSV 로 바꿔 held_block.check_held_block() 에 넘긴다
[설정] 파라미터 (괄호 안은 기본값)
    config_dir ("")   kitting_bringup/config 폴더. 비우면 설치된 패키지에서 찾는다
                      그 안의 webcam.yaml (과 있으면 products.yaml)
    device ("")       장치 번호나 경로. 비우면 webcam.yaml 의 camera.device
    width (0), height (0)  영상 크기 (픽셀). 0이면 webcam.yaml 의 값
    fps (0.0)         초당 장 수. 0이면 webcam.yaml 의 값
    draw_roi (false)  발행하는 영상에 판단 영역 네모를 그릴지 (ROI 를 잡을 때만 켠다)
[사용] ros2 run kitting_webcam webcam
       ROI 를 잡을 때:  ros2 run kitting_webcam webcam --ros-args -p draw_roi:=true
       보통은 ros2 launch kitting_bringup kitting.launch.py mode:=real
[근거] D07 4절 (/webcam/image_raw)·6.2 (CheckHeldBlock), D06 4.2·6절, D12 7.4, D05 4절,
       FR-305, FR-603, D02 7절 T3·T4
[!] 이송 확인 사용은 미정이다 (D06 11절 6번, D07 9절 7번). 쓰지 않으면 C가 task.yaml 의
    use_webcam 을 끄고 서비스를 부르지 않는다. 그때 이 노드는 영상만 발행한다.
    서비스는 그때도 떠 있으며, 판단 영역이 실측 전(null)이면 206 을 돌려준다.
[설계서와의 차이]
    1) 판정 방법과 webcam.yaml 의 키는 설계서에 없어 여기서 정했다 (held_block.py 머리말).
    2) 카메라를 열지 못해도 노드를 끝내지 않고 주기적으로 다시 연다. 웹캠 케이블이
       빠졌다 꽂혀도 영상이 돌아오게 하려는 것이다 (제안).
==============================================================================
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import replace
from typing import Any

import rclpy
from ament_index_python.packages import get_package_share_directory
from cv_bridge import CvBridge
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import Image

from kitting_interfaces.srv import CheckHeldBlock
from kitting_webcam import camera, held_block
from kitting_webcam.config import ConfigError, WebcamConfig, load_config

#: 영상 토픽 이름 (11/18 확정, D07 4절)
IMAGE_TOPIC = "/webcam/image_raw"
#: 서비스 이름 (11/18 확정, D07 6.2)
CHECK_SERVICE = "/webcam/check_held_block"


class KittingWebcam(Node):
    """고정 웹캠 노드. 노드 이름은 kitting_webcam (11/18 확정)."""

    def __init__(self) -> None:
        super().__init__("kitting_webcam")

        # ---------------- 1) 파라미터와 설정 ----------------
        #: 설정 폴더. 비우면 설치된 kitting_bringup 의 config 를 쓴다 (default: "")
        self.declare_parameter("config_dir", "")
        #: 장치 번호나 경로. 비우면 webcam.yaml 의 값 (default: "")
        self.declare_parameter("device", "")
        #: 영상 크기 (픽셀). 0이면 webcam.yaml 의 값 (default: 0)
        self.declare_parameter("width", 0)
        self.declare_parameter("height", 0)
        #: 초당 장 수 (Hz). 0이면 webcam.yaml 의 값 (default: 0.0)
        self.declare_parameter("fps", 0.0)
        #: 발행하는 영상에 판단 영역 네모를 그릴지 (default: false)
        self.declare_parameter("draw_roi", False)

        config_dir = self.get_parameter("config_dir").get_parameter_value().string_value
        if not config_dir:
            config_dir = os.path.join(get_package_share_directory("kitting_bringup"), "config")
        try:
            #: webcam.yaml 을 읽은 설정 (파라미터로 덮어쓴 값 포함)
            self.cfg: WebcamConfig = self._with_overrides(load_config(config_dir))
        except ConfigError as e:
            # 설정이 틀리면 시작하지 않는다. 이유는 fatal 로그로 남긴다.
            self.get_logger().fatal(str(e))
            raise
        self._draw_roi: bool = bool(self.get_parameter("draw_roi").value)
        self._warn_unmeasured()

        # ---------------- 2) 촬영 상태 ----------------
        #: sensor_msgs/Image ↔ OpenCV 그림 변환기
        self._bridge = CvBridge()
        #: 마지막 영상(BGR)과 읽은 시각(s, time.monotonic). 아직 없으면 None
        self._frame: Any = None
        self._frame_at: float = 0.0
        #: 마지막으로 발행한 영상의 시각. 같은 영상을 두 번 내지 않는 데 쓴다
        self._published_at: float = 0.0
        #: 촬영 스레드와 콜백이 _frame 을 함께 만지므로 잠근다
        self._lock = threading.Lock()
        #: 노드를 닫을 때 촬영 스레드를 멈추는 신호
        self._stop = threading.Event()

        # ---------------- 3) 발행과 서비스 (D07 4절, 6.2) ----------------
        # reliable, depth 1: 받는 쪽(web_video_server)이 reliable 이든 best effort 든 연결되고,
        # 밀린 영상을 쌓아 두지 않는다.
        self._pub = self.create_publisher(
            Image, IMAGE_TOPIC, QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE)
        )
        # TODO(D): 웹캠 위치와 이송 확인 사용은 미정이다 (D06 11절 6번, D07 9절 7번).
        #          쓰지 않기로 정해져도 서비스는 그대로 둔다 (C가 use_webcam 을 끄면 불리지
        #          않는다). 쓰기로 정해지면 webcam.yaml 의 held_block_check 를 실측해 채운다.
        self.create_service(CheckHeldBlock, CHECK_SERVICE, self._on_check_held_block)
        #: 발행 타이머 (webcam.yaml camera.fps, 기본 10 Hz)
        self.create_timer(1.0 / self.cfg.camera.fps, self._on_publish_timer)

        # ---------------- 4) 촬영 스레드 ----------------
        # daemon=True: 주 스레드가 끝나면 이 스레드도 함께 끝난다.
        self._thread = threading.Thread(target=self._capture_loop, daemon=True)
        self._thread.start()

        cam = self.cfg.camera
        self.get_logger().info(
            f"kitting_webcam 시작 (설정: {config_dir}, 장치: {cam.device}, "
            f"{cam.width_px}x{cam.height_px} @ {cam.fps:g} Hz)"
        )

    # ==================== 도우미 ====================
    def _with_overrides(self, cfg: WebcamConfig) -> WebcamConfig:
        """파라미터로 준 장치·크기·fps 를 webcam.yaml 값 위에 덮어쓴다.

        [주의] replace: frozen dataclass 는 값을 바꿀 수 없어, 일부만 바꾼 사본을 만든다.
        """
        cam = cfg.camera
        device = self.get_parameter("device").get_parameter_value().string_value
        if device:
            # 숫자로만 된 글자("2")는 장치 번호로 본다
            cam = replace(cam, device=int(device) if device.isdigit() else device)
        width = int(self.get_parameter("width").value)
        height = int(self.get_parameter("height").value)
        fps = float(self.get_parameter("fps").value)
        if width > 0:
            cam = replace(cam, width_px=width)
        if height > 0:
            cam = replace(cam, height_px=height)
        if fps > 0.0:
            cam = replace(cam, fps=fps)
        return replace(cfg, camera=cam)

    def _warn_unmeasured(self) -> None:
        """webcam.yaml 에 실측 전(null) 값이 남았으면 한 번 알린다."""
        missing = self.cfg.check.missing()
        if missing:
            self.get_logger().warn(
                f"webcam.yaml 의 {', '.join(missing)} 가 null 입니다. 영상은 발행하지만 "
                f"{CHECK_SERVICE} 는 206 을 돌려줍니다 (실측 전)."
            )
        if not self.cfg.check.size_area_px:
            self.get_logger().warn(
                "webcam.yaml 의 held_block_check.size_area_px 가 모두 null 입니다. "
                "같은 색의 1x1 과 1x2 는 구별하지 않고 색만 봅니다."
            )
        if not self.cfg.colors_measured_on:
            self.get_logger().warn(
                "webcam.yaml 의 colors 는 시작값입니다 (measured_on 이 비어 있음). "
                "셀 조명에서 실물 블록으로 맞춰 주세요."
            )

    # ==================== 촬영 스레드 ====================
    def _capture_loop(self) -> None:
        """카메라에서 영상을 계속 읽어 마지막 한 장을 들고 있는다.

        [호출] 노드가 뜰 때 시작한 스레드 하나가 노드가 닫힐 때까지 돈다
        [주의] 읽기(capture.read)는 다음 영상이 올 때까지 기다리므로 ROS 콜백을 막지 않게
               따로 스레드에서 한다. 열지 못하거나 reopen_after_s 넘게 영상이 없으면
               닫고 다시 연다.
        """
        cam = self.cfg.camera
        capture = None
        last_ok = time.monotonic()
        while not self._stop.is_set():
            if capture is None:
                capture = camera.open_camera(cam)
                if not capture.isOpened():
                    capture.release()
                    capture = None
                    self.get_logger().error(
                        f"웹캠을 열지 못했습니다 (장치: {cam.device}). "
                        f"{cam.reopen_after_s:g}초 뒤 다시 엽니다.",
                        throttle_duration_sec=10.0,  # 같은 로그를 10초에 한 번만 남긴다
                    )
                    self._stop.wait(cam.reopen_after_s)
                    continue
                failed = camera.apply_settings(capture, cam)
                width, height = camera.actual_size(capture)
                self.get_logger().info(f"웹캠 열림: 실제 영상 크기 {width}x{height}")
                if failed:
                    self.get_logger().warn(f"웹캠이 받지 않은 설정: {', '.join(failed)}")
                if (width, height) != (cam.width_px, cam.height_px):
                    self.get_logger().warn(
                        f"요청한 크기 {cam.width_px}x{cam.height_px} 와 다릅니다. "
                        "roi_px 는 실제 영상 크기 기준으로 잡아야 합니다."
                    )
                last_ok = time.monotonic()

            ok, frame = capture.read()
            now = time.monotonic()
            if ok and frame is not None:
                last_ok = now
                with self._lock:  # with: 블록을 나갈 때 잠금을 자동으로 푼다
                    self._frame, self._frame_at = frame, now
            elif now - last_ok > cam.reopen_after_s:
                self.get_logger().error("웹캠 영상이 끊겼습니다. 장치를 다시 엽니다.")
                capture.release()
                capture = None
            else:
                self._stop.wait(0.05)  # 읽기 실패가 이어질 때 CPU 를 다 쓰지 않게 잠깐 쉰다
        if capture is not None:
            capture.release()

    def _latest_frame(self) -> tuple[Any, float]:
        """마지막 영상과 그 나이(s)를 돌려준다. 아직 없으면 (None, 무한대)."""
        with self._lock:
            if self._frame is None:
                return None, float("inf")
            return self._frame, time.monotonic() - self._frame_at

    # ==================== 콜백 ====================
    def _on_publish_timer(self) -> None:
        """새 영상이 있으면 /webcam/image_raw 로 발행한다.

        [호출] 타이머, webcam.yaml camera.fps 주기 (기본 10 Hz)
        """
        with self._lock:
            frame, frame_at = self._frame, self._frame_at
        if frame is None or frame_at == self._published_at:
            return  # 아직 영상이 없거나 이미 낸 영상이다
        self._published_at = frame_at
        roi = self.cfg.check.roi
        if self._draw_roi and roi is not None:
            frame = camera.draw_roi(frame, roi)  # 사본에 그린다. 판정용 원본은 그대로다
        msg = self._bridge.cv2_to_imgmsg(frame, encoding="bgr8")
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = self.cfg.camera.frame_id
        self._pub.publish(msg)

    def _on_check_held_block(
        self, request: CheckHeldBlock.Request, response: CheckHeldBlock.Response
    ) -> CheckHeldBlock.Response:
        """로봇이 들고 있는 블록의 색·크기를 판정한다.

        [호출] C가 GoPose(WEBCAM_CHECK) 뒤에 부를 때 (구멍마다 한 번, use_webcam 이 켜졌을 때)
        [인자] request.expected_item: 들고 있어야 할 품목 코드 (예: "1x2_purple")
        [반환] code: 0 / 106 / 103 / 206, block_visible, detected_item, confidence (D07 6.2)
               206 이 되는 경우: 영상이 없거나 frame_max_age_s 보다 오래됨, 판단 영역이나
               최소 넓이가 실측 전(null), 판단 영역이 영상 밖
        """
        check = self.cfg.check
        expected = request.expected_item
        frame, age = self._latest_frame()
        result = held_block.unavailable()
        if not check.ready:
            self.get_logger().error(
                f"든 블록 확인 불가 (206): webcam.yaml 의 {', '.join(check.missing())} 가 null",
                throttle_duration_sec=10.0,
            )
        elif frame is None or age > check.frame_max_age_s:
            self.get_logger().error(f"든 블록 확인 불가 (206): 웹캠 영상이 없음 (기대 {expected})")
        else:
            try:
                hsv_roi = camera.to_hsv_roi(frame, check.roi)
                obs = held_block.observe(hsv_roi, check)
                result = held_block.decide(expected, obs, check, self.cfg.items)
                # area 값은 size_area_px 와 min_block_area_px 를 실측할 때 읽는다 (webcam.yaml)
                self.get_logger().info(
                    f"든 블록 확인: 기대 {expected} → 인식 {result.detected_item or '모름'} "
                    f"(코드 {result.code}, 색 {obs.color or '모름'}, area={obs.area_px}, "
                    f"색 픽셀 합={obs.total_px}, 비율={obs.ratio:.2f}, "
                    f"신뢰도 {result.confidence:.2f})"
                )
            except ValueError as e:
                self.get_logger().error(f"든 블록 확인 불가 (206): {e}")
        response.code = result.code
        response.block_visible = result.block_visible
        response.detected_item = result.detected_item
        response.confidence = float(result.confidence)
        return response

    def destroy_node(self) -> None:
        """노드를 닫을 때 촬영 스레드를 멈추고 카메라를 놓는다."""
        self._stop.set()
        self._thread.join(timeout=2.0)
        super().destroy_node()


def main(args: list[str] | None = None) -> None:
    """노드를 단일 스레드 실행기로 돌린다."""
    rclpy.init(args=args)
    node = KittingWebcam()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass  # Ctrl+C 는 정상 종료로 본다
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
