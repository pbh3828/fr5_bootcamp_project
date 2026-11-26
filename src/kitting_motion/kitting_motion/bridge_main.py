"""state_bridge 를 단독으로 실행한다. 로봇에는 읽기만 하고 이동 명령은 보내지 않는다."""
import argparse
import threading

import rclpy
from rclpy.executors import MultiThreadedExecutor

from .robot_io import RobotIO
from .state_bridge import StateBridge


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--joint-topic", default="/joint_states")
    ap.add_argument("--rate", type=float, default=5.0)
    args = ap.parse_args()
    rclpy.init()
    node = rclpy.create_node("state_bridge")
    ex = MultiThreadedExecutor()
    ex.add_node(node)
    threading.Thread(target=ex.spin, daemon=True).start()
    io = RobotIO(node)
    if not io.wait_ready(5.0):
        print("명령 서비스를 찾지 못했습니다. 서버가 켜져 있는지 확인하세요.")
        rclpy.shutdown()
        return 1
    bridge = StateBridge(node, io, rate_hz=args.rate, joint_topic=args.joint_topic)
    bridge.start()
    print(f"발행 중: {args.joint_topic}, /robot/status ({args.rate} Hz). Ctrl+C 로 종료")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        bridge.stop()
        rclpy.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
