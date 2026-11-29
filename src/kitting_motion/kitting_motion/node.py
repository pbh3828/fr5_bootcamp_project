"""node.py - kitting_motion ROS 2 노드.

액션  motion/go_pose, motion/pick, motion/place
서비스 motion/check_reach, motion/get_grip_state, motion/emergency_stop, motion/reset_stop

실행 구성: MultiThreadedExecutor + callback group 2개
- svc_group (Reentrant): 액션/서비스 서버. 이동 시퀀스는 여기서 오래 돈다.
- io_group  (Reentrant): Command Server 클라이언트, /compute_ik 클라이언트. 서버 콜백 안에서 부르므로 분리한다.
상태 구독(StateBridge)은 기본 group 에 둔다. 서버 콜백이 길어도 상태가 계속 갱신된다.

이 파일은 문법 검사만 했다. ROS 에서 실행해 본 적이 없다.
[확인 필요] 표시는 설계서/인터페이스 패키지와 대조해야 하는 가정이다. robot_io.py 가 이미 있으면 아래 어댑터를 그쪽으로 바꾼다.
"""
import re
import threading
import time
from typing import Optional, Sequence, Tuple

import numpy as np
import rclpy
import yaml
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.parameter import Parameter
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from scipy.spatial.transform import Rotation as R
from std_srvs.srv import Trigger

from fairino_msgs.srv import RemoteCmdInterface                       # [확인 필요] cmd_str / cmd_res
from kitting_interfaces.action import GoPose, Pick, Place             # [확인 필요] 패키지/필드 이름
from kitting_interfaces.msg import GripState                          # [확인 필요] state, width_mm, verified
from kitting_interfaces.srv import CheckReach, GetGripState          # [확인 필요]

from . import motions as M
from .reach import MoveItIK, ReachConfig, check_targets
from .state_bridge import StateBridge


def _pos_quat_from_tcp(tcp) -> Tuple[np.ndarray, np.ndarray]:
    """(x,y,z mm, rx,ry,rz deg) -> (pos m, quat xyzw). 오일러는 R = Rz*Ry*Rx (scipy 'xyz' 외재)."""
    pos = np.array(tcp[:3], float) / 1000.0
    quat = R.from_euler("xyz", tcp[3:6], degrees=True).as_quat()
    return pos, quat


class CmdClient:
    """Command Server(fairino_remote_command_service) 호출. spin 하지 않고 폴링한다."""

    def __init__(self, node: Node, group, timeout_s: float = 2.0, srv: str = "/fairino_remote_command_service"):
        self._cli = node.create_client(RemoteCmdInterface, srv, callback_group=group)
        self._timeout = timeout_s

    def call(self, cmd: str) -> Optional[str]:
        req = RemoteCmdInterface.Request()
        req.cmd_str = cmd
        fut = self._cli.call_async(req)
        t0 = time.monotonic()
        while not fut.done():
            if time.monotonic() - t0 > self._timeout:
                fut.cancel()
                return None
            time.sleep(0.005)
        res = fut.result()
        return None if res is None else str(res.cmd_res)


