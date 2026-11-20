"""
==============================================================================
web.py
대시보드의 HTTP·WebSocket 서버(FastAPI)를 만든다. ROS 를 모르는 얇은 접착층이다.

판단과 계산은 순수 모듈(db, stats, report_files, ws_messages, hub, texts ...)에 있고,
ROS 서비스 호출은 node.py 가 넘겨준 backend 가 한다. 이 파일은 URL 과 그 함수들을 잇는다.

[연결] (D11 9.2, 포트 8000)
  HTTP
    GET /                              화면 (static/index.html)
    GET /static/{경로}                 화면의 CSS, JS
    GET /api/config                    화면에 필요한 products, boxes, 문구, 영상 설정
    GET /api/orders?from=&to=&result=  주문 목록
    GET /api/orders/{order_id}         주문 상세 (구멍, 시도, 영상 목록)
    GET /api/events?level=&from=&to=   이벤트 목록 (level 은 '그 등급 이상')
    GET /api/stats?from=&to=           통계
    GET /api/reports/{order_id}.json   보고서 파일 (.csv 도 같음)
    GET /api/export.csv?from=&to=      기간 내보내기 (시도와 이벤트)
    GET /images/{order_id}/{file}      검사·실패 영상
  WebSocket /ws
    서버 → 브라우저  state | event | prompt | inventory | robot | report  (hub.py)
    브라우저 → 서버  submit_order | operator_command | request_scan | estop (ws_messages.py)
    서버 → 브라우저  reply
[설정] SQLite 는 읽기 전용으로만 연다 (요청마다 열고 닫는다). 쓰기는 recorder 만 한다.
[사용] app = create_app(hub=..., ui=..., backend=..., data_dir=..., static_dir=..., ...)
[근거] D11 2.1·2.2(안 2, 제안)·9.2, D06 7절, FR-602·603
[설계서와의 차이]
    1) 서버 구성은 미정이다 (D11 11절 1번). 이 파일은 제안인 안 2(FastAPI + rclpy)를
       구현했다. 안 1(rosbridge)로 정해지면 이 파일과 node.py 의 서버 부분을 바꾼다.
    2) D11 9.2에 없는 것: GET /static/{경로} (화면 파일을 나눠 두려고),
       /api/events 의 case_id, order_id, limit 인자 (D11 5.3의 '최근 50개'와 8.2의
       '사례로 걸러 보기'에 필요).
    3) from, to 는 UTC ISO 8601 이고, 날짜만 적으면(2026-11-25) 한국 시간의 그 날이다.
==============================================================================
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path

# Protocol: '이런 함수를 가진 객체면 된다'는 약속만 적는 틀이다 (상속하지 않아도 된다).
# Optional[str]: 'str 또는 None'. URL 인자에는 str | None 대신 이 표기를 쓴다. Ubuntu 22.04
# 의 python3-fastapi(pydantic 1.8)가 str | None 표기를 알아듣지 못하기 때문이다.
from typing import Any, Callable, Optional, Protocol

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

from kitting_dashboard import db, order_form, report_files, stats, texts, webfiles
from kitting_dashboard import ws_messages as wsm
from kitting_dashboard.codes import ALL_COMMANDS
from kitting_dashboard.config import UiConfig
from kitting_dashboard.hub import TYPE_INVENTORY, TYPE_STATE, Hub
from kitting_dashboard.timeutil import range_bound

#: 메시지 목록에 채우는 이벤트 수의 기본값 (D11 5.3 '최근 50개')
DEFAULT_EVENT_LIMIT = 50
#: /api/events 의 limit 상한. 화면이 실수로 전부 달라고 해도 서버가 버티게 한다
MAX_EVENT_LIMIT = 5000


class Backend(Protocol):
    """ROS 서비스를 대신 불러 주는 쪽 (node.py 의 KittingDashboard 가 구현한다)."""

    async def handle_request(
        self, kind: str, req_id: Any, fields: dict[str, Any]
    ) -> dict[str, Any]:
        """요청 하나를 서비스로 부르고 reply 메시지(dict)를 돌려준다. 5초 제한을 지킨다."""
        ...


def create_app(
    *,
    hub: Hub,
    ui: UiConfig,
    backend: Backend,
    data_dir: str,
    static_dir: Path,
    video: dict[str, Any],
    service_timeout_s: float,
    log_info: Callable[[str], None],
    log_warn: Callable[[str], None],
) -> FastAPI:
    """FastAPI 앱을 만든다.

    [호출] node.py 가 시작할 때 한 번
    [인자] 인자 목록의 * 는 '모두 이름을 붙여 넘긴다'는 뜻이다 (순서를 헷갈리지 않게).
           hub: 토픽 값을 나눠 주는 곳 / ui: products·boxes 설정
           backend: 서비스 호출 대행 / data_dir: 기록 폴더 (~/kitting_data)
           static_dir: 화면 파일 폴더 / video: 영상 주소 설정 (node.py 가 파라미터로 만듦)
           service_timeout_s: 서비스 응답 제한 (s). 화면이 기다리는 시간을 맞추려고 내려준다
           log_info, log_warn: ROS 로거의 함수 (print 를 쓰지 않는다)
    """
    # TODO(D): 서버 구성은 미정이다 (D11 11절 1번, D05 9절 3번). 지금은 제안인 안 2다.
    #          안 1(rosbridge + roslibjs)로 정해지면 이 파일은 기록 조회와 내려받기만 남긴다.
    app = FastAPI(title="kitting_dashboard", docs_url=None, redoc_url=None)
    db_file = report_files.db_path(data_dir)

    # ---------------- 공통 도우미 ----------------
    def read_db(query: Callable[[sqlite3.Connection], Any], empty: Any) -> Any:
        """SQLite 를 읽기 전용으로 열어 query 를 돌리고 닫는다.

        [반환] 파일이나 표가 아직 없으면 empty (recorder 가 한 번도 안 뜬 경우)
        """
        try:
            conn = db.connect_ro(db_file)
        except sqlite3.OperationalError:
            return empty
        try:
            return query(conn)
        except sqlite3.OperationalError as e:
            log_warn(f"SQLite 조회 실패: {e}")
            return empty
        finally:
            conn.close()

    def bounds(time_from: str | None, time_to: str | None) -> tuple[str | None, str | None]:
        """from, to 인자를 UTC 문자열로 바꾼다. 형식이 틀리면 400 으로 돌려준다."""
        try:
            return range_bound(time_from), range_bound(time_to, end=True)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=f"시각 형식이 틀렸습니다: {e}") from e

    def file_response(path: Path | None, download_name: str = "") -> Response:
        """파일 하나를 통째로 읽어 돌려준다. 없으면 404.

        [주의] FileResponse 를 쓰지 않는다. Ubuntu 22.04 의 python3-fastapi 는 그 기능에
               aiofiles 패키지가 따로 필요하다. 파일이 작아서 통째로 읽어도 된다.
        """
        if path is None:
            raise HTTPException(status_code=404, detail="파일이 없습니다")
        headers = {}
        if download_name:
            headers["Content-Disposition"] = f'attachment; filename="{download_name}"'
        return Response(path.read_bytes(), media_type=webfiles.media_type(path), headers=headers)

    # @app.on_event("startup"): 서버가 뜬 직후 한 번 불리는 함수로 등록한다.
    @app.on_event("startup")
    async def _attach_loop() -> None:
        """웹 서버의 asyncio 루프를 hub 에 알려 준다. 이때부터 토픽 값이 브라우저로 나간다."""
        hub.attach_loop(asyncio.get_event_loop())

    # ---------------- 화면 파일 (D11 2.3) ----------------
    # @app.get(경로): 그 URL 의 GET 요청을 아래 함수가 처리하게 등록한다.
    @app.get("/")
    def index() -> Response:
        """화면 (한 페이지에 탭 네 개)."""
        return file_response(webfiles.resolve_static(static_dir, webfiles.INDEX_FILE))

    @app.get("/static/{relative:path}")
    def static_file(relative: str) -> Response:
        """화면의 CSS 와 JS. 폴더 밖 경로는 404 다 (webfiles.resolve_static)."""
        return file_response(webfiles.resolve_static(static_dir, relative))

    # ---------------- 설정 (D11 9.2) ----------------
    @app.get("/api/config")
    def api_config() -> dict[str, Any]:
        """화면에 필요한 products, boxes 값과 문구 표, 영상 주소 설정."""
        return {
            **ui.to_dict(),  # ** : dict 의 내용을 풀어서 넣는다
            "texts": texts.all_texts(),
            "commands": list(ALL_COMMANDS),
            "video": video,
            "service_timeout_s": service_timeout_s,
        }

    # ---------------- 기록 조회 (D11 8절, 9.2) ----------------
    # Query(alias="from"): URL 인자 이름이 파이썬 예약어(from)라 다른 변수 이름으로 받는다.
    @app.get("/api/orders")
    def api_orders(
        time_from: Optional[str] = Query(None, alias="from"),
        time_to: Optional[str] = Query(None, alias="to"),
        result: Optional[str] = Query(None),
    ) -> list[dict[str, Any]]:
        """주문 목록 (새 것부터). result 는 COMPLETE | PARTIAL | ABORTED | FAILED."""
        start, end = bounds(time_from, time_to)
        return read_db(lambda conn: db.query_orders(conn, start, end, result), [])

    @app.get("/api/orders/{order_id}")
    def api_order_detail(order_id: str) -> dict[str, Any]:
        """주문 상세: 구멍별 품목과 상태, 시도 기록, 영상 파일 이름 목록."""
        detail = read_db(lambda conn: db.query_order_detail(conn, order_id), None)
        if detail is None:
            raise HTTPException(status_code=404, detail="없는 주문입니다")
        detail["images"] = report_files.list_images(data_dir, order_id)
        return detail

    @app.get("/api/events")
    def api_events(
        level: Optional[str] = Query(None),
        time_from: Optional[str] = Query(None, alias="from"),
        time_to: Optional[str] = Query(None, alias="to"),
        case_id: Optional[str] = Query(None),
        order_id: Optional[str] = Query(None),
        limit: int = Query(DEFAULT_EVENT_LIMIT, ge=1, le=MAX_EVENT_LIMIT),
    ) -> list[dict[str, Any]]:
        """이벤트 목록 (새 것부터). level=WARN 이면 WARN 이상이다 (D11 8.2)."""
        start, end = bounds(time_from, time_to)
        try:
            db.levels_at_or_above(level)  # 등급 이름을 먼저 확인해 400 으로 알린다
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return read_db(
            lambda conn: db.query_events(conn, level, start, end, case_id, order_id, limit), []
        )

    @app.get("/api/stats")
    def api_stats(
        time_from: Optional[str] = Query(None, alias="from"),
        time_to: Optional[str] = Query(None, alias="to"),
    ) -> dict[str, Any]:
        """통계: 성공률, 사이클 시간, 자동 복구율, 사례별 횟수 (D11 8.3, FR-605)."""
        start, end = bounds(time_from, time_to)
        return read_db(lambda conn: stats.compute_stats(conn, start, end), {"n_orders": 0})

    # ---------------- 내려받기 (D11 8.4) ----------------
    @app.get("/api/reports/{file_name}")
    def api_report(file_name: str) -> Response:
        """recorder 가 만든 보고서 파일을 그대로 내려준다. 예: /api/reports/ORD-0007.json"""
        # rpartition("."): 마지막 점을 기준으로 (앞, ".", 뒤) 세 토막으로 나눈다.
        order_id, _, extension = file_name.rpartition(".")
        path = report_files.find_report_file(data_dir, order_id, extension)
        return file_response(path, download_name=file_name if path else "")

    @app.get("/api/export.csv")
    def api_export(
        time_from: Optional[str] = Query(None, alias="from"),
        time_to: Optional[str] = Query(None, alias="to"),
    ) -> Response:
        """기간 안의 attempts 와 events 를 CSV 하나로 내보낸다 (QA Sheet 용, NFR-11)."""
        start, end = bounds(time_from, time_to)
        attempts = read_db(lambda conn: db.query_attempts(conn, start, end), [])
        events = read_db(lambda conn: db.query_events(conn, None, start, end), [])
        text = report_files.build_export_csv(attempts, events)
        return Response(
            # utf-8-sig: 엑셀이 한글을 알아보게 앞에 BOM 을 붙인다.
            text.encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="kitting_export.csv"'},
        )

    @app.get("/images/{order_id}/{file_name}")
    def image(order_id: str, file_name: str) -> Response:
        """검사·실패 시점 영상 (recorder 가 저장한 JPEG)."""
        return file_response(report_files.find_image_file(data_dir, order_id, file_name))

    # ---------------- WebSocket (D11 9.2) ----------------
    def warn_if_form_mismatch(fields: dict[str, Any]) -> None:
        """화면이 막았어야 할 주문이 왔으면 경고를 남긴다. 주문은 그대로 C에 넘긴다.

        [근거] D11 4.2: 401은 보통 화면과 설정 파일이 어긋났을 때만 나온다.
        """
        inventory = hub.last.get(TYPE_INVENTORY, {})
        state = hub.last.get(TYPE_STATE, {})
        check = order_form.check_order(
            fields["box_type"],
            fields["items"],
            ui,
            inventory.get("slots"),
            state.get("state_name"),
        )
        if not check.ok:
            log_warn(
                "화면이 막았어야 할 주문이 들어왔습니다 (화면과 설정이 어긋났는지 확인): "
                + " / ".join(check.errors)
            )

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        """브라우저 하나와의 연결. 토픽 값을 보내고, 요청을 받아 reply 를 돌려준다."""
        await websocket.accept()
        queue = hub.subscribe()  # 마지막 state, prompt, inventory, robot 이 미리 담겨 있다
        log_info(f"브라우저 연결 (지금 {hub.client_count}개)")
        #: 두 작업(토픽 전달, reply)이 같은 소켓에 동시에 쓰지 않게 하는 잠금
        send_lock = asyncio.Lock()

        async def send(message: dict[str, Any]) -> None:
            """메시지 하나를 JSON 으로 보낸다."""
            async with send_lock:
                await websocket.send_text(json.dumps(message, ensure_ascii=False))

        async def pump() -> None:
            """hub 의 줄에서 꺼내 브라우저로 보내는 일을 되풀이한다."""
            while True:
                await send(await queue.get())

        async def answer(message: Any) -> None:
            """요청 하나를 처리해 reply 를 보낸다.

            [주의] 요청마다 따로 도는 작업이다. 앞선 요청이 5초를 기다리는 동안에도
                   E-STOP 은 곧바로 나간다.
            """
            try:
                try:
                    kind, req_id, fields = wsm.parse_request(message)
                except wsm.RequestError as e:
                    await send(wsm.make_reply(getattr(e, "req_id", None), e.code, e.reason))
                    return
                if kind == wsm.REQ_SUBMIT_ORDER:
                    warn_if_form_mismatch(fields)
                await send(await backend.handle_request(kind, req_id, fields))
            except asyncio.CancelledError:
                raise  # 연결이 끊겨 취소된 것은 그대로 올린다
            except Exception as e:  # noqa: BLE001  한 요청의 오류로 연결 전체가 죽지 않게 한다
                log_warn(f"요청 처리 실패: {e!r}")

        pump_task = asyncio.ensure_future(pump())
        tasks: set[asyncio.Future[None]] = set()
        try:
            while True:
                text = await websocket.receive_text()
                try:
                    message = json.loads(text)
                except ValueError:
                    continue  # JSON 이 아닌 글자는 버린다
                task = asyncio.ensure_future(answer(message))
                tasks.add(task)
                task.add_done_callback(tasks.discard)  # 끝난 작업은 목록에서 뺀다
        except WebSocketDisconnect:
            pass  # 브라우저를 닫은 것은 정상이다
        finally:
            hub.unsubscribe(queue)
            pump_task.cancel()
            for task in tasks:
                task.cancel()
            log_info(f"브라우저 연결 끊김 (지금 {hub.client_count}개)")

    return app
