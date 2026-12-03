"""ROS 토픽을 SQLite와 주문 보고서로 저장하는 노드.

12-03 추가 (문강호):
  - 구멍 상태는 hole_status.py 가 정한다. 시연 모드 주문의 구멍이 모두 FAILED 로 저장되던 문제를 고쳤다.
  - 실패·06 검사·구멍 완료 순간에 판정 그림(/vision/debug_image)과 웹캠 영상(/webcam/image_raw)을
    images/ 에 JPEG 로 저장하고 SQLite images 표에 적는다 (image_capture.py).
    파라미터: save_images, judge_image_topic, webcam_image_topic, judge_image_max_age_s,
              webcam_image_max_age_s, jpeg_quality
"""

# 파이썬 기본 라이브러리
from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# ros2라이브러리
import rclpy
from builtin_interfaces.msg import Time
from kitting_interfaces.msg import InventoryState, OrderReport, TaskEvent # 프로젝트에서 직접정의된 사용자정의메세지 사용
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import Image  # 12-03 추가: 영상 저장용

# 다른 파이썬 파일과 연결(node.py에서 다른것들을 많이 연결하네)
from . import image_capture
from .database import RecorderDatabase
from .hole_status import hole_status
from .report_writer import ReportWriter, utc_to_kst_text

# 상태 이름 정의
RESULT_NAMES = ("COMPLETE", "PARTIAL", "ABORTED", "FAILED")
EVENT_LEVEL_NAMES = ("INFO", "WARN", "CRITICAL", "HALT")
# 재고상태 이건 좀 손볼필요가 있을듯 
STOCK_LEVEL_NAMES = ("OK", "WARN", "CRITICAL", "EMPTY", "UNKNOWN")

# 보조함수 일단 뭔 역할만하는지 알고 넘어가기
#ros2 시간데이터를 일반적인 문자열으로 변환하는 함수(db나 저장소 저장하기전 시간 형식 통일하는 역할이래)
def time_to_iso(value: Time) -> str:
    moment = datetime.fromtimestamp(
        value.sec + value.nanosec / 1_000_000_000, tz=timezone.utc
    )
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")

# 숫자로 표현한 상태값을 문자열로 변환하는 함수
def enum_name(names: tuple[str, ...], value: int, prefix: str) -> str:
    return names[value] if 0 <= value < len(names) else f"{prefix}_{value}"


