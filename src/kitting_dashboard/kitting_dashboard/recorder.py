"""
==============================================================================
recorder.py
기록 노드 kitting_recorder 의 ROS 부분이다 (파트 D).

보고서·이벤트·재고 토픽을 받아 SQLite 파일 하나와 주문별 보고서 파일(JSON, CSV)로
저장하고, 검사·실패 시점의 컬러 영상을 파일로 남긴다. 데이터베이스에 쓰는 노드는
이 노드 하나뿐이다 (11/18 확정, D06 7절). 표와 파일의 내용은 순수 모듈(db.py,
report_files.py)이 정하고, 이 파일은 토픽을 그 함수들에 잇는 일만 한다.

[연결]
  구독 (C → D)
    /task/order_report  OrderReport     reliable, transient local, depth 10
                        → orders, order_holes, attempts 표 + 보고서 JSON·CSV
    /task/event         TaskEvent       reliable, depth 50
                        → events 표 + (조건이 맞으면) 영상 한 장
    /inventory/state    InventoryState  reliable, transient local, depth 1
                        → inventory_log 표 (measured_at 이 바뀐 자리만)
    /task/state         TaskState       reliable, transient local, depth 1
                        → 저장하지 않는다. 영상 파일 이름의 구멍·단계·시도에만 쓴다 (D10 8.4)
  구독 (A의 카메라 → D)
    <image_topic>       sensor_msgs/Image  best effort, depth 1. 마지막 한 장만 들고 있는다
  발행·서비스: 없음
[순서] 이벤트 하나가 오면: 1) events 표에 넣는다 → 2) 영상을 저장할 때인지 본다
       (report_files.should_save_image) → 3) 들고 있던 마지막 영상을 JPEG 로 쓴다
[설정] 파라미터 (괄호 안은 기본값)
    data_dir ("~/kitting_data")   기록 폴더 (D06 7.1). 없으면 만든다
    image_topic ("/camera/camera/color/image_raw")  컬러 영상 토픽. 미정 (D10 11절 7번)
    save_images (true)            영상을 저장할지. false 면 영상 토픽을 구독하지 않는다
    jpeg_quality (90)             저장할 JPEG 품질. 범위 1 ~ 100
    image_max_age_s (2.0)         이보다 오래된 영상은 저장하지 않는다 (s)
[사용] ros2 run kitting_dashboard recorder
       보통은 ros2 launch kitting_bringup kitting.launch.py mode:=fake
[근거] D06 7절, D10 2.1·8.3·8.4, D07 4절·5.2, FR-601·602, NFR-11, 시험 DT-1~DT-3
[!] 다른 노드(대시보드 포함)는 kitting.db 에 쓰지 않는다. 읽기 전용으로만 연다.
[!] 단일 스레드 실행기로 돌린다. 콜백이 차례로 돌아 SQLite 연결 하나를 함께 써도 된다.
[설계서와의 차이]
    1) /task/state 도 구독한다. D10 8.4가 영상 파일 이름을 그 순간의 /task/state 에서
       가져오라고 했기 때문이다 (D06 7절의 구독 목록에는 없다).
    2) image_max_age_s 를 더했다 (제안). 카메라가 끊긴 뒤의 오래된 영상을 '검사 시점
       영상'으로 남기지 않기 위해서다.
    3) cv2 나 cv_bridge 가 없으면 영상 저장만 끄고 나머지 기록은 계속한다
       (mode:=fake 로 돌리는 PC에 OpenCV 가 없어도 기록이 되게 하려는 것이다).
==============================================================================
"""

from __future__ import annotations

from typing import Any

import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import Image

from kitting_dashboard import convert, db, report_files
from kitting_dashboard.timeutil import msg_stamp_to_utc_iso
from kitting_interfaces.msg import InventoryState, OrderReport, TaskEvent, TaskState


def _latched(depth: int) -> QoSProfile:
    """늦게 켠 구독자도 마지막 값을 받는 QoS (reliable + transient local, D07 2절)."""
    return QoSProfile(
        depth=depth,
        reliability=ReliabilityPolicy.RELIABLE,
        durability=DurabilityPolicy.TRANSIENT_LOCAL,
    )


