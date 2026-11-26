"""
==============================================================================
test_injector.py
injector.py(오류 주입 규칙)의 단위 시험이다. ROS 없이 돈다.

[사용] python -m pytest src/kitting_fake/test/test_injector.py -q
[근거] D06 9.3 (오류 주입), D02 7절 (사례 표), D07 3절 (결과 코드)
==============================================================================
"""

from __future__ import annotations

import pytest

from kitting_fake.injector import (
    EFFECT_DROP_HELD,
    EFFECT_ESTOP_HOLDING,
    EFFECT_SOFT_ESTOP,
    INJECTION_TABLE,
    TARGET_BOX_PICK,
    TARGET_BOX_PLACE,
    TARGET_CHECK_CALIBRATION,
    TARGET_DETECT_BLOCK,
    TARGET_GET_GRIP_STATE,
    TARGET_GO_POSE,
    TARGET_INSPECT_BOX_FULL,
    TARGET_INSPECT_BOX_SINGLE,
    TARGET_LOCATE_STAGE,
    TARGET_PICK,
    TARGET_PLACE,
    TEMP_CASES,
    TODO_CASES,
    Injector,
    InjectorError,
    parse_cases,
)

#: D02 7절의 사례 28개 (K1~K3은 11/24 확정 상자 꺼내기)
ALL_CASES = (
    ["K1", "K2", "K3"]
    + ["P1", "P2", "P3", "P4", "P5", "P6", "P7"]
    + ["T1", "T2", "T3", "T4", "T5", "T6"]
    + ["I1", "I2"]
    + ["Q1", "Q2", "Q3", "Q4", "Q5", "Q6"]
    + ["X1", "X2", "X3", "X4"]
)


def test_table_covers_all_cases():
    """D02 7절의 모든 사례가 주입 표나 TODO 목록 가운데 한 곳에 있다.

    표에는 그 밖에 임시 이름 사례(TEMP_CASES)만 더 있다.
    """
    assert set(INJECTION_TABLE) | set(TODO_CASES) == set(ALL_CASES) | set(TEMP_CASES)
    assert not set(INJECTION_TABLE) & set(TODO_CASES)
    assert not set(ALL_CASES) & set(TEMP_CASES)
    for case_id, injection in INJECTION_TABLE.items():
        assert injection.case_id == case_id
        assert injection.target, f"{case_id}: 대상 호출이 비어 있음"
        # 코드와 효과가 모두 없으면 아무 일도 일어나지 않는 주입이다.
        assert injection.code != 0 or injection.effect, f"{case_id}: 코드도 효과도 없음"


# @pytest.mark.parametrize: 같은 시험을 인자만 바꿔 여러 번 돌리는 문법
@pytest.mark.parametrize(
    ("case_id", "target", "code"),
    [
        ("P1", TARGET_DETECT_BLOCK, 301),  # OUT_OF_STOCK
        ("P2", TARGET_DETECT_BLOCK, 201),  # SLOT_STOCK_MISMATCH
        ("P3", TARGET_DETECT_BLOCK, 101),  # BLOCK_NOT_FOUND
        ("P4", TARGET_DETECT_BLOCK, 102),  # BLOCK_NOT_GRASPABLE
        ("P5", TARGET_PICK, 103),  # EMPTY_GRASP
        ("P6", TARGET_PICK, 104),  # GRASP_WIDTH_ABNORMAL
        ("P7", TARGET_PICK, 202),  # PROTECTIVE_STOP
        ("T5", TARGET_PLACE, 203),  # DROPPED_UNKNOWN
        ("I2", TARGET_PLACE, 202),  # PROTECTIVE_STOP
        ("Q6", TARGET_INSPECT_BOX_FULL, 204),  # BOX_PROBLEM
        ("X2", TARGET_GO_POSE, 207),  # ROBOT_FAULT
        ("X3", TARGET_GO_POSE, 208),  # MOTION_FAILED
        ("X4", TARGET_GO_POSE, 210),  # SOFT_ESTOP
    ],
)
def test_direct_codes_match_d07(case_id, target, code):
    """A·B가 직접 돌려주는 사례는 대상 호출과 결과 코드가 D02 7절·D07 3절과 같다."""
    injection = INJECTION_TABLE[case_id]
    assert (injection.target, injection.code) == (target, code)
    assert injection.expect_code == code


