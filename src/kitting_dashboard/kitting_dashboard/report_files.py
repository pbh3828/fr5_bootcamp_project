"""
==============================================================================
report_files.py
주문별 보고서 파일(JSON, CSV)의 내용과 경로, 검사 영상의 파일 이름을 정한다.

저장 위치 (D06 7.1). 날짜 폴더와 파일 안의 시각은 한국 시간이다 (D10 8.4).
    ~/kitting_data/
      kitting.db                           SQLite (db.py)
      reports/2026-11-25/ORD-0001.json     주문별 보고서
      reports/2026-11-25/ORD-0001.csv      시도 내역
      images/ORD-0001/h2_inspect_1.jpg     검사·실패 시점 영상

파일을 쓰는 쪽은 kitting_recorder 뿐이고, kitting_dashboard 는 읽어서 내려주기만 한다.
영상 자체를 저장하는 일(cv2)은 recorder.py 가 하고, 이 파일은 '언제, 어떤 이름으로'만
정한다. 그래서 rclpy 와 cv2 없이 시험한다.

[사용] json_path, csv_path = write_report_files(data_dir, report)
[근거] D10 8.4, D06 7.1·7.3, D11 8.4, FR-601, NFR-11, 시험 DT-2·DT-3
[설계서와의 차이] 설계서가 정하지 않아 여기서 정한 것 (모두 제안)
    1) 날짜 폴더는 주문을 받은 시각(started_at)의 한국 날짜다.
    2) summary.halts 는 '관리자 버튼이 붙었거나 code 가 2xx·3xx 인 시도'의 수다.
    3) 영상 이름은 h<구멍>_<단계>_<시도>.jpg 이고, 같은 이름이 이미 있으면 _2, _3 을
       붙인다 (같은 시도에서 경고와 정지가 이어 올 때 덮어쓰지 않게). 구멍이 없으면 hx,
       주문이 없으면 폴더 이름은 NO_ORDER 다.
    4) CSV 는 엑셀에서 한글이 깨지지 않게 UTF-8 BOM 을 붙여 저장한다.
    5) 기간 내보내기 CSV(D11 8.4)의 열은 EXPORT_COLUMNS 로 정했다.
==============================================================================
"""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Any

from kitting_dashboard import codes, db
from kitting_dashboard.timeutil import duration_s, kst_date, to_kst_text

# ---------------- 폴더와 파일 이름 (D06 7.1) ----------------
#: 기록 폴더의 기본값. 노드의 data_dir 파라미터로 바꾼다
DEFAULT_DATA_DIR = "~/kitting_data"
DB_FILE = "kitting.db"
REPORTS_DIR = "reports"
IMAGES_DIR = "images"
#: 주문과 무관한 이벤트의 영상을 두는 폴더 이름 (제안)
NO_ORDER_DIR = "NO_ORDER"

#: 주문 번호와 파일 이름에 허용하는 글자. URL 로 받은 값을 경로에 넣기 전에 확인한다.
#: [!] 이 검사를 빼면 "../" 로 기록 폴더 밖의 파일을 읽을 수 있다.
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

#: 주문별 CSV 의 열 (D10 8.4)
CSV_COLUMNS = (
    "time_kst",
    "hole_index",
    "item_code",
    "attempt",
    "stage",
    "code",
    "case_id",
    "operator_action",
)

#: 기간 내보내기 CSV 의 열 (D11 8.4, 제안). kind 는 attempt 또는 event 다.
EXPORT_COLUMNS = (
    "kind",
    "time_kst",
    "order_id",
    "hole_index",
    "item_code",
    "attempt",
    "stage",
    "level",
    "code",
    "case_id",
    "operator_action",
    "text",
)


def is_safe_name(name: str) -> bool:
    """경로에 넣어도 되는 이름인지 본다 (영문·숫자·점·밑줄·빼기, 첫 글자는 영문·숫자)."""
    return bool(_SAFE_NAME.match(name)) and ".." not in name


