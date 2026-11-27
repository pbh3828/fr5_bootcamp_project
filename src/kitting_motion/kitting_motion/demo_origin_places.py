"""demo_origin_places.py - 임시 관찰용 시험: Origin 에서 잡고, Place1~9 에서 연다.

순서(현재 위치가 Place 근처라고 가정):
  그리퍼 열기 -> RightCenter -> Origin -> [그리퍼 닫기: 블록 폭] -> RightCenter
  -> Place1 -> 열기 -> Place2 -> 열기 -> ... -> Place9 -> 열기

- 기본은 dry-run. 실제 이동은 --live 이고, 시작 전에 확인 절차가 있다.
  터미널: MOVE 입력 / launch(키보드 없음): ros2 topic pub --once /kitting_demo/go std_msgs/msg/String "{data: MOVE}"
- RightCenter <-> Origin 구간만 관절 이동이 약 90° 라서 이 구간에 한해 상한을 100° 로 둔다. 나머지는 30°.
- 이동 중 Ctrl+C: 정지 명령을 보낸다. 그래도 하드웨어 비상정지가 우선이다.
"""
import argparse
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence, Tuple

from .motions import TAUGHT_POINTS, Motion, MotionLimits, SafetyError
from .robot_io import CommandError

FULL_OPEN_MM = 41.48          # MoveGripper(1,100) 로 측정한 간격
BIG_STEP_LIMIT_DEG = 100.0
PLACES = [f"Place{i}" for i in range(1, 10)]
GATE_TOPIC = "/kitting_demo/go"


@dataclass(frozen=True)
class Step:
    kind: str            # "move" | "grip"
    arg: str             # 점 이름 | "open" | "grasp"
    big: bool = False    # True 면 한 번에 100° 까지 허용

    def label(self) -> str:
        return f"{'이동' if self.kind == 'move' else '그리퍼'} {self.arg}"


def gap_mm_to_percent(gap_mm: float, full_mm: float = FULL_OPEN_MM) -> int:
    """손가락 사이 간격(mm)을 MoveGripper 퍼센트로 바꾼다. 선형 가정(100%=41.48 mm)."""
    if not 0.0 < gap_mm <= full_mm:
        raise ValueError(f"간격 {gap_mm} mm 는 (0, {full_mm}] 밖입니다")
    return int(round(gap_mm / full_mm * 100.0))


def build_plan() -> List[Step]:
    plan = [Step("grip", "open"),
            Step("move", "RightCenter"),
            Step("move", "Origin", big=True),
            Step("grip", "grasp"),
            Step("move", "RightCenter", big=True)]
    for name in PLACES:
        plan += [Step("move", name), Step("grip", "open")]
    return plan


def preflight(plan: Sequence[Step], start_deg: Sequence[float], motion: Motion,
              motion_big: Motion, speed: float) -> List[Tuple[Step, float]]:
    """전체 이동을 순서대로 가정해 검사한다. 하나라도 실패하면 SafetyError."""
    cur = list(start_deg)
    out = []
    for st in plan:
        if st.kind != "move":
            continue
        p = TAUGHT_POINTS[st.arg]
        step = (motion_big if st.big else motion).check_target(p, cur, speed)
        out.append((st, step))
        cur = list(p.joints_deg)
    return out


