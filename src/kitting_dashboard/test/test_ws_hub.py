"""
==============================================================================
test_ws_hub.py
WebSocket 메시지 모양(ws_messages.py)과 나눠 주기(hub.py)의 시험이다. ROS 없이 돌아간다.

[사용] cd src/kitting_dashboard && python3 -m pytest test/test_ws_hub.py -q
[근거] D11 9.2 (메시지 모양, 연결 직후 마지막 값, 로봇 상태 초당 2번, 5초 응답 없음),
       D11 10절 GT-3(버튼 요청)·GT-4(다시 연결)·GT-9(화면 E-STOP)
[주의] GT-3·4·9의 본 시험은 mode:=fake 로 브라우저를 띄워 하는 것이다 (M3).
       여기서는 서버 쪽 규칙만 확인한다.
==============================================================================
"""

import asyncio

import pytest

from kitting_dashboard import hub as hub_mod
from kitting_dashboard import ws_messages as wsm


# ---------------- 요청 다듬기 (D11 9.2, D07 6.4) ----------------
def test_submit_order_request() -> None:
    """submit_order: SubmitOrder 요청 필드(box_type, items)로 다듬는다."""
    message = {
        "type": "submit_order",
        "req_id": 12,
        "data": {"box_type": "BASIC", "items": [{"hole_index": 0, "item_code": "2x2_red"}]},
    }
    kind, req_id, fields = wsm.parse_request(message)
    assert (kind, req_id) == ("submit_order", 12)
    assert fields == {"box_type": "BASIC", "items": [{"hole_index": 0, "item_code": "2x2_red"}]}


@pytest.mark.parametrize(
    "data",
    [
        None,
        {"box_type": "", "items": []},
        {"box_type": "BASIC", "items": [{"hole_index": -1, "item_code": "2x2_red"}]},
        {"box_type": "BASIC", "items": [{"hole_index": 256, "item_code": "2x2_red"}]},
        {"box_type": "BASIC", "items": [{"hole_index": True, "item_code": "2x2_red"}]},
        {"box_type": "BASIC", "items": [{"hole_index": 0, "item_code": ""}]},
        {"box_type": "BASIC", "items": ["2x2_red"]},
    ],
)
def test_bad_submit_order_is_401(data) -> None:
    """모양이 틀린 주문은 C에 넘기지 않고 401 로 돌려준다. req_id 는 그대로 붙는다."""
    with pytest.raises(wsm.RequestError) as caught:
        wsm.parse_request({"type": "submit_order", "req_id": 7, "data": data})
    assert caught.value.code == 401 and caught.value.req_id == 7


def test_gt3_operator_command_request() -> None:
    """GT-3: 버튼 요청은 prompt_id, command, area_clear_confirmed 를 그대로 넘긴다."""
    data = {"prompt_id": "ORD-0007-P2", "command": "RETRY", "area_clear_confirmed": True}
    _, _, fields = wsm.parse_request({"type": "operator_command", "req_id": 1, "data": data})
    assert fields == data
    # 확인란을 체크하지 않았거나 값이 없으면 false 다. 서버가 대신 true 로 바꾸지 않는다.
    for unchecked in ({}, {"area_clear_confirmed": False}, {"area_clear_confirmed": "true"}):
        data = {"prompt_id": "P", "command": "NEXT", **unchecked}
        assert wsm.normalize("operator_command", data)["area_clear_confirmed"] is False


@pytest.mark.parametrize("command", ["", "retry", "HOME", None])
def test_gt3_unknown_button_is_404(command) -> None:
    """GT-3: D07의 여섯 가지가 아닌 버튼은 404 로 돌려준다."""
    with pytest.raises(wsm.RequestError) as caught:
        wsm.normalize("operator_command", {"prompt_id": "P", "command": command})
    assert caught.value.code == 404


def test_all_six_commands_are_accepted() -> None:
    """RESET(11/19 추가)까지 여섯 버튼을 모두 받는다."""
    for command in ("RETRY", "NEXT", "MANUAL_DONE", "ABORT", "RESTOCK_DONE", "RESET"):
        data = {"prompt_id": "P", "command": command}
        assert wsm.normalize("operator_command", data)["command"] == command


