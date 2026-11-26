"""
==============================================================================
report.py
시도 기록(AttemptRecord)을 쌓고, 주문이 끝날 때 보고서 내용을 만든다.

C는 주문 하나가 끝날 때 OrderReport 하나를 /task/order_report 로 발행한다.
파일과 SQLite 저장은 D의 kitting_recorder가 맡고, C는 내용만 만든다
(D06 7절, 11/18 확정). 이 파일은 내용을 순수 Python 객체로 만들고,
메시지로 바꾸는 일은 node.py 가 한다.

[근거] D10 8.1, D07 5.2 (AttemptRecord, OrderReport), FR-105, FR-601
[설계서와의 차이] AttemptRecord 를 메시지가 아닌 같은 필드의 dataclass 로 둔다
    (ROS 없이 시험하기 위해). stamp 는 초(float, ROS 시간)다.
==============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from kitting_task_manager.codes import ReportResult

# ---------------- HoleTree 단계 → AttemptRecord.stage (D10 8.1 표, 제안) ----------------
#: AttemptRecord.stage 에 쓸 수 있는 값 (D07 5.2)
STAGE_DETECT = "detect"
STAGE_PICK = "pick"
STAGE_TRANSIT_CHECK = "transit_check"
STAGE_PLACE = "place"
STAGE_INSPECT = "inspect"
#: 05 처음의 상자 꺼내기. 이 기록의 hole_index 는 -1 이다 (D10 8.1, D07 5.2, 제안)
STAGE_BOX_PICK = "box_pick"

#: 단계 이름(TaskState.step) → 기록용 stage. 단계 이름은 order.py 의 STEP_* 와 같다.
STEP_TO_STAGE = {
    "box_locate": STAGE_BOX_PICK,
    "box_pick": STAGE_BOX_PICK,
    "box_place": STAGE_BOX_PICK,
    "observe_slot": STAGE_DETECT,
    "pick": STAGE_PICK,
    "reobserve": STAGE_PICK,
    "reinsert": STAGE_PICK,  # 떨어진 블록 다시 집기 (D10 8.1)
    "transit_check": STAGE_TRANSIT_CHECK,
    "place": STAGE_PLACE,
    "post_insert_check": STAGE_INSPECT,
    "inspect": STAGE_INSPECT,
    "manual_check": STAGE_INSPECT,  # '확인 후 계속' 뒤 로봇의 구멍 확인 (제안)
}


def stage_for(step: str) -> str:
    """HoleTree 단계 이름을 AttemptRecord.stage 값으로 바꾼다.

    [예외] 표에 없는 단계면 KeyError (단계 이름 오타를 일찍 잡기 위해)
    """
    return STEP_TO_STAGE[step]


@dataclass
class AttemptRecord:
    """시도 한 번의 기록. 필드는 msg/AttemptRecord.msg 와 같다."""

    #: 시도가 끝난 시각 (s, ROS 시간)
    stamp: float
    #: 구멍 번호. 구멍에 속하지 않으면 -1
    hole_index: int
    item_code: str
    #: 그 구멍의 시도 번호 (1부터). 06 검사 기록은 kit_inspections 값
    attempt: int
    #: STAGE_* 가운데 하나
    stage: str
    #: ResultCode. 성공한 시도는 0
    code: int
    #: 예외 사례 번호 "P5", "T3" ... 없으면 ""
    case_id: str = ""
    #: 이 시도 뒤 관리자가 누른 버튼. 누르지 않았으면 ""
    operator_action: str = ""


@dataclass
class ReportData:
    """보고서 하나의 내용. 필드는 msg/OrderReport.msg 와 같다."""

    order_id: str
    box_type: str
    #: SubmitOrder로 받은 (hole_index, item_code) 그대로
    items: list[tuple[int, str]]
    #: ReportResult 값
    result: int
    skipped_holes: list[int]
    manual_holes: list[int]
    #: SubmitOrder를 받은 시각 (s)
    started_at: float
    #: 보고서를 발행하기 직전 시각 (s)
    finished_at: float
    attempts: list[AttemptRecord] = field(default_factory=list)


def decide_result(
    *, aborted: bool, failed_after_manual: bool, skipped_holes: Sequence[int]
) -> ReportResult:
    """OrderReport.result 를 고른다. 위에서부터 처음 맞는 것이다 (D10 8.1).

    [인자] 인자 목록의 * 는 '뒤의 인자는 이름을 붙여 넘겨야 한다'는 뜻이다.
           bool 여러 개의 순서를 헷갈리지 않게 하려고 썼다.
    [반환] 1) ABORT로 끝났으면 ABORTED (11/18 확정)
           2) 06에서 MANUAL_DONE 뒤 검사도 불합격이면 FAILED (제안)
           3) 건너뛴 구멍이 있으면 PARTIAL (11/18 확정)
           4) 나머지는 COMPLETE. 수동 처리 구멍이 있어도 COMPLETE (제안)
    """
    if aborted:
        return ReportResult.ABORTED
    if failed_after_manual:
        return ReportResult.FAILED
    if skipped_holes:
        return ReportResult.PARTIAL
    return ReportResult.COMPLETE


def build_report(ctx, finished_at: float) -> ReportData:
    """OrderContext 에서 보고서 내용을 만든다.

    [호출] node.py 가 phase 8(기록)에서 /task/order_report 를 발행하기 직전에
    [인자] ctx: order.OrderContext (서로 import 하지 않으려고 형식은 적지 않았다)
           finished_at: 지금 시각 (s, ROS 시간)
    """
    return ReportData(
        order_id=ctx.order_id,
        box_type=ctx.box_type,
        items=[(j.hole_index, j.item_code) for j in ctx.holes],
        result=int(
            decide_result(
                aborted=ctx.aborted,
                failed_after_manual=ctx.failed_after_manual,
                skipped_holes=ctx.skipped_holes,
            )
        ),
        skipped_holes=list(ctx.skipped_holes),
        manual_holes=list(ctx.manual_holes),
        started_at=ctx.started_at,
        finished_at=finished_at,
        attempts=list(ctx.attempts),
    )
