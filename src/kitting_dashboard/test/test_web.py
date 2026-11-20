"""
==============================================================================
test_web.py
HTTP·WebSocket 서버(web.py)가 URL 과 순수 모듈을 바르게 잇는지 확인한다.

[사용] fastapi 와 그 시험 도구가 설치된 환경에서만 돌아간다. 없으면 건너뛴다(skip).
         cd src/kitting_dashboard && python3 -m pytest test/test_web.py -q
[근거] D11 9.2 (서버 API), D11 10절 GT-4(연결 직후 마지막 값)·GT-9(estop 요청)
[주의] ROS 는 쓰지 않는다. 서비스 호출은 가짜 backend 가 대신한다.
==============================================================================
"""

from pathlib import Path

import pytest

# importorskip: fastapi 가 없으면 이 파일의 시험을 모두 건너뛴다.
# fastapi.testclient 는 버전에 따라 requests 나 httpx 가 더 필요하다. 그것이 없어도 건너뛴다.
pytest.importorskip("fastapi")
testclient = pytest.importorskip("fastapi.testclient")

from kitting_dashboard import db, hub, report_files, web, webfiles  # noqa: E402
from kitting_dashboard import ws_messages as wsm  # noqa: E402


class FakeBackend:
    """서비스 호출 대신 정해진 reply 를 돌려주는 가짜 backend."""

    def __init__(self) -> None:
        #: 받은 요청 기록 [(kind, fields)]
        self.calls: list = []

    async def handle_request(self, kind, req_id, fields):
        """estop 은 성공, 나머지는 OK 를 돌려준다."""
        self.calls.append((kind, fields))
        if kind == wsm.REQ_ESTOP:
            return wsm.trigger_reply(req_id, True, "stopped")
        return wsm.make_reply(req_id, 0, "", {"order_id": "ORD-0001"})


# @pytest.fixture: 시험 함수의 인자 이름으로 넘겨받는 준비물을 만든다.
@pytest.fixture
def client(tmp_path, ui, report):
    """보고서 한 건이 저장된 임시 기록 폴더로 서버를 띄운 시험용 클라이언트."""
    conn = db.connect_rw(report_files.db_path(tmp_path))
    db.insert_order_report(conn, report)
    conn.close()
    report_files.write_report_files(tmp_path, report)
    the_hub = hub.Hub()
    the_hub.publish_threadsafe("state", {"state_name": "IDLE"})
    backend = FakeBackend()
    app = web.create_app(
        hub=the_hub,
        ui=ui,
        backend=backend,
        data_dir=str(tmp_path),
        static_dir=Path(webfiles.__file__).resolve().parent / "static",
        video={"port": 8080},
        service_timeout_s=5.0,
        log_info=lambda text: None,  # lambda: 아무것도 하지 않는 짧은 함수 (로그를 버린다)
        log_warn=lambda text: None,
    )
    # with: 블록 안에서 서버의 시작·종료 처리가 돈다.
    with testclient.TestClient(app) as test_client:
        test_client.backend = backend
        yield test_client


def test_index_and_static(client) -> None:
    """GET / 는 화면을 주고, 화면 폴더 밖 경로는 404 다."""
    assert client.get("/").status_code == 200
    assert "E-STOP" in client.get("/").text
    assert client.get("/static/js/core.js").status_code == 200
    assert client.get("/static/none.js").status_code == 404


def test_api_config(client) -> None:
    """GET /api/config: products, boxes, 문구, 영상 설정이 있다."""
    data = client.get("/api/config").json()
    assert len(data["products"]) == 9 and "BASIC" in data["boxes"]
    assert data["texts"]["no_reply"].startswith("서버가 응답하지 않습니다")
    assert data["video"] == {"port": 8080}


def test_api_orders_events_stats(client) -> None:
    """기록 조회: 주문 목록과 상세, 통계가 SQLite 에서 읽힌다."""
    orders = client.get("/api/orders").json()
    assert [o["order_id"] for o in orders] == ["ORD-0007"]
    assert client.get("/api/orders", params={"from": "2026-11-26"}).json() == []
    detail = client.get("/api/orders/ORD-0007").json()
    assert len(detail["holes"]) == 9 and detail["images"] == []
    assert client.get("/api/orders/ORD-9999").status_code == 404
    assert client.get("/api/events", params={"level": "WARN"}).json() == []
    assert client.get("/api/events", params={"level": "FATAL"}).status_code == 400
    assert client.get("/api/stats").json()["n_orders"] == 1
    assert client.get("/api/stats", params={"from": "어제"}).status_code == 400


def test_downloads(client) -> None:
    """내려받기: 보고서 JSON·CSV 와 기간 내보내기 CSV."""
    assert client.get("/api/reports/ORD-0007.json").json()["result"] == "PARTIAL"
    assert client.get("/api/reports/ORD-0007.csv").status_code == 200
    assert client.get("/api/reports/ORD-9999.json").status_code == 404
    export = client.get("/api/export.csv")
    assert export.status_code == 200 and "time_kst" in export.text
    assert client.get("/images/ORD-0007/none.jpg").status_code == 404


def test_gt4_gt9_websocket(client) -> None:
    """GT-4: 연결하면 마지막 상태가 먼저 온다. GT-9: estop 요청에 reply 가 돌아온다."""
    with client.websocket_connect("/ws") as ws:
        first = ws.receive_json()
        assert first == {"type": "state", "data": {"state_name": "IDLE"}}
        ws.send_json({"type": "estop", "req_id": 1})
        reply = ws.receive_json()
        assert (reply["type"], reply["req_id"], reply["code"]) == ("reply", 1, 0)
        ws.send_json({"type": "go_pose", "req_id": 2, "data": {}})  # 없는 요청
        assert ws.receive_json()["code"] == 404
    assert [kind for kind, _ in client.backend.calls] == ["estop"]
