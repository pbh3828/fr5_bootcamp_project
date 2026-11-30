"""
==============================================================================
test_policy.py
결정 함수(PT-3)와 검사 지점 판정(PT-4)의 단위 시험이다. ROS 없이 돌아간다.

[사용] cd src/kitting_task_manager && python3 -m pytest test/test_policy.py -q
[근거] D10 10절 PT-3, PT-4 / D10 5.1, 5.2, 5.3
==============================================================================
"""

import pytest

from kitting_task_manager import policy
from kitting_task_manager.codes import GripStateValue as G
from kitting_task_manager.codes import ResultCode as RC
from kitting_task_manager.codes import Verdict as V
from kitting_task_manager.order import HOLE_DONE, HOLE_MANUAL, HOLE_SKIPPED, HoleJob


def _job(attempt=1, retry_limit=None, recovery_base=None):
    """시도 수만 다른 구멍 작업을 만든다. recovery_base 를 주면 07 복구 중인 구멍이다.

    retry_limit 을 주면 관리자 RETRY 를 받은 구멍이다 (RETRY 를 받은 때의 attempt + 1).
    """
    return HoleJob(
        0,
        "1x1",
        "1x1_yellow",
        "S1",
        attempt=attempt,
        retry_limit=retry_limit,
        recovery_base=recovery_base,
    )


# ---------------- PT-3 결정 함수 (D10 5.1, 5.3) ----------------
def test_pt3_ok_continues(cfg):
    """PT-3: 0이면 다음 단계."""
    assert policy.decide(RC.OK, _job(), cfg.task).kind == policy.KIND_CONTINUE


# @pytest.mark.parametrize: 같은 시험을 값만 바꿔 여러 번 돌린다 (D10 5.3 표의 한 줄씩).
@pytest.mark.parametrize(
    "code, pre_actions, restart_step",
    [
        (101, (), "observe_slot"),
        (102, (), "observe_slot"),
        (103, (), "observe_slot"),
        (104, ("PLACE_SHELF_SLOT",), "observe_slot"),
        (105, (), "observe_slot"),
        (106, ("PLACE_NG_TRAY",), "observe_slot"),
        (107, ("PICK_SOURCE_HOLE",), "place"),
        (108, ("PICK_SOURCE_HOLE", "PLACE_NG_TRAY"), "observe_slot"),
        (109, (), "observe_slot"),
    ],
)
def test_pt3_retry_rules(cfg, code, pre_actions, restart_step):
    """PT-3: 1xx는 D10 5.3 표의 재시도 전 동작과 다시 시작할 단계를 돌려준다."""
    d = policy.decide(code, _job(attempt=1), cfg.task)
    assert (d.kind, d.pre_actions, d.restart_step) == (policy.KIND_RETRY, pre_actions, restart_step)


def test_pt3_halt_when_attempts_used_up(cfg):
    """PT-3: 시도를 다 쓰면 HALT, 관리자 RETRY는 한 번만 더 준다 (D06 5.1)."""
    limit = cfg.task.max_attempts  # task.yaml attempts = 3
    assert policy.decide(103, _job(attempt=limit - 1), cfg.task).kind == policy.KIND_RETRY
    assert policy.decide(103, _job(attempt=limit), cfg.task).kind == policy.KIND_HALT
    # 시도 3에서 멈춘 뒤 RETRY: 한도는 4다. 확인만 다시 한 경우(attempt 3)는 한 번 더 고친다
    retried = limit + 1
    assert policy.decide(103, _job(limit, retry_limit=retried), cfg.task).kind == policy.KIND_RETRY
    assert policy.decide(103, _job(retried, retry_limit=retried), cfg.task).kind == policy.KIND_HALT


def test_pt3_operator_retry_gives_one_attempt_even_when_attempts_remain(cfg):
    """PT-3: 시도가 남은 채 멈춘 구멍도 관리자 RETRY 뒤에는 한 번만 더 한다 (D06 5.1).

    시도 1에서 2xx 로 멈춘 뒤 RETRY 를 받으면 한도는 2다. 시도 2가 1xx 로 실패하면
    남은 자동 재시도(시도 3)를 쓰지 않고 바로 버튼 창으로 돌아간다.
    """
    assert cfg.task.max_attempts == 3
    job = _job(attempt=2, retry_limit=2)
    assert policy.attempt_limit(job, cfg.task) == 2
    assert policy.decide(103, job, cfg.task).kind == policy.KIND_HALT
    # RETRY 를 받지 않은 구멍은 시도 2에서 실패해도 한 번 더 자동으로 한다
    assert policy.decide(103, _job(attempt=2), cfg.task).kind == policy.KIND_RETRY


def test_pt3_empty_hole_after_insert_is_reinserted_from_pose(cfg):
    """PT-3: 끼운 직후 구멍이 비고 떨어진 블록을 집을 수 있으면(109) 그 블록을 집어 다시 끼운다.

    NG 트레이를 거치지 않고, 시도가 남아 있을 때만 한다 (D07 6.1, FR-310, 11/23 확정).
    """
    d = policy.decide(109, _job(attempt=1), cfg.task, "post_insert_check")
    assert (d.kind, d.pre_actions, d.restart_step) == (
        policy.KIND_RETRY,
        ("PICK_SOURCE_POSE",),
        "place",
    )
    assert "PLACE_NG_TRAY" not in d.pre_actions
    # 시도를 다 썼으면 다시 끼우지 않고 정지한다
    limit = cfg.task.max_attempts
    assert policy.decide(109, _job(attempt=limit), cfg.task, "post_insert_check").kind == (
        policy.KIND_HALT
    )
    # 06 검사에서 본 빈 구멍(109)은 자리에서 새로 집는다 (단계가 다르면 규칙도 다르다)
    d = policy.decide(109, _job(attempt=1), cfg.task, "inspect")
    assert (d.pre_actions, d.restart_step) == ((), "observe_slot")


