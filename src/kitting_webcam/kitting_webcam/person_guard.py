"""웹캠으로 작업 영역의 사람을 찾아 로봇을 멈추는 노드 (person_guard).

[구독]  /webcam/image_raw (C922 영상, bgr8), /task/state (C 작업관리자 상태)
[호출]  /motion/emergency_stop (B, std_srvs/Trigger) — 화면 E-stop 과 같은 정지
[발행]  /person_guard/image (사람 상자·ROI 를 그린 확인용 영상, 대시보드 camera 또는 web_video_server 로 본다)
        /task/event (정지할 때 "[사람 감지] …" 한 줄. 대시보드 로그·기록에 남는다)
        [!] /task/event 는 원래 C 만 낸다(D07 5.2). 정지 원인을 화면에 남기려고 이 한 줄만 더한다 (12-03 박봉현)
[설정]  webcam.yaml 의 kitting_person_guard 묶음
[동작]  작업 상태가 watch_states(기본 RUNNING) 이고, watch_only_with_order 면 주문 번호가 있을 때만 본다
        (자가 점검은 RUNNING 이지만 주문 번호가 없어 감시하지 않는다). YOLO 로 사람(class 0)을 찾고,
        신뢰도가 confidence 이상인 사람이 ROI 와 겹치는 프레임이 consecutive_frames 번 이어지면
        /motion/emergency_stop 을 한 번 부른다. 로봇은 소프트 잠금 + StopMotion 으로 멈추고,
        C 가 '화면 E-STOP' 창을 연다. 다시 움직이려면 사람이 [정지 해제]를 누른다 (자동 해제 없음).
[주의]  인증된 안전 장치가 아니다. 카메라 끊김·가림·조명에 따라 놓칠 수 있으므로 본체 비상정지가
        1차 안전 수단이다. 오탐을 줄이려고 ROI·연속 프레임·신뢰도를 시연 전에 맞춘다.
[이력]  12-03 박봉현 신규 (문서 밖 추가)
"""
from __future__ import annotations

import time

import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
from sensor_msgs.msg import Image
from std_srvs.srv import Trigger

from .guard_logic import GuardLogic, boxes_in_roi, parse_watch_states, resolve_model_path, roi_ok

TASK_STATES = dict(IDLE=0, RUNNING=1, WAITING_OPERATOR=2, WAITING_RESTOCK=3,
                   SCANNING_INVENTORY=4, DONE=5, ABORTED=6)
PERSON_CLASS = 0  # COCO 'person'


def image_to_bgr(msg: Image) -> np.ndarray:
    """sensor_msgs/Image(bgr8·rgb8) → OpenCV BGR 배열. cv_bridge 없이 바꾼다."""
    if msg.encoding not in ("bgr8", "rgb8"):
        raise ValueError(f"지원하지 않는 영상 형식: {msg.encoding}")
    data = np.frombuffer(msg.data, dtype=np.uint8).reshape(msg.height, msg.step)
    frame = data[:, : msg.width * 3].reshape(msg.height, msg.width, 3)
    return frame[:, :, ::-1].copy() if msg.encoding == "rgb8" else frame.copy()


