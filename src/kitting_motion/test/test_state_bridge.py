"""
==============================================================================
test_state_bridge.py
상태 메시지 해석, /robot/status 값, 오류 판별(RT-6)의 단위 시험이다. ROS 없이 돌아간다.

[사용] cd src/kitting_motion && python3 -m pytest test/test_state_bridge.py -q
[근거] D09 10.1 RT-6 / D09 8.1, 8.2, 8.3
==============================================================================
"""

import math

# SimpleNamespace: 이름으로 값을 꺼낼 수 있는 빈 객체. 가짜 상태 메시지로 쓴다.
from types import SimpleNamespace

import pytest

from kitting_motion import state_bridge as sb
from kitting_motion.codes import ResultCode as RC


def fake_msg(**overrides):
    """RobotNonrtState 를 흉내 낸 객체. 정상 상태에서 일부 필드만 바꿔 만든다."""
    # **overrides: 이름 붙은 인자를 몇 개든 받아 dict 로 묶는 문법
    fields = {name: float(i * 10) for i, name in enumerate(sb.FIELD_JOINTS)}
    fields.update(dict(zip(sb.FIELD_TCP, [300.0, 0.0, 400.0, 180.0, 0.0, 0.0], strict=True)))
    fields.update(
        {
            sb.FIELD_TOOL_NUM: 1,
            sb.FIELD_WORK_NUM: 0,
            sb.FIELD_MOTION_DONE: 1,
            sb.FIELD_GRIP_DONE: 1,
            sb.FIELD_EMG: 0,
            sb.FIELD_MAIN_ERROR: 0,
            sb.FIELD_SUB_ERROR: 0,
            sb.FIELD_ABNORMAL_STOP: 0,
            sb.FIELD_GRIPPER_FAULT_NUM: 0,
            sb.FIELD_GRIPPER_ERROR: 0,
        }
    )
    fields.update(overrides)
    return SimpleNamespace(**fields)


def state(**overrides):
    """가짜 메시지에서 만든 RobotState."""
    return sb.read_state(fake_msg(**overrides), seq=1)[0]


# ---------------- 메시지 해석과 /joint_states (D09 8.2) ----------------
def test_read_state_and_joint_states():
    """D09 8.2: 관절값은 도에서 rad 로 바뀌고, TCP 자세와 번호는 그대로 읽는다."""
    st, missing = sb.read_state(fake_msg(), seq=7)
    assert missing == () and st.seq == 7
    assert st.joints_deg == (0.0, 10.0, 20.0, 30.0, 40.0, 50.0)
    assert st.joints_rad() == pytest.approx(tuple(math.radians(v) for v in st.joints_deg))
    assert st.tcp_cmd == (300.0, 0.0, 400.0, 180.0, 0.0, 0.0)
    assert (st.tool_num, st.work_num, st.motion_done, st.grip_done) == (1, 0, True, True)
    assert not st.fault and not st.gripper_fault_any


def test_read_state_missing_fields_become_zero():
    """메시지에 없는 필드는 0으로 읽고 이름을 알려 준다 (필드 이름은 실물 확인 전)."""
    st, missing = sb.read_state(SimpleNamespace(j1_cur_pos=12.0), seq=1)
    assert st.joints_deg[0] == 12.0 and st.joints_deg[1] == 0.0
    assert sb.FIELD_EMG in missing and "j1_cur_pos" not in missing
    assert not st.emg and not st.motion_done


# ---------------- /robot/status (D09 8.1) ----------------
def test_status_fields():
    """D09 8.1: connected, estop, fault, 오류 코드, motion_done 을 상태에서 만든다."""
    ok = sb.make_status(state(), age_s=0.1, timeout_s=0.5, soft_estop=False)
    assert (ok.connected, ok.estop, ok.soft_estop, ok.fault, ok.motion_done) == (
        True,
        False,
        False,
        False,
        True,
    )
    bad = sb.make_status(
        state(emg=1, main_error_code=12, sub_error_code=3, robot_motion_done=0), 0.1, 0.5, True
    )
    assert (bad.estop, bad.soft_estop, bad.fault) == (True, True, True)
    assert (bad.main_error, bad.sub_error, bad.motion_done) == (12, 3, False)
    assert sb.make_status(state(main_error_code=0, sub_error_code=9), 0.1, 0.5, False).fault