@pytest.mark.parametrize(
    "halt_code, halt_step, holding, expected",
    [
        (109, "post_insert_check", False, ("post_insert_check", ())),  # 다시 검사부터
        (107, "post_insert_check", False, ("place", ("PICK_SOURCE_HOLE",))),  # 1xx 규칙대로
        (103, "pick", False, ("observe_slot", ())),
        (203, "transit_check", False, ("observe_slot", ())),  # 손에 없음 → 자리부터
        (207, "transit_check", True, ("transit_check", ())),  # 들고 있음 → 다시 확인
        (205, "post_insert_check", False, ("observe_slot", ())),
        # 블록을 든 채 재관찰 단계에서 멈춘 경우: 재관찰부터 다시 (버그 4)
        (101, "reobserve", True, ("reobserve", ())),
        (206, "reobserve", True, ("reobserve", ())),
        (203, "reobserve", False, ("observe_slot", ())),  # 손에 없으면 자리부터
        # 재관찰이 203인데 블록을 들고 있으면: NG 트레이에 놓고 자리부터 (재관찰은 되풀이하지 않음)
        (203, "reobserve", True, ("observe_slot", ("PLACE_NG_TRAY",))),
        # '확인 후 계속' 뒤 확인이 불합격이었던 경우
        (107, "manual_check", False, ("place", ("PICK_SOURCE_HOLE",))),  # 빼서 다시 끼움
        (108, "manual_check", False, ("observe_slot", ("PICK_SOURCE_HOLE", "PLACE_NG_TRAY"))),
        (109, "manual_check", False, ("observe_slot", ())),  # 비어 있음 → 자리에서 새로
        # 블록을 구멍에 놓은 뒤 확인을 마치지 못하고 멈춘 경우: 손은 비었지만 블록은 구멍에
        # 있다. 자리에서 또 집지 않고 그 확인부터 다시 한다
        (210, "post_insert_check", False, ("post_insert_check", ())),  # BOX_VIEW 로 가다 E-STOP
        (208, "post_insert_check", False, ("post_insert_check", ())),  # BOX_VIEW 이동 실패
        (206, "post_insert_check", False, ("post_insert_check", ())),  # 검사 응답 없음
        (204, "post_insert_check", False, ("post_insert_check", ())),  # 상자가 어긋남
        (202, "post_insert_check", False, ("post_insert_check", ())),  # 이동 중 보호 정지
        (208, "manual_check", False, ("manual_check", ())),  # 손으로 끼운 뒤 확인하러 가다 실패
        (203, "manual_check", False, ("manual_check", ())),  # 모르는 판정 → 다시 확인
        # 끼운 직후 확인이 '구멍이 비었다'고 판정한 경우는 자리에서 새로 집는다
        (203, "post_insert_check", False, ("observe_slot", ())),
        # 집는 동작이 도중에 끝나 집었는지 모르는 경우: 들고 있다고 보면 재관찰로 가린다
        (210, "pick", True, ("reobserve", ())),  # 집는 중 화면 E-STOP
        (202, "pick", True, ("reobserve", ())),  # 집는 중 보호 정지 (P7)
        (208, "pick", True, ("reobserve", ())),  # 이동 실패
        (210, "pick", False, ("observe_slot", ())),  # 그리퍼 간격이 빈손이라고 알려 준 경우
        # 집기가 끝까지 가서 폭 이상(104)으로 판정된 것은 그 코드의 규칙대로 자리에 되돌린다
        (104, "pick", True, ("observe_slot", ("PLACE_SHELF_SLOT",))),
        # 집는 단계가 아니면 든 것을 다시 확인한 뒤 끼운다 (D10 6.4의 3번)
        (210, "place", True, ("transit_check", ())),
    ],
)
def test_pt3_resume_point_after_operator_retry(halt_code, halt_step, holding, expected):
    """PT-3: 관리자 RETRY 뒤 다시 시작할 단계와 그 전 동작 (D10 6.4)."""
    assert policy.resume_point(halt_code, halt_step, holding) == expected


@pytest.mark.parametrize(
    "grip_state, verified, holding",
    [
        (G.HOLDING, True, True),  # 잡고 있다
        (G.ABNORMAL, True, True),  # 폭은 이상하지만 무언가 잡고 있다
        (G.EMPTY, True, False),  # 끝까지 닫혔다 → 빈손
        (G.UNKNOWN, False, True),  # 믿을 수 없으면 들고 있다고 본다
        (G.EMPTY, False, True),  # verified 가 false 면 state 를 믿지 않는다
    ],
)
def test_pt4_holding_after_unknown_drop_at_reobserve(grip_state, verified, holding):
    """PT-4: 재관찰 판정이 203(T2)일 때 든 상태는 GripState 로 정한다.

    믿을 수 없으면 들고 있다고 본다. 빈손으로 NG 트레이에 가는 쪽이, 든 블록을 더미에
    떨어뜨리는 쪽보다 안전하다.
    """
    assert policy.holding_after_reobserve_drop(grip_state, verified) is holding


