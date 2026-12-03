"""
==============================================================================
planner.py
04 순서 계획: 구멍을 끼우는 차례(rank)를 정한다.

같은 주문이면 항상 같은 순서가 나온다. 순서는 크기가 작은 것부터다
(1x1 → 1x2 → 2x2). 같은 크기 안에서는 hole_index 순서다. 모든 블록 윗면이 바닥에서
50 mm로 같아, 어느 순서로 넣어도 끼울 때 손가락 끝과 카메라가 먼저 끼운 블록에
닿지 않는다 (D12 6.1).
[이력] 12-01 박준영 시나리오 변경: hole_index 순서 → 크기가 작은 것부터 큰 것 순서

[호출] tree 의 PlanOrder 행동과 CheckReach 요청 만들기 (04 순서 계획. 상자는 보지 않는다)
[근거] D10 4절, D06 4.4, FR-307 (제안), 시험 PT-2
[설계서와의 차이] CheckReach 에 넘길 목표(D10 4.2의 3번) 가운데 보관 자리는 '자리 중심의
    블록 윗면' 한 점만 만든다 (slot_reach_point, 제안). D10은 '자리 안 네 귀퉁이의 블록
    위치'와 '관찰 자세'를 적었지만, cell.yaml 에 자리의 크기가 없어 귀퉁이를 계산할 수 없고,
    관찰 자세는 관절 자세라 CheckReach 의 targets(위치, D09 7.2)로 넘길 방법이 문서에 없다.
    끼우는 순서가 D10 4.1(hole_index 순서)과 다르다. 12-01 시나리오 변경으로 크기가 작은
    것부터 넣는다 (plan_order).
==============================================================================
"""

from __future__ import annotations

import math
from typing import Sequence

from kitting_task_manager.order import HOLE_DONE, HOLE_MANUAL, HOLE_SKIPPED, HoleJob


#: 끼우는 차례를 정할 때의 크기 순서. 숫자가 작을수록 먼저 끼운다 (12-01 시나리오 변경)
SIZE_ORDER = {"1x1": 0, "1x2": 1, "2x2": 2}


def plan_order(holes: Sequence[HoleJob]) -> list[HoleJob]:
    """구멍마다 rank를 매기고 끼울 차례대로 돌려준다.

    [반환] rank 순서로 정렬한 새 리스트. 각 HoleJob.rank 가 0부터 차례로 채워진다
    [순서] 크기가 작은 것부터 (1x1 → 1x2 → 2x2), 같은 크기 안에서는 hole_index 순서.
           구멍 번호(hole_index)는 바꾸지 않는다. 바뀌는 것은 끼우는 차례(rank)뿐이다
    [주의] 재시도, '다음으로 건너뛰기', '확인 후 계속', 보충 완료 뒤에도 rank는 바꾸지 않는다
           (D10 4.3).
           그래서 이 함수는 주문마다 한 번만 부른다.
    [이력] 12-01 박준영 시나리오 변경: rank = hole_index → 크기가 작은 것부터 큰 것 순서
    """
    # sorted(..., key=...): 원래 리스트는 그대로 두고 정렬한 새 리스트를 만든다.
    # 정렬 키는 (크기 순서, hole_index) 두 값이다.
    ranked = sorted(holes, key=lambda job: (SIZE_ORDER[job.hole_size], job.hole_index))
    for rank, job in enumerate(ranked):
        job.rank = rank
    return ranked


def remaining_jobs(holes: Sequence[HoleJob]) -> list[HoleJob]:
    """아직 끝나지 않은 구멍을 rank 순서로 돌려준다.

    [호출] OrderTree 가 다음에 할 구멍을 고를 때
    """
    finished = (HOLE_DONE, HOLE_SKIPPED, HOLE_MANUAL)
    return sorted((j for j in holes if j.status not in finished), key=lambda job: job.rank)


def repair_order(hole_indexes: Sequence[int]) -> list[int]:
    """06 품질검사에서 고칠 구멍이 여럿일 때 구멍 번호를 나열하는 순서: hole_index 순서 (D10 4.3).

    [주의] 이벤트 문구에 적는 순서다. 실제로 고치는 차례는 끼우는 차례(rank)를 따른다
           (node.py 의 _next_hole 이 remaining_jobs 로 고른다).
    """
    return sorted(hole_indexes)


