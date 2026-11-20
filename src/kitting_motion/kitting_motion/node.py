"""
==============================================================================
node.py
Command Server를 부르는 유일한 노드다. 자세 이동, 집기, 놓기, 그리퍼를 맡는다.

지금은 패키지 뼈대다. 노드를 띄우고 시작 로그 한 줄만 남긴다.
토픽, 서비스, 액션, 로직은 담당 파트가 작업 브랜치에서 더한다.

[담당] B (임현진)
[연결] 아직 없음. 만들 것: /motion/go_pose, pick, place 액션, /motion/check_reach, get_grip_state, emergency_stop, reset_stop 서비스, /robot/status, /joint_states 발행
[설정] 아직 없음. 읽을 파일: cell.yaml, gripper.yaml, boxes.yaml
[사용] ros2 run kitting_motion motion
[근거] D05 4절, D09, D07 6.3·7절
[설계서와의 차이] 없음 (뼈대)
==============================================================================
"""

import rclpy
from rclpy.node import Node


class KittingMotion(Node):
    """kitting_motion 노드 (뼈대)."""

    def __init__(self) -> None:
        super().__init__("kitting_motion")
        # TODO(B): 발행, 구독, 서비스, 액션을 여기에 만든다.
        self.get_logger().info("kitting_motion 시작 (뼈대)")


def main(args=None) -> None:
    """노드를 띄우고 Ctrl+C 를 누를 때까지 돌린다."""
    rclpy.init(args=args)
    node = KittingMotion()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass  # Ctrl+C 는 정상 종료로 본다
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