@pytest.mark.parametrize(
    "halt_code, halt_step, counts",
    [
        (109, "post_insert_check", False),  # 다시 확인만 한다 → 세지 않는다
        (109, "manual_check", True),  # 자리에서 새로 집는다
        (107, "post_insert_check", True),  # 빼서 다시 끼운다
        (203, "post_insert_check", True),
        (103, "pick", True),
        # 구멍에 놓은 뒤의 확인을 마치지 못하고 멈춘 경우도 확인만 다시 한다 → 세지 않는다
        (210, "post_insert_check", False),
        (208, "post_insert_check", False),
        (206, "manual_check", False),
        (205, "post_insert_check", True),  # 구멍이 비었다고 판정 → 자리에서 새로 집는다
    ],
)
def test_pt3_recheck_after_operator_retry_is_not_counted(halt_code, halt_step, counts):
    """PT-3: RETRY 뒤에 확인만 다시 하는 경우는 그 확인을 시도 수에 세지 않는다.

    RETRY 가 준 한 번은 그 확인 뒤 고치는 동작(다시 집어 끼우기 등)에 쓴다.
    """
    assert policy.resume_counts_attempt(halt_code, halt_step) is counts


@pytest.mark.parametrize(
    "halt_code, halt_step, expected",
    [
        (210, "post_insert_check", True),  # 판정이 나오기 전에 멈췄다
        (206, "post_insert_check", True),
        (208, "manual_check", True),
        (203, "manual_check", True),  # 모르는 판정: 구멍이 비었다는 보장이 없다
        (107, "post_insert_check", False),  # 불합격 판정이 났다
        (109, "manual_check", False),
        (203, "post_insert_check", False),  # '구멍이 비었다'는 판정이 났다
        (205, "post_insert_check", False),
        (210, "place", False),  # 구멍에 놓기 전 단계다
        (210, "pick", False),
    ],
)
def test_pt3_check_not_finished(halt_code, halt_step, expected):
    """PT-3: 구멍에 놓은 뒤의 확인을 마치지 못하고 멈췄는지 가른다."""
    assert policy.check_not_finished(halt_code, halt_step) is expected


@pytest.mark.parametrize(
    "halt_code, expected",
    [
        (204, True),  # 상자가 어긋남 → 구멍 위치를 다시 구한다
        (203, False),
        (208, False),
        (210, False),
        (107, False),
    ],
)
def test_pt3_box_is_located_again_only_after_box_problem(halt_code, expected):
    """PT-3: 204로 멈춘 뒤에만 상자 위치를 다시 잰다 (D10 6.4의 2번)."""
    assert policy.needs_box_relocate(halt_code) is expected


@pytest.mark.parametrize(
    "halt_code, halt_step, expected",
    [
        (210, "pick", True),  # 화면 E-STOP: 내려가는 중이었는지 올리는 중이었는지 모른다
        (202, "pick", True),  # 보호 정지
        (206, "pick", True),  # 응답 없음
        (207, "pick", True),
        (208, "pick", True),
        (209, "pick", True),
        (103, "pick", False),  # 끝까지 가서 빈손으로 판정했다
        (104, "pick", False),  # 끝까지 가서 폭 이상으로 판정했다
        (210, "observe_slot", False),  # 집는 단계가 아니다
        (210, "place", False),
        (210, "reobserve", False),
    ],
)
def test_pt3_pick_outcome_unknown(halt_code, halt_step, expected):
    """PT-3: 자리에서 집는 동작이 도중에 끝나 집었는지 알 수 없는 정지를 가른다."""
    assert policy.pick_outcome_unknown(halt_code, halt_step) is expected


def test_pt3_reobserve_after_interrupted_pick_is_not_counted():
    """PT-3: 집었는지 가리는 재관찰은 시도 수에 세지 않는다. 빈손으로 알면 평소대로 센다."""
    assert policy.resume_counts_attempt(210, "pick", True) is False
    assert policy.resume_counts_attempt(210, "pick", False) is True
    assert policy.resume_counts_attempt(104, "pick", True) is True


@pytest.mark.parametrize(
    "kind, stage, code, expected",
    [
        # Pick 이 도중에 끝남: 그리퍼를 닫기 전이면 빈손, 닫고 올리는 중이면 들고 있음
        ("pick", "approach", None, False),
        ("pick", "descend", 210, False),
        ("pick", "lift", None, True),
        ("pick", "lift", 202, True),  # 올리다 보호 정지
        ("pick", "close", None, None),  # 닫는 중: 잡았는지 모른다
        ("pick", "", None, None),  # 피드백을 받지 못했다
        ("pick", "somewhere", None, None),  # 모르는 단계 이름
        # Pick 이 끝까지 감: 결과를 읽은 쪽이 이미 정했다
        ("pick", "lift", 0, None),
        ("pick", "lift", 103, None),
        ("pick", "lift", 104, None),
        # Place 가 도중에 끝남: 그리퍼를 열고 물러나는 중이면 빈손
        ("place", "retreat", None, False),
        ("place", "retreat", 210, False),
        ("place", "descend", None, None),  # 놓기 전: 든 상태 그대로
        ("place", "release", None, None),  # 여는 중: 놓았는지 모른다
        ("place", "retreat", 0, None),
        # 블록을 다루지 않는 액션 (GoPose, 상자 옮기기)
        ("", "moving", None, None),
    ],
)
def test_pt3_holding_by_progress(kind, stage, code, expected):
    """PT-3: 도중에 끝난 Pick·Place 의 마지막 피드백 단계로 든 상태를 정한다 (D07 7절의 단계)."""
    assert policy.holding_by_progress(kind, stage, code) is expected


