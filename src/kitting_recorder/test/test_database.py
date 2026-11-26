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

