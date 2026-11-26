"""
==============================================================================
order.py
주문 하나를 처리하는 동안 들고 다니는 데이터(OrderContext, HoleJob)를 정의한다.

행동 트리는 OrderContext 하나를 블랙보드에 두고 읽고 쓴다. 여기에는 계산이
없고 데이터 모양만 있다. 판단은 policy.py, 순서는 planner.py 가 맡는다.

[근거] D10 3.2 (주문 데이터), FR-105
[설계서와의 차이]
    1) started_at 은 ROS Time 대신 초(float, ROS 시간)로 둔다. 이 파일이 ROS 없이
       시험되도록 하기 위해서다. 메시지로 바꾸는 일은 node.py 가 한다.
    2) target 은 HoleTarget 메시지를 그대로 담으므로 형식을 Any 로 적었다.
    3) 단계 이름 "manual_check"(STEP_MANUAL_CHECK)를 더했다. '확인 후 계속' 뒤 로봇의 구멍
       확인이며 TaskState.step 에 그대로 나간다 (제안).
    4) HoleJob 에 07 복구용 필드 recovery_base, repair_code 를 더했다 (제안).
==============================================================================
"""

from __future__ import annotations

# field(default_factory=list): 객체마다 새 빈 리스트를 만들어 준다.
# (기본값을 [] 로 쓰면 모든 객체가 같은 리스트를 함께 써서 버그가 난다)
from dataclasses import dataclass, field
from typing import Any

from kitting_task_manager.codes import HoleStatus
from kitting_task_manager.report import AttemptRecord

# ---------------- 구멍 상태 (D10 3.2 HoleJob.status, D07 5.2 hole_status) ----------------
# 값은 TaskState.msg 의 HOLE_* 숫자와 같다 (codes.HoleStatus). /task/state 에 그대로 싣는다.
#: 아직 시작하지 않음 (0)
HOLE_PENDING = HoleStatus.PENDING
#: 지금 작업 중 (1)
HOLE_ACTIVE = HoleStatus.ACTIVE
#: 로봇이 끼우고 확인까지 끝냄 (2)
HOLE_DONE = HoleStatus.DONE
#: '다음으로 건너뛰기'로 건너뜀 → 검사 제외, 결과 PARTIAL (3)
HOLE_SKIPPED = HoleStatus.SKIPPED
#: 관리자가 손으로 끼움 ('확인 후 계속') (4)
HOLE_MANUAL = HoleStatus.MANUAL
#: 끝내지 못함 (주문 중단, 검사 불합격인 채 종료) (5)
HOLE_FAILED = HoleStatus.FAILED

#: '처리가 끝난' 구멍의 상태. 이 상태의 구멍은 다시 작업하지 않는다
HOLE_FINISHED = (HOLE_DONE, HOLE_SKIPPED, HOLE_MANUAL)

# ---------------- HoleTree 단계 이름 (D10 3.3) ----------------
#: TaskState.step 에 그대로 쓰는 이름이다. AttemptRecord.stage 로는 report.py 가 바꾼다.
STEP_OBSERVE_SLOT = "observe_slot"  # GoPose(SLOT_VIEW_Sn) → DetectBlock
STEP_PICK = "pick"  # Pick(SOURCE_SLOT) → 검사 지점 ①
STEP_REOBSERVE = "reobserve"  # DetectBlock → 재고 갱신
STEP_TRANSIT_CHECK = "transit_check"  # GoPose(TRANSIT|WEBCAM_CHECK) → 검사 지점 ②
STEP_PLACE = "place"  # Place(TARGET_HOLE) → 검사 지점 ③
STEP_POST_INSERT_CHECK = "post_insert_check"  # GoPose(BOX_VIEW) → InspectBox([그 구멍])
#: 끼운 직후 확인에서 구멍이 비었을 때, 상자 위에 떨어진 블록을 다시 집는 단계 (D10 3.3).
#: Pick(SOURCE_POSE). 이어서 place 로 같은 구멍에 끼운다
STEP_REINSERT = "reinsert"
#: 06 품질검사 (구멍 트리 밖, OrderTree의 Inspect 단계)
STEP_INSPECT = "inspect"
#: '확인 후 계속' 뒤 손으로 끼운 구멍을 로봇이 확인하는 단계 (구멍 트리 밖, D06 전이 10)
#: GoPose(BOX_VIEW) → InspectBox([그 구멍]). 단계 이름은 제안이다
STEP_MANUAL_CHECK = "manual_check"

