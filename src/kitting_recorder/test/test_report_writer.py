import csv
import json
from pathlib import Path

from kitting_recorder.report_writer import ReportWriter


def test_writes_korean_time_reports(tmp_path: Path) -> None:
    report = {
        "order_id": "ORD-0001",
        "box_type": "BASIC",
        "result": "COMPLETE",
        "started_at": "2026-11-25T05:00:00.000Z",
        "finished_at": "2026-11-25T05:01:00.000Z",
        "n_attempts": 1,
        "items": [{"hole_index": 0, "item_code": "1x1_red"}],
        "skipped_holes": [],
        "manual_holes": [],
        "attempts": [
            {
                "stamp": "2026-11-25T05:00:30.000Z",
                "hole_index": 0,
                "item_code": "1x1_red",
                "attempt": 1,
                "stage": "inspect",
                "code": 0,
                "case_id": "",
                "operator_action": "",
            }
        ],
    }
    json_path, csv_path = ReportWriter(tmp_path).write(report)

    assert json_path.parent.name == "2026-11-25"
    assert json.loads(json_path.read_text(encoding="utf-8"))["finished_at"] == (
        "2026-11-25 14:01:00"
    )
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        assert next(csv.DictReader(stream))["time_kst"] == "2026-11-25 14:00:30"