def data_root(data_dir: str | Path) -> Path:
    """기록 폴더 경로. '~' 를 홈 폴더로 바꾼다."""
    return Path(data_dir).expanduser()


def db_path(data_dir: str | Path) -> Path:
    """SQLite 파일 경로 (~/kitting_data/kitting.db)."""
    return data_root(data_dir) / DB_FILE


# ---------------- 보고서 내용 (D10 8.4) ----------------
def count_auto_recovered(report: dict[str, Any]) -> int:
    """1xx 뒤 관리자 버튼 없이 끝낸 구멍 수를 센다. 자동 복구율의 분자다 (NFR-06).

    [근거] D10 8.4, D11 8.3. stats.AUTO_RECOVERY_SQL 의 분자와 같은 조건이다:
           그 구멍에 1xx 시도가 있고, 버튼이 한 번도 없고, 상태가 DONE.
    """
    done = {r["hole_index"] for r in db.hole_rows(report) if r["status"] == codes.HOLE_DONE}
    count = 0
    for hole in done:
        mine = [a for a in report["attempts"] if int(a["hole_index"]) == hole]
        had_retry = any(codes.code_group(a["code"]) == 1 for a in mine)
        had_button = any(a["operator_action"] for a in mine)
        if had_retry and not had_button:
            count += 1
    return count


def count_halts(report: dict[str, Any]) -> int:
    """로봇이 멈춰 관리자를 기다린 횟수를 센다 (머리말 [설계서와의 차이] 2, 제안)."""
    return sum(
        1
        for a in report["attempts"]
        if a["operator_action"] or codes.code_group(a["code"]) in (2, 3)
    )


def _attempt_kst(attempt: dict[str, Any]) -> dict[str, Any]:
    """시도 기록 하나의 stamp 를 한국 시간 문자열로 바꾼 사본을 만든다."""
    return {
        "stamp": to_kst_text(attempt["stamp"]),
        "hole_index": attempt["hole_index"],
        "item_code": attempt["item_code"],
        "attempt": attempt["attempt"],
        "stage": attempt["stage"],
        "code": attempt["code"],
        "case_id": attempt["case_id"],
        "operator_action": attempt["operator_action"],
    }


def build_report_json(report: dict[str, Any]) -> dict[str, Any]:
    """보고서 JSON 파일의 내용을 만든다. OrderReport 필드에 요약(summary)을 더한다.

    [인자] report: convert.order_report_to_dict() 의 결과 (시각은 UTC)
    [반환] D10 8.4 예시와 같은 키의 dict. 시각은 한국 시간 "YYYY-MM-DD HH:MM:SS",
           result 는 이름(COMPLETE ...)이다.
    """
    return {
        "order_id": report["order_id"],
        "box_type": report["box_type"],
        "result": report["result_name"],
        "started_at": to_kst_text(report["started_at"]),
        "finished_at": to_kst_text(report["finished_at"]),
        "items": [
            {"hole_index": i["hole_index"], "item_code": i["item_code"]} for i in report["items"]
        ],
        "skipped_holes": list(report["skipped_holes"]),
        "manual_holes": list(report["manual_holes"]),
        "summary": {
            "attempts": len(report["attempts"]),
            "auto_recovered": count_auto_recovered(report),
            "halts": count_halts(report),
            "duration_s": round(duration_s(report["started_at"], report["finished_at"])),
        },
        "attempts": [_attempt_kst(a) for a in report["attempts"]],
    }


