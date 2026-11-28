"""
==============================================================================
codes.py (kitting_vision)
판정 모듈이 돌려주는 결과 코드와 상수를 kitting_interfaces 와 같은 값으로 둔다.

판정 모듈(marker·stock·inspector)은 rclpy 없이 pytest 로 시험하므로 kitting_interfaces 의
메시지를 import 하지 않는다. 그래서 필요한 값만 여기에 같은 숫자로 옮겨 두고, node.py 가
시작할 때 메시지의 값과 하나씩 맞춰 본다 (check_against_interfaces). 다르면 노드가 시작하지 않는다.

[단계] 2단계 (check_calibration 을 살릴 때 처음 씀)
[근거] D07 3절 (ResultCode.msg), D07 5.1 (SlotStock.msg, HoleInspection.msg)
[!] 값을 바꾸지 않는다. 바꿔야 하면 kitting_interfaces 를 먼저 고치고 4명에게 알린 뒤 여기를 맞춘다.
[설계서와의 차이] D08 2.2 모듈 표에 없는 파일이다 (제안). 판정 모듈을 ROS 없이 시험하려고 더했다.
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  rclpy: ROS 2 의 Python 클라이언트 라이브러리 (ROS Client Library for Python)
  msg: ROS 메시지 (kitting_interfaces/msg 폴더 이름에 맞춤). .msg 는 메시지 정의 파일
  타입 힌트: Any 아무 타입
==============================================================================
"""

from __future__ import annotations

from typing import Any

# ---------------- ResultCode.msg (D07 3절) ----------------
OK = 0
BLOCK_NOT_FOUND = 101
BLOCK_NOT_GRASPABLE = 102
SLOT_STOCK_MISMATCH = 201
BOX_PROBLEM = 204
NODE_TIMEOUT = 206
CALIBRATION_ERROR = 211
OUT_OF_STOCK = 301

# ---------------- SlotStock.msg (A 는 이 셋만 정한다, D08 4.4) ----------------
LEVEL_OK = 0
LEVEL_EMPTY = 3
LEVEL_UNKNOWN = 4

# ---------------- HoleInspection.msg ----------------
VERDICT_OK = 0
VERDICT_WRONG_COLOR = 1
VERDICT_WRONG_SIZE = 2
VERDICT_NOT_SEATED = 3
VERDICT_EMPTY = 4
VERDICT_SKIPPED = 5

#: 위 상수와 메시지 상수의 짝: (이 파일의 이름, 메시지 종류, 메시지 상수 이름)
_PAIRS = (
    ("OK", "ResultCode", "OK"),
    ("BLOCK_NOT_FOUND", "ResultCode", "BLOCK_NOT_FOUND"),
    ("BLOCK_NOT_GRASPABLE", "ResultCode", "BLOCK_NOT_GRASPABLE"),
    ("SLOT_STOCK_MISMATCH", "ResultCode", "SLOT_STOCK_MISMATCH"),
    ("BOX_PROBLEM", "ResultCode", "BOX_PROBLEM"),
    ("NODE_TIMEOUT", "ResultCode", "NODE_TIMEOUT"),
    ("CALIBRATION_ERROR", "ResultCode", "CALIBRATION_ERROR"),
    ("OUT_OF_STOCK", "ResultCode", "OUT_OF_STOCK"),
    ("LEVEL_OK", "SlotStock", "LEVEL_OK"),
    ("LEVEL_EMPTY", "SlotStock", "LEVEL_EMPTY"),
    ("LEVEL_UNKNOWN", "SlotStock", "LEVEL_UNKNOWN"),
    ("VERDICT_OK", "HoleInspection", "VERDICT_OK"),
    ("VERDICT_WRONG_COLOR", "HoleInspection", "VERDICT_WRONG_COLOR"),
    ("VERDICT_WRONG_SIZE", "HoleInspection", "VERDICT_WRONG_SIZE"),
    ("VERDICT_NOT_SEATED", "HoleInspection", "VERDICT_NOT_SEATED"),
    ("VERDICT_EMPTY", "HoleInspection", "VERDICT_EMPTY"),
    ("VERDICT_SKIPPED", "HoleInspection", "VERDICT_SKIPPED"),
)


def check_against_interfaces(msg_types: dict[str, Any]) -> list[str]:
    """이 파일의 값이 메시지 상수와 같은지 본다.

    [호출] node.py 가 시작할 때 한 번
    [인자] messages: {"ResultCode": ResultCode, "SlotStock": SlotStock, "HoleInspection": ...}
    [반환] 다른 항목의 설명 목록. 비면 모두 같음
    """
    here = globals()
    wrong = []
    for name, msg_name, attribute_name in _PAIRS:
        actual = getattr(msg_types[msg_name], attribute_name, None)
        if actual != here[name]:
            wrong.append(f"{name}: codes.py {here[name]}, {msg_name}.{attribute_name} {actual}")
    return wrong
