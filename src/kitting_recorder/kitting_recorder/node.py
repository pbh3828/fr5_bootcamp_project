"""ROS 토픽을 SQLite와 주문 보고서로 저장하는 노드."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import rclpy
from builtin_interfaces.msg import Time
from kitting_interfaces.msg import InventoryState, OrderReport, TaskEvent
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy

from .database import RecorderDatabase
from .report_writer import ReportWriter


RESULT_NAMES = ("COMPLETE", "PARTIAL", "ABORTED", "FAILED")
EVENT_LEVEL_NAMES = ("INFO", "WARN", "CRITICAL", "HALT")
STOCK_LEVEL_NAMES = ("OK", "WARN", "CRITICAL", "EMPTY", "UNKNOWN")


def time_to_iso(value: Time) -> str:
    moment = datetime.fromtimestamp(
        value.sec + value.nanosec / 1_000_000_000, tz=timezone.utc
    )
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def enum_name(names: tuple[str, ...], value: int, prefix: str) -> str:
    return names[value] if 0 <= value < len(names) else f"{prefix}_{value}"


class KittingRecorder(Node):
    def __init__(self) -> None:
        super().__init__("kitting_recorder")
        self.declare_parameter("data_dir", "~/kitting_data")
        data_dir = Path(
            self.get_parameter("data_dir").get_parameter_value().string_value
        ).expanduser()
        data_dir.mkdir(parents=True, exist_ok=True)
        (data_dir / "reports").mkdir(exist_ok=True)
        (data_dir / "images").mkdir(exist_ok=True)

        self.database = RecorderDatabase(data_dir / "kitting.db")
        self.report_writer = ReportWriter(data_dir)

        reliable = QoSProfile(depth=50, reliability=ReliabilityPolicy.RELIABLE)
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
        self.create_subscription(
            OrderReport, "/task/order_report", self._on_order_report, transient_10
        )
        self.create_subscription(TaskEvent, "/task/event", self._on_event, reliable)
        self.create_subscription(
            InventoryState, "/inventory/state", self._on_inventory, transient_1
        )
        self.get_logger().info(f"기록 DB 준비 완료: {self.database.path}")

    def destroy_node(self) -> bool:
        self.database.close()
        return super().destroy_node()

    def _on_order_report(self, message: OrderReport) -> None:
        try:
            attempts = [
                {
                    "stamp": time_to_iso(row.stamp),
                    "hole_index": int(row.hole_index),
                    "item_code": row.item_code,
                    "attempt": int(row.attempt),
                    "stage": row.stage,
                    "code": int(row.code),
                    "case_id": row.case_id,
                    "operator_action": row.operator_action,
                }
                for row in message.attempts
            ]
            skipped = {int(value) for value in message.skipped_holes}
            manual = {int(value) for value in message.manual_holes}
            holes = [
                self._make_hole(
                    int(item.hole_index),
                    item.item_code,
                    attempts,
                    skipped,
                    manual,
                )
                for item in message.items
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
            self.get_logger().info(
                f"주문 기록 완료: {message.order_id} ({json_path}, {csv_path})"
            )
        except Exception as error:  # 콜백 예외로 노드 전체가 종료되지 않게 기록한다.
            self.get_logger().error(f"주문 기록 실패: {error}")

    @staticmethod
    def _make_hole(
        hole_index: int,
        item_code: str,
        attempts: list[dict[str, Any]],
        skipped: set[int],
        manual: set[int],
    ) -> dict[str, Any]:
        inspections = [
            row
            for row in attempts
            if row["hole_index"] == hole_index and row["stage"] == "inspect"
        ]
        inspect_code = inspections[-1]["code"] if inspections else None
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
    node = KittingRecorder()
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
