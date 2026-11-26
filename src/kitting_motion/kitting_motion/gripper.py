"""gripper.py - PGEA 그리퍼 열기/닫기. RobotIO 를 통해서만 서버를 부른다.

한계: 이 상태(GripState)는 '마지막으로 성공시킨 명령'이다.
실제 손가락 위치나 물체를 잡았는지는 측정하지 않는다.

완료 확인 방식 (GripperConfig.wait_done)
- False(기본): 예전처럼 settle_s 만큼 고정 시간 기다린다. 서버 응답 형식에 의존하지 않는다.
- True: 명령 후 min_wait_s 를 기다리고 GetGripperMotionDone(0) 이 '0,<fault>,<status>' 에서
  fault==0, status==1 이 될 때까지 기다린다. done_timeout_s 안에 안 되면 GripperError.
  설계서(D09 6)는 3 초를 한도로 둔다. 켜기 전에 실기에서 한 번 조회해 응답 형식을 확인할 것:
      ros2 service call /fairino_remote_command_service fairino_msgs/srv/RemoteCmdInterface "{cmd_str: 'GetGripperMotionDone(0)'}"
"""
import time
from dataclasses import dataclass
from enum import Enum

from .robot_io import (CommandError, RobotIO, build_act_gripper,
                       build_get_gripper_done, build_move_gripper, parse_gripper_done)


class GripperError(CommandError):
    """그리퍼 완료 대기 실패(시간 초과 또는 fault). 이때 GripState 는 UNKNOWN 으로 남는다."""


class GripState(Enum):
    UNKNOWN = "unknown"
    OPEN = "open"
    GRASP = "grasp"
    CLOSED = "closed"
    PARTIAL = "partial"


@dataclass(frozen=True)
class GripperConfig:
    index: int = 1
    open_pct: int = 100    # 실측 간격 41.48 mm
    grasp_pct: int = 60    # 실측 간격 약 25 mm
    closed_pct: int = 0    # 0 mm
    settle_s: float = 1.5  # wait_done=False 일 때 명령 후 기다리는 시간 (실기에서 조정)
    wait_done: bool = False
    min_wait_s: float = 0.3      # wait_done=True: 이전 동작의 완료 플래그가 남아 있을 수 있어 먼저 기다린다
    done_timeout_s: float = 3.0
    done_poll_s: float = 0.1


class Gripper:
    def __init__(self, io: RobotIO, cfg: GripperConfig = GripperConfig(),
                 sleep=time.sleep, clock=time.monotonic):
        for v in (cfg.open_pct, cfg.grasp_pct, cfg.closed_pct):
            if not 0 <= v <= 100:
                raise ValueError(f"퍼센트는 0~100 이어야 합니다: {v}")
        self._io = io
        self._cfg = cfg
        self._sleep = sleep
        self._clock = clock
        self._state = GripState.UNKNOWN
        self._last_pct = None

    @property
    def state(self) -> GripState:
        return self._state

    @property
    def last_percent(self):
        return self._last_pct

    def activate(self) -> None:
        self._state = GripState.UNKNOWN
        self._io.call_ok(build_act_gripper(self._cfg.index, 1))

    def _wait_done(self) -> None:
        cfg = self._cfg
        self._sleep(cfg.min_wait_s)
        t0 = self._clock()
        while True:
            fault, status = parse_gripper_done(self._io.call(build_get_gripper_done()).raw)
            if fault != 0:
                raise GripperError(f"그리퍼 fault 코드 {fault}")
            if status == 1:
                return
            if self._clock() - t0 > cfg.done_timeout_s:
                raise GripperError(f"그리퍼 동작 완료 대기 시간 초과 ({cfg.done_timeout_s}s)")
            self._sleep(cfg.done_poll_s)

    def _move(self, pct: int, state: GripState) -> None:
        self._state = GripState.UNKNOWN
        self._io.call_ok(build_move_gripper(self._cfg.index, pct))
        if self._cfg.wait_done:
            self._wait_done()
        else:
            self._sleep(self._cfg.settle_s)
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
