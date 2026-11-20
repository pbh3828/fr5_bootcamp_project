"""
==============================================================================
convert.py
ROS 메시지를 JSON으로 보낼 수 있는 dict 로 바꾼다 (메시지 필드 그대로, D11 9.2).

dashboard 는 이 dict 를 WebSocket 으로 브라우저에 보내고, recorder 는 같은 dict 를
db.py 와 report_files.py 에 넘긴다. 두 노드가 같은 모양을 쓰므로 변환은 여기 한 곳이다.

함수는 메시지의 '속성 이름'만 읽는다 (getattr). 그래서 rclpy 없이도 같은 속성을 가진
아무 객체(types.SimpleNamespace 등)로 시험할 수 있다.

[규칙] 1) 필드 이름은 D07 메시지와 같다.
       2) 시각(header.stamp, measured_at, started_at ...)은 UTC ISO 8601 문자열로 바꾼다.
          한국 시간으로는 브라우저와 보고서 파일이 바꾼다 (D11 9.2, D06 7.3).
       3) 숫자 상수 옆에 이름을 하나 더 붙인다 (state → state_name, level → level_name,
          result → result_name). 화면과 SQLite 가 이름을 쓰기 때문이다.
       4) float32 는 소수 4자리로 반올림한다 (0.30000001192 같은 꼬리를 없앤다).
[사용] data = convert.task_state_to_dict(msg)
[근거] D07 5절, D11 9.1·9.2, D10 8.3
[설계서와의 차이] D11 9.2는 '메시지 필드 그대로'다. 위 3)의 *_name 과 header 를 stamp 한
    필드로 줄인 것, inventory 의 last_full_scan(hub.py 가 붙임)은 더한 것이다 (제안).
==============================================================================
"""

from __future__ import annotations

from typing import Any, Iterable

from kitting_dashboard import codes
from kitting_dashboard.timeutil import msg_stamp_to_utc_iso


# ---------------- 도우미 ----------------
def _f(value: Any) -> float:
    """float32 값을 소수 4자리로 반올림한 float 로 바꾼다."""
    return round(float(value), 4)


def _ints(values: Iterable[Any] | None) -> list[int]:
    """uint8[] 같은 배열을 int 목록으로 바꾼다.

    [주의] rclpy 는 uint8[] 를 array.array 나 bytes 로 준다. 그대로는 JSON 으로 못 보낸다.
    """
    return [int(v) for v in (values or [])]


def _header_stamp(msg: Any) -> str:
    """msg.header.stamp 를 UTC ISO 문자열로 바꾼다. header 가 없으면 ""."""
    header = getattr(msg, "header", None)
    return msg_stamp_to_utc_iso(getattr(header, "stamp", None))


def _pose_xyz(pose: Any) -> dict[str, float]:
    """geometry_msgs/Pose 에서 위치만 꺼낸다 (m, base_link). 화면은 개수와 위치만 쓴다."""
    position = getattr(pose, "position", None)
    return {
        "x": _f(getattr(position, "x", 0.0)),
        "y": _f(getattr(position, "y", 0.0)),
        "z": _f(getattr(position, "z", 0.0)),
    }


# ---------------- 재고 (D07 5.1 SlotStock, InventoryState) ----------------
def slot_stock_to_dict(slot: Any) -> dict[str, Any]:
    """SlotStock 하나 → dict. 재고 화면 표의 한 줄이 된다 (D11 7.1)."""
    return {
        "slot_id": str(slot.slot_id),
        "item_code": str(slot.item_code),
        "count": int(slot.count),
        "capacity": int(slot.capacity),
        "level": int(slot.level),
        "level_name": codes.stock_level_name(slot.level),
        "top_height": _f(slot.top_height),  # m
        "item_matches": bool(slot.item_matches),
        "detected_item": str(slot.detected_item),
        "offset_mm": _f(slot.offset_mm),
        "tilted": bool(slot.tilted),
        "measured_at": msg_stamp_to_utc_iso(slot.measured_at),  # 잰 적 없으면 ""
        "source": str(slot.source),  # scan | pick | pick_minus_one
    }


def inventory_to_dict(msg: Any) -> dict[str, Any]:
    """InventoryState(/inventory/state) → dict."""
    return {
        "stamp": _header_stamp(msg),
        "slots": [slot_stock_to_dict(s) for s in msg.slots],
        "full_scan": bool(msg.full_scan),
        "stray_blocks": [_pose_xyz(p) for p in msg.stray_blocks],
    }


