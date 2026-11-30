"""cell.yaml의 교시 자세를 안전 검사 후 실행하는 모션 계층이다.

이 파일에는 로봇 좌표를 직접 적지 않는다. 이름 붙은 관절 자세와 관절
한계는 ``kitting_bringup/config/cell.yaml``을 읽은 ``node.py``가 전달한다.

``node.py``의 GoPose 액션이 ``move_named()``을, Pick·Place 액션이 ``move_linear()``를
호출한다 (경로 계산은 ``pick_place.py``). 필수 설정이 비어 있으면 dry-run 여부와 관계없이
이동을 거부한다.
"""

import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .pose_conv import PoseMM
from .robot_io import (CommandError, PointBank, build, build_movej_point,
                       build_movel_point, build_stop)


class SafetyError(CommandError):
    """설정 또는 안전 검사 실패로 이동을 시작할 수 없는 경우다."""


class MotionInterrupted(CommandError):
    """취소·E-Stop·로봇 오류 때문에 진행 중인 이동을 중단한 경우다."""


@dataclass(frozen=True)
class TaughtPoint:
    """cell.yaml ``poses_deg``에 기록된 이름 붙은 관절 자세다."""

    name: str
    joints_deg: Tuple[float, float, float, float, float, float]


@dataclass(frozen=True)
class MotionLimits:
    """cell.yaml에서 읽은 관절 이동 안전 한계다."""

    max_speed_pct: float
    arrive_tol_deg: float
    joint_min: Tuple[float, ...]
    joint_max: Tuple[float, ...]
    arrive_tol_mm: float = 1.0       # 직선 이동 도착 기준: 위치 (D09 3.4)
    arrive_tol_rot_deg: float = 1.0  # 직선 이동 도착 기준: 자세


