"""
==============================================================================
conftest.py
pytest가 시험을 시작하기 전에 읽는 공용 준비 파일이다.

1) 이 파일이 패키지 폴더 맨 위에 있으면 pytest가 이 폴더를 import 경로에 넣는다.
   그래서 colcon build 없이도 `import kitting_webcam` 이 된다.
2) 여러 시험이 함께 쓰는 준비물(실제 설정 폴더, 실측값을 채운 판정 기준)을 만든다.

[사용] ROS 없이:  cd src/kitting_webcam && python3 -m pytest -q
       ROS 환경:  colcon test --packages-select kitting_webcam
[근거] CONVENTIONS 3절 (판단 로직은 순수 모듈로 분리해 단위 시험)
[주의] 판정과 설정 시험은 rclpy 도 cv2 도 없이 돌아간다 (numpy 만 쓴다). cv2 가 필요한
       시험(test_camera.py)과 ROS 가 필요한 시험(test_codes_sync.py)은 없으면 건너뛴다.
==============================================================================
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from kitting_webcam.config import WebcamConfig, load_config
from kitting_webcam.held_block import CheckConfig, Roi

#: 저장소의 실제 설정 폴더 (src/kitting_bringup/config).
#: 시험이 실제 YAML을 읽으므로, YAML을 잘못 고치면 시험이 먼저 알려 준다.
CONFIG_DIR = Path(__file__).resolve().parent.parent / "kitting_bringup" / "config"


# @pytest.fixture: 시험 함수의 인자 이름으로 넘겨받는 준비물을 만든다.
# scope="session" 이면 전체 시험에서 한 번만 만든다.
@pytest.fixture(scope="session")
def config_dir() -> str:
    """실제 설정 폴더 경로."""
    return str(CONFIG_DIR)


@pytest.fixture(scope="session")
def cfg() -> WebcamConfig:
    """저장소의 webcam.yaml 과 products.yaml 을 읽은 설정 (실측 전 값은 None)."""
    return load_config(str(CONFIG_DIR))


@pytest.fixture(scope="session")
def measured(cfg: WebcamConfig) -> CheckConfig:
    """실측값을 채워 넣은 판정 기준 (시험용 가짜 값).

    색 범위는 실제 webcam.yaml 의 것을 그대로 쓰고, 실측 전이라 null 인 값만 채운다.
    판단 영역 100×100, 최소 넓이 200, 넓이 기준 1x1=600 · 1x2=1200 · 2x2=1500 픽셀.
    [주의] replace: frozen dataclass 는 값을 바꿀 수 없어, 일부만 바꾼 사본을 만든다.
    """
    return replace(
        cfg.check,
        roi=Roi(0, 0, 100, 100),
        min_block_area_px=200.0,
        size_area_px={"1x1": 600.0, "1x2": 1200.0, "2x2": 1500.0},
        size_tolerance=0.3,
    )