# ---------------- 상자 꺼내기와 전체 보기의 단계 이름 (D10 3.3) ----------------
#: phase 5의 처음에 온다. 이때 TaskState.current_hole 은 -1 이다 (D07 5.2)
STEP_BOX_LOCATE = "box_locate"  # GoPose(BOX_STAGE_VIEW) → LocateBox(주문한 종류)
STEP_BOX_PICK = "box_pick"  # Pick(SOURCE_BOX)
STEP_BOX_PLACE = "box_place"  # Place(TARGET_JIG) → GoPose(BOX_VIEW) → LocateBox
#: 주문마다 한 번 하는 높은 곳 전체 보기. 이름은 제안이다 (D07에 없음, 11/25 문강호 님과 정함)
STEP_OVERVIEW = "overview"  # GoPose(SHELF_VIEW_ALL) → EstimateStock(전체)

#: BoxPickTree 의 단계
BOX_STEPS = (STEP_BOX_LOCATE, STEP_BOX_PICK, STEP_BOX_PLACE)

#: HoleTree 의 단계 순서. 재시도는 이 가운데 한 단계부터 다시 시작한다 (D10 5.3)
HOLE_STEPS = (
    STEP_OBSERVE_SLOT,
    STEP_PICK,
    STEP_REOBSERVE,
    STEP_TRANSIT_CHECK,
    STEP_PLACE,
    STEP_POST_INSERT_CHECK,
)


@dataclass
class HoleJob:
    """구멍 하나에 대한 작업. 주문의 구멍 수만큼 만든다."""

    #: 구멍 번호 (0부터). 끼우는 순서와 같다 (FR-307)
    hole_index: int
    #: "1x1" | "1x2" | "2x2" (boxes.yaml)
    hole_size: str
    #: 끼울 품목 코드. 예: "1x2_purple"
    item_code: str
    #: 그 품목을 집을 자리 (products.yaml에서 찾음)
    slot_id: str
    #: 구멍 위치(HoleTarget 메시지). 04 순서 계획이 cell.yaml box_jig 와 구멍 표로 계산해
    #: 채우고, 상자를 지그에 놓은 뒤 잰 LocateBox 결과로 바꾼다 (D10 4.2)
    target: Any | None = None
    #: 끼우는 차례. planner.py가 정한다. 정하기 전에는 -1
    rank: int = -1
    #: 지금까지 시도 수. 첫 시도가 1 (D10 5.1). 3xx 보충 대기는 세지 않는다
    attempt: int = 0
    #: 관리자 RETRY 뒤의 시도 한도: RETRY 를 받은 때의 attempt + 1. 한 번만 더 시도하고
    #: 실패하면 바로 버튼 창으로 돌아가게 한다 (D06 5.1). RETRY 를 받은 적이 없으면 None.
    #: 07 복구를 시작할 때 None 으로 되돌린다 (그때부터는 recovery_base 를 기준으로 센다)
    retry_limit: int | None = None
    #: 07 복구를 시작할 때의 attempt 값. 05에서는 None.
    #: None 이 아니면 시도 한도를 recovery_base + task.yaml recovery_attempts 로 센다 (D06 4.3)
    recovery_base: int | None = None
    #: 07 복구에서 이 구멍을 고쳐야 하는 이유 (06 검사가 정한 결과 코드 107·108·109).
    #: 고칠 것이 없거나 고치기 시작했으면 0
    repair_code: int = 0
    #: HOLE_* 가운데 하나 (codes.HoleStatus 숫자)
    status: int = HOLE_PENDING
    #: 마지막 HoleInspection.verdict. 아직 검사하지 않았으면 None
    verdict: int | None = None


