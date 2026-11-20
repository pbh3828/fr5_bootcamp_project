"""
==============================================================================
db.py
SQLite 파일(~/kitting_data/kitting.db)의 표 다섯 개를 만들고, 넣고, 읽는다.

쓰는 쪽은 kitting_recorder 하나뿐이다 (11/18 확정, D06 7절). kitting_dashboard 는
connect_ro() 로 읽기 전용으로만 연다. 그래서 이 파일의 함수는 두 묶음이다.
  - 넣기 (recorder 만 부름): insert_order_report, insert_event, insert_inventory
  - 읽기 (dashboard 가 부름): query_orders, query_order_detail, query_events, ...

인자는 모두 convert.py 가 만든 dict 다. rclpy 를 쓰지 않으므로 임시 파일로 시험한다.

[순서] recorder: connect_rw → (보고서) insert_order_report / (이벤트) insert_event /
                 (재고) insert_inventory
       dashboard: 요청마다 connect_ro → query_* → close
[사용] conn = db.connect_rw("~/kitting_data/kitting.db")
[근거] D10 8.3 (표와 규칙), D06 7.2·7.3, D11 8.1·8.2, FR-602, 시험 DT-1
[!] 표와 열 이름은 D10 8.3과 글자 그대로 같다. 바꾸려면 D10을 먼저 고친다.
    D11 8.3의 통계 SQL(stats.py)이 이 이름에 기대고 있다.
[설계서와의 차이]
    1) order_holes.status 에서 inspect 기록이 하나도 없는 구멍의 처리를 정했다
       (D10 8.3에 없음, 제안): 중단된 주문이면 FAILED, 아니면 마지막 시도의 code 가
       0일 때 DONE. 끼운 직후 확인을 끈 설정(task.yaml post_insert_check: false)에서도
       끝난 구멍이 FAILED 로 남지 않게 하려는 것이다.
    2) inventory_log.count 는 level 이 UNKNOWN 이면 NULL 로 넣는다 (열이 NULL 허용이고,
       모르는 개수를 0으로 남기면 통계가 틀어지기 때문이다. 제안).
==============================================================================
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Iterable

from kitting_dashboard import codes
from kitting_dashboard.timeutil import duration_s

# ---------------- 표 만들기 (D10 8.3) ----------------
#: 다섯 표. IF NOT EXISTS 만 더했고 나머지는 D10 8.3과 같다.
#: 시각 열(started_at, stamp ...)은 UTC ISO 8601 문자열이다 (timeutil.UTC_FORMAT).
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS orders (
  order_id    TEXT PRIMARY KEY,
  box_type    TEXT NOT NULL,
  result      TEXT NOT NULL,      -- COMPLETE, PARTIAL, ABORTED, FAILED
  started_at  TEXT NOT NULL,      -- UTC, ISO 8601
  finished_at TEXT NOT NULL,
  n_attempts  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS order_holes (
  order_id     TEXT NOT NULL REFERENCES orders(order_id),
  hole_index   INTEGER NOT NULL,
  item_code    TEXT NOT NULL,
  status       TEXT NOT NULL,     -- DONE, SKIPPED, MANUAL, FAILED
  inspect_code INTEGER,           -- 마지막 inspect 기록의 code, 0이면 합격
  PRIMARY KEY (order_id, hole_index)
);
CREATE TABLE IF NOT EXISTS attempts (
  id              INTEGER PRIMARY KEY,
  order_id        TEXT NOT NULL REFERENCES orders(order_id),
  stamp           TEXT NOT NULL,
  hole_index      INTEGER NOT NULL,
  item_code       TEXT NOT NULL,
  attempt         INTEGER NOT NULL,
  stage           TEXT NOT NULL,  -- detect, pick, transit_check, place, inspect
  code            INTEGER NOT NULL,
  case_id         TEXT,
  operator_action TEXT
);
CREATE TABLE IF NOT EXISTS events (
  id       INTEGER PRIMARY KEY,
  stamp    TEXT NOT NULL,
  order_id TEXT,
  level    TEXT NOT NULL,         -- INFO, WARN, CRITICAL, HALT
  code     INTEGER,
  case_id  TEXT,
  text     TEXT
);
CREATE TABLE IF NOT EXISTS inventory_log (
  id        INTEGER PRIMARY KEY,
  stamp     TEXT NOT NULL,        -- SlotStock.measured_at
  slot_id   TEXT NOT NULL,
  item_code TEXT NOT NULL,
  count     INTEGER,
  level     TEXT NOT NULL,
  source    TEXT NOT NULL,        -- scan, pick, pick_minus_one
  full_scan INTEGER NOT NULL      -- 0 또는 1
);
"""

