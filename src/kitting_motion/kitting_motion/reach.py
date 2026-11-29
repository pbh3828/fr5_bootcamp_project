"""reach.py - CheckReach 계산부 (D09 7).

MoveIt 2 의 IK 로 목표 위치들이 닿는지 미리 본다. 로봇은 움직이지 않는다.
- check_targets : ROS 없이 시험 가능 (ik 함수를 주입받는다)
- MoveItIK      : /compute_ik 어댑터. 콜백 안에서 불러도 막히지 않게 spin 을 하지 않고 future 를 폴링한다.
                  서비스 콜백과 다른(또는 Reentrant) callback group + MultiThreadedExecutor 에서 써야 한다.
                  MoveIt 은 URDF 링크만 알므로 tip_link 는 URDF 의 마지막 링크(wrist3_link)로 두고,
                  tip_to_tcp(tip 에서 본 tcp 의 위치 m, 방향 quat)로 목표를 tip 기준으로 바꿔 보낸다.

사유: NOSTATE, IKFAIL, COLLISION, JOINTLIMIT, LINEJUMP, J6RANGE
기본 임계값은 설계서 텍스트가 깨져 있어 추정이다. 설계서 D09 7.2, cell.yaml 과 대조할 것.
관절 한계(lo_rad, hi_rad)가 None 이면 한계 확인만 건너뛴다 (cell.yaml 약속).
"""
import math
import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence, Tuple

import numpy as np
from scipy.spatial.transform import Rotation as R

from .motions import tcp_quat as tcp_quat_for_yaw   # Pick/Place 와 같은 식을 쓴다

NOSTATE = "NOSTATE"
IKFAIL = "IKFAIL"
COLLISION = "COLLISION"
JOINTLIMIT = "JOINTLIMIT"
LINEJUMP = "LINEJUMP"
J6RANGE = "J6RANGE"


@dataclass(frozen=True)
class ReachConfig:
    approach_m: float = 0.060
    n_line: int = 5
    max_jump_deg: float = 10.0
    limit_margin_deg: float = 5.0
    j6_ref_deg: Optional[float] = None
    j6_half_range_deg: float = 90.0


IkFn = Callable[[Sequence[float], Sequence[float], Sequence[float]], Tuple[str, Optional[List[float]]]]


def line_points(pos_m: Sequence[float], approach_m: float, n: int) -> List[np.ndarray]:
    p = np.asarray(pos_m, float)
    top = p + np.array([0.0, 0.0, approach_m])
    if n < 2:
        return [p]
    return [top + (p - top) * (i / (n - 1)) for i in range(n)]


def check_limits(q_rad, lo_rad, hi_rad, margin_deg: float) -> bool:
    m = math.radians(margin_deg)
    return all(l + m <= v <= h - m for v, l, h in zip(q_rad, lo_rad, hi_rad))


def check_one(pos_m, yaw_rad, seed_rad, ik: IkFn, lo_rad, hi_rad, cfg: ReachConfig) -> Tuple[bool, str]:
    quat = tcp_quat_for_yaw(yaw_rad)
    prev = list(seed_rad)
    prev_sol = None
    use_limits = lo_rad is not None and hi_rad is not None
    for p in line_points(pos_m, cfg.approach_m, cfg.n_line):
        status, sol = ik(p.tolist(), quat.tolist(), prev)
        if status == "collision":
            return False, COLLISION
        if status != "ok" or sol is None:
            return False, IKFAIL
        if use_limits and not check_limits(sol, lo_rad, hi_rad, cfg.limit_margin_deg):
            return False, JOINTLIMIT
        if prev_sol is not None:
            jump = max(abs(a - b) for a, b in zip(sol, prev_sol))
            if math.degrees(jump) > cfg.max_jump_deg:
                return False, LINEJUMP
        if cfg.j6_ref_deg is not None:
            if abs(math.degrees(sol[5]) - cfg.j6_ref_deg) > cfg.j6_half_range_deg:
                return False, J6RANGE
        prev_sol = sol
        prev = sol
    return True, ""