def test_pt3_place_released_only_after_the_gripper_opened():
    """PT-3: 놓는 액션이 retreat 에서 도중에 끝났을 때만 '이미 놓였다'고 본다."""
    assert policy.place_released("place", "retreat", None) is True
    assert policy.place_released("place", "retreat", 0) is False  # 끝까지 갔다
    assert policy.place_released("place", "release", None) is False
    assert policy.place_released("pick", "retreat", None) is False


def test_pt3_holding_block_is_checked_first_even_at_post_insert_step():
    """PT-3: 끼운 직후 확인 단계에서 멈췄어도 블록을 들고 있다고 보면 든 것부터 확인한다."""
    assert policy.resume_point(208, "post_insert_check", True) == ("transit_check", ())
    assert policy.resume_counts_attempt(208, "post_insert_check", True) is True


def test_pt3_recovery_gives_one_more_attempt_without_reset(cfg):
    """PT-3: 07 복구는 attempt 를 0으로 되돌리지 않고 구멍마다 recovery_attempts 번만 더 준다.

    task.yaml recovery_attempts = 1 (11/23 확정, D06 4.3, FR-403)
    """
    assert cfg.task.recovery_attempts == 1
    # 05에서 한 번에 끝난 구멍(attempt 1)을 07에서 고친다: 한도는 1 + 1 = 2
    assert policy.attempt_limit(_job(attempt=1), cfg.task) == cfg.task.max_attempts  # 05
    assert policy.attempt_limit(_job(attempt=2, recovery_base=1), cfg.task) == 2  # 07
    # 그 한 번이 실패하면 재시도하지 않고 정지한다 (버튼 창)
    assert policy.decide(107, _job(attempt=2, recovery_base=1), cfg.task).kind == policy.KIND_HALT
    # 05에서 세 번 다 쓴 구멍도 07에서는 한 번 더 받는다 (3 + 1 = 4)
    used_up = _job(attempt=4, recovery_base=3)
    assert policy.attempt_limit(used_up, cfg.task) == 4
    assert policy.decide(103, used_up, cfg.task).kind == policy.KIND_HALT
    # 관리자 RETRY 는 07에서도 한 번만 더 준다: 시도 2에서 멈춘 뒤 RETRY 를 받으면 한도는 3
    retried = _job(attempt=3, retry_limit=3, recovery_base=1)
    assert policy.attempt_limit(retried, cfg.task) == 3
    assert policy.decide(103, retried, cfg.task).kind == policy.KIND_HALT


def test_pt3_recovery_attempts_two_allows_one_retry(cfg):
    """PT-3: recovery_attempts 를 2로 두면 07에서 한 번 실패해도 한 번 더 재시도한다."""
    from dataclasses import replace  # 사본을 만들며 일부 값만 바꾼다

    task = replace(cfg.task, recovery_attempts=2)
    assert policy.decide(107, _job(attempt=2, recovery_base=1), task).kind == policy.KIND_RETRY
    assert policy.decide(107, _job(attempt=3, recovery_base=1), task).kind == policy.KIND_HALT


@pytest.mark.parametrize(
    "code, pre_actions, restart_step",
    [
        (108, ("PICK_SOURCE_HOLE", "PLACE_NG_TRAY"), "observe_slot"),  # Q1·Q2: 빼서 NG, 05 순서로
        (107, ("PICK_SOURCE_HOLE",), "place"),  # Q3: 빼서 다시 끼움
        (109, (), "observe_slot"),  # Q4: 05 순서로 다시
    ],
)
def test_pt3_repair_rules_for_07(code, pre_actions, restart_step):
    """PT-3: 07 복구의 구멍별 처리 (D06 4.3)."""
    rule = policy.repair_rule(code)
    assert (rule.pre_actions, rule.restart_step) == (pre_actions, restart_step)


@pytest.mark.parametrize("code", [0, 203, 204, 205, 999])
def test_pt3_2xx_is_not_repaired_in_07(code):
    """PT-3: 2xx(와 1xx가 아닌 코드)는 07에서 고치지 않는다."""
    assert policy.repair_rule(code) is None


def _plan(hole_codes, *, extra=(), done=1, limit=3, recovery_attempts=1):
    """plan_recovery 를 짧게 부르는 도우미. 기본은 첫 검사, 한도 3번, 남는 블록 없음."""
    return policy.plan_recovery(
        hole_codes=hole_codes,
        extra_graspable=extra,
        inspections_done=done,
        inspection_limit=limit,
        recovery_attempts=recovery_attempts,
    )


def test_pt3_plan_recovery_passes_when_all_holes_ok():
    """PT-3: 불합격 구멍도 남는 블록도 없으면 합격이다."""
    plan = _plan({0: 0, 1: 0, 2: 0})
    assert plan.passed and plan.halt_code == 0 and plan.holes == ()


def test_pt3_plan_recovery_repairs_failed_holes_in_hole_index_order():
    """PT-3: 1xx 불합격 구멍은 hole_index 순서로 고친다 (planner.repair_order)."""
    plan = _plan({7: 108, 0: 0, 3: 107, 5: 109})
    assert not plan.passed
    assert (plan.halt_code, plan.holes) == (0, (3, 5, 7))


def test_pt3_plan_recovery_halts_on_2xx_without_repair():
    """PT-3: 2xx 구멍이 하나라도 있으면 다른 구멍도 고치지 않고 그 코드로 정지한다."""
    plan = _plan({0: 107, 1: 203, 2: 108})
    assert (plan.halt_code, plan.holes) == (203, ())


