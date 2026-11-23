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


def _job(attempt=1, extra=0):
    """시도 수만 다른 구멍 작업을 만든다."""
    return HoleJob(0, "1x1", "1x1_yellow", "S1", attempt=attempt, extra_attempts=extra)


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
    assert policy.decide(103, _job(attempt=limit, extra=1), cfg.task).kind == policy.KIND_RETRY
    assert policy.decide(103, _job(attempt=limit + 1, extra=1), cfg.task).kind == policy.KIND_HALT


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
        # '확인 후 계속' 뒤 확인이 불합격이었던 경우
        (107, "manual_check", False, ("place", ("PICK_SOURCE_HOLE",))),  # 빼서 다시 끼움
        (108, "manual_check", False, ("observe_slot", ("PICK_SOURCE_HOLE", "PLACE_NG_TRAY"))),
        (109, "manual_check", False, ("observe_slot", ())),  # 비어 있음 → 자리에서 새로
    ],
)
def test_pt3_resume_point_after_operator_retry(halt_code, halt_step, holding, expected):
    """PT-3: 관리자 RETRY 뒤 다시 시작할 단계와 그 전 동작 (D10 6.4)."""
    assert policy.resume_point(halt_code, halt_step, holding) == expected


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


@pytest.mark.parametrize(
    "delta_in_h, grip, expected",
    [
        (0.0, G.HOLDING, 105),  # 높이 그대로 → T1
        (0.4, G.UNKNOWN, 105),
        (1.0, G.HOLDING, 0),  # 한 개 줄어듦 → 통과
        (1.0, G.UNKNOWN, 0),
        (1.0, G.EMPTY, 203),  # 줄었는데 손에 없음 → T2
        (1.6, G.HOLDING, 203),  # 두 개 가까이 줄어듦
        (-0.6, G.HOLDING, 203),  # 오히려 높아짐
    ],
)
def test_pt4_reobserve(cfg, delta_in_h, grip, expected):
    """PT-4 재관찰: Δ(집기 전 − 재관찰)와 그리퍼 상태 조합이 D10 5.2 표와 같다."""
    h = 0.025
    code = policy.judge_reobserve(
        before_top_m=0.100,
        after_top_m=0.100 - delta_in_h * h,
        stack_height_m=h,
        grip_state=grip,
        cfg=cfg.task,
    )
    assert code == expected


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
    assert policy.judge_final_inspect(V.SKIPPED, HOLE_SKIPPED) == RC.OK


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
