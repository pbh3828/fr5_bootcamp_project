"""record 페이지 기록 읽기 시험 (record_store.py, /api/records, 12-03 추가). 로봇·ROS 는 쓰지 않는다."""
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from kitting_dashboard.record_store import RecordStore, to_kst
from kitting_dashboard.server import create_app

# kitting_recorder database.py 와 같은 표 (이 시험에 필요한 열만)
SCHEMA = """
CREATE TABLE orders (order_id TEXT PRIMARY KEY, box_type TEXT, result TEXT, started_at TEXT,
                     finished_at TEXT, n_attempts INTEGER);
CREATE TABLE order_holes (order_id TEXT, hole_index INTEGER, item_code TEXT, status TEXT,
                          inspect_code INTEGER);
CREATE TABLE attempts (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT, stamp TEXT,
                       hole_index INTEGER, item_code TEXT, attempt INTEGER, stage TEXT,
                       code INTEGER, case_id TEXT, operator_action TEXT);
CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, stamp TEXT, order_id TEXT, level TEXT,
                     code INTEGER, case_id TEXT, text TEXT);
"""
IMAGES = """CREATE TABLE images (id INTEGER PRIMARY KEY AUTOINCREMENT, stamp TEXT, order_id TEXT,
                                 hole_index INTEGER, reason TEXT, code INTEGER, case_id TEXT,
                                 source TEXT, path TEXT);"""


def make_db(folder: Path, with_images: bool = True) -> None:
    connection = sqlite3.connect(folder / "kitting.db")
    connection.executescript(SCHEMA + (IMAGES if with_images else ""))
    day = "2026-12-02T10:"
    connection.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?)", [
        ("ORD-0005", "PREMIUM", "COMPLETE", day + "06:00.000Z", day + "13:05.000Z", 3),
        ("ORD-0007", "PREMIUM", "ABORTED", day + "23:20.000Z", day + "26:00.000Z", 1),
    ])
    connection.executemany("INSERT INTO order_holes VALUES (?, ?, ?, ?, ?)", [
        ("ORD-0005", 1, "1x1_yellow", "DONE", None), ("ORD-0005", 2, "1x1_purple", "DONE", None),
        ("ORD-0007", 1, "1x1_yellow", "FAILED", None),
    ])
    connection.executemany(
        "INSERT INTO attempts (order_id, stamp, hole_index, item_code, attempt, stage, code,"
        " case_id, operator_action) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [
            ("ORD-0005", day + "07:00.000Z", 1, "1x1_yellow", 1, "pick", 102, "P4", ""),
            ("ORD-0005", day + "08:00.000Z", 1, "1x1_yellow", 2, "place", 0, "", ""),
            ("ORD-0005", day + "09:00.000Z", 2, "1x1_purple", 1, "place", 0, "", ""),
        ])
    connection.execute(
        "INSERT INTO events (stamp, order_id, level, code, case_id, text)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (day + "07:00.000Z", "ORD-0005", "WARN", 102, "P4", "구멍 1: 재시도 2/3"))
    if with_images:
        connection.execute(
            "INSERT INTO images (stamp, order_id, hole_index, reason, code, case_id, source, path)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (day + "07:00.000Z", "ORD-0005", 1, "fail", 102, "P4", "webcam",
             "images/2026-12-02/ORD-0005_190700_fail_102_webcam.jpg"))
        image = folder / "images/2026-12-02/ORD-0005_190700_fail_102_webcam.jpg"
        image.parent.mkdir(parents=True)
        image.write_bytes(b"\xff\xd8 test")
    report = folder / "reports/2026-12-02/ORD-0005.json"
    report.parent.mkdir(parents=True)
    report.write_text("{}", encoding="utf-8")
    report.with_suffix(".csv").write_text("time_kst\n", encoding="utf-8")
    connection.commit()
    connection.close()