class RobotAdapter:
    """RobotPort 구현. 명령 문자열은 D09 3.1 표기를 따랐다 [확인 필요]."""

    def __init__(self, cmd: CmdClient, bridge: StateBridge, tool_num: int = 1):
        self.cmd, self.bridge = cmd, bridge
        self.softestop = False

    def _ok(self, res: Optional[str]) -> bool:
        return res is not None and res.strip().startswith("0")

    def move_j(self, joints_deg, v):
        j = ",".join(f"{x:.4f}" for x in joints_deg)
        if not self._ok(self.cmd.call(f"JNTPoint(1,{j})")):
            return
        self.cmd.call(f"MoveJ(JNT1,{v},1,0)")

    def move_l(self, pos_m, quat_xyzw, v):
        x, y, z = (float(p) * 1000.0 for p in pos_m)
        rx, ry, rz = R.from_quat(quat_xyzw).as_euler("xyz", degrees=True)
        if not self._ok(self.cmd.call(f"CARTPoint(1,{x:.3f},{y:.3f},{z:.3f},{rx:.4f},{ry:.4f},{rz:.4f})")):
            return
        self.cmd.call(f"MoveL(CART1,{v},1,0)")

    def wait_done(self, timeout_s: float) -> bool:
        """robot_motion_done 이 연속 3번 1 이면 도착 (D09 3.3). 오래된 1 을 피하려고 0.3초는 기다린다."""
        t0 = time.monotonic()
        seen_busy, ok_count = False, 0
        while time.monotonic() - t0 < timeout_s:
            s = self.bridge.latest
            if s is None or not s.connected:
                return False
            if s.motion_done is False:
                seen_busy, ok_count = True, 0
            elif s.motion_done and (seen_busy or time.monotonic() - t0 > 0.3):
                ok_count += 1
                if ok_count >= 3:
                    return True
            time.sleep(0.05)
        return False

    def tcp(self):
        s = self.bridge.latest
        if s is None or s.tcp is None:
            raise RuntimeError("TCP 상태 없음")
        return _pos_quat_from_tcp(s.tcp)

    def status(self) -> dict:
        s = self.bridge.latest
        if s is None or not s.connected:
            return {"connected": False}
        return {"connected": True, "estop": bool(s.estop), "softestop": self.softestop,
                "protective": bool(s.abnormal_stop), "fault": bool(s.fault)}   # abnormal_stop 의미 [확인 필요]

    def stop(self):
        self.cmd.call("StopMotion()")


class GripAdapter:
    """GripPort 구현. percent_to_mm 는 gripper.yaml 의 두 점으로 선형 변환."""

    def __init__(self, cmd: CmdClient, bridge: StateBridge, gcfg: dict):
        self.cmd, self.bridge, self.g = cmd, bridge, gcfg
        p = gcfg.get("percent_to_mm", [0, 0, 100, 40])
        flat = [float(v) for pair in p for v in (pair if isinstance(pair, (list, tuple)) else [pair])]
        self._p0, self._m0, self._p1, self._m1 = flat[:4]
        self._timeout = float(gcfg.get("motion_timeout_s", 3.0))

    def _move(self, pct: float) -> bool:
        if self.cmd.call("ActGripper(1,1)") is None:
            return False
        if self.cmd.call(f"MoveGripper(1,{pct})") is None:
            return False
        t0 = time.monotonic()
        while time.monotonic() - t0 < self._timeout:
            s = self.bridge.latest
            if s is not None and s.grip_motion_done:
                return True
            time.sleep(0.05)
        return False

    def open(self) -> bool:
        return self._move(float(self.g.get("open_percent", 100)))

    def close(self) -> bool:
        return self._move(float(self.g.get("close_percent", 0)))

    def state(self) -> M.GripInfo:
        res = self.cmd.call("GetGripperCurPosition")
        nums = re.findall(r"-?\d+\.?\d*", res or "")
        if len(nums) < 3:
            return M.GripInfo(M.UNKNOWN, None, False)
        pos = float(nums[-1])                                    # res,fault,position [확인 필요]
        mm = self._m0 + (pos - self._p0) * (self._m1 - self._m0) / (self._p1 - self._p0)
        return M.GripInfo(M.UNKNOWN, mm, bool(self.g.get("verified", False)))


