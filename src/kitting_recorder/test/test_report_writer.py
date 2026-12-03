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


def test_report_lists_images_in_korean_time(tmp_path: Path) -> None:
    """12-03 추가: 주문 보고서 JSON 의 images 목록 (시각은 한국 시간)."""
    report = {
        "order_id": "ORD-0005",
        "box_type": "PREMIUM",
        "result": "COMPLETE",
        "started_at": "2026-12-03T09:00:00.000Z",
        "finished_at": "2026-12-03T09:05:00.000Z",
        "n_attempts": 0,
        "items": [],
        "skipped_holes": [],
        "manual_holes": [],
        "attempts": [],
        "images": [
            {
                "stamp": "2026-12-03T09:01:00.000Z",
                "hole_index": 8,
                "reason": "hole_done",
                "code": 0,
                "case_id": "",
                "source": "webcam",
                "path": "images/2026-12-03/ORD-0005_180100_hole_done_0_webcam.jpg",
            }
        ],
    }
    json_path, _ = ReportWriter(tmp_path).write(report)
    saved = json.loads(json_path.read_text(encoding="utf-8"))
    assert saved["images"][0]["stamp"] == "2026-12-03 18:01:00"
    assert saved["images"][0]["path"].startswith("images/2026-12-03/")
