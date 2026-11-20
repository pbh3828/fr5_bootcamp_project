"""
==============================================================================
node.py
주문 검사, 순서 계획, 행동 트리 실행, 재시도·정지·보충 대기 판단을 맡는 작업 흐름 노드다.

지금은 패키지 뼈대다. 노드를 띄우고 시작 로그 한 줄만 남긴다.
토픽, 서비스, 액션, 로직은 담당 파트가 작업 브랜치에서 더한다.

[담당] C (박준영)
[연결] 아직 없음. 만들 것:
       발행 /task/state, /task/event, /task/prompt, /task/order_report, /inventory/state
       서비스 /order/submit, /operator/command, /inventory/request_scan
       A·B·W의 서비스와 액션 클라이언트
[설정] 아직 없음. 읽을 파일: task.yaml, products.yaml, boxes.yaml, cell.yaml
[사용] ros2 run kitting_task_manager task_manager
[근거] D05 4절, D10, D07
[설계서와의 차이] 없음 (뼈대)
==============================================================================
"""

import rclpy
from rclpy.node import Node


class KittingTaskManager(Node):
    """kitting_task_manager 노드 (뼈대)."""

    def __init__(self) -> None:
        super().__init__("kitting_task_manager")
        # TODO(C): 발행, 구독, 서비스, 액션을 여기에 만든다.
        self.get_logger().info("kitting_task_manager 시작 (뼈대)")


def main(args=None) -> None:
    """노드를 띄우고 Ctrl+C 를 누를 때까지 돌린다."""
    rclpy.init(args=args)
    node = KittingTaskManager()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass  # Ctrl+C 는 정상 종료로 본다
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
