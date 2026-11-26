"""motions.py - 안전 검사를 거치는 팔 이동.

모든 이동은 move_joint_to() 를 지난다. 이동 전에 속도, 관절 범위, 작업 영역(xyz),
한 번에 움직이는 각도를 검사하고, 하나라도 어기면 SafetyError 로 멈춘다(자동 보정 없음).
기본값은 dry_run=True 라서 명령을 서버로 보내지 않고 계획만 출력한다.

교시점 좌표는 FR5_project_point.xlsx 에서 옮긴 값이다(웹앱에서 직접 교시).
"""
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from .pose_conv import PoseMM
from .robot_io import CommandError, PointBank, build_movej_point, build_stop


class SafetyError(CommandError):
    """안전 검사 실패. 팔은 움직이지 않았거나, 이미 정지 명령을 보낸 상태다."""


@dataclass(frozen=True)
class TaughtPoint:
    name: str
    joints_deg: Tuple[float, float, float, float, float, float]
    pose: PoseMM


def _tp(name, pose, joints):
    return TaughtPoint(name, tuple(joints), PoseMM(*pose))


TAUGHT_POINTS: Dict[str, TaughtPoint] = {p.name: p for p in [
    _tp("Origin", (-543.076, -126.709, 364.330, -178.149, 1.899, 85.865),
        (2.317, -81.401, 98.007, -108.660, -88.322, 6.512)),
    _tp("RightCenter", (-119.000, 567.438, 364.335, -178.148, 1.899, 85.866),
        (-88.615, -77.472, 94.496, -108.052, -88.291, 5.633)),
    _tp("LeftCenter", (86.916, -594.236, 364.328, -178.148, 1.898, 85.866),
        (88.263, -75.719, 91.033, -107.243, -88.182, 2.459)),
    _tp("RightApp", (-118.686, 565.268, 202.588, -176.103, 2.401, -7.280),
        (-88.599, -68.467, 108.419, -134.169, -88.220, 8.829)),
    _tp("Place1", (-118.685, 587.635, 169.783, -176.102, 2.401, 0.479),
        (-88.746, -63.065, 106.082, -136.951, -87.657, 0.937)),
    _tp("Place2", (-115.396, 510.575, 220.979, -176.103, 2.402, 0.479),
        (-88.928, -76.371, 116.096, -133.650, -87.644, 0.756)),
    _tp("Place3", (-172.080, 515.714, 161.984, -176.106, 2.405, 0.479),
        (-82.691, -67.998, 115.840, -141.996, -88.080, 6.982)),
    _tp("Place4", (-172.077, 587.492, 161.979, -176.105, 2.405, 0.478),
        (-83.568, -60.997, 104.202, -137.331, -88.017, 6.107)),
    _tp("Place5", (-237.083, 505.446, 172.463, -176.106, 2.405, 0.478),
        (-75.624, -67.589, 113.053, -139.823, -88.606, 14.033)),
    _tp("Place6", (-237.082, 585.473, 172.452, -176.106, 2.405, 0.479),
        (-77.469, -59.917, 100.380, -134.775, -88.466, 12.192)),
    _tp("Place7", (-280.105, 492.470, 172.469, -176.105, 2.405, 0.479),
        (-70.899, -66.713, 111.692, -139.439, -88.969, 18.744)),
    _tp("Place8", (-280.105, 546.810, 172.468, -176.105, 2.405, 0.479),
        (-72.599, -61.725, 103.484, -136.185, -88.838, 17.048)),
    _tp("Place9", (-280.103, 596.808, 172.463, -176.106, 2.405, 0.478),
        (-73.929, -56.971, 95.313, -132.741, -88.735, 15.724)),
]}


@dataclass(frozen=True)
class MotionLimits:
    max_speed_pct: float
    max_joint_step_deg: float
    arrive_tol_deg: float
    xyz_min: Tuple[float, float, float]
    xyz_max: Tuple[float, float, float]
    joint_min: Tuple[float, ...]
    joint_max: Tuple[float, ...]

    @classmethod
    def from_taught(cls, points=None, max_speed_pct: float = 10.0,
                    xyz_margin_mm: float = 30.0, joint_margin_deg: float = 10.0,
                    max_joint_step_deg: float = 30.0, arrive_tol_deg: float = 0.5):
        pts = list((points or TAUGHT_POINTS).values())
        xyz = [p.pose.as_tuple()[:3] for p in pts]
        jt = [p.joints_deg for p in pts]
        return cls(
            max_speed_pct=max_speed_pct,
            max_joint_step_deg=max_joint_step_deg,
            arrive_tol_deg=arrive_tol_deg,
            xyz_min=tuple(min(v[i] for v in xyz) - xyz_margin_mm for i in range(3)),
            xyz_max=tuple(max(v[i] for v in xyz) + xyz_margin_mm for i in range(3)),
            joint_min=tuple(min(v[i] for v in jt) - joint_margin_deg for i in range(6)),
            joint_max=tuple(max(v[i] for v in jt) + joint_margin_deg for i in range(6)),
        )


