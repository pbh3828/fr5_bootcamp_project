"""
==============================================================================
test_codes_sync.py
codes.py 의 숫자가 빌드된 kitting_interfaces 의 상수와 같은지 확인한다.

codes.py 는 D07 상수를 손으로 옮긴 거울이라, 인터페이스를 고치고 codes.py 를
잊으면 조용히 어긋난다. 이 시험이 그것을 잡는다.

[사용] ROS 환경에서만 돌아간다 (kitting_interfaces 를 빌드하고 source 한 뒤):
         colcon test --packages-select kitting_task_manager
       ROS가 없으면 이 파일의 시험은 건너뛴다(skip).
[근거] codes.py 머리말의 [!]
==============================================================================
"""

import pytest

from kitting_task_manager import codes

# importorskip: 그 모듈을 import 할 수 없으면 이 파일의 시험을 모두 건너뛴다.
msg = pytest.importorskip("kitting_interfaces.msg")
srv = pytest.importorskip("kitting_interfaces.srv")
action = pytest.importorskip("kitting_interfaces.action")


def _same(enum_cls, msg_cls, prefix=""):
    """IntEnum 의 모든 값이 메시지 클래스의 같은 이름 상수와 같은지 본다."""
    for member in enum_cls:
        assert getattr(msg_cls, prefix + member.name) == member.value, member.name


def test_result_code_matches():
    """codes.ResultCode 와 msg/ResultCode.msg 의 숫자가 같고 빠진 코드가 없다."""
    _same(codes.ResultCode, msg.ResultCode)
    # 메시지에 있는 대문자 상수의 수와 codes 의 수가 같아야 한다 (새 코드를 빠뜨리지 않게)
    # 생성된 메시지의 상수는 클래스가 아니라 그 메타클래스(type(...))에 들어 있다.
    names = [n for n in dir(type(msg.ResultCode)) if n.isupper() and not n.startswith("_")]
    assert len(names) == len(codes.ResultCode)


def test_message_constants_match():
    """상태, 이벤트 등급, 재고 수준, 판정, 파지 상태, 주문 결과가 메시지와 같다."""
    _same(codes.TaskStateValue, msg.TaskState)
    _same(codes.EventLevel, msg.TaskEvent)
    _same(codes.StockLevel, msg.SlotStock, prefix="LEVEL_")
    _same(codes.Verdict, msg.HoleInspection, prefix="VERDICT_")
    _same(codes.GripStateValue, msg.GripState)
    _same(codes.ReportResult, msg.OrderReport)


def test_action_and_command_constants_match():
    """Pick·Place 의 종류 상수와 관리자 버튼 이름이 인터페이스와 같다."""
    _same(codes.PickSource, action.Pick.Goal, prefix="SOURCE_")
    _same(codes.PlaceTarget, action.Place.Goal, prefix="TARGET_")
    for name in codes.ALL_COMMANDS:
        assert getattr(srv.OperatorCommand.Request, name) == name
