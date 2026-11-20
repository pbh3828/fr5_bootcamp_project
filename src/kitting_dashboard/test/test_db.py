"""
==============================================================================
test_db.py
SQLite 표 다섯 개의 저장과 조회 시험이다 (DT-1). 임시 파일로 ROS 없이 돌아간다.

[사용] cd src/kitting_dashboard && python3 -m pytest test/test_db.py -q
[근거] D10 8.3 (표와 규칙), D06 7.3, D11 8.1·8.2, D10 10절 DT-1
[주의] DT-1의 본 시험은 launch_testing 으로 같은 보고서를 두 번 발행하는 것이다.
       여기서는 그 가운데 ROS 가 필요 없는 부분(저장 함수)만 확인한다.
==============================================================================
"""

import sqlite3

import pytest
from conftest import attempt, make_report

from kitting_dashboard import db


def _slot(slot_id, measured_at, count=3, level="OK", source="scan"):
    """재고표의 자리 하나 (convert.slot_stock_to_dict 와 같은 모양에서 쓰는 키만)."""
    return {
        "slot_id": slot_id,
        "item_code": "1x1_yellow",
        "count": count,
        "level_name": level,
        "measured_at": measured_at,
        "source": source,
    }


def _event(stamp, level, text, order_id="ORD-0007", code=0, case_id=""):
    """이벤트 하나 (convert.task_event_to_dict 와 같은 모양에서 쓰는 키만)."""
    return {
        "stamp": stamp,
        "level_name": level,
        "order_id": order_id,
        "code": code,
        "case_id": case_id,
        "text": text,
    }


# ---------------- 표 (D10 8.3) ----------------
def test_schema_has_five_tables_with_spec_columns(conn) -> None:
    """D10 8.3: 표 다섯 개와 열 이름이 설계서와 같다."""
    columns = {
        "orders": "order_id box_type result started_at finished_at n_attempts",
        "order_holes": "order_id hole_index item_code status inspect_code",
        "attempts": (
            "id order_id stamp hole_index item_code attempt stage code case_id operator_action"
        ),
        "events": "id stamp order_id level code case_id text",
        "inventory_log": "id stamp slot_id item_code count level source full_scan",
    }
    for table, expected in columns.items():
        names = [row["name"] for row in conn.execute(f"PRAGMA table_info({table})")]
        assert names == expected.split(), table


# ---------------- DT-1 보고서 저장 ----------------
def test_dt1_same_report_twice_is_saved_once(conn, report) -> None:
    """DT-1: 같은 order_id 를 두 번 받아도 한 번만 저장한다 (INSERT OR IGNORE)."""
    assert db.insert_order_report(conn, report) is True
    assert db.insert_order_report(conn, report) is False
    count = lambda table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: E731
    assert count("orders") == 1
    assert count("order_holes") == 9
    assert count("attempts") == len(report["attempts"]) == 14


def test_dt1_times_are_stored_in_utc(conn, report) -> None:
    """DT-1: 시각은 UTC 문자열로 저장한다 (한국 시간 14:02 가 아니라 05:02)."""
    db.insert_order_report(conn, report)
    row = conn.execute("SELECT * FROM orders").fetchone()
    assert row["started_at"] == "2026-11-25T05:02:11.000000Z"
    assert row["finished_at"].endswith("Z") and row["result"] == "PARTIAL"
    assert row["n_attempts"] == 14
    stamp = conn.execute("SELECT stamp FROM attempts ORDER BY id LIMIT 1").fetchone()[0]
    assert stamp == "2026-11-25T05:02:40.000000Z"


def test_hole_status_rule(report) -> None:
    """D10 8.3: status 는 skipped, manual, 마지막 inspect 기록으로 정한다."""
    report["manual_holes"] = [3]
    rows = {r["hole_index"]: r for r in db.hole_rows(report)}
    assert rows[4]["status"] == "SKIPPED" and rows[4]["inspect_code"] is None
    assert rows[3]["status"] == "MANUAL"
    assert rows[0]["status"] == "DONE" and rows[0]["inspect_code"] == 0
    # 구멍 5: inspect 가 107 이었다가 마지막에 0 → 마지막 기록을 따른다
    assert rows[5]["status"] == "DONE" and rows[5]["inspect_code"] == 0


