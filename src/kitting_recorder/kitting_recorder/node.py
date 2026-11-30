"""ROS 토픽을 SQLite와 주문 보고서로 저장하는 노드."""

# 파이썬 기본 라이브러리
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# ros2라이브러리
import rclpy
from builtin_interfaces.msg import Time
from kitting_interfaces.msg import InventoryState, OrderReport, TaskEvent # 프로젝트에서 직접정의된 사용자정의메세지 사용
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy

# 다른 파이썬 파일과 연결(node.py에서 다른것들을 많이 연결하네)
from .database import RecorderDatabase
from .report_writer import ReportWriter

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
        # 검사 기록 찾기
        inspections = [
            row
            for row in attempts
            if row["hole_index"] == hole_index and row["stage"] == "inspect"
        ]
        inspect_code = inspections[-1]["code"] if inspections else None
        # 최종 상태 결정
        if hole_index in skipped:
            status = "SKIPPED"
        elif hole_index in manual:
            status = "MANUAL"
        elif inspect_code == 0:
            status = "DONE"
        else:
            status = "FAILED"
        return {
            "hole_index": hole_index,
            "item_code": item_code,
            "status": status,
            "inspect_code": inspect_code,
        }

    # 작업 이벤트 저장 /task/event 토픽에 메시지가 들어오면 실행되는 함수
    def _on_event(self, message: TaskEvent) -> None:
        try:
            self.database.save_event(
                {
                    "stamp": time_to_iso(message.header.stamp),
                    "order_id": message.order_id,
                    "level": enum_name(
                        EVENT_LEVEL_NAMES, int(message.level), "LEVEL"
                    ),
                    "code": int(message.code),
                    "case_id": message.case_id,
                    "text": message.text,
                }
            )
        except Exception as error:
            self.get_logger().error(f"이벤트 기록 실패: {error}")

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
