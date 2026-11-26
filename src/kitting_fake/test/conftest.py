"""
==============================================================================
conftest.py
kitting_fake 시험이 함께 쓰는 준비물이다. pytest가 시험 전에 자동으로 읽는다.

[하는 일]
  - 빌드(colcon) 없이도 `import kitting_fake`가 되도록 패키지 폴더를 경로에 넣는다.
  - 시험용 설정(품목 9종, 상자 2종)을 만들어 주는 fixture `cfg`를 둔다.
[사용] 저장소 루트에서:  python -m pytest src/kitting_fake/test -q
       (ROS 없이 돈다. 순수 Python 모듈만 시험한다.)
[근거] D06 10.1 (판단 로직은 rclpy 없는 순수 모듈로 나누고 pytest로 시험)
[주의] 여기 적은 품목·구멍 값은 D10 9.1·9.2의 예를 옮긴 시험용 값이다.
       실제 설정 파일(kitting_bringup/config)은 test_fake_config.py가 따로 읽어 본다.
==============================================================================
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

# 이 파일의 두 단계 위(src/kitting_fake)를 import 경로 맨 앞에 넣는다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kitting_fake.fake_config import (  # noqa: E402  (경로를 넣은 뒤에 import 해야 함)
    FakeConfig,
    parse_boxes,
    parse_cell,
    parse_products,
)

#: 저장소의 시나리오 폴더와 설정 폴더 (src/kitting_bringup 아래)
BRINGUP_DIR = Path(__file__).resolve().parents[2] / "kitting_bringup"
SCENARIO_DIR = BRINGUP_DIR / "fake_scenarios"
CONFIG_DIR = BRINGUP_DIR / "config"

#: 시험용 품목 9종: (item_code, slot_id, capacity, stack_height_mm). D12 4.2
_PRODUCTS = [
    ("1x1_yellow", "S1", 4, 25),
    ("1x1_purple", "S2", 4, 25),
    ("1x1_orange", "S3", 4, 25),
    ("2x2_red", "S4", 2, 50),
    ("2x2_blue", "S5", 2, 50),
    ("1x2_yellow", "S6", 4, 25),
    ("1x2_purple", "S7", 4, 25),
    ("1x2_orange", "S8", 4, 25),
    ("2x2_green", "S9", 2, 50),
]

#: 시험용 상자 구멍: (hole_size, x_mm, y_mm). 번호는 순서대로 0부터, 2x2 쪽부터 (D10 9.2, D12 6.3)
_BASIC_HOLES = [
    ("2x2", -95, 0),
    ("1x2", -36, -35),
    ("1x2", -36, 35),
    ("1x1", 34, -46.5),
    ("1x1", 34, 0),
    ("1x1", 34, 46.5),
    ("1x1", 76, -46.5),
    ("1x1", 76, 0),
    ("1x1", 76, 46.5),
]
_PREMIUM_HOLES = [
    ("2x2", -95, -35),
    ("2x2", -95, 35),
    ("1x2", -36, -35),
    ("1x2", -36, 35),
    ("1x2", 34, -35),
    ("1x2", 34, 35),
    ("1x1", 76, -46.5),
    ("1x1", 76, 0),
    ("1x1", 76, 46.5),
]

#: 시험용 상자 구조 (boxes.yaml structure). 저장소 파일의 값과 관계없이 단위 변환과
#: 크기별 값 찾기를 시험하려고 여기서는 따로 숫자를 넣는다
_STRUCTURE = {
    "plate_above_floor_mm": 25,
    "guide_wall_mm": 10,
    "depth_by_size_mm": {"1x1": 15, "1x2": 15, "2x2": 40},
    "seated_top_by_size_mm": {"1x1": 10, "1x2": 10, "2x2": 6},
    "grip": {"at": "long_wall_center", "wall_thickness_mm": 5},
}


def products_data() -> dict:
    """products.yaml을 읽은 것과 같은 모양의 시험용 dict를 만든다."""
    return {
        "products": [
            {
                "item_code": code,
                "size": code.split("_")[0],
                "color": code.split("_")[1],
                "name": code,
                "slot_id": slot_id,
                "capacity": capacity,
                "warn_at": 1,
                "critical_at": 1,
                "stack_height_mm": height,
                "grip_width_mm": 25,
            }
            for code, slot_id, capacity, height in _PRODUCTS
        ]
    }


def boxes_data() -> dict:
    """boxes.yaml을 읽은 것과 같은 모양의 시험용 dict를 만든다."""

    def holes(rows: list[tuple[str, float, float]]) -> list[dict]:
        return [
            {
                "hole_index": index,
                "hole_size": size,
                "xy_mm": [x, y],
                "yaw_deg": 0,
                "camera_side": None,
            }
            for index, (size, x, y) in enumerate(rows)
        ]

    return {
        # deepcopy: 시험이 값을 바꿔도 다른 시험에 번지지 않게 사본을 준다
        "structure": copy.deepcopy(_STRUCTURE),
        "boxes": {
            "BASIC": {"marker_id": 10, "n_2x2": 1, "holes": holes(_BASIC_HOLES)},
            "PREMIUM": {"marker_id": 11, "n_2x2": 2, "holes": holes(_PREMIUM_HOLES)},
        },
    }


# @pytest.fixture: 시험 함수가 인자 이름(cfg)으로 받아 쓰는 준비물을 만드는 문법
@pytest.fixture
def cfg() -> FakeConfig:
    """품목 9종, 상자 2종, 실측 전(null) cell.yaml로 만든 시험용 설정."""
    products = parse_products(products_data())
    slot_ids = sorted({p.slot_id for p in products.values()})
    slots, ng_tray, poses, joints, null_keys = parse_cell({}, slot_ids)
    return FakeConfig(
        products=products,
        boxes=parse_boxes(boxes_data()),
        slots=slots,
        ng_tray_xyz_m=ng_tray,
        poses_rad=poses,
        joint_names=joints,
        null_keys=tuple(null_keys),
    )
