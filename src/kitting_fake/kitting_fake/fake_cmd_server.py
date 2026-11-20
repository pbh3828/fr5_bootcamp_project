"""
==============================================================================
fake_cmd_server.py
Command Server를 대신해 B의 진짜 노드를 로봇 없이 돌리게 하는 가짜 노드다.

지금은 패키지 뼈대다. 노드를 띄우고 시작 로그 한 줄만 남긴다.
토픽, 서비스, 액션, 로직은 담당 파트가 작업 브랜치에서 더한다.

[담당] C (박준영)
[연결] 아직 없음. 만들 것: /fairino_remote_command_service, /nonrt_state_data
[설정] 아직 없음. 읽을 파일: 없음
[사용] ros2 run kitting_fake fake_cmd_server
[근거] D06 9.1, D09 10.2
[설계서와의 차이] 없음 (뼈대)
==============================================================================
"""

import rclpy
from rclpy.node import Node


class FakeCmdServer(Node):
    """fake_cmd_server 노드 (뼈대)."""

    def __init__(self) -> None:
        super().__init__("fake_cmd_server")
        # TODO(C): 발행, 구독, 서비스, 액션을 여기에 만든다.
        self.get_logger().info("fake_cmd_server 시작 (뼈대)")


def main(args=None) -> None:
    """노드를 띄우고 Ctrl+C 를 누를 때까지 돌린다."""
    rclpy.init(args=args)
    node = FakeCmdServer()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass  # Ctrl+C 는 정상 종료로 본다
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