def run_plan(plan: Sequence[Step], motion: Motion, motion_big: Motion, grip,
             speed: float, grasp_pct: int, dry_run: bool, log=print,
             pause_s: float = 1.0, settle_s: float = 1.0,
             ask: Optional[Callable[[int, int, Step], bool]] = None,
             sleep=time.sleep) -> None:
    total = len(plan)
    for i, st in enumerate(plan, 1):
        if ask is not None and not ask(i, total, st):
            log("사용자가 중단했습니다.")
            return
        log(f"--- [{i}/{total}] {st.label()}")
        if st.kind == "move":
            (motion_big if st.big else motion).move_joint_to(TAUGHT_POINTS[st.arg], speed)
            if not dry_run:
                sleep(pause_s)
            continue
        if dry_run:
            what = f"닫기 {grasp_pct}%" if st.arg == "grasp" else "열기 100%"
            log(f"[dry-run] 그리퍼 {what} (명령 안 보냄)")
            continue
        if st.arg == "grasp":
            grip.move_percent(grasp_pct)
        else:
            grip.open()
        sleep(settle_s)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--speed", type=float, default=3.0, help="속도 %% (기본 3, 상한 10)")
    ap.add_argument("--grasp-gap-mm", type=float, default=23.6,
                    help="블록을 잡을 때 손가락 사이 간격 mm (기본 23.6 = 0.0118 m x 2)")
    ap.add_argument("--live", action="store_true", help="실제로 이동한다")
    ap.add_argument("--auto", action="store_true", help="터미널에서도 이동마다 Enter 확인을 생략")
    ap.add_argument("--activate", action="store_true", help="시작 전에 ActGripper 실행")
    ap.add_argument("--no-bridge", action="store_true", help="/robot/status 발행 안 함")
    ap.add_argument("--wait-go-s", type=float, default=300.0, help="launch 로 실행할 때 go 대기 시간")
    args = ap.parse_args(argv)

    if not 0.0 < args.speed <= 10.0:
        print("속도는 0 초과 10 이하여야 합니다")
        return 2
    try:
        grasp_pct = gap_mm_to_percent(args.grasp_gap_mm)
    except ValueError as e:
        print(e)
        return 2

    import rclpy
    from rclpy.executors import MultiThreadedExecutor
    from std_msgs.msg import String
    from .gripper import Gripper
    from .robot_io import PointBank, RobotIO
    from .state_bridge import StateBridge

    try:
        from rclpy.signals import SignalHandlerOptions
        rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    except (ImportError, TypeError):
        rclpy.init()

    code = 0
    bridge = None
    motion = None
    try:
        node = rclpy.create_node("kitting_demo")
        ex = MultiThreadedExecutor()
        ex.add_node(node)
        threading.Thread(target=ex.spin, daemon=True).start()
        io = RobotIO(node)
        if not io.wait_ready(5.0):
            raise CommandError("명령 서비스를 찾지 못했습니다. 서버가 켜져 있는지 확인하세요")

        dry = not args.live
        bank = PointBank(io)
        motion = Motion(io, bank=bank, limits=MotionLimits.from_taught(), dry_run=dry)
        motion_big = Motion(io, bank=bank, dry_run=dry, limits=MotionLimits.from_taught(
            max_joint_step_deg=BIG_STEP_LIMIT_DEG))
        grip = Gripper(io)
        if not args.no_bridge:
            bridge = StateBridge(node, io, rate_hz=5.0)
            bridge.start()

        plan = build_plan()
        start = io.get_joints_deg()
        steps = preflight(plan, start, motion, motion_big, args.speed)
        total_deg = sum(s for _, s in steps)
        print("현재 관절(deg):", [round(v, 3) for v in start])
        for st, s in steps:
            print(f"  이동 {st.arg:<12} 최대 관절 이동 {s:6.2f}°{'  (큰 구간)' if st.big else ''}")
        print(f"그리퍼: 닫기 {grasp_pct}% (간격 약 {grasp_pct * FULL_OPEN_MM / 100:.1f} mm), 나머지는 열기")
        print(f"속도 {args.speed}%  이동 {len(steps)}회  총 관절 이동 약 {total_deg:.0f}°  "
              f"모드: {'LIVE' if args.live else 'dry-run'}")

        ask = None
        if args.live:
            if args.activate:
                grip.activate()
            print("팔 주변이 비었는지, 비상정지에 손이 닿는지 확인하세요.")
            if sys.stdin.isatty():
                if input("실제로 이동하려면 MOVE 를 입력: ").strip() != "MOVE":
                    print("취소했습니다.")
                    return 1
                if not args.auto:
                    def ask(i, n, st):
                        return input(f"[{i}/{n}] {st.label()}  Enter=진행, q=중단: ").strip().lower() != "q"
            else:
                gate = threading.Event()

                def on_go(msg):
                    if msg.data.strip() == "MOVE":
                        gate.set()
                node.create_subscription(String, GATE_TOPIC, on_go, 10)
                print(f'시작하려면 다른 터미널에서: ros2 topic pub --once {GATE_TOPIC} '
                      f'std_msgs/msg/String "{{data: MOVE}}"')
                t0 = time.time()
                while not gate.wait(0.5):
                    if time.time() - t0 > args.wait_go_s:
                        print("go 신호를 받지 못해 취소했습니다.")
                        return 1
        run_plan(plan, motion, motion_big, grip, args.speed, grasp_pct, dry, ask=ask)
        print("시퀀스 종료")
    except SafetyError as e:
        print("안전 검사 실패(이동 안 함 또는 정지함):", e)
        code = 2
    except (CommandError, KeyboardInterrupt) as e:
        print("오류/중단:", repr(e))
        if motion is not None and args.live:
            motion.stop()
        code = 1
    finally:
        if bridge is not None:
            bridge.stop()
        if rclpy.ok():
            rclpy.shutdown()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
