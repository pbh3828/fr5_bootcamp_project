"""
==============================================================================
state_bridge.py
/nonrt_state_data 한 건을 읽기 쉬운 객체로 바꾸고, 거기서 /joint_states 와
/robot/status 의 값, 그리고 액션 중 오류의 결과 코드를 만든다.

이 파일은 rclpy 와 fairino_msgs 를 import 하지 않는다. 메시지는 '필드 이름으로 값을
꺼낼 수 있는 객체'로만 다루므로, 시험에서는 가짜 객체를 넣는다 (RT-6).

[연결] (실제 구독과 발행은 node.py 가 한다)
  구독 /nonrt_state_data   fairino_msgs/msg/RobotNonrtState, 약 100 Hz (Command Server)
  발행 /joint_states       sensor_msgs/JointState, 상태를 받을 때마다 (RViz, move_group)
  발행 /robot/status       kitting_interfaces/RobotStatus, 10 Hz (C, D)
[순서] 1) read_state()     : 메시지 → RobotState (컨트롤러 단위 그대로)
       2) joints_rad()     : 관절값 도 → rad (/joint_states)
       3) make_status()    : RobotStatus 의 필드 값 (D09 8.1)
       4) classify_abort() : 액션 중 오류 판별 표를 위에서부터 확인 (D09 8.3)
[근거] D09 8절 (8.1 /robot/status, 8.2 /joint_states, 8.3 오류 판별), D07 5.3,
       결과 코드 202·206·207·209·210, 사례 S1·S2·S4·P7·I2, 시험 RT-6
[설계서와의 차이]
    1) 오류 판별(8.3)을 이 파일에 둔다. D09 2.2 표는 어느 모듈인지 적지 않았다.
    2) 메시지에 없는 필드는 0으로 읽고 이름을 모아 둔다 (missing). 필드 이름을
       실물에서 확인하기 전이라, 이름이 달라도 노드가 죽지 않게 하려는 것이다.
[미정] TODO(B): [실물 확인] 아래 FIELD_* 이름이 실물 RobotNonrtState 와 같은지 (RT-12)
       TODO(B): [실물 확인] 보호 정지 때의 main·sub 오류 코드와 abnormal_stop 값
                (D09 11절 7번). 확인하면 cell.yaml robot.protective_stop_codes 에 적는다.
==============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from kitting_motion.codes import ResultCode
from kitting_motion.pose_conv import joints_from_cmd

# ---------------- RobotNonrtState 필드 이름 (D09 2.1, 3.4, 4.2, 6.1, 8.1, 8.3) ----------------
#: 관절 현재값 (도) 6개
FIELD_JOINTS = (
    "j1_cur_pos",
    "j2_cur_pos",
    "j3_cur_pos",
    "j4_cur_pos",
    "j5_cur_pos",
    "j6_cur_pos",
)
#: TCP 현재 자세 x, y, z (mm), rx, ry, rz (도). D09 4.2는 'cart_x~c_cur_pos'로 적었다
FIELD_TCP = (
    "cart_x_cur_pos",
    "cart_y_cur_pos",
    "cart_z_cur_pos",
    "cart_a_cur_pos",
    "cart_b_cur_pos",
    "cart_c_cur_pos",
)
#: 지금 선택된 tool, user 번호
FIELD_TOOL_NUM = "tool_num"
FIELD_WORK_NUM = "work_num"
#: 로봇 동작 완료 (1 = 끝남), 그리퍼 동작 완료 (1 = 끝남)
FIELD_MOTION_DONE = "robot_motion_done"
FIELD_GRIP_DONE = "grip_motion_done"
#: 물리 비상정지 (1 = 눌림)
FIELD_EMG = "emg"
#: 오류 코드. 둘 중 하나라도 0이 아니면 fault
FIELD_MAIN_ERROR = "main_error_code"
FIELD_SUB_ERROR = "sub_error_code"
#: 비정상 정지. 충돌 감지 보호 정지 판별에 쓴다 (미정)
FIELD_ABNORMAL_STOP = "abnormal_stop"
#: 그리퍼 오류 값 두 가지. 0이 아니면 그리퍼 오류 (D09 8.3)
FIELD_GRIPPER_FAULT_NUM = "gripperfaultnum"
FIELD_GRIPPER_ERROR = "grippererro"

#: RobotStatus 의 main_error, sub_error 는 uint16 이다 (D07 5.3)
_UINT16_MAX = 65535


# ---------------- 상태 객체 ----------------
@dataclass(frozen=True)
class RobotState:
    """/nonrt_state_data 한 건. 값은 컨트롤러 단위(mm, 도) 그대로다."""

    #: 받은 순서 번호. 같은 메시지를 두 번 세지 않으려고 둔다 (도착 판정의 '연속 3번')
    seq: int
    #: 관절값 (도) 6개
    joints_deg: tuple[float, ...]
    #: TCP 자세 [x, y, z, rx, ry, rz] (mm, 도)
    tcp_cmd: tuple[float, ...]
    tool_num: int
    work_num: int
    #: 로봇 동작이 끝났나
    motion_done: bool
    #: 그리퍼 동작이 끝났나
    grip_done: bool
    #: 물리 비상정지
    emg: bool
    main_error: int
    sub_error: int
    #: 비정상 정지 값 (0 = 없음)
    abnormal_stop: int
    #: 그리퍼 오류 값 (gripperfaultnum)
    gripper_fault: int
    #: 그리퍼 오류 값 (grippererro)
    gripper_error: int

    @property  # @property: 괄호 없이 값처럼 읽는 함수
    def fault(self) -> bool:
        """로봇 오류가 있는가 (D09 8.1: main 이나 sub 오류 코드가 0이 아님)."""
        return self.main_error != 0 or self.sub_error != 0

    @property
    def gripper_fault_any(self) -> bool:
        """그리퍼 오류가 있는가 (D09 8.3)."""
        return self.gripper_fault != 0 or self.gripper_error != 0

    def joints_rad(self) -> tuple[float, ...]:
        """관절값을 rad 로 돌려준다. /joint_states 의 position 이다 (D09 8.2)."""
        return joints_from_cmd(self.joints_deg)


def _read(msg: Any, name: str, missing: list[str]) -> float:
    """메시지에서 숫자 필드 하나를 읽는다. 없거나 숫자가 아니면 0으로 읽고 이름을 모은다."""
    value = getattr(msg, name, None)
    if value is None:
        missing.append(name)
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        missing.append(name)
        return 0.0


def read_state(msg: Any, seq: int) -> tuple[RobotState, tuple[str, ...]]:
    """상태 메시지 한 건을 RobotState 로 바꾼다.

    [호출] node.py 의 /nonrt_state_data 콜백, 메시지를 받을 때마다 (약 100 Hz)
    [인자] msg: RobotNonrtState (또는 같은 필드를 가진 객체). seq: 받은 순서 번호
    [반환] (RobotState, 메시지에 없던 필드 이름들). 없는 필드는 0으로 읽는다
    """
    missing: list[str] = []
    state = RobotState(
        seq=seq,
        joints_deg=tuple(_read(msg, name, missing) for name in FIELD_JOINTS),
        tcp_cmd=tuple(_read(msg, name, missing) for name in FIELD_TCP),
        tool_num=int(_read(msg, FIELD_TOOL_NUM, missing)),
        work_num=int(_read(msg, FIELD_WORK_NUM, missing)),
        motion_done=_read(msg, FIELD_MOTION_DONE, missing) == 1,
        grip_done=_read(msg, FIELD_GRIP_DONE, missing) == 1,
        emg=_read(msg, FIELD_EMG, missing) == 1,
        main_error=int(_read(msg, FIELD_MAIN_ERROR, missing)),
        sub_error=int(_read(msg, FIELD_SUB_ERROR, missing)),
        abnormal_stop=int(_read(msg, FIELD_ABNORMAL_STOP, missing)),
        gripper_fault=int(_read(msg, FIELD_GRIPPER_FAULT_NUM, missing)),
        gripper_error=int(_read(msg, FIELD_GRIPPER_ERROR, missing)),
    )
    return state, tuple(missing)


# ---------------- /robot/status (D09 8.1) ----------------
@dataclass(frozen=True)
class StatusFields:
    """RobotStatus 에 넣을 값 (grip 과 header 는 node.py 가 채운다)."""

    connected: bool
    estop: bool
    soft_estop: bool
    fault: bool
    main_error: int
    sub_error: int
    motion_done: bool


def is_connected(age_s: float | None, timeout_s: float) -> bool:
    """마지막 상태를 받은 뒤 timeout_s 가 지나지 않았는가 (D09 8.1, 제안 0.5 s).

    [인자] age_s: 마지막 상태를 받은 뒤 지난 시간 (s). 한 번도 못 받았으면 None
    """
    return age_s is not None and age_s <= timeout_s


def make_status(
    state: RobotState | None, age_s: float | None, timeout_s: float, soft_estop: bool
) -> StatusFields:
    """마지막으로 받은 상태로 RobotStatus 의 값을 만든다 (D09 8.1).

    [호출] node.py 의 상태 발행 타이머, 0.1 s 마다 (10 Hz)
    [주의] connected 가 false 인 동안 나머지 값은 마지막 값을 그대로 둔다. 그래서
           C와 D는 connected 를 먼저 본다 (D09 8.1).
    """

    def clamp(value: int) -> int:
        """uint16 범위로 자른다 (음수나 큰 값이 와도 메시지에 넣을 수 있게)."""
        return max(0, min(_UINT16_MAX, int(value)))

    if state is None:
        return StatusFields(False, False, soft_estop, False, 0, 0, False)
    return StatusFields(
        connected=is_connected(age_s, timeout_s),
        estop=state.emg,
        soft_estop=soft_estop,
        fault=state.fault,
        main_error=clamp(state.main_error),
        sub_error=clamp(state.sub_error),
        motion_done=state.motion_done,
    )


# ---------------- 오류 판별 (D09 8.3, RT-6) ----------------
@dataclass(frozen=True)
class Abort:
    """액션을 끝내야 하는 이유."""

    #: 돌려줄 결과 코드 (ResultCode)
    code: int
    #: 컨트롤러가 이미 로봇을 세웠나. True 면 정지 명령을 보내지 않는다 (D09 8.4의 1번)
    controller_stopped: bool
    #: 로그에 남길 판별 근거 (D09 8.4의 2번)
    text: str


def is_protective_stop(state: RobotState, codes: Sequence[tuple[int, int]] | None) -> bool:
    """충돌 감지 보호 정지인가 (D09 8.3).

    [인자] codes: 보호 정지로 볼 (main, sub) 오류 코드 쌍. cell.yaml
                  robot.protective_stop_codes. 미정이면 None
    [규칙] abnormal_stop 이 0이 아니거나, 오류 코드 쌍이 codes 에 있으면 보호 정지다.
    [미정] 판별에 쓸 코드는 미정이다 (D09 11절 7번). abnormal_stop 이 다른 정지에서도
           켜지는지 확인하지 못했다. TODO(B): [실물 확인] 충돌 감지를 일부러 일으켜
           main·sub 오류 코드와 abnormal_stop 값을 기록하고 이 규칙을 고친다.
    """
    if state.abnormal_stop != 0:
        return True
    return bool(codes) and (state.main_error, state.sub_error) in codes


def classify_abort(
    state: RobotState | None,
    connected: bool,
    soft_estop: bool,
    cancel_requested: bool,
    protective_codes: Sequence[tuple[int, int]] | None = None,
) -> Abort | None:
    """액션 중 오류 판별 표를 위에서부터 확인하고 처음 맞는 행을 돌려준다 (D09 8.3).

    [호출] motions.py 의 실행기가 상태를 기다리는 동안 계속 (약 50 Hz)
    [반환] 끝내야 하면 Abort, 계속해도 되면 None
    [순서] 1) 비상정지 emg                → 207 ROBOT_FAULT (컨트롤러가 세움)
           2) 화면 E-STOP                 → 210 SOFT_ESTOP
           3) 충돌 감지 보호 정지          → 202 PROTECTIVE_STOP (컨트롤러가 세움)
           4) 그 밖의 로봇 오류            → 207 ROBOT_FAULT
           5) 상태 끊김 (connected false) → 206 NODE_TIMEOUT
           6) 그리퍼 오류 값              → 206 NODE_TIMEOUT
           7) 취소                        → 209 CANCELED
    [주의] 표의 나머지 행(도달 불가, 명령 거부, 도착하지 않음, 무응답)은 상태 값으로
           알 수 없어 motions.py 와 robot_io.py 가 그 자리에서 판별한다.
           끊긴 동안에는 마지막으로 받은 상태로 1)~4)를 본다.
    """
    if state is not None and state.emg:
        return Abort(ResultCode.ROBOT_FAULT, True, "비상정지 (emg = 1)")
    if soft_estop:
        return Abort(ResultCode.SOFT_ESTOP, False, "화면 E-STOP")
    if state is not None and is_protective_stop(state, protective_codes):
        text = (
            f"충돌 감지 보호 정지 (abnormal_stop = {state.abnormal_stop}, "
            f"main = {state.main_error}, sub = {state.sub_error})"
        )
        return Abort(ResultCode.PROTECTIVE_STOP, True, text)
    if state is not None and state.fault:
        text = f"로봇 오류 (main = {state.main_error}, sub = {state.sub_error})"
        return Abort(ResultCode.ROBOT_FAULT, False, text)
    if state is None or not connected:
        return Abort(ResultCode.NODE_TIMEOUT, False, "로봇 상태 끊김 (connected = false)")
    if state.gripper_fault_any:
        text = (
            f"그리퍼 오류 (gripperfaultnum = {state.gripper_fault}, "
            f"grippererro = {state.gripper_error})"
        )
        return Abort(ResultCode.NODE_TIMEOUT, False, text)
    if cancel_requested:
        return Abort(ResultCode.CANCELED, False, "C가 액션을 취소함")
    return None
