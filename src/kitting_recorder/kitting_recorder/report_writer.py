"""주문별 JSON·CSV 보고서를 생성한다."""
# 주문 작업이 끝났을 때 주문 결과와 작업 이력을 JSON 및 CSV 파일로 저장하는 코드
# 시간 변환 코드가 많음 

from __future__ import annotations

import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo

# 기본 설정값
KST = ZoneInfo("Asia/Seoul")
SAFE_NAME = re.compile(r"[^A-Za-z0-9_.-]+")

# 시간변환함수 한국시간으로 바꾸기 
def utc_to_kst_text(value: str) -> str:
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(KST).strftime("%Y-%m-%d %H:%M:%S")


class ReportWriter:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir).expanduser()

    # 보고서 생성 핵심 함수
    def write(self, report: Mapping[str, Any]) -> tuple[Path, Path]:
        finished_kst = utc_to_kst_text(report["finished_at"])
        report_dir = self.data_dir / "reports" / finished_kst[:10]
        report_dir.mkdir(parents=True, exist_ok=True)
        safe_order_id = SAFE_NAME.sub("_", report["order_id"]) # 파일 이름생성
        json_path = report_dir / f"{safe_order_id}.json"       # 최종 json 생성 코드
        csv_path = report_dir / f"{safe_order_id}.csv"         # csv 파일 경로 생성 코드

        output = dict(report)                                  # 보고서 데이터 가공
        output["started_at"] = utc_to_kst_text(report["started_at"])   # 딕셔너리 복사 코드
        output["finished_at"] = finished_kst
        output["attempts"] = [dict(row) for row in report["attempts"]]
        for attempt in output["attempts"]:
            attempt["stamp"] = utc_to_kst_text(attempt["stamp"])
        # 12-03 추가: 주문 중에 저장한 카메라 영상 목록 (image_capture.py). 없으면 빈 목록이다.
        # path 는 data_dir 기준 상대 경로라 보고서 폴더를 옮겨도 data_dir 만 알면 찾을 수 있다.
        output["images"] = [dict(row) for row in report.get("images", [])]
        for image in output["images"]:
            image["stamp"] = utc_to_kst_text(image["stamp"])

        #jSON 파일 생성
        #json.dumps()는 Python 딕셔너리를 JSON 형식의 문자열로 변환하는 함수
        json_path.write_text(
            json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        #CSV쪽
        # CSV 컬럼 정의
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
            # 실제 작업 기록 작성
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