def test_hole_status_failed_cases() -> None:
    """마지막 inspect 가 불합격이거나, 중단된 주문에서 끝내지 못한 구멍은 FAILED 다."""
    t = "2026-11-25T05:03:00.000000Z"
    report = make_report(
        result=2,
        result_name="ABORTED",
        skipped_holes=[],
        attempts=[
            attempt(t, 0, "2x2_red", 1, "inspect", 0),
            attempt(t, 1, "1x2_purple", 1, "inspect", 108, "Q1"),
            attempt(t, 2, "1x2_orange", 1, "pick", 0),  # 집기만 하고 중단
        ],
    )
    rows = {r["hole_index"]: r["status"] for r in db.hole_rows(report)}
    assert rows[0] == "DONE"
    assert rows[1] == "FAILED"  # 마지막 검사 불합격
    assert rows[2] == "FAILED"  # 중단된 주문, 검사 기록 없음
    assert rows[8] == "FAILED"  # 시도조차 못 한 구멍


def test_hole_status_without_post_insert_check() -> None:
    """끼운 직후 확인을 꺼서 inspect 기록이 없으면 마지막 시도의 code 로 정한다 (제안)."""
    t = "2026-11-25T05:03:00.000000Z"
    report = make_report(
        result=0,
        result_name="COMPLETE",
        skipped_holes=[],
        attempts=[attempt(t, 0, "2x2_red", 1, "place", 0)],
    )
    assert db.hole_rows(report)[0]["status"] == "DONE"


# ---------------- 이벤트 ----------------
def test_events_insert_and_filter(conn) -> None:
    """events 표: 넣은 대로 읽히고, 등급·사례·주문·개수로 걸러진다 (D11 5.3, 8.2)."""
    db.insert_event(conn, _event("2026-11-25T05:02:15.000000Z", "INFO", "순서: 구멍 0, 1, 2"))
    db.insert_event(
        conn, _event("2026-11-25T05:03:05.000000Z", "WARN", "빈손", code=103, case_id="P5")
    )
    db.insert_event(
        conn, _event("2026-11-25T05:06:00.000000Z", "HALT", "놓침", code=203, case_id="T3")
    )
    db.insert_event(
        conn, _event("2026-11-25T05:07:00.000000Z", "CRITICAL", "재고 위험", order_id="")
    )

    everything = db.query_events(conn)
    assert [e["level"] for e in everything] == ["CRITICAL", "HALT", "WARN", "INFO"]  # 새 것부터
    assert [e["level"] for e in db.query_events(conn, "WARN")] == ["CRITICAL", "HALT", "WARN"]
    assert [e["case_id"] for e in db.query_events(conn, case_id="T3")] == ["T3"]
    assert len(db.query_events(conn, order_id="ORD-0007")) == 3
    assert len(db.query_events(conn, limit=2)) == 2
    in_range = db.query_events(
        conn, None, "2026-11-25T05:03:00.000000Z", "2026-11-25T05:06:00.000000Z"
    )
    assert [e["text"] for e in in_range] == ["빈손"]  # from 은 포함, to 는 제외
    with pytest.raises(ValueError):
        db.query_events(conn, "FATAL")


def test_event_without_stamp_is_rejected(conn) -> None:
    """시각이 없는 이벤트는 넣지 않는다 (stamp 는 NOT NULL)."""
    with pytest.raises(ValueError):
        db.insert_event(conn, _event("", "INFO", "시각 없음"))


