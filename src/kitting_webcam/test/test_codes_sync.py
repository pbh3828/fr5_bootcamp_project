"""
==============================================================================
test_codes_sync.py
held_block.py 의 결과 코드 숫자가 빌드된 kitting_interfaces 의 상수와 같은지 확인한다.

held_block.ResultCode 는 D07 상수를 손으로 옮긴 거울이라, 인터페이스를 고치고 이쪽을
잊으면 조용히 어긋난다. 이 시험이 그것을 잡는다.

[사용] ROS 환경에서만 돌아간다 (kitting_interfaces 를 빌드하고 source 한 뒤):
         colcon test --packages-select kitting_webcam
       ROS가 없으면 이 파일의 시험은 건너뛴다(skip).
[근거] held_block.ResultCode 의 [!], D07 3절·6.2
==============================================================================
"""

import pytest

from kitting_webcam.held_block import ResultCode

# importorskip: 그 모듈을 import 할 수 없으면 이 파일의 시험을 모두 건너뛴다.
msg = pytest.importorskip("kitting_interfaces.msg")
srv = pytest.importorskip("kitting_interfaces.srv")


def test_result_codes_match():
    """OK, EMPTY_GRASP(103), HELD_BLOCK_MISMATCH(106), NODE_TIMEOUT(206)이 메시지와 같다."""
    for member in ResultCode:
        assert getattr(msg.ResultCode, member.name) == member.value, member.name


def test_response_has_spec_fields():
    """CheckHeldBlock 응답에 node.py 가 채우는 네 필드가 있다 (D07 6.2)."""
    response = srv.CheckHeldBlock.Response()
    for name in ("code", "block_visible", "detected_item", "confidence"):
        assert hasattr(response, name), name
    assert hasattr(srv.CheckHeldBlock.Request(), "expected_item")
