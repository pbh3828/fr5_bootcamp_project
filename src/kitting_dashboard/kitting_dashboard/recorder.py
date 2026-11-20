"""
==============================================================================
recorder.py
보고서·이벤트·재고를 SQLite와 보고서 파일로 저장하는 기록 노드다. 기록은 이 노드만 한다.

지금은 패키지 뼈대다. 노드를 띄우고 시작 로그 한 줄만 남긴다.
토픽, 서비스, 액션, 로직은 담당 파트가 작업 브랜치에서 더한다.

[담당] D (박봉현)
[연결] 아직 없음. 만들 것: /task/order_report, /task/event, /inventory/state 구독
[설정] 아직 없음. 읽을 파일: 없음
[사용] ros2 run kitting_dashboard recorder
[근거] D06 7절, D10 8절
[설계서와의 차이] 없음 (뼈대)
==============================================================================
"""

import rclpy
from rclpy.node import Node


class KittingRecorder(Node):
    """kitting_recorder 노드 (뼈대)."""

    def __init__(self) -> None:
        super().__init__("kitting_recorder")
        # TODO(D): 발행, 구독, 서비스, 액션을 여기에 만든다.
        self.get_logger().info("kitting_recorder 시작 (뼈대)")


def main(args=None) -> None:
    """노드를 띄우고 Ctrl+C 를 누를 때까지 돌린다."""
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