def test_request_scan_request() -> None:
    """request_scan: slot_ids 를 비우면 전체, 한 자리만 넣으면 [다시 보기] 다 (D11 7.2)."""
    assert wsm.normalize("request_scan", {"area_clear_confirmed": True}) == {
        "slot_ids": [],
        "area_clear_confirmed": True,
    }
    one = wsm.normalize("request_scan", {"slot_ids": ["S5"], "area_clear_confirmed": True})
    assert one["slot_ids"] == ["S5"]
    with pytest.raises(wsm.RequestError):
        wsm.normalize("request_scan", {"slot_ids": "S5"})


def test_gt9_estop_needs_no_data() -> None:
    """GT-9: estop 은 요청 필드가 없다. data 가 없거나 이상해도 그대로 받는다."""
    assert wsm.parse_request({"type": "estop", "req_id": 3}) == ("estop", 3, {})
    assert wsm.parse_request({"type": "estop", "req_id": 4, "data": "x"}) == ("estop", 4, {})


@pytest.mark.parametrize("message", [None, [], "estop", {"type": "go_pose", "req_id": 1}, {}])
def test_only_four_request_types(message) -> None:
    """화면이 부를 수 있는 것은 네 가지뿐이다. 다른 요청은 404 로 돌려준다 (D11 2.1)."""
    assert wsm.REQUEST_TYPES == ("submit_order", "operator_command", "request_scan", "estop")
    with pytest.raises(wsm.RequestError) as caught:
        wsm.parse_request(message)
    assert caught.value.code == 404


# ---------------- 응답 만들기 (D11 9.2) ----------------
def test_reply_shape() -> None:
    """reply 는 D11 9.2의 모양이다: type, req_id, code, reason, data."""
    reply = wsm.make_reply(12, 0, "", {"order_id": "ORD-0008"})
    assert reply == {
        "type": "reply",
        "req_id": 12,
        "code": 0,
        "reason": "",
        "data": {"order_id": "ORD-0008"},
    }


def test_timeout_reply_is_no_response() -> None:
    """5초 안에 응답이 없으면 '응답 없음'으로 돌려준다 (D11 9.2). 코드는 206 이다 (제안)."""
    reply = wsm.timeout_reply(5)
    assert (reply["code"], reply["reason"]) == (206, "응답 없음")
    assert reply["data"] == {"timeout": True}


def test_gt9_estop_reply() -> None:
    """GT-9: Trigger 응답(success, message)을 reply 로 옮긴다. 실패는 0이 아닌 코드다."""
    ok = wsm.trigger_reply(3, True, "stopped")
    assert ok["code"] == 0 and ok["data"] == {"success": True, "message": "stopped"}
    failed = wsm.trigger_reply(3, False, "명령 서버에 닿지 않음")
    assert failed["code"] != 0 and failed["reason"] == "명령 서버에 닿지 않음"


# ---------------- 나눠 주기 (hub.py) ----------------
def _drain(queue) -> list:
    """줄에 쌓인 메시지를 모두 꺼낸다."""
    items = []
    while not queue.empty():
        items.append(queue.get_nowait())
    return items


def test_gt4_new_browser_gets_last_values_first() -> None:
    """GT-4: 브라우저가 연결하면 마지막 state, prompt, inventory, robot 을 곧바로 받는다."""

    # async def: asyncio 루프 안에서 도는 함수. asyncio.run 이 루프를 만들어 돌린다.
    async def scenario() -> list:
        hub = hub_mod.Hub()
        hub.publish("robot", {"connected": True})
        hub.publish("event", {"text": "지난 이벤트"})  # 이벤트는 기억하지 않는다
        hub.publish("inventory", {"slots": [], "full_scan": False, "stamp": "t1"})
        hub.publish("prompt", {"active": True, "prompt_id": "P1"})
        hub.publish("state", {"state_name": "WAITING_OPERATOR"})
        hub.publish("state", {"state_name": "RUNNING"})  # 마지막 값만 남는다
        return _drain(hub.subscribe())

    messages = asyncio.run(scenario())
    assert [m["type"] for m in messages] == ["state", "prompt", "inventory", "robot"]
    assert messages[0]["data"] == {"state_name": "RUNNING"}
    assert messages[1]["data"]["prompt_id"] == "P1"