class Motion:
    """Command Server에 이동 명령을 보내는 유일한 모션 계층이다."""

    def __init__(
        self,
        io,
        *,
        points: Mapping[str, TaughtPoint],
        limits: Optional[MotionLimits],
        blocked_reasons: Sequence[str] = (),
        default_speed_pct: float,
        bank: Optional[PointBank] = None,
        tool: int = 0,
        user: int = 0,
        speed_scale_pct: Optional[float] = None,
        dry_run: bool = True,
        sleep=time.sleep,
        log=print,
    ):
        self._io = io
        self._bank = bank or PointBank(io)
        self._points: Dict[str, TaughtPoint] = dict(points)
        self.limits = limits
        self.blocked_reasons = tuple(str(reason) for reason in blocked_reasons)
        self.default_speed_pct = float(default_speed_pct)
        self._tool = tool
        self._user = user
        self._speed_scale_pct = speed_scale_pct
        self._speed_scale_sent = False
        self.dry_run = dry_run
        self._sleep = sleep
        self._log = log

    @property
    def ready(self) -> bool:
        """실제 이동에 필요한 공통 설정이 모두 준비됐는지 알려준다."""
        return self.limits is not None and not self.blocked_reasons

    @property
    def configured_pose_names(self) -> Tuple[str, ...]:
        """cell.yaml에서 null이 아닌 교시 자세 이름을 반환한다."""
        return tuple(sorted(self._points))

    def require_ready(self) -> None:
        """필수 설정이 비어 있으면 이동 전에 명확한 오류를 낸다."""
        reasons = list(self.blocked_reasons)
        if self.limits is None and "robot.joint_limits_deg" not in reasons:
            reasons.append("robot.joint_limits_deg")
        if reasons:
            raise SafetyError("이동 설정 미완료: " + ", ".join(reasons))

    def point(self, name: str) -> TaughtPoint:
        """교시 자세를 찾고 null 또는 없는 이름은 요청 단계에서 거부한다."""
        self.require_ready()
        try:
            return self._points[name]
        except KeyError as exc:
            raise SafetyError(
                f"cell.yaml poses_deg.{name}이 없거나 null입니다"
            ) from exc

    def check_target(
        self,
        point: TaughtPoint,
        current_deg: Sequence[float],
        speed_pct: float,
    ) -> float:
        """목표와 현재 관절값을 검사하고 가장 큰 이동각을 반환한다."""
        self.require_ready()
        if len(current_deg) != 6:
            raise SafetyError("현재 관절값은 6개여야 합니다")

        limits = self.limits
        assert limits is not None
        if not (0.0 < speed_pct <= limits.max_speed_pct):
            raise SafetyError(
                f"속도 {speed_pct}%는 허용 범위 (0, {limits.max_speed_pct}] 밖입니다"
            )

        for index in range(6):
            lo = limits.joint_min[index]
            hi = limits.joint_max[index]
            current = float(current_deg[index])
            target = point.joints_deg[index]
            if not lo <= current <= hi:
                raise SafetyError(
                    f"현재 J{index + 1}={current:.2f}°가 허용 범위 밖입니다 "
                    f"({lo:.1f}~{hi:.1f})"
                )
            if not lo <= target <= hi:
                raise SafetyError(
                    f"{point.name}의 J{index + 1}={target:.2f}°가 허용 범위 밖입니다 "
                    f"({lo:.1f}~{hi:.1f})"
                )

        return max(
            abs(target - float(current))
            for target, current in zip(point.joints_deg, current_deg)
        )

    def move_named(
        self,
        name: str,
        speed_pct: Optional[float] = None,
        timeout_s: float = 60.0,
        stop_requested: Optional[Callable[[], bool]] = None,
    ) -> List[float]:
        """cell.yaml의 이름 붙은 자세로 이동한다."""
        point = self.point(name)
        speed = self.default_speed_pct if speed_pct is None else float(speed_pct)
        current = self._io.get_joints_deg()
        step = self.check_target(point, current, speed)
        self._log(
            f"[계획] {point.name}: 최대 관절 이동 {step:.2f}°, 속도 {speed}%"
        )
        if self.dry_run:
            self._log("[dry-run] 이동 명령을 보내지 않았습니다")
            return list(current)

        self._ensure_speed_scale()
        reference = self._bank.store_joint(point.name, point.joints_deg)
        self._io.call_ok(build_movej_point(reference, speed, self._tool, self._user))
        try:
            self._wait_motion_done(timeout_s, stop_requested)
        except BaseException:
            self.stop()
            raise

        final = self._io.get_joints_deg()
        error = max(
            abs(target - actual)
            for target, actual in zip(point.joints_deg, final)
        )
        limits = self.limits
        assert limits is not None
        if error > limits.arrive_tol_deg:
            self.stop()
            raise SafetyError(
                f"{point.name} 도착 오차 {error:.2f}°가 허용값 "
                f"{limits.arrive_tol_deg}°를 넘습니다"
            )
        self._log(f"[완료] {point.name} 도착, 오차 {error:.3f}°")
        return final

    # ---------------- 직선 이동 (Pick·Place) ----------------
    def current_tcp(self) -> PoseMM:
        """지금 TCP 자세 (mm, 도). dry-run 에서도 실제 값을 읽는다."""
        return self._io.get_tcp_pose()

    def _ensure_speed_scale(self) -> None:
        """첫 실제 이동 전에 전체 속도 비율(cell.yaml robot.speed_scale_percent)을 한 번 보낸다 (D09 3.2)."""
        if self._speed_scale_sent or self._speed_scale_pct is None:
            return
        self._io.call_ok(build("SetSpeed", int(round(self._speed_scale_pct))))
        self._speed_scale_sent = True

    def move_linear(
        self,
        name: str,
        target: PoseMM,
        speed_pct: float,
        timeout_s: float = 30.0,
        stop_requested: Optional[Callable[[], bool]] = None,
    ) -> PoseMM:
        """TCP 를 target 까지 직선(MoveL)으로 옮기고 도착을 확인한다."""
        self.require_ready()
        if not (0.0 < float(speed_pct) <= 100.0):
            raise SafetyError(f"MoveL 속도 {speed_pct}% 가 (0, 100] 밖입니다")
        values = target.as_tuple()
        self._log(
            f"[계획] {name}: MoveL → x={values[0]:.1f} y={values[1]:.1f} z={values[2]:.1f} mm, "
            f"rx={values[3]:.1f} ry={values[4]:.1f} rz={values[5]:.1f}°, 속도 {speed_pct}%"
        )
        if self.dry_run:
            self._log("[dry-run] 이동 명령을 보내지 않았습니다")
            return target

        self._ensure_speed_scale()
        reference = self._bank.store_cart(name, target)
        self._io.call_ok(build_movel_point(reference, speed_pct))
        try:
            self._wait_motion_done(timeout_s, stop_requested)
        except BaseException:
            self.stop()
            raise

        final = self._io.get_tcp_pose()
        pos_error = max(abs(a - b) for a, b in zip(values[:3], final.as_tuple()[:3]))
        rot_error = max(
            abs((a - b + 180.0) % 360.0 - 180.0)
            for a, b in zip(values[3:], final.as_tuple()[3:])
        )
        limits = self.limits
        assert limits is not None
        if pos_error > limits.arrive_tol_mm or rot_error > limits.arrive_tol_rot_deg:
            self.stop()
            raise SafetyError(
                f"{name} 도착 오차 위치 {pos_error:.2f} mm / 자세 {rot_error:.2f}° 가 "
                f"허용값 {limits.arrive_tol_mm} mm / {limits.arrive_tol_rot_deg}° 를 넘습니다"
            )
        self._log(f"[완료] {name} 도착, 위치 오차 {pos_error:.2f} mm")
        return final

    def _wait_motion_done(
        self,
        timeout_s: float,
        stop_requested: Optional[Callable[[], bool]],
    ) -> None:
        """완료 신호를 기다리며 취소·E-Stop 요청을 매 주기 확인한다."""
        started = time.monotonic()
        self._sleep(0.3)
        completed = 0
        while True:
            if stop_requested is not None and stop_requested():
                raise MotionInterrupted("이동 중 정지 요청을 받았습니다")
            completed = completed + 1 if self._io.motion_done() else 0
            if completed >= 2:
                return
            if time.monotonic() - started > timeout_s:
                raise CommandError(f"이동 완료 대기 시간 초과 ({timeout_s}s)")
            self._sleep(0.1)

    def stop(self) -> None:
        """진행 중인 로봇 동작을 정지한다."""
        if self.dry_run:
            self._log("[dry-run] 정지 명령을 보내지 않았습니다")
            return
        try:
            self._io.call(build_stop())
        except Exception as exc:
            self._log(f"[경고] 정지 명령 전송 실패: {exc}")
