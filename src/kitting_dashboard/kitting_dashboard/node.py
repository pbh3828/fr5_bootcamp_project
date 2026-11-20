"""
==============================================================================
node.py
주문·작업 현황·재고·기록 화면을 내는 대시보드 서버 노드다.

지금은 패키지 뼈대다. 노드를 띄우고 시작 로그 한 줄만 남긴다.
토픽, 서비스, 액션, 로직은 담당 파트가 작업 브랜치에서 더한다.

[담당] D (박봉현)
[연결] 아직 없음. 만들 것: C의 서비스 3종 호출과 토픽 구독, 화면 E-STOP만 B의 /motion/emergency_stop 직접 호출
[설정] 아직 없음. 읽을 파일: products.yaml, boxes.yaml
[사용] ros2 run kitting_dashboard dashboard
[근거] D05 4절, D11
[설계서와의 차이] 없음 (뼈대)
==============================================================================
"""

import rclpy
from rclpy.node import Node


class KittingDashboard(Node):
    """kitting_dashboard 노드 (뼈대)."""

    def __init__(self) -> None:
        super().__init__("kitting_dashboard")
        # TODO(D): 발행, 구독, 서비스, 액션을 여기에 만든다.
        self.get_logger().info("kitting_dashboard 시작 (뼈대)")


def main(args=None) -> None:
    """노드를 띄우고 Ctrl+C 를 누를 때까지 돌린다."""
    rclpy.init(args=args)
    node = KittingDashboard()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass  # Ctrl+C 는 정상 종료로 본다
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
