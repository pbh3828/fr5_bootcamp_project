"""
==============================================================================
test_codes_sync.py
codes.py 의 숫자와 문자열이 빌드된 kitting_interfaces 의 상수와 같은지 확인한다.

codes.py 는 D07 상수를 손으로 옮긴 거울이라, 인터페이스를 고치고 codes.py 를
잊으면 조용히 어긋난다. 이 시험이 그것을 잡는다.

[사용] ROS 환경에서만 돌아간다 (kitting_interfaces 를 빌드하고 source 한 뒤):
         colcon test --packages-select kitting_motion
       ROS 가 없으면 이 파일의 시험은 건너뛴다 (skip).
[근거] codes.py 머리말의 [!], D07 3절·5.1·7절
==============================================================================
"""

import pytest

from kitting_motion import codes

# importorskip: 그 모듈을 import 할 수 없으면 이 파일의 시험을 모두 건너뛴다.
msg = pytest.importorskip("kitting_interfaces.msg")
action = pytest.importorskip("kitting_interfaces.action")


def _same(enum_cls, msg_cls, prefix=""):
    """IntEnum 의 모든 값이 메시지 클래스의 같은 이름 상수와 같은지 본다."""
    for member in enum_cls:
        assert getattr(msg_cls, prefix + member.name) == member.value, member.name


def test_result_code_matches():
    """codes.ResultCode 와 msg/ResultCode.msg 의 숫자가 같고 빠진 코드가 없다."""
    _same(codes.ResultCode, msg.ResultCode)
    # 생성된 메시지의 상수는 클래스가 아니라 그 메타클래스(type(...))에 들어 있다.
    names = [n for n in dir(type(msg.ResultCode)) if n.isupper() and not n.startswith("_")]
    assert len(names) == len(codes.ResultCode)


def test_grip_state_and_action_constants_match():
    """파지 상태, Pick 의 source_type, Place 의 target_type 이 메시지와 같다."""
    _same(codes.GripStateValue, msg.GripState)
    _same(codes.PickSource, action.Pick.Goal, prefix="SOURCE_")
    _same(codes.PlaceTarget, action.Place.Goal, prefix="TARGET_")
