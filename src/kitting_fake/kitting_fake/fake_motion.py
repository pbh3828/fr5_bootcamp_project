"""
==============================================================================
fake_motion.py
B(kitting_motion)가 완성되기 전까지 B를 대신하는 가짜 노드다.

지금은 패키지 뼈대다. 노드를 띄우고 시작 로그 한 줄만 남긴다.
토픽, 서비스, 액션, 로직은 담당 파트가 작업 브랜치에서 더한다.

[담당] C (박준영)
[연결] 아직 없음. 만들 것: B와 같은 이름의 액션 3종과 서비스, /robot/status
[설정] 아직 없음. 읽을 파일: fake_scenarios/<이름>.yaml
[사용] ros2 run kitting_fake fake_motion
[근거] D06 9.1
[설계서와의 차이] 없음 (뼈대)
==============================================================================
"""

import rclpy
from rclpy.node import Node


class FakeMotion(Node):
    """fake_motion 노드 (뼈대)."""

    def __init__(self) -> None:
        super().__init__("fake_motion")
        # TODO(C): 발행, 구독, 서비스, 액션을 여기에 만든다.
        self.get_logger().info("fake_motion 시작 (뼈대)")


def main(args=None) -> None:
    """노드를 띄우고 Ctrl+C 를 누를 때까지 돌린다."""
    rclpy.init(args=args)
    node = FakeMotion()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass  # Ctrl+C 는 정상 종료로 본다
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
