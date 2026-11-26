"""
==============================================================================
test_codes_sync.py
codes.py 의 숫자가 빌드된 kitting_interfaces 의 상수와 같은지 확인한다.

codes.py 는 D07 상수를 손으로 옮긴 거울이라, 인터페이스를 고치고 codes.py 를
잊으면 조용히 어긋난다. 이 시험이 그것을 잡는다.

[사용] ROS 환경에서만 돌아간다 (kitting_interfaces 를 빌드하고 source 한 뒤):
         colcon test --packages-select kitting_task_manager
       kitting_interfaces 를 import 할 수 없으면 이 파일의 시험은 건너뛴다(skip).
[!] 건너뛸 때 pytest.importorskip 을 쓰지 않는다. ROS 환경의 launch_testing 플러그인은
    수집할 때 시험 파일을 먼저 import 하는데, 그때 skip 이 나면 같은 폴더의 다른 시험까지
    수집되지 않는다. 그래서 import 는 try 로 감싸고 시험마다 skipif 표시로 건너뛴다.
[근거] codes.py 머리말의 [!]
==============================================================================
"""

import pytest

from kitting_task_manager import codes

# 빌드된 kitting_interfaces 가 있어야 비교할 수 있다.
try:
    from kitting_interfaces import action, msg, srv

    MISSING = ""
except ImportError as exc:  # ROS 없이 돌리거나 인터페이스를 빌드·source 하지 않았을 때
    MISSING = str(exc)

# pytestmark: 이 파일의 모든 시험에 붙는 표시. 조건이 참이면 시험을 건너뛴다.
pytestmark = pytest.mark.skipif(bool(MISSING), reason=f"kitting_interfaces 가 필요하다: {MISSING}")


def _constants(msg_cls, prefix="", skip_prefix=""):
    """메시지 클래스의 상수를 {prefix 를 뗀 이름: 값} 으로 모은다.

    [인자] prefix: 이 글자로 시작하는 상수만 모은다. "" 이면 모든 상수
           skip_prefix: 이 글자로 시작하는 상수는 뺀다 (한 메시지에 상수 묶음이 둘일 때)
    [주의] 생성된 메시지의 상수는 클래스가 아니라 그 메타클래스(type(...))에 들어 있다.
           대문자 이름만 상수로 본다. 필드 기본값(이름__DEFAULT)은 뺀다.
    """
    found = {}
    for name in dir(type(msg_cls)):
        if not name.isupper() or name.startswith("_") or "__DEFAULT" in name:
            continue
        if not name.startswith(prefix) or (skip_prefix and name.startswith(skip_prefix)):
            continue
        found[name[len(prefix) :]] = getattr(msg_cls, name)
    return found


def _same(enum_cls, msg_cls, prefix="", skip_prefix=""):
    """IntEnum 과 메시지 상수 묶음이 이름·값·개수까지 같은지 본다.

    한쪽에만 있는 이름이 있어도 실패한다 (인터페이스에 새 값이 생겼는데 codes.py 에
    옮기지 않은 경우를 잡는다).
    """
    expected = {member.name: member.value for member in enum_cls}
    assert _constants(msg_cls, prefix, skip_prefix) == expected


def test_result_code_matches():
    """codes.ResultCode 와 msg/ResultCode.msg 의 숫자가 같고 빠진 코드가 없다."""
    _same(codes.ResultCode, msg.ResultCode)


def test_message_constants_match():
    """상태, 구멍 상태, 이벤트 등급, 재고 수준, 판정, 파지 상태, 주문 결과가 메시지와 같다."""
    # TaskState 에는 셀 상태(IDLE 등)와 구멍 상태(HOLE_*) 두 묶음이 있다.
    _same(codes.TaskStateValue, msg.TaskState, skip_prefix="HOLE_")
    _same(codes.HoleStatus, msg.TaskState, prefix="HOLE_")
    _same(codes.EventLevel, msg.TaskEvent)
    _same(codes.StockLevel, msg.SlotStock, prefix="LEVEL_")
    _same(codes.Verdict, msg.HoleInspection, prefix="VERDICT_")
    _same(codes.GripStateValue, msg.GripState)
    _same(codes.ReportResult, msg.OrderReport)


def test_action_and_command_constants_match():
    """Pick·Place 의 종류 상수와 관리자 버튼 이름이 인터페이스와 같다 (개수까지)."""
    _same(codes.PickSource, action.Pick.Goal, prefix="SOURCE_")
    _same(codes.PlaceTarget, action.Place.Goal, prefix="TARGET_")
    for name in codes.ALL_COMMANDS:
        assert getattr(srv.OperatorCommand.Request, name) == name
    # 인터페이스에 있는 버튼이 ALL_COMMANDS 에 빠지지 않았는지도 본다.
    assert set(_constants(srv.OperatorCommand.Request)) == set(codes.ALL_COMMANDS)
