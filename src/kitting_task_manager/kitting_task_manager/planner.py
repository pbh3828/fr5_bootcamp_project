"""
==============================================================================
planner.py
04 순서 계획: 구멍을 끼우는 차례(rank)를 정한다.

같은 주문이면 항상 같은 순서가 나온다. 순서는 hole_index 그대로다. 모든 블록
윗면이 바닥에서 50 mm로 같아 키 큰 블록을 마지막에 둘 필요가 없고, 끼울 때
손가락 끝과 카메라가 먼저 끼운 블록에 닿지 않기 때문이다 (D12 6.1).

[호출] tree 의 PlanOrder 행동 (LocateBox 뒤, CheckReach 앞)
[근거] D10 4절, D06 4.4, FR-307 (제안), 시험 PT-2
[설계서와의 차이] CheckReach 에 넘길 목표 모으기(D10 4.2의 3번)는 아직 만들지 않았다.
    cell.yaml 실측값과 B의 목표 정의(블록 중심인지 윗면인지, D09 7절)가 필요하다.
==============================================================================
"""

from __future__ import annotations

import math
from typing import Sequence

from kitting_task_manager.order import HOLE_DONE, HOLE_MANUAL, HOLE_SKIPPED, HoleJob


def plan_order(holes: Sequence[HoleJob]) -> list[HoleJob]:
    """구멍마다 rank를 매기고 끼울 차례대로 돌려준다.

    [반환] rank 순서로 정렬한 새 리스트. 각 HoleJob.rank 가 채워진다
    [주의] 재시도, '다음으로 건너뛰기', '확인 후 계속', 보충 완료 뒤에도 rank는 바꾸지 않는다
           (D10 4.3).
           그래서 이 함수는 주문마다 한 번만 부른다.
    """
    for job in holes:
        job.rank = job.hole_index  # 정렬 키는 hole_index 하나 (D10 4.1)
    # sorted(..., key=...): 원래 리스트는 그대로 두고 정렬한 새 리스트를 만든다.
    return sorted(holes, key=lambda job: job.rank)


def remaining_jobs(holes: Sequence[HoleJob]) -> list[HoleJob]:
    """아직 끝나지 않은 구멍을 rank 순서로 돌려준다.

    [호출] OrderTree 가 다음에 할 구멍을 고를 때
    """
    finished = (HOLE_DONE, HOLE_SKIPPED, HOLE_MANUAL)
    return sorted((j for j in holes if j.status not in finished), key=lambda job: job.rank)


def repair_order(hole_indexes: Sequence[int]) -> list[int]:
    """06 품질검사에서 고칠 구멍이 여럿일 때의 순서: hole_index 순서 (D10 4.3)."""
    return sorted(hole_indexes)


def order_text(holes: Sequence[HoleJob]) -> str:
    """정한 순서를 INFO 이벤트용 한 줄로 만든다. 예: "순서: 구멍 0, 1, 2" (D10 8.2)."""
    ranked = sorted(holes, key=lambda job: job.rank)
    return "순서: 구멍 " + ", ".join(str(job.hole_index) for job in ranked)


# TODO(C): collect_reach_targets(ctx, cfg) — CheckReach 에 한 번에 넘길 목표 목록 (D10 4.2의 3번)
#   넣을 것: 1) 구멍 위치 (HoleJob.target)
#            2) 쓰는 자리마다 맨 아래 블록과 최대 단수일 때의 맨 위 블록 위치
#            3) NG 트레이 위치
#   막힌 것: cell.yaml slots·ng_tray 실측값(null), 목표가 블록 중심인지 윗면인지 B와 확인 (D09 7절)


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