def test_live_messages_reach_every_browser() -> None:
    """연결된 모든 브라우저가 같은 메시지를 받는다. 끊긴 브라우저는 받지 않는다."""

    async def scenario() -> tuple:
        hub = hub_mod.Hub()
        first, second = hub.subscribe(), hub.subscribe()
        hub.publish("event", {"text": "구멍 3 완료"})
        hub.unsubscribe(second)
        hub.publish("report", {"order_id": "ORD-0007"})
        return _drain(first), _drain(second), hub.client_count

    first, second, count = asyncio.run(scenario())
    assert [m["type"] for m in first] == ["event", "report"]
    assert [m["type"] for m in second] == ["event"]
    assert count == 1


def test_robot_status_is_throttled_to_2hz() -> None:
    """D11 9.2: /robot/status(10 Hz)는 초당 2번까지만 보낸다. 마지막 값은 늘 기억한다."""
    now = [0.0]
    # lambda: 이름 없는 짧은 함수. 여기서는 가짜 시계다.
    throttle = hub_mod.Throttle(0.5, clock=lambda: now[0])
    sent = 0
    for tick in range(20):  # 10 Hz 로 2초
        now[0] = tick * 0.1
        sent += throttle.allow()
    assert sent == 4

    async def scenario() -> tuple:
        hub = hub_mod.Hub(robot_min_interval_s=3600.0)
        queue = hub.subscribe()
        for i in range(5):
            hub.publish("robot", {"seq": i})
        return _drain(queue), hub.last["robot"]

    messages, last = asyncio.run(scenario())
    assert len(messages) == 1 and last == {"seq": 4}


def test_inventory_carries_last_full_scan_time() -> None:
    """D11 7.2: 전체 재고파악 시각을 기억해, 일부 자리만 갱신된 재고표에도 붙여 보낸다."""

    async def scenario() -> list:
        hub = hub_mod.Hub()
        queue = hub.subscribe()
        hub.publish("inventory", {"slots": [], "full_scan": False, "stamp": "t0"})
        hub.publish("inventory", {"slots": [], "full_scan": True, "stamp": "t1"})
        hub.publish("inventory", {"slots": [], "full_scan": False, "stamp": "t2"})
        return [m["data"]["last_full_scan"] for m in _drain(queue)]

    assert asyncio.run(scenario()) == ["", "t1", "t1"]


def test_slow_browser_does_not_grow_memory() -> None:
    """줄이 가득 차면 가장 오래된 메시지를 버린다 (멈춘 브라우저가 서버를 막지 않게)."""

    async def scenario() -> list:
        hub = hub_mod.Hub()
        queue = hub.subscribe()
        for i in range(hub_mod.QUEUE_SIZE + 10):
            hub.publish("event", {"seq": i})
        return _drain(queue)

    messages = asyncio.run(scenario())
    assert len(messages) == hub_mod.QUEUE_SIZE
    assert messages[-1]["data"]["seq"] == hub_mod.QUEUE_SIZE + 9


def test_publish_from_other_thread_before_server_starts() -> None:
    """웹 서버가 뜨기 전에 온 값(transient local)도 기억했다가 첫 브라우저에 보낸다."""
    hub = hub_mod.Hub()
    hub.publish_threadsafe("state", {"state_name": "IDLE"})  # 루프가 아직 없다

    async def scenario() -> list:
        hub.attach_loop(asyncio.get_running_loop())
        queue = hub.subscribe()
        hub.publish_threadsafe("state", {"state_name": "RUNNING"})
        await asyncio.sleep(0)  # 루프에 맡긴 일이 돌 틈을 준다
        return _drain(queue)

    messages = asyncio.run(scenario())
    assert [m["data"]["state_name"] for m in messages] == ["IDLE", "RUNNING"]