class Motion:
    def __init__(self, io, bank: Optional[PointBank] = None,
                 limits: Optional[MotionLimits] = None,
                 tool: int = 0, user: int = 0, dry_run: bool = True,
                 sleep=time.sleep, log=print):
        self._io = io
        self._bank = bank or PointBank(io)
        self.limits = limits or MotionLimits.from_taught()
        self._tool = tool
        self._user = user
        self.dry_run = dry_run
        self._sleep = sleep
        self._log = log

    def check_target(self, point: TaughtPoint, current_deg: Sequence[float],
                     speed_pct: float) -> float:
        """검사를 통과하면 가장 큰 관절 이동량(deg)을 돌려준다. 실패하면 SafetyError."""
        lim = self.limits
        if not (0.0 < speed_pct <= lim.max_speed_pct):
            raise SafetyError(f"속도 {speed_pct}% 는 허용 범위 (0, {lim.max_speed_pct}] 밖입니다")
        for i in range(6):
            if not lim.joint_min[i] <= current_deg[i] <= lim.joint_max[i]:
                raise SafetyError(
                    f"현재 J{i+1}={current_deg[i]:.2f}° 가 허용 범위 밖입니다 "
                    f"({lim.joint_min[i]:.1f}~{lim.joint_max[i]:.1f})")
            if not lim.joint_min[i] <= point.joints_deg[i] <= lim.joint_max[i]:
                raise SafetyError(
                    f"{point.name} 의 J{i+1}={point.joints_deg[i]:.2f}° 가 허용 범위 밖입니다 "
                    f"({lim.joint_min[i]:.1f}~{lim.joint_max[i]:.1f})")
        for axis, v, lo, hi in zip("XYZ", point.pose.as_tuple()[:3], lim.xyz_min, lim.xyz_max):
            if not lo <= v <= hi:
                raise SafetyError(
                    f"{point.name} 의 {axis}={v:.1f} mm 가 작업 영역 밖입니다 ({lo:.1f}~{hi:.1f})")
        step = max(abs(t - c) for t, c in zip(point.joints_deg, current_deg))
        if step > lim.max_joint_step_deg:
            raise SafetyError(
                f"한 번에 {step:.1f}° 움직이게 됩니다 (상한 {lim.max_joint_step_deg}°). 중간 점을 두세요")
        return step

    def move_joint_to(self, point: TaughtPoint, speed_pct: float,
                      timeout_s: float = 60.0) -> List[float]:
        current = self._io.get_joints_deg()
        step = self.check_target(point, current, speed_pct)
        self._log(f"[계획] {point.name}: 최대 관절 이동 {step:.2f}°, 속도 {speed_pct}%")
        if self.dry_run:
            self._log("[dry-run] 명령을 보내지 않았습니다")
            return list(current)

        ref = self._bank.store_joint(point.name, point.joints_deg)
        self._io.call_ok(build_movej_point(ref, speed_pct, self._tool, self._user))
        try:
            self._sleep(0.3)
            self._io.wait_motion_done(timeout_s=timeout_s)
        except BaseException:
            self.stop()
            raise
        final = self._io.get_joints_deg()
        err = max(abs(t - f) for t, f in zip(point.joints_deg, final))
        if err > self.limits.arrive_tol_deg:
            self.stop()
            raise SafetyError(
                f"{point.name} 도착 오차 {err:.2f}° 가 허용값 {self.limits.arrive_tol_deg}° 를 넘습니다")
        self._log(f"[완료] {point.name} 도착, 오차 {err:.3f}°")
        return final

    def stop(self) -> None:
        try:
            self._io.call(build_stop())
        except Exception as e:
            self._log(f"[경고] 정지 명령 전송 실패: {e}")