def test_missing_database_is_not_created(tmp_path: Path) -> None:
    store = RecordStore(tmp_path)
    assert store.orders()["ready"] is False
    assert not (tmp_path / "kitting.db").exists()  # 읽기만 하고 만들지 않는다


def test_orders_and_detail(tmp_path: Path) -> None:
    make_db(tmp_path)
    store = RecordStore(tmp_path, {"1x1_yellow": "살코기 참치"})
    data = store.orders()
    # 최근 주문부터
    assert [order["order_id"] for order in data["orders"]] == ["ORD-0007", "ORD-0005"]
    first = data["orders"][1]
    assert first["holes_done"] == 2 and first["failed_attempts"] == 1 and first["n_images"] == 1
    assert first["duration_s"] == 425.0 and first["started_kst"] == "2026-12-02 19:06:00"
    assert data["summary"]["by_result"] == {"COMPLETE": 1, "ABORTED": 1}
    detail = store.order_detail("ORD-0005")
    assert detail["holes"][0]["display_name"] == "살코기 참치"
    assert detail["images"][0]["url"].startswith("/api/record-images/images/2026-12-02/")
    assert store.order_detail("ORD-9999")["found"] is False
    assert detail["reports"] == {
        "json": "/api/record-reports/2026-12-02/ORD-0005.json",
        "csv": "/api/record-reports/2026-12-02/ORD-0005.csv",
    }
    assert store.order_detail("ORD-0007")["reports"] == {}  # 보고서 파일이 없는 주문


def test_statistics_and_recent_errors(tmp_path: Path) -> None:
    """성공률, 자동 복구율(D11 SQL), 최근 경고·정지 (FR-605)."""
    make_db(tmp_path)
    data = RecordStore(tmp_path).orders()
    summary = data["summary"]
    assert summary["success_pct"] == 50.0  # 2건 중 COMPLETE 1건
    # 구멍 1: 102 재시도 뒤 버튼 없이 DONE → 재시도 구멍 1개 중 1개 = 100 %
    assert summary["auto_recovery_pct"] == 100.0 and summary["retried_holes"] == 1
    assert [row["code"] for row in data["recent_errors"]] == [102]


def test_old_database_without_images(tmp_path: Path) -> None:
    make_db(tmp_path, with_images=False)
    store = RecordStore(tmp_path)
    assert store.orders()["orders"][1]["n_images"] == 0
    assert store.order_detail("ORD-0005")["images"] == []


def test_image_file_stays_inside_images(tmp_path: Path) -> None:
    make_db(tmp_path)
    store = RecordStore(tmp_path)
    assert store.image_file("images/2026-12-02/ORD-0005_190700_fail_102_webcam.jpg") is not None
    assert store.image_file("kitting.db") is None
    assert store.image_file("images/../kitting.db") is None
    assert store.image_file("images/2026-12-02/없는파일.jpg") is None


def test_record_api(tmp_path: Path) -> None:
    make_db(tmp_path)
    with TestClient(create_app(enable_ros=False, records=RecordStore(tmp_path))) as client:
        assert client.get("/api/records").json()["summary"]["orders"] == 2
        assert client.get("/api/records/ORD-0005").json()["found"] is True
        path = "images/2026-12-02/ORD-0005_190700_fail_102_webcam.jpg"
        image = client.get("/api/record-images/" + path)
        assert image.status_code == 200 and image.headers["content-type"] == "image/jpeg"
        assert client.get("/api/record-images/kitting.db").status_code == 404
        report = client.get("/api/record-reports/2026-12-02/ORD-0005.csv")
        assert report.status_code == 200 and "attachment" in report.headers["content-disposition"]
        assert client.get("/api/record-reports/../kitting.db").status_code == 404
        assert client.get("/record.html").status_code == 200


def test_to_kst() -> None:
    assert to_kst("2026-12-03T09:20:05.000Z") == "2026-12-03 18:20:05"
    assert to_kst("") == "" and to_kst("이상한 값") == "이상한 값"
