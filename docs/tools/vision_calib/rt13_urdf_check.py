#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
==============================================================================
rt13_urdf_check.py  -  RT-13(매뉴얼 2.4) URDF 비교를 로봇 없이 한 번에
==============================================================================
기록해 둔 관절값을 URDF에 넣어 base_link → wrist3_link 자세를 계산하고,
그때 컨트롤러가 보여 준 값(Tool 0)과 비교한다.
- 위치: URDF 계산값과 컨트롤러 x, y, z의 차이(mm). 링크 이름과 URDF가 맞는지 본다.
- 회전: 컨트롤러 rx, ry, rz를 두 후보 순서('xyz', 'XYZ')로 행렬로 바꿔 URDF 회전과의 각도 차이(도).
  다섯 자세 모두 0.1° 안인 순서가 답이다.

[연결]
  매뉴얼 2.4의 3~6번(터미널 4~6: robot_state_publisher, joint_states, tf2_echo)과 같은 계산이다.
  robot_state_publisher도 URDF의 joint origin과 axis로 똑같이 곱해 TF를 만든다.
  여기서 정한 순서를 M1 촬영의 --euler에 넣는다(hand_eye_capture.py).

[순서]
  1) URDF를 읽어 base_link에서 wrist3_link까지 이어지는 joint를 찾는다(fixed joint 포함).
  2) 자세마다 관절값(도)을 joint 이름(j1~j6)으로 짝지어 넣고 변환을 곱한다.
  3) 위치 차이와 두 순서의 회전 차이를 표로 찍고, 마지막에 판정을 한 줄로 적는다.

[사용]
  python3 rt13_urdf_check.py                       # 11/25 2차 기록(사진 값)으로 비교
  python3 rt13_urdf_check.py --poses calib/rt13_poses.txt   # 파일의 자세로 비교
  python3 rt13_urdf_check.py --urdf <다른 URDF 경로>
  python3 rt13_urdf_check.py selftest              # FR5 공칭 DH로 만든 URDF로 이 스크립트 점검

[설정]
  --urdf 기본값: ~/fairino_course/ros2_ws/src/frcobot_ros2/fairino_description/urdf/fairino5_v6.urdf
              (매뉴얼 1.5 명령 1에서 쓴 파일)
  --base / --tip 기본값: base_link / wrist3_link (1.5 결과, cell.yaml tcp.parent_link)
  --poses 파일: 한 줄에 한 자세. 줄의 '마지막 숫자 12개'를 j1~j6(도), x, y, z(mm), rx, ry, rz(도)로 읽는다.
              그래서 "P1 관절 [..6개..] pose [..6개..]" 같은 줄도 그대로 읽힌다. 숫자가 12개 안 되는 줄은 건너뛴다.

[주의]
  - 컨트롤러 값은 Tool 0, User 0일 때 읽은 것이어야 한다. Tool 1(TCP)이면 위치가 155 mm쯤 어긋난다.
  - 위치 차이 1 mm 안팎은 정상일 수 있다. 컨트롤러는 로봇마다 공장에서 보정한 값으로 계산하고,
    URDF는 공칭값이기 때문이다. 수십~백 mm가 나면 링크 이름이나 Tool 번호가 틀린 것이다.

[설계서와의 차이]
  * 매뉴얼 2.4는 tf2_echo를 자세마다 읽어 손으로 비교한다. 이 스크립트는 같은 계산을 한 번에 한다.
    ROS 2를 띄우지 않고 numpy만 쓴다.

