"""rt13.py - RT-13: 컨트롤러 RX/RY/RZ 오일러 순서를 URDF 와 비교한다 (M0 매뉴얼 2.4).

매뉴얼 기준: 자세 5개 이상, 위치 1 mm 이내, 회전 0.1° 이내. Tool 0 / User 0, 비교 링크는 wrist3_link.
  (매뉴얼 PDF 의 한글이 추출되지 않아 명령어와 숫자를 기준으로 옮겼다. 원문과 다르면 원문이 우선이다.)

1) 자세 5개 기록 (로봇은 웹앱에서 사람이 움직인다. 이 스크립트는 로봇에 이동 명령을 보내지 않는다):
     python3 -m kitting_motion.rt13 capture --out calib/rt13_poses.txt
2) 비교:
     python3 -m kitting_motion.rt13 compare --poses calib/rt13_poses.txt --model tf     # URDF(TF) 와 비교
     python3 -m kitting_motion.rt13 compare --poses calib/rt13_poses.txt --model dh     # DH 순기구학(미리보기용)
   --model tf 는 별도 터미널에 robot_state_publisher 를 네임스페이스 /rt13 으로 띄워 둬야 한다(다른 /joint_states, /tf 와 섞이지 않음).

곱하는 순서 표기: "zyx" = R = Rz(rz)·Ry(ry)·Rx(rx).  scipy 로는 소문자 'xyz'(고정축)와 같고, 대문자 'XYZ'(회전축)는 이 표기의 "xyz" 이다.
"""
import argparse
import csv
import math
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .euler_check import ORDERS, euler_to_matrix, fk_dh, quat_to_matrix, rotation_angle_deg

POS_TOL_MM = 1.0
ROT_TOL_DEG = 0.1
MIN_POSES = 5
MIN_SEP_DEG = 20.0
HEADER = ["name", "j1", "j2", "j3", "j4", "j5", "j6", "x", "y", "z", "rx", "ry", "rz"]
SCIPY_NAME = {"zyx": "scipy 소문자 'xyz' (고정축 X->Y->Z)", "xyz": "scipy 대문자 'XYZ' (회전축 X->Y->Z)"}


@dataclass(frozen=True)
class PoseRow:
    name: str
    joints_deg: Tuple[float, ...]
    cart: Tuple[float, ...]     # x, y, z [mm], rx, ry, rz [deg]


