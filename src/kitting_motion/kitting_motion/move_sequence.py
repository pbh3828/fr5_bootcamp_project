"""move_sequence.py - 교시점을 순서대로 저속 이동하는 시험 (그리퍼 미사용).

기본은 dry-run. 이동 전에 전체 순서를 미리 검사해서 하나라도 실패하면 첫 이동도 하지 않는다.
    python3 -m kitting_motion.move_sequence                           # Place8 -> Place9, 계획만
    python3 -m kitting_motion.move_sequence --live                    # 실제 이동, 매 이동 전 Enter 확인
    python3 -m kitting_motion.move_sequence Place8 Place9 Place8 --live
"""
import argparse
import threading
import time

import rclpy
from rclpy.executors import MultiThreadedExecutor

from .motions import TAUGHT_POINTS, Motion, MotionLimits, SafetyError
from .robot_io import CommandError, RobotIO

MAX_MOVES = 10


def preflight(motion, start_deg, names, speed):
    """순서대로 가정하고 모든 이동을 검사한다. [(이름, 최대 관절 이동 deg), ...] 반환."""
    cur = list(start_deg)
    out = []
    for name in names:
        p = TAUGHT_POINTS[name]
        out.append((name, motion.check_target(p, cur, speed)))
        cur = list(p.joints_deg)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*", default=["Place8", "Place9"],
                    help="이동할 교시점 이름 (순서대로)")
    ap.add_argument("--speed", type=float, default=3.0, help="속도 %% (기본 3)")
    ap.add_argument("--repeat", type=int, default=1, help="순서 반복 횟수")
    ap.add_argument("--pause", type=float, default=1.0, help="이동 사이 대기 초")
    ap.add_argument("--auto", action="store_true", help="이동마다 Enter 확인을 생략")
    ap.add_argument("--live", action="store_true", help="실제로 이동한다")
    args = ap.parse_args()

    bad = [n for n in args.names if n not in TAUGHT_POINTS]
    if bad:
        raise SystemExit(f"알 수 없는 점: {bad}. 사용 가능: {sorted(TAUGHT_POINTS)}")
    names = list(args.names) * max(1, args.repeat)
    if len(names) > MAX_MOVES:
        raise SystemExit(f"이동 {len(names)}회는 너무 많습니다 (상한 {MAX_MOVES}회)")

    rclpy.init()
    node = rclpy.create_node("move_sequence")
    ex = MultiThreadedExecutor()
    ex.add_node(node)
    threading.Thread(target=ex.spin, daemon=True).start()
    code = 0
    try:
        io = RobotIO(node)
        if not io.wait_ready(5.0):
            raise CommandError("명령 서비스를 찾지 못했습니다. 서버가 켜져 있는지 확인하세요")
        motion = Motion(io, limits=MotionLimits.from_taught(), dry_run=not args.live)
        start = io.get_joints_deg()
        steps = preflight(motion, start, names, args.speed)
        print("현재 관절(deg):", [round(v, 3) for v in start])
        for i, (n, s) in enumerate(steps, 1):
            print(f"  {i}. {n}  최대 관절 이동 {s:.2f}°")
        print(f"속도 {args.speed}%  모드: {'LIVE' if args.live else 'dry-run'}")
        if args.live:
            print("팔 주변이 비었는지, 비상정지에 손이 닿는지 확인하세요.")
            if input("실제로 이동하려면 MOVE 를 입력: ").strip() != "MOVE":
                print("취소했습니다.")
                return
        for i, name in enumerate(names, 1):
            if args.live and not args.auto:
                ans = input(f"[{i}/{len(names)}] {name} 로 이동. Enter=진행, q=중단: ")
                if ans.strip().lower() == "q":
                    print("사용자가 중단했습니다.")
                    break
            motion.move_joint_to(TAUGHT_POINTS[name], args.speed)
            if args.live:
                time.sleep(args.pause)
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