class KittingMotionNode(Node):
    def __init__(self):
        super().__init__("kitting_motion")
        self.declare_parameter("cell_yaml", "")
        self.declare_parameter("gripper_yaml", "")
        self.declare_parameter("planning_group", "")
        self.declare_parameter("tcp_link", "pgea_tcp")
        self.declare_parameter("joint_topic", "/joint_states")
        self.declare_parameter("publish_joint_states", True)
        # self.declare_parameter("joint_lo_deg", [0.0] * 0)
        # self.declare_parameter("joint_hi_deg", [0.0] * 0)
        self.declare_parameter("joint_lo_deg", Parameter.Type.DOUBLE_ARRAY)
        self.declare_parameter("joint_hi_deg", Parameter.Type.DOUBLE_ARRAY)

        with open(self.get_parameter("cell_yaml").value, encoding="utf-8") as f:
            self.cell = yaml.safe_load(f)
        with open(self.get_parameter("gripper_yaml").value, encoding="utf-8") as f:
            self.gcfg = yaml.safe_load(f)
        rb, hh = self.cell["robot"], self.cell["heights"]
        self.heights = hh
        self.joint_names = rb.get("joint_names", ["j1", "j2", "j3", "j4", "j5", "j6"])

        self.svc_group = ReentrantCallbackGroup()
        self.io_group = ReentrantCallbackGroup()

        self.bridge = StateBridge(
            self, rate_hz=10.0, joint_names=self.joint_names,
            joint_topic=self.get_parameter("joint_topic").value,
            publish_joint_states=self.get_parameter("publish_joint_states").value)
        cmd = CmdClient(self, self.io_group, timeout_s=float(rb.get("cmd_timeout_s", 2.0)))
        self.robot = RobotAdapter(cmd, self.bridge, int(rb.get("tool_num", 1)))
        self.grip = GripAdapter(cmd, self.bridge, self.gcfg)

        self.mcfg = M.MotionConfig(
            # safe_height_m=float(hh["safe_height_m"]),
            safe_height_m=hh["safe_height_m"],
            approach_m=float(hh["approach_mm"]) / 1000.0,
            slow_zone_m=float(hh["slow_zone_mm"]) / 1000.0,
            v_movej=float(rb.get("v_movej", 30)),
            v_movel_fast=float(rb.get("v_movel_fast", 20)),
            v_movel_slow=float(rb.get("v_movel_slow", 5)),
            expected_width_mm=float(self.gcfg.get("expected_width_mm", 25.0)),
            width_tol_mm=float(self.gcfg.get("width_tolerance_mm", 3.0)),
            empty_below_mm=float(self.gcfg.get("empty_below_mm", 5.0)),
            poses_deg=self.cell.get("poses_deg") or {},
        )
        self.cancel = threading.Event()
        self.motions = M.Motions(self.robot, self.grip, self.mcfg, self.cancel)
        self._busy = threading.Lock()

        self.ik = MoveItIK(self, self.get_parameter("planning_group").value,
                           self.get_parameter("tcp_link").value, self.joint_names,
                           callback_group=self.io_group)
        self.reach_cfg = ReachConfig(
            approach_m=self.mcfg.approach_m,
            limit_margin_deg=float(rb.get("joint_limit_margin_deg", 5.0)),
            j6_ref_deg=rb.get("j6_ref_deg"),
        )

        g = self.svc_group
        self.create_service(CheckReach, "motion/check_reach", self._on_check_reach, callback_group=g)
        self.create_service(GetGripState, "motion/get_grip_state", self._on_get_grip, callback_group=g)
        self.create_service(Trigger, "motion/emergency_stop", self._on_estop, callback_group=g)
        self.create_service(Trigger, "motion/reset_stop", self._on_reset, callback_group=g)
        for typ, name, fn in ((GoPose, "motion/go_pose", self._exec_go),
                              (Pick, "motion/pick", self._exec_pick),
                              (Place, "motion/place", self._exec_place)):
            ActionServer(self, typ, name, execute_callback=fn, goal_callback=self._on_goal,
                         cancel_callback=self._on_cancel, callback_group=g)

    # ---- 서비스 ----
    def _grip_msg(self, info: Optional[M.GripInfo]) -> GripState:
        m = GripState()
        if info is not None:
            m.state, m.verified = info.state, bool(info.verified)
            m.width_mm = float(info.width_mm) if info.width_mm is not None else 0.0
        return m

    def _on_get_grip(self, req, res):
        info = self.grip.state()
        info.state = M.classify_grip(info, self.mcfg.expected_width_mm, self.mcfg.width_tol_mm,
                                     self.mcfg.empty_below_mm)
        res.code, res.grip = M.OK, self._grip_msg(info)
        return res

    def _on_check_reach(self, req, res):
        n = len(req.targets)
        # lo = list(self.get_parameter("joint_lo_deg").value)
        # hi = list(self.get_parameter("joint_hi_deg").value)
        lo = list(self.get_parameter("joint_lo_deg").value or [])
        hi = list(self.get_parameter("joint_hi_deg").value or [])
        snap = self.bridge.latest
        state = None
        if snap is not None and snap.connected and snap.joints_deg:
            state = [float(np.radians(v)) for v in snap.joints_deg]
        if len(lo) != 6 or len(hi) != 6:
            res.code, res.reachable, res.reasons = M.MOTIONFAILED, [False] * n, ["NOLIMITS"] * n
            return res
        targets = [[p.position.x, p.position.y, p.position.z] for p in req.targets]
        ok, why = check_targets(targets, [float(y) for y in req.yaws], state, self.ik,
                                np.radians(lo).tolist(), np.radians(hi).tolist(), self.reach_cfg)
        res.code, res.reachable, res.reasons = M.OK, ok, why
        return res

    def _on_estop(self, req, res):
        self.robot.softestop = True
        self.cancel.set()
        self.robot.stop()
        res.success, res.message = True, "softestop"
        return res

    def _on_reset(self, req, res):
        self.robot.softestop = False
        self.cancel.clear()
        res.success, res.message = True, "reset"
        return res

    # ---- 액션 공통 ----
    def _on_goal(self, goal):
        if self.robot.softestop or self._busy.locked():
            return GoalResponse.REJECT
        return GoalResponse.ACCEPT

    def _on_cancel(self, goal_handle):
        self.cancel.set()
        self.robot.stop()
        return CancelResponse.ACCEPT

    def _run(self, goal_handle, result_msg, feedback_cls, fn):
        if not self._busy.acquire(blocking=False):
            goal_handle.abort()
            result_msg.code = M.MOTIONFAILED
            return result_msg
        try:
            if not self.robot.softestop:
                self.cancel.clear()

            def fb(stage, p):
                msg = feedback_cls()
                msg.stage, msg.progress = stage, float(p)    # Pick/Place 피드백에 progress 가 없으면 [확인 필요]
                goal_handle.publish_feedback(msg)

            r = fn(fb)
            result_msg.code = int(r.code)
            if hasattr(result_msg, "grip"):
                result_msg.grip = self._grip_msg(r.grip)
            if r.code == M.OK:
                goal_handle.succeed()
            elif r.code == M.CANCELED and goal_handle.is_cancel_requested:
                goal_handle.canceled()
            else:
                goal_handle.abort()
            return result_msg
        finally:
            self._busy.release()

    def _exec_go(self, gh):
        return self._run(gh, GoPose.Result(), GoPose.Feedback, lambda fb: self.motions.go_pose(gh.request.pose_name, fb))

    def _grip_depth(self, item_code: str) -> Optional[float]:
        for size, mm in (self.gcfg.get("grip_depth_mm") or {}).items():
            if str(item_code).startswith(str(size)):
                return float(mm) / 1000.0
        return None

    def _exec_pick(self, gh):
        q = gh.request
        depth = self._grip_depth(q.item_code)
        if depth is None:
            gh.abort()
            r = Pick.Result()
            r.code = M.MOTIONFAILED
            return r
        p = q.top_pose.position
        return self._run(gh, Pick.Result(), Pick.Feedback, lambda fb: self.motions.pick(
            [p.x, p.y, p.z], q.grasp_yaw, depth, q.expected_width_mm or None, fb))

    def _release_above(self, target_type: int) -> Optional[float]:
        key = {0: "release_above_plate_mm", 1: "release_above_ng_mm", 2: "release_above_slot_mm",
               3: "release_above_plate_mm"}.get(int(target_type))      # 3(JIG) 매핑 [확인 필요]
        v = self.heights.get(key) if key else None
        return None if v is None else float(v) / 1000.0

    def _exec_place(self, gh):
        q = gh.request
        rel = self._release_above(q.target_type)
        if rel is None:
            gh.abort()
            r = Place.Result()
            r.code = M.MOTIONFAILED
            return r
        p = q.target_pose.position
        return self._run(gh, Place.Result(), Place.Feedback, lambda fb: self.motions.place(
            [p.x, p.y, p.z], q.yaw, rel, q.expected_width_mm or None, fb))


def main():
    rclpy.init()
    node = KittingMotionNode()
    ex = MultiThreadedExecutor(num_threads=6)
    ex.add_node(node)
    try:
        ex.spin()
    finally:
        node.bridge.stop()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()