# ---------------- 재고 ----------------
def test_inventory_only_changed_slots_are_logged(conn) -> None:
    """D10 8.3: inventory_log 는 measured_at 이 바뀐 자리만 한 행씩 넣는다."""
    last: dict[str, str] = {}
    t1, t2 = "2026-11-25T05:30:00.000000Z", "2026-11-25T05:35:00.000000Z"
    scan = {
        "full_scan": True,
        "slots": [_slot("S1", t1), _slot("S2", t1), _slot("S5", "", level="UNKNOWN")],
    }
    assert db.insert_inventory(conn, scan, last) == 2  # 잰 적 없는 S5 는 넣지 않는다
    assert db.insert_inventory(conn, scan, last) == 0  # 같은 재고표가 다시 와도 0행
    pick = {
        "full_scan": False,
        "slots": [_slot("S1", t1), _slot("S2", t2, 2, "WARN", "pick_minus_one")],
    }
    assert db.insert_inventory(conn, pick, last) == 1  # 집은 S2 만
    rows = conn.execute("SELECT * FROM inventory_log ORDER BY id").fetchall()
    assert [(r["slot_id"], r["full_scan"], r["source"]) for r in rows] == [
        ("S1", 1, "scan"),
        ("S2", 1, "scan"),
        ("S2", 0, "pick_minus_one"),
    ]
    # 노드를 다시 켰을 때: 표에서 마지막 시각을 읽으면 같은 관찰을 또 넣지 않는다
    restored = db.load_last_measured(conn)
    assert restored == {"S1": t1, "S2": t2}
    assert db.insert_inventory(conn, pick, restored) == 0


def test_inventory_unknown_count_is_null(conn) -> None:
    """개수를 모르는 자리(UNKNOWN)는 count 를 NULL 로 넣는다 (제안)."""
    inv = {"full_scan": True, "slots": [_slot("S5", "2026-11-25T05:30:00.000000Z", 0, "UNKNOWN")]}
    db.insert_inventory(conn, inv, {})
    row = conn.execute("SELECT count, level FROM inventory_log").fetchone()
    assert row["count"] is None and row["level"] == "UNKNOWN"


# ---------------- 조회와 읽기 전용 ----------------
def test_query_orders_and_detail(conn, report) -> None:
    """D11 8.1: 목록에 걸린 시간, 시도 수, 관리자 버튼 수가 있고 날짜와 결과로 걸러진다."""
    db.insert_order_report(conn, report)
    later = make_report(
        "ORD-0008",
        result=0,
        result_name="COMPLETE",
        skipped_holes=[],
        manual_holes=[1],
        started_at="2026-11-26T01:00:00.000000Z",
        finished_at="2026-11-26T01:05:00.000000Z",
        attempts=[],
    )
    db.insert_order_report(conn, later)

    orders = db.query_orders(conn)
    assert [o["order_id"] for o in orders] == ["ORD-0008", "ORD-0007"]  # 새 것부터
    old = orders[1]
    assert (old["duration_s"], old["n_attempts"], old["n_buttons"]) == (456.0, 14, 2)
    assert orders[0]["n_manual"] == 1
    assert [o["order_id"] for o in db.query_orders(conn, result="partial")] == ["ORD-0007"]
    day = db.query_orders(conn, "2026-11-25T15:00:00.000000Z", "2026-11-26T15:00:00.000000Z")
    assert [o["order_id"] for o in day] == ["ORD-0008"]

    detail = db.query_order_detail(conn, "ORD-0007")
    assert len(detail["holes"]) == 9 and len(detail["attempts"]) == 14
    assert detail["holes"][4]["status"] == "SKIPPED"
    assert db.query_order_detail(conn, "ORD-9999") is None


def test_read_only_connection_cannot_write(tmp_path, report) -> None:
    """D11 2.1: 대시보드는 읽기 전용으로 연다. 그 연결로는 쓸 수 없다."""
    path = tmp_path / "kitting.db"
    writer = db.connect_rw(path)
    db.insert_order_report(writer, report)
    writer.close()

    reader = db.connect_ro(path)
    assert len(db.query_orders(reader)) == 1
    with pytest.raises(sqlite3.OperationalError):
        reader.execute("DELETE FROM orders")
    reader.close()
    with pytest.raises(sqlite3.OperationalError):
        db.connect_ro(tmp_path / "none.db").execute("SELECT 1 FROM orders")
