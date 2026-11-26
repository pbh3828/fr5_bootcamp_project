"""euler_check.py - 컨트롤러 RX/RY/RZ 의 오일러 각 순서를 확인한다.

FAIRINO 문서는 rx, ry, rz 를 "고정축 X, Y, Z 기준 회전각(deg)"이라고만 적는다.
곱하는 순서는 문서에 없으므로 가능한 6가지 순서 중 실제 로봇과 맞는 것을 데이터로 가린다.

두 가지 방법이 있다.
1) --fk-points (로봇 이동 없음): 교시점의 관절값을 DH 순기구학으로 계산한 자세와, 컨트롤러가 준 RX/RY/RZ 를
   각 순서로 만든 자세를 비교한다. 맞는 순서는 모든 점에서 같은 (0 에 가까운) 오프셋이 나온다.
2) --live: J6 만 delta(기본 -20°) 돌린다. 공구 z축 둘레의 순수 회전이라 이동 전후 R1^T R2 가 Rz(±20°) 여야 한다.
   단, 이 방법은 'z 가 마지막에 곱해지는 순서'(xyz 와 yxz)를 서로 구분하지 못하고, zyx 와 yzx 는 0.3° 차이뿐이다.
   웹앱과 터미널 값이 같은지 확인하는 용도로 쓰고, 순서 판정은 1) 을 기준으로 한다.

사용:
  python3 -m kitting_motion.euler_check --fk-points          # 이동 없이 교시점으로 순서 판정
  python3 -m kitting_motion.euler_check                       # 계획만(이동 안 함)
  python3 -m kitting_motion.euler_check --live                # J6 를 -20° 돌리고 원위치로 복귀
  python3 -m kitting_motion.euler_check --offline -176.105 2.405 0.479  -176.1 2.4 -19.5 --delta -20
  python3 -m kitting_motion.euler_check --from-quat 0.707 0 0 0.707   # URDF 쿼터니언 -> RX RY RZ(ZYX)
"""
import argparse
import math
import sys
from typing import Dict, List, Sequence, Tuple

import numpy as np

# 문자열은 "곱하는 순서". "zyx" 면 R = Rz(rz) @ Ry(ry) @ Rx(rx)  (고정축 X->Y->Z 순으로 회전, ROS rpy 와 같음)
ORDERS = ("zyx", "xyz", "yxz", "yzx", "zxy", "xzy")


def _rot(axis: str, deg: float) -> np.ndarray:
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    if axis == "x":
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    if axis == "y":
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def euler_to_matrix(rx: float, ry: float, rz: float, order: str = "zyx") -> np.ndarray:
    mats = {"x": _rot("x", rx), "y": _rot("y", ry), "z": _rot("z", rz)}
    R = np.eye(3)
    for ch in order:
        R = R @ mats[ch]
    return R


def rotation_angle_deg(R: np.ndarray) -> float:
    """회전 행렬의 회전각(deg). acos 는 0 근처에서 정밀도가 나빠 atan2 를 쓴다."""
    s = math.sqrt((R[2, 1] - R[1, 2]) ** 2 + (R[0, 2] - R[2, 0]) ** 2 + (R[1, 0] - R[0, 1]) ** 2) / 2.0
    c = (np.trace(R) - 1.0) / 2.0
    return math.degrees(math.atan2(s, c))


def matrix_to_euler_zyx(R: np.ndarray) -> Tuple[float, float, float]:
    """R = Rz @ Ry @ Rx 일 때 (rx, ry, rz) deg. 짐벌락 근처(|ry|~90°)는 다루지 않는다."""
    ry = -math.asin(max(-1.0, min(1.0, R[2, 0])))
    if abs(math.cos(ry)) < 1e-6:
        raise ValueError("짐벌락 근처라 오일러 각이 유일하지 않습니다")
    rx = math.atan2(R[2, 1], R[2, 2])
    rz = math.atan2(R[1, 0], R[0, 0])
    return tuple(math.degrees(v) for v in (rx, ry, rz))


