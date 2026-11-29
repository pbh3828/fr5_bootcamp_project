"""motions.py - GoPose / Pick / Place 이동 순서 (D09 5). ROS 에 의존하지 않는다.

로봇과 그리퍼는 포트(Protocol)로 주입받는다. node.py 가 실제 어댑터를 만들어 넣는다.
각 함수는 MotionResult(code, grip, stage) 를 돌려주고, 단계마다 feedback(stage, progress) 를 부른다.

높이 규칙 (cell.yaml 기준으로 고침):
- safe_height_m : base_link 기준 '절대 높이'(m). 이 높이 위에서만 옆으로 움직인다. None 이면 208.
- approach_m    : 목표 바로 위 접근 높이 (목표 z 에 더한다)
- slow_zone_m   : 이 높이부터는 느린 속도로 내려감 (Place)
grip_depth_m, release_above_m 는 기본값을 두지 않았다. 잘못 넣으면 블록을 떨어뜨리거나 누르므로 호출하는 쪽이 정한다.

이동 명령(move_j, move_l)이 False 를 돌려주면 거부된 것으로 보고 208 로 끝낸다.
(None 을 돌려주는 가짜 로봇은 성공으로 본다.)
"""
import math
import threading
from dataclasses import dataclass
from typing import Callable, Optional, Protocol, Sequence, Tuple

import numpy as np
from scipy.spatial.transform import Rotation as R

# 결과 코드 (설계서 D06/D07 값). kitting_interfaces 의 ResultCode 와 대조할 것.
OK = 0
EMPTYGRASP = 103
GRASPWIDTHABNORMAL = 104
PROTECTIVESTOP = 202
DROPPEDUNKNOWN = 203
NODETIMEOUT = 206
ROBOTFAULT = 207
MOTIONFAILED = 208
CANCELED = 209
SOFTESTOP = 210

HOLDING, EMPTY, ABNORMAL, UNKNOWN = "HOLDING", "EMPTY", "ABNORMAL", "UNKNOWN"


@dataclass
class GripInfo:
    state: str = UNKNOWN
    width_mm: Optional[float] = None
    verified: bool = False


@dataclass
class MotionResult:
    code: int
    grip: Optional[GripInfo] = None
    stage: str = ""


class RobotPort(Protocol):
    def move_j(self, joints_deg: Sequence[float], v: float) -> Optional[bool]: ...
    def move_l(self, pos_m: Sequence[float], quat_xyzw: Sequence[float], v: float) -> Optional[bool]: ...
    def wait_done(self, timeout_s: float) -> bool: ...
    def tcp(self) -> Tuple[np.ndarray, np.ndarray]: ...      # (pos_m, quat_xyzw)
    def status(self) -> dict: ...                            # connected, estop, softestop, fault, protective
    def stop(self) -> None: ...


class GripPort(Protocol):
    def open(self) -> bool: ...
    def close(self) -> bool: ...
    def state(self) -> GripInfo: ...


@dataclass(frozen=True)
class MotionConfig:
    safe_height_m: Optional[float] = None     # base_link 절대 높이. None 이면 이동 액션은 208
    approach_m: float = 0.060
    slow_zone_m: float = 0.015
    v_movej: float = 30.0
    v_movel_fast: float = 20.0
    v_movel_slow: float = 5.0
    move_timeout_s: float = 30.0
    expected_width_mm: float = 25.0
    width_tol_mm: float = 3.0
    empty_below_mm: float = 5.0
    poses_deg: Optional[dict] = None


def tcp_quat(yaw_rad: float) -> np.ndarray:
    return (R.from_euler("z", yaw_rad) * R.from_euler("x", math.pi)).as_quat()


def classify_grip(info: GripInfo, expected_mm: float, tol_mm: float, empty_below_mm: float) -> str:
    """verified 가 false 면 판정하지 않고 UNKNOWN (D09 6.1)."""
    if not info.verified or info.width_mm is None:
        return UNKNOWN
    if info.width_mm < empty_below_mm:
        return EMPTY
    if abs(info.width_mm - expected_mm) <= tol_mm:
        return HOLDING
    return ABNORMAL


class _Abort(Exception):
    def __init__(self, code: int, stage: str):
        self.code, self.stage = code, stage


