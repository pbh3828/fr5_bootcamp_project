"""
==============================================================================
conftest.py
pytest 가 시험을 시작하기 전에 읽는 공용 준비 파일이다.

1) 이 파일이 패키지 폴더 맨 위에 있으면 pytest 가 이 폴더를 import 경로에 넣는다.
   그래서 colcon build 없이도 `import kitting_motion` 이 된다.
2) 여러 시험이 함께 쓰는 설정 객체(cfg)와 가짜 로봇 상태를 만든다.

[사용] ROS 없이:  cd src/kitting_motion && python3 -m pytest -q
       ROS 환경:  colcon test --packages-select kitting_motion
[근거] D09 10.1 (RT-1 ~ RT-7은 로봇 없이 돌아가므로 저장소에 올릴 때마다 실행)
==============================================================================
"""

from pathlib import Path

import pytest

from kitting_motion.config import MotionConfig, load_config

#: 저장소의 실제 설정 폴더 (src/kitting_bringup/config).
#: 시험이 실제 YAML 을 읽으므로, YAML 을 잘못 고치면 시험이 먼저 알려 준다.
CONFIG_DIR = Path(__file__).resolve().parent.parent / "kitting_bringup" / "config"


# @pytest.fixture: 시험 함수의 인자 이름(cfg)으로 넘겨받는 준비물을 만든다.
# scope="session" 이면 전체 시험에서 한 번만 만든다.
@pytest.fixture(scope="session")
def cfg() -> MotionConfig:
    """저장소의 cell·gripper·boxes·products·task.yaml 을 읽은 설정 (실측 전이라 null 이 많다)."""
    return load_config(str(CONFIG_DIR))


@pytest.fixture(scope="session")
def config_dir() -> str:
    """실제 설정 폴더 경로."""
    return str(CONFIG_DIR)


# ---------------- 실측을 마친 것처럼 값을 채운 설정 ----------------
def filled_cell() -> dict:
    """모든 값을 채운 cell.yaml 내용. 숫자는 시험용 가짜 값이다 (실제 셀 값이 아니다).

    [반환] 시험마다 고쳐 쓸 수 있게 매번 새 dict 를 만든다.
    """
    slot = {"center_xy_m": [0.40, 0.10], "floor_z_m": 0.10, "yaw_deg": 0.0, "camera_side": "-x"}
    return {
        "robot": {
            "speed_scale_percent": 10,
            "v_movej": 30,
            "v_movel_fast": 20,
            "v_movel_slow": 5,
            "tool_num": 1,
            "user_num": 0,
            "joint_names": ["j1", "j2", "j3", "j4", "j5", "j6"],
            "joint_limits_deg": [[-175, 175]] * 6,
            "joint_limit_margin_deg": 5.0,
            "j6_ref_deg": 0.0,
            "arrive_tol": {"joint_deg": 0.5, "pos_mm": 1.0, "rot_deg": 1.0},
            "arrive_consecutive": 3,
            "cmd_timeout_s": 2.0,
            "state_timeout_s": 0.5,
            "stop_command": "StopMotion",
            "stop_confirm_timeout_s": 3.0,
            "protective_stop_codes": [[5, 7]],
            "place_yaw_offset_deg": 90.0,
        },
        "tcp": {
            "parent_link": "tool0",
            "xyz_mm": [0.0, 0.0, 150.0],
            "rpy_deg": [0.0, 0.0, 0.0],
            "camera_axis": "+y",
        },
        "heights": {
            "safe_height_m": 0.30,
            "approach_mm": 60,
            "slow_zone_mm": 15,
            "release_above_plate_mm": 3,
            "release_above_slot_mm": 2,
            "release_above_ng_mm": 30,
        },
        "poses_deg": {"HOME": [0.0, -90.0, 90.0, -90.0, -90.0, 0.0], "TRANSIT": None},
        # {**slot, ...}: dict 를 복사하면서 일부 키만 바꾸는 문법
        "slots": {"S1": dict(slot), "S6": {**slot, "camera_side": "+x"}},
        "ng_tray": {"center_xy_m": [0.20, -0.30], "floor_z_m": 0.05},
        "ref_marker": {"id": 0, "xyz_m": [0.5, 0.0, 0.1]},
        "collision_objects": [
            {"name": "worktable", "size_m": [1.0, 0.6, 0.02], "xyz_m": [0.5, 0.0, -0.01]},
            {"name": "ng_tray", "size_m": [None, None, None], "xyz_m": [None, None, None]},
            {
                "name": "wrist_camera",
                "attach": "tcp.parent_link",
                "size_m": [0.09, 0.025, 0.025],
                "xyz_m": [0.0, 0.05, 0.03],
            },
        ],
        "moveit": {"group_name": "arm"},
    }


def filled_gripper(verified: bool = True) -> dict:
    """gripper.yaml 내용 (D09 9.2의 기본값). verified 만 고를 수 있다."""
    return {
        "index": 1,
        "open_percent": 100,
        "close_percent": 0,
        "speed_percent": 50,
        "force_percent": 30,
        "motion_timeout_s": 3.0,
        "done_grace_s": 0.5,
        "open_width_mm": 40.0,
        "expected_width_mm": 25.0,
        "width_tolerance_mm": 3.0,
        "empty_below_mm": 5.0,
        "grip_depth_mm": {"1x1": 12, "1x2": 12, "2x2": 15},
        "percent_to_mm": [[0, 0.0], [100, 40.0]],
        "verified": verified,
    }


#: 시험용 boxes.yaml, products.yaml, task.yaml 내용 (필요한 키만)
BOXES = {"boxes": {"BASIC": {"holes": [{"hole_index": 0, "seated_top_mm": 10}]}}}
PRODUCTS = {
    "products": [
        {"item_code": "1x1_yellow", "size": "1x1"},
        {"item_code": "2x2_red", "size": "2x2"},
    ]
}
TASK = {"timeouts_s": {"go_pose": 60, "pick": 60, "place": 90}}


def make_cfg(cell: dict | None = None, grip: dict | None = None) -> MotionConfig:
    """시험용 설정을 만든다. 넘기지 않은 쪽은 값을 채운 기본 내용을 쓴다."""
    from kitting_motion.config import build_config

    return build_config(cell or filled_cell(), grip or filled_gripper(), BOXES, PRODUCTS, TASK)


@pytest.fixture()
def full_cfg() -> MotionConfig:
    """실측을 마친 것처럼 값을 채운 설정 (verified = true)."""
    return make_cfg()