@pytest.mark.parametrize(
    ("case_id", "target", "expect_code"),
    [
        ("T1", TARGET_PICK, 105),  # DROPPED_BACK_IN_SLOT
        ("T2", TARGET_PICK, 203),  # DROPPED_UNKNOWN
        ("T3", TARGET_GET_GRIP_STATE, 203),  # DROPPED_UNKNOWN
        ("I1", TARGET_INSPECT_BOX_SINGLE, 107),  # INSERT_NOT_SEATED
        ("Q1", TARGET_INSPECT_BOX_FULL, 108),  # WRONG_BLOCK_IN_HOLE
        ("Q2", TARGET_INSPECT_BOX_FULL, 108),  # WRONG_BLOCK_IN_HOLE
        ("Q3", TARGET_INSPECT_BOX_FULL, 107),  # INSERT_NOT_SEATED
        ("Q4", TARGET_INSPECT_BOX_FULL, 203),  # DROPPED_UNKNOWN
    ],
)
def test_cases_judged_by_c_use_effects(case_id, target, expect_code):
    """C가 판단해 만드는 사례는 응답 코드는 OK로 두고 효과로 상황만 만든다 (D10 5.2)."""
    injection = INJECTION_TABLE[case_id]
    assert injection.target == target
    assert injection.code == 0
    assert injection.effect
    assert injection.expect_code == expect_code


def test_fires_once_on_first_call():
    """at_attempt=1이면 대상의 첫 호출에서 한 번만 주입한다."""
    injector = Injector("P5", at_attempt=1)
    assert injector.active

    hit = injector.check(TARGET_PICK)
    assert hit is not None
    assert (hit.case_id, hit.code) == ("P5", 103)
    assert injector.fired
    assert not injector.active
    # 두 번째 Pick부터는 정상이다 (C의 재시도가 성공하게 된다).
    assert injector.check(TARGET_PICK) is None


def test_fires_on_nth_call_of_target_only():
    """at_attempt=3이면 대상 호출의 세 번째에서 주입하고, 다른 호출은 세지 않는다."""
    injector = Injector("P3", at_attempt=3)
    assert injector.check(TARGET_DETECT_BLOCK) is None  # 1번째
    assert injector.check(TARGET_PICK) is None  # 다른 호출
    assert injector.check(TARGET_DETECT_BLOCK) is None  # 2번째
    hit = injector.check(TARGET_DETECT_BLOCK)  # 3번째
    assert hit is not None
    assert hit.code == 101
    assert injector.check(TARGET_DETECT_BLOCK) is None


def test_no_case_never_fires():
    """사례를 주지 않으면 주입하지 않는다."""
    injector = Injector("", at_attempt=1)
    assert not injector.active
    assert injector.injection is None
    for target in (TARGET_DETECT_BLOCK, TARGET_PICK, TARGET_PLACE, TARGET_GO_POSE):
        assert injector.check(target) is None
    assert not injector.fired


def test_case_id_is_case_insensitive():
    """사례 번호는 대소문자와 앞뒤 공백을 가리지 않는다 (launch 인자 편의)."""
    injector = Injector(" t3 ", at_attempt=1)
    hit = injector.check(TARGET_GET_GRIP_STATE)
    assert hit is not None
    assert (hit.case_id, hit.effect) == ("T3", EFFECT_DROP_HELD)


def test_bad_arguments_raise():
    """표에 없는 사례와 1보다 작은 시점은 오류다. 노드는 이유를 남기고 시작하지 않는다."""
    # pytest.raises: 블록 안에서 그 예외가 나야 통과하는 문법
    with pytest.raises(InjectorError, match="모르는"):
        Injector("Z9")
    with pytest.raises(InjectorError, match="1 이상"):
        Injector("P5", at_attempt=0)


# ---------------- 임시 이름 사례 (D02 7절에 번호가 없는 상황) ----------------


@pytest.mark.parametrize(
    ("case_id", "target", "code", "expect_code"),
    [
        ("DROP_GRASP", TARGET_INSPECT_BOX_SINGLE, 0, 109),  # 떨어진 블록을 집어 다시 끼움
        ("DROP_LYING", TARGET_INSPECT_BOX_SINGLE, 0, 205),  # 떨어졌는데 집을 수 없음
        ("DROP_LOST", TARGET_INSPECT_BOX_SINGLE, 0, 203),  # 구멍이 비고 블록을 못 찾음
        ("EXTRA_LYING", TARGET_INSPECT_BOX_FULL, 0, 205),  # 06에서 집을 수 없는 남는 블록
        ("Q4_ON_BOX", TARGET_INSPECT_BOX_FULL, 0, 109),  # 06에서 구멍이 비고 블록은 상자 위
        ("K3_PLACE", TARGET_BOX_PLACE, 203, 204),  # 상자를 지그에 놓지 못함
        ("CAL", TARGET_CHECK_CALIBRATION, 211, 211),  # 보정 점검 실패
        ("ESTOP_PICK_EMPTY", TARGET_PICK, 210, 210),  # 집는 중 E-STOP, 블록은 자리에
        ("ESTOP_PICK_HELD", TARGET_PICK, 210, 210),  # 집는 중 E-STOP, 블록은 손에
        ("ESTOP_PLACE_DONE", TARGET_PLACE, 210, 210),  # 놓는 중 E-STOP, 블록은 이미 놓임
    ],
)
def test_temp_cases(case_id, target, code, expect_code):
    """임시 이름 사례는 assumed=True 이고, 대상 호출과 기대 코드가 지시서 6절과 같다."""
    injection = INJECTION_TABLE[case_id]
    assert case_id in TEMP_CASES
    assert injection.assumed
    assert (injection.target, injection.code, injection.expect_code) == (target, code, expect_code)
    assert injection.code != 0 or injection.effect