class PersonGuard(Node):
    def __init__(self) -> None:
        super().__init__("kitting_person_guard")
        p = self.declare_parameter
        self.enabled = bool(p("enabled", False).value)
        self.model_path = str(p("model_path", "models/yolo11n.pt").value)
        self.device = str(p("device", "cuda:0").value)
        self.confidence = float(p("confidence", 0.6).value)
        self.consecutive = int(p("consecutive_frames", 3).value)
        self.roi = [float(v) for v in p("roi_ratio", [0.0, 0.0, 1.0, 1.0]).value]
        self.process_hz = float(p("process_hz", 10.0).value)
        self.frame_max_age_s = float(p("frame_max_age_s", 1.0).value)
        self.watch_without_task_manager = bool(p("watch_without_task_manager", False).value)
        # 주문 번호가 있을 때만 감시한다. 자가 점검도 RUNNING 이지만 주문 번호가 없어 빠진다 (12-03)
        self.watch_only_with_order = bool(p("watch_only_with_order", True).value)
        watch_names = list(p("watch_states", ["RUNNING"]).value)
        image_topic = str(p("image_topic", "/webcam/image_raw").value)
        self.publish_debug = bool(p("publish_debug_image", True).value)

        problem = roi_ok(self.roi)
        if problem:
            raise ValueError(f"webcam.yaml kitting_person_guard.roi_ratio: {problem}")
        self.watch_states = parse_watch_states(watch_names, TASK_STATES)

        self.logic = GuardLogic(consecutive_frames=self.consecutive)
        self.task_state = None  # 아직 /task/state 를 받지 못함
        self.order_id = ""
        self.stop_conf = 0.0
        self.frame = None
        self.frame_at = 0.0
        self.stop_future = None
        self.model = None

        self.create_subscription(Image, image_topic, self._on_image, qos_profile_sensor_data)
        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.event_pub = None
        try:
            from kitting_interfaces.msg import TaskEvent, TaskState
            self.create_subscription(TaskState, "/task/state", self._on_task_state, latched)
            # 대시보드(task_link)와 recorder 가 reliable depth 50 으로 구독한다 (D07 9절)
            events = QoSProfile(depth=50, reliability=ReliabilityPolicy.RELIABLE)
            self.event_pub = self.create_publisher(TaskEvent, "/task/event", events)
            self._TaskEvent = TaskEvent
        except ImportError:
            self.get_logger().warning("kitting_interfaces 를 불러올 수 없어 /task/state 를 보지 않습니다")
        self.stop_client = self.create_client(Trigger, "/motion/emergency_stop")
        self.debug_pub = self.create_publisher(Image, "/person_guard/image", 1) if self.publish_debug else None

        if not self.enabled:
            self.get_logger().warning("사람 감지 정지가 꺼져 있습니다 (webcam.yaml kitting_person_guard.enabled: false)")
            return
        self._load_model()
        self.create_timer(1.0 / max(1.0, self.process_hz), self._on_timer)
        self.get_logger().info(
            f"사람 감지 정지 켜짐: 신뢰도 ≥ {self.confidence}, 연속 {self.consecutive} 프레임, "
            f"ROI {self.roi}, 감시 상태 {watch_names}, 모델 {self.model_path} ({self.device})")

    def _model_bases(self) -> list:
        """상대 경로 model_path 를 찾을 폴더들: 설치 share → 소스 패키지 폴더 → 홈 (12-03)."""
        import os

        bases = []
        try:
            from ament_index_python.packages import get_package_share_directory
            bases.append(get_package_share_directory("kitting_webcam"))
        except Exception:  # 설치되지 않은 상태(소스에서 바로 실행)
            pass
        bases.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # src/kitting_webcam
        bases.append("~")
        return bases

    def _load_model(self) -> None:
        from ultralytics import YOLO

        path, tried = resolve_model_path(self.model_path, self._model_bases())
        if path is None:
            raise FileNotFoundError(
                f"YOLO 모델 파일을 찾지 못했습니다 (webcam.yaml model_path: {self.model_path}). "
                f"찾아본 곳: {tried}. src/kitting_webcam/models/ 에 넣고 colcon build 했는지 확인하세요")
        self.get_logger().info(f"YOLO 모델: {path}")
        self.model_path = path
        self.model = YOLO(path)
        names = getattr(self.model, "names", {}) or {}
        if names.get(PERSON_CLASS) != "person":
            raise ValueError(f"{path} 의 0번 클래스가 person 이 아닙니다 ({names.get(PERSON_CLASS)}). "
                             "COCO 모델(예: yolo11n.pt)을 쓰세요")
        # 첫 추론은 느리므로 미리 한 번 돌린다 (CUDA 초기화)
        self.model.predict(np.zeros((360, 640, 3), np.uint8), classes=[PERSON_CLASS],
                           device=self.device, verbose=False)

    # ---------------- 콜백 ----------------
    def _on_image(self, msg: Image) -> None:
        self.frame = msg
        self.frame_at = time.monotonic()

    def _on_task_state(self, msg) -> None:
        self.task_state = int(msg.state)
        self.order_id = str(getattr(msg, "order_id", ""))

    def _watching(self) -> bool:
        if self.task_state is None:
            return self.watch_without_task_manager
        if self.watch_only_with_order and not self.order_id:
            return False  # 자가 점검 등 주문이 없는 동작
        return self.task_state in self.watch_states

    def _on_timer(self) -> None:
        if self.stop_future is not None and self.stop_future.done():
            self._on_stop_done()
        watch = self._watching()
        msg = self.frame
        fresh = msg is not None and time.monotonic() - self.frame_at <= self.frame_max_age_s
        if not fresh:
            # 영상이 없으면 판단할 수 없다. 세던 것은 버린다 (영상 끊김은 정지 사유로 보지 않는다)
            self.logic.update(watch, False)
            return
        try:
            frame = image_to_bgr(msg)
        except ValueError as exc:
            self.get_logger().error(str(exc), throttle_duration_sec=5.0)
            return
        hits = []
        if watch or self.publish_debug:
            hits = self._detect(frame)
        if self.logic.update(watch, bool(hits)):
            best = max(conf for _, conf in hits)
            self.stop_conf = best
            self.get_logger().warning(
                f"[사람 감지] 작업 영역에 사람 (신뢰도 {best:.2f}, 연속 {self.consecutive} 프레임) → 로봇 정지 요청")
            self._request_stop()
        if self.debug_pub is not None:
            self._publish_debug(frame, msg, hits, watch)

    def _detect(self, frame: np.ndarray) -> list:
        h, w = frame.shape[:2]
        result = self.model.predict(frame, classes=[PERSON_CLASS], conf=min(self.confidence, 0.25),
                                    device=self.device, verbose=False)[0]
        boxes = []
        for xyxy, conf in zip(result.boxes.xyxy.tolist(), result.boxes.conf.tolist()):
            boxes.append((tuple(float(v) for v in xyxy), float(conf)))
        self._last_boxes = boxes
        return boxes_in_roi(boxes, self.roi, w, h, self.confidence)

    def _request_stop(self) -> None:
        if not self.stop_client.service_is_ready():
            self.get_logger().error("[사람 감지] /motion/emergency_stop 이 없습니다. 본체 비상정지를 누르세요")
            self.logic.retry_later()
            return
        self.stop_future = self.stop_client.call_async(Trigger.Request())

    def _on_stop_done(self) -> None:
        future, self.stop_future = self.stop_future, None
        result = future.result()
        if result is not None and result.success:
            self.get_logger().warning(f"[사람 감지] 로봇 정지: {result.message}. 확인 후 [정지 해제]를 누르세요")
            self._publish_event(
                f"[사람 감지] 작업 영역에 사람이 보여 로봇을 멈췄습니다 (신뢰도 {self.stop_conf:.2f}). "
                "사람이 나간 것을 확인한 뒤 [정지 해제]를 누르세요")
        else:
            message = result.message if result is not None else "응답 없음"
            self.get_logger().error(f"[사람 감지] 정지 실패: {message}. 다시 요청합니다")
            self.logic.retry_later()

    def _publish_event(self, text: str) -> None:
        """대시보드 로그·기록에 정지 원인을 남긴다 (/task/event, 등급 CRITICAL = 빨강, 코드 210)."""
        if self.event_pub is None:
            return
        event = self._TaskEvent()
        event.header.stamp = self.get_clock().now().to_msg()
        event.level = self._TaskEvent.CRITICAL
        event.order_id = self.order_id
        event.code = 210  # ResultCode.SOFT_ESTOP (화면 E-STOP 과 같은 정지)
        event.case_id = "X4"
        event.text = text
        event.popup = False
        self.event_pub.publish(event)

    def _publish_debug(self, frame: np.ndarray, msg: Image, hits: list, watch: bool) -> None:
        import cv2

        h, w = frame.shape[:2]
        x1, y1, x2, y2 = self.roi
        roi_color = (0, 200, 255) if watch else (160, 160, 160)
        cv2.rectangle(frame, (int(x1 * w), int(y1 * h)), (int(x2 * w) - 1, int(y2 * h) - 1), roi_color, 2)
        hit_set = {box for box, _ in hits}
        for box, conf in getattr(self, "_last_boxes", []):
            color = (0, 0, 255) if box in hit_set else (0, 200, 0)
            bx1, by1, bx2, by2 = (int(v) for v in box)
            cv2.rectangle(frame, (bx1, by1), (bx2, by2), color, 2)
            cv2.putText(frame, f"person {conf:.2f}", (bx1, max(12, by1 - 4)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)
        state = "STOP SENT" if self.logic.tripped else ("WATCH" if watch else "IDLE")
        cv2.putText(frame, f"guard: {state} {self.logic.count}/{self.consecutive}", (8, 20),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, roi_color, 2)
        out = Image()
        out.header = msg.header
        out.height, out.width, out.encoding = h, w, "bgr8"
        out.step = w * 3
        out.data = frame.tobytes()
        self.debug_pub.publish(out)


def main(args=None) -> None:
    rclpy.init(args=args)
    node = PersonGuard()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
