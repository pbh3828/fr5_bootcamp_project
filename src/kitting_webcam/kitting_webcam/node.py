"""
==============================================================================
node.py
고정 웹캠(C920) 영상을 발행하고 이송 중 든 블록을 확인하는 노드다.

지금은 패키지 뼈대다. 노드를 띄우고 시작 로그 한 줄만 남긴다.
토픽, 서비스, 액션, 로직은 담당 파트가 작업 브랜치에서 더한다.

[담당] W (D 박봉현 담당)
[연결] 아직 없음. 만들 것: /webcam/image_raw 발행, /webcam/check_held_block 서비스 (이송 확인 사용은 미정)
[설정] 아직 없음. 읽을 파일: webcam.yaml
[사용] ros2 run kitting_webcam webcam
[근거] D05 4절, D07 6.2
[설계서와의 차이] 없음 (뼈대)
==============================================================================
"""

import rclpy
from rclpy.node import Node


class KittingWebcam(Node):
    """kitting_webcam 노드 (뼈대)."""

    def __init__(self) -> None:
        super().__init__("kitting_webcam")
        # TODO(D): 발행, 구독, 서비스, 액션을 여기에 만든다.
        self.get_logger().info("kitting_webcam 시작 (뼈대)")


def main(args=None) -> None:
    """노드를 띄우고 Ctrl+C 를 누를 때까지 돌린다."""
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