def quat_to_matrix(x: float, y: float, z: float, w: float) -> np.ndarray:
    n = math.sqrt(x * x + y * y + z * z + w * w)
    if n == 0:
        raise ValueError("영 쿼터니언")
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def analyze(before: Sequence[float], after: Sequence[float], delta_deg: float) -> List[Dict]:
    """각 순서에서 R1^T R2 가 Rz(+-delta) 와 얼마나 다른지(deg)를 오차 순으로 돌려준다."""
    out = []
    for order in ORDERS:
        R1 = euler_to_matrix(*before, order=order)
        R2 = euler_to_matrix(*after, order=order)
        rel = R1.T @ R2
        errs = {s: rotation_angle_deg(_rot("z", s * delta_deg).T @ rel) for s in (1, -1)}
        sign = min(errs, key=errs.get)
        out.append({"order": order, "angle": rotation_angle_deg(rel),
                    "error_deg": errs[sign], "sign": sign})
    return sorted(out, key=lambda r: r["error_deg"])


def verdict(rows: List[Dict], tol_deg: float = 0.05, min_gap_deg: float = 0.2) -> str:
    best, second = rows[0], rows[1]
    if best["error_deg"] > tol_deg:
        return (f"어느 순서도 오차 {tol_deg}° 이내가 아닙니다 (최소 {best['order']} {best['error_deg']:.3f}°). "
                "delta 가 J6 한 축의 회전이 아니거나(TCP 오프셋, 다른 관절 이동) 측정이 어긋났습니다.")
    if second["error_deg"] - best["error_deg"] < min_gap_deg:
        return (f"{best['order']} 가 가장 가깝지만 2등 {second['order']} 와 차이가 "
                f"{second['error_deg'] - best['error_deg']:.3f}° 뿐이라 구분이 약합니다. "
                "기울기나 yaw 가 더 큰 자세(예: Origin)에서 다시 확인하세요.")
    return (f"{best['order']} 가 맞습니다 (오차 {best['error_deg']:.4f}°, 2등 {second['order']} "
            f"{second['error_deg']:.3f}°).")


def format_rows(rows: List[Dict], delta: float) -> str:
    lines = [f"{'순서(R=)':<10}{'상대회전':>10}{'Rz(±%g)와의 오차' % abs(delta):>20}{'부호':>6}"]
    for r in rows:
        name = " @ ".join(f"R{c}" for c in r["order"])
        lines.append(f"{name:<10}{r['angle']:>9.3f}°{r['error_deg']:>19.4f}°{'+' if r['sign'] > 0 else '-':>6}")
    return "\n".join(lines)


# FR5 표준 DH (a[mm], d[mm], alpha[rad]), theta 오프셋 0. 출처: FAIRINO 매뉴얼 2.4 (J1~J3), J4~J6 는 같은 표의
# d4=102(pi/2), d5=102(-pi/2), d6=100. 아래 check_points 로 13개 교시점과 대조해 검증한다.
FR5_DH = ((0.0, 152.0, math.pi / 2), (-425.0, 0.0, 0.0), (-395.0, 0.0, 0.0),
          (0.0, 102.0, math.pi / 2), (0.0, 102.0, -math.pi / 2), (0.0, 100.0, 0.0))


def fk_dh(joints_deg: Sequence[float], dh=FR5_DH) -> np.ndarray:
    T = np.eye(4)
    for q, (a, d, al) in zip(joints_deg, dh):
        th = math.radians(q)
        ct, st, ca, sa = math.cos(th), math.sin(th), math.cos(al), math.sin(al)
        T = T @ np.array([[ct, -st * ca, st * sa, a * ct],
                          [st, ct * ca, -ct * sa, a * st],
                          [0, sa, ca, d],
                          [0, 0, 0, 1]])
    return T