def test_pt3_plan_recovery_halts_after_third_inspection():
    """PT-3: 검사는 최대 3번, 곧 복구는 최대 2번이다. 3번째도 불합격이면 정지 (D06 4.3)."""
    assert _plan({0: 107}, done=1).holes == (0,)  # 1번째 검사 뒤: 복구 1
    assert _plan({0: 107}, done=2).holes == (0,)  # 2번째 검사 뒤: 복구 2
    third = _plan({0: 107, 4: 108}, done=3)
    assert (third.halt_code, third.holes) == (108, ())  # 3번째 검사 뒤: 정지 (큰 코드로)
    # 관리자 RETRY 가 검사 한도를 1 늘리면 한 번 더 고친다
    assert _plan({0: 107, 4: 108}, done=3, limit=4).holes == (0, 4)


def test_pt3_plan_recovery_without_recovery_attempts_halts():
    """PT-3: recovery_attempts 가 0이면 07에서 고치지 않고 정지한다."""
    plan = _plan({2: 107}, recovery_attempts=0)
    assert (plan.halt_code, plan.holes) == (107, ())


def test_pt3_plan_recovery_clears_graspable_extra_blocks():
    """PT-3 Q5: 집을 수 있는 남는 블록은 모두 NG 트레이로 치우고 다시 검사한다 (D06 4.3)."""
    plan = _plan({0: 0, 1: 0}, extra=(True, True))
    assert not plan.passed
    assert (plan.halt_code, plan.extras, plan.holes) == (0, (0, 1), ())
    # 불합격 구멍이 함께 있으면 블록을 치우고 구멍도 고친다
    plan = _plan({0: 0, 1: 107}, extra=(True,))
    assert (plan.halt_code, plan.extras, plan.holes) == (0, (0,), (1,))
    # 구멍을 고칠 시도 수가 없어도(0) 남는 블록만 있을 때는 치운다
    assert _plan({0: 0}, extra=(True,), recovery_attempts=0).extras == (0,)


def test_pt3_plan_recovery_halts_with_205_when_extra_block_cannot_be_picked():
    """PT-3 Q5: 집을 수 없는 남는 블록이 하나라도 있으면 아무것도 치우지 않고 205로 정지한다."""
    plan = _plan({0: 0, 1: 107}, extra=(True, False))
    assert (plan.halt_code, plan.extras, plan.holes) == (205, (), ())
    # 고칠 수 없는 구멍(203)이 함께 있으면 그 코드가 먼저다
    assert _plan({0: 203}, extra=(False,)).halt_code == 203


def test_pt3_plan_recovery_refills_empty_hole_after_clearing_its_dropped_block():
    """PT-3 Q4: 빈 구멍(109)과 빠진 블록이 함께면, 블록을 치우고 그 구멍을 다시 끼운다."""
    plan = _plan({0: 0, 2: 109}, extra=(True,))
    assert (plan.halt_code, plan.extras, plan.holes) == (0, (0,), (2,))
    # 그 블록을 집을 수 없으면 지금처럼 205로 정지한다
    assert _plan({0: 0, 2: 109}, extra=(False,)).halt_code == 205


def test_pt3_plan_recovery_extra_blocks_stop_at_inspection_limit():
    """PT-3 Q5: 남는 블록을 치운 뒤의 재검사도 검사 횟수에 센다. 한도에서 205로 정지한다."""
    plan = _plan({0: 0}, extra=(True,), done=3)
    assert (plan.halt_code, plan.extras) == (205, ())
    # 불합격 구멍(107)과 함께면 큰 코드(205)로 정지한다
    assert _plan({0: 107}, extra=(True,), done=3).halt_code == 205


def test_pt3_reobserve_failure_is_never_retried_automatically(cfg):
    """PT-3 (버그 4): 재관찰 단계의 실패는 시도가 남아 있어도 자동 재시도하지 않는다.

    블록을 든 채 자리 관찰부터 다시 하면 다음 Pick 이 든 블록을 떨어뜨리기 때문이다.
    105(블록이 자리로 돌아감)만 재시도한다.
    """
    job = _job(attempt=1)
    assert policy.decide(101, job, cfg.task, "reobserve").kind == policy.KIND_HALT
    assert policy.decide(102, job, cfg.task, "reobserve").kind == policy.KIND_HALT
    assert policy.decide(105, job, cfg.task, "reobserve").kind == policy.KIND_RETRY
    # 자리 관찰 단계의 같은 코드는 평소대로 재시도한다
    assert policy.decide(101, job, cfg.task, "observe_slot").kind == policy.KIND_RETRY


def _detection(count, x=0.30, y=0.10, top=0.025):
    """DetectBlock 응답의 detection 을 흉내 낸 객체 (재관찰 판정이 읽는 필드만)."""
    from types import SimpleNamespace  # 속성 몇 개만 가진 간단한 객체를 만든다

    pose = SimpleNamespace(position=SimpleNamespace(x=x, y=y, z=top))
    return SimpleNamespace(count_estimate=count, top_pose=pose, top_height=top)


def test_pt4_slot_view_takes_count_and_position_by_code():
    """PT-4: 재관찰 응답에서 개수와 위치를 뽑는다. 이번 집기와 무관한 코드는 실패가 아니다."""
    det = _detection(3, x=0.31, y=0.12, top=0.05)
    assert policy.slot_view(0, det) == policy.SlotView(3, (0.31, 0.12), 0.05)
    # 마지막 블록을 집어 자리가 빔: 개수 0, 위치 없음 (D10 5.2)
    assert policy.slot_view(301, det) == policy.SlotView(0)
    # 다음 블록이 기울었거나(102) 다른 품목(201): 값이 비어 온다 (D08 5.2)
    assert policy.slot_view(102, det) == policy.SlotView(None)
    assert policy.slot_view(201, det) == policy.SlotView(None)
    # 블록을 못 찾음, 응답 없음: 판정할 수 없다 → 정지
    for code in (101, 206, 999):
        assert policy.slot_view(code, det) is None