class KittingRecorder(Node):
    """기록 노드. 노드 이름은 kitting_recorder (11/18 확정)."""

    def __init__(self) -> None:
        super().__init__("kitting_recorder")

        # ---------------- 1) 파라미터 ----------------
        #: 기록 폴더 (default: "~/kitting_data", D06 7.1)
        self.declare_parameter("data_dir", report_files.DEFAULT_DATA_DIR)
        # TODO(D): 카메라 토픽 이름은 미정이다 (D10 11절 7번, D07 9절 5번). A가 실물에서
        #          확인한 이름을 vision.yaml 과 이 파라미터에 같이 쓴다 (launch 에서 넘긴다).
        #: 검사 영상을 가져올 컬러 영상 토픽 (default: realsense2_camera 의 기본 이름)
        self.declare_parameter("image_topic", "/camera/camera/color/image_raw")
        #: 영상을 저장할지 (default: true)
        self.declare_parameter("save_images", True)
        #: JPEG 품질. 범위 1 ~ 100 (default: 90)
        self.declare_parameter("jpeg_quality", 90)
        #: 이보다 오래된 영상은 저장하지 않는다 (s). 범위 0.5 ~ 10 (default: 2.0)
        self.declare_parameter("image_max_age_s", 2.0)

        #: 기록 폴더 경로 (문자열, '~' 포함 가능)
        self._data_dir: str = self.get_parameter("data_dir").get_parameter_value().string_value
        self._jpeg_quality: int = int(self.get_parameter("jpeg_quality").value)
        self._image_max_age_s: float = float(self.get_parameter("image_max_age_s").value)
        image_topic = self.get_parameter("image_topic").get_parameter_value().string_value
        save_images = bool(self.get_parameter("save_images").value)

        # ---------------- 2) SQLite (D10 8.3) ----------------
        #: 기록용 연결. 이 노드만 쓴다. 표가 없으면 만든다
        self._conn = db.connect_rw(report_files.db_path(self._data_dir))
        #: 자리마다 마지막으로 기록한 measured_at. 바뀐 자리만 넣는 데 쓴다
        self._last_measured: dict[str, str] = db.load_last_measured(self._conn)

        # ---------------- 3) 영상 저장 준비 (D10 8.4) ----------------
        #: 마지막 /task/state (dict). 영상 파일 이름에 쓴다. 아직 없으면 None
        self._state: dict[str, Any] | None = None
        #: 마지막 컬러 영상 메시지와 받은 시각 (s). 아직 없으면 None
        self._image: Image | None = None
        self._image_seen_at: float = 0.0
        #: cv_bridge.CvBridge 와 cv2 모듈. 영상을 저장하지 않으면 None
        self._bridge: Any = None
        self._cv2: Any = None
        if save_images:
            self._load_opencv()

        # ---------------- 4) 구독 (D06 7절, D10 8.4) ----------------
        self.create_subscription(OrderReport, "/task/order_report", self._on_report, _latched(10))
        self.create_subscription(
            TaskEvent,
            "/task/event",
            self._on_event,
            QoSProfile(depth=50, reliability=ReliabilityPolicy.RELIABLE),
        )
        self.create_subscription(
            InventoryState, "/inventory/state", self._on_inventory, _latched(1)
        )
        self.create_subscription(TaskState, "/task/state", self._on_state, _latched(1))
        if self._cv2 is not None:
            # best effort, depth 1: 놓친 영상을 다시 받지 않고 늘 마지막 한 장만 받는다.
            # 카메라 쪽이 reliable 이든 best effort 든 이 구독과는 연결된다.
            self.create_subscription(
                Image,
                image_topic,
                self._on_image,
                QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT),
            )

        self.get_logger().info(
            f"kitting_recorder 시작 (기록 폴더: {report_files.data_root(self._data_dir)}, "
            f"영상: {image_topic if self._cv2 is not None else '저장 안 함'})"
        )

    # ==================== 도우미 ====================
    def _load_opencv(self) -> None:
        """cv2 와 cv_bridge 를 불러온다. 없으면 영상 저장만 끄고 경고를 남긴다."""
        try:
            # 함수 안에서 import 한다. 없어도 노드가 뜨게 하려는 것이다 (머리말 차이 3).
            import cv2
            from cv_bridge import CvBridge

            self._cv2, self._bridge = cv2, CvBridge()
        except ImportError as e:
            self.get_logger().warn(f"OpenCV 를 불러오지 못해 영상을 저장하지 않습니다: {e}")

    def _now_s(self) -> float:
        """지금 ROS 시각 (s)."""
        return self.get_clock().now().nanoseconds * 1e-9

    # ==================== 콜백 ====================
    def _on_report(self, msg: OrderReport) -> None:
        """보고서 하나를 SQLite 와 보고서 파일에 저장한다.

        [호출] /task/order_report 가 올 때마다 (주문이 끝날 때 1건. 이 노드를 다시 켜면
               최근 10건이 다시 온다)
        [근거] 같은 order_id 는 한 번만 저장한다 (D06 7.3, DT-1). 파일은 FR-601, DT-2
        """
        report = convert.order_report_to_dict(msg)
        order_id = report["order_id"]
        try:
            saved = db.insert_order_report(self._conn, report)
            if not saved:
                self.get_logger().info(f"주문 {order_id}: 이미 저장한 보고서라 건너뜁니다")
                return
            json_path, _ = report_files.write_report_files(self._data_dir, report)
        except Exception as e:  # noqa: BLE001  기록 실패로 노드가 죽지 않게 한다
            self.get_logger().error(f"주문 {order_id}: 보고서 저장 실패: {e!r}")
            return
        self.get_logger().info(
            f"주문 {order_id} 저장: 결과 {report['result_name']}, "
            f"시도 {len(report['attempts'])}건, 파일 {json_path}"
        )

    def _on_event(self, msg: TaskEvent) -> None:
        """이벤트 하나를 events 표에 넣고, 조건이 맞으면 영상 한 장을 저장한다.

        [호출] /task/event 가 올 때마다
        """
        event = convert.task_event_to_dict(msg)
        if not event["stamp"]:
            # C가 시각을 채우지 않았으면 받은 시각으로 기록한다 (기록을 잃지 않기 위해).
            event["stamp"] = msg_stamp_to_utc_iso(self.get_clock().now().to_msg())
        try:
            db.insert_event(self._conn, event)
        except Exception as e:  # noqa: BLE001
            self.get_logger().error(f"이벤트 저장 실패: {e!r} ({event['text']})")
        if report_files.should_save_image(event, self._state):
            self._save_image(event)

    def _on_inventory(self, msg: InventoryState) -> None:
        """재고표에서 새로 잰 자리만 inventory_log 에 넣는다.

        [호출] /inventory/state 가 올 때마다 (재고파악과 집기 때마다)
        """
        try:
            added = db.insert_inventory(
                self._conn, convert.inventory_to_dict(msg), self._last_measured
            )
        except Exception as e:  # noqa: BLE001
            self.get_logger().error(f"재고 기록 실패: {e!r}")
            return
        if added:
            self.get_logger().debug(f"재고 기록 {added}행")

    def _on_state(self, msg: TaskState) -> None:
        """마지막 셀 상태를 들고 있는다. [호출] /task/state 가 올 때마다."""
        self._state = convert.task_state_to_dict(msg)

    def _on_image(self, msg: Image) -> None:
        """마지막 컬러 영상 한 장을 들고 있는다. 변환은 저장할 때만 한다 (CPU 를 아낀다).

        [호출] 컬러 영상이 올 때마다 (카메라 주기)
        """
        self._image = msg
        self._image_seen_at = self._now_s()

    # ==================== 영상 저장 (D10 8.4) ====================
    def _save_image(self, event: dict[str, Any]) -> None:
        """들고 있던 마지막 영상을 JPEG 로 저장한다.

        [호출] _on_event 가 저장할 때라고 판단했을 때
        [주의] 검사 영상은 로봇이 BOX_VIEW 에 멈춘 동안 찍힌 것이어야 한다. 그래서 C는
               InspectBox 결과 이벤트를 낸 뒤에 다음 이동을 시작한다 (D10 8.4).
        """
        if self._cv2 is None:
            return
        age = self._now_s() - self._image_seen_at
        if self._image is None or age > self._image_max_age_s:
            self.get_logger().warn(
                f"영상이 없거나 오래되어 저장하지 않습니다 (이벤트: {event['text']})",
                throttle_duration_sec=10.0,  # 카메라가 없을 때 로그가 넘치지 않게 10초에 한 번
            )
            return
        path = report_files.image_path(self._data_dir, event, self._state)
        try:
            frame = self._bridge.imgmsg_to_cv2(self._image, desired_encoding="bgr8")
            path.parent.mkdir(parents=True, exist_ok=True)
            ok = self._cv2.imwrite(
                str(path), frame, [self._cv2.IMWRITE_JPEG_QUALITY, self._jpeg_quality]
            )
        except Exception as e:  # noqa: BLE001
            self.get_logger().error(f"영상 저장 실패: {e!r} ({path})")
            return
        if ok:
            self.get_logger().info(f"영상 저장: {path}")
        else:
            self.get_logger().error(f"영상 저장 실패: {path}")

    def destroy_node(self) -> None:
        """노드를 닫을 때 SQLite 연결도 닫는다."""
        self._conn.close()
        super().destroy_node()


def main(args: list[str] | None = None) -> None:
    """노드를 단일 스레드 실행기로 돌린다."""
    rclpy.init(args=args)
    node = KittingRecorder()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass  # Ctrl+C 는 정상 종료로 본다
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
