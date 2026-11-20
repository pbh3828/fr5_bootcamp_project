"""
==============================================================================
test_codes_sync.py
codes.py 의 숫자가 빌드된 kitting_interfaces 의 상수와 같은지 확인한다.

codes.py 는 D07 상수를 손으로 옮긴 거울이라, 인터페이스를 고치고 codes.py 를
잊으면 조용히 어긋난다. 이 시험이 그것을 잡는다.

[사용] ROS 환경에서만 돌아간다 (kitting_interfaces 를 빌드하고 source 한 뒤):
         colcon test --packages-select kitting_vision
       ROS가 없으면 이 파일의 시험은 건너뛴다(skip).
[근거] codes.py 머리말의 [!], D07 3절·5.1
==============================================================================
"""

import pytest

from kitting_vision import codes

# importorskip: 그 모듈을 import 할 수 없으면 이 파일의 시험을 모두 건너뛴다.
msg = pytest.importorskip("kitting_interfaces.msg")


def test_result_codes_match():
    """비전이 쓰는 결과 코드가 msg/ResultCode.msg 의 같은 이름 상수와 같다."""
    for member in codes.ResultCode:
        assert getattr(msg.ResultCode, member.name) == member.value, member.name


def test_stock_levels_match():
    """StockLevel 이 msg/SlotStock.msg 의 LEVEL_* 와 같다."""
    for member in codes.StockLevel:
        assert getattr(msg.SlotStock, "LEVEL_" + member.name) == member.value, member.name


def test_verdicts_match():
    """Verdict 가 msg/HoleInspection.msg 의 VERDICT_* 와 같다."""
    for member in codes.Verdict:
        assert getattr(msg.HoleInspection, "VERDICT_" + member.name) == member.value, member.name
