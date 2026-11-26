"""주문별 JSON·CSV 보고서를 생성한다."""

from __future__ import annotations

import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo


KST = ZoneInfo("Asia/Seoul")
SAFE_NAME = re.compile(r"[^A-Za-z0-9_.-]+")


def utc_to_kst_text(value: str) -> str:
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(KST).strftime("%Y-%m-%d %H:%M:%S")


class ReportWriter:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir).expanduser()

    def write(self, report: Mapping[str, Any]) -> tuple[Path, Path]:
        finished_kst = utc_to_kst_text(report["finished_at"])
        report_dir = self.data_dir / "reports" / finished_kst[:10]
        report_dir.mkdir(parents=True, exist_ok=True)
        safe_order_id = SAFE_NAME.sub("_", report["order_id"])
        json_path = report_dir / f"{safe_order_id}.json"
        csv_path = report_dir / f"{safe_order_id}.csv"

        output = dict(report)
        output["started_at"] = utc_to_kst_text(report["started_at"])
        output["finished_at"] = finished_kst
        output["attempts"] = [dict(row) for row in report["attempts"]]
        for attempt in output["attempts"]:
            attempt["stamp"] = utc_to_kst_text(attempt["stamp"])

        json_path.write_text(
            json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        fields = [
            "time_kst",
            "hole_index",
            "item_code",
            "attempt",
            "stage",
            "code",
            "case_id",
            "operator_action",
        ]
        with csv_path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            for attempt in output["attempts"]:
                writer.writerow(
                    {
                        "time_kst": attempt["stamp"],
                        "hole_index": attempt["hole_index"],
                        "item_code": attempt["item_code"],
                        "attempt": attempt["attempt"],
                        "stage": attempt["stage"],
                        "code": attempt["code"],
                        "case_id": attempt.get("case_id", ""),
                        "operator_action": attempt.get("operator_action", ""),
                    }
                )
        return json_path, csv_path