의존성: Python 3.8 이상, numpy.
작성: 11-25 (A 파트 도구, 제안).
"""

import argparse
import math
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET

import numpy as np

# ------------------------------------------------------------------------------
# 기본값
# ------------------------------------------------------------------------------
DEFAULT_URDF = "~/fairino_course/ros2_ws/src/frcobot_ros2/fairino_description/urdf/fairino5_v6.urdf"

# 11/25 2차 기록 (m0_test_euler2.png). 각 자세의 두 번째 읽은 값.
# [j1..j6 (도), x, y, z (mm), rx, ry, rz (도)]
POSES_1125 = [
    [-76.991966, -61.246929, 95.142471, -127.590866, -88.642700, 13.621959,
     -245.650452, 600.876404, 212.212357, -176.726181, 2.186646, -0.507859],
    [-77.176674, -61.251282, 94.933403, -126.684113, -87.451607, -6.538714,
     -245.645081, 600.880432, 212.223297, -176.725250, 2.186370, 19.491331],
    [-74.222677, -60.102612, 92.134392, -119.689629, -106.844978, -3.726867,
     -245.653915, 600.879517, 212.214828, 176.433670, -16.634924, 20.368582],
    [-75.877892, -60.916252, 98.794502, -142.885132, -95.874969, 31.258823,
     -245.651932, 600.876404, 212.207031, -164.158035, 2.857155, -17.513573],
    [-77.964859, -58.422031, 104.134293, -171.872070, -82.332413, 38.731918,
     -245.651779, 600.874573, 212.204559, -153.848831, 26.949705, -17.819530],
]

POS_LIMIT_MM = 1.0    # 매뉴얼 2.4 4번 기준
ROT_LIMIT_DEG = 0.1   # 매뉴얼 2.4 6번 기준


# ------------------------------------------------------------------------------
# 회전 도우미
# ------------------------------------------------------------------------------
def Rx(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def Ry(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def Rz(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def urdf_rpy(rpy):
    """URDF origin의 rpy(라디안)를 행렬로. URDF 규칙은 R = Rz(yaw)·Ry(pitch)·Rx(roll)."""
    return Rz(rpy[2]) @ Ry(rpy[1]) @ Rx(rpy[0])


def axis_angle(axis, t):
    """axis 둘레로 t(라디안)만큼 돌리는 행렬 (로드리게스 식)."""
    k = np.asarray(axis, dtype=float)
    k = k / np.linalg.norm(k)
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + math.sin(t) * K + (1 - math.cos(t)) * (K @ K)


def controller_R(seq, rxyz_deg):
    """컨트롤러 rx, ry, rz(도)를 행렬로.

    [인자] seq: 'xyz' = 고정축 x→y→z (R = Rz·Ry·Rx), 'XYZ' = 회전축 X→Y→Z (R = Rx·Ry·Rz).
    [!] hand_eye_solve.py의 controller_R과 같은 뜻이다(축 이름으로 각도를 짝짓는다).
    """
    a, b, c = (math.radians(v) for v in rxyz_deg)
    if seq == "xyz":
        return Rz(c) @ Ry(b) @ Rx(a)
    if seq == "XYZ":
        return Rx(a) @ Ry(b) @ Rz(c)
    raise ValueError(seq)


def rot_diff_deg(Ra, Rb):
    """두 회전 사이의 각도(도). 0이면 같은 자세."""
    c = (np.trace(Ra.T @ Rb) - 1.0) / 2.0
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


# ------------------------------------------------------------------------------
# URDF 읽기와 순기구학
# ------------------------------------------------------------------------------
def load_chain(urdf_path, base, tip):
    """base에서 tip까지 이어지는 joint 목록을 순서대로 돌려준다.

    [반환] [(이름, 종류, xyz, rpy, axis), ...]  base 쪽부터.
    [!] 링크 이름이 URDF에 없으면 있는 링크 이름을 보여 주고 멈춘다.
    """
    root = ET.parse(os.path.expanduser(urdf_path)).getroot()
    by_child = {}
    for j in root.iter("joint"):
        o = j.find("origin")
        xyz = [float(v) for v in (o.get("xyz", "0 0 0") if o is not None else "0 0 0").split()]
        rpy = [float(v) for v in (o.get("rpy", "0 0 0") if o is not None else "0 0 0").split()]
        a = j.find("axis")
        axis = [float(v) for v in a.get("xyz").split()] if a is not None else [1.0, 0.0, 0.0]
        by_child[j.find("child").get("link")] = (
            j.get("name"), j.get("type"), j.find("parent").get("link"), xyz, rpy, axis)
    chain, link = [], tip
    while link != base:
        if link not in by_child:
            links = sorted({l.get("name") for l in root.iter("link")})
            sys.exit("URDF에서 %s → %s 사슬을 못 찾음. 링크 이름: %s" % (base, tip, ", ".join(links)))
        name, kind, parent, xyz, rpy, axis = by_child[link]
        chain.append((name, kind, xyz, rpy, axis))
        link = parent
    return chain[::-1]


def fk(chain, joints_deg):
    """관절값(도, j1~j6)으로 base → tip 변환(4x4, 위치는 m)을 구한다.

    [!] joint 이름이 j1~j6이면 이름으로 짝짓고, 아니면 움직이는 joint 순서대로 짝짓는다.
    """
    movable = [c for c in chain if c[1] in ("revolute", "continuous")]
    names = [c[0] for c in movable]
    if names == ["j%d" % i for i in range(1, 7)]:
        q = dict(zip(names, joints_deg))
    else:
        q = {n: v for n, v in zip(names, joints_deg)}
    T = np.eye(4)
    for name, kind, xyz, rpy, axis in chain:
        A = np.eye(4)
        A[:3, :3] = urdf_rpy(rpy)
        A[:3, 3] = xyz
        T = T @ A
        if kind in ("revolute", "continuous"):
            B = np.eye(4)
            B[:3, :3] = axis_angle(axis, math.radians(q[name]))
            T = T @ B
    return T


def read_poses(path):
    """자세 파일을 읽는다. 줄마다 마지막 숫자 12개를 쓴다."""
    poses = []
    num = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
    with open(os.path.expanduser(path), encoding="utf-8") as f:
        for line in f:
            vals = [float(v) for v in num.findall(line)]
            if len(vals) >= 12:
                poses.append(vals[-12:])
    if not poses:
        sys.exit("%s 에서 숫자 12개짜리 줄을 못 찾음. 형식은 머리말 [설정] 참고" % path)
    return poses


# ------------------------------------------------------------------------------
# 비교
# ------------------------------------------------------------------------------
def compare(chain, poses):
    """자세마다 위치 차이와 두 순서의 회전 차이를 찍고, 판정을 돌려준다."""
    print("%-3s %-28s %-28s %8s %9s %9s" % ("", "URDF 위치 (mm)", "컨트롤러 위치 (mm)", "위치 차", "'xyz'", "'XYZ'"))
    worst = {"pos": 0.0, "xyz": 0.0, "XYZ": 0.0}
    for i, p in enumerate(poses, 1):
        T = fk(chain, p[:6])
        u = T[:3, 3] * 1000.0
        c = np.array(p[6:9])
        dp = float(np.linalg.norm(u - c))
        d = {s: rot_diff_deg(T[:3, :3], controller_R(s, p[9:12])) for s in ("xyz", "XYZ")}
        worst["pos"] = max(worst["pos"], dp)
        for s in d:
            worst[s] = max(worst[s], d[s])
        print("P%-2d [%8.2f %8.2f %8.2f]   [%8.2f %8.2f %8.2f]   %6.2f mm %7.3f° %8.3f°"
              % (i, *u, *c, dp, d["xyz"], d["XYZ"]))
    ok = [s for s in ("xyz", "XYZ") if worst[s] <= ROT_LIMIT_DEG]
    print("-" * 100)
    print("가장 큰 차이: 위치 %.2f mm (기준 %.1f), 'xyz' %.3f°, 'XYZ' %.3f° (기준 %.1f°)"
          % (worst["pos"], POS_LIMIT_MM, worst["xyz"], worst["XYZ"], ROT_LIMIT_DEG))
    if len(ok) == 1:
        print("오일러 순서: '%s'  (--euler %s)" % (ok[0], ok[0]))
    elif not ok:
        print("두 순서 모두 안 맞음: 위치 차이, Tool 0, 링크 이름부터 다시 봄")
    else:
        print("두 순서가 모두 맞음: 자세의 회전이 너무 비슷함. 손목을 더 돌린 자세로 다시")
    if worst["pos"] > 10:
        print("위치가 크게 다름: Tool 1로 읽었거나 --tip 링크 이름이 틀렸을 수 있음")
    elif worst["pos"] > POS_LIMIT_MM:
        print("위치가 기준을 조금 넘음: 공칭 URDF와 컨트롤러 보정값의 차이일 수 있음 (머리말 [주의])")
    return worst, ok


# ------------------------------------------------------------------------------
# 자체 점검
# ------------------------------------------------------------------------------
FR5_DH = [  # (a mm, alpha rad, d mm) - FR5 공칭 표준 DH
    (0.0, math.pi / 2, 152.0), (-425.0, 0.0, 0.0), (-395.0, 0.0, 0.0),
    (0.0, math.pi / 2, 102.0), (0.0, -math.pi / 2, 102.0), (0.0, 0.0, 100.0)]


def dh_fk(q_deg):
    T = np.eye(4)
    for (a, al, d), t in zip(FR5_DH, np.radians(q_deg)):
        ct, st, ca, sa = math.cos(t), math.sin(t), math.cos(al), math.sin(al)
        T = T @ np.array([[ct, -st * ca, st * sa, a * ct], [st, ct * ca, -ct * sa, a * st],
                          [0, sa, ca, d], [0, 0, 0, 1]])
    return T


def dh_urdf_text():
    """FR5 공칭 DH와 같은 URDF를 만든다(마지막은 fixed joint로 wrist3_link에 잇는다)."""
    links = ["base_link", "l1", "l2", "l3", "l4", "l5", "l6", "wrist3_link"]
    out = ['<robot name="dh">'] + ['<link name="%s"/>' % l for l in links]
    prev = (0.0, 0.0, 0.0)  # 앞 DH 행의 (a, alpha, d)
    for i in range(6):
        a, al, d = prev
        out.append('<joint name="j%d" type="revolute"><parent link="%s"/><child link="%s"/>'
                   '<origin xyz="%r 0 %r" rpy="%r 0 0"/><axis xyz="0 0 1"/></joint>'
                   % (i + 1, links[i], links[i + 1], a / 1000, d / 1000, al))
        prev = FR5_DH[i]
    a, al, d = prev
    out.append('<joint name="flange" type="fixed"><parent link="l6"/><child link="wrist3_link"/>'
               '<origin xyz="%r 0 %r" rpy="%r 0 0"/></joint></robot>' % (a / 1000, d / 1000, al))
    return "\n".join(out)


def selftest():
    """공칭 DH로 만든 URDF와 'xyz'로 만든 가짜 컨트롤러 값이 0 mm, 0°로 맞는지 본다."""
    with tempfile.NamedTemporaryFile("w", suffix=".urdf", delete=False) as f:
        f.write(dh_urdf_text())
        path = f.name
    chain = load_chain(path, "base_link", "wrist3_link")
    fake = []
    for p in POSES_1125:
        T = dh_fk(p[:6])
        R = T[:3, :3]
        ry = math.asin(-R[2, 0])
        rx = math.atan2(R[2, 1], R[2, 2])
        rz = math.atan2(R[1, 0], R[0, 0])
        fake.append(list(p[:6]) + list(T[:3, 3]) + [math.degrees(v) for v in (rx, ry, rz)])
    print("[1] 가짜 컨트롤러 값('xyz'로 만듦)과 비교: 위치 0, 'xyz' 0이어야 함")
    worst, ok = compare(chain, fake)
    good = worst["pos"] < 1e-6 and ok == ["xyz"]
    print("\n[2] 11/25 2차 기록과 공칭 DH 비교(참고): 위치 약 1 mm, 'xyz'가 맞아야 함")
    worst2, ok2 = compare(chain, POSES_1125)
    good = good and ok2 == ["xyz"] and worst2["pos"] < 2.0
    os.unlink(path)
    print("\nselftest %s" % ("통과" if good else "실패"))
    return 0 if good else 1


def main():
    ap = argparse.ArgumentParser(description="RT-13 URDF 비교 (매뉴얼 2.4)")
    ap.add_argument("cmd", nargs="?", default="check", choices=["check", "selftest"])
    ap.add_argument("--urdf", default=DEFAULT_URDF)
    ap.add_argument("--base", default="base_link")
    ap.add_argument("--tip", default="wrist3_link")
    ap.add_argument("--poses", default=None, help="자세 파일 (없으면 11/25 2차 기록)")
    args = ap.parse_args()
    if args.cmd == "selftest":
        sys.exit(selftest())
    chain = load_chain(args.urdf, args.base, args.tip)
    print("URDF: %s" % os.path.expanduser(args.urdf))
    print("사슬: %s" % " → ".join(c[0] for c in chain))
    poses = read_poses(args.poses) if args.poses else POSES_1125
    print("자세: %s (%d개)\n" % (args.poses or "11/25 2차 기록", len(poses)))
    compare(chain, poses)


if __name__ == "__main__":
    main()
