"""
==============================================================================
test_codes_sync.py
codes.py 의 숫자가 빌드된 kitting_interfaces 의 상수와 같은지 확인한다.

codes.py 는 D07 상수를 손으로 옮긴 거울이라, 인터페이스를 고치고 codes.py 를
잊으면 조용히 어긋난다. 이 시험이 그것을 잡는다.

[사용] ROS 환경에서만 돌아간다 (kitting_interfaces 를 빌드하고 source 한 뒤):
         colcon test --packages-select kitting_dashboard
       ROS가 없으면 이 파일의 시험은 건너뛴다(skip).
[근거] codes.py 머리말의 [!]
==============================================================================
"""

import pytest

from kitting_dashboard import codes

# importorskip: 그 모듈을 import 할 수 없으면 이 파일의 시험을 모두 건너뛴다.
msg = pytest.importorskip("kitting_interfaces.msg")
srv = pytest.importorskip("kitting_interfaces.srv")


def _same(enum_cls, msg_cls, prefix=""):
    """IntEnum 의 모든 값이 메시지 클래스의 같은 이름 상수와 같은지 본다."""
    for member in enum_cls:
        assert getattr(msg_cls, prefix + member.name) == member.value, member.name


def _constant_count(msg_cls, prefix=""):
    """메시지에 있는 대문자 상수의 수. 생성된 메시지의 상수는 메타클래스(type(...))에 있다."""
    names = [n for n in dir(type(msg_cls)) if n.isupper() and not n.startswith("_")]
    return len([n for n in names if n.startswith(prefix)])


def test_result_code_subset_matches():
    """codes.ResultCode 에 옮긴 코드의 숫자가 msg/ResultCode.msg 와 같다."""
    _same(codes.ResultCode, msg.ResultCode)


def test_message_constants_match():
    """상태, 이벤트 등급, 재고 수준, 주문 결과가 메시지와 같고 빠진 값이 없다."""
    _same(codes.TaskStateValue, msg.TaskState)
    _same(codes.EventLevel, msg.TaskEvent)
    _same(codes.StockLevel, msg.SlotStock, prefix="LEVEL_")
    _same(codes.ReportResult, msg.OrderReport)
    assert _constant_count(msg.TaskState) == len(codes.TaskStateValue)
    assert _constant_count(msg.TaskEvent) == len(codes.EventLevel)
    assert _constant_count(msg.SlotStock, "LEVEL_") == len(codes.StockLevel)
    assert _constant_count(msg.OrderReport) == len(codes.ReportResult)


def test_command_names_match():
    """관리자 버튼 여섯 가지의 이름이 srv/OperatorCommand.srv 와 같다."""
    for name in codes.ALL_COMMANDS:
        assert getattr(srv.OperatorCommand.Request, name) == name
    assert _constant_count(srv.OperatorCommand.Request) == len(codes.ALL_COMMANDS)
