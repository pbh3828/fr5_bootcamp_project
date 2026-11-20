"""
==============================================================================
ws_messages.py
브라우저가 WebSocket 으로 보낸 요청을 검사해 서비스 요청 필드로 다듬고, 응답을 만든다.

브라우저 → 서버  {"type": "submit_order" | "operator_command" | "request_scan" | "estop",
                  "req_id": 12, "data": { 요청 필드 그대로 }}
서버 → 브라우저  {"type": "reply", "req_id": 12, "code": 0, "reason": "", "data": {...}}

화면이 부를 수 있는 것은 이 네 가지뿐이다. 서버가 한곳에서 묶어 두므로 브라우저는 다른
ROS 인터페이스에 닿지 못한다 (D11 2.2 안 2의 이유).

이 파일은 모양(형식)만 본다. 주문을 받을지, 버튼을 받을지는 C가 정한다.

[사용] kind, req_id, fields = parse_request(json.loads(text))
[근거] D11 9.2 (WebSocket 메시지), D07 6.4 (SubmitOrder, OperatorCommand,
       RequestInventoryScan 의 필드), D07 6.3 (/motion/emergency_stop)
[설계서와의 차이] D11이 정하지 않은 응답 코드를 아래처럼 정했다 (모두 제안, D07에 있는
    코드만 쓴다).
    1) 5초 안에 응답이 없거나 서비스가 없을 때: 206 NODE_TIMEOUT, reason "응답 없음",
       data.timeout = true
    2) 요청의 모양이 틀렸을 때: submit_order 는 401, 나머지는 404
    3) estop(std_srvs/Trigger 는 code 가 없다): success 면 0, 아니면 206.
       data 에 {"success", "message"} 를 그대로 담는다.
==============================================================================
"""

from __future__ import annotations

from typing import Any, Mapping

from kitting_dashboard.codes import ALL_COMMANDS, ResultCode

# ---------------- 요청 종류 (D11 9.2) ----------------
REQ_SUBMIT_ORDER = "submit_order"  # → /order/submit (C)
REQ_OPERATOR_COMMAND = "operator_command"  # → /operator/command (C)
REQ_REQUEST_SCAN = "request_scan"  # → /inventory/request_scan (C)
REQ_ESTOP = "estop"  # → /motion/emergency_stop (B, 화면 E-STOP 만)
REQUEST_TYPES: tuple[str, ...] = (
    REQ_SUBMIT_ORDER,
    REQ_OPERATOR_COMMAND,
    REQ_REQUEST_SCAN,
    REQ_ESTOP,
)

#: 서버가 응답을 못 받았을 때 reason 에 넣는 말 (D11 9.2 '응답 없음')
NO_REPLY_REASON = "응답 없음"

#: OrderItem.hole_index 는 uint8 이다 (D07 5.1)
_MAX_HOLE_INDEX = 255


class RequestError(Exception):
    """요청의 모양이 틀렸을 때 낸다. code 와 reason 을 그대로 reply 에 담는다."""

    def __init__(self, code: int, reason: str) -> None:
        super().__init__(reason)
        #: 브라우저에 돌려줄 ResultCode 숫자 (401 또는 404)
        self.code = int(code)
        self.reason = reason


# ---------------- 요청 다듬기 (D07 6.4) ----------------
def _submit_order(data: Mapping[str, Any]) -> dict[str, Any]:
    """submit_order 의 data → SubmitOrder 요청 필드 {box_type, items}."""
    box_type = data.get("box_type")
    items = data.get("items")
    if not isinstance(box_type, str) or not box_type:
        raise RequestError(ResultCode.INVALID_ORDER, "box_type 이 없습니다")
    if not isinstance(items, list) or not items:
        raise RequestError(ResultCode.INVALID_ORDER, "items 가 없습니다")
    fields = []
    for item in items:
        if not isinstance(item, Mapping):
            raise RequestError(ResultCode.INVALID_ORDER, "items 의 모양이 틀렸습니다")
        hole, code = item.get("hole_index"), item.get("item_code")
        # bool 은 int 의 한 종류라 True 가 1로 통과하지 않게 따로 막는다.
        if isinstance(hole, bool) or not isinstance(hole, int) or not 0 <= hole <= _MAX_HOLE_INDEX:
            raise RequestError(ResultCode.INVALID_ORDER, f"hole_index 가 틀렸습니다: {hole!r}")
        if not isinstance(code, str) or not code:
            raise RequestError(ResultCode.INVALID_ORDER, f"구멍 {hole}의 item_code 가 없습니다")
        fields.append({"hole_index": hole, "item_code": code})
    return {"box_type": box_type, "items": fields}