@pytest.mark.parametrize("code", [201, 202, 203, 204, 205, 206, 207, 208, 209, 210, 211, 999])
def test_pt3_2xx_and_unknown_halt(cfg, code):
    """PT-3: 2xx와 모르는 코드는 추가 시도 없이 HALT ('모르면 멈춤')."""
    assert policy.decide(code, _job(), cfg.task).kind == policy.KIND_HALT


def test_pt3_out_of_stock_waits_for_restock(cfg):
    """PT-3: 301은 보충 대기이고 시도 수와 관계없다."""
    assert policy.decide(301, _job(attempt=99), cfg.task).kind == policy.KIND_RESTOCK


# ---------------- PT-4 검사 지점 판정 (D10 5.2) ----------------
def test_pt4_pick_checkpoint():
    """PT-4 ①: 빈손 103, 폭 이상 104, verified=false면 판정하지 않음."""
    assert policy.judge_pick(G.HOLDING, True) == RC.OK
    assert policy.judge_pick(G.EMPTY, True) == RC.EMPTY_GRASP
    assert policy.judge_pick(G.ABNORMAL, True) == RC.GRASP_WIDTH_ABNORMAL
    assert policy.judge_pick(G.UNKNOWN, False) == RC.OK


def _view(count, x=0.30, y=0.10, top=0.025):
    return policy.SlotView(count, (x, y), top)


@pytest.mark.parametrize(
    "after, grip, expected",
    [
        (_view(4), G.HOLDING, 105),  # 개수 그대로, 같은 위치·같은 높이 → T1
        (_view(4, top=0.035), G.UNKNOWN, 105),  # 높이 차 0.4h 는 같은 높이로 본다
        (_view(3, x=0.33), G.HOLDING, 0),  # 한 개 줄고 옆 블록이 보임 → 통과
        (_view(3, x=0.33), G.UNKNOWN, 0),  # 간격을 믿을 수 없어도 통과
        (_view(3, x=0.33), G.EMPTY, 203),  # 줄었는데 손에 없음 → T2
        (_view(3, top=0.0), G.HOLDING, 0),  # 겹친 곳: 같은 위치가 한 칸 낮아짐 → 통과
        (policy.SlotView(0), G.HOLDING, 203),  # 4개였는데 자리가 빔 (Δn = 4)
        (_view(2, x=0.33), G.HOLDING, 203),  # 두 개 줄어듦
        (_view(5), G.HOLDING, 203),  # 개수가 늘어남
        (_view(4, top=0.050), G.HOLDING, 203),  # 개수는 같은데 윗면이 한 칸 높아짐
        (policy.SlotView(None), G.HOLDING, 0),  # 102·201: 개수가 비어 옴, 들고 있음 → 통과
        (policy.SlotView(None), G.UNKNOWN, 0),  # 간격을 믿을 수 없으면 통과
        (policy.SlotView(None), G.EMPTY, 203),  # 빈손 → 203
    ],
)
def test_pt4_reobserve(cfg, after, grip, expected):
    """PT-4 재관찰: Δn(집기 전 − 재관찰 개수)과 그리퍼 상태 조합이 D10 5.2 표와 같다."""
    code = policy.judge_reobserve(
        before=_view(4), after=after, stack_height_m=0.025, grip_state=grip, cfg=cfg.task
    )
    assert code == expected


def test_pt4_reobserve_last_block_leaves_slot_empty(cfg):
    """PT-4 재관찰: 마지막 블록을 집어 자리가 비면(301) 개수 0으로 보고 통과한다 (D10 5.2)."""
    judge = policy.judge_reobserve
    kwargs = dict(before=_view(1), after=policy.SlotView(0), stack_height_m=0.025, cfg=cfg.task)
    assert judge(grip_state=G.HOLDING, **kwargs) == RC.OK
    assert judge(grip_state=G.EMPTY, **kwargs) == 203


def test_pt4_reobserve_compares_position_only_when_tolerance_is_set(cfg):
    """PT-4 재관찰: same_xy_tol_mm 이 null 이면 위치는 견주지 않고, 값이 있으면 견준다 (제안)."""
    from dataclasses import replace

    judge = policy.judge_reobserve
    common = dict(before=_view(4), stack_height_m=0.025, grip_state=G.HOLDING)
    moved = _view(4, x=0.33)  # 개수는 같은데 30 mm 옆의 블록이 보인다
    still = _view(3)  # 개수는 줄었는데 집은 위치의 블록은 그대로다
    assert cfg.task.reobserve_same_xy_tol_m is None
    # null: 높이만 본다. 같은 높이면 그대로(105)로 보고, Δn = 1 은 통과시킨다
    assert judge(after=moved, cfg=cfg.task, **common) == 105
    assert judge(after=still, cfg=cfg.task, **common) == RC.OK
    # 12.5 mm: 위치까지 본다
    with_tol = replace(cfg.task, reobserve_same_xy_tol_m=0.0125)
    assert judge(after=_view(4, x=0.305), cfg=with_tol, **common) == 105  # 5 mm 차이는 같은 위치
    assert judge(after=moved, cfg=with_tol, **common) == 203  # 블록이 다른 곳에 있다
    assert judge(after=still, cfg=with_tol, **common) == 203  # 다른 블록이 사라졌다