def write_poses(path, rows: Sequence[PoseRow]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        for r in rows:
            w.writerow([r.name] + [f"{v:.6f}" for v in r.joints_deg + r.cart])


def read_poses(path) -> List[PoseRow]:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        raise ValueError(f"{path} 를 읽을 수 없습니다: {e}") from e
    rows = []
    for i, rec in enumerate(csv.DictReader(text.splitlines()), start=2):
        try:
            vals = [float(rec[k]) for k in HEADER[1:]]
            name = rec["name"]
        except (KeyError, TypeError, ValueError) as e:
            raise ValueError(f"{path} {i}번째 줄 형식 오류: {e}") from e
        if not all(math.isfinite(v) for v in vals):
            raise ValueError(f"{path} {i}번째 줄에 숫자가 아닌 값이 있습니다")
        rows.append(PoseRow(name, tuple(vals[:6]), tuple(vals[6:])))
    return rows


def joint_separation(rows: Sequence[PoseRow], joints: Sequence[float]) -> float:
    """기존 자세들과의 최소 '최대 관절 차이'(deg). 기존 자세가 없으면 inf."""
    if not rows:
        return math.inf
    return min(max(abs(a - b) for a, b in zip(r.joints_deg, joints)) for r in rows)


def compare(rows: Sequence[PoseRow], model: Callable[[Sequence[float]], np.ndarray]) -> Dict:
    """model(관절 deg) -> 4x4 (위치 mm). 컨트롤러 값과 위치/자세를 순서별로 비교한다."""
    if not rows:
        raise ValueError("자세가 없습니다")
    Ts = [np.asarray(model(r.joints_deg), dtype=float) for r in rows]
    per_pose = []
    for r, T in zip(rows, Ts):
        dp = T[:3, 3] - np.array(r.cart[:3])
        per_pose.append({
            "name": r.name, "dp": dp, "dist": float(np.linalg.norm(dp)),
            "direct": {o: rotation_angle_deg(euler_to_matrix(*r.cart[3:], order=o).T @ T[:3, :3]) for o in ORDERS},
        })
    max_direct = {o: max(p["direct"][o] for p in per_pose) for o in ORDERS}
    spread = {}
    for o in ORDERS:
        rts = [T[:3, :3].T @ euler_to_matrix(*r.cart[3:], order=o) for r, T in zip(rows, Ts)]
        spread[o] = max(rotation_angle_deg(rts[0].T @ x) for x in rts)
    return {"per_pose": per_pose, "max_dist": max(p["dist"] for p in per_pose),
            "max_direct": max_direct, "spread": spread, "n": len(rows)}


def verdict(res: Dict) -> Tuple[bool, str]:
    n = res["n"]
    best = min(ORDERS, key=lambda o: res["max_direct"][o])
    best_sp = min(ORDERS, key=lambda o: res["spread"][o])
    err, dist = res["max_direct"][best], res["max_dist"]
    if n < MIN_POSES:
        return False, f"자세 {n}개뿐입니다 (최소 {MIN_POSES}개)."
    if err <= ROT_TOL_DEG and dist <= POS_TOL_MM:
        return True, (f"PASS: {best} (R = " + "·".join(f"R{c}" for c in best) + f") 가 맞습니다. "
                      f"회전 최대 {err:.4f}° (<= {ROT_TOL_DEG}°), 위치 최대 {dist:.3f} mm (<= {POS_TOL_MM} mm).")
    notes = []
    if dist > POS_TOL_MM:
        notes.append(f"위치 최대 {dist:.3f} mm 가 기준 {POS_TOL_MM} mm 초과 (Tool 0 / 비교 링크 확인)")
    if err > ROT_TOL_DEG:
        if res["spread"][best_sp] <= ROT_TOL_DEG:
            notes.append(f"{best_sp} 순서에서 모든 자세가 같은 고정 회전 오프셋만큼 어긋납니다"
                         f"(spread {res['spread'][best_sp]:.4f}°). 순서는 맞고 링크 프레임 방향이 다릅니다")
        else:
            notes.append(f"어느 순서도 회전 {ROT_TOL_DEG}° 이내가 아닙니다 (최소 {best} {err:.3f}°)")
    return False, "FAIL: " + "; ".join(notes)


def format_report(res: Dict) -> str:
    lines = ["자세별 위치 오차 (모델 - 컨트롤러, mm)"]
    for p in res["per_pose"]:
        d = p["dp"]
        lines.append(f"  {p['name']:<8} dx {d[0]:+7.3f} dy {d[1]:+7.3f} dz {d[2]:+7.3f}  |d| {p['dist']:6.3f}")
    lines.append("")
    lines.append(f"{'곱하는 순서':<22}{'회전 오차 최대(deg)':>20}{'오프셋 제거 spread(deg)':>26}")
    for o in sorted(ORDERS, key=lambda k: res["max_direct"][k]):
        name = "R = " + "·".join(f"R{c}" for c in o)
        lines.append(f"{name:<22}{res['max_direct'][o]:>20.4f}{res['spread'][o]:>26.4f}")
    ok, msg = verdict(res)
    lines.append("")
    lines.append(msg)
    best = min(ORDERS, key=lambda o: res["max_direct"][o])
    if best in SCIPY_NAME:
        lines.append(f"참고: 1등 순서는 {SCIPY_NAME[best]} 와 같은 뜻입니다.")
    return "\n".join(lines)


def capture_poses(io, n: int, rows: List[PoseRow], ask: Callable[[str], str],
                  sleep=time.sleep, log=print, min_sep_deg: float = MIN_SEP_DEG) -> List[PoseRow]:
    """사람이 웹앱으로 자세를 잡고 Enter 를 누를 때마다 한 자세를 기록한다. 로봇에는 이동 명령을 보내지 않는다."""
    rows = list(rows)
    while len(rows) < n:
        idx = len(rows) + 1
        ask(f"[{idx}/{n}] 웹앱(Tool 0, User 0)에서 새 자세로 움직이고, 멈춘 뒤 Enter: ")
        if not io.motion_done():
            log("  아직 이동 중입니다. 멈춘 뒤 다시 시도하세요.")
            continue
        j1, p1 = io.get_joints_deg(), io.get_tcp_pose()
        sleep(0.5)
        j2, p2 = io.get_joints_deg(), io.get_tcp_pose()
        drift_j = max(abs(a - b) for a, b in zip(j1, j2))
        drift_p = max(abs(a - b) for a, b in zip(p1.as_tuple(), p2.as_tuple()))
        if drift_j > 0.01 or drift_p > 0.01:
            log(f"  0.5초 사이 값이 변했습니다 (관절 {drift_j:.3f}°, pose {drift_p:.3f}). 정지 후 다시.")
            continue
        sep = joint_separation(rows, j2)
        if sep < min_sep_deg:
            ans = ask(f"  이전 자세와 가장 큰 관절 차이가 {sep:.1f}° 뿐입니다(권장 {min_sep_deg}° 이상). 그래도 기록? [y/N]: ")
            if ans.strip().lower() != "y":
                continue
        rows.append(PoseRow(f"P{idx}", tuple(j2), tuple(p2.as_tuple())))
        log(f"  기록: P{idx} 관절 {[round(v, 3) for v in j2]} pose {[round(v, 3) for v in p2.as_tuple()]}")
    return rows


class TfModel:
    """URDF 를 쓰는 robot_state_publisher(네임스페이스 /rt13)에 관절값을 넣고 TF 로 자세를 읽는다."""

    def __init__(self, node, base: str = "base_link", link: str = "wrist3_link", settle_s: float = 3.0):
        from sensor_msgs.msg import JointState
        from tf2_ros import Buffer, TransformListener
        self._JointState = JointState
        self._node = node
        self._base, self._link, self._settle = base, link, settle_s
        self._pub = node.create_publisher(JointState, "joint_states", 10)
        self._buf = Buffer()
        self._listener = TransformListener(self._buf, node, spin_thread=True)

    def __call__(self, joints_deg: Sequence[float]) -> np.ndarray:
        from rclpy.time import Time
        deadline = time.time() + self._settle
        while time.time() < deadline:
            msg = self._JointState()
            msg.header.stamp = self._node.get_clock().now().to_msg()
            msg.name = [f"j{i}" for i in range(1, 7)]
            msg.position = [math.radians(v) for v in joints_deg]
            self._pub.publish(msg)
            sent = Time.from_msg(msg.header.stamp)
            time.sleep(0.15)
            try:
                tf = self._buf.lookup_transform(self._base, self._link, Time())
            except Exception:
                continue
            if Time.from_msg(tf.header.stamp) >= sent:
                t, q = tf.transform.translation, tf.transform.rotation
                T = np.eye(4)
                T[:3, :3] = quat_to_matrix(q.x, q.y, q.z, q.w)
                T[:3, 3] = [t.x * 1000.0, t.y * 1000.0, t.z * 1000.0]
                return T
        raise TimeoutError(f"{self._base}->{self._link} TF 가 갱신되지 않았습니다. /rt13 robot_state_publisher 가 떠 있는지 확인하세요")


def _cmd_capture(args) -> int:
    import threading
    import rclpy
    from rclpy.executors import MultiThreadedExecutor
    from .robot_io import CommandError, RobotIO
    rclpy.init()
    try:
        node = rclpy.create_node("rt13_capture")
        ex = MultiThreadedExecutor()
        ex.add_node(node)
        threading.Thread(target=ex.spin, daemon=True).start()
        io = RobotIO(node)
        if not io.wait_ready(5.0):
            raise CommandError("명령 서비스를 찾지 못했습니다")
        out = Path(args.out)
        rows = read_poses(out) if (args.append and out.exists()) else []
        print("웹앱에서 Tool 0, User 0 인지 먼저 확인하세요 (Tool 1 이면 비교가 어긋납니다).")
        rows = capture_poses(io, args.n, rows, ask=input)
        write_poses(out, rows)
        print(f"{len(rows)}개 자세를 {out} 에 저장했습니다.")
        return 0
    except (CommandError, KeyboardInterrupt, EOFError) as e:
        print("중단:", repr(e))
        return 1
    finally:
        if rclpy.ok():
            rclpy.shutdown()


def _cmd_compare(args) -> int:
    rows = read_poses(args.poses)
    if args.model == "dh":
        res = compare(rows, fk_dh)
    else:
        import threading
        import rclpy
        from rclpy.executors import MultiThreadedExecutor
        rclpy.init()
        try:
            node = rclpy.create_node("rt13_compare", namespace="rt13")
            ex = MultiThreadedExecutor()
            ex.add_node(node)
            threading.Thread(target=ex.spin, daemon=True).start()
            res = compare(rows, TfModel(node, args.base, args.link))
        finally:
            if rclpy.ok():
                rclpy.shutdown()
    text = format_report(res)
    print(text)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0 if verdict(res)[0] else 3


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="RT-13 오일러 각 순서 확인")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("capture", help="자세 기록 (로봇 이동 명령 없음)")
    c.add_argument("--out", default="calib/rt13_poses.txt")
    c.add_argument("--n", type=int, default=MIN_POSES)
    c.add_argument("--append", action="store_true", help="기존 파일에 이어서 기록")
    k = sub.add_parser("compare", help="기록한 자세를 모델과 비교")
    k.add_argument("--poses", default="calib/rt13_poses.txt")
    k.add_argument("--model", choices=["tf", "dh"], default="tf")
    k.add_argument("--base", default="base_link")
    k.add_argument("--link", default="wrist3_link")
    k.add_argument("--out", default="")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "capture":
            if args.n < 1:
                print("--n 은 1 이상")
                return 2
            return _cmd_capture(args)
        return _cmd_compare(args)
    except ValueError as e:
        print("입력 오류:", e)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