def _operator_command(data: Mapping[str, Any]) -> dict[str, Any]:
    """operator_command 의 data → OperatorCommand 요청 필드."""
    prompt_id, command = data.get("prompt_id"), data.get("command")
    if not isinstance(prompt_id, str) or not prompt_id:
        raise RequestError(ResultCode.NOT_ALLOWED_NOW, "prompt_id 가 없습니다")
    if command not in ALL_COMMANDS:
        raise RequestError(ResultCode.NOT_ALLOWED_NOW, f"없는 버튼입니다: {command!r}")
    return {
        "prompt_id": prompt_id,
        "command": command,
        # 체크하지 않았으면 false 다. 서버가 대신 true 로 바꾸지 않는다 (D06 8절 2번).
        "area_clear_confirmed": data.get("area_clear_confirmed") is True,
    }


def _request_scan(data: Mapping[str, Any]) -> dict[str, Any]:
    """request_scan 의 data → RequestInventoryScan 요청 필드. slot_ids 를 비우면 전체다."""
    slot_ids = data.get("slot_ids", [])
    if not isinstance(slot_ids, list) or not all(isinstance(s, str) and s for s in slot_ids):
        raise RequestError(ResultCode.NOT_ALLOWED_NOW, "slot_ids 의 모양이 틀렸습니다")
    return {
        "slot_ids": list(slot_ids),
        "area_clear_confirmed": data.get("area_clear_confirmed") is True,
    }


def normalize(kind: str, data: Any) -> dict[str, Any]:
    """요청 종류에 맞게 data 를 서비스 요청 필드로 다듬는다.

    [인자] kind: REQUEST_TYPES 가운데 하나 / data: 브라우저가 보낸 data
    [반환] 서비스 요청에 그대로 옮길 dict. estop 은 요청 필드가 없어 {} 다.
    [예외] 모양이 틀리면 RequestError (머리말 [설계서와의 차이] 2)
    """
    if kind == REQ_ESTOP:
        return {}  # 정지는 data 를 보지 않는다. 어떤 모양으로 와도 멈춘다.
    if not isinstance(data, Mapping):
        code = ResultCode.INVALID_ORDER if kind == REQ_SUBMIT_ORDER else ResultCode.NOT_ALLOWED_NOW
        raise RequestError(code, "data 가 없습니다")
    if kind == REQ_SUBMIT_ORDER:
        return _submit_order(data)
    if kind == REQ_OPERATOR_COMMAND:
        return _operator_command(data)
    if kind == REQ_REQUEST_SCAN:
        return _request_scan(data)
    raise RequestError(ResultCode.NOT_ALLOWED_NOW, f"없는 요청입니다: {kind!r}")


def parse_request(message: Any) -> tuple[str, Any, dict[str, Any]]:
    """브라우저가 보낸 메시지 하나를 (종류, req_id, 요청 필드)로 나눈다.

    [호출] web.py 의 /ws 가 메시지를 받을 때마다
    [반환] (kind, req_id, fields). req_id 는 브라우저가 준 값을 그대로 돌려준다
    [예외] RequestError. 이때도 req_id 를 알 수 있으면 예외의 req_id 속성에 담는다
    """
    req_id = message.get("req_id") if isinstance(message, Mapping) else None
    try:
        if not isinstance(message, Mapping):
            raise RequestError(ResultCode.NOT_ALLOWED_NOW, "메시지의 모양이 틀렸습니다")
        kind = message.get("type")
        if kind not in REQUEST_TYPES:
            raise RequestError(ResultCode.NOT_ALLOWED_NOW, f"없는 요청입니다: {kind!r}")
        return kind, req_id, normalize(kind, message.get("data"))
    except RequestError as e:
        e.req_id = req_id  # type: ignore[attr-defined]  # 응답에 같은 번호를 붙이기 위해
        raise


# ---------------- 응답 만들기 (D11 9.2) ----------------
def make_reply(
    req_id: Any, code: int, reason: str = "", data: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """서비스 응답 하나를 브라우저에 보낼 reply 메시지로 만든다."""
    return {
        "type": "reply",
        "req_id": req_id,
        "code": int(code),
        "reason": reason,
        "data": dict(data or {}),
    }


def timeout_reply(req_id: Any) -> dict[str, Any]:
    """5초 안에 응답이 없을 때의 reply (D11 9.2, 머리말 [설계서와의 차이] 1)."""
    return make_reply(req_id, ResultCode.NODE_TIMEOUT, NO_REPLY_REASON, {"timeout": True})


def trigger_reply(req_id: Any, success: bool, message: str) -> dict[str, Any]:
    """/motion/emergency_stop (std_srvs/Trigger) 응답의 reply (머리말 [설계서와의 차이] 3)."""
    code = ResultCode.OK if success else ResultCode.NODE_TIMEOUT
    return make_reply(
        req_id, code, "" if success else message, {"success": bool(success), "message": message}
    )
