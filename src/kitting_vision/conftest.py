"""
==============================================================================
conftest.py (kitting_vision)
pytest 가 시험을 시작하기 전에 읽는 공용 준비 파일이다.

1) 이 파일이 패키지 폴더 맨 위에 있으면 pytest 가 이 폴더를 import 경로에 넣는다.
   그래서 colcon build 없이도 `import kitting_vision.config` 가 된다.
2) 저장소의 실제 설정 폴더 경로를 fixture 로 만든다.

[사용] ROS 없이:  cd src/kitting_vision && python3 -m pytest -q
       ROS 환경:  colcon test --packages-select kitting_vision
[근거] D08 9.1 (로봇 없이 pytest), kitting_task_manager/conftest.py 와 같은 방식
==============================================================================
"""

from pathlib import Path

import pytest

#: 저장소의 실제 설정 폴더 (src/kitting_bringup/config).
#: 시험이 실제 YAML 을 읽으므로, YAML 을 잘못 고치면 시험이 먼저 알려 준다.
CONFIG_DIR = Path(__file__).resolve().parent.parent / "kitting_bringup" / "config"


# @pytest.fixture: 시험 함수의 인자 이름(config_dir)으로 넘겨받는 준비물을 만든다.
# scope="session" 이면 전체 시험에서 한 번만 만든다.
@pytest.fixture(scope="session")
def config_dir() -> str:
    """실제 설정 폴더 경로."""
    return str(CONFIG_DIR)
