from pathlib import Path

from kitting_recorder.database import RecorderDatabase


def test_schema_and_duplicate_order(tmp_path: Path) -> None:
    database = RecorderDatabase(tmp_path / "kitting.db")
    order = {
        "order_id": "ORD-0001",
        "box_type": "BASIC",
        "result": "COMPLETE",
        "started_at": "2026-11-25T05:00:00.000Z",
        "finished_at": "2026-11-25T05:01:00.000Z",
        "n_attempts": 1,
    }
    holes = [
        {
            "hole_index": 0,
            "item_code": "1x1_red",
            "status": "DONE",
            "inspect_code": 0,
        }
    ]
    attempts = [
        {
            "stamp": "2026-11-25T05:00:30.000Z",
            "hole_index": 0,
            "item_code": "1x1_red",
            "attempt": 1,
            "stage": "inspect",
            "code": 0,
        }
    ]

    assert database.save_order(order, holes, attempts) is True
    assert database.save_order(order, holes, attempts) is False
    assert database.connection.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 1
    assert database.connection.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 1
    database.close()


def test_inventory_ignores_same_measurement(tmp_path: Path) -> None:
    database = RecorderDatabase(tmp_path / "kitting.db")
    row = {
        "stamp": "2026-11-25T05:00:00.000Z",
        "slot_id": "S1",
        "item_code": "1x1_red",
        "count": 4,
        "level": "OK",
        "source": "scan",
        "full_scan": True,
    }
    assert database.save_inventory([row]) == 1
    assert database.save_inventory([row]) == 0
    database.close()


def test_images_table_and_old_database(tmp_path: Path) -> None:
    """12-03 추가: images 표. 예전 kitting.db 를 다시 열어도 표가 더해진다."""
    path = tmp_path / "kitting.db"
    old = RecorderDatabase(path)
    old.connection.execute("DROP TABLE images")  # images 표가 없던 예전 DB 흉내
    old.connection.commit()
    old.close()

    database = RecorderDatabase(path)
    row = {
        "stamp": "2026-12-03T09:20:05.000Z",
        "order_id": "ORD-0005",
        "hole_index": 3,
        "reason": "fail",
        "code": 102,
        "case_id": "P2",
        "source": "webcam",
        "path": "images/2026-12-03/ORD-0005_182005_fail_102_webcam.jpg",
    }
    database.save_image(row)
    database.save_image({**row, "order_id": "ORD-0006"})
    images = database.images_for("ORD-0005")
    assert len(images) == 1
    assert images[0]["hole_index"] == 3 and images[0]["source"] == "webcam"
    database.close()


def test_repair_demo_holes(tmp_path: Path) -> None:
    """12-03 추가: 예전 규칙으로 FAILED 가 된 시연 구멍만 DONE 으로 고친다."""
    database = RecorderDatabase(tmp_path / "kitting.db")
    order = {
        "order_id": "ORD-0005",
        "box_type": "PREMIUM",
        "result": "COMPLETE",
        "started_at": "2026-12-02T10:06:00.000Z",
        "finished_at": "2026-12-02T10:12:00.000Z",
        "n_attempts": 3,
    }
    holes = [
        {"hole_index": 8, "item_code": "a", "status": "FAILED", "inspect_code": None},  # 고칠 것
        {"hole_index": 4, "item_code": "b", "status": "FAILED", "inspect_code": None},  # 놓기 실패
        {"hole_index": 1, "item_code": "c", "status": "FAILED", "inspect_code": 203},  # 검사 불합격
    ]
    common = {"stamp": "s", "attempt": 1, "stage": "place"}
    attempts = [
        {**common, "hole_index": 8, "item_code": "a", "code": 0},
        {**common, "hole_index": 4, "item_code": "b", "code": 202},
        {**common, "hole_index": 1, "item_code": "c", "code": 0},
    ]
    database.save_order(order, holes, attempts)
    assert database.repair_demo_holes() == 1
    assert database.repair_demo_holes() == 0  # 두 번째는 고칠 것이 없다
    rows = database.connection.execute("SELECT hole_index, status FROM order_holes")
    status = dict(rows.fetchall())
    assert status == {8: "DONE", 4: "FAILED", 1: "FAILED"}
    database.close()