#: 다른 프로세스가 쓰는 중일 때 기다리는 시간 (s). recorder 의 쓰기는 수 ms 라 넉넉하다
BUSY_TIMEOUT_S = 5.0


# ---------------- 열기 ----------------
def connect_rw(path: str | Path) -> sqlite3.Connection:
    """기록용으로 연다. 폴더와 표가 없으면 만든다.

    [호출] kitting_recorder 가 시작할 때 한 번. 다른 노드는 부르지 않는다 (D06 7절)
    [인자] path: 파일 경로. '~' 는 홈 폴더로 바꾼다
    """
    file = Path(path).expanduser()
    file.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(file), timeout=BUSY_TIMEOUT_S)
    conn.row_factory = sqlite3.Row  # 결과 행을 열 이름으로 읽게 한다 (row["order_id"])
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    return conn


def connect_ro(path: str | Path) -> sqlite3.Connection:
    """읽기 전용으로 연다. 이 연결로는 INSERT 가 실패한다.

    [호출] kitting_dashboard 가 REST 요청마다 (D11 2.1 'SQLite 읽기 전용')
    [예외] 파일이 아직 없으면 sqlite3.OperationalError (recorder 가 한 번도 안 뜬 경우).
           web.py 가 빈 목록으로 바꿔 돌려준다.
    """
    file = Path(path).expanduser().resolve()
    # mode=ro: SQLite 가 파일을 읽기 전용으로 연다. uri=True 여야 이 표기를 알아듣는다.
    conn = sqlite3.connect(file.as_uri() + "?mode=ro", uri=True, timeout=BUSY_TIMEOUT_S)
    conn.row_factory = sqlite3.Row
    return conn


# ---------------- 넣기: 주문 보고서 (D10 8.3) ----------------
def hole_rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    """보고서 하나에서 order_holes 표의 행들을 만든다.

    [반환] 구멍마다 {hole_index, item_code, status, inspect_code}
    [근거] D10 8.3: status 는 skipped_holes, manual_holes, 그 구멍의 마지막 inspect 기록으로
           정한다. ABORTED 주문에서 끝내지 못한 구멍은 FAILED 다.
    [순서] 위에서부터 처음 맞는 것:
           1) skipped_holes 에 있으면 SKIPPED
           2) manual_holes 에 있으면 MANUAL
           3) 마지막 inspect 기록이 있으면 code 0 → DONE, 아니면 FAILED
           4) inspect 기록이 없으면 (머리말 [설계서와의 차이] 1):
              중단된 주문 → FAILED / 그 밖 → 마지막 시도가 0이면 DONE, 아니면 FAILED
    """
    skipped = set(report.get("skipped_holes", []))
    manual = set(report.get("manual_holes", []))
    aborted = report.get("result_name") == codes.ReportResult.ABORTED.name
    rows: list[dict[str, Any]] = []
    for item in report.get("items", []):
        hole = int(item["hole_index"])
        mine = [a for a in report.get("attempts", []) if int(a["hole_index"]) == hole]
        inspects = [a for a in mine if a["stage"] == codes.STAGE_INSPECT]
        # 보고서의 순서가 곧 시간 순서다 (C가 시도마다 뒤에 붙인다, D10 8.1)
        inspect_code = int(inspects[-1]["code"]) if inspects else None
        if hole in skipped:
            status = codes.HOLE_SKIPPED
        elif hole in manual:
            status = codes.HOLE_MANUAL
        elif inspect_code is not None:
            status = codes.HOLE_DONE if inspect_code == 0 else codes.HOLE_FAILED
        elif aborted or not mine:
            status = codes.HOLE_FAILED
        else:
            status = codes.HOLE_DONE if int(mine[-1]["code"]) == 0 else codes.HOLE_FAILED
        rows.append(
            {
                "hole_index": hole,
                "item_code": str(item["item_code"]),
                "status": status,
                "inspect_code": inspect_code,
            }
        )
    return rows