def _csv_text(columns: tuple[str, ...], rows: list[dict[str, Any]]) -> str:
    """dict 목록을 CSV 글자로 만든다. 첫 줄은 열 이름이다."""
    buffer = io.StringIO()
    # lineterminator: 운영체제와 상관없이 줄 끝을 \n 하나로 맞춘다 (시험과 diff 가 같게).
    writer = csv.DictWriter(buffer, fieldnames=list(columns), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def build_report_csv(report: dict[str, Any]) -> str:
    """보고서 CSV 파일의 내용을 만든다. 시도 한 번이 한 줄이다 (D10 8.4).

    [반환] 열은 CSV_COLUMNS. time_kst 는 한국 시간이다.
    """
    rows = []
    for attempt in report["attempts"]:
        row = _attempt_kst(attempt)
        row["time_kst"] = row.pop("stamp")
        rows.append(row)
    return _csv_text(CSV_COLUMNS, rows)


def build_export_csv(attempts: list[dict[str, Any]], events: list[dict[str, Any]]) -> str:
    """기간 내보내기 CSV 를 만든다. 시도와 이벤트를 한 파일에 시간 순서로 담는다.

    [호출] web.py 의 GET /api/export.csv (QA Sheet 에 붙이기 위한 것, D11 8.4, NFR-11)
    [인자] attempts: db.query_attempts() 결과, events: db.query_events() 결과 (시각은 UTC)
    [반환] 열은 EXPORT_COLUMNS. 해당 없는 칸은 비운다.
    """
    rows: list[tuple[str, dict[str, Any]]] = []
    for a in attempts:
        rows.append(
            (
                a["stamp"],
                {
                    "kind": "attempt",
                    "time_kst": to_kst_text(a["stamp"]),
                    "order_id": a["order_id"],
                    "hole_index": a["hole_index"],
                    "item_code": a["item_code"],
                    "attempt": a["attempt"],
                    "stage": a["stage"],
                    "code": a["code"],
                    "case_id": a["case_id"],
                    "operator_action": a["operator_action"],
                },
            )
        )
    for e in events:
        rows.append(
            (
                e["stamp"],
                {
                    "kind": "event",
                    "time_kst": to_kst_text(e["stamp"]),
                    "order_id": e["order_id"],
                    "level": e["level"],
                    "code": e["code"],
                    "case_id": e["case_id"],
                    "text": e["text"],
                },
            )
        )
    # lambda: 이름 없는 짧은 함수. 여기서는 '첫 칸(UTC 시각)으로 정렬하라'는 뜻이다.
    rows.sort(key=lambda pair: pair[0])
    return _csv_text(EXPORT_COLUMNS, [row for _, row in rows])


# ---------------- 보고서 파일 쓰기와 찾기 ----------------
def report_paths(data_dir: str | Path, order_id: str, started_at: str) -> tuple[Path, Path]:
    """보고서 파일 두 개의 경로를 돌려준다.

    [인자] started_at: UTC ISO 문자열. 한국 날짜로 바꿔 폴더 이름에 쓴다
    [반환] (…/reports/2026-11-25/ORD-0001.json, …/ORD-0001.csv)
    [예외] order_id 가 경로에 넣을 수 없는 글자면 ValueError
    """
    if not is_safe_name(order_id):
        raise ValueError(f"주문 번호를 파일 이름으로 쓸 수 없습니다: {order_id!r}")
    folder = data_root(data_dir) / REPORTS_DIR / kst_date(started_at)
    return folder / f"{order_id}.json", folder / f"{order_id}.csv"


def write_report_files(data_dir: str | Path, report: dict[str, Any]) -> tuple[Path, Path]:
    """보고서 JSON 과 CSV 를 쓴다. 폴더가 없으면 만든다.

    [호출] recorder 가 보고서를 SQLite 에 새로 넣은 뒤 (FR-601)
    [반환] (JSON 경로, CSV 경로)
    """
    json_path, csv_path = report_paths(data_dir, report["order_id"], report["started_at"])
    json_path.parent.mkdir(parents=True, exist_ok=True)
    # ensure_ascii=False: 한글을 \uXXXX 로 바꾸지 않고 그대로 쓴다.
    json_path.write_text(
        json.dumps(build_report_json(report), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    # utf-8-sig: 앞에 BOM 을 붙인다. 엑셀이 UTF-8 로 알아보게 하려는 것이다.
    # newline="": 파이썬이 \n 을 \r\n 으로 다시 바꾸지 않게 한다.
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        f.write(build_report_csv(report))
    return json_path, csv_path


def find_report_file(data_dir: str | Path, order_id: str, extension: str) -> Path | None:
    """주문 번호로 보고서 파일을 찾는다 (GET /api/reports/{order_id}.json | .csv).

    [인자] extension: "json" 또는 "csv"
    [반환] 파일 경로. 없거나 이름이 안전하지 않으면 None
    [주의] 날짜 폴더를 몰라도 찾도록 reports/*/ 를 훑는다. 같은 이름이 여러 날짜에 있으면
           가장 최근 날짜의 것을 돌려준다.
    """
    if not is_safe_name(order_id) or extension not in ("json", "csv"):
        return None
    root = data_root(data_dir) / REPORTS_DIR
    found = sorted(root.glob(f"*/{order_id}.{extension}"))
    return found[-1] if found else None


# ---------------- 영상 (D10 8.4, D06 7.3) ----------------
def should_save_image(event: dict[str, Any], state: dict[str, Any] | None) -> bool:
    """이 이벤트가 왔을 때 영상을 저장할지 정한다.

    [근거] D10 8.4: /task/state.step 이 post_insert_check 나 inspect 인 INFO 이벤트와
           WARN 이상 이벤트가 오면 저장한다 (제안).
    [인자] event: convert.task_event_to_dict() 결과
           state: 그 순간의 /task/state dict. 아직 받은 적 없으면 None
    """
    if int(event["level"]) >= codes.EventLevel.WARN:
        return True
    step = (state or {}).get("step", "")
    return step in (codes.STEP_POST_INSERT_CHECK, codes.STEP_INSPECT)


def image_file_name(hole_index: int, step: str, attempt: int) -> str:
    """영상 파일 이름을 만든다. 예: h2_inspect_1.jpg (D06 7.1: 구멍, 단계, 시도).

    [인자] hole_index: 구멍 번호. 없으면(-1) "hx" 로 쓴다
           step: /task/state.step. 비었으면 "event". 파일 이름에 못 쓰는 글자는 _ 로 바꾼다
           attempt: 시도 번호
    """
    hole = f"h{int(hole_index)}" if int(hole_index) >= 0 else "hx"
    safe_step = re.sub(r"[^A-Za-z0-9_]", "_", step) or "event"
    return f"{hole}_{safe_step}_{int(attempt)}.jpg"


def image_path(data_dir: str | Path, event: dict[str, Any], state: dict[str, Any] | None) -> Path:
    """저장할 영상의 경로를 정한다. 겹치지 않는 이름을 고른다.

    [인자] event: 주문 번호를 여기서 가져온다 (비었으면 state 의 것, 그것도 없으면 NO_ORDER)
           state: 구멍, 단계, 시도를 여기서 가져온다 (D10 8.4)
    [반환] …/images/ORD-0001/h2_inspect_1.jpg. 이미 있으면 h2_inspect_1_2.jpg, _3 ...
    """
    state = state or {}
    order_id = event.get("order_id") or state.get("order_id") or NO_ORDER_DIR
    if not is_safe_name(order_id):
        order_id = NO_ORDER_DIR
    folder = data_root(data_dir) / IMAGES_DIR / order_id
    name = image_file_name(
        state.get("current_hole", -1), state.get("step", ""), state.get("attempt", 0)
    )
    path = folder / name
    serial = 2
    while path.exists():
        path = folder / f"{name[:-4]}_{serial}.jpg"
        serial += 1
    return path


def list_images(data_dir: str | Path, order_id: str) -> list[str]:
    """주문 하나의 영상 파일 이름을 이름 순서로 돌려준다 (주문 상세의 작은 그림, D11 8.1)."""
    if not is_safe_name(order_id):
        return []
    folder = data_root(data_dir) / IMAGES_DIR / order_id
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir() if p.suffix.lower() in (".jpg", ".png"))


def find_image_file(data_dir: str | Path, order_id: str, file_name: str) -> Path | None:
    """영상 파일 하나를 찾는다 (GET /images/{order_id}/{file}). 없으면 None."""
    if not is_safe_name(order_id) or not is_safe_name(file_name):
        return None
    path = data_root(data_dir) / IMAGES_DIR / order_id / file_name
    return path if path.is_file() else None
