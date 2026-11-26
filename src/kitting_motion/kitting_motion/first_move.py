"""first_move.py - 팔 첫 이동 시험(한 번 이동). 그리퍼는 쓰지 않는다.

기본은 dry-run(명령 전송 없음). 실제로 움직이려면 --live 를 주고, 화면 안내에 따라 MOVE 를 직접 입력해야 한다.
    python3 -m kitting_motion.first_move                 # 계획만 확인
    python3 -m kitting_motion.first_move --live          # 실제 이동(기본 3%, Place9)
"""
import argparse
import threading

import rclpy
from rclpy.executors import MultiThreadedExecutor

from .motions import TAUGHT_POINTS, Motion, MotionLimits, SafetyError
from .robot_io import CommandError, RobotIO


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", default="Place9", choices=sorted(TAUGHT_POINTS))
    ap.add_argument("--speed", type=float, default=3.0, help="속도 %% (기본 3)")
    ap.add_argument("--live", action="store_true", help="실제로 이동한다")
    args = ap.parse_args()

    rclpy.init()
    node = rclpy.create_node("first_move")
    ex = MultiThreadedExecutor()
    ex.add_node(node)
    threading.Thread(target=ex.spin, daemon=True).start()
    code = 0
    try:
        io = RobotIO(node)
        if not io.wait_ready(5.0):
            raise CommandError("명령 서비스를 찾지 못했습니다. 서버가 켜져 있는지 확인하세요")
        target = TAUGHT_POINTS[args.target]
        motion = Motion(io, limits=MotionLimits.from_taught(), dry_run=not args.live)
        cur = io.get_joints_deg()
        print("현재 관절(deg):", [round(v, 3) for v in cur])
        print(f"목표 {target.name} (deg):", [round(v, 3) for v in target.joints_deg])
        print(f"속도 {args.speed}%  모드: {'LIVE' if args.live else 'dry-run'}")
        if args.live:
            print("팔 주변이 비었는지, 비상정지에 손이 닿는지 확인하세요.")
            if input("실제로 이동하려면 MOVE 를 입력: ").strip() != "MOVE":
                print("취소했습니다.")
                return
        motion.move_joint_to(target, args.speed)
    except SafetyError as e:
        print("안전 검사 실패(이동 안 함 또는 정지함):", e)
        code = 2
    except (CommandError, KeyboardInterrupt) as e:
        print("오류/중단:", e)
        code = 1
    finally:
        rclpy.shutdown()
    raise SystemExit(code)


if __name__ == "__main__":
    main()