def insert_order_report(conn: sqlite3.Connection, report: dict[str, Any]) -> bool:
    """보고서 하나를 orders, order_holes, attempts 에 넣는다.

    [호출] recorder 가 /task/order_report 를 받을 때마다
    [인자] report: convert.order_report_to_dict() 의 결과
    [반환] 새로 넣었으면 True. 같은 order_id 가 이미 있으면 아무것도 넣지 않고 False.
    [근거] 같은 order_id 를 두 번 받아도 한 번만 저장한다 (11/18 확정, D06 7.3, DT-1).
           /task/order_report 는 transient local, depth 10 이라 recorder 를 다시 켜면
           최근 보고서 10건이 다시 온다.
    """
    # with conn: 블록이 끝나면 commit, 예외가 나면 rollback 한다. 세 표가 함께 들어가거나
    # 함께 빠진다.
    with conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO orders "
            "(order_id, box_type, result, started_at, finished_at, n_attempts) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                report["order_id"],
                report["box_type"],
                report["result_name"],
                report["started_at"],
                report["finished_at"],
                len(report.get("attempts", [])),
            ),
        )
        if cur.rowcount == 0:
            return False  # 이미 있는 주문: 구멍과 시도도 다시 넣지 않는다
        conn.executemany(
            "INSERT INTO order_holes (order_id, hole_index, item_code, status, inspect_code) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                (
                    report["order_id"],
                    r["hole_index"],
                    r["item_code"],
                    r["status"],
                    r["inspect_code"],
                )
                for r in hole_rows(report)
            ],
        )
        conn.executemany(
            "INSERT INTO attempts (order_id, stamp, hole_index, item_code, attempt, stage, "
            "code, case_id, operator_action) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    report["order_id"],
                    a["stamp"],
                    a["hole_index"],
                    a["item_code"],
                    a["attempt"],
                    a["stage"],
                    a["code"],
                    a["case_id"],
                    a["operator_action"],
                )
                for a in report.get("attempts", [])
            ],
        )
    return True


# ---------------- 넣기: 이벤트 (D10 8.3) ----------------
def insert_event(conn: sqlite3.Connection, event: dict[str, Any]) -> None:
    """이벤트 하나를 events 에 넣는다.

    [호출] recorder 가 /task/event 를 받을 때마다
    [인자] event: convert.task_event_to_dict() 의 결과. stamp 가 비면 넣지 않고 ValueError
    [주의] 주문과 무관한 이벤트의 order_id 는 "" 그대로 둔다 (NULL 로 바꾸지 않는다).
    """
    if not event.get("stamp"):
        raise ValueError("이벤트에 시각(stamp)이 없습니다")
    with conn:
        conn.execute(
            "INSERT INTO events (stamp, order_id, level, code, case_id, text) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                event["stamp"],
                event["order_id"],
                event["level_name"],
                event["code"],
                event["case_id"],
                event["text"],
            ),
        )


# ---------------- 넣기: 재고 (D10 8.3) ----------------
def load_last_measured(conn: sqlite3.Connection) -> dict[str, str]:
    """자리마다 마지막으로 기록한 measured_at 을 읽는다.

    [호출] recorder 가 시작할 때 한 번. 결과를 insert_inventory 의 last_measured 로 쓴다
    [반환] {slot_id: stamp}
    [주의] /inventory/state 는 transient local 이라 recorder 를 다시 켜면 마지막 재고표가
           다시 온다. 이 값이 없으면 같은 관찰을 두 번 기록한다.
    """
    rows = conn.execute("SELECT slot_id, MAX(stamp) AS stamp FROM inventory_log GROUP BY slot_id")
    return {row["slot_id"]: row["stamp"] for row in rows}