def check_points(points: Dict, outlier_deg: float = 1.0) -> Dict:
    """교시점마다 FK 와 컨트롤러 자세를 대조한다.

    각 순서에서 Rt_i = R_fk_i^T @ R_ctrl_i(order) 를 구하고, 점들 사이에서 Rt 가 얼마나 일정한지(spread)를 본다.
    자세가 순서와 무관하게 어긋난 점(관절값과 자세 셀이 서로 다른 시점의 값)은 이상치로 빼고 판정한다.
    """
    per_point = {}
    for name, pt in points.items():
        T = fk_dh(pt.joints_deg)
        pos_err = np.array(T[:3, 3]) - np.array(pt.pose.as_tuple()[:3])
        # zyx 기준 FK 와의 자세 차이로 이상치 판단
        rt = T[:3, :3].T @ euler_to_matrix(*pt.pose.as_tuple()[3:], order="zyx")
        per_point[name] = {"pos_err": pos_err, "ori_err_deg": rotation_angle_deg(rt)}
    outliers = [n for n, v in per_point.items() if v["ori_err_deg"] > outlier_deg]
    good = [n for n in points if n not in outliers]
    spreads = {}
    for order in ORDERS:
        rts = [fk_dh(points[n].joints_deg)[:3, :3].T @ euler_to_matrix(*points[n].pose.as_tuple()[3:], order=order)
               for n in good]
        spreads[order] = max(rotation_angle_deg(rts[0].T @ r) for r in rts)
    ranked = sorted(spreads.items(), key=lambda kv: kv[1])
    return {"per_point": per_point, "outliers": outliers, "good": good,
            "spreads": spreads, "ranked": ranked}


def format_check(res: Dict) -> str:
    lines = ["점별 FK 대조 (위치 오차 = FK - 교시 pose, mm / 자세 차이 = zyx 기준, deg)"]
    for n, v in res["per_point"].items():
        e = v["pos_err"]
        flag = "  <-- 자세/위치 불일치(관절값과 pose 가 다른 시점 값으로 보임)" if n in res["outliers"] else ""
        lines.append(f"  {n:<12} dx {e[0]:+7.2f} dy {e[1]:+7.2f} dz {e[2]:+7.2f}  자세 {v['ori_err_deg']:8.3f}{flag}")
    lines.append(f"판정에 쓴 점 {len(res['good'])}개, 제외 {res['outliers'] or '없음'}")
    lines.append("순서별 spread(deg, 작을수록 일정 = 맞는 순서):")
    for order, sp in res["ranked"]:
        lines.append(f"  R = " + " @ ".join(f"R{c}" for c in order) + f"   {sp:9.3f}")
    best, second = res["ranked"][0], res["ranked"][1]
    if best[1] < 0.05 and second[1] - best[1] > 0.5:
        lines.append(f"판정: {best[0]} 가 맞습니다 (spread {best[1]:.4f}°, 2등 {second[0]} {second[1]:.3f}°)")
    else:
        lines.append(f"판정 불확실: 1등 {best[0]} {best[1]:.3f}°, 2등 {second[0]} {second[1]:.3f}°")
    return "\n".join(lines)


def _report(before, after, delta, web_after=None) -> None:
    print("이동 전 RX RY RZ:", [round(v, 4) for v in before])
    print("이동 후 RX RY RZ:", [round(v, 4) for v in after])
    print("변화 dRX dRY dRZ:", [round(a - b, 4) for a, b in zip(after, before)])
    rows = analyze(before, after, delta)
    print(format_rows(rows, delta))
    print("판정:", verdict(rows))
    if web_after is not None:
        diff = [round(a - w, 4) for a, w in zip(after, web_after)]
        print("터미널 이동 후 - 웹앱 이동 후 (RX RY RZ):", diff)
        print("일치" if max(abs(d) for d in diff) < 0.05 else "불일치 (0.05° 초과)")