class KittingRecorder(Node):
    def __init__(self) -> None:
        super().__init__("kitting_recorder")
        # 파라미터 선언
        self.declare_parameter("data_dir", "~/kitting_data") # "~/kitting_data"는 기본값
        data_dir = Path(
            self.get_parameter("data_dir").get_parameter_value().string_value
        ).expanduser()
        #expanduser()는 ~를 현재 사용자의 홈 디렉터리로 변경
        
        # 저장폴더 생성                      
        data_dir.mkdir(parents=True, exist_ok=True)
        (data_dir / "reports").mkdir(exist_ok=True)
        (data_dir / "images").mkdir(exist_ok=True)
        # /home/pbh/kitting_data/ 그 하위에 reports와 images폴더 생성
        #현재 node.py에는 images 폴더를 생성하는 기능만 있고, 실제 이미지를 저장하는 코드는 없음(추가구현)
        
        #database.py 및 report_writer.py 연결
        self.database = RecorderDatabase(data_dir / "kitting.db")
        self.report_writer = ReportWriter(data_dir)
        # 12-03 추가: 예전 규칙(11-27)으로 FAILED 가 된 시연 구멍을 고친다. 고칠 것이 없으면 0
        repaired = self.database.repair_demo_holes()
        if repaired:
            self.get_logger().info(f"예전 규칙으로 FAILED 로 저장된 시연 구멍 {repaired}개를 DONE 으로 고쳤다")

        #ros2 qos설정
        #웹캠에서는 BEST_EFFORT를 사용했는데 여기서는 RELIABLE을 사용
        # durability=DurabilityPolicy.TRANSIENT_LOCAL
        #호환되는 Publisher가 이전에 발행한 메시지를 보관하여, 
        #나중에 연결된 Subscriber도 보관 중인 메시지를 받을 수 있도록 하는 설정

        reliable = QoSProfile(
            depth=50, 
            reliability=ReliabilityPolicy.RELIABLE
            )
        
        transient_10 = QoSProfile(
            depth=10,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )
        transient_1 = QoSProfile(
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )

        #subscrription 생성 -> 콜백함수
        self.create_subscription(
            OrderReport, 
            "/task/order_report", 
            self._on_order_report, 
            transient_10
        )

        self.create_subscription(
            TaskEvent, 
            "/task/event", 
            self._on_event, 
            reliable
            )
        
        self.create_subscription(
            InventoryState, 
            "/inventory/state", 
            self._on_inventory, 
            transient_1
        )
        self.get_logger().info(f"기록 DB 준비 완료: {self.database.path}")

        # ---------------- 12-03 추가: 실패·검사·구멍 완료 순간의 영상 저장 ----------------
        # 영상은 마지막 한 장만 들고 있다가, /task/event 가 '남길 순간'이면 JPEG 로 저장한다.
        # 받기만 하고 바꾸지 않으므로 평소 부담은 메시지를 받는 일뿐이다.
        self.data_dir = data_dir
        #: 영상 저장을 할지 (default: true). OpenCV 가 없으면 true 여도 쉰다
        self.save_images = bool(self.declare_parameter("save_images", True).value)
        #: 판정 그림이 이 시간(초)보다 오래되었으면 저장하지 않는다 (default: 10.0).
        #: 판정 그림은 비전 서비스 요청 하나에 한 장이라, 실패 직전의 판정이 몇 초 전일 수 있다
        self.judge_max_age_s = float(self.declare_parameter("judge_image_max_age_s", 10.0).value)
        #: 웹캠 영상이 이 시간(초)보다 오래되었으면 끊긴 것으로 보고 저장하지 않는다 (default: 2.0)
        self.webcam_max_age_s = float(self.declare_parameter("webcam_image_max_age_s", 2.0).value)
        #: JPEG 품질 1 ~ 100 (default: 85)
        self.jpeg_quality = int(self.declare_parameter("jpeg_quality", 85).value)
        judge_topic = str(self.declare_parameter("judge_image_topic", "/vision/debug_image").value)
        webcam_topic = str(self.declare_parameter("webcam_image_topic", "/webcam/image_raw").value)
        #: 영상 종류 → (마지막 메시지, 받은 시각 time.monotonic())
        self._latest_images: dict[str, tuple[Image, float]] = {}
        if self.save_images and not image_capture.OPENCV_READY:
            self.get_logger().warning("OpenCV(cv2)가 없어 영상 저장을 쉰다. 기록 DB 와 보고서는 그대로 남긴다")
            self.save_images = False
        if self.save_images:
            # 판정 그림: kitting_vision 이 reliable, depth 1 로 발행한다
            self.create_subscription(
                Image,
                judge_topic,
                lambda msg: self._keep_image("judge", msg),  # lambda: 이름 없는 한 줄 함수
                QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE),
            )
            # 웹캠: kitting_webcam 이 best effort, depth 1 로 발행한다 (reliable 로 받으면 연결되지 않는다)
            self.create_subscription(
                Image,
                webcam_topic,
                lambda msg: self._keep_image("webcam", msg),
                QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT),
            )
            self.get_logger().info(
                f"영상 저장 켜짐: 판정 그림 {judge_topic}, 웹캠 {webcam_topic} → {data_dir / 'images'}"
            )

    def destroy_node(self) -> bool:
        self.database.close()
        return super().destroy_node()

    # 주문 결과 저장
    # 핵심은 ROS 메시지를 SQLite와 JSON에서 사용하기 쉬운 Python 데이터로 변환
    # 콜백 함수 /task/order_report 토픽받는 함수
    def _on_order_report(self, message: OrderReport) -> None:
        try:
            # ROS 메시지에 들어있는 작업 시도 데이터를 Python 딕셔너리 리스트로 변환하는 코드
            attempts = [
                {
                    "stamp": time_to_iso(row.stamp),   # 작업 시간
                    "hole_index": int(row.hole_index), # 작업 대상 칸 번호
                    "item_code": row.item_code,        # 제품 또는 블록 코드
                    "attempt": int(row.attempt),       # 시도 횟수 
                    "stage": row.stage,                
                    "code": int(row.code),             # 처리 결과 코드
                    "case_id": row.case_id,            #예외상황 식별자
                    "operator_action": row.operator_action,   # 관리자 조치
                }
                for row in message.attempts
            ]

            skipped = {int(value) for value in message.skipped_holes}
            manual = {int(value) for value in message.manual_holes}
            # make_hole()함수에서 사용

            # 칸별 작업 결과 만들기 -> 주문 각 칸에 대한 최종 작업 상태를 만드는 코드
            # hole 박스에 넣을 공간
            holes = [
                self._make_hole(
                    int(item.hole_index),
                    item.item_code,
                    attempts,
                    skipped,
                    manual,
                )
                for item in message.items
                # message.items에 포함된 항목마다 _make_hole() 함수를 호출
            ]
            order = {
                "order_id": message.order_id,
                "box_type": message.box_type,
                "result": enum_name(RESULT_NAMES, int(message.result), "RESULT"),
                "started_at": time_to_iso(message.started_at),
                "finished_at": time_to_iso(message.finished_at),
                "n_attempts": len(attempts),
            }
            if not self.database.save_order(order, holes, attempts):
                self.get_logger().warning(
                    f"이미 저장된 주문이라 건너뜀: {message.order_id}"
                )
                return

            # report_writer.py로 보고서 전달
            report: dict[str, Any] = {
                **order,
                "items": [
                    {
                        "hole_index": int(item.hole_index),
                        "item_code": item.item_code,
                    }
                    for item in message.items
                ],
                "skipped_holes": sorted(skipped),
                "manual_holes": sorted(manual),
                "attempts": attempts,
                # 12-03 추가: 이 주문에서 저장한 영상 목록 (주문 이벤트가 보고서보다 먼저 오므로 이미 들어 있다)
                "images": self.database.images_for(message.order_id),
            }
            json_path, csv_path = self.report_writer.write(report)
            # 이 코드가 report_writer.py와 직접 연결되는 부분
            self.get_logger().info(
                f"주문 기록 완료: {message.order_id} ({json_path}, {csv_path})"
            )
        except Exception as error:  # 콜백 예외로 노드 전체가 종료되지 않게 기록한다.
            self.get_logger().error(f"주문 기록 실패: {error}")

    # 칸별 작업 상태 판별
    @staticmethod  # elf를 사용하지 않고 전달받은 데이터만으로 처리
    def _make_hole(
        hole_index: int,
        item_code: str,
        attempts: list[dict[str, Any]],
        skipped: set[int],
        manual: set[int],
    ) -> dict[str, Any]:
        # 12-03 수정: 판별 규칙은 hole_status.py 로 옮겼다 (ROS 없이 시험하려고).
        # 예전 규칙은 검사(stage inspect) 기록만 보아, 06 검사가 없는 시연 모드에서
        # 구멍이 모두 FAILED 가 되었다. 이제 검사 기록이 없으면 마지막 놓기(place) 성공을 본다.
        return hole_status(hole_index, item_code, attempts, skipped, manual)

    # 작업 이벤트 저장 /task/event 토픽에 메시지가 들어오면 실행되는 함수
    def _on_event(self, message: TaskEvent) -> None:
        try:
            event = {
                "stamp": time_to_iso(message.header.stamp),
                "order_id": message.order_id,
                "level": enum_name(
                    EVENT_LEVEL_NAMES, int(message.level), "LEVEL"
                ),
                "code": int(message.code),
                "case_id": message.case_id,
                "text": message.text,
            }
            self.database.save_event(event)
        except Exception as error:
            self.get_logger().error(f"이벤트 기록 실패: {error}")
            return
        # 12-03 추가: 남길 순간이면 영상을 저장한다. 실패해도 이벤트 기록은 이미 끝났다
        if self.save_images:
            self._capture_images(event, has_stock=len(message.stock_snapshot) > 0)

    # ---------------- 12-03 추가: 영상 저장 ----------------
    def _keep_image(self, source: str, msg: Image) -> None:
        """받은 영상 메시지를 그 종류의 '마지막 한 장'으로 바꿔 둔다 (변환·저장은 하지 않는다).

        [호출] judge_image_topic, webcam_image_topic 구독 콜백
        """
        self._latest_images[source] = (msg, time.monotonic())

    def _capture_images(self, event: dict[str, Any], has_stock: bool) -> None:
        """이벤트가 남길 순간이면 마지막 영상을 JPEG 로 저장하고 images 표에 적는다.

        [호출] _on_event (이벤트를 DB 에 적은 바로 뒤)
        [순서] 1) image_capture.capture_reason 으로 남길 순간인지 본다 (fail, inspect, hole_done)
               2) 그 순간에 맞는 영상 종류마다 마지막 한 장이 충분히 새것인지 본다
               3) BGR 로 바꿔 images/<날짜>/<주문>_<시각>_<이유>_<코드>_<종류>.jpg 로 저장한다
               4) images 표에 한 줄 적는다
        [주의] 영상이 없거나 오래되었으면 그 종류만 건너뛴다 (경고 로그 없음: 카메라를 안 켠 시험도 많다).
        """
        reason = image_capture.capture_reason(
            event["level"], event["code"], event["text"], has_stock
        )
        if reason is None:
            return
        now = time.monotonic()
        stamp_kst = utc_to_kst_text(event["stamp"])
        max_age = {"judge": self.judge_max_age_s, "webcam": self.webcam_max_age_s}
        for source in image_capture.CAPTURE_SOURCES[reason]:
            latest = self._latest_images.get(source)
            if latest is None or now - latest[1] > max_age[source]:
                continue
            msg = latest[0]
            try:
                image = image_capture.image_to_bgr(
                    msg.encoding, msg.height, msg.width, msg.step, msg.data
                )
                relative = image_capture.image_relative_path(
                    event["order_id"], stamp_kst, reason, event["code"], source
                )
                path = image_capture.unique_path(self.data_dir / relative)
                image_capture.save_jpeg(image, path, self.jpeg_quality)
                self.database.save_image(
                    {
                        "stamp": event["stamp"],
                        "order_id": event["order_id"],
                        "hole_index": image_capture.hole_from_text(event["text"]),
                        "reason": reason,
                        "code": event["code"],
                        "case_id": event["case_id"],
                        "source": source,
                        "path": path.relative_to(self.data_dir).as_posix(),
                    }
                )
                self.get_logger().info(f"영상 저장: {path.name}")
            except Exception as error:  # 영상 한 장 실패로 노드가 멈추지 않게 한다
                self.get_logger().error(f"영상 저장 실패 ({source}): {error}")

    # 재고 정보 저장 /inventory/state 토픽에서 재고 정보를 수신하면 실행
    def _on_inventory(self, message: InventoryState) -> None:
        try:
            rows = [
                {
                    "stamp": time_to_iso(slot.measured_at),
                    "slot_id": slot.slot_id,
                    "item_code": slot.item_code,
                    "count": int(slot.count),
                    "level": enum_name(
                        STOCK_LEVEL_NAMES, int(slot.level), "LEVEL"
                    ),
                    "source": slot.source,
                    "full_scan": bool(message.full_scan),
                }
                for slot in message.slots
            ]
            self.database.save_inventory(rows)
        except Exception as error:
            self.get_logger().error(f"재고 기록 실패: {error}")


def main(args: list[str] | None = None) -> None:
    rclpy.init(args=args)
    node = KittingRecorder() # 클래스
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