def test_pt4_transit_checkpoint():
    """PT-4 ②: 빈손·폭 이상은 203, 웹캠 106은 그대로, 웹캠 103은 203."""
    assert policy.judge_transit(G.HOLDING, True, None) == RC.OK  # 웹캠 끔
    assert policy.judge_transit(G.EMPTY, True, RC.OK) == RC.DROPPED_UNKNOWN
    assert policy.judge_transit(G.ABNORMAL, True, RC.OK) == RC.DROPPED_UNKNOWN
    assert policy.judge_transit(G.HOLDING, True, 106) == RC.HELD_BLOCK_MISMATCH
    assert policy.judge_transit(G.HOLDING, True, 103) == RC.DROPPED_UNKNOWN
    assert policy.judge_transit(G.UNKNOWN, False, 206) == RC.NODE_TIMEOUT


def test_pt4_post_insert_and_final_inspect():
    """PT-4 끼운 직후 확인과 06 검사: verdict가 D10 5.2 표의 코드로 바뀐다."""
    assert policy.judge_post_insert(V.OK) == RC.OK
    assert policy.judge_post_insert(V.NOT_SEATED) == 107
    assert policy.judge_post_insert(V.EMPTY) == 203
    assert policy.judge_post_insert(V.WRONG_COLOR) == 108
    # 남는 블록이 있어도 구멍 판정이 EMPTY 가 아니면 그 판정대로다
    assert policy.judge_post_insert(V.OK, (True,)) == RC.OK
    assert policy.judge_post_insert(V.NOT_SEATED, (True,)) == 107
    assert policy.judge_final_inspect(V.WRONG_SIZE, HOLE_DONE) == 108
    assert policy.judge_final_inspect(V.NOT_SEATED, HOLE_DONE) == 107
    assert policy.judge_final_inspect(V.EMPTY, HOLE_MANUAL) == 109  # 빈 이유를 아는 구멍
    assert policy.judge_final_inspect(V.EMPTY, HOLE_DONE) == 203  # 로봇이 끼운 구멍이 빔
    # 빠진 블록이 상자 위에 보이면 로봇이 끼운 구멍도 109로 고친다 (11/25 팀과 정함)
    assert policy.judge_final_inspect(V.EMPTY, HOLE_DONE, True) == 109
    assert policy.judge_final_inspect(V.OK, HOLE_DONE, True) == RC.OK  # 다른 판정은 그대로
    assert policy.judge_final_inspect(V.SKIPPED, HOLE_SKIPPED) == RC.OK


@pytest.mark.parametrize(
    "robot_empty, extra, explained",
    [
        (1, 1, True),  # 빈 구멍 하나, 상자 위 블록 하나
        (2, 3, True),  # 남는 블록이 더 많아도 된다
        (1, 0, False),  # 상자 위에 블록이 없다: 어디 있는지 모른다
        (2, 1, False),  # 빈 구멍이 남는 블록보다 많다: 못 찾은 블록이 있다
        (0, 2, False),  # 빈 구멍이 없으면 설명할 것도 없다
    ],
)
def test_pt4_empty_holes_explained_by_extra_blocks(robot_empty, extra, explained):
    """PT-4 06 검사: 로봇이 끼운 빈 구멍은 남는 블록이 그 수만큼 있을 때만 설명된다."""
    assert policy.empty_holes_explained(robot_empty, extra) is explained


def test_pt4_judge_inspection_uses_extra_block_count():
    """PT-4 06 검사: 빈 구멍의 코드(109 또는 203)는 상자 위의 남는 블록 수로 정한다."""
    one_empty = [(0, V.OK, HOLE_DONE), (1, V.EMPTY, HOLE_DONE), (2, V.NOT_SEATED, HOLE_DONE)]
    # 남는 블록이 있음: 109 (07에서 보관 자리 블록으로 다시 끼운다)
    assert policy.judge_inspection(one_empty, 1) == {0: 0, 1: 109, 2: 107}
    # 상자 위에 블록이 없음: 203
    assert policy.judge_inspection(one_empty, 0) == {0: 0, 1: 203, 2: 107}
    # 빈 구멍이 남는 블록보다 많음: 모두 203
    two_empty = [(1, V.EMPTY, HOLE_DONE), (4, V.EMPTY, HOLE_DONE)]
    assert policy.judge_inspection(two_empty, 1) == {1: 203, 4: 203}
    assert policy.judge_inspection(two_empty, 2) == {1: 109, 4: 109}
    # 손으로 끼운 구멍(MANUAL)은 남는 블록과 견주지 않는다. 언제나 109다
    with_manual = [(1, V.EMPTY, HOLE_MANUAL), (4, V.EMPTY, HOLE_DONE)]
    assert policy.judge_inspection(with_manual, 1) == {1: 109, 4: 109}
    assert policy.judge_inspection(with_manual, 0) == {1: 109, 4: 203}


def test_pt4_manual_check_after_manual_done():
    """PT-4: '확인 후 계속' 뒤 확인은 합격(0)이 아니면 107·108·109로 불합격이다 (D06 전이 10)."""
    assert policy.judge_manual_check(V.OK) == RC.OK
    assert policy.judge_manual_check(V.NOT_SEATED) == 107
    assert policy.judge_manual_check(V.WRONG_COLOR) == 108
    assert policy.judge_manual_check(V.WRONG_SIZE) == 108
    assert policy.judge_manual_check(V.EMPTY) == 109
    assert policy.judge_manual_check(V.SKIPPED) == 203  # 올 수 없는 값은 정지
    assert policy.judge_manual_check(99) == 203


