"""
==============================================================================
stats.py
기록 화면의 통계 네 가지(성공률, 사이클 시간, 자동 복구율, 사례별 횟수)를 SQL로 구한다.

값은 모두 SQLite 표에서 바로 계산한다. 화면에 보이는 값과 QA Sheet(D15)에 적으려고
SQL로 직접 구한 값이 같아야 하기 때문이다 (시험 GT-7).

[사용] conn = db.connect_ro(path);  data = stats.compute_stats(conn, time_from, time_to)
[근거] D11 8.3 (계산식과 자동 복구율 SQL), D10 8.3, FR-605(선택), NFR-06, 시험 GT-7
[설계서와의 차이]
    1) D11 8.3의 자동 복구율 SQL에 기간 조건(orders.started_at)만 더했다.
    2) '사례별 횟수'는 attempts 표에서 실패한 시도(code <> 0, case_id 있음)를 센다.
       D11은 표를 정하지 않았다. events 표로 세면 같은 실패가 WARN 과 HALT 로 두 번
       잡힐 수 있어 attempts 를 골랐다 (제안).
    3) '끼운 구멍 수'는 status 가 DONE 인 구멍 수로 본다 (수동·건너뜀·실패는 뺀다, 제안).
==============================================================================
"""

from __future__ import annotations

import sqlite3
from typing import Any

from kitting_dashboard import db
from kitting_dashboard.timeutil import duration_s

# ---------------- 자동 복구율 (D11 8.3, NFR-06) ----------------
#: 1xx가 한 번 이상 난 구멍 가운데 관리자 버튼 없이 끝난(DONE) 비율이다.
#: {where} 자리에 기간 조건이 들어간다. 나머지는 D11 8.3의 SQL과 같다.
#: [주의] SQLite 에서 비교식(a BETWEEN x AND y, a <> '')의 값은 0 또는 1 이라 MAX, SUM 에
#:        바로 넣을 수 있다.
AUTO_RECOVERY_SQL = """
WITH h AS (
  SELECT a.order_id, a.hole_index, oh.status,
         MAX(a.code BETWEEN 100 AND 199) AS had_retry,
         MAX(COALESCE(a.operator_action, '') <> '') AS had_button
  FROM attempts a
  JOIN order_holes oh USING (order_id, hole_index)
  JOIN orders o ON o.order_id = a.order_id
  {where}
  GROUP BY a.order_id, a.hole_index)
SELECT ROUND(100.0 * SUM(had_retry AND NOT had_button AND status = 'DONE')
             / NULLIF(SUM(had_retry), 0), 1) AS auto_recovery_pct,
       COALESCE(SUM(had_retry), 0) AS n_retry_holes,
       COALESCE(SUM(had_retry AND NOT had_button AND status = 'DONE'), 0) AS n_auto_recovered
FROM h
"""


def compute_stats(
    conn: sqlite3.Connection, time_from: str | None = None, time_to: str | None = None
) -> dict[str, Any]:
    """기간 안의 주문으로 통계를 구한다 (GET /api/stats).

    [인자] time_from, time_to: orders.started_at 기준 기간 (UTC 문자열, from <= t < to).
           None 이면 제한 없음 ('전체')
    [반환] {
        n_orders: 전체 주문 수,
        by_result: {"COMPLETE": n, "PARTIAL": n, "ABORTED": n, "FAILED": n},
        success_rate_pct: COMPLETE ÷ 전체 × 100 (주문이 없으면 None),
        avg_order_duration_s: 주문 평균 걸린 시간 (없으면 None),
        avg_hole_duration_s: 걸린 시간 합 ÷ 끼운 구멍 수 (없으면 None),
        n_done_holes: 끼운 구멍 수,
        auto_recovery_pct: 자동 복구율 (1xx가 난 구멍이 없으면 None),
        n_retry_holes: 1xx가 한 번 이상 난 구멍 수 (분모),
        n_auto_recovered: 그 가운데 버튼 없이 끝난 구멍 수 (분자),
        case_counts: [{"case_id": "P5", "count": 3}, ...] 많은 순서
      }
    [주의] 나눌 수 없는 값은 0이 아니라 None 이다. 화면은 "-" 로 보인다.
    """
    # time_filter, where_clause 는 db.py 의 조회 함수와 같은 조각을 쓴다 (기간 뜻이 어긋나지 않게).
    parts, args = db.time_filter("o.started_at", time_from, time_to)
    where = db.where_clause(parts)

    # ---------------- 1) 성공률과 사이클 시간 ----------------
    orders = conn.execute(
        "SELECT o.order_id, o.result, o.started_at, o.finished_at FROM orders o" + where, args
    ).fetchall()
    n_orders = len(orders)
    by_result = {"COMPLETE": 0, "PARTIAL": 0, "ABORTED": 0, "FAILED": 0}
    total_s = 0.0
    for row in orders:
        by_result[row["result"]] = by_result.get(row["result"], 0) + 1
        total_s += duration_s(row["started_at"], row["finished_at"])
    n_done_holes = conn.execute(
        "SELECT COUNT(*) FROM order_holes h JOIN orders o ON o.order_id = h.order_id"
        + db.where_clause([*parts, "h.status = 'DONE'"]),
        args,
    ).fetchone()[0]

    # ---------------- 2) 자동 복구율 (D11 8.3 SQL) ----------------
    recovery = conn.execute(AUTO_RECOVERY_SQL.format(where=where), args).fetchone()

    # ---------------- 3) 사례별 횟수 ----------------
    cases = conn.execute(
        "SELECT a.case_id AS case_id, COUNT(*) AS count FROM attempts a "
        "JOIN orders o ON o.order_id = a.order_id"
        + db.where_clause([*parts, "a.code <> 0", "COALESCE(a.case_id, '') <> ''"])
        + " GROUP BY a.case_id ORDER BY count DESC, a.case_id",
        args,
    ).fetchall()

    return {
        "n_orders": n_orders,
        "by_result": by_result,
        "success_rate_pct": (
            round(100.0 * by_result["COMPLETE"] / n_orders, 1) if n_orders else None
        ),
        "avg_order_duration_s": round(total_s / n_orders, 1) if n_orders else None,
        "avg_hole_duration_s": round(total_s / n_done_holes, 1) if n_done_holes else None,
        "n_done_holes": n_done_holes,
        "auto_recovery_pct": recovery["auto_recovery_pct"],
        "n_retry_holes": recovery["n_retry_holes"],
        "n_auto_recovered": recovery["n_auto_recovered"],
        "case_counts": [dict(row) for row in cases],
    }
