"""PGEA 그리퍼의 조회와 열기·닫기를 담당한다.

명령은 반드시 :class:`RobotIO`를 통하며, 완료 여부는 FAIRINO 상태 토픽의
``grip_motion_done`` 값을 ``motion_done`` 콜백으로 받아 확인한다. ``dry_run``이면
조회는 허용하지만 ActGripper·MoveGripper 명령은 보내지 않는다.
"""
import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional, Tuple

from .robot_io import (CommandError, RobotIO, build_act_gripper,
                       build_get_gripper_position, build_move_gripper,
                       parse_gripper_position)


class GripperError(CommandError):
    """그리퍼 완료 대기 실패(시간 초과 또는 fault). 이때 GripState 는 UNKNOWN 으로 남는다."""


class GripState(Enum):
    UNKNOWN = "unknown"
    OPEN = "open"
    GRASP = "grasp"
    CLOSED = "closed"
    PARTIAL = "partial"


# kitting_interfaces/msg/GripState.msg와 같은 값이다. ROS 메시지를 직접
# import하지 않아도 순수 계산을 시험할 수 있도록 이 모듈 안에 둔다.
HOLDING = 0
EMPTY = 1
ABNORMAL = 2
UNKNOWN = 3


@dataclass(frozen=True)
class GripReading:
    """Command Server에서 읽어 프로젝트 서비스로 내보낼 그리퍼 상태."""

    width_mm: float
    state: int
    verified: bool


@dataclass(frozen=True)
class GripperConfig:
    index: int = 1
    open_pct: int = 100    # 실측 간격 41.48 mm
    grasp_pct: int = 60    # 실측 간격 약 25 mm
    closed_pct: int = 0    # 0 mm
    done_timeout_s: float = 3.0
    done_poll_s: float = 0.1
    done_grace_s: float = 0.5
    percent_to_mm: Tuple[Tuple[float, float], ...] = (
        (0.0, 0.0),
        (100.0, 40.0),
    )
    expected_width_mm: float = 25.0
    width_tolerance_mm: float = 3.0
    empty_below_mm: float = 5.0
    verified: bool = False


