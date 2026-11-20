"""
==============================================================================
test_gripper.py
그리퍼 대응표 보간과 GripState 판정(RT-4)의 단위 시험이다. ROS 없이 돌아간다.

[사용] cd src/kitting_motion && python3 -m pytest test/test_gripper.py -q
[근거] D09 10.1 RT-4 / D09 6.1, 6.2 / D07 5.1 GripState
==============================================================================
"""

import pytest
from conftest import filled_gripper, make_cfg

from kitting_motion import gripper as g
from kitting_motion.codes import GripStateValue as G

#: 구부러진 대응표 (위치 %, 간격 m). 실측하면 직선이 아닐 수 있다
TABLE = ((0.0, 0.0), (25.0, 0.012), (50.0, 0.022), (100.0, 0.040))


# ---------------- RT-4 대응표 보간 (D09 6.1) ----------------
def test_rt4_table_interpolation():
    """RT-4: 표의 점은 그대로, 점 사이는 선형 보간, 범위 밖은 양 끝 값."""
    assert g.percent_to_width(25.0, TABLE) == pytest.approx(0.012)
    assert g.percent_to_width(37.5, TABLE) == pytest.approx(0.017)
    assert g.percent_to_width(75.0, TABLE) == pytest.approx(0.031)
    assert g.percent_to_width(-5.0, TABLE) == 0.0
    assert g.percent_to_width(120.0, TABLE) == 0.040


def test_rt4_width_to_percent_is_inverse():
    """RT-4: 간격 → % 는 % → 간격의 역이다."""
    for percent in (0.0, 10.0, 25.0, 40.0, 62.5, 100.0):
        width = g.percent_to_width(percent, TABLE)
        assert g.width_to_percent(width, TABLE) == pytest.approx(percent)
    assert g.width_to_percent(0.5, TABLE) == 100.0


# ---------------- RT-4 판정 경계값 (D09 6.2) ----------------
# @pytest.mark.parametrize: 같은 시험을 값만 바꿔 여러 번 돌린다.
@pytest.mark.parametrize(
    "width_mm, state",
    [
        (0.0, G.EMPTY),
        (5.0, G.EMPTY),  # 경계: empty_below 이하
        (5.1, G.ABNORMAL),
        (21.9, G.ABNORMAL),
        (22.0, G.HOLDING),  # 경계: 25 − 3
        (25.0, G.HOLDING),
        (28.0, G.HOLDING),  # 경계: 25 + 3
        (28.1, G.ABNORMAL),
        (40.0, G.ABNORMAL),
    ],
)
def test_rt4_boundaries(width_mm, state):
    """RT-4: 5·22·28 mm 경계값을 규칙대로 판정한다."""
    assert g.classify_width(width_mm / 1000.0, 0.025, 0.003, 0.005, True) == state


@pytest.mark.parametrize("width_mm", [0.0, 5.0, 25.0, 40.0])
def test_rt4_unverified_is_unknown(width_mm):
    """RT-4: verified 가 false 면 간격과 관계없이 UNKNOWN 이다."""
    assert g.classify_width(width_mm / 1000.0, 0.025, 0.003, 0.005, False) == G.UNKNOWN


def test_rt4_reading_from_percent():
    """RT-4: 위치 % 한 값이 간격과 상태가 된다 (기본 표: 0 % = 0 mm, 100 % = 40 mm)."""
    cfg = make_cfg().gripper
    holding = g.make_reading(62.5, cfg)  # 25 mm
    assert holding.width_m == pytest.approx(0.025)
    assert (holding.state, holding.verified) == (G.HOLDING, True)
    assert g.make_reading(0.0, cfg).state == G.EMPTY
    assert g.make_reading(100.0, cfg).state == G.ABNORMAL
    # Goal 의 expected_width 가 있으면 그 값을 기준으로 삼는다. 0 이하면 yaml 값
    assert g.make_reading(100.0, cfg, expected_width_m=0.040).state == G.HOLDING
    assert g.make_reading(62.5, cfg, expected_width_m=0.0).state == G.HOLDING


def test_rt4_reading_unverified():
    """RT-4: verified = false 인 설정에서는 간격만 기록하고 상태는 UNKNOWN 이다."""
    cfg = make_cfg(grip=filled_gripper(verified=False)).gripper
    reading = g.make_reading(62.5, cfg)
    assert reading.width_m == pytest.approx(0.025)
    assert (reading.state, reading.verified) == (G.UNKNOWN, False)
    assert g.unknown_reading(cfg).state == G.UNKNOWN
