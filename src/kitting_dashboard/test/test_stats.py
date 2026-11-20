"""
==============================================================================
test_stats.py
기록 화면 통계의 시험이다 (GT-7). 임시 SQLite 로 ROS 없이 돌아간다.

[사용] cd src/kitting_dashboard && python3 -m pytest test/test_stats.py -q
[근거] D11 8.3 (계산식, 자동 복구율 SQL), D11 10절 GT-7 (통계 값이 SQL로 직접 구한 값과
       같음), NFR-06
==============================================================================
"""

from conftest import attempt, make_report

from kitting_dashboard import db, stats

#: D11 8.3에 적힌 자동 복구율 SQL 그대로다 (기간 조건 없음). 화면 값과 견주는 기준이다.
SPEC_SQL = """
WITH h AS (
  SELECT a.order_id, a.hole_index, oh.status,
         MAX(a.code BETWEEN 100 AND 199) AS had_retry,
         MAX(COALESCE(a.operator_action, '') <> '') AS had_button
  FROM attempts a
  JOIN order_holes oh USING (order_id, hole_index)
  GROUP BY a.order_id, a.hole_index)
SELECT ROUND(100.0 * SUM(had_retry AND NOT had_button AND status = 'DONE')
             / NULLIF(SUM(had_retry), 0), 1) AS auto_recovery_pct
FROM h;
"""


def _fill(conn) -> None:
    """주문 세 건을 넣는다: 11/25 PARTIAL(예시), 11/26 COMPLETE, 11/26 ABORTED."""
    db.insert_order_report(conn, make_report("ORD-0007"))
    t = "2026-11-26T01:{:02d}:00.000000Z".format
    complete = make_report(
        "ORD-0008",
        result=0,
        result_name="COMPLETE",
        skipped_holes=[],
        started_at=t(0),
        finished_at=t(5),  # 300초
        attempts=[attempt(t(1), i, "x", 1, "inspect", 0) for i in range(9)],
    )
    db.insert_order_report(conn, complete)
    aborted = make_report(
        "ORD-0009",
        result=2,
        result_name="ABORTED",
        skipped_holes=[],
        started_at=t(10),
        finished_at=t(12),  # 120초
        attempts=[
            attempt(t(11), 0, "x", 1, "pick", 104, "P6"),
            attempt(t(11), 0, "x", 2, "pick", 202, "P7", "ABORT"),
        ],
    )
    db.insert_order_report(conn, aborted)


def test_gt7_stats_all_period(conn) -> None:
    """GT-7: 전체 기간의 성공률, 사이클 시간, 자동 복구율, 사례별 횟수."""
    _fill(conn)
    s = stats.compute_stats(conn)
    assert s["n_orders"] == 3
    assert s["by_result"] == {"COMPLETE": 1, "PARTIAL": 1, "ABORTED": 1, "FAILED": 0}
    assert s["success_rate_pct"] == 33.3  # COMPLETE 1 ÷ 전체 3
    assert s["avg_order_duration_s"] == 292.0  # (456 + 300 + 120) ÷ 3
    # 끼운 구멍: ORD-0007 은 8개(4번 건너뜀), ORD-0008 은 9개, ORD-0009 는 0개
    assert s["n_done_holes"] == 17
    assert s["avg_hole_duration_s"] == round(876 / 17, 1)
    # 1xx가 난 구멍 4개(0007의 1·2·5, 0009의 0) 가운데 버튼 없이 끝난 것 2개(0007의 1·5)
    assert (s["n_retry_holes"], s["n_auto_recovered"], s["auto_recovery_pct"]) == (4, 2, 50.0)
    assert s["case_counts"][0] == {"case_id": "P5", "count": 4}  # 많은 순서
    assert {c["case_id"] for c in s["case_counts"]} == {"P5", "T3", "I1", "P6", "P7"}


def test_gt7_auto_recovery_equals_spec_sql(conn) -> None:
    """GT-7: 화면의 자동 복구율이 D11 8.3의 SQL로 직접 구한 값과 같다."""
    _fill(conn)
    direct = conn.execute(SPEC_SQL).fetchone()["auto_recovery_pct"]
    assert stats.compute_stats(conn)["auto_recovery_pct"] == direct == 50.0


def test_gt7_period_filter(conn) -> None:
    """기간을 고르면 그 안에 시작한 주문만 센다 ('오늘'은 한국 시간의 하루)."""
    _fill(conn)
    # 한국 시간 2026-11-26 하루 = UTC 11/25 15:00 ~ 11/26 15:00
    s = stats.compute_stats(conn, "2026-11-25T15:00:00.000000Z", "2026-11-26T15:00:00.000000Z")
    assert s["n_orders"] == 2 and s["success_rate_pct"] == 50.0
    assert (s["n_retry_holes"], s["n_auto_recovered"], s["auto_recovery_pct"]) == (1, 0, 0.0)
    assert [c["case_id"] for c in s["case_counts"]] == ["P6", "P7"]


def test_empty_database_gives_none_not_zero(conn) -> None:
    """주문이 없으면 나눌 수 없는 값은 0이 아니라 None 이다 (화면은 "-" 로 보인다)."""
    s = stats.compute_stats(conn)
    assert s["n_orders"] == 0 and s["case_counts"] == []
    assert s["success_rate_pct"] is None and s["avg_order_duration_s"] is None
    assert s["avg_hole_duration_s"] is None and s["auto_recovery_pct"] is None
    assert (s["n_retry_holes"], s["n_auto_recovered"]) == (0, 0)