def insert_inventory(
    conn: sqlite3.Connection, inventory: dict[str, Any], last_measured: dict[str, str]
) -> int:
    """재고표에서 measured_at 이 바뀐 자리만 inventory_log 에 한 행씩 넣는다 (D10 8.3).

    [호출] recorder 가 /inventory/state 를 받을 때마다
    [인자] inventory: convert.inventory_to_dict() 의 결과
           last_measured: {slot_id: 마지막으로 기록한 measured_at}. 이 함수가 고친다
    [반환] 넣은 행 수
    [주의] measured_at 이 "" 인 자리(한 번도 재지 않음)는 넣지 않는다. stamp 가 NOT NULL
           이고, 잰 적 없는 자리는 기록할 관찰이 없기 때문이다.
    """
    full_scan = 1 if inventory.get("full_scan") else 0
    rows = []
    for slot in inventory.get("slots", []):
        stamp = slot.get("measured_at", "")
        if not stamp or last_measured.get(slot["slot_id"]) == stamp:
            continue
        unknown = slot["level_name"] == codes.StockLevel.UNKNOWN.name
        rows.append(
            (
                stamp,
                slot["slot_id"],
                slot["item_code"],
                None if unknown else int(slot["count"]),
                slot["level_name"],
                slot["source"],
                full_scan,
            )
        )
    if rows:
        with conn:
            conn.executemany(
                "INSERT INTO inventory_log (stamp, slot_id, item_code, count, level, source, "
                "full_scan) VALUES (?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
        # 저장이 끝난 뒤에만 기억을 고친다. 실패하면 다음 메시지에서 다시 넣는다.
        for row in rows:
            last_measured[row[1]] = row[0]
    return len(rows)


# ---------------- 읽기 도우미 ----------------
def time_filter(
    column: str, time_from: str | None, time_to: str | None
) -> tuple[list[str], list[Any]]:
    """기간 조건을 SQL 조각과 인자로 만든다 (from <= column < to).

    [인자] time_from, time_to: timeutil.range_bound() 가 만든 UTC 문자열. None 이면 제한 없음
    """
    where: list[str] = []
    args: list[Any] = []
    if time_from:
        where.append(f"{column} >= ?")
        args.append(time_from)
    if time_to:
        where.append(f"{column} < ?")
        args.append(time_to)
    return where, args


def where_clause(parts: Iterable[str]) -> str:
    """조건 조각을 ' WHERE a AND b' 로 잇는다. 조각이 없으면 ""."""
    joined = " AND ".join(parts)
    return f" WHERE {joined}" if joined else ""


def levels_at_or_above(min_level: str | None) -> list[str]:
    """등급 이름 하나를 받아 그 이상인 등급 이름을 모두 돌려준다.

    [인자] min_level: "INFO" | "WARN" | "CRITICAL" | "HALT" (대소문자 무관). None·"" 이면 전체
    [반환] 예: "WARN" → ["WARN", "CRITICAL", "HALT"]  (오류 이력은 WARN 이상, D11 8.2)
    [예외] 모르는 이름이면 ValueError
    """
    if not min_level:
        return [level.name for level in codes.EventLevel]
    try:
        floor = codes.EventLevel[min_level.strip().upper()]
    except KeyError:
        raise ValueError(f"모르는 등급입니다: {min_level}") from None
    return [level.name for level in codes.EventLevel if level >= floor]


# ---------------- 읽기: 주문 (D11 8.1) ----------------
def query_orders(
    conn: sqlite3.Connection,
    time_from: str | None = None,
    time_to: str | None = None,
    result: str | None = None,
) -> list[dict[str, Any]]:
    """주문 목록을 새 것부터 돌려준다 (GET /api/orders).

    [인자] time_from, time_to: started_at 기준 기간 (UTC 문자열)
           result: "COMPLETE" | "PARTIAL" | "ABORTED" | "FAILED". None·"" 이면 전체
    [반환] 주문마다 {order_id, box_type, result, started_at, finished_at, duration_s,
           n_attempts, n_buttons(관리자 버튼 수), n_manual(수동 처리 구멍 수)}
    """
    where, args = time_filter("o.started_at", time_from, time_to)
    if result:
        where.append("o.result = ?")
        args.append(result.strip().upper())
    sql = (
        "SELECT o.order_id, o.box_type, o.result, o.started_at, o.finished_at, o.n_attempts, "
        " (SELECT COUNT(*) FROM attempts a WHERE a.order_id = o.order_id "
        "    AND COALESCE(a.operator_action, '') <> '') AS n_buttons, "
        " (SELECT COUNT(*) FROM order_holes h WHERE h.order_id = o.order_id "
        "    AND h.status = 'MANUAL') AS n_manual "
        "FROM orders o" + where_clause(where) + " ORDER BY o.started_at DESC"
    )
    orders = []
    for row in conn.execute(sql, args):
        order = dict(row)
        order["duration_s"] = round(duration_s(order["started_at"], order["finished_at"]), 1)
        orders.append(order)
    return orders


def query_order_detail(conn: sqlite3.Connection, order_id: str) -> dict[str, Any] | None:
    """주문 하나의 상세를 돌려준다 (GET /api/orders/{order_id}).

    [반환] {order: {...}, holes: [...], attempts: [...]}. 없는 주문이면 None.
           영상 목록(images)은 파일을 보는 report_files.list_images 가 따로 붙인다.
    """
    row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    if row is None:
        return None
    order = dict(row)
    order["duration_s"] = round(duration_s(order["started_at"], order["finished_at"]), 1)
    holes = conn.execute(
        "SELECT hole_index, item_code, status, inspect_code FROM order_holes "
        "WHERE order_id = ? ORDER BY hole_index",
        (order_id,),
    )
    attempts = conn.execute(
        "SELECT stamp, hole_index, item_code, attempt, stage, code, case_id, operator_action "
        "FROM attempts WHERE order_id = ? ORDER BY id",
        (order_id,),
    )
    return {
        "order": order,
        "holes": [dict(r) for r in holes],
        "attempts": [dict(r) for r in attempts],
    }


# ---------------- 읽기: 이벤트 (D11 5.3, 8.2) ----------------
def query_events(
    conn: sqlite3.Connection,
    min_level: str | None = None,
    time_from: str | None = None,
    time_to: str | None = None,
    case_id: str | None = None,
    order_id: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """이벤트 목록을 새 것부터 돌려준다 (GET /api/events).

    [인자] min_level: 이 등급 이상만 (오류 이력은 "WARN", D11 8.2)
           case_id, order_id: 같은 값만. None·"" 이면 전체
           limit: 최대 행 수 (메시지 목록은 50, D11 5.3). None 이면 전체
    [반환] 이벤트마다 {id, stamp, order_id, level, code, case_id, text}
    [예외] min_level 이 모르는 이름이면 ValueError
    """
    where, args = time_filter("stamp", time_from, time_to)
    levels = levels_at_or_above(min_level)
    if len(levels) < len(codes.EventLevel):
        where.append("level IN (" + ", ".join("?" for _ in levels) + ")")
        args.extend(levels)
    if case_id:
        where.append("case_id = ?")
        args.append(case_id.strip())
    if order_id:
        where.append("order_id = ?")
        args.append(order_id.strip())
    sql = (
        "SELECT id, stamp, order_id, level, code, case_id, text FROM events"
        + where_clause(where)
        + " ORDER BY stamp DESC, id DESC"
    )
    if limit is not None:
        sql += " LIMIT ?"
        args.append(int(limit))
    return [dict(row) for row in conn.execute(sql, args)]


# ---------------- 읽기: 기간 내보내기 (D11 8.4) ----------------
def query_attempts(
    conn: sqlite3.Connection, time_from: str | None = None, time_to: str | None = None
) -> list[dict[str, Any]]:
    """기간 안의 시도 기록을 시간 순서로 돌려준다 (GET /api/export.csv 의 재료).

    [반환] 시도마다 {stamp, order_id, hole_index, item_code, attempt, stage, code, case_id,
           operator_action}
    """
    where, args = time_filter("stamp", time_from, time_to)
    sql = (
        "SELECT stamp, order_id, hole_index, item_code, attempt, stage, code, case_id, "
        "operator_action FROM attempts" + where_clause(where) + " ORDER BY stamp, id"
    )
    return [dict(row) for row in conn.execute(sql, args)]