def test_estop_during_pick_cases_differ_only_in_where_the_block_is():
    """집는 중 화면 E-STOP 두 사례는 코드가 같고(210), 블록이 손에 있는지만 다르다."""
    empty, held = INJECTION_TABLE["ESTOP_PICK_EMPTY"], INJECTION_TABLE["ESTOP_PICK_HELD"]
    assert (empty.target, empty.code) == (held.target, held.code) == (TARGET_PICK, 210)
    assert empty.effect == EFFECT_SOFT_ESTOP
    assert held.effect == EFFECT_ESTOP_HOLDING


def test_q5_is_a_graspable_extra_block():
    """Q5는 집을 수 있는 남는 블록이다. C가 치우고 계속하므로 기대 코드는 0이다."""
    q5 = INJECTION_TABLE["Q5"]
    assert (q5.target, q5.code, q5.expect_code) == (TARGET_INSPECT_BOX_FULL, 0, 0)
    assert q5.effect != INJECTION_TABLE["EXTRA_LYING"].effect


# ---------------- 여러 사례를 함께 주입 ----------------


def test_parse_cases_with_own_attempt():
    """쉼표로 이은 사례는 적힌 순서로 읽고, @N 이 없으면 기본 시점을 쓴다."""
    cases = parse_cases(" q3 , I1@10 ", default_at=2)
    assert [(injection.case_id, at) for injection, at in cases] == [("Q3", 2), ("I1", 10)]
    assert parse_cases("") == []
    assert parse_cases(" , ") == []


def test_two_cases_fire_once_each_at_their_own_time():
    """Q3 은 첫 06 검사에서, I1 은 열 번째 '끼운 직후 확인'에서 한 번씩 주입한다."""
    injector = Injector("Q3,I1@10")
    assert [i.case_id for i in injector.injections] == ["Q3", "I1"]
    for _ in range(9):
        assert injector.check(TARGET_INSPECT_BOX_SINGLE) is None  # 구멍 9개의 확인
    hit = injector.check(TARGET_INSPECT_BOX_FULL)  # 첫 06 검사
    assert hit is not None and hit.case_id == "Q3"
    assert injector.active and not injector.fired  # I1 이 남았다
    hit = injector.check(TARGET_INSPECT_BOX_SINGLE)  # 07 복구의 끼운 직후 확인 (10번째)
    assert hit is not None and hit.case_id == "I1"
    assert injector.fired and not injector.active
    assert injector.check(TARGET_INSPECT_BOX_SINGLE) is None
    assert injector.check(TARGET_INSPECT_BOX_FULL) is None


def test_bad_case_list_raises():
    """목록 안의 모르는 사례와 잘못된 시점은 오류다."""
    with pytest.raises(InjectorError, match="모르는"):
        Injector("Q3,Z9")
    with pytest.raises(InjectorError, match="숫자"):
        Injector("Q3@두번")
    with pytest.raises(InjectorError, match="1 이상"):
        Injector("Q3@0")


# ---------------- 상자 꺼내기 (K1~K3) ----------------
@pytest.mark.parametrize(
    ("case_id", "target", "code"),
    [
        ("K1", TARGET_LOCATE_STAGE, 204),  # 상자 대기 자리에 상자·마커 없음
        ("K2", TARGET_LOCATE_STAGE, 204),  # 마커와 2x2 구멍 수 불일치
        ("K3", TARGET_BOX_PICK, 103),  # 상자를 집지 못함 (C가 204로 바꾼다)
    ],
)
def test_box_cases_expect_204(case_id, target, code):
    """K1~K3은 상자 꺼내기의 호출에 주입되고, C가 기록하리라 기대하는 코드는 204다."""
    injection = INJECTION_TABLE[case_id]
    assert (injection.target, injection.code, injection.expect_code) == (target, code, 204)
    assert not injection.assumed


def test_box_pick_is_counted_apart_from_block_picks():
    """상자 집기는 블록 집기와 따로 센다. P5 의 '첫 집기'는 상자 집기 뒤에도 첫 블록 집기다."""
    injector = Injector("P5", at_attempt=1)
    assert injector.check(TARGET_BOX_PICK) is None  # 상자를 먼저 집어도 세지 않는다
    assert injector.check(TARGET_PICK).case_id == "P5"
