"""상태 브리지를 단독 실행한다. 로봇 이동 명령은 보내지 않는다."""

import rclpy

from .state_bridge import JOINT_NAMES, StateBridge


def main(args=None) -> int:
    rclpy.init(args=args)
    node = rclpy.create_node("kitting_motion_state_bridge")

    node.declare_parameter("state_topic", "/nonrt_state_data")
    node.declare_parameter("joint_topic", "/joint_states")
    node.declare_parameter("status_topic", "/robot/status")
    node.declare_parameter("status_rate_hz", 10.0)
    node.declare_parameter("state_timeout_s", 0.5)
    node.declare_parameter("joint_names", list(JOINT_NAMES))

    StateBridge(
        node,
        state_topic=node.get_parameter("state_topic").value,
        joint_topic=node.get_parameter("joint_topic").value,
        status_topic=node.get_parameter("status_topic").value,
        status_rate_hz=node.get_parameter("status_rate_hz").value,
        state_timeout_s=node.get_parameter("state_timeout_s").value,
        joint_names=node.get_parameter("joint_names").value,
    )
    node.get_logger().info(
        "/nonrt_state_data -> /joint_states, /robot/status 상태 브리지 시작")

    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