class Gripper:
    def __init__(self, io: RobotIO, cfg: GripperConfig = GripperConfig(),
                 *, motion_done: Optional[Callable[[], Optional[bool]]] = None,
                 dry_run: bool = True, sleep=time.sleep, clock=time.monotonic,
                 log=print):
        for v in (cfg.open_pct, cfg.grasp_pct, cfg.closed_pct):
            if not 0 <= v <= 100:
                raise ValueError(f"퍼센트는 0~100 이어야 합니다: {v}")
        self._validate_measurement_config(cfg)
        self._io = io
        self._cfg = cfg
        self._sleep = sleep
        self._clock = clock
        self._motion_done = motion_done
        self.dry_run = bool(dry_run)
        self._log = log
        self._state = GripState.UNKNOWN
        self._last_pct = None

    @staticmethod
    def _validate_measurement_config(cfg: GripperConfig) -> None:
        table = cfg.percent_to_mm
        if len(table) < 2:
            raise ValueError("percent_to_mm에는 두 점 이상이 필요합니다")
        previous = None
        for percent, width_mm in table:
            if not 0.0 <= float(percent) <= 100.0:
                raise ValueError(f"대응표 위치 %가 범위를 벗어남: {percent}")
            if float(width_mm) < 0.0:
                raise ValueError(f"대응표 간격은 0 이상이어야 함: {width_mm}")
            if previous is not None and float(percent) <= previous:
                raise ValueError("percent_to_mm 위치 %는 오름차순이어야 합니다")
            previous = float(percent)
        if cfg.expected_width_mm < 0.0:
            raise ValueError("expected_width_mm는 0 이상이어야 합니다")
        if cfg.width_tolerance_mm < 0.0:
            raise ValueError("width_tolerance_mm는 0 이상이어야 합니다")
        if cfg.empty_below_mm < 0.0:
            raise ValueError("empty_below_mm는 0 이상이어야 합니다")
        if cfg.done_timeout_s <= 0.0:
            raise ValueError("done_timeout_s는 0보다 커야 합니다")
        if cfg.done_poll_s <= 0.0:
            raise ValueError("done_poll_s는 0보다 커야 합니다")
        if not 0.0 < cfg.done_grace_s <= cfg.done_timeout_s:
            raise ValueError("done_grace_s는 0보다 크고 done_timeout_s 이하여야 합니다")

    def _percent_to_width(self, percent: float) -> float:
        """설정 대응표를 선형 보간해 위치 %를 손가락 간격 mm로 바꾼다."""
        table = self._cfg.percent_to_mm
        if percent <= table[0][0]:
            return float(table[0][1])
        if percent >= table[-1][0]:
            return float(table[-1][1])
        for (p0, w0), (p1, w1) in zip(table, table[1:]):
            if p0 <= percent <= p1:
                ratio = (percent - p0) / (p1 - p0)
                return float(w0 + ratio * (w1 - w0))
        raise RuntimeError("그리퍼 대응표 보간 구간을 찾지 못함")

    def read_state(self) -> GripReading:
        """로봇을 움직이지 않고 현재 그리퍼 위치와 파지 상태를 읽는다."""
        result = self._io.call(build_get_gripper_position(), log=False)
        fault, percent = parse_gripper_position(result.raw)
        if fault != 0:
            raise GripperError(f"그리퍼 위치 조회 fault 코드 {fault}")

        width_mm = self._percent_to_width(percent)
        if not self._cfg.verified:
            state = UNKNOWN
        elif width_mm <= self._cfg.empty_below_mm:
            state = EMPTY
        elif abs(width_mm - self._cfg.expected_width_mm) <= self._cfg.width_tolerance_mm:
            state = HOLDING
        else:
            state = ABNORMAL

        return GripReading(
            width_mm=width_mm,
            state=state,
            verified=self._cfg.verified,
        )

    @property
    def state(self) -> GripState:
        return self._state

    @property
    def last_percent(self):
        return self._last_pct

    def activate(self) -> None:
        self._state = GripState.UNKNOWN
        if self.dry_run:
            self._log("[dry-run] ActGripper 명령을 보내지 않았습니다")
            return
        self._io.call_ok(build_act_gripper(self._cfg.index, 1))

    def _wait_done(self) -> None:
        """grip_motion_done의 0→1 또는 계속 1인 상태를 기다린다."""
        cfg = self._cfg
        if self._motion_done is None:
            raise GripperError("grip_motion_done 상태 공급자가 없습니다")
        t0 = self._clock()
        saw_moving = False
        done_since = None
        while True:
            done = self._motion_done()
            now = self._clock()
            if done is False:
                saw_moving = True
                done_since = None
            elif done is True:
                if saw_moving:
                    return
                if done_since is None:
                    done_since = now
                elif now - done_since >= cfg.done_grace_s:
                    # 이미 같은 위치라 완료 신호가 1에서 내려가지 않는 경우다.
                    return
            if now - t0 > cfg.done_timeout_s:
                raise GripperError(f"그리퍼 동작 완료 대기 시간 초과 ({cfg.done_timeout_s}s)")
            self._sleep(cfg.done_poll_s)

    def _move(self, pct: int, state: GripState) -> None:
        self._state = GripState.UNKNOWN
        if self.dry_run:
            self._log(
                f"[dry-run] MoveGripper({self._cfg.index}, {pct}) "
                "명령을 보내지 않았습니다"
            )
            return
        self._io.call_ok(build_move_gripper(self._cfg.index, pct))
        self._wait_done()
        self._last_pct = pct
        self._state = state

    def open(self) -> None:
        self._move(self._cfg.open_pct, GripState.OPEN)

    def grasp(self) -> None:
        self._move(self._cfg.grasp_pct, GripState.GRASP)

    def close(self) -> None:
        self._move(self._cfg.closed_pct, GripState.CLOSED)

    def move_percent(self, pct: int) -> None:
        if not 0 <= pct <= 100:
            raise ValueError(f"퍼센트는 0~100 이어야 합니다: {pct}")
        self._move(int(pct), GripState.PARTIAL)
