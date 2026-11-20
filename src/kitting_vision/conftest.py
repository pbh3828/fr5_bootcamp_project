"""
==============================================================================
conftest.py
pytest가 시험을 시작하기 전에 읽는 공용 준비 파일이다.

1) 이 파일이 패키지 폴더 맨 위에 있으면 pytest가 이 폴더를 import 경로에 넣는다.
   그래서 colcon build 없이도 `import kitting_vision` 이 된다.
2) 여러 시험이 함께 쓰는 설정 객체(cfg)를 fixture 로 만든다.

[사용] ROS 없이:  cd src/kitting_vision && python3 -m pytest -q
       ROS 환경:  colcon test --packages-select kitting_vision
[근거] D08 9.1 (color_seg, block_analyzer, stock, inspector 는 로봇 없이 pytest 로 확인)
[주의] cell.yaml 의 자리 위치는 실측 전이라 비어 있다. 그래서 cfg 는 저장소의 실제
       vision·hand_eye·products·boxes.yaml 을 읽고, 자리(S1~S9)와 기준 마커만 시험용
       값으로 바꿔 끼운다. 실제 cell.yaml 을 그대로 읽은 설정은 real_cfg 다.
==============================================================================
"""

# replace: frozen dataclass 의 일부 필드만 바꾼 새 객체를 만든다.
from dataclasses import replace
from pathlib import Path

import pytest

from kitting_vision.config import (
    KittingVisionConfig,
    Product,
    RefMarker,
    SlotSpec,
    load_config,
)

#: 저장소의 실제 설정 폴더 (src/kitting_bringup/config).
#: 시험이 실제 YAML을 읽으므로, YAML을 잘못 고치면 시험이 먼저 알려 준다.
CONFIG_DIR = Path(__file__).resolve().parent.parent / "kitting_bringup" / "config"

#: 시험용 보관 판의 윗면 높이 (m, base_link z)
TEST_FLOOR_Z = 0.02
#: 시험용 자리 간격 (m). D12 5.2의 제안값 75 mm
TEST_SLOT_PITCH = 0.075


def _test_slots(products: dict[str, Product]) -> dict[str, SlotSpec]:
    """품목마다 자리 하나를 x축으로 75 mm 간격으로 늘어놓는다. 손가락은 x축으로 닫힌다."""
    slots: dict[str, SlotSpec] = {}
    for index, slot_id in enumerate(sorted(p.slot_id for p in products.values())):
        slots[slot_id] = SlotSpec(
            slot_id=slot_id,
            center_xy_m=(0.30 + index * TEST_SLOT_PITCH, 0.10),
            floor_z_m=TEST_FLOOR_Z,
            yaw_rad=0.0,
        )
    return slots


# @pytest.fixture: 시험 함수의 인자 이름(cfg)으로 넘겨받는 준비물을 만든다.
# scope="session" 이면 전체 시험에서 한 번만 만든다.
@pytest.fixture(scope="session")
def real_cfg() -> KittingVisionConfig:
    """저장소의 설정 파일 다섯 개를 그대로 읽은 설정."""
    return load_config(str(CONFIG_DIR))


@pytest.fixture(scope="session")
def cfg(real_cfg: KittingVisionConfig) -> KittingVisionConfig:
    """실제 설정에 시험용 자리와 기준 마커를 끼운 설정."""
    return replace(
        real_cfg,
        slots=_test_slots(real_cfg.products),
        ref_marker=RefMarker(marker_id=0, xyz_m=(0.40, -0.20, 0.0), yaw_rad=None),
    )


@pytest.fixture(scope="session")
def config_dir() -> str:
    """실제 설정 폴더 경로."""
    return str(CONFIG_DIR)