def test_status_connection_timeout():
    """D09 8.1: 0.5 s 넘게 상태가 없으면 connected = false, 나머지는 마지막 값 그대로."""
    assert sb.make_status(state(), 0.5, 0.5, False).connected  # 경계는 연결로 본다
    stale = sb.make_status(state(main_error_code=4), 0.51, 0.5, False)
    assert not stale.connected and stale.fault and stale.main_error == 4
    never = sb.make_status(None, None, 0.5, True)
    assert not never.connected and never.soft_estop
    huge = sb.make_status(state(main_error_code=70000, sub_error_code=-1), 0.0, 0.5, False)
    assert (huge.main_error, huge.sub_error) == (65535, 0)  # uint16 범위로 자른다


# ---------------- RT-6 오류 판별 (D09 8.3) ----------------
def classify(st, connected=True, soft=False, cancel=False, codes=None):
    """classify_abort 를 짧게 부른다."""
    return sb.classify_abort(st, connected, soft, cancel, codes)


def test_rt6_normal_state_continues():
    """RT-6: 정상 상태면 계속한다 (None)."""
    assert classify(state()) is None


def test_rt6_each_row_gives_its_code():
    """RT-6: 표의 각 행을 상태로 만들면 해당 결과 코드가 나온다."""
    emg = classify(state(emg=1))
    assert (emg.code, emg.controller_stopped) == (RC.ROBOT_FAULT, True)  # 비상정지 207
    soft = classify(state(), soft=True)
    assert (soft.code, soft.controller_stopped) == (RC.SOFT_ESTOP, False)  # 화면 E-STOP 210
    protective = classify(state(abnormal_stop=1))
    assert (protective.code, protective.controller_stopped) == (RC.PROTECTIVE_STOP, True)  # 202
    by_code = classify(state(main_error_code=5, sub_error_code=7), codes=((5, 7),))
    assert by_code.code == RC.PROTECTIVE_STOP  # 설정한 오류 코드 쌍
    fault = classify(state(main_error_code=5, sub_error_code=8), codes=((5, 7),))
    assert (fault.code, fault.controller_stopped) == (RC.ROBOT_FAULT, False)  # 그 밖의 오류 207
    assert classify(state(sub_error_code=2)).code == RC.ROBOT_FAULT
    assert classify(state(), connected=False).code == RC.NODE_TIMEOUT  # 상태 끊김 206
    assert classify(None, connected=False).code == RC.NODE_TIMEOUT
    assert classify(state(gripperfaultnum=1)).code == RC.NODE_TIMEOUT  # 그리퍼 오류 206
    assert classify(state(grippererro=4)).code == RC.NODE_TIMEOUT
    assert classify(state(), cancel=True).code == RC.CANCELED  # 취소 209


def test_rt6_first_matching_row_wins():
    """RT-6: 여러 행이 함께 맞으면 표에서 위에 있는 행의 코드가 나온다."""
    everything = state(emg=1, abnormal_stop=1, main_error_code=3, gripperfaultnum=1)
    assert classify(everything, connected=False, soft=True, cancel=True).code == RC.ROBOT_FAULT
    no_emg = state(abnormal_stop=1, main_error_code=3, gripperfaultnum=1)
    assert classify(no_emg, connected=False, soft=True, cancel=True).code == RC.SOFT_ESTOP
    assert classify(no_emg, connected=False, cancel=True).code == RC.PROTECTIVE_STOP
    assert classify(state(main_error_code=3), connected=False, cancel=True).code == RC.ROBOT_FAULT
    assert classify(state(gripperfaultnum=1), connected=False, cancel=True).code == RC.NODE_TIMEOUT
    assert classify(state(gripperfaultnum=1), cancel=True).code == RC.NODE_TIMEOUT
