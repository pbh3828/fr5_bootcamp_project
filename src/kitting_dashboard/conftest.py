"""
==============================================================================
conftest.py
pytest가 시험을 시작하기 전에 읽는 공용 준비 파일이다.

1) 이 파일이 패키지 폴더 맨 위에 있으면 pytest가 이 폴더를 import 경로에 넣는다.
   그래서 colcon build 없이도 `import kitting_dashboard` 가 된다.
2) 여러 시험이 함께 쓰는 준비물(설정, 예시 보고서, 임시 데이터베이스)을 fixture 로 만든다.

[사용] ROS 없이:  cd src/kitting_dashboard && python3 -m pytest -q
       ROS 환경:  colcon test --packages-select kitting_dashboard
[근거] D10 10절 (DT-1~DT-3), D11 10절 (GT-1~GT-9), CONVENTIONS 3절 (순수 모듈 단위 시험)
[주의] 순수 모듈 시험은 rclpy 도 fastapi 도 없이 돌아간다. 그 둘이 필요한 시험
       (test_codes_sync.py, test_web.py)은 없으면 건너뛴다(skip).
==============================================================================
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Iterator

import pytest

from kitting_dashboard import db
from kitting_dashboard.config import UiConfig, load_ui_config

#: 저장소의 실제 설정 폴더 (src/kitting_bringup/config).
#: 시험이 실제 YAML을 읽으므로, YAML을 잘못 고치면 시험이 먼저 알려 준다.
CONFIG_DIR = Path(__file__).resolve().parent.parent / "kitting_bringup" / "config"


def attempt(
    stamp: str,
    hole: int,
    item: str,
    number: int,
    stage: str,
    code: int,
    case: str = "",
    action: str = "",
) -> dict[str, Any]:
    """시도 기록 하나 (convert.attempt_to_dict 와 같은 모양)."""
    return {
        "stamp": stamp,
        "hole_index": hole,
        "item_code": item,
        "attempt": number,
        "stage": stage,
        "code": code,
        "case_id": case,
        "operator_action": action,
    }


def make_report(order_id: str = "ORD-0007", **changes: Any) -> dict[str, Any]:
    """예시 보고서 하나를 만든다 (convert.order_report_to_dict 와 같은 모양, 시각은 UTC).

    D10 8.4의 예(ORD-0007, PREMIUM, PARTIAL, 14:02:11 ~ 14:09:47 KST, 456초)를 바탕으로
    통계 시험에 필요한 경우를 한 주문에 모았다.
      구멍 0, 3, 6, 7, 8  한 번에 끝남
      구멍 1  빈손(103) 한 번 뒤 스스로 끝남              → 자동 복구
      구멍 2  빈손(103) 세 번, 관리자 RETRY 뒤 끝남       → 자동 복구 아님 (버튼 있음)
      구멍 4  이송 중 놓침(203, T3), 관리자 NEXT          → 건너뜀
      구멍 5  덜 끼움(107) 한 번 뒤 스스로 끝남           → 자동 복구
    [인자] changes: 바꿀 필드 (예: result_name="ABORTED"). ** 는 이름 붙은 인자를 dict 로 받는다
    """
    items = [
        "2x2_red",
        "1x2_purple",
        "1x2_orange",
        "2x2_blue",
        "1x2_yellow",
        "1x1_yellow",
        "1x1_purple",
        "1x2_purple",
        "1x1_orange",
    ]
    t = "2026-11-25T05:{:02d}:{:02d}.000000Z".format  # 분, 초를 넣어 UTC 시각을 만든다
    report: dict[str, Any] = {
        "order_id": order_id,
        "box_type": "PREMIUM",
        "items": [{"hole_index": i, "item_code": code} for i, code in enumerate(items)],
        "result": 1,
        "result_name": "PARTIAL",
        "skipped_holes": [4],
        "manual_holes": [],
        "started_at": t(2, 11),
        "finished_at": t(9, 47),
        "attempts": [
            attempt(t(2, 40), 0, items[0], 1, "inspect", 0),
            attempt(t(3, 5), 1, items[1], 1, "pick", 103, "P5"),
            attempt(t(3, 30), 1, items[1], 2, "inspect", 0),
            attempt(t(3, 50), 2, items[2], 1, "pick", 103, "P5"),
            attempt(t(4, 10), 2, items[2], 2, "pick", 103, "P5"),
            attempt(t(4, 30), 2, items[2], 3, "pick", 103, "P5", "RETRY"),
            attempt(t(5, 0), 2, items[2], 4, "inspect", 0),
            attempt(t(5, 30), 3, items[3], 1, "inspect", 0),
            attempt(t(6, 0), 4, items[4], 1, "transit_check", 203, "T3", "NEXT"),
            attempt(t(6, 40), 5, items[5], 1, "inspect", 107, "I1"),
            attempt(t(7, 10), 5, items[5], 2, "inspect", 0),
            attempt(t(7, 50), 6, items[6], 1, "inspect", 0),
            attempt(t(8, 30), 7, items[7], 1, "inspect", 0),
            attempt(t(9, 10), 8, items[8], 1, "inspect", 0),
        ],
    }
    report.update(changes)
    return report


# @pytest.fixture: 시험 함수의 인자 이름으로 넘겨받는 준비물을 만든다.
# scope="session" 이면 전체 시험에서 한 번만 만든다.
@pytest.fixture(scope="session")
def config_dir() -> str:
    """실제 설정 폴더 경로."""
    return str(CONFIG_DIR)


@pytest.fixture(scope="session")
def ui() -> UiConfig:
    """저장소의 products.yaml, boxes.yaml 을 읽은 화면용 설정."""
    return load_ui_config(str(CONFIG_DIR))


@pytest.fixture
def report() -> dict[str, Any]:
    """예시 보고서 (ORD-0007)."""
    return make_report()


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    """임시 폴더에 만든 기록용 SQLite 연결. 시험이 끝나면 닫는다.

    [주의] tmp_path 는 pytest 가 시험마다 새로 주는 임시 폴더다.
           yield: 여기까지가 준비이고, 시험이 끝난 뒤 그 아래 줄(정리)이 돈다.
    """
    connection = db.connect_rw(tmp_path / "kitting.db")
    yield connection
    connection.close()
