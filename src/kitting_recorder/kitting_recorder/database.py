"""SQLite 스키마 생성과 기록을 담당한다."""

from __future__ import annotations

# 관계형 데이터베이스
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Mapping

# SCHEMA 데이터베이스 구조 정의
#sql 기본 문법 이건 ai만들었으니 파악
# SCHEMA = """ ~~~""""까지 데이터베이스에 어떤 테이블이 존재하고, 각 테이블에 어떤 데이터를 저장할지 정의한 구조
# 주문 전체 기록 -> 칸별 작업 결과 -> 작업 시도 기록 -> 시스템 이벤트-> 재고변화기록
# CREATE INDEX 데이터 검색 최적화

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    box_type TEXT NOT NULL,
    result TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    n_attempts INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS order_holes (
    order_id TEXT NOT NULL REFERENCES orders(order_id),
    hole_index INTEGER NOT NULL,
    item_code TEXT NOT NULL,
    status TEXT NOT NULL,
    inspect_code INTEGER,
    PRIMARY KEY (order_id, hole_index)
);

CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL REFERENCES orders(order_id),
    stamp TEXT NOT NULL,
    hole_index INTEGER NOT NULL,
    item_code TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    stage TEXT NOT NULL,
    code INTEGER NOT NULL,
    case_id TEXT,
    operator_action TEXT
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stamp TEXT NOT NULL,
    order_id TEXT,
    level TEXT NOT NULL,
    code INTEGER,
    case_id TEXT,
    text TEXT
);

CREATE TABLE IF NOT EXISTS inventory_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stamp TEXT NOT NULL,
    slot_id TEXT NOT NULL,
    item_code TEXT NOT NULL,
    count INTEGER,
    level TEXT NOT NULL,
    source TEXT NOT NULL,
    full_scan INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_attempts_order_id ON attempts(order_id);
CREATE INDEX IF NOT EXISTS idx_events_stamp ON events(stamp);
CREATE INDEX IF NOT EXISTS idx_inventory_slot_stamp ON inventory_log(slot_id, stamp);

-- 12-03 추가: 실패·검사·구멍 완료 순간에 저장한 카메라 영상 (image_capture.py)
-- path 는 data_dir 기준 상대 경로다 (예: images/2026-12-03/ORD-0005_182005_fail_102_webcam.jpg).
-- 예전 kitting.db 에도 CREATE TABLE IF NOT EXISTS 로 표만 더해진다 (다른 표는 그대로).
CREATE TABLE IF NOT EXISTS images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stamp TEXT NOT NULL,
    order_id TEXT,
    hole_index INTEGER,
    reason TEXT NOT NULL,
    code INTEGER,
    case_id TEXT,
    source TEXT NOT NULL,
    path TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_images_order_id ON images(order_id);