# ---------------- 상태·알림 (D07 5.2) ----------------
def task_state_to_dict(msg: Any) -> dict[str, Any]:
    """TaskState(/task/state) → dict. 공통 윗줄과 작업 현황 화면이 쓴다 (D11 3.2, 5.1)."""
    data: dict[str, Any] = {
        "stamp": _header_stamp(msg),
        "state": int(msg.state),
        "state_name": codes.state_name(msg.state),
        "order_id": str(msg.order_id),
        "box_type": str(msg.box_type),
        "phase": int(msg.phase),
        "step": str(msg.step),
        "current_hole": int(msg.current_hole),  # 없으면 -1
        "current_item": str(msg.current_item),
        "attempt": int(msg.attempt),
        "max_attempts": int(msg.max_attempts),
        "done_holes": int(msg.done_holes),
        "total_holes": int(msg.total_holes),
        "last_code": int(msg.last_code),
        "text": str(msg.text),
    }
    # TODO(D): 구멍별 상태 배열은 미정이다 (D11 11절 2번, 제안 이름 hole_status).
    #          TaskState 에 그 필드가 생기면 여기서 그대로 넘기고, 화면(status.js)이 칠한다.
    hole_status = getattr(msg, "hole_status", None)
    if hole_status is not None:
        data["hole_status"] = _ints(hole_status)
    return data


def task_event_to_dict(msg: Any) -> dict[str, Any]:
    """TaskEvent(/task/event) → dict. 메시지 목록, 재고 팝업, events 표가 쓴다."""
    return {
        "stamp": _header_stamp(msg),
        "level": int(msg.level),
        "level_name": codes.level_name(msg.level),
        "order_id": str(msg.order_id),
        "code": int(msg.code),
        "case_id": str(msg.case_id),
        "text": str(msg.text),
        "popup": bool(msg.popup),
        "stock_snapshot": [slot_stock_to_dict(s) for s in msg.stock_snapshot],
    }


def prompt_to_dict(msg: Any) -> dict[str, Any]:
    """OperatorPrompt(/task/prompt) → dict. 버튼 창이 그대로 쓴다 (D11 6.2)."""
    return {
        "stamp": _header_stamp(msg),
        "active": bool(msg.active),
        "prompt_id": str(msg.prompt_id),
        "code": int(msg.code),
        "case_id": str(msg.case_id),
        "text": str(msg.text),
        "allowed": [str(a) for a in msg.allowed],
        "need_area_clear_check": bool(msg.need_area_clear_check),
    }


def attempt_to_dict(rec: Any) -> dict[str, Any]:
    """AttemptRecord 하나 → dict. attempts 표의 한 행이 된다 (D10 8.3)."""
    return {
        "stamp": msg_stamp_to_utc_iso(rec.stamp),
        "hole_index": int(rec.hole_index),
        "item_code": str(rec.item_code),
        "attempt": int(rec.attempt),
        "stage": str(rec.stage),
        "code": int(rec.code),
        "case_id": str(rec.case_id),
        "operator_action": str(rec.operator_action),
    }


def order_report_to_dict(msg: Any) -> dict[str, Any]:
    """OrderReport(/task/order_report) → dict. recorder 가 저장하고 화면은 새로 고친다."""
    return {
        "order_id": str(msg.order_id),
        "box_type": str(msg.box_type),
        "items": [
            {"hole_index": int(i.hole_index), "item_code": str(i.item_code)} for i in msg.items
        ],
        "result": int(msg.result),
        "result_name": codes.result_name(msg.result),
        "skipped_holes": _ints(msg.skipped_holes),
        "manual_holes": _ints(msg.manual_holes),
        "started_at": msg_stamp_to_utc_iso(msg.started_at),
        "finished_at": msg_stamp_to_utc_iso(msg.finished_at),
        "attempts": [attempt_to_dict(a) for a in msg.attempts],
    }


# ---------------- 로봇 상태 (D07 5.3) ----------------
def robot_status_to_dict(msg: Any) -> dict[str, Any]:
    """RobotStatus(/robot/status) → dict. 연결 점과 버튼 창 안내가 쓴다 (D11 3.2, 9.1)."""
    grip = getattr(msg, "grip", None)
    return {
        "stamp": _header_stamp(msg),
        "connected": bool(msg.connected),
        "estop": bool(msg.estop),
        "soft_estop": bool(msg.soft_estop),
        "fault": bool(msg.fault),
        "main_error": int(msg.main_error),
        "sub_error": int(msg.sub_error),
        "motion_done": bool(msg.motion_done),
        "grip": {
            "width_mm": _f(getattr(grip, "width_mm", 0.0)),
            "state": int(getattr(grip, "state", 0)),
            "verified": bool(getattr(grip, "verified", False)),
        },
    }
