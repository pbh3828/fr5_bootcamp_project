"""
==============================================================================
test_convert.py
메시지 → dict 변환의 단위 시험이다. ROS 메시지 대신 같은 속성을 가진 객체를 쓴다.

[사용] cd src/kitting_dashboard && python3 -m pytest test/test_convert.py -q
[근거] D07 5절 (메시지 필드), D11 9.1·9.2 (화면이 쓰는 필드, 시각은 UTC ISO 8601)
==============================================================================
"""

import array
import json

# SimpleNamespace: 속성을 마음대로 붙일 수 있는 빈 객체. 메시지 흉내에 쓴다.
from types import SimpleNamespace as NS

from kitting_dashboard import convert

#: 2026-11-25 05:02:11 UTC
STAMP = NS(sec=1795582931, nanosec=0)
HEADER = NS(stamp=STAMP)


def _slot(**changes):
    """SlotStock 흉내. 기본은 S2 1x1_purple 1/4 위험."""
    fields = dict(
        slot_id="S2",
        item_code="1x1_purple",
        count=1,
        capacity=4,
        level=2,
        top_height=0.025000000372529,  # float32 꼬리
        item_matches=True,
        detected_item="",
        offset_mm=1.0,
        tilted=False,
        measured_at=STAMP,
        source="pick_minus_one",
    )
    fields.update(changes)
    return NS(**fields)


def test_task_state_fields() -> None:
    """/task/state: D11 9.1의 필드가 모두 있고 state_name 과 UTC stamp 가 붙는다."""
    msg = NS(
        header=HEADER,
        state=1,
        order_id="ORD-0007",
        box_type="PREMIUM",
        phase=5,
        step="transit_check",
        current_hole=4,
        current_item="1x2_orange",
        attempt=2,
        max_attempts=3,
        done_holes=4,
        total_holes=9,
        last_code=103,
        text="구멍 4 이송 중",
    )
    data = convert.task_state_to_dict(msg)
    assert data["state_name"] == "RUNNING"
    assert data["stamp"] == "2026-11-25T05:02:11.000000Z"
    used_by_screen = (
        "state phase step current_hole current_item attempt max_attempts done_holes "
        "total_holes text"
    )
    for key in used_by_screen.split():
        assert key in data
    assert "hole_status" not in data  # 미정 필드는 메시지에 있을 때만 넘긴다 (D11 11절 2번)
    msg.hole_status = array.array("B", [1, 1, 0])
    assert convert.task_state_to_dict(msg)["hole_status"] == [1, 1, 0]


def test_slot_and_inventory() -> None:
    """/inventory/state: 수준 이름, 반올림, 잰 적 없는 자리의 빈 시각, 자리 밖 블록 위치."""
    never = _slot(slot_id="S5", level=4, measured_at=NS(sec=0, nanosec=0), source="")
    stray = NS(position=NS(x=0.1, y=-0.2, z=0.0))
    msg = NS(header=HEADER, slots=[_slot(), never], full_scan=True, stray_blocks=[stray])
    data = convert.inventory_to_dict(msg)
    first, second = data["slots"]
    assert first["level_name"] == "CRITICAL" and first["top_height"] == 0.025
    assert first["measured_at"] == "2026-11-25T05:02:11.000000Z"
    assert second["level_name"] == "UNKNOWN" and second["measured_at"] == ""
    assert data["full_scan"] is True
    assert data["stray_blocks"] == [{"x": 0.1, "y": -0.2, "z": 0.0}]


def test_event_prompt_robot() -> None:
    """/task/event, /task/prompt, /robot/status: 화면이 쓰는 필드가 그대로 나온다."""
    event_msg = NS(
        header=HEADER,
        level=2,
        order_id="",
        code=0,
        case_id="",
        text="1x1 보라 (S2) 남은 개수 1/4",
        popup=True,
        stock_snapshot=[_slot()],
    )
    event = convert.task_event_to_dict(event_msg)
    assert event["level_name"] == "CRITICAL" and event["popup"] is True
    assert event["stock_snapshot"][0]["slot_id"] == "S2"

    prompt_msg = NS(
        header=HEADER,
        active=True,
        prompt_id="ORD-0007-P2",
        code=203,
        case_id="T3",
        text="첫 줄\n둘째 줄\n셋째 줄",
        allowed=["RETRY", "NEXT"],
        need_area_clear_check=True,
    )
    prompt = convert.prompt_to_dict(prompt_msg)
    assert prompt["allowed"] == ["RETRY", "NEXT"] and prompt["need_area_clear_check"] is True

    robot_msg = NS(
        header=HEADER,
        connected=True,
        estop=False,
        soft_estop=True,
        fault=False,
        main_error=0,
        sub_error=0,
        motion_done=True,
        grip=NS(width_mm=25.1, state=0, verified=False),
    )
    robot = convert.robot_status_to_dict(robot_msg)
    assert robot["soft_estop"] is True and robot["grip"]["width_mm"] == 25.1


def test_order_report_is_json_ready() -> None:
    """/task/order_report: uint8[] 가 int 목록이 되고, 통째로 JSON 으로 바꿀 수 있다."""
    record = NS(
        stamp=STAMP,
        hole_index=2,
        item_code="1x1_purple",
        attempt=1,
        stage="pick",
        code=103,
        case_id="P5",
        operator_action="",
    )
    msg = NS(
        order_id="ORD-0007",
        box_type="PREMIUM",
        items=[NS(hole_index=0, item_code="2x2_red")],
        result=1,
        skipped_holes=array.array("B", [4]),  # rclpy 는 uint8[] 를 array 로 준다
        manual_holes=b"",
        started_at=STAMP,
        finished_at=NS(sec=STAMP.sec + 456, nanosec=0),
        attempts=[record],
    )
    data = convert.order_report_to_dict(msg)
    assert data["result_name"] == "PARTIAL" and data["skipped_holes"] == [4]
    assert data["manual_holes"] == [] and data["attempts"][0]["code"] == 103
    assert data["finished_at"] == "2026-11-25T05:09:47.000000Z"
    json.dumps(data)  # 예외가 없으면 통과