"""


class RecorderDatabase:
    """하나의 SQLite 연결을 소유하고 원자적으로 기록한다."""

    # DB 파일을 저장할 경로를 설정하고 필요한 폴더를 생성-> node.py와 연결됨
    def __init__(self, database_path: Path) -> None:
        self.path = Path(database_path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path)            #sql과 연결
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute("PRAGMA journal_mode = WAL")
        self.connection.executescript(SCHEMA)                   # 테이블 생성
        self.connection.commit()

    def close(self) -> None:
        self.connection.close()

    # 주문 저장 node.py에서 호출되어서쓰임 
    def save_order(
        self,
        order: Mapping[str, Any],
        holes: Iterable[Mapping[str, Any]],
        attempts: Iterable[Mapping[str, Any]],
    ) -> bool:
        """주문을 한 번만 저장한다. 새 주문이면 True를 반환한다."""
        holes = list(holes)
        attempts = list(attempts)
        with self.connection:
            cursor = self.connection.execute(
                """
                INSERT OR IGNORE INTO orders
                    (order_id, box_type, result, started_at, finished_at, n_attempts)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    order["order_id"],
                    order["box_type"],
                    order["result"],
                    order["started_at"],
                    order["finished_at"],
                    order["n_attempts"],
                ),
            )
            if cursor.rowcount == 0:
                return False

            self.connection.executemany(
                """
                INSERT INTO order_holes
                    (order_id, hole_index, item_code, status, inspect_code)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (
                        order["order_id"],
                        hole["hole_index"],
                        hole["item_code"],
                        hole["status"],
                        hole.get("inspect_code"),
                    )
                    for hole in holes
                ],
            )
            self.connection.executemany(
                """
                INSERT INTO attempts
                    (order_id, stamp, hole_index, item_code, attempt, stage, code,
                     case_id, operator_action)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        order["order_id"],
                        attempt["stamp"],
                        attempt["hole_index"],
                        attempt["item_code"],
                        attempt["attempt"],
                        attempt["stage"],
                        attempt["code"],
                        attempt.get("case_id", ""),
                        attempt.get("operator_action", ""),
                    )
                    for attempt in attempts
                ],
            )
        return True
    #이벤트 기록
    def save_event(self, event: Mapping[str, Any]) -> None:
        with self.connection:
            self.connection.execute(
                """
                INSERT INTO events (stamp, order_id, level, code, case_id, text)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event["stamp"],
                    event.get("order_id", ""),
                    event["level"],
                    event.get("code", 0),
                    event.get("case_id", ""),
                    event.get("text", ""),
                ),
            )
    #save_inventory() — 재고 기록
    def save_inventory(self, rows: Iterable[Mapping[str, Any]]) -> int:
        """자리별 measured_at이 달라진 행만 기록하고 저장 수를 반환한다."""
        saved = 0
        with self.connection:
            for row in rows:
                latest = self.connection.execute(
                    """
                    SELECT stamp FROM inventory_log
                    WHERE slot_id = ? ORDER BY id DESC LIMIT 1
                    """,
                    (row["slot_id"],),
                ).fetchone()
                if latest is not None and latest["stamp"] == row["stamp"]:
                    continue
                self.connection.execute(
                    """
                    INSERT INTO inventory_log
                        (stamp, slot_id, item_code, count, level, source, full_scan)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        row["stamp"],
                        row["slot_id"],
                        row["item_code"],
                        row.get("count"),
                        row["level"],
                        row["source"],
                        int(row["full_scan"]),
                    ),
                )
                saved += 1
        return saved

    # ---------------- 영상 기록 (12-03 추가) ----------------
    def save_image(self, row: Mapping[str, Any]) -> None:
        """저장한 영상 파일 하나를 images 표에 적는다.

        [호출] node.py KittingRecorder._capture_images (JPEG 파일을 쓴 바로 뒤)
        [인자] row: stamp(UTC ISO), order_id, hole_index(없으면 None), reason(fail·inspect·hole_done),
                    code, case_id, source(judge·webcam), path(data_dir 기준 상대 경로)
        """
        with self.connection:
            self.connection.execute(
                """
                INSERT INTO images
                    (stamp, order_id, hole_index, reason, code, case_id, source, path)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["stamp"],
                    row.get("order_id", ""),
                    row.get("hole_index"),
                    row["reason"],
                    row.get("code", 0),
                    row.get("case_id", ""),
                    row["source"],
                    row["path"],
                ),
            )

    def images_for(self, order_id: str) -> list[dict[str, Any]]:
        """한 주문에서 저장한 영상 목록을 저장한 순서대로 돌려준다.

        [호출] node.py KittingRecorder._on_order_report (주문 보고서 JSON 의 images 목록)
        """
        rows = self.connection.execute(
            """
            SELECT stamp, hole_index, reason, code, case_id, source, path
            FROM images WHERE order_id = ? ORDER BY id
            """,
            (order_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def repair_demo_holes(self) -> int:
        """예전 규칙으로 FAILED 가 된 시연 모드 구멍을 DONE 으로 고치고, 고친 수를 돌려준다 (12-03 추가).

        [호출] node.py KittingRecorder.__init__ (노드가 켜질 때 한 번)
        [순서] 검사 기록이 없는(inspect_code NULL) FAILED 구멍 가운데, 그 구멍의 마지막 시도가
               놓기 성공(stage place, code 0)인 것만 DONE 으로 바꾼다 (hole_status.py 의 4번 규칙).
        [주의] 같은 규칙을 다시 적용할 뿐이라 여러 번 불러도 결과가 같다. 다른 상태는 건드리지 않는다.
        """
        with self.connection:
            cursor = self.connection.execute(
                """
                UPDATE order_holes SET status = 'DONE'
                WHERE status = 'FAILED' AND inspect_code IS NULL
                  AND (
                    SELECT a.stage = 'place' AND a.code = 0 FROM attempts a
                    WHERE a.order_id = order_holes.order_id
                      AND a.hole_index = order_holes.hole_index
                    ORDER BY a.id DESC LIMIT 1
                  ) = 1
                """
            )
        return cursor.rowcount