class Motions:
    def __init__(self, robot: RobotPort, grip: GripPort, cfg: MotionConfig,
                 cancel: Optional[threading.Event] = None):
        self.r = robot
        self.g = grip
        self.cfg = cfg
        self.cancel = cancel or threading.Event()

    # ---- 공통 ----
    def _check(self, stage: str) -> None:
        if self.cancel.is_set():
            self.r.stop()
            raise _Abort(CANCELED, stage)
        st = self.r.status()
        if not st.get("connected", True):
            raise _Abort(NODETIMEOUT, stage)
        if st.get("softestop") or st.get("estop"):
            raise _Abort(SOFTESTOP, stage)
        if st.get("protective"):
            raise _Abort(PROTECTIVESTOP, stage)
        if st.get("fault"):
            raise _Abort(ROBOTFAULT, stage)

    def _wait(self, stage: str) -> None:
        ok = self.r.wait_done(self.cfg.move_timeout_s)
        self._check(stage)
        if not ok:
            raise _Abort(MOTIONFAILED, stage)

    def _safe_z(self) -> float:
        if self.cfg.safe_height_m is None:
            raise _Abort(MOTIONFAILED, "no_safe_height")
        return float(self.cfg.safe_height_m)

    def _tcp(self, stage: str):
        try:
            return self.r.tcp()
        except RuntimeError:
            raise _Abort(NODETIMEOUT, stage)

    def _move_l(self, stage: str, pos, quat, v: float) -> None:
        self._check(stage)
        if self.r.move_l([float(x) for x in pos], [float(q) for q in quat], v) is False:
            raise _Abort(MOTIONFAILED, stage)
        self._wait(stage)

    def _line(self, stage: str, pos, yaw, v: float) -> None:
        self._move_l(stage, pos, tcp_quat(yaw).tolist(), v)

    def _rise(self, stage: str, v: float) -> None:
        """현재 x,y 에서 수직으로 safe_height_m(절대 높이)까지 올라간다. 이미 높으면 그대로."""
        pos, quat = self._tcp(stage)
        z = max(float(pos[2]), self._safe_z())
        if z - float(pos[2]) > 1e-4:
            self._move_l(stage, (pos[0], pos[1], z), list(quat), v)

    def _grip_cmd(self, stage: str, fn) -> None:
        self._check(stage)
        if not fn():
            raise _Abort(NODETIMEOUT, stage)

    @staticmethod
    def _fb(cb, stage: str, p: float) -> None:
        if cb:
            cb(stage, p)

    # ---- GoPose ----
    def go_pose(self, name: str, feedback: Optional[Callable] = None) -> MotionResult:
        stage = "moving"
        c = self.cfg
        try:
            self._fb(feedback, stage, 0.0)
            if name == "SAFELIFT":
                self._rise(stage, c.v_movel_slow)
            else:
                joints = (c.poses_deg or {}).get(name)
                if joints is None or len(joints) != 6 or any(j is None for j in joints):
                    return MotionResult(MOTIONFAILED, None, "unknown_pose")  # null/없음: 208 (D09 9)
                self._rise(stage, c.v_movel_slow)                            # 먼저 올린 뒤 관절 이동
                self._check(stage)
                if self.r.move_j([float(j) for j in joints], c.v_movej) is False:
                    raise _Abort(MOTIONFAILED, stage)
                self._wait(stage)
            self._fb(feedback, stage, 1.0)
            return MotionResult(OK, None, stage)
        except _Abort as a:
            return MotionResult(a.code, None, a.stage)

    # ---- Pick ----
    def pick(self, top_m: Sequence[float], yaw_rad: float, grip_depth_m: float,
             expected_width_mm: Optional[float] = None,
             feedback: Optional[Callable] = None) -> MotionResult:
        c = self.cfg
        exp = expected_width_mm or c.expected_width_mm
        x, y, z = (float(v) for v in top_m)
        info = GripInfo()
        try:
            safe = self._safe_z()
            self._fb(feedback, "approach", 0.0)
            self._grip_cmd("approach", self.g.open)
            self._rise("approach", c.v_movel_fast)
            self._line("approach", (x, y, safe), yaw_rad, c.v_movel_fast)
            self._line("approach", (x, y, z + c.approach_m), yaw_rad, c.v_movel_fast)
            self._fb(feedback, "descend", 0.25)
            self._line("descend", (x, y, z - grip_depth_m), yaw_rad, c.v_movel_slow)
            self._fb(feedback, "close", 0.5)
            self._grip_cmd("close", self.g.close)
            info = self.g.state()
            info.state = classify_grip(info, exp, c.width_tol_mm, c.empty_below_mm)
            if info.state == EMPTY:
                return MotionResult(EMPTYGRASP, info, "close")
            if info.state == ABNORMAL:
                return MotionResult(GRASPWIDTHABNORMAL, info, "close")
            self._fb(feedback, "lift", 0.75)
            self._line("lift", (x, y, z + c.approach_m), yaw_rad, c.v_movel_slow)
            self._line("lift", (x, y, safe), yaw_rad, c.v_movel_fast)
            self._fb(feedback, "lift", 1.0)
            return MotionResult(OK, info, "lift")   # verified false 면 state=UNKNOWN 으로 OK
        except _Abort as a:
            return MotionResult(a.code, info, a.stage)

    # ---- Place ----
    def place(self, target_m: Sequence[float], yaw_rad: float, release_above_m: float,
              expected_width_mm: Optional[float] = None,
              feedback: Optional[Callable] = None) -> MotionResult:
        c = self.cfg
        exp = expected_width_mm or c.expected_width_mm
        x, y, z = (float(v) for v in target_m)
        info = GripInfo()
        try:
            safe = self._safe_z()
            self._fb(feedback, "transit", 0.0)
            self._rise("transit", c.v_movel_fast)
            self._line("transit", (x, y, safe), yaw_rad, c.v_movel_fast)
            self._fb(feedback, "above_target", 0.2)
            self._line("above_target", (x, y, z + c.approach_m), yaw_rad, c.v_movel_fast)
            info = self.g.state()
            info.state = classify_grip(info, exp, c.width_tol_mm, c.empty_below_mm)
            if info.verified and info.state in (EMPTY, ABNORMAL):
                return MotionResult(DROPPEDUNKNOWN, info, "above_target")
            self._fb(feedback, "descend", 0.4)
            rel = z + release_above_m
            self._line("descend", (x, y, z + c.slow_zone_m + release_above_m), yaw_rad, c.v_movel_fast)
            self._line("descend", (x, y, rel), yaw_rad, c.v_movel_slow)
            self._fb(feedback, "release", 0.6)
            self._grip_cmd("release", self.g.open)
            self._fb(feedback, "retreat", 0.8)
            self._line("retreat", (x, y, z + c.approach_m), yaw_rad, c.v_movel_slow)
            self._line("retreat", (x, y, safe), yaw_rad, c.v_movel_fast)
            self._fb(feedback, "retreat", 1.0)
            return MotionResult(OK, info, "retreat")
        except _Abort as a:
            return MotionResult(a.code, info, a.stage)