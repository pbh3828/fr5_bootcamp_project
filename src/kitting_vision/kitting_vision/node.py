"""
==============================================================================
node.py
블록·상자·구멍을 인식하고 재고 개수를 추정하는 비전 노드다.

지금은 패키지 뼈대다. 노드를 띄우고 시작 로그 한 줄만 남긴다.
토픽, 서비스, 액션, 로직은 담당 파트가 작업 브랜치에서 더한다.

[담당] A (문강호)
[연결] 아직 없음. 만들 것: /vision/check_calibration, detect_block, estimate_stock, locate_box, inspect_box 서비스, 손목 끝 링크 → camera_link 정적 TF
[설정] 아직 없음. 읽을 파일: vision.yaml, products.yaml, boxes.yaml, cell.yaml
[사용] ros2 run kitting_vision vision
[근거] D05 4절, D08, D07 6.1
[설계서와의 차이] 없음 (뼈대)
==============================================================================
"""

import rclpy
from rclpy.node import Node


class KittingVision(Node):
    """kitting_vision 노드 (뼈대)."""

    def __init__(self) -> None:
        super().__init__("kitting_vision")
        # TODO(A): 발행, 구독, 서비스, 액션을 여기에 만든다.
        self.get_logger().info("kitting_vision 시작 (뼈대)")


def main(args=None) -> None:
    """노드를 띄우고 Ctrl+C 를 누를 때까지 돌린다."""
    rclpy.init(args=args)
    node = KittingVision()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass  # Ctrl+C 는 정상 종료로 본다
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
