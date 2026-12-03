"""
==============================================================================
record_store.py (kitting_recorder 가 쌓은 SQLite 기록을 record 페이지용으로 읽는다)

- GET /api/records             주문 목록과 요약 (최근 주문부터)
- GET /api/records/{order_id}  주문 하나의 구멍별 결과, 시도 기록, 이벤트, 저장한 영상
- GET /api/record-images/...   저장한 영상 파일 (data_dir/images 안의 .jpg 만)
- GET /api/record-reports/...  주문 보고서 파일 내려받기 (data_dir/reports 안의 .json, .csv 만)
위 네 주소를 server.py 가 이 모듈로 처리한다 (12-03 추가).

[순서] 요약 통계 (FR-605)
       성공률      : 결과가 COMPLETE 인 주문 수 / 전체 주문 수
       평균 소요 시간: 주문마다 finished_at - started_at 의 평균 (사이클 시간)
       자동 복구율  : 1xx 재시도가 있었던 구멍 가운데 관리자 버튼 없이 DONE 으로 끝난 비율
                      (D11 의 SQL 과 같다. 재시도한 구멍이 없으면 None)
       최근 경고·정지: events 표에서 INFO 가 아닌 것 최근 20건 (오류 이력)

[연결] 읽는 파일: <data_dir>/kitting.db (kitting_recorder database.py 가 만든다)
       data_dir 는 환경 변수 KITTING_RECORD_DIR → dashboard.yaml record_data_dir → ~/kitting_data
       순서로 정한다. kitting.launch.py 의 recorder_data_dir 가 dashboard.launch.py 를 거쳐
       KITTING_RECORD_DIR 로 들어오므로, recorder 와 늘 같은 폴더를 본다.
[주의] 읽기만 한다 (PRAGMA query_only). 기록은 kitting_recorder 만 쓴다 (D06 7.3).
       kitting.db 가 아직 없으면 만들지 않고 ready=False 와 이유를 돌려준다.
       images 표가 없는 예전 DB 도 읽는다 (영상 수 0).
       SQLite 시각은 UTC ISO 8601 이라 화면에 보낼 때 한국 시간으로 바꾼다.

[이름 풀이]
  sqlite3       파이썬 기본 SQLite 모듈. Row 는 열 이름으로 값을 꺼낼 수 있는 한 줄
  WITH ... AS   SQL 에서 잠깐 쓰는 이름 붙은 표 (자동 복구율 계산의 구멍별 표 h)
  NULLIF(x, 0)  x 가 0 이면 NULL. 0 으로 나누지 않게 한다
  query_only    SQLite 설정. ON 이면 이 연결로는 쓰기 문장이 거부된다
  KST           한국 표준시 (UTC+9)
  ISO 8601      "2026-12-03T09:20:05.000Z" 형식의 시각 문자열 (Z = UTC)
==============================================================================
"""

from __future__ import annotations

import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

#: 화면 시각 기준
KST = ZoneInfo("Asia/Seoul")
#: dashboard.yaml 에 record_data_dir 가 없을 때 (kitting.launch.py recorder_data_dir 기본값과 같다)
DEFAULT_RECORD_DIR = "~/kitting_data"
#: kitting.launch.py → dashboard.launch.py 가 넘겨주는 기록 폴더 환경 변수
RECORD_DIR_ENV = "KITTING_RECORD_DIR"
#: 파일 이름에 쓸 수 없는 글자 (kitting_recorder report_writer.py 의 SAFE_NAME 과 같은 규칙)
SAFE_NAME = re.compile(r"[^A-Za-z0-9_.-]+")
#: 구멍 상태 이름 (kitting_recorder hole_status.py)
HOLE_STATUSES = ("DONE", "FAILED", "SKIPPED", "MANUAL")
#: 최근 경고·정지 목록에 보일 개수
RECENT_ERRORS = 20
#: 자동 복구율 (D11 의 SQL, D10 8.3 표 기준). 1xx 재시도가 있던 구멍 중 버튼 없이 DONE 인 비율
AUTO_RECOVERY_SQL = """
WITH h AS (
  SELECT a.order_id, a.hole_index, oh.status,
         MAX(a.code BETWEEN 100 AND 199)            AS had_retry,
         MAX(COALESCE(a.operator_action, '') <> '') AS had_button
  FROM attempts a
  JOIN order_holes oh USING (order_id, hole_index)
  GROUP BY a.order_id, a.hole_index)
SELECT ROUND(100.0 * SUM(had_retry AND NOT had_button AND status = 'DONE')
             / NULLIF(SUM(had_retry), 0), 1) AS auto_recovery_pct,
       SUM(had_retry) AS retried_holes
FROM h
"""


def record_dir(config: dict) -> Path:
    """기록 폴더를 정한다. 환경 변수 → dashboard.yaml record_data_dir → ~/kitting_data 순서."""
    value = os.environ.get(RECORD_DIR_ENV) or config.get("record_data_dir") or DEFAULT_RECORD_DIR
    return Path(value).expanduser()


