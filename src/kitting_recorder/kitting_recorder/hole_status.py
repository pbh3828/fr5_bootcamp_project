"""
==============================================================================
hole_status.py (주문 보고서의 시도 기록으로 구멍별 최종 상태를 정한다)

- node.py 의 _on_order_report 가 주문의 구멍마다 hole_status() 를 부른다.
- 결과는 SQLite order_holes 표의 한 줄이 된다 (status, inspect_code).
- ROS 없이 pytest 로 시험할 수 있도록 node.py 에서 떼어 냈다 (12-03 추가).

[순서] 위에서부터 처음 맞는 것으로 정한다.
       1) '다음으로 건너뛰기'로 건너뛴 구멍이면 SKIPPED
       2) 관리자가 손으로 끼운 구멍('확인 후 계속')이면 MANUAL
       3) 그 구멍에 검사 기록(stage inspect)이 있으면, 마지막 검사 코드가 0 일 때 DONE, 아니면 FAILED
       4) 검사 기록이 없고 그 구멍의 마지막 시도가 놓기(stage place) 성공(code 0)이면 DONE.
          시연 모드(task.yaml demo_mode: true)는 06 품질검사 없이 놓기로 구멍을 끝내기 때문이다
       5) 나머지는 FAILED. 주문 중단으로 시작하지 못한 구멍도 여기에 든다
          (kitting_task_manager order.py 의 HOLE_FAILED "끝내지 못함" 과 같은 뜻)
[주의] 보통 모드에서는 구멍 트리의 마지막 단계가 post_insert_check 라 성공 기록의 stage 가
       inspect 다. 그래서 4) 는 시연 모드에서만 쓰인다.
       stage 값은 kitting_task_manager report.py 의 STEP_TO_STAGE 와 같다.
[설계서와의 차이]
  * 처음 구현(11-27)은 3) 만 보아서, 시연 주문은 결과가 COMPLETE 인데도 구멍이 모두 FAILED 로
    저장되었다. 4) 를 더해 고쳤다 (12-03).

[이름 풀이]
  attempts      시도 기록 목록. OrderReport.attempts 를 사전(dict) 목록으로 바꾼 것
  inspect_code  그 구멍의 마지막 검사 결과 코드. 검사 기록이 없으면 None (SQLite 에서는 NULL)
  skipped       '다음으로 건너뛰기'로 건너뛴 구멍 번호 모음 (OrderReport.skipped_holes)
  manual        관리자가 손으로 끼운 구멍 번호 모음 (OrderReport.manual_holes)
==============================================================================
"""

from __future__ import annotations

from typing import Any, Iterable

# ---------------- 구멍 상태 이름 (order_holes.status 값) ----------------
#: 로봇이 끼우고 확인까지 끝냄 (시연 모드는 놓기 성공까지)
STATUS_DONE = "DONE"
#: 끝내지 못함 (검사 불합격, 주문 중단)
STATUS_FAILED = "FAILED"
#: '다음으로 건너뛰기'로 건너뜀
STATUS_SKIPPED = "SKIPPED"
#: 관리자가 손으로 끼움
STATUS_MANUAL = "MANUAL"

# ---------------- 시도 기록의 stage 값 (kitting_task_manager report.py 와 같게) ----------------
#: 구멍 확인·06 품질검사·손으로 끼운 블록 확인
STAGE_INSPECT = "inspect"
#: 구멍에 놓기
STAGE_PLACE = "place"


def hole_status(
    hole_index: int,
    item_code: str,
    attempts: Iterable[dict[str, Any]],
    skipped: set[int],
    manual: set[int],
) -> dict[str, Any]:
    """구멍 하나의 최종 상태를 정해 order_holes 한 줄로 돌려준다.

    [호출] node.py KittingRecorder._on_order_report (주문 보고서를 받을 때 구멍마다)
    [인자] attempts: 주문 전체의 시도 기록. 시도가 끝난 순서대로 들어 있어야 한다
                     (OrderReport.attempts 가 그 순서다)
    [반환] {"hole_index", "item_code", "status", "inspect_code"}
    """
    # 1) 이 구멍의 시도만 고른다. 순서는 그대로 둔다 (마지막 줄 = 마지막 시도)
    rows = [row for row in attempts if row["hole_index"] == hole_index]
    inspections = [row for row in rows if row["stage"] == STAGE_INSPECT]
    inspect_code = inspections[-1]["code"] if inspections else None

    # 2) 모듈 머리말 [순서] 의 1) ~ 5)
    if hole_index in skipped:
        status = STATUS_SKIPPED
    elif hole_index in manual:
        status = STATUS_MANUAL
    elif inspections:
        status = STATUS_DONE if inspect_code == 0 else STATUS_FAILED
    elif rows and rows[-1]["stage"] == STAGE_PLACE and rows[-1]["code"] == 0:
        status = STATUS_DONE  # 시연 모드: 06 검사 없이 놓기 성공으로 끝난 구멍
    else:
        status = STATUS_FAILED

    return {
        "hole_index": hole_index,
        "item_code": item_code,
        "status": status,
        "inspect_code": inspect_code,
    }
