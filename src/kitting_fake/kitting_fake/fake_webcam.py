"""
==============================================================================
fake_webcam.py
W(kitting_webcam)를 대신하는 가짜 노드다.

지금은 패키지 뼈대다. 노드를 띄우고 시작 로그 한 줄만 남긴다.
토픽, 서비스, 액션, 로직은 담당 파트가 작업 브랜치에서 더한다.

[담당] C (박준영)
[연결] 아직 없음. 만들 것: /webcam/check_held_block 서비스
[설정] 아직 없음. 읽을 파일: fake_scenarios/<이름>.yaml
[사용] ros2 run kitting_fake fake_webcam
[근거] D06 9.1
[설계서와의 차이] 없음 (뼈대)
==============================================================================
"""

import rclpy
from rclpy.node import Node


class FakeWebcam(Node):
    """fake_webcam 노드 (뼈대)."""

    def __init__(self) -> None:
        super().__init__("fake_webcam")
        # TODO(C): 발행, 구독, 서비스, 액션을 여기에 만든다.
        self.get_logger().info("fake_webcam 시작 (뼈대)")


def main(args=None) -> None:
    """노드를 띄우고 Ctrl+C 를 누를 때까지 돌린다."""
    rclpy.init(args=args)
    node = FakeWebcam()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass  # Ctrl+C 는 정상 종료로 본다
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