def order_text(holes: Sequence[HoleJob]) -> str:
    """정한 순서를 INFO 이벤트용 한 줄로 만든다. 예: "순서: 구멍 6, 7, 2, 0" (D10 8.2)."""
    ranked = sorted(holes, key=lambda job: job.rank)
    return "순서: 구멍 " + ", ".join(str(job.hole_index) for job in ranked)


def slot_reach_point(
    center_xy_m: tuple[float | None, float | None],
    floor_z_m: float | None,
    block_height_m: float,
) -> tuple[float, float, float] | None:
    """보관 자리 하나에서 CheckReach 에 넘길 위치를 만든다 (D10 4.2의 3번, 위치 선택은 제안).

    [호출] 04 순서 계획이 CheckReach 요청을 만들 때, 주문이 쓰는 자리마다
    [인자] center_xy_m: 자리 중심 (cell.yaml slots.<자리>.center_xy_m)
           floor_z_m: 자리 바닥 높이 (cell.yaml slots.<자리>.floor_z_m)
           block_height_m: 그 자리 품목의 블록 높이 (products.yaml stack_height_mm)
    [반환] (x, y, z) m, base_link: 자리 중심에 놓인 블록의 윗면 중심.
           세 값 가운데 하나라도 아직 재지 않았으면(None) None — 그 자리는 목표에 넣지 않는다
    [주의] 윗면을 넘기는 것은 Pick 의 top_pose(블록 윗면 중심)와 같은 기준으로 맞춘 것이다.
           D09 7.2는 '블록 중심 또는 구멍 중심'이라고만 적었다.
    """
    x, y = center_xy_m
    if x is None or y is None or floor_z_m is None:
        return None
    return float(x), float(y), float(floor_z_m) + float(block_height_m)


def ng_tray_reach_point(
    center_xy_m: tuple[float | None, float | None], floor_z_m: float | None
) -> tuple[float, float, float] | None:
    """NG 트레이에서 CheckReach 에 넘길 위치를 만든다 (D10 4.2의 3번).

    [인자] center_xy_m, floor_z_m: cell.yaml ng_tray. 놓는 점은 이 한 곳이다 (D12 7.2)
    [반환] (x, y, z) m, base_link: 트레이 바닥 중심. 아직 재지 않았으면 None
    """
    x, y = center_xy_m
    if x is None or y is None or floor_z_m is None:
        return None
    return float(x), float(y), float(floor_z_m)


def hole_position(
    box_xyz_m: tuple[float, float, float],
    box_yaw_rad: float,
    hole_xy_m: tuple[float, float],
    z_above_m: float = 0.0,
) -> tuple[float, float, float]:
    """상자의 기준 자세와 구멍 표의 xy 로 구멍 중심의 base_link 위치를 계산한다 (D10 4.2의 1번).

    [호출] 04 순서 계획: 상자를 보지 않고 cell.yaml box_jig 와 boxes.yaml 구멍 표로 목표를 정한다
    [인자] box_xyz_m: 상자 좌표 원점(상자 안 마커 중심)의 위치 (m, base_link)
           box_yaw_rad: 상자가 놓인 방향 (rad). 상자 x축(긴 변을 따라 1x1 쪽)의 base_link 각도
           hole_xy_m: 상자 좌표의 구멍 중심 (m, boxes.yaml xy_mm)
           z_above_m: 원점(마커 면)에서 구멍 높이 기준까지 (m). 가이드 벽 높이를 넣는다
                      (HoleTarget.pose 는 구멍 중심이고 높이는 가이드 벽 윗면이다, D07 5.1)
    [반환] (x, y, z) (m, base_link)
    """
    cos_a, sin_a = math.cos(box_yaw_rad), math.sin(box_yaw_rad)
    x = box_xyz_m[0] + cos_a * hole_xy_m[0] - sin_a * hole_xy_m[1]
    y = box_xyz_m[1] + sin_a * hole_xy_m[0] + cos_a * hole_xy_m[1]
    return (x, y, box_xyz_m[2] + z_above_m)
