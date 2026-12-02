"""
==============================================================================
policy.py
결과 코드 하나를 받아 '다음에 무엇을 할지'를 정한다.

A와 B는 자기 호출의 결과만 돌려주고, 여러 결과를 맞춰 보는 판단은 C가 한다
(설계 원칙 '판단과 실행의 분리', D05 8절). 이 파일의 함수는 모두 상태를 바꾸지
않는다. 시도 수 증가, 이벤트 발행, 상태 전이는 결과를 받은 트리와 node.py 가 한다.

[순서] 1) judge_*  : 검사 지점의 응답을 결과 코드로 바꾼다 (D10 5.2)
       2) decide    : 결과 코드로 계속·재시도·정지·보충 대기를 가른다 (D10 5.1)
       3) resume_point, resume_counts_attempt: 관리자 RETRY 뒤 다시 시작할 단계와,
          그 작업을 시도 수에 셀지를 정한다
       4) plan_recovery: 06 품질검사 결과로 합격·07 복구·정지를 가른다 (D06 4.3)
       5) case_id_for: 기록과 화면에 쓸 예외 사례 번호를 찾는다 (D02 7절)
[근거] D10 5절, D06 5절, D07 3절, FR-501~505, 시험 PT-3·PT-4
[설계서와의 차이]
    1) 208 MOTION_FAILED 의 사례를 "X3"으로 돌려준다. D10 5.2는 빈 문자열이지만
       D02 7절과 D07 8절 5번이 X3을 준다. D10 5.2를 고치는 쪽을 제안한다.
    2) 210 SOFT_ESTOP 의 사례 "X4"를 더했다 (D02 7절, 11/19 확정. D10 5.2에 없음).
    3) 끼운 뒤 빈 구멍에서 떨어진 블록을 다시 끼울 때의 기록 코드를 109로 쓰고 사례 번호는
       비운다. D07 6.1은 동작만 정했다. 남는 블록이 여럿이면 집을 수 있는 첫 번째를 집는다 (제안).
    4) 109로 시도를 다 쓴 뒤의 관리자 RETRY 는 끼운 직후 확인부터 다시 한다. 이 다시 확인은
       시도 수에 세지 않는다. RETRY 가 준 한 번은 그 뒤 블록을 다시 집어 끼우는 데 쓴다 (제안).
    5) '확인 후 계속' 뒤 확인의 불합격 코드를 107·108·109로 두고 자동 재시도는 하지 않는다.
       D06 전이 10은 '불합격이면 다시 버튼 창'만 정했다 (제안).
    6) 07 복구의 시도 한도를 '07에 들어올 때마다 구멍마다 recovery_attempts 번'으로 센다.
       '주문 전체에서 구멍마다 recovery_attempts 번'으로도 읽을 수 있다 (제안).
    7) 06의 남는 블록(Q5): 집을 수 없는 블록이 하나라도 있으면 다른 블록도 치우지 않고
       205로 정지한다. 치운 뒤의 재검사도 검사 횟수에 센다 (제안).
    8) 자리 재관찰에서 DetectBlock 이 102·201을 돌려주면 개수와 위치가 비어 온다고 보고
       (D08 5.2: 정상일 때만 채운다) 그리퍼 간격으로 판단한다: 빈손이면 203, 아니면 통과시키고
       끼운 직후 확인에 맡긴다 (제안). 재관찰 단계의 실패는 자동 재시도하지 않는다 (제안).
   12) 상자 대기 자리의 204는 LocateBox 응답의 box_type 이 비어 있으면 K1, 채워져 있으면 K2로
       기록한다 (11/25 문강호 님 확인. D08 5.4에는 box_type 에 무엇이 담기는지 없다).
       지그에 놓은 뒤의 확인이 틀리면 T6으로 기록한다 (D02 7절은 K3, D06 4.2·D10 3.3은 T6).
   11) 재관찰에서 집은 위치를 견주는 거리(task.yaml reobserve.same_xy_tol_mm)가 null 이면
       위치는 견주지 않고 개수와 윗면 높이만 본다 (제안, judge_reobserve).
    9) 재관찰 판정이 203(T2)일 때 블록을 들고 있는지는 Pick 결과의 GripState 로 정한다.
       간격을 믿을 수 없으면(verified 가 false) 들고 있다고 본다. 그때의 관리자 RETRY 는
       든 블록을 NG 트레이에 놓고 자리 관찰부터 다시 한다 (제안).
   10) 06 품질검사에서 로봇이 끼운 구멍이 비어 있을 때, 상자 위의 남는 블록이 그 구멍
       수만큼 있으면 203으로 멈추지 않고 109로 고친다 (11/25 팀과 정함). D10 5.2와 5.4는
       로봇이 끼운 구멍이 비면 언제나 203으로 적었다 (empty_holes_explained).
   13) 블록을 구멍에 놓은 뒤의 확인(끼운 직후 확인, '확인 후 계속' 뒤 확인)을 마치지 못하고
       멈췄으면, 관리자 RETRY 는 그 확인부터 다시 한다. D02 8절은 재시도를 '멈춘 동작을 같은
       품목으로 한 번 더', D03 FR-503은 '지금 동작을 한 번 더'로 적었다. D10 6.4의 4번
       '들고 있지 않으면 observe_slot부터'를 그대로 따르면, 이때는 손이 비어 있어도 블록이
       이미 구멍에 놓여 있어 한 구멍에 블록이 둘 들어간다 (check_not_finished).
       이 다시 확인을 시도 수에 세지 않는 것은 문서에 없다 (제안).
   14) 구멍 작업 중 204(상자가 어긋남)로 멈춘 뒤의 RETRY 는 먼저 구멍 위치를 다시 구한다
       (D10 6.4의 2번, needs_box_relocate). 그 동작은 재개 묶음이 한다 (trees.build_resume_tree).
       D10 6.4는 구멍 작업의 RETRY 만 적었다. 204 뒤의 NEXT·MANUAL_DONE 과 06 품질검사의
       RETRY·MANUAL_DONE 도 같은 상자를 다시 보므로 똑같이 다시 구한다 (제안).
   15) 자리에서 집는 동작(pick 단계)이 도중에 끝났으면(화면 E-STOP, 로봇 오류, 이동 실패,
       응답 없음) 블록을 집었는지 알 수 없다. 이때는 들고 있다고 보고, RETRY 는 재관찰부터
       다시 해서 집었는지를 자리 관찰로 가린다. 이 재관찰은 시도 수에 세지 않는다
       (제안, pick_outcome_unknown). D10 6.4의 3번은 '들고 있으면 transit_check부터'지만,
       그대로 하면 재고가 줄지 않고, 빈손이었을 때는 빈 그리퍼로 끼우러 간다.
   17) Pick·Place 가 도중에 끝났을 때(결과를 받지 못했거나 결과가 2xx), B가 마지막으로 보낸
       피드백의 단계(D07 7절)로 블록이 손에 있는지 정한다 (제안, holding_by_progress).
       Pick 의 approach·descend 면 빈손, lift 면 들고 있음, Place 의 retreat 면 빈손이다.
       그 밖의 단계(close, release)나 피드백을 받지 못했으면 정하지 않고 15)의 규칙을 따른다.
       구멍에 놓는 Place 가 retreat 에서 멈췄으면 블록은 이미 구멍에 있으므로, RETRY 는
       끼운 직후 확인부터 한다 (place_released). D07 7절은 단계 이름만 정했다.
   16) 관리자 RETRY 뒤의 시도 한도를 'RETRY 를 받은 때의 attempt + 1'로 둔다 (attempt_limit).
       D10 5.1의 코드 예는 'attempt >= max_attempts + extra_attempts'라, 시도가 남은 채 2xx 로
       멈춘 구멍은 RETRY 뒤에도 남은 자동 재시도를 다 쓴다. D06 5.1과 D10 5.1의 문장은
       '한 번만 더, 실패하면 바로 버튼 창'이고, 11/26 팀이 문장 쪽으로 정했다.
==============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from kitting_task_manager.codes import (
    ACTION_PICK,
    ACTION_PLACE,
    PICK_STAGES_AFTER_GRASP,
    PICK_STAGES_BEFORE_GRASP,
    PLACE_STAGES_AFTER_RELEASE,
    GripStateValue,
    ResultCode,
    Verdict,
    code_group,
)
from kitting_task_manager.config import TaskConfig
from kitting_task_manager.order import (
    BOX_STEPS,
    HOLE_MANUAL,
    STEP_BOX_LOCATE,
    STEP_BOX_PICK,
    STEP_BOX_PLACE,
    STEP_INSPECT,
    STEP_MANUAL_CHECK,
    STEP_OBSERVE_SLOT,
    STEP_PICK,
    STEP_PLACE,
    STEP_POST_INSERT_CHECK,
    STEP_REOBSERVE,
    STEP_TRANSIT_CHECK,
    HoleJob,
)
from kitting_task_manager.planner import repair_order

# ---------------- 결정 (D10 5.1) ----------------
#: Decision.kind 값
KIND_CONTINUE = "CONTINUE"  # 다음 단계로
KIND_RETRY = "RETRY"  # pre_actions 뒤 restart_step 부터 다시
KIND_HALT = "HALT"  # 즉시 정지, 관리자 대기 (전이 7)
KIND_RESTOCK = "RESTOCK"  # 보충 대기 (전이 12)

# ---------------- 재시도 전 동작 (D10 5.3, 제안) ----------------
#: Place(TARGET_SHELF_SLOT): 집기 전에 관찰한 top_pose 로 되돌려 놓는다 (P6)
PRE_PLACE_SHELF_SLOT = "PLACE_SHELF_SLOT"
#: Place(TARGET_NG_TRAY): 든 블록을 NG 트레이에 놓는다
PRE_PLACE_NG_TRAY = "PLACE_NG_TRAY"
#: Pick(SOURCE_HOLE): 구멍에서 블록을 다시 뺀다
PRE_PICK_SOURCE_HOLE = "PICK_SOURCE_HOLE"
#: Pick(SOURCE_POSE): 끼운 뒤 상자 위에 떨어진 블록을 InspectBox 가 준 자세로 집는다 (FR-310)
PRE_PICK_SOURCE_POSE = "PICK_SOURCE_POSE"


@dataclass(frozen=True)
class RetryRule:
    """1xx 코드 하나의 재시도 규칙."""

    #: 다시 시작하기 전에 차례로 할 동작 (PRE_* 값)
    pre_actions: tuple[str, ...]
    #: 다시 시작할 HoleTree 단계 이름 (order.STEP_*)
    restart_step: str


#: D06 5.2 표를 사전으로 옮긴 것. 표 전체가 제안이다.
#: [주의] D06의 '그리퍼 열기'는 따로 부르지 않는다. Pick의 approach 단계가 내려가기
#:        전에 그리퍼를 열기 때문이다 (D09 5.3). 그래서 103, 105는 pre_actions가 없다.
RETRY_RULES: dict[int, RetryRule] = {
    ResultCode.BLOCK_NOT_FOUND: RetryRule((), STEP_OBSERVE_SLOT),  # 101 자리를 다시 봄
    ResultCode.BLOCK_NOT_GRASPABLE: RetryRule((), STEP_OBSERVE_SLOT),  # 102
    ResultCode.EMPTY_GRASP: RetryRule((), STEP_OBSERVE_SLOT),  # 103
    ResultCode.GRASP_WIDTH_ABNORMAL: RetryRule((PRE_PLACE_SHELF_SLOT,), STEP_OBSERVE_SLOT),  # 104
    ResultCode.DROPPED_BACK_IN_SLOT: RetryRule((), STEP_OBSERVE_SLOT),  # 105
    ResultCode.HELD_BLOCK_MISMATCH: RetryRule((PRE_PLACE_NG_TRAY,), STEP_OBSERVE_SLOT),  # 106
    # 107: 빼낸 블록을 들고 바로 다시 끼운다
    ResultCode.INSERT_NOT_SEATED: RetryRule((PRE_PICK_SOURCE_HOLE,), STEP_PLACE),
    # 108: 잘못 들어간 블록은 NG 트레이로
    ResultCode.WRONG_BLOCK_IN_HOLE: RetryRule(
        (PRE_PICK_SOURCE_HOLE, PRE_PLACE_NG_TRAY), STEP_OBSERVE_SLOT
    ),
    ResultCode.HOLE_EMPTY: RetryRule((), STEP_OBSERVE_SLOT),  # 109
}

#: 단계에 따라 재시도 방법이 달라지는 코드. (코드, 단계) → 규칙. 여기에 없으면 RETRY_RULES
_STEP_RETRY_RULES: dict[tuple[int, str], RetryRule] = {
    # 끼운 직후 확인에서 구멍이 비었고 떨어진 블록을 집을 수 있을 때: 그 블록을 집어
    # 같은 구멍에 바로 다시 끼운다. NG 트레이를 거치지 않는다 (D07 6.1, FR-310, 11/23 확정)
    (ResultCode.HOLE_EMPTY, STEP_POST_INSERT_CHECK): RetryRule((PRE_PICK_SOURCE_POSE,), STEP_PLACE),
}


def retry_rule(code: int, step: str = "") -> RetryRule | None:
    """1xx 코드의 재시도 규칙을 찾는다. 단계별 규칙이 있으면 그것이 먼저다.

    [인자] step: 실패한 단계 (order.STEP_*). 모르면 ""
    [반환] RetryRule. 표에 없는 코드면 None
    """
    return _STEP_RETRY_RULES.get((int(code), step)) or RETRY_RULES.get(int(code))


@dataclass(frozen=True)
class Decision:
    """decide()의 답."""

    #: KIND_* 가운데 하나
    kind: str
    #: KIND_RETRY 일 때 먼저 할 동작
    pre_actions: tuple[str, ...] = field(default_factory=tuple)
    #: KIND_RETRY 일 때 다시 시작할 단계
    restart_step: str = ""


def attempt_limit(job: HoleJob, cfg: TaskConfig) -> int:
    """이 구멍의 시도 한도를 돌려준다. attempt 가 이 값에 닿으면 더 재시도하지 않는다.

    [인자] job: 구멍 작업, cfg: task.yaml (max_attempts, recovery_attempts)
    [반환] 관리자 RETRY 뒤 (retry_limit 이 있음): retry_limit = RETRY 를 받은 때의 attempt + 1
           05 (recovery_base 가 None)        : max_attempts
           07 (recovery_base 가 있음)        : recovery_base + recovery_attempts
    [주의] 관리자 RETRY 는 남은 시도와 관계없이 한 번만 더 준다. 그 한 번이 실패하면 바로
           버튼 창으로 돌아간다 (D06 5.1 "한 번만 더 시도합니다. 실패하면 바로 버튼 창으로
           돌아갑니다", 11/18 확정. 11/26 팀과 다시 확인함). 예: 시도 1에서 2xx 로 멈춘 뒤
           RETRY 를 받으면 한도는 2다. 시도 2가 1xx 로 실패하면 시도 3은 하지 않는다.
           07에서는 attempt 를 0으로 되돌리지 않는다. 복구를 시작할 때의 attempt 에서
           recovery_attempts(기본 1)번만 더 준다 (D06 4.3, FR-403, 11/23 확정).
           recovery_base 는 07에 들어올 때마다 새로 잡는다. 곧 '07 한 번에 구멍마다
           recovery_attempts 번'이다 (제안. 주문 전체에서 한 번으로도 읽을 수 있다).
    """
    if job.retry_limit is not None:
        return job.retry_limit
    if job.recovery_base is None:
        return cfg.max_attempts
    return job.recovery_base + cfg.recovery_attempts


def decide(code: int, job: HoleJob, cfg: TaskConfig, step: str = "") -> Decision:
    """결과 코드 하나로 다음 동작을 정한다. 상태를 바꾸지 않는다.

    [호출] HoleTree 가 FAILURE 를 받았을 때 (D10 3.3)
    [인자] code: ResultCode 숫자
           job: 지금 구멍. attempt 는 지금까지 한 시도 수(첫 시도가 1)
           cfg: task.yaml (max_attempts)
           step: 실패한 단계 (order.STEP_*). 단계별 재시도 규칙을 고르는 데 쓴다
    [반환] Decision
    [주의] 1) 관리자 RETRY 는 attempt 를 초기화하지 않고 한 번만 더 준다 (11/18 확정,
              D06 5.1). 한도는 attempt_limit() 이 계산한다
              (RETRY 뒤: 그때의 attempt + 1, 05: max_attempts, 07: 복구 시작 때 +
              recovery_attempts).
           2) 3xx 보충 대기는 attempt 를 바꾸지 않는다 (11/18 확정).
           3) 4xx 는 서비스 응답에만 쓰므로 여기로 오지 않는다. 오더라도, 그리고
              모르는 코드도 2xx처럼 정지한다 (제안, '모르면 멈춤').
           4) 시도 수는 구멍마다 센다. 최대 3번 = 첫 시도 1번 + 재시도 2번
              (11/23 확정, task.yaml attempts).
    """
    if code == ResultCode.OK:
        return Decision(KIND_CONTINUE)
    group = code_group(code)
    if group == 1:
        if step == STEP_REOBSERVE and code != ResultCode.DROPPED_BACK_IN_SLOT:
            # 재관찰에서 높이를 얻지 못했다 (101 등). 블록을 든 채 자리 관찰부터 다시 하면
            # 다음 Pick 이 그리퍼를 열어 든 블록을 떨어뜨린다. 자동 재시도 없이 정지한다 (제안).
            # 105는 블록이 자리로 돌아간 것이 확인된 경우라 재시도한다.
            return Decision(KIND_HALT)
        if job.attempt >= attempt_limit(job, cfg):
            return Decision(KIND_HALT)  # 재시도 소진 → 전이 7
        rule = retry_rule(code, step)
        if rule is None:
            return Decision(KIND_HALT)  # 표에 없는 1xx
        return Decision(KIND_RETRY, rule.pre_actions, rule.restart_step)
    if group == 3:
        return Decision(KIND_RESTOCK)  # 전이 12
    return Decision(KIND_HALT)  # 2xx, 4xx, 모르는 코드


#: 끼운 직후 확인이 '구멍이 비어 있다'고 판정해 멈춘 코드 (judge_post_insert).
#: 203은 떨어진 블록을 찾지 못한 경우, 205는 찾았지만 집을 수 없는 경우다.
#: 이 둘은 확인을 마친 것이고 구멍에 블록이 없으므로, 자리에서 새로 집어도 된다
_HOLE_FOUND_EMPTY = (ResultCode.DROPPED_UNKNOWN, ResultCode.EXTRA_BLOCK_ON_BOX)


def check_not_finished(halt_code: int, halt_step: str) -> bool:
    """블록을 구멍에 놓은 뒤의 확인을 마치지 못하고 멈췄는지 본다 (제안).

    [호출] resume_point, resume_counts_attempt
    [인자] halt_code: 정지를 일으킨 결과 코드, halt_step: 멈춘 단계 (order.STEP_*)
    [반환] 멈춘 단계가 끼운 직후 확인이나 '확인 후 계속' 뒤 확인이고, 그 확인의 판정이
           나오기 전에 멈췄으면 True. 이때 구멍에 무엇이 들었는지는 아직 모른다
             1xx (107, 108, 109)          : False — 확인이 끝나 불합격 판정이 난 것이다
             끼운 직후 확인의 203, 205     : False — 확인이 끝나 '구멍이 비었다'고 판정한 것이다
             그 밖 (204 상자 어긋남, 206 응답 없음, 207·202 로봇 오류, 208 이동 실패,
                   209 취소, 210 화면 E-STOP): True — BOX_VIEW 로 가는 중이거나 검사 응답을
                   기다리는 중에 멈췄다
    [주의] '확인 후 계속' 뒤 확인의 203은 모르는 판정을 받았다는 뜻이라(judge_manual_check)
           구멍이 비었다는 보장이 없다. 그래서 그 단계에서는 203도 True 다.
    """
    if halt_step not in (STEP_POST_INSERT_CHECK, STEP_MANUAL_CHECK):
        return False
    if code_group(halt_code) == 1:
        return False
    if halt_step == STEP_POST_INSERT_CHECK and halt_code in _HOLE_FOUND_EMPTY:
        return False
    return True


def pick_outcome_unknown(halt_code: int, halt_step: str) -> bool:
    """자리에서 집는 동작이 도중에 끝나, 블록을 집었는지 알 수 없는 정지인지 본다 (제안).

    [호출] node.py 가 정지할 때 (든 상태를 정한다), resume_point, resume_counts_attempt
    [인자] halt_code: 정지를 일으킨 결과 코드, halt_step: 멈춘 단계 (order.STEP_*)
    [반환] 멈춘 단계가 pick 이고 코드가 1xx가 아니면 True
             1xx (103 빈손, 104 폭 이상) : False — Pick 이 끝까지 가서 간격으로 판정한 것이다
             그 밖 (202 보호 정지, 206 응답 없음, 207 로봇 오류, 208 이동 실패, 209 취소,
                   210 화면 E-STOP)     : True — 내려가는 중이었는지, 잡은 뒤 올리는 중이었는지
                                           C는 알 수 없다
    [주의] B는 화면 E-STOP 에서 그리퍼를 열지 않는다 (D07 6.3). 그래서 잡은 뒤에 멈췄으면
           블록은 손에 있다. 이때 '빈손'으로 보고 자리 관찰부터 다시 하면 다음 Pick 이
           그리퍼를 열어 든 블록을 떨어뜨린다. 들고 있다고 보는 쪽이 안전하다
           (holding_after_reobserve_drop 과 같은 방향).
    """
    return halt_step == STEP_PICK and code_group(halt_code) != 1


def _ended_midway(code: int | None) -> bool:
    """액션이 끝까지 가지 못하고 끝났는지 본다.

    [인자] code: 액션의 결과 코드. 결과를 받지 못했으면 None
    [반환] 결과가 없거나(밖에서 멈춤), OK 도 1xx 도 아니면 True. OK 와 1xx(103 빈손, 104 폭 이상
           등)는 B가 끝까지 가서 간격으로 판정한 것이라 False 다
    """
    if code is None:
        return True
    return code != ResultCode.OK and code_group(code) != 1


def place_released(kind: str, stage: str, code: int | None) -> bool:
    """놓는 액션이 그리퍼를 연 뒤에 도중에 끝났는지 본다 (제안).

    [호출] holding_by_progress, 그리고 node.py 가 구멍에 놓다가 정지했을 때
    [인자] kind: 액션의 종류 (codes.ACTION_*), stage: 마지막으로 받은 피드백의 단계 (D07 7절),
           code: 결과 코드 (없으면 None)
    [반환] Place 가 retreat 단계에서 도중에 끝났으면 True. 블록은 이미 목표에 놓였다
    """
    return kind == ACTION_PLACE and _ended_midway(code) and stage in PLACE_STAGES_AFTER_RELEASE


def holding_by_progress(kind: str, stage: str, code: int | None) -> bool | None:
    """Pick·Place 가 도중에 끝났을 때, 마지막 피드백 단계로 블록을 들고 있는지 정한다 (제안).

    [호출] node.py 가 정지할 때. 그 값을 OrderContext.holding 에 적는다
    [인자] kind: 가장 최근 액션의 종류 (codes.ACTION_PICK, ACTION_PLACE, 그 밖은 "")
           stage: B가 마지막으로 보낸 피드백의 단계 (D07 7절). 받은 적이 없으면 ""
           code: 그 액션의 결과 코드. 결과를 받지 못했으면 None
    [반환] True 들고 있음 / False 빈손 / None 이 값으로는 정할 수 없음
             끝까지 간 액션 (결과 OK, 1xx)    : None — 결과를 읽은 쪽이 이미 정했다
             Pick, approach·descend            : False — 그리퍼를 닫기 전이다
             Pick, lift                        : True — 그리퍼를 닫고 올리는 중이었다
             Pick, close 이거나 단계를 모름    : None — 닫는 중이라 잡았는지 모른다
             Place, retreat                    : False — 그리퍼를 열고 물러나는 중이었다
             Place, 그 밖의 단계               : None — 놓기 전이거나(든 상태 그대로) 여는 중이다
             그 밖의 액션                      : None
    [주의] B는 화면 E-STOP 에서 그리퍼를 열지 않는다 (D07 6.3). 그래서 그리퍼가 닫힌 뒤의
           단계에서 멈췄으면 블록은 손에 그대로 있다.
           이 값은 그리퍼 간격을 믿을 수 없을 때(verified 가 false)에도 쓸 수 있다. 간격을
           믿을 수 있으면 버튼을 처리하기 전의 GetGripState 가 한 번 더 바로잡는다 (D10 6.3).
           B가 피드백을 보내지 않거나 단계 이름이 다르면 None 이 되어 앞선 규칙으로 돌아간다.
    """
    if not _ended_midway(code):
        return None
    if kind == ACTION_PICK:
        if stage in PICK_STAGES_BEFORE_GRASP:
            return False
        if stage in PICK_STAGES_AFTER_GRASP:
            return True
        return None
    if place_released(kind, stage, code):
        return False
    return None


def resume_point(halt_code: int, halt_step: str, holding: bool) -> tuple[str, tuple[str, ...]]:
    """관리자 RETRY 뒤 구멍 작업을 다시 시작할 단계와 그 전 동작을 정한다 (D10 6.4, 제안).

    [호출] node.py 가 구멍 작업 중 정지 창에서 RETRY 를 받았을 때
    [인자] halt_code: 정지를 일으킨 결과 코드, halt_step: 멈춘 단계 (order.STEP_*)
           holding: 그리퍼에 블록이 있다고 보는지
    [반환] (단계 이름, 재시도 전 동작)
    [순서] 1) 떨어진 블록을 다시 끼우려다(109) 시도를 다 쓴 경우: 끼운 직후 확인부터 다시 한다.
              정지한 동안 블록 위치가 바뀌었을 수 있어 앞서 받은 자세를 쓰지 않는다 (제안).
              이 확인은 시도 수에 세지 않는다 (resume_counts_attempt)
           2) 블록을 구멍에 놓은 뒤의 확인을 마치지 못하고 멈췄고 손이 비어 있는 경우
              (check_not_finished): 그 확인부터 다시 한다. 블록은 이미 구멍에 있으므로
              자리에서 새로 집지 않는다. 확인 결과가 불합격이면 그때 그 코드의 규칙을 따른다.
              이 확인도 시도 수에 세지 않는다 (제안)
           3) 재관찰 판정이 203(T2, 자리 높이가 예상과 다름)이었던 경우: 자리 관찰부터 다시 한다.
              블록을 들고 있으면 먼저 NG 트레이에 놓는다. 재관찰을 되풀이해도 높이는 그대로라
              같은 203이 다시 나오기 때문이다 (제안)
           4) 블록을 든 채 재관찰 단계에서 멈춘 경우 (높이를 얻지 못함): 재관찰부터 다시 한다.
              재관찰을 건너뛰면 재고가 줄지 않고, 자리 관찰부터 하면 든 블록을 떨어뜨린다 (제안)
           5) 집는 동작이 도중에 끝났고 블록을 들고 있다고 보는 경우 (pick_outcome_unknown):
              재관찰부터 다시 한다. 자리의 개수가 그대로면 집지 못한 것이라(105) 자리 관찰부터
              다시 하고, 하나 줄었으면 집은 것이라 재고를 줄이고 이어 간다.
              이 재관찰은 시도 수에 세지 않는다 (제안)
           6) 1xx 시도 소진: 그 코드의 재시도 규칙대로
           7) 블록을 들고 있으면: 무엇을 들었는지 다시 확인한 뒤 끼운다 (D10 6.4의 3번)
           8) 들고 있지 않으면: 자리 관찰부터 (D10 6.4의 4번)
    [주의] 2)의 답이 STEP_MANUAL_CHECK 이면 구멍 트리가 아니라 '확인 후 계속' 뒤 확인 트리를
           돌려야 한다 (node.py 가 가른다).
           정지 코드가 204였으면 이 단계를 시작하기 전에 구멍 위치를 다시 구한다
           (D10 6.4의 2번, needs_box_relocate).
    """
    if halt_code == ResultCode.HOLE_EMPTY and halt_step == STEP_POST_INSERT_CHECK:
        return STEP_POST_INSERT_CHECK, ()
    if not holding and check_not_finished(halt_code, halt_step):
        # 손은 비었지만 블록은 구멍에 놓여 있다. 구멍 상태를 먼저 확인한다
        return halt_step, ()
    if halt_code == ResultCode.DROPPED_UNKNOWN and halt_step == STEP_REOBSERVE:
        return STEP_OBSERVE_SLOT, ((PRE_PLACE_NG_TRAY,) if holding else ())
    if holding and halt_step == STEP_REOBSERVE:
        return STEP_REOBSERVE, ()
    if holding and pick_outcome_unknown(halt_code, halt_step):
        # 집었는지 모른다. 자리를 다시 봐서 블록이 줄었는지로 가린다
        return STEP_REOBSERVE, ()
    rule = retry_rule(halt_code, halt_step)
    if rule is not None:
        return rule.restart_step, rule.pre_actions
    if holding:
        return STEP_TRANSIT_CHECK, ()
    return STEP_OBSERVE_SLOT, ()


def needs_box_relocate(halt_code: int) -> bool:
    """버튼 뒤 작업을 이어 가기 전에 상자 위치를 다시 재야 하는지 정한다 (D10 6.4의 2번).

    [호출] node.py 가 정지 창의 버튼을 받았을 때:
             구멍 작업의 RETRY                         D10 6.4의 2번
             구멍 작업의 NEXT, MANUAL_DONE             (제안) 다음 구멍과 그 구멍의 확인도
                                                       같은 상자를 본다
             06 품질검사의 RETRY, MANUAL_DONE (Q6)     (제안) 다시 하는 검사도 같은 상자를 본다
    [반환] 정지 코드가 204 BOX_PROBLEM 이면 True. InspectBox 가 '상자가 처음 잰 위치에서
           벗어났다'고 답한 경우다 (D06 4.2의 7번, 06 검사에서는 Q6)
    [주의] 관리자가 상자를 바로 놓은 뒤 버튼을 누른다. 다시 재지 않으면 구멍 위치는 처음
           잰 값이고, A도 처음 잰 상자 위치와 견주므로 같은 204가 되풀이된다.
           상자 꺼내기 중의 204(K1~K3)에는 쓰지 않는다. 그때는 box_resume_step 이 정한다.
           주문 중단(ABORT)에도 쓰지 않는다. 상자를 더 보지 않기 때문이다.
    """
    return halt_code == ResultCode.BOX_PROBLEM


def resume_counts_attempt(halt_code: int, halt_step: str, holding: bool = False) -> bool:
    """관리자 RETRY 뒤 다시 시작하는 구멍 작업을 시도 수에 셀지 정한다 (제안).

    [호출] node.py 가 구멍 작업 중 정지 창에서 RETRY 를 받았을 때 (resume_point 와 함께)
    [인자] halt_code: 정지를 일으킨 결과 코드, halt_step: 멈춘 단계 (order.STEP_*)
           holding: 그리퍼에 블록이 있다고 보는지 (resume_point 에 넘긴 값과 같아야 한다)
    [반환] 세면 True. RETRY 뒤에 확인만 다시 하는 세 경우는 False 다:
             떨어진 블록을 다시 끼우려다(109) 시도를 다 쓴 경우 (resume_point 의 1번)
             구멍에 놓은 뒤의 확인을 마치지 못하고 멈춘 경우 (resume_point 의 2번)
             집는 동작이 도중에 끝나 재관찰로 집었는지 가리는 경우 (resume_point 의 5번).
               집은 것이면 멈췄던 그 시도를 이어 가는 것이고, 집지 못한 것이면(105) 그때
               한 번을 써서 자리 관찰부터 다시 한다
    [주의] 이 확인을 세면 RETRY 가 준 한 번을 확인이 써 버린다. 그러면 확인 결과가
           불합격(107, 108, 109)일 때 고치는 동작을 하지 못하고 같은 창만 다시 뜬다.
           그래서 확인은 세지 않고, 확인 결과가 불합격이면 그때 한 번을 써서 고친다.
    """
    if halt_code == ResultCode.HOLE_EMPTY and halt_step == STEP_POST_INSERT_CHECK:
        return False
    if not holding and check_not_finished(halt_code, halt_step):
        return False
    if holding and pick_outcome_unknown(halt_code, halt_step):
        return False
    return True


# ---------------- 검사 지점 판정 (D10 5.2) ----------------
# 아래 함수는 응답 내용을 보고 C가 직접 결과 코드를 만든다.
# 105, 108, 109는 C만 쓰는 코드다 (11/18 확정, D07 3절).


def judge_pick(grip_state: int, verified: bool) -> int:
    """검사 지점 ① 집은 직후 위: Pick 결과의 그리퍼 간격으로 판정한다.

    [인자] grip_state: GripState.state, verified: GripState.verified
    [반환] 0 통과 / 103 빈손(P5) / 104 폭 이상(P6)
    [주의] verified 가 false 면 판정하지 않고 기록만 한다(제안). 그때는 재관찰과
           끼운 직후 확인이 빈손을 잡는다 (D06 4.2).
    """
    if not verified:
        return ResultCode.OK
    if grip_state == GripStateValue.EMPTY:
        return ResultCode.EMPTY_GRASP
    if grip_state == GripStateValue.ABNORMAL:
        return ResultCode.GRASP_WIDTH_ABNORMAL
    return ResultCode.OK


@dataclass(frozen=True)
class SlotView:
    """자리를 한 번 본 결과 가운데 재관찰 판정에 쓰는 값 (DetectBlock 응답에서 뽑는다)."""

    #: A가 센 자리 안 블록 수 (count_estimate). 값이 비어 오는 응답(102·201)이면 None
    count: int | None
    #: A가 고른 블록 윗면 중심의 xy (m, base_link). 블록이 없거나 값이 없으면 None
    xy_m: tuple[float, float] | None = None
    #: 그 블록 윗면의 높이 (m, base_link z). 블록이 없거나 값이 없으면 None
    top_m: float | None = None


def slot_view(code: int, detection: Any) -> SlotView | None:
    """DetectBlock 응답에서 재관찰 판정에 쓸 값을 뽑는다.

    [호출] 집기 전 자리 관찰(OK 일 때)과, 집은 직후 블록을 든 채 그 자리를 다시 볼 때 (D06 4.2)
    [인자] code: DetectBlock 응답의 code, detection: 응답의 BlockDetection
    [반환] SlotView. 판정에 쓸 수 없는 응답이면 None — 부르는 쪽이 그 코드로 정지한다
             0 OK                : 개수, 고른 블록의 위치와 높이
             301 OUT_OF_STOCK    : 개수 0, 위치 없음 (마지막 블록을 집어 자리가 빈 것, D10 5.2)
             102, 201            : 개수와 위치가 비어 온다 (D08 5.2는 정상일 때만 채운다).
                                   다음 블록이 기울었거나(102) 다른 품목(201)이라는 뜻이라
                                   이번 집기와 무관하다. 그리퍼 간격으로 판단한다 (제안)
             그 밖 (101, 206 등) : None
    """
    if code == ResultCode.OK:
        position = detection.top_pose.position
        return SlotView(
            count=int(detection.count_estimate),
            xy_m=(float(position.x), float(position.y)),
            top_m=float(detection.top_height),
        )
    if code == ResultCode.OUT_OF_STOCK:
        return SlotView(count=0)
    if code in (ResultCode.BLOCK_NOT_GRASPABLE, ResultCode.SLOT_STOCK_MISMATCH):
        return SlotView(count=None)
    return None


def block_still_there(
    before: SlotView, after: SlotView, stack_height_m: float, cfg: TaskConfig
) -> bool:
    """재관찰에서 고른 블록이 집기 전에 고른 블록과 같은 자리·같은 높이에 있는지 본다.

    [반환] 높이 차가 same_height_tol × h 미만이고, 위치를 견줄 수 있으면 xy 거리도
           same_xy_tol 이내일 때 True (D10 5.2 "그 xy 근처에 집기 전과 같은 높이(±h/2)의 윗면")
    [주의] A는 손가락 틈이 있는 블록 중 가장 높은 것, 같으면 바깥쪽을 고른다 (D08 4.2).
           놓친 블록이 제자리에 있으면 같은 블록이 다시 오므로 이 비교로 '그대로'를 안다.
           same_xy_tol_mm 이 null 이면 위치는 견주지 않고 높이만 본다 (제안).
    """
    if before.top_m is None or after.top_m is None:
        return False
    if abs(before.top_m - after.top_m) >= cfg.reobserve_same_height_tol * stack_height_m:
        return False
    tol = cfg.reobserve_same_xy_tol_m
    if tol is None or before.xy_m is None or after.xy_m is None:
        return True
    dx = before.xy_m[0] - after.xy_m[0]
    dy = before.xy_m[1] - after.xy_m[1]
    return (dx * dx + dy * dy) ** 0.5 <= tol


def judge_reobserve(
    *,
    before: SlotView,
    after: SlotView,
    stack_height_m: float,
    grip_state: int,
    cfg: TaskConfig,
) -> int:
    """자리 재관찰: 집기 전후의 개수와 고른 블록의 위치를 견준다 (D10 5.2, 판정 기준은 제안).

    Δn = 집기 전 count_estimate − 재관찰 count_estimate, h = 그 품목의 stack_height.
    [인자] before: 집기 전 자리 관찰, after: 집은 뒤 재관찰 (slot_view 의 답)
           stack_height_m: m (1x1·1x2는 0.025, 2x2는 0.050)
           grip_state: Pick 결과의 GripState.state (verified 가 false 면 UNKNOWN 이 온다)
    [반환] 0 통과(재고 −1) / 105 들다가 놓침(T1) / 203 모르는 낙하(T2)
             재관찰 개수가 비어 옴 (102·201)        : 빈손이면 203, 아니면 통과 (제안)
             Δn = 0, 집은 위치에 블록 그대로         : 105
             Δn = 1, 집은 위치가 비었거나 한 칸 낮아짐 : 빈손이면 203, 아니면 통과
             그 밖 (Δn ≥ 2, 개수가 늘어남, 개수는 같은데 블록이 다른 곳에 있음,
                   개수는 줄었는데 집은 위치의 블록은 그대로) : 203
    [주의] 위치를 견줄 수 없으면(same_xy_tol_mm 이 null) Δn = 1 일 때 집은 위치가 비었는지는
           따지지 않는다. 펼쳐 둔 블록은 높이가 같아 높이만으로는 알 수 없기 때문이다 (제안).
    """
    empty_hand = grip_state == GripStateValue.EMPTY
    if after.count is None or before.count is None:
        # 개수를 알 수 없다. 간격을 믿을 수 없을 때(UNKNOWN)도 통과시키고, 빈손이면
        # 끼운 직후 확인이 잡는다 (D06 4.2)
        return ResultCode.DROPPED_UNKNOWN if empty_hand else ResultCode.OK
    delta_n = before.count - after.count
    still_there = block_still_there(before, after, stack_height_m, cfg)
    if delta_n == 0:
        if still_there:
            return ResultCode.DROPPED_BACK_IN_SLOT  # 105: 들다가 집은 자리에 놓침
        return ResultCode.DROPPED_UNKNOWN  # 개수는 같은데 블록이 다른 곳·다른 높이에 있다
    if delta_n == 1:
        if still_there and cfg.reobserve_same_xy_tol_m is not None:
            return ResultCode.DROPPED_UNKNOWN  # 집은 블록은 그대로인데 다른 블록이 사라졌다
        if empty_hand:
            return ResultCode.DROPPED_UNKNOWN  # 203: 줄었는데 손에 없음
        return ResultCode.OK
    return ResultCode.DROPPED_UNKNOWN  # Δn ≥ 2 또는 개수가 늘어남


def holding_after_reobserve_drop(grip_state: int, verified: bool) -> bool:
    """재관찰 판정이 203(T2)일 때 그리퍼에 블록이 있다고 볼지 정한다 (제안).

    [호출] trees.py 의 재관찰 판정이 203을 냈을 때. 값은 OrderContext.holding 이 되어,
           관리자 버튼 뒤에 든 블록을 NG 트레이에 놓을지를 정한다
    [인자] grip_state: Pick 결과의 GripState.state, verified: GripState.verified
    [반환] verified 가 true 면 간격대로: HOLDING·ABNORMAL 은 True, EMPTY 는 False.
           verified 가 false 면 True (들고 있다고 본다)
    [주의] 203은 '자리 상태가 예상과 다르다'는 뜻일 뿐 손이 비었다는 뜻이 아니다 (블록 두 개가
           함께 들렸거나, 하나를 든 채 옆 블록을 쳐서 떨어뜨렸을 수 있다).
           믿을 수 없을 때 들고 있다고 보는 이유: 빈손으로 NG 트레이에 다녀오는 쪽이,
           블록을 든 채 다음 집기에서 그리퍼를 열어 자리에 떨어뜨리는 쪽보다 안전하다.
    """
    if not verified:
        return True
    return grip_state in (GripStateValue.HOLDING, GripStateValue.ABNORMAL)


# ---------------- 상자 꺼내기 (D10 3.3 BoxPickTree, D06 4.2) ----------------
#: 상자를 옮기는 중(Pick(SOURCE_BOX), Place(TARGET_JIG))에 오면 204로 바꾸는 코드 (D07 3절)
BOX_MOVE_TO_204 = (
    ResultCode.EMPTY_GRASP,
    ResultCode.GRASP_WIDTH_ABNORMAL,
    ResultCode.DROPPED_UNKNOWN,
)


def box_move_code(code: int) -> int:
    """상자를 집거나 놓는 액션의 결과 코드를 C가 쓸 코드로 바꾼다.

    [반환] 103, 104, 203 → 204 BOX_PROBLEM (K3). 다시 시도하지 않고 정지한다 (11/24 확정).
           그 밖(0, 202, 207, 208 등)은 그대로
    [주의] policy.decide 로 넘기지 않는다. 상자 꺼내기는 재시도하지 않는다 (D10 3.3).
    """
    return int(ResultCode.BOX_PROBLEM) if code in BOX_MOVE_TO_204 else int(code)


def box_locate_case(box_type: str) -> str:
    """상자 대기 자리의 LocateBox 가 204일 때 사례 번호를 정한다 (11/25 문강호 님 확인).

    [인자] box_type: 응답의 box_type
    [반환] 비어 있으면 "K1" (상자·마커 없음), 채워져 있으면 "K2" (마커와 2x2 구멍 수 불일치)
    """
    return "K2" if box_type else "K1"


def box_resume_step(halt_step: str) -> str:
    """상자 꺼내기에서 멈춘 뒤 RETRY 로 다시 시작할 단계를 정한다 (D10 6.3, 제안).

    [반환] box_locate·box_pick 에서 멈췄으면 box_locate (상자 대기 자리에서 다시 찾는다).
           box_place 에서 멈췄으면 box_place 의 확인(GoPose(BOX_VIEW) 와 LocateBox)부터.
           관리자가 상자를 대기 자리나 지그의 제자리에 놓은 뒤 누른다
    """
    return STEP_BOX_PLACE if halt_step == STEP_BOX_PLACE else STEP_BOX_LOCATE


def judge_transit(grip_state: int, verified: bool, held_code: int | None) -> int:
    """검사 지점 ② 이송 중간: GetGripState 와 CheckHeldBlock 결과로 판정한다.

    [인자] held_code: CheckHeldBlock 의 code. 웹캠 확인을 끄면(task.yaml use_webcam) None
    [반환] 0 통과 / 203 낙하(T3) / 106 다른 블록(T4) / 그 밖의 코드는 그대로 (예: 206)
    """
    if verified and grip_state in (GripStateValue.EMPTY, GripStateValue.ABNORMAL):
        return ResultCode.DROPPED_UNKNOWN  # ABNORMAL → 203 은 제안
    if held_code is None or held_code == ResultCode.OK:
        return ResultCode.OK
    if held_code == ResultCode.EMPTY_GRASP:
        return ResultCode.DROPPED_UNKNOWN  # 손에 블록이 보이지 않음 → T3 (제안)
    return held_code  # 106 HELD_BLOCK_MISMATCH, 206 NODE_TIMEOUT 등


def extra_block_flags(pose_count: int, graspable: Sequence[bool]) -> tuple[bool, ...]:
    """InspectBox 가 준 '남는 블록'마다 집을 수 있는지를 자세 개수에 맞춰 돌려준다.

    [인자] pose_count: extra_block_poses 의 길이
           graspable: extra_block_graspable (자세와 같은 순서여야 한다)
    [반환] 길이가 pose_count 인 튜플. 표시가 모자란 블록은 '집을 수 없음'으로 본다
           ('모르면 멈춤'). 표시가 더 많으면 남는 것은 버린다
    """
    flags = [bool(g) for g in graspable][:pose_count]
    return tuple(flags + [False] * (pose_count - len(flags)))


def first_graspable(flags: Sequence[bool]) -> int | None:
    """집을 수 있는 남는 블록 가운데 첫 번째의 순번을 돌려준다. 없으면 None.

    [주의] 여럿이면 첫 번째를 고른다 (제안). 어느 블록이 방금 놓친 것인지는 알 수 없다.
           다른 블록을 끼웠다면 끼운 직후 확인이 108로 잡아 다시 한다.
    """
    for index, ok in enumerate(flags):
        if ok:
            return index
    return None


def judge_post_insert(verdict: int, extra_graspable: Sequence[bool] = ()) -> int:
    """끼운 직후 확인: InspectBox([그 구멍])의 verdict 를 결과 코드로 바꾼다.

    [인자] verdict: 그 구멍의 HoleInspection.verdict
           extra_graspable: 같은 응답의 남는 블록마다 집을 수 있는지 (extra_block_flags).
                            남는 블록이 없으면 빈 값
    [반환] 0 / 107 덜 끼움(I1) / 108 다른 색·크기(Q1, Q2 — 제안)
           구멍이 비었으면(EMPTY) 떨어진 블록을 찾아 가른다 (D07 6.1, FR-310, 11/23 확정):
             109 집을 수 있는 블록이 있음 → 그 블록을 집어 같은 구멍에 다시 끼운다 (재시도)
             205 블록은 찾았지만 집을 수 없음 → 정지
             203 블록을 찾지 못함 → 정지
    [주의] 109는 재시도 코드라 시도가 남아 있을 때만 다시 끼운다. 시도를 다 썼으면
           decide() 가 정지로 가른다. 기록 코드로 109를 쓰는 것은 제안이다 (D07 6.1은
           다시 끼우는 동작만 정했다).
    """
    if verdict == Verdict.NOT_SEATED:
        return ResultCode.INSERT_NOT_SEATED
    if verdict == Verdict.EMPTY:
        if first_graspable(extra_graspable) is not None:
            return ResultCode.HOLE_EMPTY
        if len(extra_graspable) > 0:
            return ResultCode.EXTRA_BLOCK_ON_BOX
        return ResultCode.DROPPED_UNKNOWN
    if verdict in (Verdict.WRONG_COLOR, Verdict.WRONG_SIZE):
        return ResultCode.WRONG_BLOCK_IN_HOLE
    return ResultCode.OK


def judge_manual_check(verdict: int) -> int:
    """'확인 후 계속' 뒤 확인: 손으로 끼운 구멍의 verdict 를 결과 코드로 바꾼다.

    [호출] MANUAL_DONE 을 받은 뒤 InspectBox([그 구멍]) 의 응답으로 (D06 전이 10, 11/23 확정)
    [반환] 0 합격 → 그 구멍을 MANUAL 로 두고 다음 구멍으로
           107 덜 끼움 / 108 다른 색·크기 / 109 비어 있음 → 불합격, 버튼 창을 다시 연다
    [주의] 불합격이면 자동으로 재시도하지 않는다. 사람이 손댄 구멍이므로 관리자가 고른다.
           빈 구멍은 109로 본다. 관리자가 끼우지 않고 눌렀다는 것을 알기 때문이다.
           불합격 코드와 '자동 재시도 없음'은 제안이다 (D06 전이 10은 창을 다시 여는 것만 정했다).
    """
    if verdict == Verdict.OK:
        return ResultCode.OK
    if verdict == Verdict.NOT_SEATED:
        return ResultCode.INSERT_NOT_SEATED
    if verdict in (Verdict.WRONG_COLOR, Verdict.WRONG_SIZE):
        return ResultCode.WRONG_BLOCK_IN_HOLE
    if verdict == Verdict.EMPTY:
        return ResultCode.HOLE_EMPTY
    return ResultCode.DROPPED_UNKNOWN  # 모르는 verdict 는 정지 ('모르면 멈춤')


def empty_holes_explained(robot_empty_count: int, extra_count: int) -> bool:
    """06 품질검사: 로봇이 끼웠는데 빈 구멍들을, 상자 위의 남는 블록으로 설명할 수 있는지 본다.

    [인자] robot_empty_count: verdict 가 EMPTY 인 구멍 가운데 로봇이 끼운 구멍의 수
                              (손으로 끼운 MANUAL 구멍은 세지 않는다)
           extra_count: 상자 위에 남는 블록의 수 (InspectBox.extra_block_poses 의 길이)
    [반환] 빈 구멍이 있고, 남는 블록이 그 수만큼은 있으면 True (11/25 팀과 정함):
             남는 블록이 있음            → True  (블록이 구멍에서 빠져 상자 위에 있다)
             상자 위에 블록이 없음        → False (블록이 어디 있는지 모른다)
             빈 구멍이 남는 블록보다 많음 → False (못 찾은 블록이 있다)
    [주의] 어느 블록이 어느 구멍에서 빠졌는지는 따지지 않는다. 남는 블록은 모두 NG 트레이로
           옮기고, 빈 구멍은 보관 자리의 블록으로 다시 끼우기 때문이다 (D10 5.4의 2번).
    """
    return 0 < robot_empty_count <= extra_count


def judge_final_inspect(verdict: int, hole_status: int, empty_explained: bool = False) -> int:
    """06 품질검사: 구멍 하나의 verdict 를 결과 코드로 바꾼다.

    [인자] hole_status: 그 구멍의 HoleJob.status (order.HOLE_*)
           empty_explained: 로봇이 끼운 빈 구멍을 상자 위의 남는 블록으로 설명할 수 있는지
                            (empty_holes_explained 의 답. 이번 검사의 모든 구멍에 같은 값)
    [반환] 0 / 108 (Q1, Q2) / 107 (Q3) / 109 또는 203 (Q4)
    [주의] 109는 빈 이유를 C가 아는 구멍에만 쓴다: 손으로 끼운 구멍(MANUAL), 그리고 빠진
           블록이 상자 위에 보이는 구멍(empty_explained). 109는 07 복구에서 보관 자리의
           블록으로 다시 끼운다. 그 밖에 로봇이 끼운 구멍이 비어 있으면 원인을 모르는
           낙하이므로 203으로 정지한다. SKIPPED 는 판정과 복구에서 뺀다 (D10 5.4의 5번).
    """
    if verdict in (Verdict.OK, Verdict.SKIPPED):
        return ResultCode.OK
    if verdict in (Verdict.WRONG_COLOR, Verdict.WRONG_SIZE):
        return ResultCode.WRONG_BLOCK_IN_HOLE
    if verdict == Verdict.NOT_SEATED:
        return ResultCode.INSERT_NOT_SEATED
    if verdict == Verdict.EMPTY:
        if hole_status == HOLE_MANUAL or empty_explained:
            return ResultCode.HOLE_EMPTY
        return ResultCode.DROPPED_UNKNOWN
    return ResultCode.DROPPED_UNKNOWN  # 모르는 verdict 는 정지 ('모르면 멈춤')


def judge_inspection(holes: Sequence[tuple[int, int, int]], extra_count: int) -> dict[int, int]:
    """06 품질검사: InspectBox(전체) 한 번의 결과로 구멍마다 결과 코드를 정한다.

    [호출] trees.build_inspect_tree 가 응답을 받았을 때
    [인자] holes: 검사한 구멍마다 (구멍 번호, verdict, HoleJob.status)
           extra_count: 상자 위에 남는 블록의 수
    [반환] {구멍 번호: 결과 코드} (judge_final_inspect)
    [순서] 1) 로봇이 끼웠는데 빈 구멍을 센다 (손으로 끼운 MANUAL 구멍은 세지 않는다)
           2) 그 수와 남는 블록 수를 견줘, 빈 구멍을 109로 고칠지 203으로 멈출지 정한다
              (empty_holes_explained)
           3) 구멍마다 코드를 정한다
    """
    robot_empty = sum(
        1 for _, verdict, status in holes if verdict == Verdict.EMPTY and status != HOLE_MANUAL
    )
    explained = empty_holes_explained(robot_empty, extra_count)
    return {
        hole_index: int(judge_final_inspect(verdict, status, explained))
        for hole_index, verdict, status in holes
    }


# ---------------- 06 품질검사 뒤: 합격·07 복구·정지 (D06 4.3, FR-403) ----------------
def repair_rule(code: int) -> RetryRule | None:
    """07 복구에서 구멍 하나를 고치는 방법을 돌려준다.

    [인자] code: 06 검사가 그 구멍에 정한 결과 코드
    [반환] 108 (Q1·Q2): 구멍에서 빼서 NG 트레이에 놓고, 그 구멍을 05 순서로 다시
           107 (Q3)   : 구멍에서 빼서 바로 다시 끼움
           109 (Q4)   : 그 구멍을 05 순서로 다시 (자리에서 새로 집는다). 빠진 블록이 상자
                        위에 있으면 그 블록은 남는 블록으로 먼저 NG 트레이에 옮겨진다
           그 밖(2xx 등)은 None — 고치지 않는다
    """
    if code_group(code) != 1:
        return None
    return retry_rule(code, STEP_INSPECT)


@dataclass(frozen=True)
class RecoveryPlan:
    """plan_recovery()의 답: 06 품질검사 뒤에 할 일."""

    #: 0이 아니면 이 코드로 정지한다 (고치지 않는다)
    halt_code: int = 0
    #: 07 복구에서 NG 트레이로 치울 남는 블록의 순번 (extra_block_poses 의 순번, Q5).
    #: 구멍을 고치기 전에 먼저 치운다. 정지하거나 합격이면 비어 있다
    extras: tuple[int, ...] = field(default_factory=tuple)
    #: 07 복구에서 고칠 구멍 번호 (hole_index 순서). 정지하거나 합격이면 비어 있다
    holes: tuple[int, ...] = field(default_factory=tuple)

    @property  # @property: 괄호 없이 plan.passed 처럼 읽게 해 준다.
    def passed(self) -> bool:
        """합격인지 (정지도 아니고 치울 블록도 고칠 구멍도 없음)."""
        return self.halt_code == 0 and not self.holes and not self.extras


def plan_recovery(
    *,
    hole_codes: Mapping[int, int],
    extra_graspable: Sequence[bool],
    inspections_done: int,
    inspection_limit: int,
    recovery_attempts: int,
) -> RecoveryPlan:
    """06 품질검사 결과로 합격·07 복구·정지를 가른다. 상태를 바꾸지 않는다.

    [호출] node.py 가 InspectBox(전체) 응답을 받은 뒤, 그리고 06 정지 창의 RETRY 뒤
    [인자] hole_codes: {구멍 번호: 결과 코드} (judge_inspection 의 답)
           extra_graspable: 포장 위 남는 블록마다 집을 수 있는지 (extra_block_flags)
           inspections_done: 지금까지 한 06 검사 횟수 (이번 검사 포함)
           inspection_limit: 검사 한도 (task.yaml kit_inspections + 관리자 RETRY 로 더 준 횟수)
           recovery_attempts: task.yaml recovery_attempts
    [반환] RecoveryPlan
    [순서] 1) 고칠 수 없는 구멍(2xx)이 있으면 그 코드로 정지. 예: 로봇이 끼운 구멍이 비었는데
              상자 위의 남는 블록이 없거나 모자란 203
           2) 포장 위 남는 블록(Q5) 가운데 집을 수 없는 것이 하나라도 있으면 205로 정지.
              집을 수 있는 블록도 치우지 않는다 (상자 위 상태를 모르므로 로봇을 넣지 않는다, 제안)
           3) 불합격 구멍도 남는 블록도 없으면 합격
           4) 검사 한도를 다 썼으면 정지 (3번째 검사도 불합격, D06 4.3)
           5) 불합격 구멍이 있는데 recovery_attempts 가 0이면 07에서 고치지 않고 정지
           6) 그 밖에는 07 복구: 남는 블록을 모두 NG 트레이로 치우고, 불합격 구멍을
              고친 뒤 다시 검사한다. 고칠 구멍 목록은 hole_index 순서로 만들고
              (planner.repair_order), 고치는 차례는 끼우는 차례(rank)를 따른다
    [주의] 정지할 때의 코드는 불합격 코드 가운데 가장 큰 것이다 (2xx가 1xx보다 먼저다).
           남는 블록을 치운 뒤의 재검사도 검사 횟수에 센다. 남는 블록이 계속 보여도
           검사 한도에서 멈추게 하려는 것이다 (제안).
    """
    failing = {hole: int(code) for hole, code in hole_codes.items() if code != ResultCode.OK}
    extra_code = int(ResultCode.EXTRA_BLOCK_ON_BOX)
    # 1) 고칠 수 없는 구멍
    unrepairable = [code for code in failing.values() if repair_rule(code) is None]
    if unrepairable:
        return RecoveryPlan(halt_code=max(unrepairable))
    # 2) 집을 수 없는 남는 블록 (Q5)
    if not all(extra_graspable):
        return RecoveryPlan(halt_code=extra_code)
    # 3) 합격
    extras = tuple(range(len(extra_graspable)))
    if not failing and not extras:
        return RecoveryPlan()
    # 4) 검사 한도, 5) 07 시도 수. 남는 블록만 있으면 205, 불합격 구멍이 있으면 큰 코드로 정지
    worst = max(list(failing.values()) + ([extra_code] if extras else []))
    if inspections_done >= inspection_limit or (failing and recovery_attempts < 1):
        return RecoveryPlan(halt_code=worst)
    # 6) 07 복구
    return RecoveryPlan(extras=extras, holes=tuple(repair_order(list(failing))))


# ---------------- 예외 사례 번호 (D02 7절, D10 5.2) ----------------
# 셀 전체에 걸친 사례는 X1~X4 다 (D02 7절, 11/23 확정).
#: 단계와 관계없이 사례가 하나로 정해진 코드
_FIXED_CASES: dict[int, str] = {
    ResultCode.BLOCK_NOT_FOUND: "P3",
    ResultCode.BLOCK_NOT_GRASPABLE: "P4",
    ResultCode.EMPTY_GRASP: "P5",
    ResultCode.GRASP_WIDTH_ABNORMAL: "P6",
    ResultCode.DROPPED_BACK_IN_SLOT: "T1",
    ResultCode.HELD_BLOCK_MISMATCH: "T4",
    ResultCode.HOLE_EMPTY: "Q4",
    ResultCode.SLOT_STOCK_MISMATCH: "P2",
    ResultCode.EXTRA_BLOCK_ON_BOX: "Q5",
    ResultCode.NODE_TIMEOUT: "X1",
    ResultCode.ROBOT_FAULT: "X2",
    ResultCode.MOTION_FAILED: "X3",  # [설계서와의 차이] 1번
    ResultCode.SOFT_ESTOP: "X4",  # [설계서와의 차이] 2번
    ResultCode.OUT_OF_STOCK: "P1",
}

#: 단계에 따라 사례가 달라지는 코드. (코드, 단계) → 사례
_STEP_CASES: dict[tuple[int, str], str] = {
    (ResultCode.INSERT_NOT_SEATED, STEP_POST_INSERT_CHECK): "I1",
    # 끼운 직후 구멍이 비고 떨어진 블록을 찾은 경우는 D02 7절에 번호가 없다 (Q4는 06 검사)
    (ResultCode.HOLE_EMPTY, STEP_POST_INSERT_CHECK): "",
    # '확인 후 계속' 뒤 확인에서 빈 구멍: 06 검사의 Q4가 아니다
    (ResultCode.HOLE_EMPTY, STEP_MANUAL_CHECK): "",
    (ResultCode.INSERT_NOT_SEATED, STEP_INSPECT): "Q3",
    (ResultCode.PROTECTIVE_STOP, STEP_PICK): "P7",
    (ResultCode.PROTECTIVE_STOP, STEP_PLACE): "I2",
    (ResultCode.DROPPED_UNKNOWN, STEP_REOBSERVE): "T2",
    (ResultCode.DROPPED_UNKNOWN, STEP_TRANSIT_CHECK): "T3",
    (ResultCode.DROPPED_UNKNOWN, STEP_PLACE): "T5",
    (ResultCode.DROPPED_UNKNOWN, STEP_INSPECT): "Q4",
    (ResultCode.BOX_PROBLEM, STEP_INSPECT): "Q6",
}


#: 상자 꺼내기 단계의 204에 사례가 따로 정해지지 않았을 때 쓰는 값 (D10 5.2)
_BOX_STEP_CASES: dict[str, str] = {
    STEP_BOX_LOCATE: "K1",
    STEP_BOX_PICK: "K3",
    STEP_BOX_PLACE: "K3",
}


def case_id_for(code: int, step: str = "", verdict: int | None = None, box_case: str = "") -> str:
    """결과 코드와 단계로 예외 사례 번호를 찾는다.

    [호출] AttemptRecord.case_id, TaskEvent.case_id, OperatorPrompt.case_id 를 채울 때
    [인자] step: order.STEP_* (06 품질검사는 STEP_INSPECT). 모르면 ""
           verdict: 108일 때 색(Q1)과 크기(Q2)를 가르는 HoleInspection.verdict
           box_case: 상자 꺼내기 중의 204에 트리가 정해 둔 사례 (K1, K2, K3, T6). 없으면 ""
    [반환] "P5", "T3" 같은 번호. 사례가 없는 코드(0, 209 등)는 ""
    """
    if code == ResultCode.WRONG_BLOCK_IN_HOLE:
        return "Q2" if verdict == Verdict.WRONG_SIZE else "Q1"
    if (code, step) in _STEP_CASES:
        return _STEP_CASES[(code, step)]
    if code == ResultCode.BOX_PROBLEM:
        if step in BOX_STEPS:
            # 상자 꺼내기: 트리가 정해 둔 사례. 없으면 단계로 정한다 (D10 5.2)
            return box_case or _BOX_STEP_CASES[step]
        return "T6"  # 06 품질검사가 아니면 T6 (지그에서 확인할 때, 구멍 위)
    return _FIXED_CASES.get(code, "")