def run_live(args) -> int:
    import threading
    import rclpy
    from rclpy.executors import MultiThreadedExecutor
    from .motions import Motion, SafetyError, TaughtPoint
    from .robot_io import CommandError, RobotIO

    rclpy.init()
    code = 0
    motion = None
    try:
        node = rclpy.create_node("euler_check")
        ex = MultiThreadedExecutor()
        ex.add_node(node)
        threading.Thread(target=ex.spin, daemon=True).start()
        io = RobotIO(node)
        if not io.wait_ready(5.0):
            raise CommandError("명령 서비스를 찾지 못했습니다")
        start_j = io.get_joints_deg()
        start_p = io.get_tcp_pose()
        before = [start_p.rx, start_p.ry, start_p.rz]
        target_j = list(start_j)
        target_j[5] += args.delta
        fwd = TaughtPoint("EulerTest", tuple(target_j), start_p)
        back = TaughtPoint("EulerBack", tuple(start_j), start_p)
        motion = Motion(io, dry_run=not args.live)
        print("현재 관절:", [round(v, 3) for v in start_j])
        print(f"J6 {start_j[5]:.3f}° -> {target_j[5]:.3f}° (delta {args.delta}°), 속도 {args.speed}%")
        if args.live:
            print("그리퍼 주변이 비었는지, 비상정지에 손이 닿는지 확인하세요.")
            if not sys.stdin.isatty() or input("실제로 이동하려면 MOVE 를 입력: ").strip() != "MOVE":
                print("취소했습니다.")
                return 1
        motion.move_joint_to(fwd, args.speed)
        if not args.live:
            print("dry-run: 이동 안 함. 분석은 --live 로 실행하세요.")
            return 0
        import time
        time.sleep(1.0)
        after_p = io.get_tcp_pose()
        after = [after_p.rx, after_p.ry, after_p.rz]
        moved = math.dist((start_p.x, start_p.y, start_p.z), (after_p.x, after_p.y, after_p.z))
        print(f"TCP 위치 변화 {moved:.3f} mm (0 에 가까워야 J6 축 위의 TCP 입니다)")
        _report(before, after, args.delta, args.web_after)
        if not args.no_return:
            motion.move_joint_to(back, args.speed)
            print("원위치로 복귀했습니다.")
    except SafetyError as e:
        print("안전 검사 실패:", e)
        code = 2
    except (CommandError, KeyboardInterrupt) as e:
        print("오류/중단:", repr(e))
        if motion is not None and args.live:
            motion.stop()
        code = 1
    finally:
        if rclpy.ok():
            rclpy.shutdown()
    return code


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="오일러 각 순서 확인")
    ap.add_argument("--delta", type=float, default=-20.0, help="J6 회전량 deg (기본 -20)")
    ap.add_argument("--speed", type=float, default=3.0)
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--no-return", action="store_true", help="측정 후 원위치로 돌아가지 않음")
    ap.add_argument("--web-after", type=float, nargs=3, metavar=("RX", "RY", "RZ"),
                    help="웹앱에서 같은 동작 후 읽은 값")
    ap.add_argument("--offline", type=float, nargs=6, metavar=("RX1", "RY1", "RZ1", "RX2", "RY2", "RZ2"),
                    help="로봇 없이 이동 전/후 값만 분석")
    ap.add_argument("--fk-points", action="store_true",
                    help="이동 없이 교시점 13개를 FK 로 대조해 순서를 판정")
    ap.add_argument("--from-quat", type=float, nargs=4, metavar=("X", "Y", "Z", "W"),
                    help="URDF/TF 쿼터니언을 ZYX 순서의 RX RY RZ(deg)로 변환")
    args = ap.parse_args(argv)

    if args.fk_points:
        from .motions import TAUGHT_POINTS
        print(format_check(check_points(TAUGHT_POINTS)))
        return 0
    if args.from_quat:
        rx, ry, rz = matrix_to_euler_zyx(quat_to_matrix(*args.from_quat))
        print(f"ZYX(R=Rz@Ry@Rx) 기준 RX={round(rx, 4) + 0.0:.4f} RY={round(ry, 4) + 0.0:.4f} RZ={round(rz, 4) + 0.0:.4f}")
        return 0
    if args.offline:
        _report(args.offline[:3], args.offline[3:], args.delta, args.web_after)
        return 0
    if not 0.0 < args.speed <= 10.0:
        print("속도는 0 초과 10 이하")
        return 2
    return run_live(args)


if __name__ == "__main__":
    raise SystemExit(main())