@pytest.mark.parametrize(
    "graspable, expected",
    [
        ((), 203),  # 떨어진 블록을 찾지 못함 → 정지
        ((True,), 109),  # 집을 수 있음 → 다시 끼움
        ((False,), 205),  # 찾았지만 집을 수 없음 → 정지
        ((False, True), 109),  # 여럿이면 집을 수 있는 것이 하나라도 있으면 다시 끼움
        ((False, False), 205),
    ],
)
def test_pt4_post_insert_empty_hole_looks_for_dropped_block(graspable, expected):
    """PT-4: 끼운 직후 구멍이 비었으면 extra_block 정보로 109·205·203을 가른다 (FR-310)."""
    assert policy.judge_post_insert(V.EMPTY, graspable) == expected


def test_pt4_extra_block_flags_and_first_graspable():
    """PT-4: 남는 블록 표시는 자세 개수에 맞추고, 표시가 모자라면 집을 수 없는 것으로 본다."""
    assert policy.extra_block_flags(0, []) == ()
    assert policy.extra_block_flags(2, [False, True]) == (False, True)
    assert policy.extra_block_flags(2, [True]) == (True, False)  # 표시가 모자람
    assert policy.extra_block_flags(1, [True, True]) == (True,)  # 표시가 남음
    assert policy.first_graspable((False, True, True)) == 1
    assert policy.first_graspable((False,)) is None
    assert policy.first_graspable(()) is None


@pytest.mark.parametrize(
    "code, step, verdict, case_id",
    [
        (101, "observe_slot", None, "P3"),
        (301, "observe_slot", None, "P1"),
        (201, "observe_slot", None, "P2"),
        (103, "pick", None, "P5"),
        (202, "pick", None, "P7"),
        (202, "place", None, "I2"),
        (105, "reobserve", None, "T1"),
        (203, "reobserve", None, "T2"),
        (203, "transit_check", None, "T3"),
        (106, "transit_check", None, "T4"),
        (203, "place", None, "T5"),
        (107, "post_insert_check", None, "I1"),
        (107, "inspect", None, "Q3"),
        (108, "inspect", V.WRONG_COLOR, "Q1"),
        (108, "inspect", V.WRONG_SIZE, "Q2"),
        (203, "inspect", None, "Q4"),
        (203, "post_insert_check", None, ""),
        (109, "post_insert_check", None, ""),  # 떨어진 블록을 찾은 빈 구멍: D02에 번호 없음
        (109, "inspect", None, "Q4"),
        (109, "manual_check", None, ""),  # '확인 후 계속' 뒤 확인: D02에 번호 없음
        (107, "manual_check", None, ""),
        (205, "post_insert_check", None, "Q5"),
        (204, "", None, "T6"),
        (204, "inspect", None, "Q6"),
        (206, "pick", None, "X1"),
        (208, "", None, "X3"),
        (207, "", None, "X2"),
        (209, "", None, ""),
        (211, "", None, ""),
        (210, "", None, "X4"),
    ],
)
def test_pt4_case_ids(code, step, verdict, case_id):
    """PT-4: 결과 코드와 단계에서 찾은 사례 번호가 D02 7절과 같다."""
    assert policy.case_id_for(code, step, verdict) == case_id


# ---------------- 상자 꺼내기 (D10 3.3, 5.2, 6.3) ----------------
@pytest.mark.parametrize(
    "code, expected",
    [(0, 0), (103, 204), (104, 204), (203, 204), (202, 202), (207, 207), (208, 208), (210, 210)],
)
def test_box_move_code_turns_grasp_failures_into_204(code, expected):
    """상자를 옮기는 중의 103·104·203은 204(K3)로 바꾸고, 그 밖은 그대로 둔다 (D07 3절)."""
    assert policy.box_move_code(code) == expected


def test_box_locate_case_by_box_type_in_response():
    """대기 자리의 204: 응답의 box_type 이 비어 있으면 K1, 채워져 있으면 K2 (11/25 확인)."""
    assert policy.box_locate_case("") == "K1"
    assert policy.box_locate_case("PREMIUM") == "K2"


def test_box_resume_step_after_retry():
    """상자 꺼내기 정지 뒤 RETRY: box_place 에서 멈췄으면 지그 확인부터, 아니면 box_locate 부터."""
    assert policy.box_resume_step("box_locate") == "box_locate"
    assert policy.box_resume_step("box_pick") == "box_locate"
    assert policy.box_resume_step("box_place") == "box_place"


@pytest.mark.parametrize(
    "step, box_case, expected",
    [
        ("box_locate", "K2", "K2"),  # 트리가 정해 둔 사례
        ("box_locate", "", "K1"),  # 없으면 단계로 정한다
        ("box_pick", "", "K3"),
        ("box_place", "T6", "T6"),  # 지그에서 확인이 틀림
        ("box_place", "", "K3"),
        ("place", "K3", "T6"),  # 상자 꺼내기 단계가 아니면 box_case 를 보지 않는다
        ("inspect", "", "Q6"),
    ],
)
def test_case_id_for_box_problem(step, box_case, expected):
    """204의 사례: 상자 꺼내기면 K1~K3·T6, 06 품질검사면 Q6, 그 밖은 T6 (D10 5.2)."""
    assert policy.case_id_for(204, step, None, box_case) == expected