def check_targets(targets_m, yaws_rad, state_rad, ik: IkFn, lo_rad, hi_rad,
                  cfg: ReachConfig = ReachConfig()) -> Tuple[List[bool], List[str]]:
    n = len(targets_m)
    if len(yaws_rad) != n:
        raise ValueError("targets 와 yaws 길이가 다름")
    if state_rad is None:
        return [False] * n, [NOSTATE] * n
    ok, why = [], []
    for pos, yaw in zip(targets_m, yaws_rad):
        r, s = check_one(pos, yaw, state_rad, ik, lo_rad, hi_rad, cfg)
        ok.append(r)
        why.append(s)
    return ok, why


class MoveItIK:
    """/compute_ik 어댑터 (방식 B: callback group 분리 + future 폴링).

    callback_group 에는 서비스/액션 서버와 다른 group 이나 ReentrantCallbackGroup 을 준다.
    실행기는 MultiThreadedExecutor 여야 한다. 단일 스레드면 폴링 중에 응답을 처리할 수 없어 시간 초과가 난다.
    tip_to_tcp = (위치 m [x,y,z], 방향 quat [x,y,z,w]): tip_link 좌표계에서 본 tcp.
    """

    def __init__(self, node, group: str, tip_link: str, joint_names: Sequence[str],
                 frame: str = "base_link", timeout_s: float = 0.1, srv: str = "/compute_ik",
                 callback_group=None, poll_s: float = 0.005,
                 tip_to_tcp=((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))):
        from moveit_msgs.srv import GetPositionIK
        self._Req = GetPositionIK.Request
        self._group = group
        self._tip = tip_link
        self._names = list(joint_names)
        self._frame = frame
        self._timeout = float(timeout_s)
        self._poll = poll_s
        self._p_tt = np.asarray(tip_to_tcp[0], float)
        self._R_tt = R.from_quat(tip_to_tcp[1])
        self.last_error = None          # 마지막 MoveItErrorCodes 값 (원인 확인용)
        self._cli = node.create_client(GetPositionIK, srv, callback_group=callback_group)

    def ready(self, wait_s: float = 0.0) -> bool:
        return self._cli.wait_for_service(timeout_sec=wait_s)

    def _tcp_to_tip(self, pos_m, quat_xyzw):
        """tcp 자세 -> tip 링크 자세. T_base_tip = T_base_tcp * inv(T_tip_tcp)."""
        R_tip = R.from_quat(quat_xyzw) * self._R_tt.inv()
        p_tip = np.asarray(pos_m, float) - R_tip.apply(self._p_tt)
        return p_tip, R_tip.as_quat()

    def __call__(self, pos_m, quat_xyzw, seed_rad):
        from builtin_interfaces.msg import Duration
        from geometry_msgs.msg import PoseStamped
        pos_m, quat_xyzw = self._tcp_to_tip(pos_m, quat_xyzw)
        req = self._Req()
        r = req.ik_request
        r.group_name = self._group
        r.avoid_collisions = True
        r.ik_link_name = self._tip
        r.robot_state.joint_state.name = self._names
        r.robot_state.joint_state.position = [float(v) for v in seed_rad]
        ps = PoseStamped()
        ps.header.frame_id = self._frame
        ps.pose.position.x, ps.pose.position.y, ps.pose.position.z = [float(v) for v in pos_m]
        (ps.pose.orientation.x, ps.pose.orientation.y,
         ps.pose.orientation.z, ps.pose.orientation.w) = [float(v) for v in quat_xyzw]
        r.pose_stamped = ps
        sec = int(self._timeout)
        r.timeout = Duration(sec=sec, nanosec=int((self._timeout - sec) * 1e9))
        fut = self._cli.call_async(req)
        t0 = time.monotonic()
        while not fut.done():
            if time.monotonic() - t0 > self._timeout + 1.0:
                fut.cancel()
                self.last_error = "timeout"
                return "fail", None
            time.sleep(self._poll)
        res = fut.result()
        if res is None:
            self.last_error = "noresult"
            return "fail", None
        code = res.error_code.val
        self.last_error = code
        if code == 1:
            js = res.solution.joint_state
            pos = dict(zip(js.name, js.position))
            if any(n not in pos for n in self._names):
                return "fail", None
            return "ok", [pos[n] for n in self._names]
        if code == -12:  # GOAL_IN_COLLISION (moveit_msgs/MoveItErrorCodes 로 확인 필요)
            return "collision", None
        return "fail", None