@dataclass
class OrderContext:
    """주문 하나의 진행 상태. SubmitOrder 수락부터 보고서 발행까지 산다."""

    #: 주문 번호. 예: "ORD-0007" (D10 3.1)
    order_id: str
    #: "BASIC" | "PREMIUM"
    box_type: str
    #: hole_index 순서의 구멍 작업 목록
    holes: list[HoleJob]
    #: SubmitOrder를 받은 시각 (s, ROS 시간). OrderReport.started_at 이 된다
    started_at: float
    #: 지금 단계 0~8 (D02 4절). 수락된 주문은 4(순서 계획)부터 시작한다
    phase: int = 4
    #: 06 품질검사를 한 횟수. task.yaml kit_inspections(3)까지 (D10 5.4)
    kit_inspections: int = 0
    #: 관리자 RETRY로 더 허용한 06 검사 횟수 (D10 6.3)
    extra_kit_inspections: int = 0
    #: 그리퍼에 블록이 있다고 보는지. Pick 성공이면 True, Place 성공·빈손 판정이면 False
    holding: bool = False
    #: 그리퍼가 상자를 들고 있다고 보는지 (Pick(SOURCE_BOX) 성공 ~ Place(TARGET_JIG) 성공).
    #: 블록과 달리 NG 트레이에 내려놓지 않는다. 멈추면 관리자가 내려놓는다 (11/25 임현진 님 답)
    holding_box: bool = False
    #: 정지할 때 적어 두는, 다시 시작할 단계 이름 (D10 6.4)
    resume_step: str = ""
    #: 지금까지의 시도 기록. 보고서에 그대로 들어간다 (D10 8.1)
    attempts: list[AttemptRecord] = field(default_factory=list)
    #: ABORT로 끝났는지 (보고서 결과 ABORTED)
    aborted: bool = False
    #: 06에서 MANUAL_DONE 뒤 검사도 불합격인 채 끝났는지 (보고서 결과 FAILED, 제안)
    failed_after_manual: bool = False
    #: 이 주문에서 연 버튼 창 수. prompt_id(ORD-0007-P2)의 번호에 쓴다 (D10 6.1)
    prompt_count: int = 0

    def job(self, hole_index: int) -> HoleJob:
        """구멍 번호로 작업을 찾는다.

        [예외] 없는 번호면 KeyError
        """
        for job in self.holes:
            if job.hole_index == hole_index:
                return job
        raise KeyError(f"구멍 {hole_index}는 주문 {self.order_id}에 없습니다")

    @property  # @property: 괄호 없이 ctx.skipped_holes 처럼 값처럼 읽게 해 준다.
    def skipped_holes(self) -> list[int]:
        """'다음으로 건너뛰기'로 건너뛴 구멍 번호 목록 (OrderReport.skipped_holes)."""
        return [j.hole_index for j in self.holes if j.status == HOLE_SKIPPED]

    @property
    def manual_holes(self) -> list[int]:
        """관리자가 손으로 끼운 구멍 번호 목록 (OrderReport.manual_holes)."""
        return [j.hole_index for j in self.holes if j.status == HOLE_MANUAL]

    def hole_status_list(self) -> list[int]:
        """TaskState.hole_status 에 넣을 구멍별 상태를 만든다 (D07 5.2, 11/23 확정).

        [호출] node.py 가 /task/state 를 발행할 때
        [반환] hole_index 순서의 HoleStatus 숫자. 길이는 구멍 수(total_holes)와 같다.
               주문을 수락한 때부터 채운다 (그때는 모두 PENDING)
        """
        return [int(job.status) for job in sorted(self.holes, key=lambda j: j.hole_index)]

    @property
    def done_holes(self) -> int:
        """처리가 끝난 구멍 수 (TaskState.done_holes). 건너뜀과 수동도 '끝난 것'으로 센다."""
        return sum(1 for j in self.holes if j.status in HOLE_FINISHED)

    def fail_unfinished(self) -> list[int]:
        """끝내지 못한 구멍을 모두 FAILED 로 바꾼다.

        [호출] 주문 중단(ABORT)을 받았을 때 (D06 전이 11·18)
        [반환] FAILED 로 바꾼 구멍 번호 목록 (hole_index 순서)
        [주의] DONE·SKIPPED·MANUAL 인 구멍은 그대로 둔다.
        """
        failed: list[int] = []
        for job in self.holes:
            if job.status not in HOLE_FINISHED and job.status != HOLE_FAILED:
                job.status = HOLE_FAILED
                failed.append(job.hole_index)
        return sorted(failed)