def to_kst(value: Optional[str]) -> Optional[str]:
    """UTC ISO 8601 문자열 → "2026-12-03 18:20:05" (한국 시간). 비었거나 틀리면 그대로 돌려준다."""
    if not value:
        return value
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(KST).strftime("%Y-%m-%d %H:%M:%S")


def seconds_between(start: Optional[str], end: Optional[str]) -> Optional[float]:
    """두 UTC ISO 시각 사이의 초. 읽을 수 없으면 None."""
    try:
        first = datetime.fromisoformat(start.replace("Z", "+00:00"))
        last = datetime.fromisoformat(end.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return round((last - first).total_seconds(), 1)


class RecordStore:
    """kitting.db 를 읽어 record 페이지가 쓰는 사전(dict)으로 바꾼다.

    [호출] server.py create_app (요청마다 연결을 새로 열고 닫는다. recorder 가 쓰는 중에도 읽을 수 있다)
    [인자] data_dir: 기록 폴더. product_names: 품목 코드 → 화면 상품 이름 (products.yaml display_name)
    """

    def __init__(self, data_dir: Path, product_names: Optional[dict] = None) -> None:
        self.data_dir = Path(data_dir).expanduser()
        self.db_path = self.data_dir / "kitting.db"
        self.images_dir = (self.data_dir / "images").resolve()
        self.product_names = product_names or {}

    # ---------------- 내부 도구 ----------------
    def _connect(self) -> Optional[sqlite3.Connection]:
        """읽기 전용 연결. DB 파일이 없으면 None (새로 만들지 않는다)."""
        if not self.db_path.is_file():
            return None
        connection = sqlite3.connect(self.db_path, timeout=2.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        return connection

    @staticmethod
    def _has_table(connection: sqlite3.Connection, name: str) -> bool:
        row = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
        ).fetchone()
        return row is not None

    def _not_ready(self) -> dict[str, Any]:
        return dict(
            ready=False,
            data_dir=str(self.data_dir),
            reason="기록 DB가 아직 없습니다. kitting_recorder를 켜고 주문을 하나 끝내면 생깁니다.",
        )

    def _name(self, item_code: str) -> str:
        return self.product_names.get(item_code, item_code)

    # ---------------- 주문 목록 ----------------
    def orders(self, limit: int = 100) -> dict[str, Any]:
        """최근 주문부터 limit 건과 전체 요약을 돌려준다.

        [반환] ready, data_dir, summary(주문 수, 결과별 수, 평균 소요 시간, 구멍 완료 비율), orders
        """
        connection = self._connect()
        if connection is None:
            return self._not_ready()
        try:
            with_images = self._has_table(connection, "images")
            image_count = (
                "(SELECT COUNT(*) FROM images i WHERE i.order_id = o.order_id)"
                if with_images
                else "0"
            )
            hole_counts = ", ".join(
                f"(SELECT COUNT(*) FROM order_holes h WHERE h.order_id = o.order_id"
                f" AND h.status = '{status}') AS holes_{status.lower()}"
                for status in HOLE_STATUSES
            )
            rows = connection.execute(
                f"""
                SELECT o.order_id, o.box_type, o.result, o.started_at, o.finished_at, o.n_attempts,
                       (SELECT COUNT(*) FROM order_holes h
                        WHERE h.order_id = o.order_id) AS holes_total,
                       {hole_counts},
                       (SELECT COUNT(*) FROM attempts a
                        WHERE a.order_id = o.order_id AND a.code <> 0) AS failed_attempts,
                       {image_count} AS n_images
                FROM orders o ORDER BY o.started_at DESC LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
            totals = connection.execute(
                "SELECT result, COUNT(*) AS n FROM orders GROUP BY result"
            ).fetchall()
            all_orders = connection.execute(
                "SELECT started_at, finished_at FROM orders"
            ).fetchall()
            holes = connection.execute(
                "SELECT COUNT(*) AS total, SUM(status = 'DONE') AS done FROM order_holes"
            ).fetchone()
            recovery = connection.execute(AUTO_RECOVERY_SQL).fetchone()
            errors = connection.execute(
                "SELECT stamp, order_id, level, code, case_id, text FROM events"
                " WHERE level <> 'INFO' ORDER BY id DESC LIMIT ?",
                (RECENT_ERRORS,),
            ).fetchall()
        finally:
            connection.close()

        orders = []
        for row in rows:
            item = dict(row)
            item["duration_s"] = seconds_between(row["started_at"], row["finished_at"])
            item["started_kst"] = to_kst(row["started_at"])
            item["finished_kst"] = to_kst(row["finished_at"])
            orders.append(item)
        durations = [
            value
            for value in (seconds_between(r["started_at"], r["finished_at"]) for r in all_orders)
            if value is not None
        ]
        by_result = {row["result"]: row["n"] for row in totals}
        count = sum(by_result.values())
        summary = dict(
            orders=count,
            by_result=by_result,
            success_pct=round(100.0 * by_result.get("COMPLETE", 0) / count, 1) if count else None,
            mean_duration_s=round(sum(durations) / len(durations), 1) if durations else None,
            holes_total=holes["total"] or 0,
            holes_done=holes["done"] or 0,
            auto_recovery_pct=recovery["auto_recovery_pct"],
            retried_holes=recovery["retried_holes"] or 0,
        )
        recent_errors = [dict(row, time_kst=to_kst(row["stamp"])) for row in errors]
        return dict(ready=True, data_dir=str(self.data_dir), summary=summary, orders=orders,
                    recent_errors=recent_errors)

    # ---------------- 주문 하나 ----------------
    def order_detail(self, order_id: str) -> dict[str, Any]:
        """주문 하나의 구멍별 결과, 시도 기록, 이벤트, 저장한 영상을 돌려준다.

        [반환] ready, found, order, holes, attempts, events, images (영상 url 은 /api/record-images/...)
        """
        connection = self._connect()
        if connection is None:
            return self._not_ready()
        try:
            order = connection.execute(
                "SELECT * FROM orders WHERE order_id = ?", (order_id,)
            ).fetchone()
            if order is None:
                return dict(ready=True, found=False, order_id=order_id)
            holes = connection.execute(
                "SELECT hole_index, item_code, status, inspect_code FROM order_holes"
                " WHERE order_id = ? ORDER BY hole_index",
                (order_id,),
            ).fetchall()
            attempts = connection.execute(
                "SELECT stamp, hole_index, item_code, attempt, stage, code, case_id,"
                " operator_action"
                " FROM attempts WHERE order_id = ? ORDER BY id",
                (order_id,),
            ).fetchall()
            events = connection.execute(
                "SELECT stamp, level, code, case_id, text FROM events"
                " WHERE order_id = ? ORDER BY id",
                (order_id,),
            ).fetchall()
            images = (
                connection.execute(
                    "SELECT stamp, hole_index, reason, code, case_id, source, path FROM images"
                    " WHERE order_id = ? ORDER BY id",
                    (order_id,),
                ).fetchall()
                if self._has_table(connection, "images")
                else []
            )
        finally:
            connection.close()

        summary = dict(order)
        summary["duration_s"] = seconds_between(order["started_at"], order["finished_at"])
        summary["started_kst"] = to_kst(order["started_at"])
        summary["finished_kst"] = to_kst(order["finished_at"])
        return dict(
            ready=True,
            found=True,
            order=summary,
            reports=self.report_urls(order_id, summary["finished_kst"]),
            holes=[dict(row, display_name=self._name(row["item_code"])) for row in holes],
            attempts=[
                dict(row, time_kst=to_kst(row["stamp"]), display_name=self._name(row["item_code"]))
                for row in attempts
            ],
            events=[dict(row, time_kst=to_kst(row["stamp"])) for row in events],
            images=[
                dict(row, time_kst=to_kst(row["stamp"]), url="/api/record-images/" + row["path"])
                for row in images
            ],
        )

    # ---------------- 영상 파일 ----------------
    def image_file(self, relative: str) -> Optional[Path]:
        """data_dir 기준 상대 경로를 실제 파일로 바꾼다. images 폴더 밖이거나 .jpg 가 아니면 None.

        [호출] GET /api/record-images/{path}
        [!] '..' 로 images 폴더 밖을 읽지 못하게 resolve 한 뒤 폴더 안인지 다시 본다.
        """
        path = (self.data_dir / relative).resolve()
        if path.suffix.lower() != ".jpg" or not path.is_file():
            return None
        if self.images_dir not in path.parents:
            return None
        return path


    # ---------------- 보고서 파일 ----------------
    def report_urls(self, order_id: str, finished_kst: Optional[str]) -> dict[str, str]:
        """주문 보고서 JSON·CSV 의 내려받기 주소. 파일이 없으면 그 종류는 빠진다.

        [순서] kitting_recorder report_writer.py 가 reports/<끝난 날짜(한국)>/<주문 번호>.json 에 쓴다.
               끝난 날짜 폴더를 먼저 보고, 없으면 reports 아래 모든 날짜 폴더에서 찾는다.
        """
        safe = SAFE_NAME.sub("_", order_id)
        reports = self.data_dir / "reports"
        urls = {}
        for kind in ("json", "csv"):
            first = reports / (finished_kst or "")[:10] / f"{safe}.{kind}"
            others = sorted(reports.glob(f"*/{safe}.{kind}"))
            found = first if first.is_file() else (others[0] if others else None)
            if found is not None:
                urls[kind] = "/api/record-reports/" + found.relative_to(reports).as_posix()
        return urls

    def report_file(self, relative: str) -> Optional[Path]:
        """reports 폴더 기준 상대 경로를 실제 파일로 바꾼다. 폴더 밖이거나 .json·.csv 가 아니면 None.

        [호출] GET /api/record-reports/{path}
        """
        reports = (self.data_dir / "reports").resolve()
        path = (reports / relative).resolve()
        if path.suffix.lower() not in (".json", ".csv") or not path.is_file():
            return None
        if reports not in path.parents:
            return None
        return path
